"""R5 lessons (agent/lessons.py): a bot starts ignorant, gets hurt, backs off by its own nerve and tries again."""
from pathlib import Path
import tempfile
import unittest

from agent import lessons
from agent.callouts import Callouts, GAP_S, heard_warning, is_callout
from agent.lessons import Lessons, RETRY_LEVELS

MOBS = {1019: 'Peco Peco'}


def sample(level=21, hp_max=350, t=1000, **kw):
    return {'type': 'sample', 'connected': 1, 'hp': hp_max, 'hp_max': hp_max, 'level': {'base': level}, 't': t, **kw}


def hurt(t, who='me', damage=280):
    return {'type': 'hurt', 'mob': 1019, 'damage': damage, 'skill': 169, 'who': who, 'hp_max': 350, 't': t}


def said(speaker, text, t):
    return {'type': 'chat', 'channel': 'party', 'speaker': speaker, 'text': text, 't': t}


class Learning(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def bot(self, nerve, name='Nilo'):
        b = Lessons(Path(self.tmp.name)/f'{name}.json', name, MOBS)
        b.nerve = nerve
        b.note(sample())
        return b

    def test_nothing_is_known_at_first_and_a_scare_teaches_by_nerve(self):
        shy, bold = self.bot(1), self.bot(2, 'Bram')
        for b in (shy, bold):
            self.assertEqual(b.wary(), [])
            b.note(hurt(1000, damage=100))       # an ordinary hit teaches nothing
            self.assertEqual(b.wary(), [])
            b.note(hurt(1010))
        self.assertEqual((shy.wary(), bold.wary()), (['Peco Peco'], []))
        bold.note({'type': 'died', 't': 1015})   # it died of it
        self.assertEqual(bold.wary(), ['Peco Peco'])

    def test_a_later_death_is_not_blamed_on_an_old_hit(self):
        b = self.bot(2)
        b.note(hurt(1000))
        b.note({'type': 'died', 't': 1000 + lessons.DEATH_S + 1})
        self.assertEqual(b.wary(), [])

    def test_a_friend_hurt_or_dead_beside_it_counts_half(self):
        b = self.bot(1)
        b.note(hurt(1000, who='Tarin'))
        self.assertEqual(b.wary(), [])
        b.note(said('Tarin', "I'm down.", 1004))
        self.assertEqual(b.wary(), ['Peco Peco'])

    def test_a_warning_counts_once_and_not_on_top_of_what_it_just_saw(self):
        line = 'Careful with Peco Peco, one hit took 280!'
        b = self.bot(1)
        for t in (1000, 1001, 1100):
            b.note(said('Tarin', line, t))
        self.assertEqual(b.known['Peco Peco']['points'], lessons.TOLD)
        c = self.bot(1, 'Bram')
        c.note(hurt(1000, who='Tarin'))
        c.note(said('Tarin', line, 1005))
        self.assertEqual(c.known['Peco Peco']['points'], lessons.SEEN)
        c.note(said('Tarin', 'Careful with Dragon, one hit took 280!', 1200))  # no such monster
        self.assertEqual(list(c.known), ['Peco Peco'])

    def test_it_tries_again_when_stronger_and_one_new_scare_is_enough_then(self):
        b = self.bot(1.5)
        b.note(hurt(1000)); b.note(hurt(1100))
        self.assertEqual(b.wary(), ['Peco Peco'])
        self.assertEqual(b.wary(hp_max=600), [])          # the same hit is no longer half its HP
        b.note(sample(level=21 + RETRY_LEVELS, t=2000))
        self.assertEqual(b.wary(), [])
        b.note(hurt(2100))
        self.assertEqual(b.wary(), ['Peco Peco'])

    def test_lessons_survive_a_restart_and_nerve_differs_between_bots(self):
        self.bot(.5).note(hurt(1000))
        self.assertEqual(self.bot(.5).wary(21, 350), ['Peco Peco'])
        nerves = [lessons.nerve(n) for n in ('Tarin', 'Nilo', 'Bram', 'Lia')]
        self.assertGreater(len(set(nerves)), 2)
        self.assertTrue(all(.5 <= n <= 2 for n in nerves))


class Warning(unittest.TestCase):
    def test_the_one_who_was_hit_warns_the_party_after_the_urgent_line(self):
        c = Callouts('Tarin', lambda: {'Nilo'}, MOBS)
        c.note(hurt(1000)); c.note({'type': 'died', 't': 1001})
        kind, who, text = c.next(1002)
        self.assertEqual(kind, 'died')
        c.sent(kind, who, 1002)
        kind, _, text = c.next(1002 + GAP_S)
        self.assertEqual((kind, heard_warning(text)), ('warn', ('Peco Peco', 280)))
        self.assertTrue(is_callout(text))
        other = Callouts('Nilo', lambda: {'Tarin'}, MOBS)
        other.note(hurt(1000, who='Tarin'))
        self.assertIsNone(other.next(1001))       # only who was hit says it


if __name__ == '__main__':
    unittest.main()
