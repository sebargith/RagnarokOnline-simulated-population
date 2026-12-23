"""P5 step 3: danger, viable targets, field options, field planner and cycle/runner integration.
Synthetic tables keep option tests independent of the generated data; no game services are used."""
from concurrent.futures import Future
import copy
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from agent import build_policy, hunting, walk
from agent.field_planner import FieldPlanner, validate_field
from test_p5_build import Service, snapshot as p5_snapshot

ROOT = Path(__file__).resolve().parents[1]
EQUIPMENT = build_policy.load_equipment()
BUILDS = build_policy.load_builds()
TABLES = {'monsters': hunting.load_monsters(), 'fields': hunting.load_fields()}


def mob(name, level, hp, attack, aggressive=False, can_attack=True, boss=False, base_exp=10):
    return {'name': name, 'level': level, 'hp': hp, 'attack': attack, 'defense': 0, 'aggressive': aggressive,
            'can_attack': can_attack, 'can_move': True, 'boss': boss, 'walk_speed': 200, 'attack_delay': 1500,
            'base_exp': base_exp, 'job_exp': 5}


def field(spawns, entries=None, exits=()):
    return {'monsters': [{'id': i, 'count': c, 'rare': r, 'boss_spawn': False} for i, c, r in spawns],
            'exits': list(exits), 'entries': entries or {}}


def synthetic():
    monsters = {'1': mob('Weak', 1, 50, [7, 10]), '2': mob('Brute', 20, 900, [80, 90], aggressive=True),
                '3': mob('Ghoul', 30, 3000, [200, 250], aggressive=True, boss=True), '4': mob('Rich', 2, 50, [7, 10], base_exp=40)}
    edge = lambda dst: [1, 1, dst, 5, 5]
    portals = {'home': [edge('town'), edge('safe'), edge('risky'), edge('far1')], 'town': [edge('home'), edge('safe'), edge('rich')],
               'safe': [edge('home'), edge('town')], 'risky': [edge('home')], 'far1': [edge('far2')], 'far2': [edge('far3')],
               'far3': [edge('far4')], 'far4': [edge('far3')], 'rich': [edge('town')]}
    fields = {'home': field([(1, 50, False)]),
              'safe': field([(1, 60, False), (3, 1, True)], {'home': [10, 10], 'town': [11, 11]}),
              'risky': field([(1, 40, False), (2, 10, False)], {'home': [12, 12]}),
              'rich': field([(4, 40, False)], {'town': [13, 13]}),
              'far4': field([(1, 50, False)], {'far3': [14, 14]})}
    return {'monsters': monsters, 'fields': {'fields': fields, 'portals': portals}, 'walk': walk.from_graph(portals)}


def tarin(**changes):
    snap = p5_snapshot()
    snap['progress']['stats']['str'] = {'value': 11, 'cost': 3}
    snap['level']['base'] = 5
    snap.update(hp=57, hp_max=57, map='prt_fild08', executor='openkore_route', recovery='none',
                position={'x': 170, 'y': 250}, zeny=10, weight=10, weight_max=2000, ground_items=[],
                monsters=[], explore_candidates=[{'x': 220, 'y': 250}])
    snap['inventory'].append({'name': 'Apple', 'name_id': 512, 'amount': 3, 'type': 0, 'equipped': 0, 'identified': 1})
    snap.update(changes)
    return snap


