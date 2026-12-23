"""Test characters for development: a first class at a useful level, created directly in the database
with stats and skills spent along its build (config/p5-builds.json), starter gear, and its policy file.

INSERT only and idempotent (an existing character is left as it is). Passwords go to
runtime/<secrets> and are never printed.

    python scripts/create_test_character.py --runtime ../runtime --character lia
"""
import argparse
import copy
import json
from pathlib import Path
import re
import secrets
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import m1, run_r1  # noqa: E402
from scripts.create_r5_character import query  # noqa: E402

CLASS_ID = {'Archer': 3, 'Acolyte': 4}
# Equip masks (rAthena): right hand 2, left hand 32, both hands 34, armor 16, ammo 32768.
SPECS = {
    'lia': {'account': 2000033, 'job': 'Acolyte', 'build': 'novice-acolyte', 'sex': 'F', 'base': 25, 'job_level': 20,
            'zeny': 3000, 'items': [(1501, 1, 2), (2101, 1, 32), (2301, 1, 16), (512, 40, 0), (601, 3, 0)],
            'rules': [
                {'id': 'self_heal', 'on': 'hp_below', 'value': 60, 'requires': {'sp_above_pct': 10},
                 'do': {'self_skill': 'AL_HEAL'}},
                {'id': 'buff_blessing', 'on': 'status_missing', 'requires': {'sp_above_pct': 40},
                 'do': {'self_skill': 'AL_BLESSING', 'status': 'EFST_BLESSING'}},
                {'id': 'buff_agi', 'on': 'status_missing', 'requires': {'sp_above_pct': 40},
                 'do': {'self_skill': 'AL_INCAGI', 'status': 'EFST_INC_AGI'}},
                # R5 cooperation: near a party member, heal it and share the buffs
                {'id': 'heal_party', 'on': 'member_hp_below', 'value': 70, 'requires': {'sp_above_pct': 15},
                 'do': {'party_skill': 'AL_HEAL'}},
                {'id': 'bless_party', 'on': 'status_missing', 'requires': {'sp_above_pct': 60},
                 'do': {'party_skill': 'AL_BLESSING', 'status': 'EFST_BLESSING', 'every_s': 120}},
                {'id': 'agi_party', 'on': 'status_missing', 'requires': {'sp_above_pct': 60},
                 'do': {'party_skill': 'AL_INCAGI', 'status': 'EFST_INC_AGI', 'every_s': 120}},
                {'id': 'follow_party', 'on': 'member_on_field',
                 'do': {'follow_member': ['Tarin', 'Nilo', 'Bram']}}]},
    'bram': {'account': 2000034, 'job': 'Archer', 'build': 'novice-archer', 'sex': 'M', 'base': 25, 'job_level': 20,
             'zeny': 3000, 'items': [(1701, 1, 34), (2301, 1, 16), (1750, 2000, 32768), (512, 40, 0), (601, 3, 0)],
             'rules': [
                 {'id': 'skill_double', 'on': 'attack', 'requires': {'sp_above_pct': 25},
                  'do': {'use_skill': 'AC_DOUBLE', 'dist': 9, 'max_attempts': 3}},
                 {'id': 'buy_arrows', 'on': 'item_below', 'requires': {'zeny_at_least': 500},
                  'do': {'buy': {'item': 1750, 'name': 'Arrow', 'at': 'Tool Dealer#prt1', 'min': 300, 'max': 2000}}},
                 {'id': 'follow_party', 'on': 'member_on_field', 'do': {'follow_member': ['Tarin', 'Nilo']}}]},
}
START = ('prontera', 156, 191)


def rathena_db(name):
    return (m1.RA/'db/pre-re'/name).read_text(encoding='utf-8')


def status_points(base):
    return int(re.search(rf'- Level: {base}\n\s+Points: (\d+)', rathena_db('statpoint.yml')).group(1))


def skill_ids():
    return {name: int(i) for i, name in re.findall(r'- Id: (\d+)\n\s+Name: (\w+)\n', rathena_db('skill_db.yml'))}


def spend_stats(points, steps):
    """Raise stats in build order with pre-Renewal costs (x -> x+1 costs (x - 1) // 10 + 2); leftover points."""
    stats = {k: 1 for k in ('str', 'agi', 'vit', 'int', 'dex', 'luk')}
    for stat, target in steps:
        while stats[stat] < target and points >= (stats[stat] - 1) // 10 + 2:
            points -= (stats[stat] - 1) // 10 + 2
            stats[stat] += 1
    return stats, points


def spend_skills(points, steps, prefix):
    """NV_BASIC 9 (the first class requires it) plus job_level - 1 points along the build's class skills."""
    skills = {'NV_BASIC': 9}
    for name, target in steps:
        if not name.startswith(prefix):
            continue
        add = max(0, min(target - skills.get(name, 0), points))
        if add:
            skills[name] = skills.get(name, 0) + add
            points -= add
    return skills, points


def plan(key):
    spec, build = SPECS[key], run_r1.build_r1_profile.load_tables()['builds'][SPECS[key]['build']]
    stats, stat_left = spend_stats(status_points(spec['base']), build['stats'])
    skills, skill_left = spend_skills(spec['job_level'] - 1, build['skills'],
                                      run_r1.build_r1_profile.JOB_SKILL_PREFIX[spec['job']])
    return {'stats': stats, 'status_point': stat_left, 'skills': skills, 'skill_point': skill_left}


