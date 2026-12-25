import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.simulate_life import simulate


class Simulation(unittest.TestCase):
    def test_reproducible_independent_parties(self):
        small = simulate()
        self.assertEqual(small, simulate())
        self.assertNotEqual(small['totals'], simulate(seed=2)['totals'])
        large = simulate(bots=9)
        self.assertEqual(small['actors'], large['actors'][:4])
        self.assertNotIn('join', large['actors'][-1])
        self.assertGreater(small['totals']['join'], 0)
        self.assertGreater(small['totals']['goal_reached'], 0)
        times = [e['t'] for e in large['first_events']]
        self.assertEqual(times, sorted(times))
        self.assertLessEqual(len(times), 100)

    def test_arrival_follows_departure_and_time_is_conserved(self):
        result = simulate()
        events = result['first_events']
        first = next(e for e in events if e['event'] == 'break_started')
        arrived = next(e for e in events if e['event'] == 'arrived' and e['bot'] == first['bot']
                       and e['t'] > first['t'])
        self.assertEqual(arrived['t'] - first['t'], 60)
        for row in result['actors']:
            self.assertEqual(sum(row.get(k, 0) for k in ('travel_s', 'field_s', 'paused_s')), 14400)
            self.assertEqual(row['start'], row.get('end', 0) + row['active_at_cutoff'])

    def test_busy_retries_without_fabricating_arrivals(self):
        result = simulate(scenario='busy')
        for row in result['actors']:
            self.assertEqual(row['rejected'], 1)
            self.assertGreater(row['arrived'], 0)
            self.assertNotIn('overlap', row)
        events = result['first_events']
        for row in result['actors']:
            own = [e for e in events if e['bot'] == row['bot']]
            rejected = next(e for e in own if e['event'] == 'rejected')
            start = next(e for e in own if e['event'] == 'start')
            self.assertGreaterEqual(start['t'] - rejected['t'], 3)

    def test_human_party_disables_afk(self):
        self.assertGreater(simulate()['totals']['afk_started'], 0)
        totals = simulate(scenario='human')['totals']
        self.assertNotIn('afk_started', totals)
        self.assertGreater(totals['invite'], 0)

    def test_missing_end_expires_without_fabricating_success(self):
        short = simulate(hours=1, scenario='lost-end')
        self.assertEqual(short['status'], 'inconclusive')
        report = simulate(scenario='lost-end')
        self.assertEqual(report['status'], 'ok')
        for row in report['actors']:
            self.assertEqual(row['lost'], 1)
            self.assertEqual(row['recovered'], 1)
            self.assertGreater(row['start'], 1)
            self.assertEqual(row['start'], row.get('end', 0) + 1 + row['active_at_cutoff'])

    def test_bounds(self):
        for args in (dict(bots=0), dict(hours=25), dict(party_size=11), dict(scenario='unknown')):
            with self.assertRaises(ValueError):
                simulate(**args)

    def test_plans_count_only_observed_successes(self):
        report = simulate(bots=12, scenario='goals')
        self.assertEqual(report['status'], 'ok')
        t = report['totals']
        self.assertEqual(t['completed_job'], 12)
        self.assertGreater(t['replaced'], 0)
        self.assertGreater(t['synthetic_purchase'], 0)
        self.assertEqual(t['completed_gear'], t['synthetic_purchase'])
        self.assertEqual(t['goal_reached'], t['completed_job'] + t['completed_level'] + t['completed_gear'])
        for row in report['actors']:
            if row.get('alternative_observed'):
                self.assertNotIn('completed_gear', row)
