"""Observation signal (Result 1, docs/research/EXTERNAL_REVIEW-2026-12-14.md, finding A).

The graphical observer is hidden (@hide), so a bot never sees it, and the panel is outside the game. When the
user is watching a bot (the panel visible with that bot selected, or the observer following it), the panel
marks that bot as observed for OBSERVED_TTL_S; each refresh extends it, and it lapses on its own. The bot's
supervisor reads only whether it is observed now: this changes the inference budget (the chat model drafts
what the user can read), never what the character knows about the world.
"""
import json
import os
import time
from pathlib import Path

OBSERVED_TTL_S = 20


def path(runtime):
    return Path(runtime)/'shared/observed.json'


def mark(runtime, name, ttl=OBSERVED_TTL_S, clock=time.time):
    """Panel side: name is being watched until now + ttl (other names keep their own deadlines)."""
    p = path(runtime)
    now = clock()
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    data = {k: v for k, v in data.items() if isinstance(v, (int, float)) and v > now}
    data[name] = now + ttl
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(data), encoding='utf-8')
    os.replace(tmp, p)


class Observed:
    """Supervisor side: is this character observed now? Re-reads the file only when it changed."""
    def __init__(self, runtime, name, clock=time.time):
        self.path, self.name, self.clock = path(runtime), name, clock
        self.stamp, self.until = None, 0

    def __call__(self):
        try:
            st = self.path.stat()
            stamp = (st.st_mtime_ns, st.st_size)
            if stamp != self.stamp:
                self.stamp = stamp
                self.until = float(json.loads(self.path.read_text(encoding='utf-8')).get(self.name, 0))
        except (OSError, ValueError, TypeError, AttributeError):
            self.until = 0
        return self.clock() < self.until
