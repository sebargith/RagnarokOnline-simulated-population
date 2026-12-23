"""R5 battle callouts (agent/callouts.py): only from own confirmed events, bounded, never conversation."""
import unittest

from agent import callouts
from agent.callouts import Callouts, FRESH_S, GAP_S, LINES, MAX_PER_HOUR, is_callout
from agent.social import trade_line
from tests.test_r3_social import Base, chat

MOBS = {1063: 'Lunatic'}


def skill(skill_id, t, **target):
    return {'type': 'skill', 'skill_id': skill_id, 't': t, **target}


def sample(share, t, **kw):
    return {'type': 'sample', 'connected': 1, 'hp': int(share * 100), 'hp_max': 100, 't': t, **kw}


class Rules(unittest.TestCase):
    def setUp(self):
        self.members = {'Tarin', 'Bram'}
        self.c = Callouts('Lia', lambda: self.members, MOBS)

    def say(self, now):
        got = self.c.next(now)
        if got:
            self.c.sent(got[0], got[1], now)
        return got and got[2]

    def test_heal_names_the_member_and_waits_before_repeating(self):
        self.c.note(skill(28, 1000, player='Bram'))
        self.assertIn('Bram', self.say(1001))
        self.c.note(skill(28, 1030, player='Bram'))
        self.assertIsNone(self.say(1031))                       # same member, too soon
        self.c.note(skill(28, 1032, player='Tarin'))
        self.assertIn('Tarin', self.say(1033))                  # another member

    def test_nothing_without_a_party_or_for_strangers_or_self(self):
        self.c.note(skill(28, 1000, player='Stranger'))
        self.c.note(skill(28, 1000, self=1))
        self.assertIsNone(self.say(1000))
        self.members = set()
        self.c.note({'type': 'died', 't': 1000})
        self.assertIsNone(self.say(1000))

    def test_late_callouts_are_dropped(self):
        self.c.note({'type': 'died', 't': 1000})
        self.assertIsNone(self.say(1000 + FRESH_S + 1))

    def test_provoke_names_the_monster_only_when_known(self):
        self.c.note(skill(6, 1000, mob=99))
        self.assertIsNone(self.say(1000))
        self.c.note(skill(6, 1000, mob=1063))
        self.assertIn('Lunatic', self.say(1000))

    def test_low_hp_once_until_recovered(self):
        for t, share, want in ((1000, .8, False), (1010, .2, True), (1200, .4, False), (1300, .2, False),
                               (1400, .9, False), (1500, .2, True)):
            self.c.note(sample(share, t))
            self.assertEqual(bool(self.say(t)), want, (t, share))

    def test_no_heal_request_right_after_reviving(self):
        self.c.note({'type': 'died', 't': 900})
        self.c.note(sample(.1, 1000))
        self.assertIsNone(self.say(1000))

    def test_apples_said_when_they_run_low_not_at_login(self):
        self.c.note(sample(1, 1000, inventory={'512': 3}))
        self.assertIsNone(self.say(1000))
        self.c.note(sample(1, 1001, inventory={'512': 9}))
        self.c.note(sample(1, 1002, inventory={'512': 3}))
        self.assertIn('3', self.say(1002))

    def test_gap_and_hourly_budget(self):
        self.c.note(skill(28, 1000, player='Bram'))
        self.assertTrue(self.say(1000))
        self.c.note({'type': 'died', 't': 1000 + GAP_S - 1})
        self.assertIsNone(self.say(1000 + GAP_S - 1))
        self.assertTrue(self.say(1000 + GAP_S))
        self.c.times = [5000] * MAX_PER_HOUR
        self.c.note({'type': 'died', 't': 5100})
        self.assertIsNone(self.say(5100))

    def test_urgent_first(self):
        self.c.note(skill(34, 1000, player='Bram'))
        self.c.note({'type': 'died', 't': 1000})
        self.assertEqual(self.c.next(1000)[0], 'died')

    def test_every_line_is_recognised_and_chat_is_not(self):
        for kind, (_, lines) in LINES.items():
            for line in lines:
                text = line.format(who='Bram' if kind != 'apples' else '3', n=280)
                self.assertTrue(is_callout(text) and trade_line(text), text)
        for text in ('Hi Bram!', 'I healed Bram a lot today.', 'How is the hunt?', 'Thanks for the apples, Bram!'):
            self.assertFalse(is_callout(text), text)

    def test_real_monster_names_load(self):
        self.assertEqual(callouts.monster_names()[1063], 'Lunatic')


class InController(Base):
    me = 'Nilo'

    def setUp(self):
        super().setUp()
        self.c.party = {'joined': True, 'party': 'Bram group', 'leader': 'Bram', 'members': ['Bram', 'Lia', 'Nilo'],
                        'online': ['Bram', 'Lia', 'Nilo']}
        self.c._party_step = self.c._trade_step = lambda now: None

    def test_healed_member_thanks_once_over_party_chat_and_it_is_no_conversation(self):
        heal = chat('Lia', 'Heal on Nilo.', self.clock.t, 'party')
        r = self.c.step([heal])
        self.assertEqual((r['channel'], 'Lia' in r['text'], is_callout(r['text'])), ('party', True, True))
        self.assertIsNone(self.c.floor)
        self.clock.t += 1
        self.assertIsNone(self.c.step([dict(self.done(r), action='say', channel='party', text=r['text'])]))
        self.assertIsNone(self.c.floor)
        self.assertEqual(self.c.state['sent'], [])              # not from the conversation budget
        self.clock.t += 60
        self.assertIsNone(self.c.step([chat('Lia', 'Heal on Nilo.', self.clock.t, 'party')]))

    def test_thanks_and_other_peoples_heals_get_no_answer(self):
        self.assertIsNone(self.c.step([chat('Lia', 'Thanks, Nilo!', self.clock.t, 'party'),
                                       chat('Lia', 'Heal on Bram.', self.clock.t, 'party')]))


if __name__ == '__main__':
    unittest.main()
