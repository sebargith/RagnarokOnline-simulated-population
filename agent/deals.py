"""R3 S5: per-bot journal of gifts, reconciled with the server's saved inventory (docs/R3_DESIGN.md).

Each bot keeps its own ledger and checks only its own side: a deal reported complete by r1_act must
show, in this client's counts, exactly -amount (giver) or +amount (receiver), and the server's saved
inventory (rAthena saves both inventories when a trade commits) must match the client's count after.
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
    """Saved inventory count of one item for one character (read-only query)."""
    if not NAME.match(char_name) or not isinstance(item, int):
        raise ValueError('bad character name or item')
    runtime = Path(runtime).resolve()
    query = ("SELECT COALESCE(SUM(i.amount),0) FROM ragnarok.`char` c LEFT JOIN ragnarok.inventory i "
             f"ON i.char_id=c.char_id AND i.nameid={item} WHERE c.name='{char_name}'")
    out = subprocess.check_output([str(runtime.parent/'vendor/mariadb/bin/mariadb.exe'),
                                   f'--defaults-file={runtime/"mariadb/root.ini"}', '--batch', '--skip-column-names',
                                   '--execute', query], text=True, timeout=5,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return int(out.strip() or 0)


def expected_after(role, before, amount):
    return before - amount if role == 'give' else before + amount


class DealLedger:
    def __init__(self, path, owner, clock=time.time):
        self.clock = clock
        self.db = sqlite3.connect(path)
        self.db.execute('CREATE TABLE IF NOT EXISTS meta(owner TEXT)')
        self.db.execute('CREATE TABLE IF NOT EXISTS deal(id TEXT PRIMARY KEY, peer TEXT, role TEXT, item INTEGER, '
                        'amount INTEGER, before INTEGER, after INTEGER, server INTEGER, status TEXT, '
                        'started REAL, ended REAL, note TEXT)')
        row = self.db.execute('SELECT owner FROM meta').fetchone()
        if row is None:
            self.db.execute('INSERT INTO meta VALUES (?)', (owner,))
        elif row[0] != owner:
            self.db.close()
            raise ValueError(f'deal ledger belongs to {row[0]}, not {owner}')
        self.db.commit()

    def blocked(self):
        return self.db.execute('SELECT id, status FROM deal WHERE status IN (?, ?)', UNRESOLVED).fetchone()

    def begin(self, key, peer, role, item, amount):
        if self.blocked():
            raise RuntimeError('an unreconciled deal blocks every new one')
        self.db.execute('INSERT INTO deal(id, peer, role, item, amount, status, started) VALUES (?,?,?,?,?,?,?)',
                        (key, peer, role, item, amount, 'pending', self.clock()))
        self.db.commit()

    def get(self, key):
        row = self.db.execute('SELECT id, peer, role, item, amount, before, after, server, status, started, ended, note '
                              'FROM deal WHERE id=?', (key,)).fetchone()
        keys = ('id', 'peer', 'role', 'item', 'amount', 'before', 'after', 'server', 'status', 'started', 'ended', 'note')
        return dict(zip(keys, row)) if row else None

    def failed(self, key, before, after, error):
        """r1_act gave up: nothing may have moved."""
        d = self.get(key)
        if not d:
            return None
        status = 'not_applied' if before is not None and before == after else 'ambiguous'
        self._set(key, before=before, after=after, status=status, ended=self.clock(), note=str(error)[:200])
        return status

    def completed(self, key, before, after):
        """r1_act reports a complete deal: the client's counts must show exactly this deal."""
        d = self.get(key)
        if not d:
            return None
        ok = before is not None and after == expected_after(d['role'], before, d['amount'])
        self._set(key, before=before, after=after, ended=self.clock(),
                  **({} if ok else {'status': 'ambiguous', 'note': 'client counts do not match the deal'}))
        return 'pending' if ok else 'ambiguous'

    def check_server(self, key, server):
        """The server's saved count after the deal; 'completed' once it equals the client's."""
        d = self.get(key)
        if not d or d['status'] != 'pending' or d['after'] is None:
            return d and d['status']
        self._set(key, server=server)
        if server == d['after']:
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
