"""R3 social controller, one per bot inside its supervisor (docs/R3_DESIGN.md, piece 3).

S2 scope: deterministic rules only, no LLM. When another bot of the project comes into
view, greet it once with a fixed template; never answer chat, so a greeting cannot start
a loop. It reads only this bot's own events (r1_social) and writes requests for r1_act.

Limits, enforced here and again in r1_act: one request in flight; per-peer greeting
cooldown; at most MAX_PER_HOUR messages per hour; no greeting while dead, below half HP,
about an event older than STALE_S or to a peer that already left the view. Players that are not project bots (humans, the
graphical observer) are never addressed.
"""
import json
import time
from pathlib import Path

GREETING = 'Hi {name}!'
GREET_COOLDOWN_S = 30 * 60
MAX_PER_HOUR = 30
STALE_S = 30
CONFIRM_S = 20


class SocialController:
    def __init__(self, me, peers, state_path, ignore=(), clock=time.time):
        self.me, self.clock = me, clock
        self.peers = {p for p in peers if p != me}
        self.ignore = set(ignore)
        self.path = Path(state_path)
        self.state = self._load()
        self.inflight = None  # (id, sent_at, peer)
        self.present = set()  # names in view now, from this bot's own seen events

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        return {'greeted': dict(data.get('greeted', {})), 'sent': list(data.get('sent', []))}

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.state, indent=1), encoding='utf-8')
        tmp.replace(self.path)

    def step(self, events):
        """New events since the last call -> at most one act request (dict) or None."""
        now = self.clock()
        for e in events:
            if self.inflight and e.get('type') in ('act_done', 'act_failed') and e.get('id') == self.inflight[0]:
                if e['type'] == 'act_done':
                    self.state['greeted'][self.inflight[2]] = e['t']
                    self.state['sent'].append(e['t'])
                    self._save()
                self.inflight = None
        if self.inflight and now - self.inflight[1] > CONFIRM_S:
            self.inflight = None  # r1_act never answered (not in game): try again on a later sighting
        if self.inflight:
            return None
        self.state['sent'] = [t for t in self.state['sent'] if now - t < 3600]
        if len(self.state['sent']) >= MAX_PER_HOUR or not self._fit(events):
            return None
        for e in events:
            if e.get('type') == 'seen':
                (self.present.add if e.get('event') == 'appear' else self.present.discard)(e.get('name'))
            elif e.get('type') in ('map', 'disconnected', 'in_game'):
                self.present.clear()
        for e in events:
            name = e.get('name')
            if (e.get('type') != 'seen' or e.get('event') != 'appear' or name not in self.peers
                    or name not in self.present
                    or name in self.ignore or now - e['t'] > STALE_S):
                continue
            last = self.state['greeted'].get(name)
            if last is not None and now - last < GREET_COOLDOWN_S:
                continue
            request = {'id': f'greet-{name.lower()}-{int(now)}', 'action': 'say', 'channel': 'public',
                       'text': GREETING.format(name=name)}
            self.inflight = (request['id'], now, name)
            return request
        return None

    @staticmethod
    def _fit(events):
        samples = [e for e in events if e.get('type') == 'sample' and e.get('connected')]
        if not samples:
            return True  # no fresh sample in this batch: the sighting itself shows the bot in game
        s = samples[-1]
        return not s.get('dead') and (not s.get('hp_max') or s.get('hp', 0) * 2 >= s['hp_max'])


def write_request(observer_dir, request):
    """Atomic hand-off to r1_act: write aside, then rename into place."""
    target = Path(observer_dir)/'act.request'
    tmp = target.with_suffix('.writing')
    tmp.write_text(json.dumps(request), encoding='utf-8')
    tmp.replace(target)
