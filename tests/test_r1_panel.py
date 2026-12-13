"""R1 panel: incremental, read-only reading of the observer's events."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from scripts import r1_panel


class ReadFrom(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name)/'events.jsonl'

    def write(self, *events, partial=''):
        with self.path.open('a', encoding='utf-8') as f:
            f.write(''.join(json.dumps(e) + '\n' for e in events) + partial)

    def test_only_new_complete_lines(self):
        self.write({'t': 1, 'type': 'a'}, {'t': 2, 'type': 'b'}, partial='{"t": 3, "ty')
        offset, events = r1_panel.read_from(self.path, -1)
        self.assertEqual([e['type'] for e in events], ['a', 'b'])
        with self.path.open('a', encoding='utf-8') as f:
            f.write('pe": "c"}\n')
        offset, events = r1_panel.read_from(self.path, offset)
        self.assertEqual([e['type'] for e in events], ['c'])
        self.assertEqual(r1_panel.read_from(self.path, offset), (offset, []))

    def test_first_load_starts_near_the_end(self):
        self.write(*({'t': i, 'type': 'old'} for i in range(200)))
        self.write({'t': 999, 'type': 'last'})
        with mock.patch.object(r1_panel, 'FIRST_BYTES', 120):
            offset, events = r1_panel.read_from(self.path, -1)
        self.assertEqual(events[-1]['type'], 'last')
        self.assertLess(len(events), 5)  # the cut first line is skipped, not misread
        self.assertEqual(offset, self.path.stat().st_size)

    def test_rotated_file_starts_over_and_missing_file_is_empty(self):
        self.write({'t': 1, 'type': 'a'})
        self.assertEqual(r1_panel.read_from(self.path, 10**9)[1][0]['type'], 'a')
        self.assertEqual(r1_panel.read_from(Path(self.dir.name)/'none.jsonl', -1), (0, []))



class Session(unittest.TestCase):
    def test_session_starts_at_the_last_in_game_after_a_gap(self):
        ev = [{'t': 0, 'type': 'in_game'}, {'t': 10, 'type': 'sample'}, {'t': 20, 'type': 'in_game'},  # reconnect
              {'t': 1000, 'type': 'in_game'}, {'t': 1005, 'type': 'kill'}]
        self.assertEqual(r1_panel.session(ev), ev[3:])
        self.assertEqual(r1_panel.session(ev[:3]), ev[:3])

    def test_monsters_merge_across_gear_sets_weighted_by_measured_kills(self):
        rows = [{'name': 'Poring', 'name_id': 1002, 'kills': 3, 'measured': 3, 'ttk_s_median': 2.0, 'hits_per_kill': 2,
                 'miss_rate': 0, 'dmg_taken_per_kill': 0},
                {'name': 'Poring', 'name_id': 1002, 'kills': 1, 'measured': 1, 'ttk_s_median': 6.0, 'hits_per_kill': 6,
                 'miss_rate': 0, 'dmg_taken_per_kill': 4},
                {'name': 'Lunatic', 'name_id': 1063, 'kills': 9, 'measured': 0, 'ttk_s_median': None,
                 'hits_per_kill': None, 'miss_rate': None, 'dmg_taken_per_kill': None}]
        merged = r1_panel.merge_monsters(rows)
        self.assertEqual([m['name'] for m in merged], ['Lunatic', 'Poring'])
        self.assertEqual((merged[1]['kills'], merged[1]['ttk_s_median'], merged[1]['dmg_taken_per_kill']), (4, 3.0, 1.0))
        self.assertIsNone(merged[0]['ttk_s_median'])


class Field(unittest.TestCase):
    def test_reads_the_pinned_field_file_and_refuses_paths(self):
        if not (r1_panel.FIELDS/'prontera.fld2.gz').exists():
            self.skipTest('OpenKore fields unavailable')
        f = r1_panel.field('prontera')
        import base64
        self.assertEqual(len(base64.b64decode(f['cells'])), f['w'] * f['h'])
        for bad in ('../secrets', 'a/b', 'c:x', 'prontera.fld2', '', 'no_such_map'):
            self.assertIsNone(r1_panel.field(bad), bad)


class Live(unittest.TestCase):
    def test_asks_for_frames_and_returns_the_newest(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            self.assertEqual(r1_panel.live(base), {})  # no observer dir: nothing is created
            (base/'observer').mkdir()
            self.assertEqual(r1_panel.live(base), {})
            self.assertTrue((base/'observer/live.want').exists())
            (base/'observer/live.json').write_text(json.dumps({'t': 1, 'map': 'prontera'}))
            frame = r1_panel.live(base)
            self.assertEqual(frame['map'], 'prontera')
            self.assertGreater(frame['age_s'], 0)


if __name__ == '__main__':
    unittest.main()


class Route(unittest.TestCase):
    def test_stays_in_order_with_kills_and_activity(self):
        from scripts.r1_panel import route
        s = lambda t, m, **k: {'type': 'sample', 'connected': True, 't': t, 'map': m, 'ai': k.get('ai', []),
                               'sitting': k.get('sitting', False), 'dead': False}
        events = [s(0, 'prontera', ai=['buyAuto']), s(10, 'prontera', ai=['buyAuto']), s(20, 'f1'),
                  {'type': 'kill', 't': 25}, s(30, 'f1'), {'type': 'kill', 't': 31}, s(40, 'f1', sitting=True),
                  s(50, 'f2'), s(60, 'f1')]
        out = route(events, {'f1'}, {'buyAuto'})
        self.assertEqual([(r['map'], r['s'], r['kills'], r['activity']) for r in out],
                         [('prontera', 20, 0, 'supply'), ('f1', 30, 2, 'hunt'), ('f2', 10, 0, 'travel'), ('f1', 0, 0, 'travel')])
