import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent import memories
from agent.life import Life
from agent.memories import Memories
from agent.social import SocialController, trade_line

HOUR = 3600


class Clock:
    t = 1_797_900_000.0

    def __call__(self):
        return self.t


class MemoriesTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.clock = Clock()

    def make(self, me='Tarin', peers=('Lia', 'Nilo'), tone=1):
        m = Memories(Path(self.dir.name)/f'{me}.json', me, self.clock, {1019: 'Peco Peco'}, {507: 'Red Herb'})
        for p in peers:
            m._peer(p)
        m.tone = tone
        return m

    def e(self, kind, dt=1, **kw):
        self.clock.t += dt
        return {'type': kind, 't': self.clock.t, **kw}

    def sample(self, dt=5, **kw):
        return self.e('sample', dt, **{'connected': 1, 'map': 'moc_fild02', 'hp': 100, 'hp_max': 100, 'party_names': ['Lia'],
                                       'level': {'base': 20}, **kw})

    def heal(self, m, hp):
        m.note(self.sample(hp=hp))
        m.note(self.e('chat', channel='party', speaker='Lia', text='Heal on Tarin.'))

    def test_only_a_heal_near_death_is_being_saved_and_it_is_told_once(self):
        m = self.make()
        self.heal(m, 80)
        self.assertEqual(m.state['moments'], [])
        self.heal(m, 20)
        self.assertEqual([(x['kind'], x['peer'], x['map']) for x in m.state['moments']], [('saved', 'Lia', 'moc_fild02')])
        self.assertGreater(m.bond('Lia'), .05)
        self.assertIsNone(m.recall('Lia', self.clock.t), 'it just happened')
        self.clock.t += 20 * 60
        self.assertIn('close one', m.recall('Lia', self.clock.t))
        self.assertIsNone(m.recall('Lia', self.clock.t))
        self.assertIsNone(m.recall('Nilo', self.clock.t), 'it was not with Nilo')

    def test_a_death_is_remembered_with_who_was_there_and_what_did_it(self):
        m = self.make()
        for _ in range(2):
            m.note(self.sample())
            m.note(self.e('hurt', who='me', mob=1019, damage=80, hp_max=100))
            m.note(self.e('died', map='moc_fild02'))
            self.clock.t += HOUR
        self.assertEqual({x['peer'] for x in m.state['moments']}, {'Lia'})
        self.assertEqual(m.state['mobs']['Peco Peco'], {'scares': 2, 'deaths': 2})
        got = [m.recall('Nilo', self.clock.t) for _ in range(3)]
        self.assertEqual(sorted(x for x in got if x), ['Peco Peco. Hate those.', 'moc_fild02? Died 2 times. No thanks.'])

    def test_gifts_warm_refusals_cool_sales_do_not_count(self):
        m = self.make()
        m.note(self.e('act_done', action='deal_receive', peer='Nilo', item=507, amount=2, zeny=42))
        self.assertEqual(m.bond('Nilo'), 0)
        m.note(self.e('act_done', action='deal_receive', peer='Nilo', item=507, amount=2, zeny=0))
        self.assertGreater(m.bond('Nilo'), .05)
        m.note(self.e('chat', channel='party', speaker='Lia', text="Sorry, I can't spare Red Herb now."))
        self.assertEqual(m.bond('Lia'), 0, 'it was not asked by this bot')
        m.note(self.e('act_done', action='say', text='Could you spare 3 Red Herb?'))
        for _ in range(3):
            m.note(self.e('chat', channel='party', speaker='Lia', text="Sorry, I can't spare Red Herb now."))
        self.assertTrue(-.1 < m.bond('Lia') < 0)

    def test_the_same_favour_weighs_differently_and_bonds_fade(self):
        a, b = self.make(), self.make('Bram')
        for m in (a, b):
            m.note({'type': 'act_done', 't': self.clock.t, 'action': 'deal_receive', 'peer': 'Nilo', 'item': 507})
        self.assertNotAlmostEqual(a.bond('Nilo'), b.bond('Nilo'))
        before = a.bond('Nilo')
        self.clock.t += 30 * 86400
        self.assertLess(a.bond('Nilo'), before / 2)

    def test_answers_come_from_its_own_experience(self):
        m = self.make()
        self.assertEqual(m.reply('Nilo', 'Tarin, moc_fild02? Died 2 times. No thanks.'), 'Never been there.')
        self.assertEqual(m.reply('Nilo', 'I hate Peco Peco, they hit so hard.'), 'No trouble with those so far.')
        for _ in range(20):
            m.note(self.sample())
        m.note(self.e('hurt', who='me', mob=1019, damage=80, hp_max=100))
        m.note(self.e('died', map='moc_fild02'))
        self.assertEqual(m.reply('Nilo', 'I died 2 times in moc_fild02, I hate it there.'), 'It got me there too.')
        self.assertEqual(m.reply('Nilo', 'Tarin, Peco Peco. Hate those.'), 'Same, they got me too.')
        self.assertIsNone(m.reply('Nilo', 'Hi Tarin!'))

    def test_every_line_is_short_conversation_with_an_answer(self):
        m = self.make()
        facts = {'when': 'the other day', 'map': 'moc_fild02', 'item': 'Red Herb', 'n': 12, 'third': 'Lia', 'mob': 'Peco Peco'}
        for kind, tones in memories.SAY.items():
            for text in tones:
                line = 'Tarin, ' + text.format(**facts)
                self.assertLessEqual(len(line), 80, line)
                self.assertFalse(trade_line(line), line)
                self.assertTrue(m.reply('Nilo', line), line)

    def test_replay_catches_up_once(self):
        log = Path(self.dir.name)/'events.jsonl'
        log.write_text('\n'.join(json.dumps(x) for x in [
            self.sample(hp=20), self.e('chat', channel='party', speaker='Lia', text='Heal on Tarin.')]) + '\nbroken\n')
        m = self.make()
        m.replay(log)
        bond = m.bond('Lia')
        m = self.make()
        m.replay(log)
        self.assertEqual((len(m.state['moments']), round(m.bond('Lia'), 6)), (1, round(bond, 6)))

    def test_a_friend_is_greeted_as_one_and_missed(self):
        m = self.make()
        self.assertIsNone(m.greeting('Lia'))
        m._peer('Lia').update(bond=.6, t=self.clock.t, met=self.clock.t)
        self.assertEqual(m.greeting('Lia'), 'Hey Lia!')
        m.note(self.e('seen', 22 * HOUR, event='appear', name='Lia'))
        self.assertEqual(m.greeting('Lia'), 'Hey Lia, long time no see!')

    def test_a_friends_invitation_needs_less(self):
        for bond, joins in ((.6, True), (0, False)):
            l = Life('Nilo', Path(self.dir.name)/'life.json', ['Lia'], clock=self.clock)
            l.started = 0
            l.note(self.sample(map='f', inventory={}, zeny=0))
            l.state['fatigue'] = .25
            l.heard('Lia', 'Break in Prontera, anyone?', self.clock.t, bond)
            self.clock.t += 12
            r = l.next(self.clock.t, 'f')
            self.assertEqual(bool(l.out), joins, r)

    def test_sitting_together_it_tells_the_one_beside_it_and_gets_an_answer(self):
        m = self.make('Tarin', ('Bram', 'Lia'))
        self.heal(m, 20)
        self.clock.t += HOUR
        life = Life('Tarin', Path(self.dir.name)/'life.json', ['Bram', 'Lia'], clock=self.clock)
        life.note(self.sample(map='prontera', inventory={}, zeny=0))
        life.out = {'kind': 'break', 'phase': 'there'}
        life.talked, life.todo = 0, []
        s = SocialController('Tarin', ['Bram', 'Lia'], Path(self.dir.name)/'s.json', clock=self.clock, life=life, memories=m)
        s.AUDIENCE_ONLY = True
        party = self.e('party_state', joined=1, party='x', leader='Bram', online=['Bram', 'Lia', 'Tarin'],
                       members=['Bram', 'Lia', 'Tarin'])
        r = s.step([party, self.e('seen', event='appear', name='Lia')])
        self.assertEqual(r['text'], 'Lia, that heal earlier in moc_fild02... close one.')
        self.assertEqual(r['channel'], 'party')
        self.assertEqual(self.make('Lia', ('Tarin',)).reply('Tarin', r['text']) in
                         ('Anytime!', 'You would do the same.', 'No problem.'), True)

    def test_sitting_it_answers_someone_it_greeted_two_minutes_ago(self):
        life = Life('Lia', Path(self.dir.name)/'life.json', ['Tarin'], clock=self.clock)
        s = SocialController('Lia', ['Tarin'], Path(self.dir.name)/'s.json', clock=self.clock, life=life)
        s.conv['Tarin'] = {'lines': [], 'turns': 2, 'last': 0, 'closed': self.clock.t - 120, 'due': None}
        self.assertIsNone(s._open('Tarin', self.clock.t))
        life.out = {'kind': 'break', 'phase': 'there'}
        self.assertTrue(s._open('Tarin', self.clock.t))
        self.assertNotIn('hunting', s.quiet_reply('Tarin', {'turns': 1, 'lines': [{'text': 'Hi Lia!'}]}))

    def test_the_guide_does_not_call_those_already_on_its_field(self):
        for names, calls in ((['Lia'], False), ([], True)):
            s = SocialController('Tarin', ['Lia'], Path(self.dir.name)/'g.json', clock=self.clock, follows=[],
                                 own_field=lambda: 'moc_fild02')
            s.party = {'joined': 1, 'online': ['Lia', 'Tarin'], 'members': ['Lia', 'Tarin'], 'leader': 'Lia'}
            s.sample = self.sample(party_names=names)
            self.assertTrue(s.guiding())
            for _ in range(30):
                self.clock.t += 5
                s._guide_step(self.clock.t)
            self.assertEqual(bool(s.proposal), calls)

    def test_a_guide_on_a_pause_calls_nobody(self):
        life = Life('Tarin', Path(self.dir.name)/'life.json', ['Lia'], clock=self.clock)
        life.out = {'kind': 'break', 'phase': 'going'}
        s = SocialController('Tarin', ['Lia'], Path(self.dir.name)/'g.json', clock=self.clock, follows=[],
                             own_field=lambda: 'moc_fild02', life=life)
        s.party = {'joined': 1, 'online': ['Lia', 'Tarin'], 'members': ['Lia', 'Tarin'], 'leader': 'Lia'}
        for _ in range(10):
            self.clock.t += 5
            s._guide_step(self.clock.t)
        self.assertIsNone(s.proposal)


if __name__ == '__main__':
    unittest.main()
