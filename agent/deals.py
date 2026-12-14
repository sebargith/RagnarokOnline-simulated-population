"""R3 S5: per-bot journal of gifts, reconciled with the server's saved inventory (docs/R3_DESIGN.md).

Each bot keeps its own ledger and checks only its own side: a deal reported complete by r1_act must
show, in this client's counts, exactly -amount (giver) or +amount (receiver), and for a sale (E5) exactly
+zeny (seller) or -zeny (buyer); the server's saved inventory and zeny (rAthena saves both characters when
a trade commits) must match the client's after.
Anything else is 'ambiguous'; a 'pending' or 'ambiguous' deal blocks every new one until an operator
resolves it. The server read is a verifier: its result is never shown to the chat model.
"""
import re
import sqlite3
import subprocess
import time
from pathlib import Path

UNRESOLVED = ('pending', 'ambiguous')
NAME = re.compile(r'^[A-Za-z0-9 ]{1,23}$')


def server_count(runtime, char_name, item):
    """Saved (inventory count of one item, zeny) of one character (read-only query)."""
    if not NAME.match(char_name) or not isinstance(item, int):
        raise ValueError('bad character name or item')
    runtime = Path(runtime).resolve()
    query = ("SELECT COALESCE(SUM(i.amount),0), c.zeny FROM ragnarok.`char` c LEFT JOIN ragnarok.inventory i "
             f"ON i.char_id=c.char_id AND i.nameid={item} WHERE c.name='{char_name}' GROUP BY c.char_id, c.zeny")
    out = subprocess.check_output([str(runtime.parent/'vendor/mariadb/bin/mariadb.exe'),
                                   f'--defaults-file={runtime/"mariadb/root.ini"}', '--batch', '--skip-column-names',
                                   '--execute', query], text=True, timeout=5,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    count, zeny = (out.split() + ['0', '0'])[:2]
    return int(count), int(zeny)


def expected_after(role, before, amount):
    return before - amount if role == 'give' else before + amount


def expected_zeny(role, before, zeny):
    return before + zeny if role == 'give' else before - zeny


class DealLedger:
    def __init__(self, path, owner, clock=time.time):
        self.clock = clock
        self.db = sqlite3.connect(path)
        self.db.execute('CREATE TABLE IF NOT EXISTS meta(owner TEXT)')
        self.db.execute('CREATE TABLE IF NOT EXISTS deal(id TEXT PRIMARY KEY, peer TEXT, role TEXT, item INTEGER, '
                        'amount INTEGER, before INTEGER, after INTEGER, server INTEGER, status TEXT, '
                        'started REAL, ended REAL, note TEXT)')
        have = {r[1] for r in self.db.execute('PRAGMA table_info(deal)')}
        for column in ('zeny INTEGER DEFAULT 0', 'zeny_before INTEGER', 'zeny_after INTEGER', 'server_zeny INTEGER'):
            if column.split()[0] not in have:  # ledgers from S5 (gifts only)
                self.db.execute(f'ALTER TABLE deal ADD COLUMN {column}')
        row = self.db.execute('SELECT owner FROM meta').fetchone()
        if row is None:
            self.db.execute('INSERT INTO meta VALUES (?)', (owner,))
        elif row[0] != owner:
            self.db.close()
            raise ValueError(f'deal ledger belongs to {row[0]}, not {owner}')
        self.db.commit()

    def blocked(self):
        return self.db.execute('SELECT id, status FROM deal WHERE status IN (?, ?)', UNRESOLVED).fetchone()

    def begin(self, key, peer, role, item, amount, zeny=0):
        if self.blocked():
            raise RuntimeError('an unreconciled deal blocks every new one')
        self.db.execute('INSERT INTO deal(id, peer, role, item, amount, zeny, status, started) VALUES (?,?,?,?,?,?,?,?)',
                        (key, peer, role, item, amount, zeny, 'pending', self.clock()))
        self.db.commit()

    def get(self, key):
        keys = ('id', 'peer', 'role', 'item', 'amount', 'zeny', 'before', 'after', 'zeny_before', 'zeny_after', 'server',
                'server_zeny', 'status', 'started', 'ended', 'note')
        row = self.db.execute(f"SELECT {', '.join(keys)} FROM deal WHERE id=?", (key,)).fetchone()
        return dict(zip(keys, row)) if row else None

    def failed(self, key, before, after, error, started=True):
        """r1_act gave up: nothing may have moved. A request r1_act refused before starting the exchange (its
        failure carries no counts, e.g. 'peer too far') sent nothing to the server; a failed send may have."""
        d = self.get(key)
        if not d:
            return None
        refused = not started and not str(error).startswith('send')
        status = 'not_applied' if refused or (before is not None and before == after) else 'ambiguous'
        self._set(key, before=before, after=after, status=status, ended=self.clock(), note=str(error)[:200])
        return status

    def completed(self, key, before, after, zeny_before=None, zeny_after=None):
        """r1_act reports a complete deal: the client's counts (and zeny, for a sale) must show exactly this deal."""
        d = self.get(key)
        if not d:
            return None
        ok = before is not None and after == expected_after(d['role'], before, d['amount'])
        if d['zeny']:
            ok = ok and zeny_before is not None and zeny_after == expected_zeny(d['role'], zeny_before, d['zeny'])
        self._set(key, before=before, after=after, zeny_before=zeny_before, zeny_after=zeny_after, ended=self.clock(),
                  **({} if ok else {'status': 'ambiguous', 'note': 'client counts do not match the deal'}))
        return 'pending' if ok else 'ambiguous'

    def check_server(self, key, server, server_zeny=None):
        """The server's saved count (and zeny) after the deal; 'completed' once they equal the client's."""
        d = self.get(key)
        if not d or d['status'] != 'pending' or d['after'] is None:
            return d and d['status']
        self._set(key, server=server, server_zeny=server_zeny)
        if server == d['after'] and (not d['zeny'] or server_zeny == d['zeny_after']):
            self._set(key, status='completed')
            return 'completed'
        return 'pending'

    def give_up(self, key, note):
        d = self.get(key)
        if d and d['status'] == 'pending':
            self._set(key, status='ambiguous', note=note)

    def resolve(self, key, note):
        """Operator: mark a reviewed deal as resolved, unblocking new deals."""
        self._set(key, status='resolved', note=note)

    def _set(self, key, **fields):
        self.db.execute(f"UPDATE deal SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?", (*fields.values(), key))
        self.db.commit()

    def close(self):
        self.db.close()
