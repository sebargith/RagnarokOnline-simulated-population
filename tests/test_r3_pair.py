"""R3 test tooling: meeting point (run_r1 set_meet / translate meet) and pair goals (scripts/r3_pair.py)."""
import json
import tempfile
import time
import unittest
from pathlib import Path

from scripts import build_r1_profile, r3_pair, run_r1

ROOT = Path(__file__).resolve().parents[1]


class Meet(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runtime = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_set_validate_expire_and_clear(self):
        meet = run_r1.set_meet(self.runtime, 'prt_fild08:280:255:5', 60)
        self.assertEqual((meet['map'], meet['x'], meet['y'], meet['radius']), ('prt_fild08', 280, 255, 5))
        self.assertEqual(run_r1.active_meet(self.runtime)['map'], 'prt_fild08')
        for bad in ('prt_fild08:280', 'nowhere:1:1', 'prt_fild08:280:255:30'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                run_r1.set_meet(self.runtime, bad, 60)
        data = json.loads(run_r1.meet_path(self.runtime).read_text(encoding='utf-8'))
        data['until'] = time.time() - 1
        run_r1.meet_path(self.runtime).write_text(json.dumps(data), encoding='utf-8')
        self.assertIsNone(run_r1.active_meet(self.runtime))
        run_r1.set_meet(self.runtime, None, 0)
        self.assertFalse(run_r1.meet_path(self.runtime).exists())

    def test_translate_keeps_hunting_inside_the_box(self):
        policy = json.loads((ROOT/'config/r1-policy.json').read_text(encoding='utf-8'))
        policy = run_r1.with_field(policy, 'prt_fild08')
        tables = build_r1_profile.load_tables()
        meet = {'map': 'prt_fild08', 'x': 280, 'y': 255, 'radius': 5}
        c = build_r1_profile.translate(policy, tables, {}, None, meet)['config']
        self.assertEqual((c['lockMap'], c['lockMap_x'], c['lockMap_y'], c['lockMap_randX'], c['attackAuto']),
                         ('prt_fild08', '280', '255', '5', '2'))
        with self.assertRaises(ValueError):
            build_r1_profile.translate(policy, tables, {}, None, dict(meet, map='prt_fild01'))

    def test_whole_field_meet_pins_the_field_without_a_box(self):
        meet = run_r1.set_meet(self.runtime, 'prt_fild08', 60)
        self.assertEqual(run_r1.meet_key(meet), {'map': 'prt_fild08', 'x': None, 'y': None, 'radius': None})
        with self.assertRaises(ValueError):
            run_r1.set_meet(self.runtime, 'nowhere', 60)
        policy = run_r1.with_field(json.loads((ROOT/'config/r1-policy.json').read_text(encoding='utf-8')), 'prt_fild08')
        c = build_r1_profile.translate(policy, build_r1_profile.load_tables(), {}, None, meet)['config']
        self.assertEqual(c['lockMap'], 'prt_fild08')
        self.assertNotIn('lockMap_x', c)


class Goals(unittest.TestCase):
    def chat(self, speaker):
        return {'type': 'chat', 'speaker': speaker, 't': 1}

    def test_greeted_needs_both_directions(self):
        self.assertFalse(r3_pair.greeted({'tarin': [self.chat('Nilo')], 'nilo': []})[0])
        self.assertFalse(r3_pair.greeted({'tarin': [self.chat('Visitor')], 'nilo': [self.chat('Tarin')]})[0])
        ok, sent = r3_pair.greeted({'tarin': [self.chat('Nilo'), {'type': 'act_done', 't': 1}],
                                    'nilo': [self.chat('Tarin')]})
        self.assertTrue(ok)
        self.assertEqual(sent, {'tarin': 1, 'nilo': 0})

    def test_conversation_needs_both_sides_and_settling(self):
        def said(t, text):
            return {'type': 'act_done', 't': t, 'text': text}
        tarin = [said(1, 'Hi'), self.chat('Nilo'), said(5, 'ok'), self.chat('Nilo')]
        nilo = [self.chat('Tarin'), said(3, 'hey'), self.chat('Tarin'), said(7, 'bye')]
        ok, d = r3_pair.conversation({'tarin': tarin, 'nilo': nilo}, now=10)
        self.assertFalse(ok)                      # last line 3 s ago: not settled yet
        ok, d = r3_pair.conversation({'tarin': tarin, 'nilo': nilo}, now=30)
        self.assertTrue(ok)
        self.assertEqual((d['lines'], d['within_max_turns'], d['transcript'][0]), (4, True, 'Tarin: Hi'))
        self.assertFalse(r3_pair.conversation({'tarin': tarin[:2], 'nilo': nilo}, now=30)[0])

    def test_stall_before_the_goal_and_while_holding(self):
        sample = lambda t, x=10: {'type': 'sample', 'connected': True, 'x': x, 'y': 10, 't': t}
        st = r3_pair.Stall(0)
        quiet = {'tarin': [sample(5), sample(100)], 'nilo': [sample(6), {'type': 'seen', 't': 20}]}
        self.assertIsNone(st.check(quiet, 100, goal=True))
        self.assertIn('no social progress', st.check(quiet, 200, goal=True)['ALERT'])
        supplying = r3_pair.Stall(0, 'prt_fild08')
        town = {'tarin': [dict(sample(5), map='prt_fild08')], 'nilo': [dict(sample(6), map='prontera')]}
        self.assertIsNone(supplying.check(town, 400, goal=True))  # Nilo is shopping in town: not stuck
        hunting = {'tarin': [sample(5), {'type': 'kill', 't': 200}], 'nilo': [sample(6), sample(150, x=12)]}
        self.assertIsNone(st.check(hunting, 300, goal=False))
        self.assertIn('nilo', st.check(hunting, 400, goal=False)['ALERT'])

    def test_hold_stats(self):
        chat = lambda t, who='Nilo': {'type': 'chat', 'channel': 'public', 'speaker': who, 't': t}
        say = lambda t: {'type': 'act_done', 'action': 'say', 'channel': 'public', 't': t}
        party = lambda t, online: {'type': 'party_state', 'joined': True, 'online': online, 't': t}
        ev = [{'type': 'kill', 't': 1}, {'type': 'kill', 't': 2}, party(0, ['Nilo', 'Tarin']), chat(10), say(12), chat(14),
              chat(500), say(503), chat(505, 'Visitor'), party(1000, ['Tarin']),
              {'type': 'act_done', 'action': 'deal_receive', 'result': 'complete', 'item': 601, 't': 1100},
              {'type': 'sample', 'map': 'prt_fild08', 't': 1200}]
        h = r3_pair.hold_stats({'tarin': ev}, 600)['tarin']
        self.assertEqual({k: h[k] for k in ('kills', 'kills_per_h', 'said', 'heard', 'conversations', 'longest_conversation',
                                            'conversation_loop', 'party_s', 'map')},
                         {'kills': 2, 'kills_per_h': 12.0, 'said': 2, 'heard': 3, 'conversations': 2,
                          'longest_conversation': 3, 'conversation_loop': False, 'party_s': 1000, 'map': 'prt_fild08'})
        self.assertEqual(h['deals'][0]['action'], 'deal_receive')
        carried = r3_pair.hold_stats({'tarin': [{'type': 'kill', 't': 100}, {'type': 'sample', 'map': 'x', 't': 700}]}, 600,
                                     {'tarin': party(0, ['Nilo', 'Tarin'])})['tarin']
        self.assertEqual(carried['party_s'], 600)  # in the party all along, without a new party_state

    def test_party_chat_conversations_and_distance(self):
        say = lambda t, text: {'type': 'act_done', 'action': 'say', 'channel': 'party', 'text': text, 't': t}
        pos = lambda t, x, map='prt_fild08': {'type': 'sample', 'map': map, 'x': x, 'y': 100, 't': t}
        tarin = [pos(0, 100), say(10, 'Base level 19 now.'), pos(15, 100), say(30, 'Thanks!'),
                 say(40, 'Could you spare 3 Red Herb?'),                     # trade line: not conversation
                 pos(600, 100), say(600, 'Hi again.')]
        nilo = [pos(1, 105), say(20, 'Nice, congrats!'), pos(16, 120), say(35, 'Lunatics here.'),
                pos(601, 104), say(610, 'Hey.')]
        r = r3_pair.party_chat({'tarin': tarin, 'nilo': nilo})
        self.assertEqual([(c['lines'], c['max_distance']) for c in r['conversations']], [(4, 20), (2, 4)])
        self.assertTrue(r['far_conversation'])
        self.assertEqual(r['conversations'][0]['transcript'][0], 'Tarin: Base level 19 now.')
        near = r3_pair.party_chat({'tarin': tarin[:4], 'nilo': [pos(1, 105), say(20, 'a'), pos(16, 104), say(35, 'b')]})
        self.assertFalse(near['far_conversation'])   # 4 lines, but never more than 9 cells apart
        h = r3_pair.hold_stats({'tarin': tarin}, 600)['tarin']
        self.assertEqual(h['conversations'], 2)       # party lines count, the trade line does not split or add

    def test_plan_goal_and_stats(self):
        say = lambda t, text: {'type': 'act_done', 'action': 'say', 'channel': 'party', 'text': text, 't': t}
        nilo = [say(10, "I'm moving to prt_fild06. Hunt there with me?")]
        self.assertFalse(r3_pair.plan({'nilo': nilo, 'tarin': []})[0])
        ok, d = r3_pair.plan({'nilo': nilo, 'tarin': [say(12, 'Sure, see you at prt_fild06.')]})
        self.assertEqual((ok, d['field'], d['proposer'], d['agreed_by'], d['seconds_to_agree']),
                         (True, 'prt_fild06', 'nilo', 'tarin', 2))
        ok, d = r3_pair.plan({'nilo': nilo, 'tarin': [say(12, "I'll stay where I am for now.")]})
        self.assertEqual((ok, d.get('refused')), (False, True))
        smp = lambda t, m: {'type': 'sample', 'map': m, 't': t}
        reloaded = {'type': 'reloaded', 'ok': 1, 'lockMap': 'prt_fild06', 't': 20}
        tarin = [reloaded, smp(30, 'prt_fild08'), smp(100, 'prt_fild06'), smp(200, 'prt_fild06'), smp(300, 'prt_fild06')]
        nilo = [reloaded, smp(31, 'prt_fild08'), smp(101, 'prt_fild05'), smp(201, 'prt_fild06'), smp(302, 'prt_fild06')]
        st = r3_pair.plan_stats({'tarin': tarin, 'nilo': nilo}, 'prt_fild06', 12)
        self.assertEqual((st['tarin']['arrived_s'], st['nilo']['arrived_s'], st['nilo']['reloaded_to_field']), (88, 189, True))
        self.assertEqual((st['samples_paired'], st['same_map_share'], st['both_on_field_share']), (4, .75, .5))

    def test_three_bot_floor_and_request_answers(self):
        say = lambda t, text: {'type': 'act_done', 'action': 'say', 'channel': 'party', 'text': text, 't': t}
        old = dict(r3_pair.BOTS)
        r3_pair.BOTS.update(sela='Sela')
        try:
            ev = {'nilo': [say(0, 'Base level 20 now.'), say(10, 'Yes!'), say(200, 'Could you spare 1 Apple?')],
                  'sela': [say(5, 'Congrats Nilo!'), say(205, 'Sure, sending 1 Apple.')],
                  'tarin': [say(12, 'Me too!'),                                  # third speaker inside the floor
                            say(206, "Sorry, I can't spare Apple now.")]}        # second answer: duplicate
            r = r3_pair.party_chat(ev)
            self.assertEqual((r['floor_violations'], r['answers_per_request']), (1, [2]))
            ev['tarin'] = [say(120, 'Hi all.')]                                  # after the floor closed: fine
            ev['sela'] = ev['sela'][:1]
            r = r3_pair.party_chat(ev)
            self.assertEqual((r['floor_violations'], r['answers_per_request']), (0, [0]))
            # back-to-back conversations of two different pairs are two conversations, not one of 4 lines
            ev = {'nilo': [say(0, 'Back from town.'), say(10, 'Good.'), say(25, 'Nice!')],
                  'sela': [say(5, 'Nice!')], 'tarin': [say(20, 'Back from town too.')]}
            r = r3_pair.party_chat(ev)
            self.assertEqual([c['speakers'] for c in r['conversations']], [['Nilo', 'Sela'], ['Nilo', 'Tarin']])
        finally:
            r3_pair.BOTS.clear(); r3_pair.BOTS.update(old)

    def test_party_needs_both_bots_in_the_same_party_online(self):
        def state(members, online=None, party='Nilo group'):
            return {'type': 'party_state', 'joined': bool(members), 'party': party, 'leader': 'Nilo',
                    'members': members, 'online': members if online is None else online, 't': 1}
        both = ['Nilo', 'Tarin']
        self.assertFalse(r3_pair.party({'tarin': [state([])], 'nilo': [state(both)]})[0])
        self.assertFalse(r3_pair.party({'tarin': [state(both, ['Tarin'])], 'nilo': [state(both)]})[0])
        self.assertFalse(r3_pair.party({'tarin': [state(both, party='Other')], 'nilo': [state(both)]})[0])
        ok, d = r3_pair.party({'tarin': [state(both)], 'nilo': [state(both)]})
        self.assertEqual((ok, d['formed_now']), (True, False))  # already formed before this run
        invite = {'type': 'act_done', 'action': 'party_invite', 't': 1}
        ok, d = r3_pair.party({'tarin': [state([]), state(both)], 'nilo': [invite, state(both)]})
        self.assertEqual((ok, d['formed_now']), (True, True))
        self.assertFalse(r3_pair.conversation({'tarin': [invite], 'nilo': []}, now=99)[1]['lines'])

    def test_deal_needs_both_sides_complete_and_reconciled(self):
        give = {'type': 'act_done', 'id': 'g', 'action': 'deal_give', 'result': 'complete', 'item': 601, 'amount': 1, 't': 1}
        take = {'type': 'act_done', 'id': 'r', 'action': 'deal_receive', 'result': 'complete', 'item': 601, 'amount': 1, 't': 1}
        ledgers = {'g': 'completed', 'r': 'pending'}
        status = lambda bot, key: ledgers[key]
        self.assertFalse(r3_pair.deal({'nilo': [give], 'tarin': []}, status)[0])
        self.assertFalse(r3_pair.deal({'nilo': [give], 'tarin': [take]}, status)[0])   # not reconciled yet
        ledgers['r'] = 'completed'
        ok, d = r3_pair.deal({'nilo': [give], 'tarin': [take]}, status)
        self.assertTrue(ok)
        self.assertEqual(d['ledger'], {'nilo': ['completed'], 'tarin': ['completed']})
        self.assertFalse(r3_pair.sale({'nilo': [give], 'tarin': [take]}, status)[0])   # a gift is not a sale
        ok, d = r3_pair.sale({'nilo': [dict(give, zeny=42)], 'tarin': [dict(take, zeny=42)]}, status)
        self.assertTrue(ok)


if __name__ == '__main__':
    unittest.main()
