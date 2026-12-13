"""Inference limits shared by every supervisor process on this machine (R3 step S0).

Each supervisor runs its own RoleService, so per-process queues and cooldowns do not
see each other. This gate wraps the transports that build_role creates:

- cloud (Groq): one daily token budget and one cooldown after a 429, kept in a small
  SQLite file, so two bots neither double the spend nor keep hitting the limit;
- local (Ollama): one request at a time across processes (a lock file), because the
  planner fallback and the chat of every bot share one loaded model.

A refusal raises like a transport failure (QuotaExceeded or TimeoutError): the caller's
BoundedInference opens its circuit and RoleService degrades to the fallback, or to the
local policy, exactly as for a real provider error. No service, port or network.
"""
from contextlib import contextmanager
import datetime
import os
from pathlib import Path
import sqlite3
import time

from inference.openai_compat import QuotaExceeded

RESERVE_TOKENS = 2000  # a request is refused if the budget cannot cover a typical one


class SharedGate:
    def __init__(self, path, cloud_daily_tokens, cloud_cooldown_s=300, local_wait_s=150, clock=time.time):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.budget, self.cooldown_s, self.local_wait_s, self.clock = (
            int(cloud_daily_tokens), cloud_cooldown_s, local_wait_s, clock)
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value REAL)')

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            yield db
        except BaseException:
            if db.in_transaction:
                db.execute('ROLLBACK')
            raise
        finally:
            db.close()

    def _day(self):
        return float(datetime.datetime.fromtimestamp(self.clock(), datetime.timezone.utc).strftime('%Y%m%d'))

    def _state(self, db):
        rows = dict(db.execute('SELECT key, value FROM state').fetchall())
        if rows.get('day') != self._day():  # a new UTC day resets the spend, not the cooldown
            rows.update(day=self._day(), cloud_tokens=0)
            db.executemany('INSERT OR REPLACE INTO state VALUES (?, ?)',
                           [('day', rows['day']), ('cloud_tokens', 0)])
        return rows

    def status(self):
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            rows = self._state(db)
            db.execute('COMMIT')
        until = rows.get('cloud_cooldown_until', 0)
        return {'cloud_tokens_today': int(rows.get('cloud_tokens', 0)), 'cloud_daily_tokens': self.budget,
                'cloud_cooldown_s': max(0, round(until - self.clock()))}

    def admit_cloud(self):
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            rows = self._state(db)
            db.execute('COMMIT')
        if self.clock() < rows.get('cloud_cooldown_until', 0):
            raise QuotaExceeded('shared cloud cooldown after a 429')
        if rows.get('cloud_tokens', 0) + RESERVE_TOKENS > self.budget:
            raise QuotaExceeded('shared daily cloud token budget spent')

    def record_cloud(self, result=None, quota_hit=False):
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            rows = self._state(db)
            if quota_hit:
                db.execute('INSERT OR REPLACE INTO state VALUES (?, ?)',
                           ('cloud_cooldown_until', self.clock() + self.cooldown_s))
            if result:
                used = (result.get('prompt_eval_count') or 0) + (result.get('eval_count') or 0)
                db.execute('INSERT OR REPLACE INTO state VALUES (?, ?)',
                           ('cloud_tokens', rows.get('cloud_tokens', 0) + (used or RESERVE_TOKENS)))
            db.execute('COMMIT')

    def cloud(self, transport):
        def gated(*args, **kwargs):
            self.admit_cloud()
            try:
                result = transport(*args, **kwargs)
            except QuotaExceeded:
                self.record_cloud(quota_hit=True)
                raise
            self.record_cloud(result)
            return result
        return gated

    @contextmanager
    def local_slot(self):
        lock = self.path.with_name('local-model.lock')
        fd = os.open(lock, os.O_RDWR | os.O_CREAT)
        deadline = time.monotonic() + self.local_wait_s
        try:
            while not _try_lock(fd):
                if time.monotonic() >= deadline:
                    raise TimeoutError('local model busy with another supervisor')
                time.sleep(0.2)
            try:
                yield
            finally:
                _unlock(fd)
        finally:
            os.close(fd)

    def local(self, transport):
        def gated(*args, **kwargs):
            with self.local_slot():
                return transport(*args, **kwargs)
        return gated


if os.name == 'nt':
    import msvcrt

    def _try_lock(fd):
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def _unlock(fd):
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _try_lock(fd):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def _unlock(fd):
        fcntl.flock(fd, fcntl.LOCK_UN)