class DangerTests(unittest.TestCase):
    def setUp(self):
        self.me = hunting.profile(tarin(), EQUIPMENT)

    def test_profile_uses_stats_and_worn_gear(self):
        # STR 11 + (11//10)^2 + DEX 5//5 + LUK 1//5 + Knife 17; Cotton Shirt DEF 1; VIT 5//2.
        self.assertEqual(self.me, {'level': 5, 'hp_max': 57, 'atk': 30, 'def': 1, 'soft_def': 2})

    def test_real_prontera_monsters(self):
        m = TABLES['monsters']
        self.assertTrue(hunting.assess(m['1002'], self.me)['viable'])        # Poring
        self.assertTrue(hunting.assess(m['1063'], self.me)['viable'])        # Lunatic
        self.assertEqual(hunting.assess(m['1004'], self.me)['why'], 'too_much_damage')  # Hornet
        self.assertEqual(hunting.assess(m['1008'], self.me)['why'], 'fight_too_long')    # Pupa, DEF 64

    def test_rules_order_and_aggression(self):
        self.assertEqual(hunting.assess(mob('X', 30, 10, [1, 1]), self.me)['why'], 'level_too_high')
        self.assertEqual(hunting.assess(mob('X', 1, 10, [1, 1], boss=True), self.me)['why'], 'boss')
        calm = mob('X', 3, 60, [12, 14])
        a = hunting.assess(calm, self.me)
        self.assertTrue(MAX_AGG < a['loss'] <= hunting.MAX_LOSS and a['viable'])
        self.assertEqual(hunting.assess({**calm, 'aggressive': True}, self.me)['why'], 'aggressive_and_risky')
        self.assertEqual(hunting.assess(mob('Egg', 3, 60, [0, 0], can_attack=False), self.me)['loss'], 0)

    def test_one_skill_cast_that_can_take_most_of_the_hp_is_refused(self):
        # Live 2026-12-22: Tarin (350 HP) took 280 from one Peco Peco Sonic Blow and died.
        me = {'level': 21, 'hp_max': 350, 'atk': 213, 'def': 11, 'soft_def': 7}
        peco = TABLES['monsters']['1019']
        self.assertEqual(peco['worst_skill'], {'name': 'AS_SONICBLOW', 'lv': 5, 'atk': 5.5})
        a = hunting.assess(peco, me)
        self.assertGreaterEqual(a['burst'] * 350, 280)
        self.assertEqual(a['why'], 'deadly_skill')
        self.assertTrue(hunting.assess(peco, {**me, 'hp_max': 700})['viable'])   # the same monster with more HP
        self.assertTrue(hunting.assess({**peco, 'worst_skill': None}, me)['viable'])

    def test_burst_by_kind_of_skill(self):
        me = {'level': 20, 'hp_max': 100, 'atk': 50, 'def': 50, 'soft_def': 0}
        hit = lambda **skill: hunting.burst({**mob('X', 3, 60, [8, 10]), 'worst_skill': {'name': 'S', 'lv': 1, **skill}}, me)
        self.assertEqual((hit(atk=4), hit(atk=4, pierce=True), hit(damage=30)), (.2, .4, .3))
        self.assertEqual(hunting.burst(mob('X', 3, 60, [8, 10]), me), 0)

    def test_worst_skill_from_the_server_tables(self):
        from scripts.build_p5_hunting import mob_skills, worst_skill
        skills = mob_skills('\n'.join([
            '9,X@NPC_FIREATTACK,attack,186,2,500,0,5000,yes,target,always,0,,',
            '9,X@NPC_WINDATTACK,idle,187,9,500,0,5000,yes,target,always,0,,',       # nobody is being fought
            '9,X@NPC_GROUNDATTACK,attack,185,9,10,0,5000,yes,target,always,0,,',    # too rare
            '9,X@NPC_SELFDESTRUCTION,attack,173,1,500,0,5000,yes,self,myhpltmaxrate,30,,',
            '-2,G@AS_SONICBLOW,attack,136,5,500,0,5000,yes,target,always,0,,']))
        self.assertEqual(list(skills), [9])
        self.assertEqual(worst_skill({'Attack2': 50, 'Hp': 1000}, skills[9])['damage'], 300)
        self.assertEqual(worst_skill({'Attack2': 50, 'Hp': 100}, skills[9]), {'name': 'NPC_FIREATTACK', 'lv': 2, 'atk': 2.0})
        self.assertIsNone(worst_skill({'Attack2': 50}, [('NPC_POISON', 3, 'always', '0')]))  # a plain hit
        self.assertEqual(TABLES['monsters']['1033']['worst_skill']['damage'], 252)           # Fire Bolt 3, INT 35

    def test_learned_too_strong(self):
        self.assertFalse(hunting.learned_too_strong({'kills': 1, 'retreats': 1}))
        self.assertTrue(hunting.learned_too_strong({'kills': 3, 'retreats': 1, 'deaths': 1}))
        self.assertFalse(hunting.learned_too_strong({'kills': 9, 'retreats': 2}))
        snap = tarin(monsters=[{'id': 'a', 'name_id': 1002, 'x': 171, 'y': 250}, {'id': 'b', 'name_id': 1063, 'x': 172, 'y': 250},
                               {'id': 'c', 'name_id': 1004, 'x': 173, 'y': 250}, {'id': 'd', 'name_id': 99999, 'x': 1, 'y': 1}])
        self.assertEqual(hunting.viable_targets(snap, TABLES, EQUIPMENT, {}), {1002, 1063})
        history = {'monsters': {'1063': {'retreats': 2, 'kills': 1}}}
        self.assertEqual(hunting.viable_targets(snap, TABLES, EQUIPMENT, history), {1002})


