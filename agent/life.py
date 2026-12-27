"""A life besides hunting (docs/research/FOUNDATIONS_REVIEW-2026-12-23.md): needs, goals and breaks. No model.

Needs grow while the bot plays: it gets tired of hunting and it misses company. Each bot has its own fixed character
(from its name), so they do not stop at the same time or for the same reason. A need that is full makes it stop:
sit in Prontera, alone or inviting the party, or be away for a few minutes where it stands. It always says why, so a
pause never looks like a fault. A goal of its own (a level, a piece of gear) is what it talks about while sitting and
what makes it go on a little longer when it is close.

Life only decides and words; agent/social.py sends its requests one at a time and bridge/r1/r1_life.pl walks and sits."""
import hashlib
import json
import re
import time
import zlib
from pathlib import Path

from agent.hunting import temperament

BASE_CAP = 99  # pre-renewal job_exp.yml, classes supported by R1

TOWN = 'prontera'
PARTY_SPOT = (156, 178)  # south of the fountain
SEATS = [(0, 0), (2, 0), (-2, 1), (1, 3), (-1, 3), (3, 2), (-3, 3), (0, -2), (2, -2), (-2, -2)]
OWN_SPOTS = [(140, 190), (172, 190), (156, 160), (156, 120), (130, 200), (182, 200)]
FULL = 1.0
CLOSE = .85             # a goal this near keeps the bot hunting a little longer
CLOSE_EXTRA = .3
JOIN_FATIGUE, JOIN_COMPANY = .35, .5   # an invitation needs less than the own idea
MIN_BETWEEN_S = 12 * 60  # hunting between two pauses
TODO_S = 90             # a request that could not be done by then is dropped
SMALL_TALK_S = 60       # between topics; the first comes sooner
OUT_MAX_S = 45 * 60      # no pause lasts this long: its end was missed (the client restarted)
HOST_S = 240            # someone who invited this recently is still sitting there: join instead of inviting
SETTLE_S = 120           # just logged in: no pause of its own yet
INVITE_TTL_S = 45       # an answer later than this is out of place
EMOTE_GAP_S = 45
AWAY_RESET_S = 30 * 60   # offline this long is a rest
EMOTE = {'sweat': 4, '...': 9, 'heh': 18, 'hmm': 20, 'no1': 21, 'omg': 23, 'sob': 28, 'gg': 29, 'ok': 33}

LINES = {
    'invite': ['Break in Prontera, anyone?', 'Tired. Prontera for a bit?', 'Anyone up for sitting in Prontera?'],
    'alone': ['Need a break, back in a bit.', 'Going to sit down in Prontera.', 'Enough for now, short break.'],
    'join': ['Good idea, coming.', 'Me too, omw.', 'Sure, need one too.'],
    'late': ['Still in Prontera? I need a break too.', 'Still sitting there? Coming.'],
    'pass': ['Not yet, have fun.', "I'll keep going a bit."],
    'pass_goal': ['Can\'t stop now, almost there.', 'Later, so close to my goal.'],
    'afk': ['afk {n} min', 'brb {n} min, food', 'phone, {n} min'],
    'back': ['back', 're', 'ok back'],
    'leave': ['Ok, back to hunting.', 'Rested. Heading out.', 'Right, let\'s go.'],
}
TALK = {
    'goal_level': ['Want to reach base {n} soon.', 'Base {n}, that is the plan.'],
    'goal_job': ['Working on novice job {n}.', 'Job {n} first, then a new class.'],
    'goal_gear': ['Saving up for {item}.', 'Hoping to get {item}.'],
    'goal_ready': ['I can afford {item} now.', 'Got enough for {item}.'],
    'goal_done': ['Finally got {item}!', 'Base {n} at last!', 'Made it to novice job {n}!'],
    'scare': ['That {mob} nearly killed me.', 'Still shaking from that {mob}.'],
    'kills': ['{n} {mob} today, enough of those.', 'I see {mob} when I close my eyes.'],
}


