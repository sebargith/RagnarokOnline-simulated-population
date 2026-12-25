"""R1 policy -> OpenKore profile: each rule yields its keys, and every key exists
in the pinned OpenKore. Uses the real generated tables; no game services."""
import copy
import json
from pathlib import Path
import re
import unittest

from scripts import build_r1_profile as r1

ROOT = Path(__file__).resolve().parents[1]
POLICY = json.loads((ROOT/'config/r1-policy.json').read_text(encoding='utf-8'))
TABLES = r1.load_tables()
CONTROL = (r1.OPENKORE/'control/config.txt').read_text(encoding='utf-8', errors='replace')
SOURCE = ''.join(p.read_text(encoding='utf-8', errors='replace') for p in (r1.OPENKORE/'src/Misc.pm', r1.OPENKORE/'src/AI.pm'))
TEMPLATE = 'lockMap\nattackAuto 0\nuseSelf_item {\n\tdcOnEmpty 0\n}\n\nbuyAuto {\n\tnpc\n\tminAmount 2\n}\n\nsellAuto 0\n'
VOCAL, ROCKER, PORING = '1088', '1052', '1002'


def scalar_known(key):
    return re.search(rf'(?m)^{re.escape(key)}(?:[ \t]|$)', CONTROL) is not None


def block_known(block, key):
    template = re.search(rf'(?ms)^{block} {{\n(.*?)^}}', CONTROL).group(1)
    return (re.search(rf'(?m)^\t{key}\b', template) is not None
            or f'$prefix . "_{key}"' in SOURCE or f'$prefix."_{key}"' in SOURCE or f'_{key}"}}' in SOURCE)


