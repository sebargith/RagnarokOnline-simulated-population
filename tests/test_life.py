import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent import life
from agent.life import Life
from agent.social import trade_line

TEAM = ['Tarin', 'Nilo', 'Bram', 'Lia']


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


class LifeTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.clock = Clock()

    def make(self, name='Lia', **kw):
        return Life(name, Path(self.dir.name)/f'{name}.json', TEAM, clock=self.clock, **kw)

    def sample(self, l, **kw):
        l.note({'type': 'sample', 't': self.clock.t, 'connected': 1, 'map': 'f', 'hp': 90, 'hp_max': 100, 'zeny': 10,
                'level': {'base': 20, 'exp': 0, 'exp_max': 100}, 'inventory': {'501': 1}, 'ai': [], **kw})

    def ready(self, name='Lia', **needs):
        l = self.make(name)
        self.sample(l)
        l.started, l.todo = 0, []
        l.state.update(needs)
        return l

    def run_all(self, l, seconds=10):
        """Every request in the next seconds, each done at once."""
        got = []
        for _ in range(seconds):
            r = l.next(self.clock.t, 'f')
            if r:
                got.append(r)
                l.result(r, True, '', self.clock.t)
            self.clock.t += 1
        return got

    def test_missing_end_after_arrival_expires_even_for_afk(self):
        l = self.ready(afk=1)
        self.run_all(l)
        l.note({'type': 'life', 't': self.clock.t, 'phase': 'arrived'})
        self.assertTrue(l.away())
        self.clock.t = l.out['t'] + life.OUT_MAX_S
        self.sample(l)
        self.assertTrue(l.away())
        self.clock.t += 1
        self.sample(l)
        self.assertFalse(l.away())
        self.assertIsNone(l.out)
        self.assertFalse(l.todo)
        self.assertGreaterEqual(l.state['afk'], 1)
        self.assertIsNone(l.next(self.clock.t, 'f'))

    def test_needs_grow_with_time_and_rest_after_a_long_absence(self):
        l = self.ready()
        for _ in range(60):
            self.clock.t += 10
            self.sample(l)
        self.assertAlmostEqual(l.state['fatigue'], 600 / l.stamina, places=3)
        self.clock.t += life.AWAY_RESET_S + 1
        self.sample(l)
        self.assertLess(l.state['fatigue'], .02)

    def test_characters_differ_and_seats_do_not_collide(self):
        team = [self.make(n) for n in TEAM]
        self.assertEqual(len({l.seat for l in team}), 4)
        self.assertGreater(len({round(l.stamina) for l in team}), 2)

    def test_tired_says_why_then_goes_then_comes_back(self):
        l = self.ready(company=1.0)
        got = self.run_all(l)
        self.assertEqual([r.get('say') and 'say' or r['action'] for r in got], ['say', 'outing'])
        self.assertTrue(life.heard('invite', got[0]['say']))
        self.assertEqual(l.out['phase'], 'going')
        l.note({'type': 'life', 'phase': 'arrived', 't': self.clock.t})
        self.assertTrue(l.sitting())
        l.note({'type': 'life', 'phase': 'end', 'why': 'time', 't': self.clock.t})
        self.assertFalse(l.out)
        self.assertTrue(life.heard('leave', self.run_all(l)[-1]['say']))
        l.state['fatigue'] = 1.5
        self.assertIsNone(l.next(self.clock.t, 'f'), 'no second pause right after')

    def test_a_close_goal_postpones_the_break(self):
        l = self.ready(fatigue=1.1, goal={'kind': 'level', 'n': 21, 'from': 20})
        l.s['level'] = {'base': 20, 'exp': 95, 'exp_max': 100}
        self.assertIsNone(l.next(self.clock.t, 'f'))
        l.state['fatigue'] = 1.4
        self.assertTrue(l.next(self.clock.t, 'f'))

    def test_reserve_and_purchase_are_distinct_from_owning_the_item(self):
        wish = dict(id=1201, name='Knife', price=100, reserve=50)
        l = self.make(wish=lambda s: wish)
        l.thrift = 1
        self.sample(l, inventory={}, equipped=[], zeny=100)
        self.assertAlmostEqual(l.progress(), 2 / 3)
        self.assertEqual(l.plan()['step'], 'save')
        l = self.make(wish=lambda s: wish)
        self.sample(l, inventory={'1201': 0}, equipped=[], zeny=150)
        self.assertEqual(l.plan()['step'], 'buy')
        self.assertNotIn('done', l.state)
        self.sample(l, inventory={}, equipped=[1201], zeny=50)
        self.assertEqual(l.state['completed'], 1)
        self.assertEqual(l.plan()['step'], 'level')
        self.assertEqual(self.make().state['goal_history'][-1]['reason'], 'completed')

    def test_obsolete_upgrade_is_replaced_without_claiming_a_purchase(self):
        l = self.make(wish=lambda s: None)
        l.state['goal'] = {'kind': 'gear', 'id': 1201, 'item': 'Knife', 'price': 50}
        self.sample(l, inventory=None, equipped=[1101])
        self.assertEqual(l.plan()['step'], 'save')
        self.sample(l, inventory={}, equipped=[1101])
        self.assertEqual(l.state['replaced'], 1)
        self.assertNotIn('done', l.state)
        self.assertEqual(l.plan()['step'], 'level')

    def test_level_progress_without_loot_stops_at_classic_cap(self):
        l = self.make()
        self.sample(l, level={'base': 98}, inventory={})
        self.assertEqual(l.state['goal']['n'], 99)
        for _ in range(2):
            self.sample(l, level={'base': 99}, inventory={})
        self.assertIsNone(l.plan())
        self.assertEqual(l.state['completed'], 1)

    def test_novice_pursues_job_level_across_sessions_not_a_class_change(self):
        l = self.make()
        self.sample(l, job_id=0, level={'base': 10, 'job': 8})
        self.assertEqual(l.plan()['step'], 'job')
        l = self.make()
        self.sample(l, job_id=0, level={'base': 11, 'job': 9, 'job_exp': 50, 'job_exp_max': 100})
        self.assertAlmostEqual(l.progress(), .75)
        self.sample(l, job_id=0, level={'base': 11, 'job': 10})
        self.assertEqual(l.state['done'], {'kind': 'job', 'from': 8, 'n': 10})
        self.assertEqual(l.plan()['step'], 'level')

    def test_new_class_alone_does_not_claim_an_unseen_milestone(self):
        l = self.make()
        self.sample(l, job_id=0, level={'base': 10, 'job': 9})
        self.sample(l, job_id=1, level={'base': 10, 'job': 1})
        self.assertEqual(l.state['replaced'], 1)
        self.assertNotIn('done', l.state)

    def test_social_trait_changes_a_marginal_invitation(self):
        for social in (0, 1):
            l = self.ready(fatigue=.3)
            l.social = social
            l.heard('Lia', life.LINES['invite'][0], self.clock.t)
            self.clock.t += 12
            l.next(self.clock.t, 'f')
            self.assertEqual(bool(l.out), bool(social))

    def test_invitation_joined_only_when_it_wants_to(self):
        for fatigue, joins in ((.5, True), (.1, False)):
            l = self.ready('Nilo', fatigue=fatigue)
            l.heard('Lia', life.LINES['invite'][0], self.clock.t)
            got = self.run_all(l, 20)
            self.assertEqual(any(r.get('action') == 'outing' for r in got), joins)
            self.assertEqual(any(life.heard('join', r['say']) for r in got if 'say' in r), joins)

    def test_an_old_invitation_is_not_answered(self):
        l = self.ready('Nilo', fatigue=.9)
        l.heard('Lia', life.LINES['invite'][0], self.clock.t)
        self.clock.t += 80
        self.assertEqual(self.run_all(l), [])

    def test_it_joins_whoever_already_sits_there_instead_of_inviting(self):
        l = self.ready('Nilo', fatigue=.1)
        l.heard('Lia', life.LINES['invite'][0], self.clock.t)
        self.clock.t += 100
        l.state['fatigue'] = 1.2
        self.assertTrue(life.heard('late', self.run_all(l)[0]['say']))
        self.assertEqual(l.out['with'], 'Lia')

    def test_a_break_does_not_restart_the_time_until_afk(self):
        l = self.ready(company=1.0, afk=.8)
        self.run_all(l)
        l.note({'type': 'life', 'phase': 'end', 'why': 'time', 't': self.clock.t})
        self.assertEqual(l.state['afk'], .8)

    def test_no_pause_in_a_fight_or_off_the_field_and_a_person_is_invited(self):
        l = self.ready(fatigue=1.1, afk=2)
        self.assertIsNone(l.next(self.clock.t, 'f', human=True), 'tires later, never away')
        l.state['fatigue'] = 1.4
        self.assertTrue(life.heard('invite', l.next(self.clock.t, 'f', human=True)['say']))
        l = self.ready(fatigue=2, company=2, afk=2)
        self.assertIsNone(l.next(self.clock.t, 'f', busy=True))
        self.assertIsNone(l.next(self.clock.t, 'g'))
        l.s['hp'] = 20
        self.assertIsNone(l.next(self.clock.t, 'f'))

    def test_busy_is_retried_and_another_refusal_gives_up(self):
        l = self.ready(afk=1.0)
        l.result(l.next(self.clock.t, 'f'), True, '', self.clock.t)
        self.clock.t += 3
        r = l.next(self.clock.t, 'f')
        self.assertEqual((r['action'], r['stops'][0]['here']), ('outing', 1))
        self.assertTrue(l.away())
        l.result(r, False, 'busy fighting', self.clock.t)
        self.assertIsNone(l.next(self.clock.t, 'f'))
        self.clock.t += 3
        self.assertIs(l.next(self.clock.t, 'f'), r)
        l.result(r, False, 'deal in progress', self.clock.t)
        self.assertIsNone(l.out)

    def test_afk_is_silent_until_it_is_back(self):
        l = self.ready(afk=1.0)
        self.run_all(l)
        self.assertTrue(l.away())
        l.note({'type': 'life', 'phase': 'arrived', 't': self.clock.t})
        self.assertTrue(l.away())
        l.note({'type': 'life', 'phase': 'end', 'why': 'time', 't': self.clock.t})
        self.assertFalse(l.away())
        self.assertTrue(life.heard('back', self.run_all(l)[0]['say']))

    def test_goal_reached_is_told_once_while_sitting(self):
        l = self.ready(goal={'kind': 'gear', 'id': 1201, 'item': 'Knife', 'price': 50})
        self.sample(l, inventory={'1201': 1})
        l.out = {'kind': 'break', 'phase': 'there'}
        l.talked = 0
        self.assertEqual(l.talk(self.clock.t, {}), 'Finally got Knife!')
        self.clock.t += 100
        self.assertNotIn('Knife', l.talk(self.clock.t, {}) or '')

    def test_fixed_lines_are_not_conversation_but_topics_are(self):
        for kind, lines in life.LINES.items():
            for text in lines:
                self.assertTrue(trade_line(text.format(n=3)), text)
        for lines in life.TALK.values():
            for text in lines:
                self.assertFalse(trade_line(text.format(n=30, item='Blade', mob='Wolf')), text)

    def test_social_only_carries_out_the_pause_once_afk_was_announced(self):
        from agent.social import SocialController
        l = self.ready(afk=1.0)
        s = SocialController('Lia', TEAM, Path(self.dir.name)/'social.json', clock=self.clock, own_field=lambda: 'f', life=l)
        sample = {'type': 'sample', 't': self.clock.t, **l.s}
        party = {'type': 'party_state', 't': self.clock.t, 'party': 'x', 'leader': 'Bram', 'online': ['Bram', 'Lia'],
                 'members': ['Bram', 'Lia']}
        sent = []
        events = [party, sample]
        for _ in range(12):
            r = s.step(events)
            events = []
            if r:
                sent.append(r.get('text') and 'say' or r['action'])
                events = [{**r, 'type': 'act_done', 't': self.clock.t}]
            events.append({'type': 'chat', 'channel': 'party', 'speaker': 'Bram', 'text': 'Could you spare 3 Red Herb?',
                           't': self.clock.t})
            self.clock.t += 1
        self.assertEqual(sent[-1], 'outing')
        self.assertTrue(l.away())



if __name__ == '__main__':
    unittest.main()
