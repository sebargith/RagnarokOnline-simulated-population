"""R1 trial: translate the declarative policy (config/r1-policy.json) into an
OpenKore profile for --ai=auto: config.txt, mon_control.txt, items_control.txt
and routeweights.txt.

Deterministic: same policy and pinned data give the same files. Each rule maps
to native OpenKore keys only; a rule with no native equivalent becomes a gap in
the report, never custom code. Credentials are not handled here (run_r1.py adds
them when it writes the live profile).
"""
import argparse
import functools
from collections import deque
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent import build_policy, gear_plan, hunting

RATHENA = ROOT.parent/'vendor/rathena'
OPENKORE = ROOT.parent/'vendor/openkore'
SUPPLY_MAPS = {'prontera', 'prt_in'}
ARROW = 1750
JOB_SKILL_PREFIX = {'Novice': 'NV_', 'Swordman': 'SM_', 'Archer': 'AC_', 'Acolyte': 'AL_'}
TRANSPORT_WEIGHTS = {'NPC', 'COMMAND', 'AIRSHIP'}
# Unconditional profile settings (not decisions): OpenKore must not trade on its own, gather others' loot or sit idle like a bot, nor
# record portals into the pinned tables (portalRecord rewrites portals.txt). partyAuto 0 leaves an
# invite pending (1 would refuse it after 3 s) so the social controller answers it through r1_act;
# dealAuto 0 likewise: r1_act accepts only an expected gift and refuses any other deal after 10 s.
BASE = {'dealAuto': '0', 'partyAuto': '0', 'itemsGatherAuto': '0', 'sitAuto_idle': '0', 'storageAuto': '0',
        'teleportAuto_dropTargetEngaged': '0', 'attackChangeTarget': '1', 'portalRecord': '0'}
# Tables OpenKore writes back to while playing; the profile keeps its own copy.
WRITTEN_TABLES = ('portals.txt', 'npc_shops.txt')
# A map where the character died stays avoided until it has this many more base levels.
DANGER_LEVELS = 3
# Field options: map hops from the supply town over the pinned portals, and how
# many go to the planner (best by score, plus the current field).
SUPPLY_TOWN, MAX_HOPS, OPTIONS_MAX = 'prontera', 3, 5


@functools.lru_cache(maxsize=None)  # pinned vendor scripts: parsed once per process
def load_summoners(path=None):
    """Monsters with NPC_SUMMONSLAVE in the pinned pre-Renewal mob_skill_db: master id -> minion ids."""
    out = {}
    for line in Path(path or RATHENA/'db/pre-re/mob_skill_db.txt').read_text(encoding='utf-8', errors='replace').splitlines():
        cols = line.split(',')
        if line.startswith('//') or len(cols) < 17 or '@NPC_SUMMONSLAVE' not in cols[1]:
            continue
        out.setdefault(int(cols[0]), set()).update(int(v) for v in cols[12:17] if v.strip().isdigit())
    return out


@functools.lru_cache(maxsize=None)  # pinned vendor scripts: parsed once per process
def load_shops(paths=None):
    """NPC shop name -> 'map x y' from the pinned rAthena shop scripts."""
    out = {}
    for path in paths or (RATHENA/'npc/merchants/shops.txt', RATHENA/'npc/pre-re/merchants/shops.txt'):
        for line in Path(path).read_text(encoding='utf-8', errors='replace').splitlines():
            m = re.match(r'^(\w+),(\d+),(\d+),\d+\tshop\t([^\t]+)\t', line)
            if m:
                out[m.group(4)] = f'{m.group(1)} {m.group(2)} {m.group(3)}'
    return out


@functools.lru_cache(maxsize=None)  # pinned vendor scripts: parsed once per process
def load_warps(confs=None):
    """Map-to-map links of the warp scripts the pinned pre-Renewal server loads
    (npc/scripts_warps.conf and npc/pre-re/scripts_warps.conf). OpenKore's portals
    table is generic kRO and also lists Renewal-only links (prontera -> s_atelier)."""
    out = set()
    for conf in confs or (RATHENA/'npc/scripts_warps.conf', RATHENA/'npc/pre-re/scripts_warps.conf'):
        for line in Path(conf).read_text(encoding='utf-8', errors='replace').splitlines():
            m = re.match(r'^npc:\s*(\S+)', line)
            if not m or not (RATHENA/m.group(1)).exists():
                continue
            for warp in (RATHENA/m.group(1)).read_text(encoding='utf-8', errors='replace').splitlines():
                w = re.match(r'^(\w+),\d+,\d+(?:,\d+)?\t(?:warp|warp2)\t[^\t]+\t\d+,\d+,(\w+),\d+,\d+', warp)
                if w:
                    out.add((w.group(1), w.group(2)))
    return out