MAX_AGG = hunting.MAX_AGGRESSIVE_LOSS


class OptionTests(unittest.TestCase):
    def setUp(self):
        self.tables = synthetic()
        self.snap = tarin(map='home')

    def ids(self, history=None, identity='Tarin', current='home', snap=None):
        # Synthetic maps have no real cells: supply trip length is tested on real tables.
        with patch.object(hunting, 'SHOP_MAP', 'town'), patch.object(hunting, 'HUNT_STINT_S', 10**9):
            opts, mood = hunting.options(snap or self.snap, current, self.tables, EQUIPMENT, history or {}, identity, 10000)
        return [o['field_id'] for o in opts], opts, mood

    def test_reachable_safe_fields_only(self):
        ids, opts, _ = self.ids()
        # risky has an aggressive threat; far4 is 4 hops away; rich is 2 hops via town.
        self.assertEqual(sorted(ids), ['home', 'rich', 'safe'])
        safe = next(o for o in opts if o['field_id'] == 'safe')
        self.assertEqual((safe['hops'], safe['entry']), (1, {'via': 'home', 'x': 10, 'y': 10}))
        self.assertEqual(safe['rare_threats'], ['Ghoul'])
        risky = hunting.field_facts('risky', self.tables['fields']['fields']['risky'], self.tables['monsters'],
                                    hunting.profile(self.snap, EQUIPMENT), {})
        self.assertEqual(risky['aggressive_threats'], ['Brute'])

    def test_current_field_is_kept_even_if_unsafe_and_recent_death_excludes(self):
        history = {'fields': {'safe': {'deaths': 1, 'last_death': 9000}, 'home': {'deaths': 1, 'last_death': 9500}}}
        ids, opts, _ = self.ids(history)
        self.assertNotIn('safe', ids)
        home = next(o for o in opts if o['field_id'] == 'home')
        self.assertEqual((home['current'], home['unsafe']), (True, ['recent_death']))

    def test_temperament_and_seeded_ties_vary_by_character(self):
        self.assertEqual(hunting.temperament('Tarin'), hunting.temperament('Tarin'))
        moods = {hunting.temperament(n) for n in ('Tarin', 'Bob', 'Cara', 'Dax', 'Eli', 'Fen')}
        self.assertEqual(moods, set(hunting.TEMPERAMENTS))
        self.tables['monsters']['4'] = dict(self.tables['monsters']['1'])  # rich == safe == home now
        orders = {tuple(self.ids(identity=n)[0]) for n in ('Tarin', 'Bob', 'Cara', 'Dax', 'Eli', 'Fen')}
        self.assertGreater(len(orders), 1)
        self.assertEqual(self.ids(identity='Bob')[0], self.ids(identity='Bob')[0])

    def test_prudent_prefers_lower_danger_ambitious_prefers_exp(self):
        with patch.object(hunting, 'temperament', return_value='ambitious'):
            self.assertEqual(self.ids()[0][0], 'rich')
        with patch.object(hunting, 'temperament', return_value='prudent'):
            self.assertEqual(self.ids()[0][0], 'rich')  # Same danger, more EXP.
        # Riskier but richer: only the ambitious character still puts it first.
        self.tables['monsters']['4'].update(attack=[14, 18], base_exp=12)
        with patch.object(hunting, 'temperament', return_value='ambitious'):
            self.assertEqual(self.ids()[0][0], 'rich')
        with patch.object(hunting, 'temperament', return_value='prudent'):
            self.assertEqual(self.ids()[0][-1], 'rich')

    def test_real_tables_for_tarin(self):
        opts, _ = hunting.options(tarin(), 'prt_fild08', TABLES, EQUIPMENT, {}, 'Tarin', 0)
        ids = [o['field_id'] for o in opts]
        self.assertIn('prt_fild08', ids)
        self.assertTrue({'prt_fild05', 'prt_fild06'} <= set(ids))
        self.assertTrue(all(o['entry'] for o in opts if not o['current']))

    def test_long_supply_trips_lower_the_score(self):
        # Live 2026-11-02: prt_fild00 cost about 7.5 min per supply round trip.
        snap = tarin(map='prt_fild05', position={'x': 130, 'y': 298})
        opts = {o['field_id']: o for o in hunting.options(snap, 'prt_fild05', TABLES, EQUIPMENT, {}, 'Nilo', 0)[0]}
        far, near = opts['prt_fild00'], opts['prt_fild06']
        self.assertGreater(far['supply_round_trip_s'], 3 * near['supply_round_trip_s'])
        self.assertLess(far['hunt_share'], near['hunt_share'])
        self.assertGreater(near['score'], far['score'])
        self.assertIsNotNone(opts['prt_fild05']['supply_round_trip_s'])  # Current field: from where it stands.


