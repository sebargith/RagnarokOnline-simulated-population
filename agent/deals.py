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
    values = out.split()
    if len(values) != 2 or not all(value.isdecimal() for value in values):
        raise ValueError('expected exactly one saved inventory and Zeny balance')
    return int(values[0]), int(values[1])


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

    def failed(self, key, before, after, error, started=True, *, commit_attempted=None,
               zeny_before=None, zeny_after=None):
        """An unchanged balance after a final send can still be waiting for server packets."""
        d = self.get(key)
        if not d:
            return None
        refused = not started and not str(error).startswith('send')
        cancelled = (type(commit_attempted) is int and commit_attempted == 0
                     and before is not None and before == after and zeny_before is not None and zeny_before == zeny_after)
        status = 'not_applied' if refused or cancelled else 'ambiguous'
        self._set(key, before=before, after=after, zeny_before=zeny_before, zeny_after=zeny_after,
                  status=status, ended=self.clock(), note=str(error)[:200])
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

    def recover(self, saved, read_results=None):
        """Once before login, verify the only pending exchange. Never issue or retry a request.

        completed() journals both balances before verification. If the supervisor died
        earlier, only a unique matching r1_act completion can supply those observations.
        A missing result or an unchanged balance alone cannot prove a refusal.
        """
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            rows = self.db.execute('SELECT id FROM deal WHERE status IN (?, ?) LIMIT 2', UNRESOLVED).fetchall()
            if not rows:
                return {'status': 'clear'}
            if len(rows) != 1:
                return {'status': 'blocked', 'reason': 'multiple unresolved deals'}
            key = rows[0][0]
            d = self.get(key)
            if d['status'] == 'ambiguous':
                return {'id': key, 'status': 'ambiguous', 'reason': d['note'] or 'operator review required'}

            def finish(status, reason, **fields):
                self._set(key, status=status, note=reason, **fields)
                return {'id': key, 'status': status, 'reason': reason}

            if (d['role'] not in ('give', 'receive') or not d['peer'] or not key
                    or type(d['item']) is not int or d['item'] <= 0
                    or type(d['amount']) is not int or not 1 <= d['amount'] <= 3
                    or type(d['zeny']) is not int or not 0 <= d['zeny'] <= 1000
                    or not isinstance(d['started'], (float, int)) or d['started'] > self.clock()):
                return finish('ambiguous', 'invalid deal terms')
            counts = ('before', 'after', 'zeny_before', 'zeny_after')
            observed = {}
            if d['ended'] is None:
                # The id contains a wrapping timestamp. Bound the match to this attempt.
                events = read_results(d['started']) if read_results else ()
                hits = [e for e in events if e.get('type') in ('act_done', 'act_failed') and e.get('id') == key]
                expected = {'type': 'act_done', 'result': 'complete', 'action': 'deal_' + d['role'],
                            **{k: d[k] for k in ('peer', 'item', 'amount', 'zeny')}}
                if (len(hits) != 1 or any(hits[0].get(k) != v for k, v in expected.items())
                        or not isinstance(hits[0].get('t'), (float, int))
                        or not d['started'] <= hits[0]['t'] <= min(self.clock(), d['started'] + 120)
                        or any(d[k] is not None for k in counts)):
                    return finish('ambiguous', 'missing or conflicting deal completion')
                observed = {k: hits[0].get(k) for k in counts}
                observed['ended'] = hits[0]['t']
                d.update(observed)
            if (not isinstance(d['ended'], (float, int)) or not d['started'] <= d['ended'] <= self.clock()
                    or any(type(d[k]) is not int or d[k] < 0 for k in counts)
                    or d['after'] != expected_after(d['role'], d['before'], d['amount'])
                    or d['zeny_after'] != expected_zeny(d['role'], d['zeny_before'], d['zeny'])):
                return finish('ambiguous', 'item or Zeny delta does not match', **observed)
            try:
                count, zeny = saved(d['item'])
            except (OSError, subprocess.SubprocessError, TypeError, ValueError):
                return finish('ambiguous', 'saved inventory or Zeny unavailable', **observed)
            observed.update(server=count, server_zeny=zeny)
            if type(count) is not int or type(zeny) is not int or (count, zeny) != (d['after'], d['zeny_after']):
                return finish('ambiguous', 'saved inventory or Zeny differs', **observed)
            return finish('completed', 'verified on startup', **observed)

    def resolve(self, key, note):
        """Operator: mark a reviewed deal as resolved, unblocking new deals."""
        self._set(key, status='resolved', note=note)

    def _set(self, key, **fields):
        self.db.execute(f"UPDATE deal SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?", (*fields.values(), key))
        self.db.commit()

    def close(self):
        self.db.close()