def unconfirmed_maps(portals, warps):
    """Maps OpenKore's portals reach only through links the server does not load."""
    reached = {to for links in portals.values() for _, _, to, *_ in links}
    confirmed = {to for _, to in warps}
    return sorted(reached - confirmed - set(portals_with_warps(warps)))


def portals_with_warps(warps):
    return {frm for frm, _ in warps}


TEAM_SHARE, TEAM_MAX = .5, 3  # a member's part in this bot's fights; members counted


def me_of(character, equipment):
    """The same strength estimate as hunting.profile, from the policy's recorded facts."""
    snap = {'progress': {'stats': {k: {'value': v} for k, v in character['stats'].items()}},
            'inventory': [{'equipped': True, 'name_id': i} for i in character['equipped']],
            'level': character['level'], 'hp_max': character['hp_max']}
    me = hunting.profile(snap, equipment)
    # Only directly visible allies within range can shorten fights on the current hunt field.
    me['atk'] = int(me['atk'] * (1 + TEAM_SHARE * min(character.get('team', 0), TEAM_MAX)))
    me['wary'] = character.get('wary', ())  # monsters it has learned to leave alone (agent/lessons.py)
    return me


def classify(monsters, summoners, me, exp_min=0):
    """Per monster id: 'threat' (boss or summoner), 'viable', 'aggressive' (not viable) or 'spare'.
    exp_min drops targets worth no EXP (plants take 1 damage per hit and give none)."""
    out = {}
    for key, mob in monsters.items():
        if mob['boss'] or int(key) in summoners:
            out[key] = 'threat'
        elif hunting.assess(mob, me)['viable'] and mob['base_exp'] >= exp_min:
            out[key] = 'viable'
        else:
            out[key] = 'aggressive' if mob['aggressive'] else 'spare'
    return out


def hostile(field, monsters, kinds):
    """Why a field is dangerous to cross: boss spawns, summoners or rare aggressive threats."""
    why = set()
    for spawn in field['monsters']:
        kind = kinds.get(str(spawn['id']))
        if spawn.get('boss_spawn') or monsters.get(str(spawn['id']), {}).get('boss'):
            why.add('boss')
        if kind == 'threat' and not monsters[str(spawn['id'])]['boss']:
            why.add('summoner')
        if spawn['rare'] and kind == 'aggressive':
            why.add('rare_threat')
    return why


def active_danger(danger, level):
    """Maps where the character died less than DANGER_LEVELS base levels ago (see record_death)."""
    return sorted(m for m, d in (danger or {}).items() if level < d['level'] + DANGER_LEVELS and not d.get('forgiven'))


def record_death(danger, name, level, t, team=0):
    """danger.json update for one observed death: count, level and time of the last one. The first death there with
    party members around is forgiven: the bot goes back to them; a second one within DANGER_LEVELS is not."""
    entry = dict(danger.get(name, {'deaths': 0}))
    again = bool(entry['deaths']) and level < entry['level'] + DANGER_LEVELS
    entry.update(deaths=entry['deaths'] + 1, level=level, t=t, forgiven=bool(team and not again))
    return {**danger, name: entry}


