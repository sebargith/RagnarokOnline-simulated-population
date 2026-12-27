"""What a bot lived through and what it thinks of it (FOUNDATIONS_REVIEW step 2). No model, no invention.

Moments come only from the bot's own events: a friend healed it when it was nearly dead, someone gave it something, it
died and who was beside it, a friend fell, it gained a level in company. They add up to opinions: a bond with each companion
(-1 to 1, fading over weeks), and what each place and monster did to it. The same moment weighs differently for each
character: one is grateful, another takes a refusal badly. While sitting together a bot recalls a moment with the one
beside it, each one once, and answers another's opinion from its own experience.

One file per bot in its own directory; what others lived is known only if they said it."""
import json
import math
import re
import time
import zlib
from pathlib import Path

from agent.callouts import monster_names
from agent.life import trait

NEAR_DEATH = .5      # a heal below this share of HP is remembered as being saved
SCARE = .5
BLAME_S = 10         # a death this soon after a big hit is blamed on that monster
FADE_S = 30 * 86400  # bonds fade
KEPT = 120
MIN_AGE_S = 15 * 60  # nobody reminisces about what just happened
OLD_S = 14 * 86400
AGAIN_S = 7 * 86400  # a standing opinion may be said again to the same listener
FRIEND, LIKE, COLD = .5, .2, -.15
LONG_ABSENCE_S = 20 * 3600
GAP = {'saved': 600, 'helped': 600, 'gift': 30, 'gave': 30, 'fell': 120, 'died': 30, 'level': 0, 'refused': 6 * 3600}
DECLINE_RE = re.compile(r"^Sorry, I can't spare .+ now\.$")
HEAL = 28

# (warm, dry): the same moment told by different characters
SAY = {
    'saved': ('You saved me {when} in {map}, thank you!', 'That heal {when} in {map}... close one.'),
    'gift': ('Thanks again for the {item} {when}!', 'That {item} {when} came in handy.'),
    'fell': ('You went down {when} in {map}, I was worried.', 'You died {when} in {map}. Watch out next time.'),
    'died': ('Glad you were there when I died {when}.', 'I died right beside you {when}, heh.'),
    'level': ('I hit base {n} with you {when}, good hunt!', 'Base {n} {when}, not bad for us.'),
    'healer': ('{third} saved me {n} times already!', '{third} saved me {n} times. Useful.'),
    'hours': ('{n} hours hunting with you already!', '{n} hours with you and still alive.'),
    'bad_place': ('I died {n} times in {map}, I hate it there.', '{map}? Died {n} times. No thanks.'),
    'good_place': ('I like {map}, I never died there.', '{map} is fine. Never died there.'),
    'mob': ('I hate {mob}, they hit so hard.', '{mob}. Hate those.'),
}
ANSWERS = [
    (re.compile(r'(You saved me|That heal .*close one)', re.I), ['Anytime!', 'You would do the same.', 'No problem.']),
    (re.compile(r'(Thanks again for the|came in handy)', re.I), ['Glad it helped.', "Don't mention it.", 'Sure, anytime.']),
    (re.compile(r'(I was worried|Watch out next time)', re.I), ["I'll be careful.", 'Not my best day.', "Don't remind me."]),
    (re.compile(r'(when I died|I died right beside you)', re.I), ['It was too fast.', 'We will do better.', 'Ouch, yes.']),
    (re.compile(r'(good hunt!|not bad for us)', re.I), ['Good times.', 'More to come.', 'It was!']),
    (re.compile(r'(saved me \d+ times)', re.I), ['Good to have around.', 'Lucky you.', 'Nice.']),
    (re.compile(r'hours (hunting )?with you', re.I), ['Time flies.', 'And many more.', 'That long? Wow.']),
]
PLACE_RE = re.compile(r'(?:died \d+ times in|I like) ([a-z0-9_]+), I|(?:^|, )([a-z]+_[a-z0-9_]+)(?:\?| is fine)')
MOB_RE = re.compile(r"I hate ([A-Z][\w' -]*), they|(?:^|, )([A-Z][\w' -]*)\. Hate those\.")


def when(age, now):
    """Words for how long ago, or None if it is not worth telling yet."""
    if age < MIN_AGE_S:
        return None
    days = (time.localtime(now).tm_yday - time.localtime(now - age).tm_yday) % 365
    return 'earlier' if age < 12 * 3600 and not days else 'yesterday' if days <= 1 else 'the other day'