class R1Profile(unittest.TestCase):
    def setUp(self):
        self.result = r1.translate(POLICY, TABLES)

    def test_deterministic(self):
        again = r1.translate(copy.deepcopy(POLICY), r1.load_tables())
        self.assertEqual(r1.render(self.result, TEMPLATE), r1.render(again, TEMPLATE))

    def test_every_key_exists_in_pinned_openkore(self):
        for key in self.result['config']:
            if key.startswith('r1_equip_'):  # read by bridge/r1/r1_equip.pl, not OpenKore core
                self.assertIn(key[len('r1_equip_'):], (r1.OPENKORE/'src/Globals.pm').read_text(encoding='utf-8', errors='replace'))
                continue
            self.assertTrue(scalar_known(key), key)
        for block, _, keys in self.result['blocks']:
            for key in keys:
                self.assertTrue(block_known(block, key), f'{block}.{key}')
        for key in r1.TRANSPORT_WEIGHTS:
            self.assertIn(f'\n{key} ', (r1.OPENKORE/'control/routeweights.txt').read_text())

    def test_rules_produce_expected_keys(self):
        c, m = self.result['config'], self.result['mapping']
        self.assertEqual((c['lockMap'], c['attackAuto'], c['route_randomWalk']), ('prt_fild06', '2', '1'))
        self.assertEqual(c['route_maxWarpFee'], '0')
        self.assertEqual((c['sitAuto_hp_lower'], c['sitAuto_hp_upper']), ('45', '90'))
        self.assertEqual((c['sellAuto'], c['sellAuto_npc'], c['itemsMaxWeight_sellOrStore']), ('1', 'prontera 104 49', '30'))
        self.assertTrue(c['statsAddAuto_list'].startswith('20 str, 15 vit, 10 dex'))
        self.assertEqual(c['skillsAddAuto_list'], 'SM_SWORD 10, SM_BASH 10, SM_RECOVERY 5, SM_PROVOKE 5, SM_MAGNUM 10, SM_ENDURE 5')  # Swordman skills only
        self.assertEqual((c['teleportAuto_hp'], c['teleportAuto_minAggressives'], c['teleportAuto_minAggressivesInLock'],
                          c['dcOnDeath']), ('25', '3', '5', '0'))
        self.assertEqual(c['portalRecord'], '0')  # never rewrite the pinned portals.txt
        buys = {value: keys for name, value, keys in self.result['blocks'] if name == 'buyAuto'}
        self.assertEqual(buys['601']['npc'], 'prt_in 126 76')  # Tool Dealer#prt1 sells Fly Wing
        self.assertEqual(buys['512']['zeny'], '>= 150')
        uses = [value for name, value, _ in self.result['blocks'] if name == 'useSelf_item']
        self.assertEqual(uses, ['512,507'])  # ids, not the Korean kRO names
        for rule in POLICY['rules']:
            self.assertTrue(rule['id'] in m or rule['id'] in {g['rule'] for g in self.result['gaps']}, rule['id'])

    def test_threats_and_minions(self):
        self.assertIn(int(ROCKER), r1.load_summoners()[int(VOCAL)])
        mon = self.result['mon']
        self.assertEqual(mon[VOCAL][0].split()[:2], ['0', '-10'])
        self.assertEqual(mon[PORING][0].split()[:2], ['1', '0'])
        self.assertEqual(mon['1080'][0].split()[:2], ['0', '0'])  # Green Plant: viable but 0 EXP
        aggressive = [k for k, v in self.result['kinds'].items() if v == 'aggressive']
        self.assertTrue(aggressive and all(mon[k][0].split()[:2] == ['0', '2'] for k in aggressive))

    def test_route_weights_avoid_vocal_field_but_not_supply(self):
        w = self.result['weights']
        self.assertEqual(w['prt_fild04'], 10000)  # Vocal + Rocker minions killed Nilo here
        self.assertEqual((w['NPC'], w['COMMAND'], w['AIRSHIP']), (10000, 10000, 10000))
        for name in ('prt_fild06', 'prontera', 'prt_in'):
            self.assertNotIn(name, w)

    def test_hostile_hunt_field_is_refused(self):
        policy = copy.deepcopy(POLICY)
        policy['rules'][0]['do']['hunt']['field'] = 'prt_fild04'
        with self.assertRaises(ValueError):
            r1.translate(policy, TABLES)

    def test_untranslatable_rules_are_gaps(self):
        self.assertEqual(self.result['gaps'], [])
        self.assertEqual(self.result['mapping']['leave_pack_no_wings'], ['plugin:r1_flee'])
        self.assertEqual(self.result['mapping']['refit_on_level'], ['supervisor:refit+r1_reload'])

    def test_render_replaces_keys_and_template_blocks(self):
        files = r1.render(self.result, TEMPLATE)
        text = files['config.txt']
        self.assertEqual(len(re.findall(r'(?m)^attackAuto ', text)), 1)
        self.assertNotIn('useSelf_item {', text)
        self.assertNotIn('buyAuto {', text)
        self.assertIn('buyAuto 601 {\n\tnpc prt_in 126 76\n', text)
        self.assertIn(f'\n{VOCAL}\t0 -10 0 0 0 0 0 0 0  # Vocal (threat)', files['mon_control.txt'])
        self.assertIn('\nall 0 0 1\n', files['items_control.txt'])
        self.assertIn('\nprt_fild04 10000\n', files['routeweights.txt'])


