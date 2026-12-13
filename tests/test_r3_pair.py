"""R3 test tooling: meeting point (run_r1 set_meet / translate meet) and pair goals (scripts/r3_pair.py)."""
import json
import tempfile
import time
import unittest
from pathlib import Path

from scripts import build_r1_profile, r3_pair, run_r1

ROOT = Path(__file__).resolve().parents[1]


class Meet(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runtime = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_set_validate_expire_and_clear(self):
        meet = run_r1.set_meet(self.runtime, 'prt_fild08:280:255:5', 60)
        self.assertEqual((meet['map'], meet['x'], meet['y'], meet['radius']), ('prt_fild08', 280, 255, 5))
        self.assertEqual(run_r1.active_meet(self.runtime)['map'], 'prt_fild08')
        for bad in ('prt_fild08:280', 'nowhere:1:1', 'prt_fild08:280:255:30'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                run_r1.set_meet(self.runtime, bad, 60)
        data = json.loads(run_r1.meet_path(self.runtime).read_text(encoding='utf-8'))
        data['until'] = time.time() - 1
        run_r1.meet_path(self.runtime).write_text(json.dumps(data), encoding='utf-8')
        self.assertIsNone(run_r1.active_meet(self.runtime))
        run_r1.set_meet(self.runtime, None, 0)
        self.assertFalse(run_r1.meet_path(self.runtime).exists())

    def test_translate_keeps_hunting_inside_the_box(self):
        policy = json.loads((ROOT/'config/r1-policy.json').read_text(encoding='utf-8'))
        policy = run_r1.with_field(policy, 'prt_fild08')
        tables = build_r1_profile.load_tables()
        meet = {'map': 'prt_fild08', 'x': 280, 'y': 255, 'radius': 5}
        c = build_r1_profile.translate(policy, tables, {}, None, meet)['config']
        self.assertEqual((c['lockMap'], c['lockMap_x'], c['lockMap_y'], c['lockMap_randX'], c['attackAuto']),
                         ('prt_fild08', '280', '255', '5', '2'))
        with self.assertRaises(ValueError):
            build_r1_profile.translate(policy, tables, {}, None, dict(meet, map='prt_fild01'))


class Goals(unittest.TestCase):
    def chat(self, speaker):
        return {'type': 'chat', 'speaker': speaker, 't': 1}

    def test_greeted_needs_both_directions(self):
        self.assertFalse(r3_pair.greeted({'tarin': [self.chat('Nilo')], 'nilo': []})[0])
        self.assertFalse(r3_pair.greeted({'tarin': [self.chat('Visitor')], 'nilo': [self.chat('Tarin')]})[0])
        ok, sent = r3_pair.greeted({'tarin': [self.chat('Nilo'), {'type': 'act_done', 't': 1}],
                                    'nilo': [self.chat('Tarin')]})
        self.assertTrue(ok)
        self.assertEqual(sent, {'tarin': 1, 'nilo': 0})

    def test_conversation_needs_both_sides_and_settling(self):
        def said(t, text):
            return {'type': 'act_done', 't': t, 'text': text}
        tarin = [said(1, 'Hi'), self.chat('Nilo'), said(5, 'ok'), self.chat('Nilo')]
        nilo = [self.chat('Tarin'), said(3, 'hey'), self.chat('Tarin'), said(7, 'bye')]
        ok, d = r3_pair.conversation({'tarin': tarin, 'nilo': nilo}, now=10)
        self.assertFalse(ok)                      # last line 3 s ago: not settled yet
        ok, d = r3_pair.conversation({'tarin': tarin, 'nilo': nilo}, now=30)
        self.assertTrue(ok)
        self.assertEqual((d['lines'], d['within_max_turns'], d['transcript'][0]), (4, True, 'Tarin: Hi'))
        self.assertFalse(r3_pair.conversation({'tarin': tarin[:2], 'nilo': nilo}, now=30)[0])


if __name__ == '__main__':
    unittest.main()