def _regex(line):
    return re.compile('^' + re.escape(line).replace(re.escape('{n}'), r'\d{1,4}') + '$')


PATTERNS = {kind: [_regex(x) for x in lines] for kind, lines in LINES.items()}


def is_life_line(text):
    """A fixed announcement: never conversation."""
    return any(p.match(text.strip()) for ps in PATTERNS.values() for p in ps)


def heard(kind, text):
    return any(p.match(text.strip()) for p in PATTERNS[kind])


def trait(name, key):
    """0..1, fixed for this character."""
    return hashlib.sha256(f'{key}|{name}'.encode()).digest()[0] / 255


def personal_plan(g, zeny):
    """Describe an intention without claiming an action or disclosing it to peers."""
    if not g:
        return None
    if g['kind'] == 'gear':
        target = g['price'] + g.get('reserve', 0)
        return {'step': 'buy' if (zeny or 0) >= target else 'save', 'target_zeny': target,
                'goal': f"get {g['item']} for {g['price']} zeny and keep {g.get('reserve', 0)} in reserve"}
    if g['kind'] == 'job':
        return {'step': 'job', 'goal': f"reach novice job level {g['n']}"}
    return {'step': 'level', 'goal': f"reach base level {g['n']}"}


class Life:
    def __init__(self, me, path, everyone=(), clock=time.time, wish=None, speed=1, stay=None, activities=False):
        self.me, self.path, self.clock = me, Path(path), clock
        self.wish = wish  # sample -> validated NPC upgrade or None
        self.mood = temperament(me)
        self.activities = activities
        self.on_field = self.field_since = None
        self.shopping = None
        self.thrift = trait(me, 'thrift')
        self.ambition = trait(me, 'ambition')
        self.reviewed = None
        self.speed, self.stay = speed, stay        # declared test adjustments: needs grow faster; seconds of a break
        self.seat = SEATS[sorted({me, *everyone}).index(me) % len(SEATS)]
        self.stamina = (30 + 40 * trait(me, 'stamina')) * 60      # hunting time until tired
        self.lonely = (90 - 55 * trait(me, 'social')) * 60        # time without company until it misses it
        self.social = trait(me, 'social')                         # how often it invites instead of going alone
        self.afk_every = (50 + 70 * trait(me, 'afk')) * 60
        self.todo = []      # requests in order {'action' or 'say', 'kind', 'at', 'until'}
        self.out = None     # the pause going on {'kind', 'with', 'phase': 'said'|'going'|'there'}
        self.invited = None # {'peer', 'at'}
        self.host = None    # the last one who invited, until it leaves {'peer', 't'}
        self.s, self.kills, self.scare, self.told = None, {}, None, set()
        self.emoted = self.talked = float('-inf')
        self.n = 0
        self.state = {'fatigue': 0.0, 'company': 0.0, 'afk': 0.0, 'goal': None, 'last': None, 'seen': None, 'base': None}
        try:
            self.state.update(json.loads(self.path.read_text(encoding='utf-8')))
        except (OSError, ValueError):
            pass
        self.state['personality'] = dict(temperament=self.mood, social=self.social,
                                         ambition=self.ambition, thrift=self.thrift)
        self.state.pop('activity', None)  # an old intention is not a fresh observation
        self.saved = self.started = self.clock()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.state, indent=1), encoding='utf-8')
        tmp.replace(self.path)
        self.saved = self.clock()

    def _pick(self, options):
        """Varied but reproducible: another phrase each time."""
        self.n += 1
        return options[zlib.crc32(f'{self.me}|{self.n}|{int(self.clock())}'.encode()) % len(options)]

    # -- what happens to it
    def note(self, e):
        kind, t = e.get('type'), e.get('t', 0)
        if kind == 'sample' and e.get('connected'):
            self._sample(e, t)
        elif kind == 'kill' and e.get('name'):
            self.kills[e['name']] = self.kills.get(e['name'], 0) + 1
        elif kind == 'hurt' and e.get('who') == 'me' and e.get('damage', 0) >= .5 * (e.get('hp_max') or 1e9):
            self.scare = e.get('mob')
            self._emote(self._pick(['omg', 'sweat', 'sob']), t)
        elif kind == 'life':
            self._phase(e, t)
        elif kind in ('map', 'disconnected', 'in_game', 'died'):
            self.on_field = self.field_since = self.shopping = None
            self.s = None

    def _sample(self, e, t):
        st, seen = self.state, self.state['seen']
        if seen is not None and t - seen > AWAY_RESET_S:
            st['fatigue'] = st['company'] = 0.0
        dt = min(max(t - seen, 0), 15) if seen is not None else 0
        # The bridge can disappear after arrival too. Expire the local intent
        # without reporting a successful rest or announcing a return.
        if self.out and t - self.out.get('t', t) > OUT_MAX_S:
            self.out = None
            self.todo.clear()
            st['last'] = t
        sitting = bool(self.out and self.out['phase'] == 'there')
        if sitting:
            st['fatigue'] = max(0, st['fatigue'] - dt / 240)
            if e.get('nearby') or e.get('party_near'):
                st['company'] = max(0, st['company'] - dt / 180)
        elif not e.get('dead'):
            st['fatigue'] += self.speed * dt / self.stamina
            st['afk'] += self.speed * dt / self.afk_every
            if self.activities and (e.get('nearby') or e.get('party_near')):
                st['company'] = max(0, st['company'] - dt / 600)
            else:
                st['company'] += self.speed * dt / self.lonely
        base = (e.get('level') or {}).get('base')
        if base and st['base'] and base > st['base']:
            self._emote(self._pick(['gg', 'heh', 'no1']), t)
        st.update(seen=t, base=base or st['base'])
        self.s = e
        self._goal(e)
        if self.on_field != e.get('map') or seen is None or not 0 <= t - seen <= 15:
            self.on_field, self.field_since = e.get('map'), t
        if self.clock() - self.saved > 60:
            self.save()

    def _phase(self, e, t):
        phase = e.get('phase')
        if phase == 'arrived' and self.out:
            self.out.update(phase='there', since=t)
            self.talked, self.told = t - .6 * SMALL_TALK_S, set()
            if self.out['kind'] == 'break':
                self._emote(self._pick(['heh', 'sweat', '...', 'hmm']), t)
        elif phase == 'end':
            out, self.out = self.out, None
            self.todo = []
            self.state['last'] = t
            if out:
                if e.get('why') in ('time', 'asked', 'attacked') and not out.get('quiet'):
                    self._say('back' if out['kind'] == 'afk' else 'leave', t + 1)
                if out['kind'] == 'afk':
                    self.state['afk'] = 0.0
                if out['kind'] == 'break' and e.get('why') in ('time', 'asked'):
                    self.state['fatigue'] = min(self.state['fatigue'], .1)
            self.save()

    # -- goals
    def _goal(self, s):
        g, base = self.state['goal'], (s.get('level') or {}).get('base')
        if not base:
            return
        gear = bool(g and g['kind'] == 'gear')
        job = s['level'].get('job')
        novice = s.get('job_id') == 0 and job and job < 10
        if g and g['kind'] == 'job':
            if novice or s.get('job_id') is None or not job:
                return
            done = s['job_id'] == 0 and job >= g['n']
        elif gear:
            if s.get('inventory') is None:
                return
            done = (s['inventory'].get(str(g['id']), 0) > 0 or g['id'] in (s.get('equipped') or ()))
        else:
            done = g and base >= g['n']
            if g and not done and g['n'] <= BASE_CAP and not novice:
                return
        if done:
            self.state['done'] = g
            self.state['completed'] = self.state.get('completed', 0) + 1
            self.told.discard('goal_done')
            self._emote('no1', s.get('t', self.clock()))
        # Review a wish at a meaningful change, never run the shop planner every tick.
        review = (base, s.get('job_id'), tuple(sorted(s.get('equipped') or ())),
                  frozenset(k for k, v in (s.get('inventory') or {}).items() if v > 0),
                  gear and self.progress() >= 1, int(s['t'] // 300))
        if gear and not done and (not self.wish or self.reviewed == review or
                                  s.get('equipped') is None or s.get('zeny') is None):
            return
        if not g and base >= BASE_CAP and review == self.reviewed:
            return
        self.reviewed = review
        wants_gear = gear or self.thrift >= .4 or base >= BASE_CAP
        wish = self.wish(s) if self.wish and wants_gear and not novice and not (gear and done) else None
        if novice:
            goal = {'kind': 'job', 'n': 10, 'from': job}
        elif wish:
            goal = dict(kind='gear', id=wish['id'], item=wish['name'], price=wish['price'],
                        reserve=wish.get('reserve', 0))
        elif base < BASE_CAP:
            goal = {'kind': 'level', 'n': min(BASE_CAP, base + 1 + int(3 * self.ambition)), 'from': base}
        else:
            goal = None
        if goal != g:
            reason = 'completed' if done else 'selected'
            if g and not done and (not wish or wish['id'] != g.get('id')):
                self.state['replaced'] = self.state.get('replaced', 0) + 1
                reason = 'replaced'
            history = self.state.setdefault('goal_history', [])
            history.append(dict(t=s['t'], reason=reason, previous=g, goal=goal))
            del history[:-8]
            self.state['goal'] = goal
            self.told.discard('goal')
            self.save()

    def plan(self):
        return personal_plan(self.state['goal'], (self.s or {}).get('zeny'))

    def activity(self, now, field, accompanying=False):
        """Explain the current priority from direct observations. Keep people and private requests out."""
        if not self.activities or not self.s or not 0 <= now - self.s['t'] <= 10:
            return None
        s, state = self.s, self.state
        ai = set(s.get('ai') or ())
        if s.get('dead') or s.get('hp', 0) < .6 * (s.get('hp_max') or 1):
            kind, reason = 'recover', 'low_hp'
        elif 'attack' in ai:
            kind, reason = 'hunt', 'combat'
        elif ai & {'sellAuto', 'buyAuto', 'storageAuto'}:
            kind, reason = 'supply', 'supplies'
        elif self.out or s.get('sitting'):
            kind, reason = 'rest', 'social' if self.out and self.out.get('with') else 'tired'
        elif accompanying:
            kind, reason = 'accompany', 'companion'
        elif not field or s.get('map') != field:
            kind, reason = 'travel', 'route'
        elif state['fatigue'] >= FULL + CLOSE_EXTRA or state['company'] >= FULL + CLOSE_EXTRA:
            kind, reason = 'rest', 'tired' if state['fatigue'] >= FULL else 'social'
        elif self.shopping and self.shopping == (state.get('goal') or {}).get('id') and self.progress() >= 1:
            kind, reason = 'supply', 'goal'
        elif (self.mood == 'explorer' and (self.plan() or {}).get('step') == 'level'
              and self.field_since is not None and now - self.field_since >= 1200
              and now - state.get('explored_at', 0) >= 1800 and self.progress() < CLOSE):
            kind, reason = 'explore', 'curiosity'
        else:
            kind, reason = 'hunt', 'near_goal' if self.progress() >= CLOSE else 'goal'
        old = state.get('activity') or {}
        if (old.get('kind'), old.get('reason')) != (kind, reason):
            state['activity'] = dict(kind=kind, reason=reason, since=now)
            state['activities'] = (state.get('activities', []) + [state['activity']])[-8:]
            self.save()
        return kind

    def solo_action(self, now, field, available):
        """At most one bounded extra trip per opportunity. OpenKore owns all purchases and combat."""
        if (not self.activities or not available or not self.s or self.out or self.todo or self.invited
                or self.s.get('map') != field or not field or now - self.started < SETTLE_S
                or self.s.get('job_id') == 0 and (self.s.get('level') or {}).get('job', 0) >= 10):
            return None
        kind = self.activity(now, field)
        if kind == 'explore':
            self.state['explored_at'] = now
        elif (kind == 'supply' and self.state['activity']['reason'] == 'goal'
              and now - self.state.get('shop_at', 0) >= 900):
            self.state['shop_at'] = now
        else:
            return None
        self.save()
        return kind

    def progress(self):
        """0..1 of the current goal."""
        g, s = self.state['goal'], self.s
        if not g or not s:
            return 0
        if g['kind'] == 'gear':
            return min(1, (s.get('zeny') or 0) / max(1, g['price'] + g.get('reserve', 0)))
        lv = s.get('level') or {}
        job = g['kind'] == 'job'
        prefix = 'job_' if job else ''
        part = (lv.get(prefix + 'exp') or 0) / max(1, lv.get(prefix + 'exp_max') or 1)
        level = lv.get('job' if job else 'base', 0)
        return max(0, min(1, (level + part - g['from']) / max(1, g['n'] - g['from'])))

    # -- requests
    def _say(self, kind, at, **fields):
        self.todo.append({'say': self._pick(LINES[kind]).format(**fields), 'kind': kind, 'at': at, 'until': at + TODO_S})

    def _emote(self, name, t):
        if t - self.emoted >= EMOTE_GAP_S:
            self.emoted = t
            self.todo.append({'action': 'emote', 'id_emote': EMOTE[name], 'kind': 'emote', 'at': t + 1, 'until': t + 8})

    def _outing(self, kind, stops, at, sell=0):
        self.todo.append({'action': 'outing', 'kind': 'outing', 'at': at, 'until': at + TODO_S, 'stops': stops, 'sell': sell})
        self.out = {'kind': kind, 'phase': 'said', 't': at}

    def _seconds(self, low, high):
        return self.stay or low + zlib.crc32(f'{self.me}|{int(self.clock())}|stay'.encode()) % (high - low)

    def _break(self, now, line, together):
        x, y = (PARTY_SPOT[0] + self.seat[0], PARTY_SPOT[1] + self.seat[1]) if together else \
            OWN_SPOTS[zlib.crc32(self.me.encode()) % len(OWN_SPOTS)]
        self._say(line, now)
        self._outing('break', [{'map': TOWN, 'x': x, 'y': y, 'sit': 1, 'seconds': self._seconds(240, 540)}], now + 3, sell=1)

    def heard(self, peer, text, now, bond=0):
        """A party member's announcement; bond: what this bot thinks of it, -1 to 1 (agent/memories.py)."""
        if heard('invite', text):
            self.host = {'peer': peer, 't': now}
        elif heard('leave', text) and self.host and self.host['peer'] == peer:
            self.host = None
        if heard('invite', text) and not self.out:
            self.invited = {'peer': peer, 'bond': bond, 'at': now + 3 + zlib.crc32(f'{self.me}|{int(now)}'.encode()) % 9}
        elif heard('leave', text) and self.out and self.out['kind'] == 'break' and self.out['phase'] == 'there' \
                and self.out.get('with') == peer:
            self.out['quiet'] = True  # up together: one line is enough
            self.todo.append({'action': 'resume', 'kind': 'resume', 'at': now + 2 + self.seat[0] % 4, 'until': now + 60})

    def next(self, now, field, human=False, busy=False):
        """The next request, or None. field: the hunt field; human: a person is in the party: this bot tires later,
        always invites, and is not away meanwhile."""
        dropped = [r for r in self.todo if now > r['until']]
        self.todo = [r for r in self.todo if now <= r['until']]
        if any(r['kind'] == 'outing' for r in dropped):
            self.out = None
            self.state['last'] = now
        for r in self.todo:
            if r['at'] <= now:
                return r
            if r['kind'] != 'emote':
                break  # in order: first the reason, then the pause
        s, st = self.s, self.state
        if self.invited and now - self.invited['at'] > INVITE_TTL_S:
            self.invited = None
        if self.out or self.todo or not s or s.get('dead') or busy or s.get('map') != field or not field \
                or s['hp'] < .6 * (s.get('hp_max') or 1) or {'sellAuto', 'buyAuto', 'storageAuto'} & set(s.get('ai') or ()):
            return None
        # Having enough money is a reason to return to town, not postpone it.
        near = CLOSE_EXTRA if CLOSE <= self.progress() < 1 else 0
        if self.invited and now >= self.invited['at']:
            peer, bond, self.invited = self.invited['peer'], self.invited['bond'], None
            # Friendship stays the stronger signal, even for a reserved character.
            affinity = .25 * bond + .08 * self.social
            if not near and (st['fatigue'] >= JOIN_FATIGUE - affinity
                             or st['company'] >= JOIN_COMPANY - affinity):
                self._break(now, 'join', True)
                self.out['with'] = peer
            elif zlib.crc32(f'{self.me}|{int(now)}|answer'.encode()) % 2:  # not everyone answers
                self._say('pass_goal' if near else 'pass', now)
            return self.todo[0] if self.todo else None
        if human:
            near += CLOSE_EXTRA
        if self.invited or now - self.started < SETTLE_S / self.speed or (st['last'] is not None and now - st['last'] < MIN_BETWEEN_S / self.speed):
            return None
        if st['fatigue'] >= FULL + near or st['company'] >= FULL + near:
            if self.host and now - self.host['t'] < HOST_S:
                self._break(now, 'late', True)
                self.out['with'] = self.host['peer']
                return self.todo[0]
            invite = human or st['company'] >= FULL or zlib.crc32(f'{self.me}|{int(now)}|ask'.encode()) % 100 < 40 + 50 * self.social
            self._break(now, 'invite' if invite else 'alone', invite)
        elif st['afk'] >= FULL and not human:
            seconds = self._seconds(110, 260)
            self._say('afk', now, n=max(1, round(seconds / 60)))
            self._outing('afk', [{'here': 1, 'sit': 1, 'seconds': seconds}], now + 2)
        return self.todo[0] if self.todo else None

    def result(self, request, ok, error, now):
        """What came of a request this bot sent."""
        if request not in self.todo:
            return
        if not ok and ('busy' in error or 'too soon' in error):
            request['at'] = now + 3
            return
        self.todo.remove(request)
        if request['kind'] == 'outing':
            if ok:
                self.out['phase'] = 'going'
            else:
                self.out, self.state['last'] = None, now

    def away(self):
        """Not at the keyboard: from its notice on it neither speaks nor answers."""
        return bool(self.out and self.out['kind'] == 'afk')

    def sitting(self):
        return bool(self.out and self.out['kind'] == 'break' and self.out['phase'] == 'there')

    def talk(self, now, monsters, recall=None):
        """Something of its own to say while sitting with others, each once per sitting; None when there is nothing."""
        if not self.sitting() or now - self.talked < SMALL_TALK_S:
            return None
        done, goal = self.state.get('done'), self.state['goal']
        topics = []
        if recall and 'memory' not in self.told and not done:
            text = recall()  # one shared memory or opinion per sitting (agent/memories.py)
            if text:
                self.told.add('memory')
                self.talked = now
                return text
        if done:
            topics.append(('goal_done', TALK['goal_done'][{'gear': 0, 'level': 1, 'job': 2}[done['kind']]], done))
        if self.scare in monsters:
            topics.append(('scare', self._pick(TALK['scare']), {'mob': monsters[self.scare]}))
        if goal:
            topic = 'ready' if goal['kind'] == 'gear' and self.progress() >= 1 else goal['kind']
            topics.append(('goal', self._pick(TALK[f'goal_{topic}']), goal))
        if self.kills:
            mob, n = max(self.kills.items(), key=lambda kv: kv[1])
            if n >= 15:
                topics.append(('kills', self._pick(TALK['kills']), {'mob': mob, 'n': n}))
        for key, text, facts in topics:
            if key not in self.told:
                self.told.add(key)
                self.talked = now
                if key == 'goal_done':
                    self.state['done'] = None
                if key == 'scare':
                    self.scare = None
                if key == 'kills':
                    self.kills = {}
                return text.format(**facts)
        return None