class CombatSkills(unittest.TestCase):
    """R2: attackSkillSlot only for a learned skill, gated by SP; rests last until SP refills."""
    def policy(self, skills):
        policy = copy.deepcopy(POLICY)
        if skills is not None:
            policy['character']['skills'] = skills
        return policy

    def test_unlearned_skill_makes_no_slot(self):
        for skills in (None, {}, {'SM_BASH': 0}):
            result = r1.translate(self.policy(skills), TABLES)
            self.assertFalse([b for b in result['blocks'] if b[0] == 'attackSkillSlot'])
            self.assertEqual(result['mapping']['skill_bash'], ['SM_BASH not learned'])
            self.assertEqual(result['gaps'], [])

    def test_learned_skill_is_used_above_the_sp_share(self):
        result = r1.translate(self.policy({'SM_SWORD': 10, 'SM_BASH': 2}), TABLES)
        slots = [b for b in result['blocks'] if b[0] == 'attackSkillSlot']
        self.assertEqual(slots, [('attackSkillSlot', 'SM_BASH', {'sp': '> 30%', 'dist': '1', 'maxDist': '1',
                                                                  'maxAttempts': '3'})])
        self.assertNotIn('lvl', slots[0][2])  # OpenKore uses the learned level
        for key in slots[0][2]:
            self.assertTrue(block_known('attackSkillSlot', key), key)
        text = r1.render(result, TEMPLATE + 'attackSkillSlot {\n\tlvl\n}\n')['config.txt']
        self.assertEqual(text.count('attackSkillSlot'), 1)  # the empty template block is dropped
        self.assertIn('attackSkillSlot SM_BASH {\n\tsp > 30%\n', text)
        self.assertEqual(r1.skill_handles(self.policy({'SM_BASH': 2})), ['SM_BASH'])

    def test_party_heal_buffs_and_follow(self):
        lia = json.loads((ROOT/'config/r1-policy-lia.json').read_text(encoding='utf-8'))
        result = r1.translate(lia, TABLES)
        slots = {h: k for n, h, k in result['blocks'] if n == 'partySkill'}
        self.assertEqual(slots['AL_HEAL'], {'sp': '> 15%', 'notWhileSitting': '1', 'target_timeout': '3',
                                            'target_hp': '< 70%'})
        self.assertEqual(slots['AL_BLESSING']['target_whenStatusInactive'], 'EFST_BLESSING')
        self.assertEqual((result['config']['r1_follow'], result['gaps']), ('Tarin,Nilo,Bram', []))
        lia['character']['skills'] = {}
        self.assertFalse([b for b in r1.translate(lia, TABLES)['blocks'] if b[0] == 'partySkill'])
        text = r1.render(result, TEMPLATE + 'partySkill {\n\tlvl\n}\n')['config.txt']
        self.assertEqual(text.count('partySkill A'), 3)
        self.assertNotIn('partySkill {', text)

    def test_tank_provokes_only_once_learned(self):
        self.assertFalse([b for b in r1.translate(self.policy({'SM_BASH': 2}), TABLES)['blocks']
                          if b[0] == 'monsterSkill'])
        result = r1.translate(self.policy({'SM_BASH': 2, 'SM_PROVOKE': 3}), TABLES)
        slot = next(k for n, h, k in result['blocks'] if (n, h) == ('monsterSkill', 'SM_PROVOKE'))
        self.assertEqual(slot['target_r1_on_member'], '1')
        self.assertEqual(result['gaps'], [])
        text = r1.render(result, TEMPLATE + 'monsterSkill {\n\tlvl\n}\n')['config.txt']
        self.assertEqual(text.count('monsterSkill'), 1)

    def test_attackers_follow_the_tank_who_follows_nobody(self):
        follows = {}
        for who, name in (('Tarin', ''), ('Nilo', '-nilo'), ('Bram', '-bram'), ('Lia', '-lia')):
            policy = json.loads((ROOT/f'config/r1-policy{name}.json').read_text(encoding='utf-8'))
            follows[who] = r1.translate(policy, TABLES)['config'].get('r1_follow', '')
        self.assertEqual(follows, {'Tarin': '', 'Nilo': 'Tarin', 'Bram': 'Tarin,Nilo', 'Lia': 'Tarin,Nilo,Bram'})

    def test_team_on_the_field_makes_stronger_monsters_worth_fighting(self):
        muka, elder_willow = '1055', '1033'
        policy = self.policy(None)
        policy['character'].update(level={'base': 20, 'job': 13}, hp_max=327, equipped=[1107, 2101, 2220, 2305, 2403, 2501],
                                   stats={'str': 23, 'agi': 5, 'vit': 15, 'int': 5, 'dex': 10, 'luk': 5})
        attacks = {}
        for team in (0, 3, 9):
            policy['character']['team'] = team
            mon = r1.translate(policy, TABLES)['mon']
            attacks[team] = [mon[m][0].split()[0] for m in (muka, elder_willow)]
        self.assertEqual(attacks, {0: ['0', '0'], 3: ['1', '0'], 9: ['1', '0']})

    def test_food_over_the_cap_is_sold(self):
        items = r1.translate(self.policy(None), TABLES)['items']
        self.assertEqual((items['512'], items['601']), ('80 0 1', '0 0 0'))

    def test_rest_lasts_until_sp_refills(self):
        c = r1.translate(self.policy(None), TABLES)['config']
        self.assertEqual((c['sitAuto_sp_lower'], c['sitAuto_sp_upper']), ('0', '50'))