def translate(policy, tables, danger=None, goto=None, meet=None):
    """Rules -> {config, blocks, mon, items, weights, gaps, mapping}. tables: monsters, fields,
    builds, equipment, summoners, shops. danger: maps where the character died (danger.json).
    goto (map, x, y): go there with OpenKore's own lockMap route and stay, fighting only
    back (the approach to the Job Changer); the hunt rules stay as they are.
    meet {map, x, y, radius}: test meeting point (scripts/r3_pair.py): hunt as usual but only
    inside that box of the hunt field, so two bots stay within sight of each other. Without x/y it only
    pins the hunt field (both bots on the same field, hunting it as usual)."""
    monsters, fields = tables['monsters'], tables['fields']['fields']
    character = policy['character']
    hunt = next((r['do']['hunt']['field'] for r in policy['rules'] if 'hunt' in r['do']), None)
    team = min(character.get('team', 0), TEAM_MAX) if hunt and not goto and character.get('support_map') == hunt else 0
    me = me_of({**character, 'team': team}, tables['equipment'])
    exp_min = max([r.get('requires', {}).get('base_exp_at_least', 0) for r in policy['rules']])
    kinds = classify(monsters, tables['summoners'], me, exp_min)
    solo = me_of({**character, 'team': 0}, tables['equipment']) if team else me
    route_kinds = classify(monsters, tables['summoners'], solo, exp_min) if team else kinds
    config, blocks, mon, items, weights, gaps, mapping = dict(BASE), [], {}, {}, {}, [], {}
    columns = {'viable': [1, 0], 'spare': [0, 0], 'aggressive': [0, 0], 'threat': [0, 0]}
    lock, gear_decision = None, None
    config['r1_team'] = str(team)

    def emit(rule, **keys):
        config.update(keys)
        mapping.setdefault(rule['id'], []).extend(keys)

    for rule in policy['rules']:
        do, req, rid = rule['do'], rule.get('requires', {}), rule['id']
        if 'hunt' in do:
            lock = do['hunt']['field']
            if lock not in fields:
                raise ValueError(f'{rid}: unknown field {lock}')
            emit(rule, lockMap=lock, attackAuto='2', route_randomWalk='1', route_randomWalk_inTown='0',
                 attackAuto_notInTown='1', itemsTakeAuto='2')
        elif 'attack' in do:
            # mon_control <attack>: 1 always attack, 0 only when it attacks first.
            kind = 'viable' if req.get('assess') == 'viable' else None
            for k in ([kind] if kind else ['spare', 'aggressive', 'threat']):
                columns[k][0] = 1 if do['attack'] == 'always' else 0
            mapping.setdefault(rid, []).append('mon_control.attack')
        elif do.get('teleport') and rule['on'] == 'attacked_by':
            columns['aggressive'][1] = 2  # teleport when it attacks; needs a Fly Wing
            mapping.setdefault(rid, []).append('mon_control.teleport=2')
        elif do.get('teleport') and rule['on'] == 'monster_near':
            columns['threat'][1] = -int(rule['value'])  # teleport at this distance
            mapping.setdefault(rid, []).append(f'mon_control.teleport=-{rule["value"]}')
        elif 'avoid_map' in do:
            wanted = set(req.get('field_has', []))
            for name in sorted(fields):
                if name in SUPPLY_MAPS or name == lock:
                    continue
                if hostile(fields[name], monsters, route_kinds) & wanted:
                    weights[name] = int(do['avoid_map'])
            for name in active_danger(danger, policy['character']['level']['base']):
                if name not in SUPPLY_MAPS and name != lock:
                    weights[name] = int(do['avoid_map'])
            if 'warps' in tables:  # Renewal-only links in OpenKore's table: never route there
                for name in unconfirmed_maps(tables['fields']['portals'], tables['warps']):
                    if name not in SUPPLY_MAPS and name != lock:
                        weights[name] = int(do['avoid_map'])
            mapping.setdefault(rid, []).append(f'routeweights x{len([w for w in weights if w not in TRANSPORT_WEIGHTS])}')
        elif 'warp_fee_max' in do:
            emit(rule, route_maxWarpFee=str(do['warp_fee_max']))
            for kind in do.get('avoid_transport', []):
                weights[kind] = 10000
            mapping[rid].extend(do.get('avoid_transport', []))
        elif 'use_skill' in do:
            # R2 combat skills: OpenKore's attackSkillSlot, only for a skill the character has
            # learned (lvl left empty: OpenKore uses the learned level) and only above the SP
            # share, so the server never refuses it for lack of SP.
            handle = do['use_skill']
            if handle not in skill_handles(policy):
                mapping.setdefault(rid, []).append(f'{handle} not learned')
                continue
            dist = str(do.get('dist', 1))
            blocks.append(('attackSkillSlot', handle, {'sp': f'> {req["sp_above_pct"]}%', 'dist': dist, 'maxDist': dist,
                                                       'maxAttempts': str(do.get('max_attempts', 3))}))
            mapping.setdefault(rid, []).append(f'attackSkillSlot {handle}')
        elif 'self_skill' in do:
            # Own heal or buff (OpenKore useSelf_skill), learned skills only: heal below an HP share,
            # buff while its status is missing; never below the SP share.
            handle = do['self_skill']
            if handle not in skill_handles(policy):
                mapping.setdefault(rid, []).append(f'{handle} not learned')
                continue
            keys = {'sp': f'> {req.get("sp_above_pct", 0)}%', 'timeout': '3', 'notWhileSitting': '1'}
            if rule['on'] == 'hp_below':
                keys['hp'] = f'< {rule["value"]}%'
            if do.get('status'):
                keys['whenStatusInactive'] = do['status']
            blocks.append(('useSelf_skill', handle, keys))
            mapping.setdefault(rid, []).append(f'useSelf_skill {handle}')
        elif 'party_skill' in do:
            # R5: heal or buff for party members within 8 cells (OpenKore partySkill), learned skills only.
            # target_timeout: a buff cast before the member came into view is not seen, so it is not repeated at once.
            handle = do['party_skill']
            if handle not in skill_handles(policy):
                mapping.setdefault(rid, []).append(f'{handle} not learned')
                continue
            keys = {'sp': f'> {req.get("sp_above_pct", 0)}%', 'notWhileSitting': '1',
                    'target_timeout': str(do.get('every_s', 3))}
            if rule['on'] == 'member_hp_below':
                keys['target_hp'] = f'< {rule["value"]}%'
            if do.get('status'):
                keys['target_whenStatusInactive'] = do['status']
            blocks.append(('partySkill', handle, keys))
            mapping.setdefault(rid, []).append(f'partySkill {handle}')
        elif 'guard_skill' in do:
            # R5 tank: take a monster that is fighting another member (OpenKore monsterSkill, condition of r1_follow).
            handle = do['guard_skill']
            if handle not in skill_handles(policy):
                mapping.setdefault(rid, []).append(f'{handle} not learned')
                continue
            blocks.append(('monsterSkill', handle, {'sp': f'> {req.get("sp_above_pct", 0)}%', 'notWhileSitting': '1',
                                                    'target_dist': '0..8', 'target_timeout': str(do.get('every_s', 15)),
                                                    'target_r1_on_member': '1'}))
            mapping.setdefault(rid, []).append(f'monsterSkill {handle}')
        elif 'follow_member' in do:
            emit(rule, r1_follow=','.join(do['follow_member']))  # bridge/r1/r1_follow.pl
        elif 'sit_until_sp' in do:
            # Rest also by SP: a rest (for HP, or for SP below the lower share) lasts until both are refilled.
            emit(rule, sitAuto_sp_lower=str(rule.get('value', 0)), sitAuto_sp_upper=str(do['sit_until_sp']))
        elif 'sit_until_hp' in do:
            emit(rule, sitAuto_hp_lower=str(rule['value']), sitAuto_hp_upper=str(do['sit_until_hp']))
        elif 'use_item' in do:
            # Item ids: names come from the kRO tables (Korean); getByNameList also matches ids.
            blocks.append(('useSelf_item', ','.join(str(i) for i in do['use_item']),
                           {'hp': f'< {rule["value"]}%', 'timeout': '2', 'notWhileSitting': '0'}))
            mapping.setdefault(rid, []).append('useSelf_item')
        elif 'sell_at' in do:
            emit(rule, sellAuto='1', sellAuto_npc=tables['shops'][do['sell_at']],
                 itemsMaxWeight_sellOrStore=str(rule['value']))
            items['all'] = '0 0 1'
            for item in do.get('keep', []):
                # keep_max: more food than this is loot (else it alone can hold the bag over the sell weight)
                most = do.get('keep_max', {}).get(str(item))
                items[str(item)] = f'{most} 0 1' if most else '0 0 0'
        elif 'buy' in do:
            buy = do['buy']
            blocks.append(('buyAuto', str(buy['item']), {'npc': tables['shops'][buy['at']],
                           'minAmount': str(buy['min']), 'maxAmount': str(buy['max']),
                           'zeny': f'>= {req["zeny_at_least"]}'}))
            mapping.setdefault(rid, []).append(f'buyAuto {buy["name"]}')
        elif 'upgrade_gear' in do:
            # agent/gear_plan.py: best owned item per slot (r1_equip_<slot> for the r1_equip
            # plugin: OpenKore's equipAuto reads numbers as inventory indexes) and at most one
            # NPC purchase (native buyAuto max 1, which counts equipped items too).
            up = do['upgrade_gear']
            gear = tables['builds'][up['build']].get('gear', {})
            decision = gear_plan.plan(policy['character'], tables['equipment'], gear, up['shops'],
                                      int(up['reserve_zeny']), gear_plan.field_mix(policy, tables),
                                      tables.get('size_fix'))
            for slot, iid in decision['equip'].items():
                config[f'r1_equip_{slot}'] = str(iid)
            if 'Bow' in gear.get('weapon_types', []):  # ammo: keep the arrows worn (a bow swap can drop them)
                config['r1_equip_arrow'] = str(ARROW)
            for iid in decision['equip'].values():
                items[str(iid)] = '1 0 0'  # never sell the planned gear
            # Nor owned gear this class can wear at a later level: selling it at the NPC
            # price would lose an upgrade the character already has.
            for iid in sorted(gear_plan.owned(policy['character'])):
                entry = tables['equipment'].get(str(iid))
                if entry and policy['character']['job'] in entry['jobs']:
                    items.setdefault(str(iid), '1 0 0')
            # One block per purchase, in plan order: OpenKore rechecks each block's zeny
            # condition after the previous buys, so the reserve holds for the whole trip.
            for b in decision['buys']:
                blocks.append(('buyAuto', str(b['id']), {'npc': tables['shops'][b['shop']],
                               'minAmount': '0', 'maxAmount': '1', 'price': str(b['price']),
                               'zeny': f'>= {b["price"] + int(up["reserve_zeny"])}'}))
            gear_decision = decision
            mapping.setdefault(rid, []).append(f'plugin:r1_equip x{len(decision["equip"])}'
                                               + ''.join(f', buyAuto {b["name"]}' for b in decision['buys']))
        elif 'raise_build' in do:
            build = tables['builds'][do['raise_build']]
            prefix = JOB_SKILL_PREFIX[policy['character']['job']]
            emit(rule, statsAddAuto='1', statsAddAuto_dontUseBonus='1',
                 statsAddAuto_list=', '.join(f'{v} {s}' for s, v in build['stats']),
                 skillsAddAuto='1',
                 skillsAddAuto_list=', '.join(f'{s} {v}' for s, v in build['skills'] if s.startswith(prefix)))
        elif do.get('teleport') and rule['on'] == 'hp_below':
            emit(rule, teleportAuto_hp=str(rule['value']))
        elif do.get('teleport') and rule['on'] == 'aggressives_at_least':
            emit(rule, teleportAuto_minAggressives=str(rule['value']))
        elif do.get('teleport') and rule['on'] == 'aggressives_at_least_in_field':
            # In the hunt field the common monsters were validated as viable: a larger pack.
            emit(rule, teleportAuto_minAggressivesInLock=str(rule['value']))
        elif do.get('move_away'):
            # bridge/r1/r1_flee.pl: with no Fly Wing, the same thresholds trigger OpenKore's
            # own route to the supply town without attacking on the way.
            mapping.setdefault(rid, []).append('plugin:r1_flee')
        elif do.get('regenerate_profile'):
            # Not an OpenKore key: scripts/run_r1.py regenerates from observed facts and
            # bridge/r1/r1_reload.pl applies it with OpenKore's own reload.
            mapping.setdefault(rid, []).append('supervisor:refit+r1_reload')
        elif do.get('respawn'):
            # Native: processDead sends the restart; lockMap routes back to the field.
            emit(rule, dcOnDeath='0')
        else:
            gaps.append({'rule': rid, 'on': rule['on'], 'do': do,
                         'why': GAP_REASONS.get(next(iter(do)), 'no native OpenKore equivalent')})

    # The hunt field is checked only when it is hunted: with goto the character goes
    # to goto and stays there, so a death on the field must not block the approach.
    if not goto and lock and hostile(fields[lock], monsters, route_kinds):
        raise ValueError(f'hunt field {lock} is hostile: {sorted(hostile(fields[lock], monsters, route_kinds))}')
    if not goto and lock in active_danger(danger, policy['character']['level']['base']):
        raise ValueError(f'hunt field {lock} is dangerous: died there')
    if meet and not goto:
        if meet['map'] != lock:
            raise ValueError(f"meeting point {meet['map']} is not the hunt field {lock}")
    if meet and not goto and meet.get('x') is None:
        mapping['meet'] = [f"lockMap {meet['map']} (whole field, both bots)"]
    elif meet and not goto:
        r = str(int(meet['radius']))
        config.update(lockMap_x=str(int(meet['x'])), lockMap_y=str(int(meet['y'])), lockMap_randX=r, lockMap_randY=r,
                      route_randomWalk='0')
        mapping['meet'] = [f"lockMap {meet['map']} {meet['x']} {meet['y']} +-{r}"]
    if goto:
        config.update(lockMap=goto[0], lockMap_x=str(goto[1]), lockMap_y=str(goto[2]), lockMap_randX='2',
                      lockMap_randY='2', route_randomWalk='0', attackAuto='1')
        mapping['goto'] = [f'lockMap {goto[0]} {goto[1]} {goto[2]}', 'attackAuto 1']
    for key in sorted(monsters, key=int):
        attack, teleport = columns[kinds[key]]
        mon[key] = (f'{attack} {teleport} 0 0 0 0 0 0 0', monsters[key]['name'], kinds[key])
    return {'config': config, 'blocks': blocks, 'mon': mon, 'items': items, 'weights': weights,
            'gaps': gaps, 'mapping': mapping, 'kinds': kinds, 'me': me, 'gear': gear_decision}


