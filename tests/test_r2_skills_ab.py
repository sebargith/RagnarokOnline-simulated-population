"""R2 A/B driver: crossover arms and per-arm totals."""
import unittest

from scripts import r2_skills_ab as ab


class AB(unittest.TestCase):
    def test_crossover(self):
        self.assertEqual([[ab.arm(i, leg) for leg in range(2)] for i in range(2)],
                         [['skills', 'control'], ['control', 'skills']])

    def test_totals_per_bot_and_arm(self):
        legs = [{'bots': {'tarin': {'arm': 'skills', 'span_s': 1800, 'kills': 100, 'base_exp': 900, 'job_exp': 600,
                                    'skills': {'uses': {'5': 40}, 'no_sp_loops': 0}, 'deaths': []}}},
                {'bots': {'tarin': {'arm': 'skills', 'span_s': 1800, 'kills': 50, 'base_exp': 100, 'job_exp': 0,
                                    'skills': None, 'deaths': [{}]},
                          'nilo': {'arm': 'control', 'span_s': 0}}}]
        t = ab.totals(legs)
        self.assertEqual(t['tarin']['skills'], {'span_s': 3600, 'kills': 150, 'base_exp': 1000, 'job_exp': 600,
                                                'skill_uses': 40, 'no_sp_loops': 0, 'deaths': 1, 'kills_per_h': 150,
                                                'base_exp_per_h': 1000, 'job_exp_per_h': 600})
        self.assertNotIn('nilo', t)  # a leg with no time counts nothing


if __name__ == '__main__':
    unittest.main()
