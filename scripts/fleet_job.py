"""Validation and reporting for one opt-in class change during a fleet run."""
from collections import Counter

from agent import gear_plan
from agent.build_policy import hunt_rule
from scripts import build_r1_profile as profile


def projected_profile(snapshot, name, job, policy, tables, danger, *, changed=False):
    """Check the bridge's own character and equipment before Confirm and again after the packet."""
    progress, level = snapshot['progress'], snapshot['level']
    if (snapshot['name'] != name or policy['identity'] != name or snapshot['dead']
            or not snapshot['inventory_ready'] or snapshot['inventory_truncated']
            or not progress['stats_ready'] or not level['base'] or not snapshot['hp_max']):
        raise ValueError('identity or character state unconfirmed')
    if progress['job'] != (job if changed else 'Novice') or level['job'] != (1 if changed else 10):
        raise ValueError('unexpected class or job level')
    skills = {s['handle']: s['lv'] for s in progress['skills'] if s['lv']}
    if not changed and (progress['points_skill'] != 0 or skills.get('NV_BASIC') != 9):
        raise ValueError('Novice skill requirements unconfirmed')
    rules = [r['do'] for r in policy['rules']]
    builds = [r['raise_build'] for r in rules if 'raise_build' in r]
    gear_builds = [r['upgrade_gear']['build'] for r in rules if 'upgrade_gear' in r]
    if len(builds) != 1 or gear_builds != builds:
        raise ValueError('expected one matching stat, skill and equipment build')
    build = tables['builds'][builds[0]]
    if build['target_class'] != job or not build['gear']['weapon_types']:
        raise ValueError('class and build disagree')
    inventory, equipped = Counter(), []
    for item in snapshot['inventory']:
        if item['amount'] <= 0 or (str(item['name_id']) in tables['equipment'] and not item['identified']):
            raise ValueError('incomplete inventory or unidentified equipment')
        inventory[str(item['name_id'])] += item['amount']
        if item['equipped']:
            equipped.append(item['name_id'])
    facts = {'job': job, 'level': {'base': level['base'], 'job': 1}, 'zeny': snapshot['zeny'],
             'hp_max': snapshot['hp_max'], 'stats': {k: s['value'] for k, s in progress['stats'].items()},
             'inventory': dict(inventory), 'equipped': sorted(equipped), 'skills': skills}
    gear, equipment = build['gear'], tables['equipment']
    for iid in equipped:
        if iid == profile.ARROW and job == 'Archer':
            continue
        if not gear_plan.wearable(equipment[str(iid)], facts, gear):
            raise ValueError('incompatible equipped item')
    if job == 'Archer' and inventory[str(profile.ARROW)] <= 0:
        raise ValueError('no arrows in inventory')
    projected = dict(policy, character=facts, rules=list(policy['rules']))
    options = profile.field_options(projected, tables, danger)
    if not options:
        raise ValueError('no safe field for this class')
    # The previous class's destination may no longer be viable. Dry-run a validated one.
    rule = hunt_rule(projected)
    hunt = dict(rule['do']['hunt'], field=options[0]['field_id'])
    projected['rules'][projected['rules'].index(rule)] = dict(rule, do=dict(rule['do'], hunt=hunt))
    result = profile.translate(projected, tables, danger)
    if (not result['config']['skillsAddAuto_list'] or not result['config']['statsAddAuto_list']
            or 'weapon' not in result['gear']['facts']['current']):
        raise ValueError('no usable owned weapon or incomplete build')
    return facts


def combined(first, second):
    """Preserve both watch summaries, excluding the manual NPC dialogue from gameplay guards."""
    out = {'legs': [first, second], 'stop_reason': second['stop_reason'],
           'started': first['started'], 'ended': second['ended']}
    for k in ('span_s', 'kills', 'base_exp', 'job_exp', 'disconnects', 'teleports', 'gpu_busy_s'):
        out[k] = first[k] + second[k]
    for k in ('kills', 'base_exp', 'job_exp'):
        out[k + '_per_h'] = round(3600 * out[k] / out['span_s'], 1) if out['span_s'] else None
    for k in ('deaths', 'unexpected', 'flees', 'npc_dialogs', 'refits', 'field_decisions',
              'social_requests', 'refit_requests'):
        out[k] = first[k] + second[k]
    out['maps_visited'] = sorted(set(first['maps_visited']) | set(second['maps_visited']))
    out['time_share_s'] = {k: v + second['time_share_s'][k] for k, v in first['time_share_s'].items()}
    out['skills'] = {}
    for k, v in first['skills'].items():
        other = second['skills'][k]
        if k == 'party_uses':
            out['skills'][k] = {p: dict(Counter(v.get(p, {})) + Counter(other.get(p, {}))) for p in v.keys() | other.keys()}
        else:
            out['skills'][k] = dict(Counter(v) + Counter(other)) if isinstance(v, dict) else v + other
    stats = [leg['social_stats'] for leg in (first, second) if leg['social_stats']]
    out['social_stats'] = {k: (stats[-1][k] if k == 'audience_only' else sum(s.get(k, 0) for s in stats))
                           for k in set().union(*stats)} if stats else None
    a, b = first['resources'], second['resources']
    resources = out['resources'] = {'samples': a['samples'] + b['samples'], 'cpu_pct_one_core': None}
    measured = [(leg['span_s'], leg['resources']['cpu_pct_one_core']) for leg in (first, second)
                if leg['span_s'] and leg['resources']['cpu_pct_one_core'] is not None]
    if measured:
        resources['cpu_pct_one_core'] = round(sum(t * cpu for t, cpu in measured) / sum(t for t, _ in measured), 2)
    for k in (a.keys() | b.keys()) - resources.keys():
        values = [r[k] for r in (a, b) if r.get(k) is not None]
        if k == 'gpu_used_mib':
            resources[k] = [min(v[0] for v in values), max(v[1] for v in values)] if values else None
        else:
            resources[k] = (min(values) if '_min_' in k else max(values)) if values else None
    return out
