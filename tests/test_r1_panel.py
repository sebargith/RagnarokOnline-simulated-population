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


if __name__ == '__main__':
    unittest.main()
