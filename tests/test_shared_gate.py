"""R3 S0: inference limits shared across supervisor processes (inference/shared_gate.py)."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from inference.openai_compat import QuotaExceeded
from inference.roles import build_role, load_roles
from inference.shared_gate import RESERVE_TOKENS, SharedGate

ROOT = Path(__file__).resolve().parents[1]


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class Cloud(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.clock = Clock()
        self.path = Path(self.dir.name)/'shared/inference.sqlite'

    def gate(self, budget=8_500):
        return SharedGate(self.path, budget, cloud_cooldown_s=300, clock=self.clock)

    def test_spend_is_shared_between_gates_and_resets_each_utc_day(self):
        a, b = self.gate(), self.gate()  # two supervisors, one file
        call = a.cloud(lambda *x: {'content': '{}', 'prompt_eval_count': 6000, 'eval_count': 1000})
        call()
        self.assertEqual(b.status()['cloud_tokens_today'], 7000)
        with self.assertRaises(QuotaExceeded):  # 7000 + reserve > 8500
            b.cloud(lambda *x: self.fail('must not be sent'))()
        self.clock.t += 86_400
        self.assertEqual(b.status()['cloud_tokens_today'], 0)
        b.cloud(lambda *x: {'content': '{}'})()  # no usage reported: counts the reserve
        self.assertEqual(a.status()['cloud_tokens_today'], RESERVE_TOKENS)

    def test_a_429_cools_down_every_supervisor(self):
        a, b = self.gate(), self.gate()

        def limited(*x):
            raise QuotaExceeded('HTTP 429')
        with self.assertRaises(QuotaExceeded):
            a.cloud(limited)()
        with self.assertRaises(QuotaExceeded):
            b.cloud(lambda *x: self.fail('must not be sent during the cooldown'))()
        self.clock.t += 301
        self.assertEqual(b.cloud(lambda *x: {'content': 'ok'})()['content'], 'ok')


HOLD = r'''
import sys, time
sys.path.insert(0, sys.argv[1])
from inference.shared_gate import SharedGate
gate = SharedGate(sys.argv[2], 1000)
with gate.local_slot():
    print('held', flush=True)
    time.sleep(float(sys.argv[3]))
'''


class Local(unittest.TestCase):
    def test_one_local_request_at_a_time_across_processes(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'inference.sqlite'
            other = subprocess.Popen([sys.executable, '-c', HOLD, str(ROOT), str(path), '1.5'],
                                     stdout=subprocess.PIPE, text=True)
            self.assertEqual(other.stdout.readline().strip(), 'held')
            gate = SharedGate(path, 1000, local_wait_s=0.3)
            with self.assertRaises(TimeoutError):
                gate.local(lambda *x: self.fail('must wait for the other process'))()
            gate.local_wait_s = 10
            started = time.monotonic()
            self.assertEqual(gate.local(lambda *x: 'mine')(), 'mine')
            self.assertGreater(time.monotonic() - started, 0.3)  # waited for the release
            other.wait(10)
            other.stdout.close()

    def test_slot_is_released_after_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            gate = SharedGate(Path(d)/'inference.sqlite', 1000, local_wait_s=0.5)

            def boom(*x):
                raise ConnectionError('down')
            with self.assertRaises(ConnectionError):
                gate.local(boom)()
            self.assertEqual(gate.local(lambda *x: 'again')(), 'again')


class Wiring(unittest.TestCase):
    def test_configured_and_wrapping_each_provider(self):
        doc = load_roles()
        self.assertGreater(doc['shared_gate']['cloud_daily_tokens'], 0)
        calls = []

        class Gate:
            def cloud(self, t):
                calls.append('cloud')
                return t

            def local(self, t):
                calls.append('local')
                return t
        doc['key_file'] = None
        role = build_role('planner', doc, environ={'GROQ_API_KEY': 'k'}, gate=Gate())
        self.addCleanup(role.close)
        self.assertEqual(calls, ['cloud', 'local'])  # Groq primary, Gemma fallback


if __name__ == '__main__':
    unittest.main()
