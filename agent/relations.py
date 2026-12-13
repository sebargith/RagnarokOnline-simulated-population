"""R3 relationship memory of one bot (docs/R3_DESIGN.md, piece 4).

One SQLite file per bot, inside that bot's own runtime directory: counters per other identity
(times seen, messages in/out, conversations, helps and deals) and what the other *said*, kept as
reported claims with their source, never as facts. A bot never opens another bot's file:
the path comes from its own runtime directory only.
"""
import sqlite3
import time

COUNTERS = ('seen', 'messages_in', 'messages_out', 'conversations', 'helps_given', 'helps_received',
            'deals_ok', 'deals_failed')
CLAIMS_KEPT = 40


class Relations:
    def __init__(self, path, owner, clock=time.time):
        self.owner, self.clock = owner, clock
        self.db = sqlite3.connect(str(path))
        self.db.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)')
        row = self.db.execute("SELECT value FROM meta WHERE key='owner'").fetchone()
        if row and row[0] != owner:
            self.db.close()
            raise ValueError(f'relationship memory of {row[0]}, not {owner}')
        self.db.execute("INSERT OR IGNORE INTO meta VALUES ('owner', ?)", (owner,))
        self.db.execute('CREATE TABLE IF NOT EXISTS relation (peer TEXT PRIMARY KEY, '
                        + ', '.join(f'{c} INTEGER NOT NULL DEFAULT 0' for c in COUNTERS)
                        + ', first_seen REAL, last_seen REAL, note TEXT NOT NULL DEFAULT "")')
        self.db.execute('CREATE TABLE IF NOT EXISTS claim (seq INTEGER PRIMARY KEY, peer TEXT, text TEXT, '
                        'channel TEXT, t REAL)')
        self.db.commit()

    def bump(self, peer, counter, n=1):
        if counter not in COUNTERS:
            raise ValueError(f'unknown counter {counter}')
        now = self.clock()
        self.db.execute('INSERT OR IGNORE INTO relation (peer, first_seen, last_seen) VALUES (?, ?, ?)', (peer, now, now))
        self.db.execute(f'UPDATE relation SET {counter} = {counter} + ?, last_seen = ? WHERE peer = ?', (n, now, peer))
        self.db.commit()

    def heard(self, peer, text, channel):
        """What the peer said: a reported claim with its source, never a fact."""
        self.db.execute('INSERT INTO claim (peer, text, channel, t) VALUES (?, ?, ?, ?)',
                        (peer, text[:240], channel, self.clock()))
        self.db.execute('DELETE FROM claim WHERE peer = ? AND seq NOT IN '
                        '(SELECT seq FROM claim WHERE peer = ? ORDER BY seq DESC LIMIT ?)', (peer, peer, CLAIMS_KEPT))
        self.db.commit()

    def summary(self, peer):
        """What the prompt may use about this peer: own counters and the last few reported claims."""
        row = self.db.execute('SELECT ' + ', '.join(COUNTERS) + ', first_seen, last_seen, note FROM relation '
                              'WHERE peer = ?', (peer,)).fetchone()
        if not row:
            return {'peer': peer, 'known': False}
        out = {'peer': peer, 'known': True, **dict(zip(COUNTERS, row[:len(COUNTERS)]))}
        out['days_known'] = round((self.clock() - row[len(COUNTERS)]) / 86400, 1)
        if row[-1]:
            out['note'] = row[-1]
        claims = self.db.execute('SELECT text FROM claim WHERE peer = ? ORDER BY seq DESC LIMIT 3', (peer,)).fetchall()
        out['recently_said_by_them'] = [c[0] for c in reversed(claims)]
        return out

    def close(self):
        self.db.close()