class TableTests(unittest.TestCase):
    def test_prt_fild08(self):
        f = TABLES['fields']['fields']['prt_fild08']
        names = {TABLES['monsters'][str(s['id'])]['name'] for s in f['monsters']}
        self.assertEqual(names, {'Poring', 'Pupa', 'Lunatic', 'Drops'})
        self.assertIn([170, 378, 'prontera', 156, 22], f['exits'])
        self.assertEqual(set(f['entries']), {'izlude', 'moc_fild01', 'prontera', 'prt_fild07'})
        self.assertNotIn('prt_sewb1', [e[2] for e in TABLES['fields']['portals']['prt_fild05']])  # paid/talk portal

    @unittest.skipUnless((ROOT.parent/'vendor/rathena/db/pre-re/mob_db.yml').exists(), 'pinned vendor data absent')
    def test_regeneration_is_identical(self):
        from scripts import build_p5_hunting
        monsters, fields = build_p5_hunting.build()
        self.assertEqual(json.loads(json.dumps(monsters)), json.loads((ROOT/'config/p5-monsters.json').read_text(encoding='utf-8')))
        self.assertEqual(json.loads(json.dumps(fields)), TABLES['fields'])


class FieldPlannerTests(unittest.TestCase):
    def setUp(self):
        self.opts, self.mood = hunting.options(tarin(), 'prt_fild08', TABLES, EQUIPMENT, {}, 'Tarin', 0)
        self.facts = {'level': {'base': 5, 'job': 3}}

    def ask(self, service):
        planner = FieldPlanner(service)
        planner.request(self.facts, self.opts, 'prt_fild08', self.mood, 'no_decision')
        return planner, planner.poll()

    def test_valid_choice_prompt_and_schema(self):
        service = Service({'field_id': 'prt_fild06', 'reason': 'More Lunatics, low danger.'})
        _, result = self.ask(service)
        self.assertEqual((result['status'], result['proposal']['field_id']), ('proposed', 'prt_fild06'))
        (identity, messages, seed), kwargs = service.calls[0]
        self.assertEqual(kwargs['response_format']['properties']['field_id']['enum'], [o['field_id'] for o in self.opts])
        prompt = messages[1]['content']
        self.assertNotIn('Tarin', prompt)
        self.assertIn(hunting.TEMPERAMENTS[self.mood], messages[0]['content'])
        self.assertNotIn('entry', json.loads(prompt)['options'][0])
        self.assertLess(sum(len(m['content']) for m in messages), 5000)  # cloud_limits.max_prompt_chars


    def test_invalid_failed_or_late_answers_keep_current(self):
        for service in (Service({'field_id': 'gef_fild10', 'reason': 'x'}), Service({'field_id': 'prt_fild06', 'reason': ''}),
                        Service(error='RoleUnavailable')):
            _, result = self.ask(service)
            self.assertEqual((result['status'], result['field_id'], result['reason']),
                             ('kept', 'prt_fild08', 'invalid_or_failed_inference'))
        planner = FieldPlanner(type('Slow', (), {'submit': lambda *a, **k: Future()})(), deadline_s=.01)
        planner.request(self.facts, self.opts, 'prt_fild08', self.mood, 'level_up')
        time.sleep(.02)
        self.assertEqual(planner.poll()['reason'], 'planning_deadline')
        with self.assertRaises(ValueError):
            validate_field({'field_id': 'prt_fild08', 'reason': 'ok', 'extra': 1}, self.opts)



if __name__ == '__main__':
    unittest.main()
