"""Offline exercise of agent.life.Life. The world and bridge responses are synthetic.

    python scripts/simulate_life.py --bots 100 --hours 4 --scenario lost-end
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent.life import Life, OUT_MAX_S, TOWN  # noqa: E402

FIELD = 'prt_fild08'
STEP = 2
TRAVEL = 60
SCENARIOS = ('normal', 'human', 'busy', 'lost-end', 'goals')


class VolatileLife(Life):
    """Keep production decisions and autosave timing, discard persistence."""

    def save(self):
        self.saved = self.clock()


class Actor:
    def __init__(self, name, team, root, clock, scenario, trace):
        self.life = VolatileLife(name, root / (name + '.json'), team, clock=clock)
        self.scenario, self.trace = scenario, trace
        self.count = Counter()
        self.location = FIELD
        self.arrive = self.end = self.back = None
        self.work = 0
        self.inbox = []
        self.inventory = {'501': 1}
        self.spent = 0
        self.step = None
        if scenario == 'goals':
            self.life.wish = self.upgrade

    @staticmethod
    def upgrade(sample):
        # A single synthetic shop option. A different upgrade supersedes it.
        if not {'2401', '2403'} & sample['inventory'].keys():
            return dict(id=2401, name='Sandals', price=1500, reserve=500)

    def goal_sample(self, level):
        level['job'] = min(10, 8 + self.work // 600)
        zeny = self.work - self.spent
        if self.work == 1600 and int(self.life.me.split('_')[-1]) % 2:
            self.inventory['2403'] = 1
            self.record('alternative_observed')
        if self.step == 'buy' and self.location == TOWN and '2401' not in self.inventory:
            if zeny < 2000 or '2403' in self.inventory:
                self.record('invalid_purchase')
            else:
                self.inventory['2401'] = 1
                self.spent += 1500
                zeny -= 1500
                self.record('synthetic_purchase')
        return dict(job_id=0, zeny=zeny, equipped=[])

    def record(self, event, **details):
        self.count[event] += 1
        if len(self.trace) < 100:
            self.trace.append(dict(t=self.life.clock(), bot=self.life.me, event=event, **details))

    def phase(self, phase, why=''):
        self.life.note(dict(type='life', t=self.life.clock(), phase=phase, why=why, map=self.location))
        self.record(phase, why=why)

    def finish(self, now, why):
        self.end = self.arrive = None
        if self.location == TOWN:
            self.back = now + TRAVEL
        if self.scenario == 'lost-end' and not self.count['lost']:
            self.record('lost', why=why)
        else:
            self.phase('end', why)

    def advance(self, now):
        if now == self.back:
            self.location, self.back = FIELD, None
            self.record('returned')
        if now == self.arrive:
            self.location, self.arrive = self.destination, None
            self.phase('arrived')
        if now == self.end:
            self.finish(now, 'time')

    def account_interval(self):
        """Count the interval following this tick's actions."""
        if self.end is not None:
            self.count['travel_s' if self.arrive else 'paused_s'] += STEP
        elif self.back:
            self.count['travel_s'] += STEP
        else:
            self.work += STEP
            self.count['field_s'] += STEP

    def decide(self, now, team):
        life = self.life
        for speaker, text, sent in self.inbox:
            life.heard(speaker, text, sent)
        self.inbox.clear()
        if now % 10 == 0:
            # Synthetic level progress, one level per hour active in the field.
            level, exp = divmod(self.work, 3600)
            previous = life.state.get('completed', 0)
            lv = dict(base=10 + level, exp=exp, exp_max=3600)
            extra = self.goal_sample(lv) if self.scenario == 'goals' else {}
            life.note(dict(type='sample', t=now, connected=True, map=self.location,
                           party_here=sum(a is not self and a.location == self.location for a in team),
                           hp=100, hp_max=100, ai=[], dead=False, inventory=self.inventory.copy(),
                           level=lv, **extra))
            if life.state.get('completed', 0) > previous:
                self.record('goal_reached')
                self.record('completed_' + life.state['done']['kind'])
            if self.scenario == 'goals':
                step = (life.plan() or {}).get('step')
                if step and step != self.step:
                    self.record('plan_' + step)
                self.step = step
            if self.count['lost'] and not self.count['recovered'] and not life.out:
                self.record('recovered')
            if life.out and now - life.out['t'] > OUT_MAX_S and not self.count['stuck']:
                self.record('stuck')
        self.count['decisions'] += 1
        return life.next(now, FIELD, human=self.scenario == 'human')

    def execute(self, request, now, team):
        action = request.get('action', 'say')
        error = ''
        if action == 'say':
            if len(team) > 1 or self.scenario == 'human':
                self.record(request['kind'], text=request['say'])
                for other in team:
                    if other is not self:
                        other.inbox.append((self.life.me, request['say'], now))
        elif action == 'outing':
            if self.end is not None:
                self.record('overlap')
                error = 'already on a trip'
            elif self.scenario == 'busy' and not self.count['rejected']:
                self.record('rejected')
                error = 'busy fighting'
            else:
                stop, = request['stops']
                self.destination = stop.get('map', self.location)
                self.arrive = now + (STEP if stop.get('here') else TRAVEL)
                self.end = self.arrive + ((stop['seconds'] + STEP - 1) // STEP) * STEP
                self.record('afk_started' if stop.get('here') else 'break_started')
                self.phase('start')
        elif action == 'resume':
            if self.end is None:
                error = 'no pause'
            else:
                self.finish(now, 'asked')
        elif action == 'emote':
            self.record('emote')
        else:
            raise ValueError(action)
        self.life.result(request, not error, error, now)


def simulate(bots=4, hours=4, seed=1, scenario='normal', party_size=4):
    if not (1 <= bots <= 500 and 1 <= hours <= 24 and 1 <= party_size <= 10
            and 0 <= seed <= 999999 and scenario in SCENARIOS):
        raise ValueError('bots 1..500, hours 1..24, party_size 1..10, seed 0..999999 and a known scenario required')
    trace, rows, totals = [], [], Counter()
    with TemporaryDirectory() as folder:
        for offset in range(0, bots, party_size):
            names = [f'Sim{seed}_{i}' for i in range(offset, min(offset + party_size, bots))]
            now = 0
            local_trace = []
            team = [Actor(name, names, Path(folder), lambda: now, scenario, local_trace) for name in names]
            for now in range(0, hours * 3600, STEP):
                for actor in team:
                    actor.advance(now)
                # Decide before delivery so iteration order never grants an instant response.
                requests = [actor.decide(now, team) for actor in team]
                for actor, request in zip(team, requests):
                    if request:
                        actor.execute(request, now, team)
                    actor.account_interval()
            trace = sorted(trace + local_trace, key=lambda event: event['t'])[:100]
            for actor in team:
                if scenario == 'goals':
                    actor.count['replaced'] = actor.life.state.get('replaced', 0)
                totals.update(actor.count)
                rows.append(dict(bot=actor.life.me, party=offset // party_size,
                                 temperament=actor.life.mood,
                                 controller_out_at_cutoff=bool(actor.life.out),
                                 active_at_cutoff=actor.end is not None, **actor.count))
    status = 'ok'
    if any(totals[key] for key in ('stuck', 'overlap')) or (scenario == 'human' and totals['afk_started']):
        status = 'failed'
    elif scenario == 'goals' and any(r.get('invalid_purchase') or r.get('completed_job') != 1 or
                                     r.get('completed_gear', 0) != r.get('synthetic_purchase', 0) for r in rows):
        status = 'failed'
    elif scenario == 'lost-end' and totals['recovered'] < bots:
        status = 'inconclusive'
    elif scenario == 'busy' and any(not r.get('rejected') or not r.get('arrived') for r in rows):
        status = 'inconclusive'
    return dict(synthetic=True, status=status, scenario=scenario, seed=seed, hours=hours, bots=bots,
                party_size=party_size, totals=dict(totals), actors=rows, first_events=trace)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bots', type=int, default=4)
    parser.add_argument('--hours', type=int, default=4)
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--party-size', type=int, default=4)
    parser.add_argument('--scenario', choices=SCENARIOS, default='normal')
    parser.add_argument('--details', action='store_true', help='include individual totals and first 100 events')
    args = vars(parser.parse_args())
    details = args.pop('details')
    try:
        report = simulate(**args)
    except ValueError as exc:
        parser.error(str(exc))
    if not details:
        del report['actors'], report['first_events']
    print(json.dumps(report, indent=2))
    return {'ok': 0, 'failed': 1, 'inconclusive': 3}[report['status']]


if __name__ == '__main__':
    sys.exit(main())