def policy(key, facts):
    """The character's policy: Tarin's rules with this class's build and rules."""
    spec = SPECS[key]
    base = json.loads((ROOT/'config/r1-policy.json').read_text(encoding='utf-8'))
    rules = []
    for rule in base['rules']:
        rule = copy.deepcopy(rule)
        if rule['id'] in ('skill_bash', 'tank_guard'):
            continue
        if 'raise_build' in rule['do']:
            rule['do']['raise_build'] = spec['build']
        if 'upgrade_gear' in rule['do']:
            rule['do']['upgrade_gear']['build'] = spec['build']
        if 'sell_at' in rule['do']:
            rule['do']['keep'] = sorted(set(rule['do']['keep']) | {i for i, _, e in spec['items'] if not e})
            if spec['job'] == 'Archer':
                rule['do']['keep'].append(1750)
        rules.append(rule)
        if rule['id'] == 'rest_sp':
            rules.extend(copy.deepcopy(spec['rules']))
    return {'version': 1, 'note': f'Test character {run_r1.CHARACTERS[key]["name"]} (scripts/create_test_character.py)',
            'identity': run_r1.CHARACTERS[key]['name'], 'character': facts, 'rules': rules}


def create(runtime, key):
    run_r1.bind_runtime(runtime)
    spec, c = SPECS[key], run_r1.CHARACTERS[key]
    secret_path = m1.RUN/c['secrets']
    if not secret_path.exists():
        m1.write(secret_path, json.dumps({'password': secrets.token_hex(10)}))
    password = json.loads(secret_path.read_text())['password']
    for sql, what in ((f"SELECT 1 FROM ragnarok.`char` WHERE name='{c['name']}' AND account_id<>{spec['account']}", 'name'),
                      (f"SELECT 1 FROM ragnarok.login WHERE userid='{c['userid']}' AND account_id<>{spec['account']}", 'user id')):
        if query(sql):
            raise RuntimeError(f'{what} of {key} belongs to another account')
    p, ids = plan(key), skill_ids()
    st = p['stats']
    items = ' UNION '.join(f'SELECT {i} nameid,{a} amount,{e} equip' for i, a, e in spec['items'])
    skills = ' UNION '.join(f'SELECT {ids[s]} id,{lv} lv' for s, lv in p['skills'].items())
    acc = spec['account']
    m1.sql(f"""USE ragnarok;
INSERT IGNORE INTO login(account_id,userid,user_pass,sex,email)
VALUES({acc},'{c['userid']}','{password}','{spec['sex']}','{key}@localhost');
INSERT INTO `char`(account_id,char_num,name,class,base_level,job_level,zeny,status_point,skill_point,str,agi,vit,`int`,dex,luk,max_hp,hp,max_sp,sp,last_map,last_x,last_y,save_map,save_x,save_y,sex)
SELECT {acc},0,'{c['name']}',{CLASS_ID[spec['job']]},{spec['base']},{spec['job_level']},{spec['zeny']},{p['status_point']},{p['skill_point']},
{st['str']},{st['agi']},{st['vit']},{st['int']},{st['dex']},{st['luk']},9999,9999,9999,9999,
'{START[0]}',{START[1]},{START[2]},'{START[0]}',{START[1]},{START[2]},'{spec['sex']}'
WHERE NOT EXISTS(SELECT 1 FROM `char` WHERE account_id={acc});
SET @created = ROW_COUNT();
INSERT INTO inventory(char_id,nameid,amount,equip,identify)
SELECT c.char_id,i.nameid,i.amount,i.equip,1 FROM `char` c JOIN ({items}) i WHERE c.account_id={acc} AND @created = 1;
INSERT INTO skill(char_id,id,lv)
SELECT c.char_id,s.id,s.lv FROM `char` c JOIN ({skills}) s WHERE c.account_id={acc} AND @created = 1;
""")
    row = query(f"SELECT char_id,class,base_level,job_level FROM ragnarok.`char` WHERE account_id={acc}")
    if not row:
        raise RuntimeError(f'{key} was not created')
    facts = {'source': 'scripts/create_test_character.py (until the first observer sample)', 'job': spec['job'],
             'level': {'base': spec['base'], 'job': spec['job_level']}, 'stats': st, 'hp_max': 40 + 12 * spec['base'],
             'equipped': sorted(i for i, _, e in spec['items'] if e), 'zeny': spec['zeny'],
             'inventory': {str(i): a for i, a, _ in spec['items']}, 'skills': p['skills']}
    policy_path = ROOT/c['policy']
    if not policy_path.exists():
        policy_path.write_text(json.dumps(policy(key, facts), indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({'character': c['name'], 'char_id': row[0][0], 'class': spec['job'], 'level': [spec['base'], spec['job_level']],
                      'stats': st, 'skills': p['skills'], 'policy': str(policy_path.relative_to(ROOT))}))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--runtime', required=True, type=Path)
    parser.add_argument('--character', required=True, choices=sorted(SPECS))
    args = parser.parse_args()
    create(args.runtime, args.character)


if __name__ == '__main__':
    main()
