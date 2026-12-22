import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from scripts import fleet


def sample(t, connected=1):
    return {'type': 'sample', 't': t, 'connected': connected}


class Health(unittest.TestCase):
    def test_stale_or_disconnected_bots_are_not_in_game(self):
        ev = {'a': [sample(95)], 'b': [sample(50)], 'c': [sample(95), sample(99, 0)],
              'd': [], 'e': [sample(98), {'type': 'kill', 't': 98}, {'type': 'died', 't': 99}]}
        h = fleet.health(ev, 100)
        self.assertEqual((h['in_game'], h['kills']['e'], h['deaths']), (['a', 'e'], 1, 1))

    def test_together_share_drops_while_one_bot_is_missing(self):
        full = [sample(t) for t in range(0, 101, 5)]
        self.assertEqual(fleet.together_share({'a': full, 'b': full}, 0, 100), 1.0)
        half = [sample(t) for t in range(0, 41, 5)]
        self.assertLess(fleet.together_share({'a': full, 'b': half}, 0, 100), .7)
        self.assertIsNone(fleet.together_share({'a': full}, 100, 0))

    def test_parties_use_each_bots_last_state(self):
        def state(name, members):
            return {'type': 'party_state', 't': 0, 'joined': bool(members), 'party': name, 'members': members}
        self.assertEqual(fleet.parties({'nilo': [state('Nilo group', ['Nilo']), state('', [])],
                                        'bram': [state('Bram group', ['Bram', 'Lia'])]}), {'Bram group': ['Bram', 'Lia']})


class Launch(unittest.TestCase):
    def test_a_failed_launch_stops_the_bots_already_started(self):
        with tempfile.TemporaryDirectory() as d:
            runtime = Path(d)
            (runtime/'shared').mkdir()
            for bot in ('lia', 'bram'):
                (fleet.bot_dir(runtime, bot)/'observer').mkdir(parents=True)
            calls = []

            def step(rt, bot, command, *extra):
                calls.append((bot, command))
                registry = fleet.bot_dir(rt, bot)/'processes.json'
                if command == 'start':
                    if bot == 'bram':
                        raise RuntimeError('no login')
                    registry.write_text('{}')
                elif command == 'stop':
                    registry.unlink()
            with mock.patch.object(fleet, 'step', step), mock.patch.object(fleet.subprocess, 'Popen') as popen, \
                    redirect_stdout(io.StringIO()):
                report = fleet.fleet(runtime, ['lia', 'bram'], 60, 0, .5)
            self.assertIn(('lia', 'stop'), calls)
            self.assertNotIn(('bram', 'stop'), calls)
            popen.return_value.wait.assert_called()
            self.assertIn('no login', report['errors'][0])
            self.assertTrue(json.loads(next((runtime/'shared').glob('fleet-*.json')).read_text(encoding='utf-8'))['errors'])

    def test_refuses_a_bot_already_registered(self):
        with tempfile.TemporaryDirectory() as d:
            base = fleet.bot_dir(Path(d), 'lia')
            base.mkdir(parents=True)
            (base/'processes.json').write_text('{}')
            with self.assertRaises(SystemExit):
                fleet.fleet(Path(d), ['lia'], 60, 0, .5)


if __name__ == '__main__':
    unittest.main()
