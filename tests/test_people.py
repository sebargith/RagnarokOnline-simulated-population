import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent import conversation, people
from agent.memories import Memories
from agent.social import SocialController

BOTS = ['Bram', 'Lia', 'Nilo', 'Tarin']


class Talker:
    def __init__(self, text='Hunting here, you?'):
        self.text, self.asked, self.pending = text, [], None

    def busy(self):
        return self.pending is not None

    def request(self, peer, facts, relation, lines, last, seed=7, person=False):
        self.asked.append((peer, facts, relation, list(lines), person))
        self.pending = peer

    def poll(self):
        if self.pending:
            peer, self.pending = self.pending, None
            return {'peer': peer, 'text': self.text} if self.text else {'peer': peer, 'error': 'deadline'}


class PeopleTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.t = 1000.0

    def bot(self, me, talker=None, party=False, sees=('Alex',)):
        others = [b for b in BOTS if b != me]
        s = SocialController(me, BOTS, Path(self.dir.name)/f'{me}.json', clock=lambda: self.t, talker=talker,
                             memories=Memories(Path(self.dir.name)/f'{me}-m.json', me, lambda: self.t, {}, {}))
        s.state['greeted'] = {n: self.t for n in others}
        s.step([{'type': 'sample', 't': self.t, 'connected': 1, 'hp': 90, 'hp_max': 100, 'map': 'f', 'level': {'base': 20}},
                {'type': 'party_state', 't': self.t, 'joined': party, 'party': 'Bram group', 'leader': 'Bram' if party else '',
                 'members': BOTS if party else [], 'online': BOTS if party else []}]
               + [{'type': 'seen', 'event': 'appear', 'name': n, 't': self.t} for n in (*others, *sees)])
        s.people.greet = {}
        return s

    def play(self, bots, seconds, first=()):
        """Everyone hears what anyone says; [(speaker, action or text, channel)]."""
        said, events = [], {b.me: list(first) for b in bots}
        for _ in range(seconds):
            for b in bots:
                r = b.step(events[b.me])
                events[b.me] = []
                if r:
                    said.append((b.me, r.get('text') or r['action'], r.get('channel')))
                    events[b.me].append({**r, 'type': 'act_done', 't': self.t})
                    if r.get('channel') in ('public', 'party'):
                        for o in bots:
                            if o is not b:
                                events[o.me].append({'type': 'chat', 'channel': r['channel'], 'speaker': b.me,
                                                     'text': r['text'], 't': self.t})
            self.t += 1
        return said

    def line(self, text, channel='public'):
        return {'type': 'chat', 'channel': channel, 'speaker': 'Alex', 'text': text, 't': self.t}

    def test_one_bot_answers_a_person_and_keeps_the_conversation(self):
        bots = [self.bot(b, Talker()) for b in BOTS]
        said = self.play(bots, 50, [self.line('where do you hunt?')])
        self.assertEqual([(x[1], x[2]) for x in said], [('Hunting here, you?', 'public')])
        for b in bots:  # everyone there knows what was answered
            self.assertEqual([x['speaker'] for x in b.people.talks['Alex']['lines']], ['Alex', said[0][0]])
        for n in range(8):  # no limit of turns, always the same one
            more = self.play(bots, 10, [self.line(f'and then {n}?')])
            self.assertEqual([x[0] for x in more], [said[0][0]], n)

    def test_the_named_bot_answers_and_the_next_steps_in_for_a_silent_one(self):
        bots = [self.bot(b, Talker()) for b in BOTS]
        self.assertEqual([x[0] for x in self.play(bots, 50, [self.line('lia, how are you?')])], ['Lia'])
        order = bots[0].people._order('Alex|anything new?', set(BOTS))
        bots = [self.bot(b, Talker()) for b in BOTS if b != order[0]]
        self.assertEqual([x[0] for x in self.play(bots, 50, [self.line('anything new?')])], [order[1]])

    def test_a_slower_draft_is_kept_quiet_and_a_group_greeting_gets_two(self):
        s = self.bot('Lia', Talker())
        s.people.hear('Alex', 'where do you hunt?', 'public', self.t)
        s.people.talks['Alex']['due'] = self.t
        self.assertIsNone(self.step(s))
        self.assertTrue(s.people.draft)
        self.assertIsNone(self.step(s, [{'type': 'chat', 'channel': 'public', 'speaker': 'Nilo', 'text': 'Here!', 't': self.t}]))
        self.assertIsNone(self.step(s))
        self.assertFalse(s.people.draft)
        bots = [self.bot(b, Talker()) for b in BOTS]
        self.assertEqual(len(self.play(bots, 60, [self.line('hi everyone!')])), 2)

    def test_whisper_is_answered_by_whisper_even_without_the_model(self):
        s = self.bot('Lia', Talker(None))
        r = [x for x in (self.step(s, [self.line('hola!', 'whisper')]), *[self.step(s) for _ in range(6)]) if x]
        self.assertEqual([(x['channel'], x['to']) for x in r], [('whisper', 'Alex')])
        self.assertRegex(r[0]['text'], 'Alex')
        self.assertRegex(r[0]['text'], 'Hola|Buenas')

    def step(self, s, events=()):
        self.t += 1
        return s.step(list(events))

    def test_a_person_arriving_is_greeted_by_one_bot_once(self):
        bots = [self.bot(b, sees=()) for b in BOTS]
        came = {'type': 'seen', 'event': 'appear', 'name': 'Alex', 't': self.t}
        self.assertEqual([x[1] for x in self.play(bots, 40, [came])], ['Hi Alex!'])

    def test_asking_to_join_makes_the_leader_answer_and_invite(self):
        bots = [self.bot(b, party=True) for b in BOTS]
        said = self.play(bots, 30, [self.line('can I join your party?')])
        self.assertEqual([(x[0], x[1]) for x in said if x[0] == 'Bram'], [('Bram', 'Sure, inviting you.'), ('Bram', 'party_invite')])
        self.assertFalse([x for x in said if x[0] != 'Bram'])

    def test_asking_from_afar_by_whisper_works_too(self):
        s = self.bot('Bram', party=True, sees=())
        said = self.play([s], 20, [self.line('me invitas al grupo?', 'whisper')])
        self.assertEqual([x[1] for x in said], ['Claro, te invito.', 'party_invite'])

    def test_a_refused_party_invite_is_sent_again(self):
        s = self.bot('Bram', party=True)
        s.people.invite['Alex'] = self.t - 10
        s.people.talks['Alex'] = {'lines': [], 'due': None, 't': self.t, 'channel': 'public', 'named': False, 'all': False}
        r = self.step(s)
        self.assertEqual((r['action'], r['to']), ('party_invite', 'Alex'))
        self.assertIsNone(self.step(s, [{**r, 'type': 'act_failed', 'error': 'rate limit: too soon', 't': self.t}]))
        self.t += 5
        self.assertEqual(self.step(s)['action'], 'party_invite')

    def test_a_persons_party_invitation_is_accepted_when_free(self):
        s = self.bot('Lia')
        r = self.step(s, [{'type': 'party_invite', 'party': 'Alex and friends', 't': self.t}])
        self.assertEqual((r['action'], r['accept']), ('party_reply', True))

    def test_a_heal_is_thanked_and_remembered(self):
        s = self.bot('Tarin')
        self.step(s, [self.line('hi Tarin')])
        s.step([{'type': 'sample', 't': self.t, 'connected': 1, 'hp': 20, 'hp_max': 100, 'map': 'f', 'level': {'base': 20}},
                {'type': 'healed', 'by': 'Alex', 'skill': 28, 't': self.t}])
        texts = [r['text'] for r in (self.step(s) for _ in range(9)) if r]
        self.assertEqual(s.memories.state['moments'][-1]['kind'], 'saved')
        self.assertTrue(s.people.thanked)
        self.assertTrue(texts)

    def test_the_model_gets_own_facts_and_the_reply_fits_the_chat(self):
        talker = Talker()
        s = self.bot('Lia', talker)
        self.step(s, [self.line('Lia, como estas?')])
        for _ in range(4):
            self.step(s)
        peer, facts, relation, lines, person = talker.asked[0]
        self.assertEqual((peer, person, lines[-1]['text']), ('Alex', True, 'Lia, como estas?'))
        self.assertIn('my_opinion_of_them', relation)
        self.assertEqual(facts['base_level'], 20)
        self.assertEqual(conversation.fit('¡Hola! Sí, mañana… ok'), 'Hola! Si, manana... ok')
        self.assertLessEqual(len(conversation.fit('word ' * 40)), 80)

    def test_asking_for_the_party_is_recognised_and_small_talk_is_not(self):
        for text in ('invite me pls', 'can i join your party?', 'me invitas al grupo?', 'puedo entrar al grupo?', 'party?'):
            self.assertTrue(people.PARTY_RE.search(text), text)
        for text in ('nice party', 'que tal el grupo', 'join the fun', 'hola'):
            self.assertFalse(people.PARTY_RE.search(text), text)


if __name__ == '__main__':
    unittest.main()
