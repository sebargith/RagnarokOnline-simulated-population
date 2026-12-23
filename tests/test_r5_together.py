"""R5: the party keeps one field and goes to town together (agent/social.py guide and town steps)."""
from pathlib import Path
import unittest

from agent.callouts import heard_town, LINES
from agent.social import COMPANY_S, SocialController, TOWN_GAP_S, trade_line
from tests.test_r3_social import Base, chat

ALL = ['Bram', 'Lia', 'Nilo', 'Tarin']


class Together(Base):
    def bot(self, me, follows, field='prt_fild08', options=('prt_fild06', 'prt_fild08'), online=ALL, **sample):
        self.asked = []
        c = SocialController(me, ALL, Path(self.tmp.name)/f'{me}-t.json', clock=self.clock, follows=follows,
                             own_field=lambda: field, field_ids=lambda s, team=0: self.asked.append(team) or list(options))
        c.members_online = lambda names: {'type': 'party_state', 'joined': True, 'party': 'Bram group', 'leader': 'Bram',
                                          'members': ALL, 'online': list(names), 't': self.clock.t}
        self.fact = {'type': 'sample', 'connected': True, 'hp': 90, 'hp_max': 100, 'dead': 0, 'map': field, 'weight': 10,
                     'weight_max': 100, 'inventory': {'601': 3, '512': 20, '507': 20}, 'zeny': 1000, 'ai': []}
        self.fact.update(sample)
        r = c.step([dict(self.fact, t=self.clock.t), c.members_online(online)])
        self.assertIsNone(r)
        return c

    def hear(self, c, speaker, text):
        return c.step([chat(speaker, text, self.clock.t, channel='party')])

    def wait(self, c, seconds):
        for _ in range(seconds):
            self.clock.t += 1
            r = c.step([])
            if r:
                return r

    def test_guide_tells_the_field_to_whoever_comes_online_and_on_every_move(self):
        tarin = self.bot('Tarin', [])
        r = self.wait(tarin, COMPANY_S + 1)
        self.assertEqual(r['text'], "I'm hunting at prt_fild08. Come join me there?")
        self.clock.t += 1
        tarin.step([self.done(r)])
        self.assertIsNone(self.wait(tarin, 60))                 # told once
        tarin.propose('prt_fild06')                             # its own move: no 30 min wait, nobody's leave needed
        r = self.wait(tarin, 2)
        self.assertEqual(r['text'], "I'm moving to prt_fild06. Hunt there with me?")
        self.clock.t += 1
        tarin.step([self.done(r)])
        self.hear(tarin, 'Nilo', "I'll stay where I am for now.")
        self.assertIsNone(tarin.plan_field())                   # the guide is never bound
        self.assertEqual(tarin.together(), 3)
        tarin.step([tarin.members_online(['Tarin', 'Nilo'])])
        tarin.step([tarin.members_online(ALL)])
        self.assertIn('hunting at', self.wait(tarin, COMPANY_S + 2)['text'])   # Bram and Lia came back

    def test_follower_goes_where_the_guide_hunts_judged_with_the_whole_party(self):
        nilo = self.bot('Nilo', ['Tarin'])
        self.assertEqual(nilo.together(), 0)
        self.assertIsNone(self.hear(nilo, 'Bram', "I'm moving to prt_fild06. Hunt there with me?"))   # not its guide
        r = self.hear(nilo, 'Tarin', "I'm moving to prt_fild06. Hunt there with me?")
        self.assertEqual((r['text'], self.asked), ('Sure, see you at prt_fild06.', [3]))
        self.clock.t += 1
        nilo.step([self.done(r)])
        self.assertEqual(nilo.take_plan(), {'field': 'prt_fild06', 'with': 'Tarin'})
        self.assertEqual((nilo.plan_field(), nilo.together()), ('prt_fild06', 3))
        self.assertIsNone(self.hear(nilo, 'Tarin', "I'm hunting at prt_fild06. Come join me there?"))  # agreed already
        nilo.step([{'type': 'died', 'map': 'prt_fild06', 't': self.clock.t}])
        self.assertEqual(nilo.plan_field(), 'prt_fild06')       # it goes back to its friends

    def test_follower_already_there_says_nothing_and_one_that_cannot_hunt_there_says_so(self):
        bram = self.bot('Bram', ['Tarin', 'Nilo'])
        self.assertIsNone(self.hear(bram, 'Tarin', "I'm hunting at prt_fild08. Come join me there?"))
        self.assertEqual((bram.plan_field(), bram.take_plan()), ('prt_fild08', None))
        r = self.hear(bram, 'Tarin', "I'm moving to moc_fild02. Hunt there with me?")
        self.assertEqual(r['text'], "I'll stay where I am for now.")

    def test_without_the_guide_the_next_member_leads(self):
        party = ['Bram', 'Lia', 'Nilo']
        nilo = self.bot('Nilo', ['Tarin'], online=party)
        bram = self.bot('Bram', ['Tarin', 'Nilo'], online=party)
        self.assertEqual((nilo.guide(), bram.guide()), (None, 'Nilo'))
        self.assertIn('hunting at', self.wait(nilo, COMPANY_S + 1)['text'])

    def test_party_goes_to_town_with_the_guide(self):
        lia = self.bot('Lia', ['Tarin', 'Nilo', 'Bram'])
        self.assertIsNone(self.hear(lia, 'Tarin', LINES['town'][1][0]))
        r = self.wait(lia, 8)
        self.assertEqual(r['action'], 'town')
        busy = {'type': 'act_failed', 'id': r['id'], 'action': 'town', 'error': 'busy fighting', 't': self.clock.t}
        self.assertIsNone(lia.step([busy]))
        r = self.wait(lia, 5)                                    # after the fight
        self.assertEqual(r['action'], 'town')
        said = lia.step([{'type': 'act_done', 'id': r['id'], 'action': 'town', 't': self.clock.t}])
        self.assertIn('Tarin', said['text'])
        self.assertTrue(trade_line(said['text']))
        self.clock.t += 1
        lia.step([self.done(said), dict(self.fact, t=self.clock.t, map='prontera', ai=['sellAuto'])])
        self.assertIsNone(self.wait(lia, 30))                    # no announcement of its own
        lia.step([dict(self.fact, t=self.clock.t)])
        self.assertIsNone(lia.topic)                             # nor 'Back from town' to those who came along
        self.hear(lia, 'Tarin', LINES['town'][1][0])
        self.assertIsNone(self.wait(lia, 10))                    # just back
        self.clock.t += TOWN_GAP_S
        self.hear(lia, 'Tarin', LINES['town'][1][1])
        self.assertEqual(self.wait(lia, 8)['action'], 'town')

    def test_another_member_is_joined_only_with_something_to_do_there(self):
        for weight, want in ((10, None), (25, 'town')):
            tarin = self.bot('Tarin', [], weight=weight)
            tarin.told = set(ALL)
            self.hear(tarin, 'Bram', LINES['town'][1][1])
            r = self.wait(tarin, 8)
            self.assertEqual(r and r['action'], want)

    def test_own_trip_is_announced_once(self):
        nilo = self.bot('Nilo', ['Tarin'])
        r = nilo.step([dict(self.fact, t=self.clock.t, ai=['route', 'sellAuto'])])
        self.assertTrue(heard_town(r['text']))
        self.clock.t += 1
        self.assertIsNone(nilo.step([self.done(r), dict(self.fact, t=self.clock.t, map='prontera', ai=['buyAuto'])]))
        for step, ai in ((20, []), (10, ['buyAuto']), (20, [])):  # a pause between selling and buying
            self.clock.t += step
            self.assertIsNone(nilo.step([dict(self.fact, t=self.clock.t, map='prontera', ai=ai)]))


if __name__ == '__main__':
    unittest.main()