GAP_REASONS = {}


def map_hops(portals, start, blocked, warps=None):
    """Fewest map hops from start over the pinned portals (only links the server loads,
    when warps is given), not entering blocked maps."""
    out, queue = {start: 0}, deque([start])
    while queue:
        here = queue.popleft()
        if out[here] >= MAX_HOPS:
            continue
        for exit in portals.get(here, []):
            there = exit[2]
            if warps is not None and (here, there) not in warps:
                continue
            if there not in out and there not in blocked:
                out[there] = out[here] + 1
                queue.append(there)
    return out


def field_options(policy, tables, danger=None, current=None, history=None, limit=OPTIONS_MAX, prefer=None):
    """Validated hunt fields for the planner: within MAX_HOPS map hops of the supply
    town over portals that avoid hostile and dangerous maps, not hostile, no recent
    own death, viable common monsters and no aggressive common monster it cannot
    beat. Best `limit` (None: all) by score, plus the current and the preferred field when they still pass.
    Reachability on foot inside each map is OpenKore's (portalsLOS)."""
    monsters, fields = tables['monsters'], tables['fields']['fields']
    # An ally seen here has not necessarily agreed to travel or arrived at a destination.
    me = me_of({**policy['character'], 'team': 0}, tables['equipment'])
    kinds = classify(monsters, tables['summoners'], me, 1)
    wanted = {'boss', 'summoner', 'rare_threat'}
    dangerous = set(active_danger(danger, policy['character']['level']['base']))
    blocked = {n for n, f in fields.items() if hostile(f, monsters, kinds) & wanted} | dangerous
    hops = map_hops(tables['fields']['portals'], SUPPLY_TOWN, blocked - SUPPLY_MAPS, tables.get('warps'))
    history = history or {}
    out = []
    for name in sorted(fields):
        if name not in hops or name in blocked:
            continue
        facts = hunting.field_facts(name, fields[name], monsters, me, {})
        if not facts['exp_per_hit'] or facts['aggressive_threats']:
            continue
        own = history.get(name, {})
        job_value = sum(m['share'] * monsters[str(m['id'])].get('job_exp', 0) / m['hits']
                        for m in facts['monsters'] if m['viable'])
        score = facts['exp_per_hit'] * (1 - min(facts['danger'], .9)) / (1 + .25 * hops[name])
        out.append({'field_id': name, 'current': name == current, 'hops': hops[name], 'supply_round_trip_s': None,
                    'unsafe': [], 'score': round(score, 3), 'job_exp_per_hit': round(job_value, 2), **facts,
                    'history': {'kills': own.get('kills', 0), 'minutes': round(own.get('hunt_s', 0) / 60, 1),
                                'deaths': (danger or {}).get(name, {}).get('deaths', 0)}})
    out.sort(key=lambda o: (-o['score'], o['field_id']))
    best = out[:limit]
    best += [o for o in out[len(best):] if o['current'] or o['field_id'] == prefer]
    return best


