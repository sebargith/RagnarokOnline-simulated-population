"""Read-only preview of two future classes, separate from R1's active catalog."""
import json

from agent import build_policy, gear_plan


CONFIG = build_policy.ROOT / 'config'
DRAFT = CONFIG / 'expansion.json'
PREFIX = {'Merchant': 'MC_', 'Thief': 'TF_'}
# First Job Changer and M1Travel check these at the NPC. NV_BASIC 9 is
# the novice build step, not a separate condition in the NPC script.
REQUIREMENTS = dict(job_id=0, min_job_level=10, points_skill=0,
                    map='prontera', npc='First Job Changer')


def _skill_blockers(steps, tree, prefix):
    if not steps or steps[0] != ['NV_BASIC', 9] or len(steps) == 1:
        return ['missing_novice_or_class_skills']
    learned = {}
    for name, level in steps[1:]:
        if name not in tree or not name.startswith(prefix):
            return ['unknown_class_skill']
        skill = tree[name]
        if not learned.get(name, 0) < level <= skill['max']:
            return ['invalid_skill_level']
        if any(learned.get(key, 0) < needed for key, needed in skill.get('requires', {}).items()):
            return ['missing_skill_prerequisite']
        learned[name] = level
    # Both first classes cap at Job 50. Novice points do not carry over.
    return ['over_skill_budget'] if sum(learned.values()) > 49 else []


def compatibility(job, base_level):
    """Check the draft against pinned tables for the given prospective class.

    Compatible means the build, skill sequence and gear options fit. It grants
    no eligibility or authority. R1 still needs job and prefix support, a
    matching policy and fresh server checks of the novice and actual inventory.
    """
    blockers = []
    report = dict(compatible=False, active=False, blockers=blockers, requirements=REQUIREMENTS.copy(),
                  build=None, equipment={})
    if not isinstance(job, str) or job not in PREFIX:
        blockers.append('unknown_expansion_class')
        return report
    if type(base_level) is not int or not 1 <= base_level <= 99:
        blockers.append('unknown_base_level')
        return report
    try:
        draft = json.loads(DRAFT.read_text(encoding='utf-8'))
        gear_table = json.loads((CONFIG / 'p5-equipment.json').read_text(encoding='utf-8'))
        pinned = json.loads((CONFIG / 'versions.json').read_text(encoding='utf-8'))['rathena']['commit']
        if (draft['source']['rathena_commit'] != pinned or gear_table['source']['rathena_commit'] != pinned
                or gear_table['source']['item_db'] != 'db/pre-re/item_db_equip.yml'):
            blockers.append('source_mismatch')
            return report
        profile = draft['profiles'][job]
        # Use the existing novice-thief build without forking it. Merchant
        # lives only in expansion.json, outside the active build registry.
        builds = build_policy.load_builds(DRAFT if job == 'Merchant' else None)
        build = builds[profile['build']]
        report.update(build=build, build_id=profile['build'], skill_prefix=PREFIX[job])
        if build['target_class'] != job or not build['stats']:
            blockers.append('incompatible_build')
        blockers.extend(_skill_blockers(build['skills'], profile['skill_tree'], PREFIX[job]))
        character = dict(job=job, level=dict(base=base_level))
        # Starter equipment plus two examples from the normal Prontera shops.
        # A locked upgrade does not prevent keeping compatible starter gear.
        for slot, iid, shop in [('weapon', 1201, None), ('armor', 2301, None),
                                ('weapon', profile['weapon'], 'Weapon Dealer#prt'),
                                ('shield', 2101, 'Armor Dealer#prt')]:
            item = gear_table['items'][str(iid)]
            if (build_policy._slot(item) != slot or (shop and shop not in item['shops'])
                    or (not shop and iid not in gear_table['source']['start_items'])):
                blockers.append('invalid_equipment_source')
                continue
            if not gear_plan.wearable(item, character, build['gear']):
                if not shop or base_level >= item['min_level']:
                    blockers.append('incompatible_equipment')
                continue
            report['equipment'].setdefault(slot, []).append(iid)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        blockers.append('missing_or_invalid_profile_data')
        return report
    report['compatible'] = not blockers
    return report