class Memories:
    def __init__(self, path, me, clock=time.time, monsters=None, items=None):
        self.path, self.me, self.clock = Path(path), me, clock
        self.monsters = monster_names() if monsters is None else monsters
        self.items = items or {}
        self.grateful, self.grudge, self.warm = (.4 + trait(me, k) for k in ('grateful', 'grudge', 'warm'))
        self.tone = 0 if trait(me, 'style') < .5 else 1
        self.near, self.s, self.hit, self.asked, self.absent = {}, None, None, 0, {}
        self.state = {'moments': [], 'peers': {}, 'maps': {}, 'mobs': {}, 'said': {}, 'upto': 0, 'base': None}
        try:
            self.state.update(json.loads(self.path.read_text(encoding='utf-8')))
        except (OSError, ValueError):
            pass
        self.saved = self.clock()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.state, indent=1), encoding='utf-8')
        tmp.replace(self.path)
        self.saved = self.clock()

    def replay(self, events_path):
        """Catch up with this bot's own event log: whatever happened after the last remembered event."""
        upto = self.state['upto']
        try:
            with open(events_path, encoding='utf-8', errors='replace') as f:
                for line in f:
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    if e.get('t', 0) > upto:
                        self.note(e, live=False)
        except OSError:
            return
        self.near, self.s = {}, None
        self.save()

    # -- what happens
    def note(self, e, live=True):
        t, kind, st = e.get('t', 0), e.get('type'), self.state
        if t < st['upto']:
            return
        before = len(st['moments'])
        st['upto'] = t
        if kind == 'sample' and e.get('connected'):
            self._sample(e, t)
        elif kind == 'seen' and e.get('name'):
            if e.get('event') == 'appear':
                met = self._peer(e['name']).get('met')
                self.absent[e['name']] = t - met if met else 0
                self.near[e['name']] = t
            else:
                self.near.pop(e['name'], None)
        elif kind in ('map', 'disconnected', 'in_game'):
            self.near, self.s, self.hit, self.asked = {}, None, None, 0
        elif kind == 'kill':
            self._map(e.get('map') or (self.s or {}).get('map'))['kills'] += 1
        elif kind == 'hurt' and e.get('who') == 'me' and e.get('damage', 0) >= SCARE * (e.get('hp_max') or 1e9):
            name = self.monsters.get(e.get('mob'))
            if name:
                self.hit = (t, name)
                self._mob(name)['scares'] += 1
        elif kind == 'died':
            mob = self.hit[1] if self.hit and t - self.hit[0] <= BLAME_S else None
            if mob:
                self._mob(mob)['deaths'] += 1
            self._map(e.get('map'))['deaths'] += 1
            for peer in self._company(e):
                self._moment('died', peer, t, map=e.get('map'), mob=mob)
        elif kind == 'ally_died' and e.get('name') and self._known(e['name']):
            self._moment('fell', e['name'], t, .03 * self.warm, map=e.get('map'))
        elif kind == 'skill' and e.get('skill_id') == HEAL and e.get('player') not in (None, '?', self.me):
            hp = ((self.s or {}).get('party_hp') or {}).get(e['player'])
            if hp and 0 <= t - self.s['t'] <= 10 and 0 < hp[0] < NEAR_DEATH * hp[1]:
                self._moment('helped', e['player'], t, .04 * self.warm)
        elif kind == 'healed' and e.get('skill') == HEAL and e.get('by'):
            s = self.s or {}
            if s and 0 <= t - s['t'] <= 10 and 0 < s.get('hp', 0) < NEAR_DEATH * (s.get('hp_max') or 0):
                self._moment('saved', e['by'], t, .2 * self.grateful, map=s.get('map'))
        elif kind == 'act_done' and e.get('action') in ('deal_receive', 'deal_give') and e.get('peer') and not e.get('zeny'):
            got = e['action'] == 'deal_receive'
            self._moment('gift' if got else 'gave', e['peer'], t, (.15 * self.grateful) if got else .04 * self.warm,
                         item=e.get('item'), map=e.get('map'))
        elif kind == 'act_done' and e.get('action') == 'say' and str(e.get('text')).startswith('Could you spare '):
            self.asked = t
        elif kind == 'chat' and e.get('channel') == 'party' and e.get('speaker') not in (None, self.me):
            self._heard(e['speaker'], (e.get('text') or '').strip(), t)
        if len(st['moments']) != before or (live and self.clock() - self.saved > 60):
            del st['moments'][:-KEPT]
            if live:
                self.save()

    def _heard(self, peer, text, t):
        # A refusal is a speech act. A reported heal or death needs a separate game event.
        if self.asked and DECLINE_RE.match(text) and 0 <= t - self.asked < 60:
            self._moment('refused', peer, t, -.04 * self.grudge)

    def _sample(self, e, t):
        s, self.s = self.s, e
        base = (e.get('level') or {}).get('base')
        if base and self.state['base'] and base > self.state['base']:
            for peer in self._company():
                self._moment('level', peer, t, .05 * self.warm, n=base, map=e.get('map'))
        self.state['base'] = base or self.state['base']
        dt = t - s['t'] if s else 0
        if 0 < dt <= 15 and not e.get('dead') and not s.get('dead') and s.get('map') == e.get('map'):
            self._map(e.get('map'))['minutes'] += dt / 60
            for peer in self._company():
                if 'nearby' in s and peer not in s['nearby']:
                    continue
                if 'nearby' not in s and self.near.get(peer, t) > s['t']:
                    continue
                p = self._peer(peer)
                p['met'] = t
                p['minutes'] += dt / 60
                p['observed_minutes'] = p.get('observed_minutes', 0) + dt / 60
                self._bond(p, .1 * self.warm * dt / 3600, t)

    def _company(self, sample=None):
        """A direct sighting only. Legacy logs have appear/leave events, without distances."""
        names = (sample or self.s or {}).get('nearby', self.near)
        return sorted(n for n in names if self._known(n))

    def _known(self, name):
        return name != self.me and name in self.state['peers']

    def _peer(self, name):
        return self.state['peers'].setdefault(name, {'bond': 0.0, 't': 0, 'minutes': 0.0, 'met': None, 'saved': 0})

    def _map(self, name):
        return self.state['maps'].setdefault(name or '?', {'minutes': 0.0, 'kills': 0, 'deaths': 0})

    def _mob(self, name):
        return self.state['mobs'].setdefault(name, {'scares': 0, 'deaths': 0})

    def _bond(self, p, change, t):
        b = p['bond'] * math.exp(-max(0, t - (p['t'] or t)) / FADE_S)
        p['bond'], p['t'] = b + change * (1 - abs(b)) if b * change > 0 else b + change, t

    def _moment(self, kind, peer, t, change=0, **facts):
        for m in reversed(self.state['moments']):
            if m['kind'] == kind and m['peer'] == peer and t - m['t'] < GAP[kind]:
                return
        p = self._peer(peer)
        self._bond(p, change, t)
        p['saved'] += kind == 'saved'
        if kind == 'saved':
            p['observed_saves'] = p.get('observed_saves', 0) + 1
        self.state['moments'].append({'kind': kind, 'peer': peer, 't': t, 'source': 'chat' if kind == 'refused' else 'event',
                                      **{k: v for k, v in facts.items() if v is not None}})

    def meet(self, name, t):
        """A person it has talked with: from now on remembered like anyone else."""
        peer = self._peer(name)
        if t - peer.get('last_chat', float('-inf')) >= 300:
            self._bond(peer, .01 * self.warm, t)
            peer['last_chat'] = t

    def experience(self):
        """For the chat model: what places and monsters did to this bot."""
        maps = [(f"died {m['deaths']} times in {n}" if m['deaths'] else f'hunted {round(m["minutes"] / 60, 1)} hours in {n}, never died')
                for n, m in sorted(self.state['maps'].items(), key=lambda kv: -kv[1]['minutes'])
                if '_fild' in n and (m['deaths'] or m['minutes'] >= 20)]
        mobs = [f"{n} hit me very hard {m['scares']} times and killed me {m['deaths']} times" for n, m in self.state['mobs'].items()]
        return maps[:4] + mobs[:3]

    # -- what it thinks
    def bond(self, peer):
        p = self.state['peers'].get(peer)
        return p['bond'] * math.exp(-max(0, self.clock() - p['t']) / FADE_S) if p else 0.0

    def opinion(self, peer):
        b = self.bond(peer)
        return ('a good friend' if b >= FRIEND else 'good company, I like them' if b >= LIKE else 'a bit annoying lately' if b <= COLD
                else 'alright, we do not know each other that well yet')

    def greeting(self, peer):
        """How it greets this one; None for the usual greeting."""
        b = self.bond(peer)
        if b >= LIKE and self.absent.get(peer, 0) > LONG_ABSENCE_S:
            return f'Hey {peer}, long time no see!'
        return f'Hey {peer}!' if b >= FRIEND else None

    # -- what it says
    def _options(self, peer, now):
        """[(interest, key, kind, facts)] true things to tell this peer, not told to it before."""
        st, out = self.state, []
        for m in st['moments']:
            age = now - m['t']
            ago = when(age, now)
            if m.get('source') == 'event' and m['peer'] == peer and m['kind'] in SAY and ago and age < OLD_S:
                facts = {**m, 'when': ago, 'item': self.items.get(m.get('item'))}
                if m['kind'] != 'gift' or facts['item']:
                    weight = {'saved': 3, 'died': 3, 'fell': 2, 'gift': 2, 'level': 2}[m['kind']]
                    out.append((weight - age / OLD_S, f"{m['kind']}|{peer}|{int(m['t'])}", m['kind'], facts))
        for third, p in st['peers'].items():
            if third != peer and p.get('observed_saves', 0) >= 3:
                out.append((1.5, f'healer|{peer}|{third}', 'healer', {'third': third, 'n': p['observed_saves']}))
        p = st['peers'].get(peer) or {}
        if p.get('observed_minutes', 0) >= 180:
            out.append((1.2, f'hours|{peer}', 'hours', {'n': int(p['observed_minutes'] / 60)}))
        for name, m in st['maps'].items():
            if '_fild' in name or '_dun' in name:
                if m['deaths'] >= 2:
                    out.append((1.8, f'place|{peer}|{name}', 'bad_place', {'map': name, 'n': m['deaths']}))
                elif not m['deaths'] and m['minutes'] >= 60 and m['kills'] >= 100:
                    out.append((1, f'place|{peer}|{name}', 'good_place', {'map': name}))
        for name, m in st['mobs'].items():
            if m['deaths'] or m['scares'] >= 2:
                out.append((1.7 + .1 * m['deaths'], f'mob|{peer}|{name}', 'mob', {'mob': name}))
        return [o for o in out if now - st['said'].get(o[1], float('-inf')) > AGAIN_S]

    def recall(self, peer, now):
        """Something lived worth telling this peer, once; or None."""
        options = self._options(peer, now)
        if not options:
            return None
        _, key, kind, facts = max(options, key=lambda o: (o[0], o[1]))
        said = self.state['said']
        said[key] = now
        for k in [k for k, t in said.items() if now - t > OLD_S]:
            del said[k]
        self.save()
        return SAY[kind][self.tone].format(**facts)

    def reply(self, peer, text):
        """An answer to another's memory or opinion, from this bot's own experience; None when it is neither."""
        m = PLACE_RE.search(text)
        if m:
            mine = self.state['maps'].get(m.group(1) or m.group(2))
            if not mine or mine['minutes'] < 1:
                return 'Never been there.'
            return ('It got me there too.' if mine['deaths'] else 'I do fine there.' if mine['minutes'] >= 30
                    else "I barely know it.")
        m = MOB_RE.search(text)
        if m:
            mine = self.state['mobs'].get(m.group(1) or m.group(2))
            return 'Same, they got me too.' if mine and mine['deaths'] else 'Same, that hurt.' if mine else \
                'No trouble with those so far.'
        for pattern, options in ANSWERS:
            if pattern.search(text):
                return options[zlib.crc32(f'{self.me}|{peer}|{text}'.encode()) % len(options)]
        return None

    def about(self, peer):
        """For the chat model: this bot's own opinion and moments with the peer."""
        now, out = self.clock(), []
        for m in reversed(self.state['moments']):
            ago = when(now - m['t'], now)
            if (m.get('source') == 'event' and m['peer'] == peer and m['kind'] in SAY and ago
                    and (m['kind'] != 'gift' or m.get('item') in self.items)):
                out.append({'saved': 'they healed me when I was nearly dead', 'gift': f"they gave me {self.items.get(m.get('item'))}",
                            'fell': 'they died near me', 'died': 'I died near them',
                            'level': f"I reached base level {m.get('n')} beside them"}[m['kind']]
                           + f", {ago}" + (f" in {m['map']}" if m.get('map') else ''))
            if len(out) == 4:
                break
        return {'my_opinion_of_them': self.opinion(peer), 'moments_together': out}