def skill_handles(policy):
    """Skills of the policy's use_skill/self_skill/party_skill/guard_skill rules the character has learned (observed facts), in rule order."""
    learned = policy['character'].get('skills') or {}
    used = [r['do'].get('use_skill') or r['do'].get('self_skill') or r['do'].get('party_skill')
            or r['do'].get('guard_skill') for r in policy['rules']]
    return [h for h in used if h and learned.get(h, 0) > 0]


def render(result, template):
    """Profile files as text. template: the agent config.txt text the live profiles start from."""
    text = template
    for name in ('useSelf_item', 'buyAuto', 'equipAuto', 'attackSkillSlot', 'useSelf_skill', 'partySkill',
                 'monsterSkill'):  # drop the empty template blocks
        text = re.sub(rf'(?m)^{name} {{\n(?:.*\n)*?}}\n', '', text, count=1)
    for key, value in result['config'].items():
        line = f'{key} {value}'
        text, n = re.subn(rf'(?m)^{re.escape(key)}(?:[ \t].*)?$', lambda _: line, text, count=1)
        if not n:
            text += line + '\n'
    for name, value, keys in result['blocks']:
        text += f'\n{name} {value}'.rstrip() + ' {\n' + ''.join(f'\t{k} {v}\n' for k, v in keys.items()) + '}\n'
    mon = ['# Generated by scripts/build_r1_profile.py from config/r1-policy.json; do not edit.',
           '# <id>\t<attack> <teleport> <search> <skillcancel> <lv> <joblv> <hp> <sp> <weight>  # name (class)',
           'all\t0 0 0 0 0 0 0 0 0']
    mon += [f'{key}\t{cols}  # {name} ({kind})' for key, (cols, name, kind) in result['mon'].items()]
    items = ['# Generated by scripts/build_r1_profile.py; <item> <keep> <store> <sell>']
    items += [f'{key} {value}' for key, value in result['items'].items()]
    weights = ['# Generated by scripts/build_r1_profile.py; <map or transport> <weight>',
               'PORTAL 20', 'WARPTOSAVEMAP 200', 'ZENY 0.1', 'TICKET 100']
    weights += [f'{key} {value}' for key, value in sorted(result['weights'].items())]
    return {'config.txt': text, 'mon_control.txt': '\n'.join(mon) + '\n',
            'items_control.txt': '\n'.join(items) + '\n', 'routeweights.txt': '\n'.join(weights) + '\n'}


