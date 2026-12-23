"""What a bot has learned about monsters the hard way (R5). No model and no monster skill tables.

A bot starts out ignorant and gets hurt. A single hit worth SCARE of its HP is a scare: the bot remembers the
monster and the damage. It counts fully when it happened to the bot itself, more if it died of it, and only half when it
saw it happen to a friend or was warned over party chat. Once a monster has given enough scares for this bot's own
nerve, the bot stops picking fights with it (it still defends itself). It tries again when its HP has outgrown the
hit, or RETRY_LEVELS later; then one new scare is enough. Each bot has its own file: nobody reads another's lessons."""
import hashlib
import json
from pathlib import Path

from agent.callouts import heard_warning, monster_names

SCARE = .50         # one hit, as a share of the bot's own max HP
OWN, DIED, SEEN, FRIEND_DIED, TOLD = 1, 1, .5, .5, .5
DEATH_S = 10        # a death this soon after the hit is blamed on it
SAME_S = 60         # being told about what was just seen adds nothing
RETOLD_S = 600
RETRY_LEVELS = 3
DOWN = ("I'm down.", 'Got me, I am down.')  # agent/callouts.py 'died'


def nerve(name):
    """Scares needed before backing off, .5 (a rumour is enough) to 2 (two scares or a death); fixed per name."""
    return round(.5 + 1.5 * hashlib.sha256(f'nerve|{name}'.encode()).digest()[0] / 255, 2)


class Lessons:
    def __init__(self, path, me, monsters=None):
        self.path, self.me, self.nerve = Path(path), me, nerve(me)
        self.monsters = monster_names() if monsters is None else monsters
        self.level = self.hp_max = None
        self.last = {}  # who was hit -> (time, monster name), for deaths
        try:
            self.known = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.known = {}

    def _learn(self, name, points, t, hit=0):
        k = self.known.setdefault(name, {'points': 0, 'hit': 0, 'level': 0, 't': 0})
        k.update(points=k['points'] + points, hit=max(k['hit'], hit), level=self.level or k['level'], t=t)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.known, indent=1), encoding='utf-8')
        tmp.replace(self.path)

    def note(self, e):
        """One own event."""
        kind, t = e.get('type'), e.get('t', 0)
        if kind == 'sample' and e.get('connected'):
            self.level, self.hp_max = (e.get('level') or {}).get('base') or self.level, e.get('hp_max') or self.hp_max
        elif kind == 'hurt':
            name = self.monsters.get(e.get('mob'))
            if name and self._scary(e.get('damage', 0)):
                self.last[e.get('who')] = (t, name)
                self._learn(name, OWN if e.get('who') == 'me' else SEEN, t, e['damage'])
        elif kind == 'died':
            self._death('me', DIED, t)
        elif kind == 'chat' and e.get('channel') == 'party' and e.get('speaker') != self.me:
            text = (e.get('text') or '').strip()
            if text in DOWN:
                self._death(e.get('speaker'), FRIEND_DIED, t)
            warning = heard_warning(text)
            if warning and warning[0] in self.monsters.values() and self._scary(warning[1]):
                k = self.known.get(warning[0])
                told = self.last.get(('told', warning[0]), (0,))[0]
                if (not k or t - k['t'] > SAME_S) and t - told > RETOLD_S:
                    self.last['told', warning[0]] = (t,)
                    self._learn(warning[0], TOLD, t, warning[1])

    def _scary(self, damage):
        return bool(self.hp_max and damage >= SCARE * self.hp_max)

    def _death(self, who, points, t):
        hit = self.last.pop(who, None)
        if hit and t - hit[0] <= DEATH_S:
            self._learn(hit[1], points, t)

    def wary(self, level=None, hp_max=None):
        """Names of the monsters this bot does not pick a fight with now."""
        level, hp_max = level or self.level or 0, hp_max or self.hp_max or 1
        return sorted(name for name, k in self.known.items() if k['points'] >= self.nerve
                      and level < k['level'] + RETRY_LEVELS and k['hit'] >= SCARE * hp_max)