class Danger(unittest.TestCase):
    def test_first_death_beside_the_party_is_forgiven_a_second_one_soon_is_not(self):
        danger = r1.record_death({}, 'prt_fild05', 14, 1.0, team=2)
        self.assertEqual(r1.active_danger(danger, 14), [])
        self.assertEqual(r1.active_danger(r1.record_death(danger, 'prt_fild05', 15, 2.0, team=2), 15), ['prt_fild05'])
        later = r1.record_death(danger, 'prt_fild05', 14 + r1.DANGER_LEVELS, 2.0, team=2)
        self.assertEqual(r1.active_danger(later, 14 + r1.DANGER_LEVELS), [])      # long ago: forgiven again

    def test_a_learned_monster_is_left_alone_and_the_preferred_field_is_always_checked(self):
        me = r1.me_of(POLICY['character'], TABLES['equipment'])
        kinds = r1.classify(TABLES['monsters'], TABLES['summoners'], me, 1)
        mob = next(k for k, v in kinds.items() if v == 'viable' and not TABLES['monsters'][k]['aggressive'])
        c = dict(POLICY['character'], wary=[TABLES['monsters'][mob]['name']])
        wary = r1.classify(TABLES['monsters'], TABLES['summoners'], r1.me_of(c, TABLES['equipment']), 1)
        self.assertEqual({k for k in kinds if kinds[k] != wary[k]},
                         {k for k in kinds if TABLES['monsters'][k]['name'] == c['wary'][0] and kinds[k] == 'viable'})
        every = r1.field_options(POLICY, TABLES, limit=None)
        self.assertGreater(len(every), r1.OPTIONS_MAX)
        ids = [o['field_id'] for o in r1.field_options(POLICY, TABLES, prefer=every[-1]['field_id'])]
        self.assertEqual((len(ids), ids[-1]), (r1.OPTIONS_MAX + 1, every[-1]['field_id']))

    def test_death_map_is_avoided_for_a_few_levels(self):
        danger = r1.record_death({}, 'prt_fild05', 14, 1.0)
        self.assertEqual(danger['prt_fild05'], {'deaths': 1, 'level': 14, 't': 1.0, 'forgiven': False})
        self.assertEqual(r1.record_death(danger, 'prt_fild05', 15, 2.0)['prt_fild05']['deaths'], 2)
        self.assertEqual(r1.active_danger(danger, 16), ['prt_fild05'])
        self.assertEqual(r1.active_danger(danger, 14 + r1.DANGER_LEVELS), [])
        result = r1.translate(POLICY, TABLES, danger)
        self.assertEqual(result['weights']['prt_fild05'], 10000)
        policy = copy.deepcopy(POLICY)
        policy['rules'][0]['do']['hunt']['field'] = 'prt_fild05'
        with self.assertRaises(ValueError):  # never hunt where it just died
            r1.translate(policy, TABLES, danger)


