"""Test characters: stats and skills spent along the build, legal costs, class policy."""
import unittest

from scripts import create_test_character as t
from scripts import build_r1_profile as r1


class Spend(unittest.TestCase):
    def test_stats_follow_build_with_pre_renewal_costs(self):
        stats, left = t.spend_stats(48, [['str', 10]])
        self.assertEqual((stats['str'], left), (10, 48 - 9 * 2))
        stats, left = t.spend_stats(30, [['dex', 12]])  # 1->11: 10 x 2, 11->12: 3
        self.assertEqual((stats['dex'], left), (12, 7))

    def test_skills_only_for_the_class_within_points(self):
        build = r1.load_tables()['builds']['novice-acolyte']['skills']
        skills, left = t.spend_skills(19, build, 'AL_')
        self.assertEqual(skills, {'NV_BASIC': 9, 'AL_HEAL': 5, 'AL_DP': 5, 'AL_BLESSING': 6, 'AL_INCAGI': 3})
        self.assertEqual(left, 0)

    def test_policy_has_class_rules_and_no_bash(self):
        p = t.policy('bram', {'job': 'Archer'})
        ids = [r['id'] for r in p['rules']]
        self.assertNotIn('skill_bash', ids)
        self.assertIn('skill_double', ids)
        self.assertEqual(p['identity'], 'Bram')
        self.assertIn(1750, next(r for r in p['rules'] if r['id'] == 'sell_loot')['do']['keep'])


if __name__ == '__main__':
    unittest.main()