def load_tables():
    return {'monsters': hunting.load_monsters(), 'fields': hunting.load_fields(),
            'builds': build_policy.load_builds(),
            'equipment': build_policy.load_equipment(), 'size_fix': build_policy.load_size_fix(),
            'summoners': load_summoners(), 'shops': load_shops(),
            'warps': load_warps()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--policy', type=Path, default=ROOT/'config/r1-policy.json')
    parser.add_argument('--template', type=Path, required=True, help='agent config.txt to start from')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    result = translate(json.loads(args.policy.read_text(encoding='utf-8')), load_tables())
    args.out.mkdir(parents=True, exist_ok=True)
    for name, text in render(result, args.template.read_text(encoding='utf-8')).items():
        (args.out/name).write_text(text, encoding='utf-8', newline='\n')
    report = {'mapping': result['mapping'], 'gaps': result['gaps'],
              'avoided_maps': sorted(k for k in result['weights'] if k not in TRANSPORT_WEIGHTS),
              'classes': {k: sum(1 for v in result['kinds'].values() if v == k) for k in ('viable', 'spare', 'aggressive', 'threat')}}
    (args.out/'r1-report.json').write_text(json.dumps(report, indent=1, default=str) + '\n', encoding='utf-8')
    print(json.dumps({'gaps': [g['rule'] for g in result['gaps']], **{k: report[k] for k in ('classes',)},
                      'avoided_maps': len(report['avoided_maps'])}))


if __name__ == '__main__':
    main()
