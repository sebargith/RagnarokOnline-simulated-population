"""Battle callouts (R5): short party-chat lines about what this bot just did or what just happened to it.

No model: each line comes from an own confirmed event (the server's skill packet, an own sample, an own death), so a
callout is never a guess. They are fixed lines (is_callout), so the other bots do not take them for conversation;
the only one that is answered is a heal, with a rare thanks. Lines are limited per subject and overall, and a
callout that could not be said within FRESH_S is dropped: late battle talk is noise."""
import json
from pathlib import Path
import re
import zlib

FRESH_S = 8
GAP_S = 20          # between two callouts of one bot
MAX_PER_HOUR = 30
HEAL, AGI, BLESSING, PROVOKE = 28, 29, 34, 6
LOW_HP, LOW_HP_OK = .30, .60    # said below the first, armed again above the second
APPLE, FEW_APPLES = 512, 3
FRESH = {'warn': 90, 'town': 30, 'join': 30}  # these stay useful longer than FRESH_S
SCARE = .50          # a single hit worth warning about, as a share of max HP
TRIP_S = 180         # selling, a pause and buying are one trip
SUPPLY_AI = {'sellAuto', 'buyAuto', 'storageAuto'}
# kind -> (seconds before the same kind and subject is said again, phrasings)
LINES = {
    'heal': (45, ['Heal on {who}.', 'Healing {who}, hold on.', '{who}, heal on you.']),
    'bless': (240, ['Blessing on {who}.', '{who}, blessing up.']),
    'agi': (240, ['Agi up on {who}.', '{who}, speed up.']),
    'provoke': (40, ['{who} on me!', 'I got the {who}, hit it!', 'Pulling the {who} off you.']),
    'low_hp': (90, ['Low HP here!', 'I need a heal!']),
    'died': (60, ["I'm down.", 'Got me, I am down.']),
    'apples': (1800, ['Only {who} apples left.', 'Running low on apples, {who} left.']),
    'warn': (600, ['Careful with {who}, one hit took {n}!', '{who} hits hard, {n} in one blow!']),
    'town': (120, ['Heading to town, back soon.', 'Going to town to sell and restock.']),
    'join': (120, ['Coming to town with you, {who}.', 'Wait for me, {who}, I need to shop too.']),
    'thanks': (600, ['Thanks, {who}!', 'Thank you, {who}.']),
}
PRIORITY = ['died', 'low_hp', 'town', 'join', 'provoke', 'heal', 'warn', 'thanks', 'bless', 'agi', 'apples']
SKILLS = {HEAL: 'heal', BLESSING: 'bless', AGI: 'agi'}


def _regex(line):
    return re.compile('^' + re.escape(line).replace(re.escape('{who}'), r'([\w][\w .\'-]{0,30}?)')
                      .replace(re.escape('{n}'), r'(\d{1,5})') + '$')


PATTERNS = {kind: [_regex(line) for line in lines] for kind, (_, lines) in LINES.items()}


def is_callout(text):
    return any(p.match(text.strip()) for ps in PATTERNS.values() for p in ps)


def healed_by_line(text):
    """Who a heal callout names, or None."""
    return next((m.group(1) for p in PATTERNS['heal'] if (m := p.match(text.strip()))), None)


def heard_warning(text):
    """(monster, damage) of a warning callout, or None."""
    m = next((m for p in PATTERNS['warn'] if (m := p.match(text.strip()))), None)
    return m and (m.group(1), int(m.group(2)))


def heard_town(text):
    return text.strip() in LINES['town'][1]


def monster_names(path=Path(__file__).resolve().parent.parent/'config/p5-monsters.json'):
    try:
        return {int(i): m['name'] for i, m in json.loads(Path(path).read_text(encoding='utf-8'))['monsters'].items()}
    except (OSError, ValueError, KeyError):
        return {}


class Callouts:
    def __init__(self, me, members, monsters=None):
        self.me, self.members = me, members  # members() -> the other members of this party who are online
        self.monsters = monster_names() if monsters is None else monsters
        self.waiting = {}   # kind -> (event time, subject, number)
        self.supply = None  # on a town trip, as of the last sample; None before the first
        self.said = {}      # (kind, subject) -> time
        self.times = []     # every callout sent, last hour
        self.low, self.apples = False, None
        self.trip_t = float('-inf')  # last sign of a town trip, announced or joined

    def note(self, e):
        """One own event."""
        kind, t = e.get('type'), e.get('t', 0)
        if kind == 'skill' and e.get('player') and e.get('skill_id') in SKILLS:
            self._add(SKILLS[e['skill_id']], t, e['player'])
        elif kind == 'skill' and e.get('skill_id') == PROVOKE and e.get('mob') in self.monsters:
            self._add('provoke', t, self.monsters[e['mob']])
        elif kind == 'died':
            self._add('died', t, '')
            self.low = True  # revived with little HP: no alarm until it has recovered once
        elif kind == 'hurt' and e.get('who') == 'me' and e.get('mob') in self.monsters \
                and e.get('damage', 0) >= SCARE * (e.get('hp_max') or 1e9):
            self._add('warn', t, self.monsters[e['mob']], e['damage'])
        elif kind == 'chat' and e.get('channel') == 'party' and healed_by_line(e.get('text') or '') == self.me:
            self._add('thanks', t, e.get('speaker'))
        elif kind == 'sample' and e.get('dead'):
            self.low = True
        elif kind == 'sample' and e.get('connected') and e.get('hp_max'):
            supply = bool(SUPPLY_AI & set(e.get('ai') or ()))
            if supply:
                if self.supply is False and t - self.trip_t > TRIP_S:
                    self._add('town', t, '')
                self.trip_t = t
            self.supply = supply
            share = e['hp'] / e['hp_max']
            if share < LOW_HP and not self.low:
                self._add('low_hp', t, '')
            self.low = share < (LOW_HP_OK if self.low else LOW_HP)
            n = int((e.get('inventory') or {}).get(str(APPLE), 0))
            if self.apples is not None and self.apples > FEW_APPLES >= n > 1:
                self._add('apples', t, str(n))
            self.apples = n

    def join(self, who, now):
        """This bot is leaving for town because who does."""
        self.trip_t = now
        self._add('join', now, who)

    def _add(self, kind, t, who, n=None):
        if who == '' or (who and who != '?' and (kind in ('provoke', 'apples', 'warn') or who in self.members())):
            self.waiting[kind] = (t, who, n)

    def next(self, now):
        """The most urgent line to say now, as (kind, subject, text), or None."""
        self.waiting = {k: v for k, v in self.waiting.items() if now - v[0] <= FRESH.get(k, FRESH_S)}
        self.times = [t for t in self.times if now - t < 3600]
        if not self.members() or len(self.times) >= MAX_PER_HOUR or (self.times and now - self.times[-1] < GAP_S):
            return None
        for kind in PRIORITY:
            if kind not in self.waiting:
                continue
            t, who, n = self.waiting[kind]
            key = (kind, '' if kind == 'apples' else who)
            again, lines = LINES[kind]
            if now - self.said.get(key, -again) < again:
                continue
            text = lines[zlib.crc32(f'{self.me}|{int(t)}'.encode()) % len(lines)].format(who=who, n=n)
            return kind, key[1], text
        return None

    def sent(self, kind, who, now):
        self.waiting.pop(kind, None)
        self.said[(kind, who)] = now
        self.times.append(now)