class FieldOptions(unittest.TestCase):
    def test_options_are_validated_bounded_and_keep_the_current_field(self):
        danger = {'prt_fild05': {'deaths': 1, 'level': 14, 't': 0}}
        opts = r1.field_options(POLICY, TABLES, danger, 'prt_fild06')
        ids = [o['field_id'] for o in opts]
        self.assertLessEqual(len(opts), r1.OPTIONS_MAX + 1)
        self.assertIn('prt_fild06', ids)
        self.assertNotIn('prt_fild05', ids)  # died there
        self.assertNotIn('prt_fild04', ids)  # Vocal: summoner
        kinds = r1.classify(TABLES['monsters'], TABLES['summoners'], r1.me_of(POLICY['character'], TABLES['equipment']), 1)
        for o in opts:
            self.assertLessEqual(o['hops'], r1.MAX_HOPS)
            self.assertFalse(r1.hostile(TABLES['fields']['fields'][o['field_id']], TABLES['monsters'], kinds))
            self.assertEqual(o['aggressive_threats'], [])
            self.assertGreater(o['exp_per_hit'], 0)
        best = [o['score'] for o in opts[:r1.OPTIONS_MAX]]
        self.assertEqual(best, sorted(best, reverse=True))
        from agent.field_planner import field_prompt_option
        self.assertGreater(field_prompt_option(opts[0])['job_exp_per_hit'], 0)


class Goto(unittest.TestCase):
    def test_job_changer_approach_uses_the_native_lockmap_route(self):
        result = r1.translate(POLICY, TABLES, None, ('prontera', 153, 190))
        c = result['config']
        self.assertEqual((c['lockMap'], c['lockMap_x'], c['lockMap_y'], c['route_randomWalk'], c['attackAuto']),
                         ('prontera', '153', '190', '0', '1'))
        for key in c:
            self.assertTrue(scalar_known(key) or key.startswith('r1_equip_'), key)
        self.assertEqual(r1.translate(POLICY, TABLES)['config']['lockMap'], POLICY['rules'][0]['do']['hunt']['field'])

    def test_death_on_the_hunt_field_does_not_block_the_approach(self):
        lock = POLICY['rules'][0]['do']['hunt']['field']
        danger = r1.record_death({}, lock, POLICY['character']['level']['base'], 1.0)
        with self.assertRaises(ValueError):  # hunting there: refused
            r1.translate(POLICY, TABLES, danger)
        result = r1.translate(POLICY, TABLES, danger, ('prontera', 153, 190))  # only passing through
        self.assertEqual(result['config']['lockMap'], 'prontera')


class GearKept(unittest.TestCase):
    def test_owned_gear_for_a_later_level_is_not_sold(self):
        policy = copy.deepcopy(POLICY)
        policy['character'].update(job='Swordman', inventory={'1116': 1, '1201': 1, '1601': 1}, equipped=[1201])
        policy['character']['level'] = {'base': 1, 'job': 1}
        items = r1.translate(policy, TABLES)['items']
        self.assertEqual(items['all'], '0 0 1')
        self.assertEqual(items.get('1116'), '1 0 0')  # Katana (level 4): Swordman gear, kept
        self.assertNotIn('1601', items)  # Rod: not for this class, sold


class ServerWarps(unittest.TestCase):
    def test_renewal_only_links_are_neither_options_nor_routes(self):
        warps = TABLES['warps']
        self.assertIn(('prontera', 'prt_fild08'), warps)
        self.assertNotIn(('prontera', 's_atelier'), warps)  # npc/re only; OpenKore's table lists it
        self.assertIn('s_atelier', r1.unconfirmed_maps(TABLES['fields']['portals'], warps))
        self.assertEqual(r1.translate(POLICY, TABLES)['weights']['s_atelier'], 10000)
        hops = r1.map_hops(TABLES['fields']['portals'], r1.SUPPLY_TOWN, set(), warps)
        self.assertNotIn('rachel', hops)  # only through s_atelier within the hop limit
        self.assertNotIn('ra_fild11', [o['field_id'] for o in r1.field_options(POLICY, TABLES)])


if __name__ == '__main__':
    unittest.main()
