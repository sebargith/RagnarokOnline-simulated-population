"""R1 runner: one character on OpenKore --ai=auto with the profile generated from
its policy (config/r1-policy*.json), plus a read-only observer.

--character tarin (account 2000030, runtime/r1/, port 8772) or nilo (account
2000031, runtime/r1-nilo/, port 8773). Profile, logs, observer events and process
registry live in the character's own directory. The existing password is read
from the P1/P5 secrets and never printed; P1/P5 files and checkpoints are not
modified. Nothing here sends a game action: OpenKore's own AI acts, the observer
only writes events.

  preflight  services, ports, registries, RAM and GPU (read-only)
  prepare    write the profile
  start      launch the client (refuses if a P1 or R1 client is registered)
  watch      run up to --seconds with stop guards, then stop and summarize
  stop       stop the R1 client
  report     summarize the character's observer events
  campaign   one unattended run of --seconds: auto until Job 10, the first-job step,
             the policy for the new class and auto again until the budget ends
  class-refit  after a completed first-job: field decision and profile for the new class

Field choice: at prepare and on each base level-up or death, the planner role
(Groq, Gemma fallback) picks one field among code-validated options
(build_r1_profile.field_options); a failed or late answer keeps the current field
or takes the best-scored one. The decision is applied at the single sync point
(regenerate the profile, r1_reload). Each death is recorded in danger.json and the
map is avoided for a few levels.
  first-job  irreversible class change on the reconciled bridge: the R1 profile
             in --ai=manual with m1_bridge (own port), travel to the Job Changer,
             one first_job request; success only from the server's job packet
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import time
import zlib
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent.build_policy import hunt_rule
from agent.lessons import Lessons
from agent.session_review import review_session
from scripts import m1, build_r1_profile
from scripts.sysinfo import process_memory, ram_sample
from agent.social import write_request

# Per character: login, bridge port, client name, runtime dir, secrets, policy and
# the registries of other profiles on the same account (never run two at once).
CHARACTERS = {
    'tarin': {'name': 'Tarin', 'userid': 'p1solo', 'port': 8772, 'client': 'r1-tarin', 'dir': 'r1',
              'secrets': 'p1/secrets.json', 'policy': 'config/r1-policy.json', 'same_account': ['p1/processes.json']},
    'nilo': {'name': 'Nilo', 'userid': 'p5novice', 'port': 8773, 'client': 'r1-nilo', 'dir': 'r1-nilo',
             'secrets': 'p5/secrets.json', 'policy': 'config/r1-policy-nilo.json', 'same_account': ['p5/processes.json']},
    'sela': {'name': 'Sela', 'userid': 'r5novice', 'port': 8774, 'client': 'r1-sela', 'dir': 'r1-sela',
             'secrets': 'r5/secrets.json', 'policy': 'config/r1-policy-sela.json', 'same_account': []},  # R5
    # Result 3 test characters (scripts/create_test_character.py): first classes created at a useful level.
    'lia': {'name': 'Lia', 'userid': 'r6acolyte', 'port': 8775, 'client': 'r1-lia', 'dir': 'r1-lia',
            'secrets': 'r6-lia/secrets.json', 'policy': 'config/r1-policy-lia.json', 'same_account': []},
    'bram': {'name': 'Bram', 'userid': 'r6archer', 'port': 8776, 'client': 'r1-bram', 'dir': 'r1-bram',
             'secrets': 'r6-bram/secrets.json', 'policy': 'config/r1-policy-bram.json', 'same_account': []},
}
WHO = 'tarin'
NAME, USERID, PORT, CLIENT = 'Tarin', 'p1solo', 8772, 'r1-tarin'
PLUGINS = 'r1_observer,r1_social,r1_act,r1_reload,r1_flee,r1_equip,r1_follow,r1_life,r1_live,raiseStat,raiseSkill'
JOBS = {0: 'Novice', 1: 'Swordman', 3: 'Archer', 4: 'Acolyte'}  # OpenKore jobID -> classes the generator knows skill prefixes for
RELOAD_CONFIRM_S = 60
SUPPLY_AI = {'sellAuto', 'buyAuto', 'storageAuto'}
DEAL_ZENY_MAX = 1000  # r1_act.pl ZENY_MAX: the most a trade may carry
CONSUMED = {512, 507, 601}  # useSelf_item Apple/Red Herb, teleport Fly Wing
RAM_MIN, GPU_MAX = 2 * 1024**3, 14336
DEATHS_MAX, DEATH_WINDOW_S = 3, 900
EVENTS_WINDOW_S = 1800  # watch keeps this much of the session in memory; the final summary rereads the file
FLY_WING = '601'
JOB_CHANGER = ('prontera', 153, 190)  # config/npc/first-job-changer.txt; the first-job step talks from here
APPROACH_S, APPROACH_NEAR = 900, 3
GEAR_REFIT_S = 120  # at most one gear-only refit per this many seconds
# A level-up within this long of arriving on a field that is still a validated (not dangerous) option keeps it,
# without asking the planner: a novice levels every few minutes and moving each time cost 20 % of the time (R5).
MIN_STAY_S = 1200
TEAM_FRESH_S, TEAM_REFIT_S = 10, 20  # two observer intervals; only increases can wait for a refit
KEEP_SHARE = .9    # without the planner: keep the current field while it scores at least this share of the best
SPREAD_SHARE = .95 # else pick among options this close to the best, by identity, so bots spread over maps
EXPLORE_SHARE = .80  # after a full stint, an explorer accepts slower progress for a new, no riskier field


def local_field(options, current, who, level, step='level', memories=None, explore=False):
    """Rank only comparable validated fields. Never treat a preference as permission."""
    from agent.hunting import temperament
    mood = temperament(who)
    best = options[0]['score']
    score = {o['field_id']: o['score'] for o in options}
    near = [o for o in options if o['score'] >= SPREAD_SHARE * best]

    def experience(o):
        own = (memories or {}).get(o['field_id'], {})
        # These observations may overlap. Never add the two sets of counters.
        return {k: max(own.get(k, 0), o.get('history', {}).get(k, 0)) for k in ('kills', 'minutes', 'deaths')}

    def new(o):
        seen = experience(o)
        return not seen['deaths'] and not seen['kills'] and seen['minutes'] < 1

    curious = mood == 'explorer' and step == 'level'
    fresh = [o for o in near if new(o) and o['field_id'] != current]
    if current in score and score[current] >= KEEP_SHARE * best:
        here = next(o for o in options if o['field_id'] == current)
        # Ordinary 5% ties are rare in the pinned profiles. Only a settled explorer
        # may deliberately give up yield. Never relax the danger or travel filters.
        if explore and curious and experience(here)['minutes'] >= MIN_STAY_S / 60:
            fresh = [o for o in options if o['field_id'] != current and o['score'] >= EXPLORE_SHARE * best
                     and o.get('danger', 0) <= here.get('danger', 0) and new(o)]
            if fresh:
                # Only expand the usual shortlist when it contains no fresh alternative.
                fresh = [o for o in fresh if o['score'] >= SPREAD_SHARE * best] or fresh[:1]
        else:
            fresh = []
        if not fresh:
            return current, f'kept: {score[current]} of best {best}'
    if step == 'job':
        reason = 'progress towards novice job 10'
        value = max(o.get('job_exp_per_hit', 0) for o in near)
        near = [o for o in near if o.get('job_exp_per_hit', 0) == value]
    elif curious and fresh:
        near = fresh
        reason = 'explore an unfamiliar field'
    elif step in ('save', 'buy'):
        reason = 'stay near supplies while saving or shopping'
        hops = min(o.get('hops', 0) for o in near)
        near = [o for o in near if o.get('hops', 0) == hops]
    else:
        reason = 'progress towards a level'

    def rank(o):
        if mood == 'prudent':
            return (bool(experience(o)['deaths']), o.get('danger', 0))
        if mood == 'ambitious':
            return (-o.get('exp_per_hit', 0),)
        return (experience(o)['minutes'],)

    top = min(map(rank, near))
    tied = [o['field_id'] for o in near if rank(o) == top]
    pick = tied[zlib.crc32(f'{who}|{level}'.encode()) % len(tied)]
    return pick, f'{mood}: {reason}; preferred {tied}'
GPU_EVERY_S = 60  # nvidia-smi costs ~70 ms: the GPU guard reads it once a minute
ROTATE_BYTES = 16 * 2**20  # start: a larger events.jsonl is moved aside first


def use(who):
    """Select the character every command acts on."""
    global WHO, NAME, USERID, PORT, CLIENT
    c = CHARACTERS[who]
    WHO, NAME, USERID, PORT, CLIENT = who, c['name'], c['userid'], c['port'], c['client']


def default_policy():
    return ROOT/CHARACTERS[WHO]['policy']


def same_account(runtime):
    """Registered clients of other profiles on this account."""
    return [n for n in CHARACTERS[WHO]['same_account'] if (runtime.resolve()/n).exists()]


def bind_runtime(runtime):
    """Point scripts/m1.py at the shared workspace (vendor/ and runtime/ beside this checkout's parent)."""
    base = runtime.resolve().parent
    m1.ROOT, m1.RUN, m1.VENDOR = base, runtime.resolve(), base/'vendor'
    m1.RA, m1.OK = m1.VENDOR/'rathena', m1.VENDOR/'openkore'
    m1.DB, m1.PERL = m1.VENDOR/'mariadb/bin', m1.VENDOR/'strawberry-perl'


def paths(runtime):
    base = runtime.resolve()/CHARACTERS[WHO]['dir']
    return {'base': base, 'profile': base/'openkore'/WHO, 'observer': base/'observer',
            'events': base/'observer/events.jsonl', 'summary': base/'summary.json',
            'field': base/'field.json', 'decisions': base/'field-decisions.jsonl', 'danger': base/'danger.json',
            'effective': base/'policy-effective.json', 'gear': base/'gear-decisions.jsonl', 'lessons': base/'lessons.json',
            'life': base/'life.json', 'memories': base/'memories.json'}


def load(path, default):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def community():
    """Experimental behaviors are opt-in, even if a key is missing or has a non-boolean value."""
    try:
        settings = load(ROOT/'config/community.json', {})
    except (OSError, ValueError, RecursionError):
        return set()
    if not isinstance(settings, dict):
        return set()
    return {key for key in ('requests', 'initiative', 'activities', 'knowledge', 'web') if settings.get(key) is True}


def effective_policy(runtime, policy_path=None):
    """The configured rules with the facts last applied (observed character and chosen
    field), so a rule added to the policy file reaches a running character at its next refit."""
    p = paths(runtime)
    configured = json.loads(Path(policy_path or default_policy()).read_text(encoding='utf-8'))
    if p['effective'].exists() and policy_path is None:
        applied = load(p['effective'], None)
        configured['character'] = applied['character']
        rules = configured['rules']
        rules[rules.index(hunt_rule(configured))] = hunt_rule(applied)  # the field last applied
    return configured


def with_field(policy, field):
    policy = json.loads(json.dumps(policy))
    hunt_rule(policy)['do']['hunt']['field'] = field
    return policy


def applied_policy(runtime, policy_path=None):
    """effective_policy with the field of field.json, or of an active test meeting point:
    what prepare generates from."""
    policy = effective_policy(runtime, policy_path)
    meet = active_meet(runtime)
    field = meet['map'] if meet else load(paths(runtime)['field'], {}).get('field_id')
    return with_field(policy, field) if field else policy


def current_field(runtime):
    """The hunt field this bot is on now: an active test meeting point, else its last decision."""
    meet = active_meet(runtime)
    return meet['map'] if meet else load(paths(runtime)['field'], {}).get('field_id')


def follows(runtime):
    """Party members this bot follows, in order (its follow_member rule); [] for one that leads the way."""
    rules = effective_policy(runtime)['rules']
    return next((r['do']['follow_member'] for r in rules if 'follow_member' in r['do']), [])


def meet_path(runtime):
    return runtime.resolve()/'shared/meet.json'


def active_meet(runtime):
    """The test meeting point shared by every bot (scripts/r3_pair.py), until it expires."""
    meet = load(meet_path(runtime), None)
    return meet if meet and meet.get('until', 0) > time.time() else None


def walkable_share(name, x, y, radius):
    """Share of walkable cells in the box (OpenKore .fld2: bit 1 = walkable), or None without the map."""
    import gzip
    base = ROOT.parent/'vendor/openkore/fields'
    for path in (base/f'{name}.fld2.gz', base/f'{name}.fld2'):
        if path.exists():
            raw = path.read_bytes()
            raw = gzip.decompress(raw) if path.suffix == '.gz' else raw
            w, h = int.from_bytes(raw[0:2], 'little'), int.from_bytes(raw[2:4], 'little')
            cells = [raw[4 + cy * w + cx] & 1 for cy in range(max(0, y - radius), min(h, y + radius + 1))
                     for cx in range(max(0, x - radius), min(w, x + radius + 1))]
            return sum(cells) / len(cells) if cells else 0.0
    return None


def meet_key(meet):
    return meet and {k: meet.get(k) for k in ('map', 'x', 'y', 'radius')}


def set_meet(runtime, spec, seconds):
    """Write (spec 'map:x:y[:radius]', or 'map' for the whole field) or clear (spec None) the shared
    test meeting point."""
    path = meet_path(runtime)
    if spec is None:
        path.unlink(missing_ok=True)
        return None
    parts = spec.split(':')
    if len(parts) == 1:
        if parts[0] not in build_r1_profile.load_tables()['fields']['fields']:
            raise ValueError(f'meeting point: unknown field {parts[0]}')
        meet = {'map': parts[0], 'until': time.time() + seconds}
        path.parent.mkdir(parents=True, exist_ok=True)
        m1.write(path, json.dumps(meet, indent=1))
        return meet
    if len(parts) not in (3, 4):
        raise ValueError('meeting point: map:x:y[:radius] or map')
    meet = {'map': parts[0], 'x': int(parts[1]), 'y': int(parts[2]), 'radius': int(parts[3]) if len(parts) == 4 else 5}
    if meet['map'] not in build_r1_profile.load_tables()['fields']['fields']:
        raise ValueError(f"meeting point: unknown field {meet['map']}")
    if not 2 <= meet['radius'] <= 10:
        raise ValueError('meeting point: radius 2..10 (public chat reaches about 9 cells)')
    share = walkable_share(meet['map'], meet['x'], meet['y'], meet['radius'])
    if share is None or share < 0.6:
        raise ValueError(f'meeting point: box mostly unwalkable ({share})')
    meet.update(until=time.time() + seconds, walkable=round(share, 2))
    path.parent.mkdir(parents=True, exist_ok=True)
    m1.write(path, json.dumps(meet, indent=1))
    return meet


def bind(runtime):
    bind_runtime(runtime)
    m1.RUN = paths(runtime)['base']
    (m1.RUN/'logs').mkdir(parents=True, exist_ok=True)


def prepare(runtime, policy_path=None, character=None, goto=None):
    """Write the profile. With character (observed facts), only the generated
    files are rewritten, for r1_reload to apply in place. goto: see translate."""
    p, template = paths(runtime), runtime.resolve()/'openkore/agent'
    password = json.loads((runtime.resolve()/CHARACTERS[WHO]['secrets']).read_text())['password']
    policy = applied_policy(runtime, policy_path)
    if SKILLS_OFF:  # R2 A/B control arm: the same profile without combat skills
        policy['rules'] = [r for r in policy['rules'] if 'use_skill' not in r['do']]
    if policy['identity'] != NAME:
        raise ValueError(f'policy is for {policy["identity"]}, not {NAME}')
    if character:
        policy['character'] = dict(character)
        if goto or character.get('support_map') != hunt_rule(policy)['do']['hunt']['field']:
            policy['character'].pop('team', None)
            policy['character'].pop('support_map', None)
    else:
        policy['character'].pop('team', None)  # a session starts alone until the party is seen on the field
        policy['character'].pop('support_map', None)
        c = policy['character']
        c['wary'] = Lessons(p['lessons'], NAME).wary(c['level']['base'], c['hp_max'])
    result = build_r1_profile.translate(policy, build_r1_profile.load_tables(), load(p['danger'], {}), goto,
                                        active_meet(runtime))
    result['config']['r1_favors'] = '1' if 'requests' in community() and not goto else '0'
    result['config']['r1_favor_heal'] = '1' if any(
        kind == 'partySkill' and handle == 'AL_HEAL' for kind, handle, _ in result['blocks']) else '0'
    p['base'].mkdir(parents=True, exist_ok=True)
    writing = p['base']/'profile.incomplete'
    m1.write(writing, 'regenerate before starting')
    if result.get('gear'):  # docs/PROGRESSION_ECONOMY.md E2: every gear decision with its facts
        with p['gear'].open('a', encoding='utf-8') as f:
            f.write(json.dumps({'t': time.time(), **result['gear']}) + '\n')
    files = build_r1_profile.render(result, (template/'config.txt').read_text(encoding='utf-8'))
    for key, value in {'username': USERID, 'password': password}.items():
        files['config.txt'] = re.sub(rf'(?m)^{key}(?:[ \t].*)?$', lambda _: f'{key} {value}', files['config.txt'], count=1)
    p['profile'].mkdir(parents=True, exist_ok=True)
    (p['profile']/'logs').mkdir(exist_ok=True)
    p['observer'].mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        m1.write(p['profile']/name, text)
    m1.write(p['effective'], json.dumps(policy, indent=1, ensure_ascii=False))
    if character:
        writing.unlink()
        return result
    for name in ('servers.txt', 'timeouts.txt'):
        shutil.copyfile(template/name, p['profile']/name)
    # The profile is first in --tables, so OpenKore's shop/portal recording
    # writes these copies instead of the pinned vendor tables.
    for name in build_r1_profile.WRITTEN_TABLES:
        shutil.copyfile(m1.OK/'tables'/name, p['profile']/name)
    sys_txt = (template/'sys.txt').read_text()
    sys_txt = re.sub(r'(?m)^loadPlugins_list.*$', f'loadPlugins_list {PLUGINS}', sys_txt)
    m1.write(p['profile']/'sys.txt', sys_txt)
    report = {'mapping': result['mapping'], 'gaps': result['gaps'],
              'avoided_maps': sorted(k for k in result['weights'] if k not in build_r1_profile.TRANSPORT_WEIGHTS)}
    m1.write(p['base']/'profile-report.json', json.dumps(report, indent=1, default=str))
    writing.unlink()
    print(f'R1 profile ready: {p["profile"]} (gaps: {[g["rule"] for g in result["gaps"]]})')
    return result


class FieldChoice:
    """One field decision at a time: validated options, one planner request, and a
    deterministic answer when the planner fails, is late or is off."""
    def __init__(self, runtime, service=None):
        from agent.field_planner import FieldPlanner
        self.runtime, self.service = runtime, service
        self.planner = FieldPlanner(service, who=WHO) if service else None
        self.pending = None
        self.prefer = None  # () -> field agreed with the party (R4), kept while it is a validated option
        self.life = self.memories = None

    def start(self, policy, why, history=None, history_until=None, *, meeting=None):
        """history: own kills and hunting time per map since the last decision, up to
        history_until (recorded, so the next watch leg counts from there)."""
        if self.pending:
            raise RuntimeError('one field decision at a time')
        p = paths(self.runtime)
        last = load(p['field'], {})
        current = last.get('field_id') or hunt_rule(policy)['do']['hunt']['field']
        stored = last.get('history', {})
        for name, h in (history or {}).items():
            row = stored.setdefault(name, {'kills': 0, 'hunt_s': 0})
            row['kills'] += h['kills']; row['hunt_s'] += h['hunt_s']
        prefer = self.prefer() if self.prefer and why != 'party_left' else None
        if meeting:
            prefer = meeting
        options = build_r1_profile.field_options(policy, build_r1_profile.load_tables(), load(p['danger'], {}),
                                                 current, stored, prefer=prefer)
        if not options:
            raise ValueError('no validated field option')
        if meeting and not any(o['field_id'] == meeting for o in options):
            raise ValueError('meeting field no longer safe')
        keep = current if any(o['current'] for o in options) else None
        c = policy['character']
        facts = {'level': c['level'], 'job': c['job'], 'stats': c['stats'], 'hp_max': c['hp_max']}
        from agent.hunting import temperament
        facts['temperament'] = temperament(NAME)
        if self.life:
            facts['intent'] = self.life.plan()
        elif why != 'class_change':
            from agent.life import personal_plan
            facts['intent'] = personal_plan(load(p['life'], {}).get('goal'), c.get('zeny'))
            job = c['level'].get('job')
            if c['job'] == 'Novice' and job and job < 10:
                facts['intent'] = personal_plan({'kind': 'job', 'n': 10}, None)
        maps = self.memories.state['maps'] if self.memories else load(p['memories'], {}).get('maps', {})
        since = last.get('since', last.get('t')) if last.get('field_id') else None
        stay = bool(why == 'level_up' and keep and since and time.time() - since < MIN_STAY_S)
        self.pending = {'why': why, 'options': options, 'current': keep, 'previous': current, 'history': stored,
                        'history_until': history_until or time.time(), 'facts': facts, 't': time.time(),
                        'since': since, 'stay': stay, 'maps': maps, 'meeting': meeting}
        if self.planner and not stay and why not in ('party_left', 'explore') and not meeting:
            self.planner.request(facts, options, keep, temperament(NAME), why)
        return self.pending

    def poll(self):
        """None while waiting; else the decision, recorded in field.json and field-decisions.jsonl."""
        q = self.pending
        if not q:
            return None
        if q.get('meeting'):
            result = {'status': 'local', 'reason': 'scheduled visit'}
        elif q['why'] == 'explore':
            result = {'status': 'local', 'reason': 'curiosity'}
        elif q['why'] == 'party_left':
            result = {'status': 'local', 'reason': 'support lost'}
        elif q.get('stay'):
            result = {'status': 'kept', 'reason': 'min_stay'}
        else:
            result = self.planner.poll() if self.planner else {'status': 'local', 'reason': 'no_planner'}
        if result is None:
            return None
        self.pending = None
        if q.get('obsolete'):
            return None  # a local safety decision superseded this request
        ids = [o['field_id'] for o in q['options']]
        # Left alone where it is too dangerous without the party: nothing to keep.
        prefer = self.prefer() if self.prefer and q['why'] != 'party_left' else None
        if q.get('meeting') in ids:
            field, decision, reason = q['meeting'], 'appointment', 'time for a planned visit to a safe field'
        elif prefer in ids:
            field, decision, reason = prefer, 'party_plan', 'kept the field agreed with the party'
        elif q.get('stay'):
            field, decision = q['current'], 'min_stay'
            reason = f"arrived {round(time.time() - q['since'])} s ago (< {MIN_STAY_S} s) and still a validated option"
        elif result['status'] == 'local':
            intent = q['facts'].get('intent') or {}
            field, reason = local_field(q['options'], q['current'], NAME, (q['facts'].get('level') or {}).get('base'),
                                        intent.get('step', 'level'), q.get('maps'), explore=q['why'] in ('level_up', 'explore'))
            decision = 'local'
        elif result['status'] == 'proposed' and result['proposal']['field_id'] in ids:
            field, decision, reason = result['proposal']['field_id'], 'planner', result['proposal']['reason']
        else:
            field = q['current'] or ids[0]
            decision, reason = 'local_fallback', f"planner {result['status']}: {result.get('reason')}"
        record = {'t': time.time(), 'trigger': q['why'], 'field_id': field, 'previous': q['previous'],
                  'decision': decision, 'reason': reason, 'served_by': result.get('served_by'),
                  'degraded': result.get('degraded'), 'facts': q['facts'],
                  'options': [[o['field_id'], o['score']] for o in q['options']], 'history': q['history'],
                  'history_until': q['history_until'],
                  # arrival on this field; a session start counts from now (time offline is not time on the field)
                  'since': q['since'] if field == q['previous'] and q.get('since') and q['why'] != 'start'
                  else time.time()}
        p = paths(self.runtime)
        m1.write(p['field'], json.dumps(record, indent=1))
        with p['decisions'].open('a', encoding='utf-8') as f:
            f.write(json.dumps(record) + '\n')
        return record

    def decide(self, policy, why, history=None, timeout=110):
        """Synchronous decision (before a client runs)."""
        self.start(policy, why, history)
        end = time.time() + timeout
        while True:
            out = self.poll()
            if out:
                return out
            if time.time() > end:
                raise TimeoutError('field decision')
            time.sleep(.5)


def planner_service():
    from inference.roles import build_role
    return build_role('planner')  # cloud primary, local fallback, explicit errors


def field_history(events):
    """Own kills and hunting seconds per map in these events (the last sample's map)."""
    out, here, last = {}, None, None
    for e in events:
        if e['type'] == 'sample' and e.get('connected'):
            if here and last is not None and not e['dead'] and not e['sitting']:
                out.setdefault(here, {'kills': 0, 'hunt_s': 0})['hunt_s'] += min(e['t'] - last, 15)
            here, last = e['map'], e['t']
        elif e['type'] == 'kill' and here:
            out.setdefault(here, {'kills': 0, 'hunt_s': 0})['kills'] += 1
    return {k: {'kills': v['kills'], 'hunt_s': round(v['hunt_s'])} for k, v in out.items()}


def gear_buy(policy, facts, tables):
    """The purchase agent/gear_plan.py would choose from these facts (id or None), or None
    when the policy has no upgrade_gear rule."""
    from agent import gear_plan
    for rule in policy['rules']:
        up = rule['do'].get('upgrade_gear')
        if up:
            gear = tables['builds'][up['build']].get('gear', {})
            decision = gear_plan.plan(facts, tables['equipment'], gear, up['shops'], int(up['reserve_zeny']),
                                      gear_plan.field_mix(policy, tables), tables.get('size_fix'))
            return (decision['buy'] or {}).get('id')
    return None


def last_gear_buy(path):
    """The purchase in the profile last written (gear-decisions.jsonl), or None."""
    if not path.exists():
        return None
    lines = path.read_text(encoding='utf-8').splitlines()
    return (json.loads(lines[-1]).get('buy') or {}).get('id') if lines else None


def progress_report(runtime, since=0, lock=None, events=None):
    """E3 progression metrics over this character's observer events (agent/progress.py).
    events: already read (since `since`), to avoid reading the file again."""
    from agent import progress
    loot = json.loads((ROOT/'config/p5-loot.json').read_text(encoding='utf-8'))['items']
    if events is None:
        events = read_events(paths(runtime)['events'], since)
    hunt = None if lock is None else {lock} | {e['lockMap'] for e in events if e['type'] == 'reloaded' and e.get('ok')
                                                and e.get('lockMap') and e['lockMap'] not in build_r1_profile.SUPPLY_MAPS}
    out = progress.report(events, build_r1_profile.build_policy.load_equipment(), loot, hunt)
    p = paths(runtime)
    if p['gear'].exists():
        out['gear_decisions'] = [d for d in (json.loads(l) for l in p['gear'].read_text(encoding='utf-8').splitlines())
                                 if d['t'] >= since]
    return out


def ready_for_first_job(sample):
    """Novice at Job 10 with no unspent skill points: the custom Job Changer's own rule
    (config/npc/first-job-changer.txt). The class change itself goes through the bridge."""
    return sample.get('job_id', 0) == 0 and sample['level']['job'] >= 10 and sample.get('points_skill', 0) == 0


def facts_of(sample):
    """Policy character facts from one observer sample; None for a class the generator does not know."""
    job = JOBS.get(sample.get('job_id', 0))
    if not job or 'equipped' not in sample:  # nothing worn is a fact too
        return None
    return {'source': f'observer sample t={sample["t"]}', 'job': job,
            'level': {'base': sample['level']['base'], 'job': sample['level']['job']},
            'stats': sample['stats'], 'hp_max': sample['hp_max'], 'equipped': sample['equipped'],
            'zeny': sample.get('zeny', 0), 'inventory': sample.get('inventory', {}),
            **({'skills': sample['skills']} if 'skills' in sample else {})}


def team_of(events, now):
    """A single fresh sighting. A map transition or disconnect immediately invalidates it."""
    for e in reversed(events):
        if e['t'] > now:
            continue
        if now - e['t'] > TEAM_FRESH_S or e.get('type') in ('map', 'disconnected', 'in_game', 'died'):
            return 0
        if e.get('type', 'sample') == 'sample':
            if not e.get('connected') or not e.get('map') or e.get('dead') or SUPPLY_AI.intersection(e.get('ai') or ()):
                return 0
            return min(e.get('party_near', 0), build_r1_profile.TEAM_MAX)
    return 0


def resources(pid=None, gpu=True):
    """RAM, client working set and CPU time; the GPU only when asked (gpu_used_mib None otherwise)."""
    sample, used = ram_sample({pid} if pid else set()), None
    if gpu:
        try:
            raw = subprocess.check_output(['nvidia-smi', '--query-gpu=memory.used', '--format=csv,noheader,nounits'],
                                          text=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
            used = int(raw.strip().splitlines()[0])
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            used = None  # unknown this sample: the GPU guard needs a reading to act
    me = process_memory(os.getpid()) or {}  # Result 1: the supervisor's own cost, measured apart from the client
    return {'ram_available': sample['ram_available'], 'gpu_used_mib': used,
            'client_ws': sample['m1']['ws'] if pid else None, 'client_private': sample['m1']['private'] if pid else None,
            'supervisor_ws': me.get('ws'), 'supervisor_private': me.get('private'),
            'cpu_s': cpu_seconds(pid) if pid else None}


def cpu_seconds(pid):
    kernel = ctypes.windll.kernel32
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        times = [wt.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            return None
        return sum((t.dwHighDateTime << 32 | t.dwLowDateTime) for t in times[2:]) / 1e7
    finally:
        kernel.CloseHandle(handle)


def alive(pid):
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    try:
        code = wt.DWORD()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        return code.value == 259  # STILL_ACTIVE
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def preflight(runtime):
    root = runtime.resolve()
    services = json.loads((root/'processes.json').read_text())
    out = {'services': {n: alive(v['pid']) for n, v in services.items()},
           'character': NAME, 'same_account_registries': same_account(runtime),
           'r1_registry': (paths(runtime)['base']/'processes.json').exists(),
           'ports_free': {port: m1.available(port) for port in sorted({8770, 8771} | {c['port'] for c in CHARACTERS.values()})}, **resources()}
    out['ok'] = (all(out['services'][n] for n in ('mariadb', 'login-server', 'char-server', 'map-server'))
                 and not out['same_account_registries'] and not out['r1_registry'] and out['ports_free'][PORT]
                 and out['ram_available'] >= RAM_MIN and out['gpu_used_mib'] is not None
                 and out['gpu_used_mib'] < GPU_MAX)
    print(json.dumps(out, indent=1))
    return out


def start(runtime):
    p = paths(runtime)
    bind(runtime)
    if same_account(runtime):
        raise RuntimeError(f'another client registered for the same account: {same_account(runtime)}; refusing')
    registry = m1.RUN/'processes.json'
    if registry.exists():
        raise RuntimeError('R1 registry exists; stop it first')
    if (p['base']/'profile.incomplete').exists() or load(p['effective'], {}).get('character', {}).get('team'):
        prepare(runtime)  # the previous session's companions have not been seen on this login
    rotate_events(p['events'])
    args = [m1.PERL/'perl/bin/perl.exe', f'-I{ROOT/"bridge/lib"}', 'openkore.pl',
            f'--control={p["profile"]};{m1.OK/"control"}', f'--tables={p["profile"]};{m1.OK/"tables"}',
            f'--logs={p["profile"]/"logs"}', f'--plugins={ROOT/"bridge/r1"};{m1.OK/"plugins"}',
            '--interface=M1Headless', '--ai=auto']
    env = m1.env_perl()
    env['R1_OBSERVER_DIR'] = str(p['observer'])
    process = m1.launch(args, CLIENT, m1.OK, env)
    m1.write(registry, json.dumps({CLIENT: {'pid': process.pid, 'exe': str((m1.PERL/'perl/bin/perl.exe').resolve()),
                                            'started': time.time()}}, indent=2))
    print(f'R1 client started: PID {process.pid}')
    return process.pid


def check_fleet_job(base, job):
    if (base/'fleet-first-job.active').read_text(encoding='utf-8') != job:
        raise RuntimeError('fleet first job cancelled')


def first_job(runtime, job, *, deadline=None):
    """One reconciled class change. Never resends an action: an uncertain result
    is recorded for reconciliation and the client is stopped."""
    from bridge.client import Bridge
    if job not in set(JOBS.values()) - {'Novice'}:
        raise ValueError(f'{job}: no profile for this class; it could not be refit after the change')
    p = paths(runtime)
    bind(runtime)
    if same_account(runtime) or (m1.RUN/'processes.json').exists():
        raise RuntimeError('A client for this account is registered; stop it first')
    if deadline is not None:
        from scripts.fleet_job import projected_profile
        check_fleet_job(p['base'], job)
        policy = effective_policy(runtime)
        if policy['character']['job'] != 'Novice' or active_meet(runtime):
            raise RuntimeError('expected a Novice profile outside a test meeting')
        tables, danger = build_r1_profile.load_tables(), load(p['danger'], {})

    def remaining(timeout):
        return timeout if deadline is None else min(timeout, deadline - time.time())

    bridge_dir = p['base']/'bridge'
    bridge_dir.mkdir(parents=True, exist_ok=True)
    config = bridge_dir/'bridge.json'
    # local_recovery off: the frozen in-bridge sit/eat/retreat must not act or block the talk.
    m1.write(config, json.dumps({'agent_id': WHO, 'port': PORT, 'token': secrets.token_hex(20),
                                 'native_navigation': True, 'local_recovery': False}))
    sys_txt = p['profile']/'sys.txt'
    auto_plugins = sys_txt.read_text()
    m1.write(sys_txt, re.sub(r'(?m)^loadPlugins_list.*$', 'loadPlugins_list m1_bridge,r1_observer', auto_plugins))
    args = [m1.PERL/'perl/bin/perl.exe', f'-I{ROOT/"bridge/lib"}', 'openkore.pl',
            f'--control={p["profile"]};{m1.OK/"control"}', f'--tables={p["profile"]};{m1.OK/"tables"}',
            f'--logs={p["profile"]/"logs"}', f'--plugins={ROOT/"bridge/openkore"};{ROOT/"bridge/r1"}',
            '--interface=M1Headless', '--ai=manual']
    env = m1.env_perl()
    env.update(M1_BRIDGE_CONFIG=str(config), R1_OBSERVER_DIR=str(p['observer']))
    process = m1.launch(args, CLIENT, m1.OK, env)
    m1.write(m1.RUN/'processes.json', json.dumps({CLIENT: {'pid': process.pid,
        'exe': str((m1.PERL/'perl/bin/perl.exe').resolve()), 'started': time.time()}}, indent=2))
    log = {'job': job, 'started': time.time(), 'pid': process.pid, 'requests': []}
    try:
        if deadline is not None:
            check_fleet_job(p['base'], job)
        m1.wait_port(PORT, remaining(60))
        b = Bridge(config)

        def snapshot(timeout=900, changed=False):
            end = time.time() + remaining(timeout)
            while time.time() < end:
                b.poll(.5)
                b.drain()  # only the latest snapshot matters here
                s = b.latest and b.latest['data']
                if s and s.get('connected') and s.get('inventory_ready') and time.time() * 1000 - b.latest['time_ms'] < 2000:
                    if deadline is not None:
                        if s.get('name') != NAME or s.get('dead') or s.get('map') != JOB_CHANGER[0]:
                            raise RuntimeError('unexpected bridge character or location')
                        actual = s['progress']['job_id']
                        if changed and (actual == 0 or s['level']['job'] == 10):
                            continue  # snapshot may predate the server's job packet
                        if JOBS.get(actual) != (job if changed else 'Novice'):
                            raise RuntimeError('unexpected bridge class')
                    return s
            raise TimeoutError('no fresh in-game snapshot')

        def act(action, timeout):
            current = snapshot()
            if deadline is not None and action['type'] == 'first_job':
                projected_profile(current, NAME, job, policy, tables, danger)
                check_fleet_job(p['base'], job)
                if remaining(timeout + 30) < timeout + 30:
                    raise TimeoutError('insufficient time for a confirmed first job')
                # Exclusive and durable before the irreversible request, including a partial send.
                with (p['base']/'first-job.pending').open('x', encoding='utf-8') as marker:
                    marker.write(json.dumps({'name': NAME, 'job': job, 'started': log['started']}))
                    marker.flush()
                    os.fsync(marker.fileno())
            request = b.proposal(action, request_id=b.serial_id())
            entry = {'request': request['id'], 'action': action, 'results': []}
            log['requests'].append(entry)
            end = time.time() + remaining(timeout + 30)
            while time.time() < end:
                received = b.poll(.5)
                b.drain()
                for e in received:
                    if e['kind'] == 'action_result' and e['data']['request_id'] == request['id']:
                        entry['results'].append(e['data'])
                        if e['data']['status'] != 'accepted':
                            return e['data']
            return {'status': 'unknown', 'reason': 'no_final_result_observed'}

        start = snapshot()
        log['before'] = {k: start.get(k) for k in ('map', 'position', 'level', 'zeny')}
        # The auto profile brings the character to the Job Changer (watch's approach);
        # the bridge's own inter-map travel is no longer used.
        if start['map'] != JOB_CHANGER[0]:
            log['outcome'] = 'not_in_' + JOB_CHANGER[0]; return log
        moved = act({'type': 'navigate', 'map': JOB_CHANGER[0], 'x': JOB_CHANGER[1], 'y': JOB_CHANGER[2], 'timeout_s': 60}, 60)
        if moved['status'] != 'completed':
            log['outcome'] = 'navigate_' + moved['status']; return log
        log['outcome'] = act({'type': 'first_job', 'job': job, 'timeout_s': 30}, 30)
        if deadline is not None:
            outcome = log['outcome']
            evidence = outcome.get('evidence') or {}
            if (outcome.get('status') != 'completed' or outcome.get('reason') != 'job_changed'
                    or JOBS.get(evidence.get('expected_job')) != job or JOBS.get(evidence.get('observed_job')) != job):
                raise RuntimeError('no matching server job packet')
        after = snapshot(30, changed=deadline is not None)
        if deadline is not None:
            log['confirmed'] = projected_profile(after, NAME, job, policy, tables, danger, changed=True)
        log['after'] = {k: after.get(k) for k in ('map', 'position', 'level', 'zeny', 'progress')}
        return log
    finally:
        log['ended'] = time.time()
        # Preflight or navigation can fail before an irreversible request was even proposed.
        target = 'first-job.json' if deadline is None or (p['base']/'first-job.pending').exists() else 'fleet-approach.json'
        m1.write(p['base']/target, json.dumps(log, indent=1, default=str))
        if alive(process.pid):
            stop(runtime)
        else:
            forget_exited(runtime)
        m1.write(sys_txt, auto_plugins)


def stop(runtime):
    bind(runtime)
    m1.stop(CLIENT)


def rotate_events(path, limit=ROTATE_BYTES):
    """Move a large events.jsonl aside (events-<time>.jsonl) before a client starts,
    so per-run reads stay small. report/progress then cover the new file only."""
    if path.exists() and path.stat().st_size > limit:
        path.rename(path.with_name(f'events-{int(time.time())}.jsonl'))


PERSONAS = {
    'prudent': 'calm and careful, a bit shy, likes safe routines and quiet chats.',
    'ambitious': 'cheerful and driven, keen on getting stronger, a little competitive.',
    'explorer': 'curious and friendly, loves new places and asking questions.'}


def test_fixture(runtime, name):
    """Declared test adjustments for this character from runtime/shared/r3-fixture.json (written and removed by
    scripts/r3_pair.py --fixture); never present in normal play."""
    data = load(runtime.resolve()/'shared/r3-fixture.json', {})
    return data.get(name) or None


def own_field_ids(runtime, sample, team=0, policy_path=None):
    """Travel and party proposals must be viable for this character alone."""
    facts = facts_of(sample) if sample else None
    if not facts:
        return []
    p = paths(runtime)
    policy = effective_policy(runtime, policy_path)
    wary = Lessons(p['lessons'], NAME).wary(facts['level']['base'], facts['hp_max'])
    policy['character'] = {**facts, 'wary': wary}
    field = load(p['field'], {})
    options = build_r1_profile.field_options(policy, build_r1_profile.load_tables(), load(p['danger'], {}),
                                             field.get('field_id'), field.get('history', {}), limit=None)
    return [o['field_id'] for o in options]


def gear_wish(runtime, sample, tables=None, policy_path=None):
    """Prefer the actual planned purchase, otherwise save for a useful upgrade."""
    from agent import gear_plan
    facts = facts_of(sample)
    policy = applied_policy(runtime, policy_path)
    up = next((r['do']['upgrade_gear'] for r in policy['rules'] if 'upgrade_gear' in r['do']), None)
    if not facts or not up:
        return None
    tables = tables or build_r1_profile.load_tables()
    reserve = int(up['reserve_zeny'])
    gear = tables['builds'][up['build']].get('gear', {})
    mix = gear_plan.field_mix(policy, tables)

    def options(character):
        return gear_plan.plan(character, tables['equipment'], gear, up['shops'], reserve, mix, tables.get('size_fix'))

    best = options(facts)['buy']
    if not best:
        best = min(options({**facts, 'zeny': 10**9})['buys'], key=lambda b: (b['price'], b['id']), default=None)
    return best and dict(id=best['id'], name=best['name'], price=best['price'], reserve=reserve)


def life_of(runtime, tables=None, policy_path=None):
    from agent.life import Life
    test = test_fixture(runtime, NAME) or {}
    return Life(NAME, paths(runtime)['life'], [c['name'] for c in CHARACTERS.values()],
                activities='activities' in community(),
                wish=lambda sample: gear_wish(runtime, sample, tables, policy_path),
                speed=test.get('life_speed', 1), stay=test.get('life_stay'))


def memories_of(runtime):
    """This bot's memories, caught up with its own event log (a bot that had none starts from its real past)."""
    from agent.memories import Memories
    from agent.social import STOCK
    m = Memories(paths(runtime)['memories'], NAME, items={i: v[0] for i, v in STOCK.items()})
    for c in CHARACTERS.values():  # who can be remembered: the other project characters, and whoever helps later
        if c['name'] != NAME:
            m._peer(c['name'])
    m.replay(paths(runtime)['observer']/'events.jsonl')
    return m


def plan_decision(runtime, plan, facts):
    """Record an agreed field (R4) as this bot's own field decision, like FieldChoice.poll does."""
    p = paths(runtime)
    last = load(p['field'], {})
    record = {'t': time.time(), 'trigger': 'party_plan', 'field_id': plan['field'], 'previous': last.get('field_id'),
              'decision': 'party_plan', 'reason': f"agreed with {plan['with']}", 'served_by': None, 'degraded': None,
              'facts': facts, 'options': [], 'history': last.get('history', {}),
              'history_until': last.get('history_until') or time.time(),
              'since': last.get('since', last.get('t')) if plan['field'] == last.get('field_id') else time.time()}
    m1.write(p['field'], json.dumps(record, indent=1))
    with p['decisions'].open('a', encoding='utf-8') as f:
        f.write(json.dumps(record) + '\n')
    return record


def social_controller(runtime, chat=True, tables=None, policy_path=None):
    """R3 social controller of this character (agent/social.py): greets the other project bots and,
    with the local chat model, answers them in short bounded conversations, and people for as long as they
    talk (agent/people.py). Its relationship memory lives in this character's own directory."""
    from agent.social import SocialController
    from agent.relations import Relations
    from agent.hunting import temperament
    base = paths(runtime)['base']
    base.mkdir(parents=True, exist_ok=True)
    test = test_fixture(runtime, NAME) or {}
    if test.get('puppet'):  # a live test speaks for it through act.request
        return None
    talker = None
    if chat:
        from agent.conversation import Talker
        from inference.roles import build_role
        talker = Talker(build_role('chat'), NAME, PERSONAS[temperament(NAME)])
    from agent.deals import DealLedger, server_count
    from agent.observed import Observed
    peers = [c['name'] for c in CHARACTERS.values() if c['name'] not in test.get('people', ())]  # people: taken for persons
    options = community()
    favors = None
    if 'requests' in options:
        from agent.favors import Favors
        try:
            favors = Favors(base/'favors.json', NAME, time.time(), initiative='initiative' in options)
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
            print(f'Local requests disabled for {NAME}: {type(error).__name__}', flush=True)
    return SocialController(NAME, peers, base/'social.json',
                            favors=favors,
                            talker=talker,
                            observed=Observed(runtime, NAME),
                            relations=Relations(base/'social.sqlite', NAME),
                            ledger=DealLedger(base/'deals.sqlite', NAME),
                            server_count=lambda item: server_count(runtime, NAME, item),
                            fixture=test_fixture(runtime, NAME),
                            field_ids=lambda sample, team=0: own_field_ids(runtime, sample, team),
                            follows=follows(runtime), own_field=lambda: current_field(runtime),
                            life=life_of(runtime, tables, policy_path), memories=memories_of(runtime))


class EventTail:
    """Observer events since `since`, read incrementally: each poll parses only the
    complete lines appended after the previous one (the first poll reads the file once).
    Memory is bounded (Result 1, finding C): only the last window_s seconds stay in `events`;
    `total` counts every event read and `dropped` those trimmed, so absolute positions survive."""
    def __init__(self, path, since=0, window_s=None):
        self.path, self.since, self.offset, self.events, self.file = path, since, 0, [], None
        self.window_s, self.total, self.dropped = window_s, 0, 0

    @property
    def start(self):
        """Oldest time `events` still covers: `since` until something was trimmed."""
        return self.events[0]['t'] if self.dropped and self.events else self.since

    def after(self, position):
        """Events read after absolute position (a count of `total`), those still kept."""
        return self.events[max(0, position - self.dropped):]

    def poll(self):
        if not self.path.exists():
            return self.events
        st = self.path.stat()
        size = st.st_size
        if (st.st_dev, st.st_ino) != self.file or size < self.offset:  # a new file (moved aside meanwhile)
            self.file, self.offset = (st.st_dev, st.st_ino), 0
        if size > self.offset:
            with self.path.open('rb') as f:
                f.seek(self.offset)
                data = f.read(size - self.offset)
            end = data.rfind(b'\n')
            if end >= 0:
                for line in data[:end + 1].decode('utf-8', errors='replace').splitlines():
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    if e.get('t', 0) >= self.since:
                        self.events.append(e)
                        self.total += 1
                self.offset += end + 1
        if self.window_s and self.events:
            cut = self.events[-1]['t'] - self.window_s
            keep = next((i for i, e in enumerate(self.events) if e['t'] >= cut), len(self.events))
            if keep:
                del self.events[:keep]
                self.dropped += keep
        return self.events


def read_events(path, since=0):
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get('t', 0) >= since:
            out.append(e)
    return out


def exp_gained(levels):
    """Base and job EXP summed across level samples, carrying over level-ups."""
    total = {'base': 0, 'job': 0}
    for a, b in zip(levels, levels[1:]):
        for kind, lv, exp, top in (('base', 'base', 'exp', 'exp_max'), ('job', 'job', 'job_exp', 'job_exp_max')):
            if b.get(lv) == a.get(lv):
                total[kind] += max(0, b[exp] - a[exp])
            elif b.get(lv, 0) > a.get(lv, 0):
                total[kind] += max(0, a[top] - a[exp]) + b[exp]
    return total


def summarize(events, lock_map, started=None):
    """Trial metrics from observer events. Pure: tests feed recorded events. The hunt
    field is lock_map plus every lockMap a confirmed reload applied."""
    samples = [e for e in events if e['type'] == 'sample' and e.get('connected')]
    locks = {lock_map} | {e['lockMap'] for e in events if e['type'] == 'reloaded' and e.get('ok') and e.get('lockMap')
                          and e['lockMap'] not in build_r1_profile.SUPPLY_MAPS}
    if started is None:
        started = events[0]['t'] if events else 0
    span = (samples[-1]['t'] - samples[0]['t']) if len(samples) > 1 else 0
    share = {'hunt': 0.0, 'rest': 0.0, 'travel': 0.0, 'supply': 0.0, 'dead': 0.0, 'leisure': 0.0}
    pauses, since = [], None  # agent/life.py pauses, seated
    for e in events:
        if e['type'] == 'life' and e.get('phase') == 'arrived':
            since = since or e['t']
        elif e['type'] == 'life' and e.get('phase') == 'end' and since:
            pauses, since = pauses + [(since, e['t'])], None
    if since and samples:
        pauses.append((since, samples[-1]['t']))
    for a, b in zip(samples, samples[1:]):
        dt = min(b['t'] - a['t'], 15)
        state = ('dead' if a['dead'] else 'leisure' if any(x <= a['t'] <= y for x, y in pauses) else 'supply' if SUPPLY_AI & set(a['ai']) else
                 ('rest' if a['sitting'] else 'hunt') if a['map'] in locks else 'travel')
        share[state] += dt
    deaths = []
    for d in (e for e in events if e['type'] == 'died'):
        back = next((s for s in samples if s['t'] > d['t'] and not s['dead'] and s['map'] in locks), None)
        respawn = next((s for s in samples if s['t'] > d['t'] and not s['dead']), None)
        deaths.append({'t': d['t'], 'map': d.get('map'), 'respawned_s': round(respawn['t'] - d['t'], 1) if respawn else None,
                       'back_in_field_s': round(back['t'] - d['t'], 1) if back else None})
    levels = [e['level'] for e in samples if e.get('level')]
    exp = exp_gained(levels)
    unexpected = []
    # E5 sales: zeny moves through an r1_act trade (capped at its ZENY_MAX), reconciled by the deal ledger
    trades = [e['t'] for e in events if e['type'] == 'deal_result'
              or (e['type'] in ('act_done', 'act_failed') and str(e.get('action', '')).startswith('deal_'))]
    for e in events:
        supply = SUPPLY_AI & set(e.get('ai', []))
        if e['type'] == 'zeny' and abs(e.get('change') or 0) <= DEAL_ZENY_MAX and any(abs(e['t'] - t) <= 10 for t in trades):
            continue
        if e['type'] == 'npc_talk' and not supply:
            unexpected.append({'t': e['t'], 'kind': 'npc_dialog_outside_supply', 'name': e['name'], 'map': e['map']})
        # The first stat packet after login reports the whole balance as a change.
        if e['type'] == 'zeny' and not supply and e['change'] != e['zeny']:
            unexpected.append({'t': e['t'], 'kind': 'zeny_change_outside_supply', 'change': e['change'], 'map': e['map']})
    teleports = [e['t'] for e in events if e['type'] == 'teleport']
    gifts = [(e['t'], e.get('item')) for e in events if e['type'] in ('act_done', 'act_failed')
             and e.get('action') == 'deal_give']
    refits = [{'t': e['t'], 'id': e['id'], 'ok': e['ok'], 'lockMap': e['lockMap'], 'error': e['error']}
              for e in events if e['type'] == 'reloaded']
    for a, b in zip(samples, samples[1:]):
        if SUPPLY_AI & set(a['ai'] + b['ai']):
            continue
        for item, amount in a['inventory'].items():
            lost = amount - b['inventory'].get(item, 0)
            if any(a['t'] - 5 <= t <= b['t'] + 5 and g == int(item) for t, g in gifts):
                continue  # R3 gift through r1_act, reconciled by the social controller
            if int(item) == build_r1_profile.ARROW and int(item) in (a.get('equipped') or []):
                continue  # an archer shoots its worn arrows
            if lost > 0 and not (int(item) in CONSUMED and (int(item) != 601 or any(a['t'] <= t <= b['t'] + 5 for t in teleports))):
                unexpected.append({'t': b['t'], 'kind': 'inventory_loss', 'item': int(item), 'amount': lost, 'map': b['map']})
    hours = span / 3600 if span else 0
    kills = sum(1 for e in events if e['type'] == 'kill')
    first, last = (samples[0], samples[-1]) if samples else ({}, {})
    return {'span_s': round(span), 'kills': kills, 'kills_per_h': round(kills / hours, 1) if hours else None,
            'base_exp': exp['base'], 'job_exp': exp['job'],
            'base_exp_per_h': round(exp['base'] / hours) if hours else None,
            'job_exp_per_h': round(exp['job'] / hours) if hours else None,
            'level': {'start': first.get('level'), 'end': last.get('level')},
            'stats': {'start': first.get('stats'), 'end': last.get('stats')},
            'zeny': {'start': first.get('zeny'), 'end': last.get('zeny')},
            'inventory': {'start': first.get('inventory'), 'end': last.get('inventory')},
            'time_share_s': {k: round(v) for k, v in share.items()},
            'maps_visited': sorted({s['map'] for s in samples}),
            'deaths': deaths, 'teleports': len(teleports),
            'flees': [{k: e.get(k) for k in ('t', 'map', 'why', 'aggressives')} for e in events if e['type'] == 'flee'],
            'fly_wings': {'start': first.get('inventory', {}).get(FLY_WING, 0), 'end': last.get('inventory', {}).get(FLY_WING, 0)},
            'npc_dialogs': [{'name': e['name'], 'map': e['map'], 'supply': bool(SUPPLY_AI & set(e.get('ai', [])))}
                            for e in events if e['type'] == 'npc_talk'],
            'refits': refits, 'unexpected': unexpected, 'disconnects': sum(1 for e in events if e['type'] == 'disconnected'),
            'skills': skill_summary(events)}


SKILLS_OFF = False  # --no-skills: R2 A/B control arm
NO_SP = 1  # rAthena skill failure cause: not enough SP
SP_LOOP_RUN, SP_LOOP_WINDOW_S = 3, 15


def skill_summary(events):
    """R2 combat skills: own uses on targets per skill id, their damage, the server's refusals by
    cause, and no-SP loops (SP_LOOP_RUN refusals for lack of SP within SP_LOOP_WINDOW_S)."""
    uses, damage, fails, loops, recent, self_uses, party_uses = {}, {}, {}, 0, [], {}, {}
    for e in events:
        if e['type'] == 'skill' and e.get('self'):  # heals and buffs on itself
            k = str(e.get('skill_id'))
            self_uses[k] = self_uses.get(k, 0) + 1
        elif e['type'] == 'skill' and e.get('player'):  # heals and buffs on another player
            mine = party_uses.setdefault(str(e.get('skill_id')), {})
            mine[e['player']] = mine.get(e['player'], 0) + 1
        elif e['type'] == 'skill':
            k = str(e.get('skill_id'))
            uses[k] = uses.get(k, 0) + 1
            damage[k] = damage.get(k, 0) + e.get('damage', 0)
        elif e['type'] == 'skill_fail':
            k = str(e.get('cause'))
            fails[k] = fails.get(k, 0) + 1
            if e.get('cause') == NO_SP:
                recent = [t for t in recent if e['t'] - t <= SP_LOOP_WINDOW_S] + [e['t']]
                if len(recent) == SP_LOOP_RUN:
                    loops += 1
                    recent = []
    return {'uses': uses, 'damage': damage, 'fails': fails, 'no_sp_loops': loops, 'self_uses': self_uses,
            'party_uses': party_uses}


def lock_map(policy):
    if not isinstance(policy, dict):
        policy = json.loads(Path(policy).read_text(encoding='utf-8'))
    return hunt_rule(policy)['do']['hunt']['field']


def forget_exited(runtime):
    """Drop this client from the R1 registry once its process has exited by itself,
    so the next start is not refused by a stale entry."""
    registry = paths(runtime)['base']/'processes.json'
    if registry.exists():
        procs = json.loads(registry.read_text())
        procs.pop(CLIENT, None)
        if procs:
            m1.write(registry, json.dumps(procs, indent=2))
        else:
            registry.unlink()


def watch(runtime, seconds, policy_path=None, summary=None, ram_min=RAM_MIN, service=None, *, deadline=None):
    """Supervise one bounded run: only guards, measurement and the single refit
    point (field decision, regenerated profile, r1_reload), never game input.
    Any failure still stops the client and writes the summary."""
    p = paths(runtime)
    policy = effective_policy(runtime, policy_path)
    lock = lock_map(policy)
    bind(runtime)
    pid = json.loads((m1.RUN/'processes.json').read_text())[CLIENT]['pid']
    started, reason, res = time.time(), 'time_budget', []
    # Refit from the level the profile was last generated for, so a character that has
    # outgrown it is refit as soon as it is observed.
    refit_level = (load(p['effective'], None) or policy)['character']['level']['base']
    pending, refit_log, choice, deaths_seen = None, [], FieldChoice(runtime, service), 0  # positions in tail.total
    # Field history counts from the last decision's cut, so the tail of earlier legs counts too.
    since_decision = load(p['field'], {}).get('history_until') or started
    died_since_choice, approach = False, None
    gear_tables = {k: v for k, v in build_r1_profile.load_tables().items()
                   if k in ('equipment', 'builds', 'size_fix', 'monsters', 'fields')}
    gear_loaded, gear_refit_t = last_gear_buy(p['gear']), 0
    # R2: the combat skills the loaded profile uses; a newly learned one (or the first sample
    # that reports learned skills) regenerates the profile on the same field.
    skills_loaded = build_r1_profile.skill_handles(effective_policy(runtime, policy_path))
    team_loaded, team_refit_t, team_gone = 0, 0, False  # R5: party members the loaded profile counts on
    lessons, lessons_seen = Lessons(p['lessons'], NAME), 0
    notebook, reviews, knowledge_error = None, [], None
    options = community()
    if 'knowledge' in options:
        try:
            from agent.knowledge import Knowledge
            notebook = Knowledge(p['base']/'knowledge.json', NAME, policy=policy,
                                 endpoint='http://127.0.0.1:8080' if 'web' in options else None)
        except (ImportError, OSError, ValueError, KeyError, TypeError) as error:
            knowledge_error = type(error).__name__
    wary_loaded = (load(p['effective'], None) or policy)['character'].get('wary', [])
    tail, gpu_last, gpu_t = EventTail(p['events'], started, EVENTS_WINDOW_S), None, -GPU_EVERY_S
    gpu_busy_s, gpu_busy_since = 0.0, None  # time over GPU_MAX: the chat model is off meanwhile
    social, social_seen, social_log = social_controller(runtime, tables=gear_tables, policy_path=policy_path), 0, []
    meet_seen = meet_key(active_meet(runtime))
    if social:
        choice.prefer = social.plan_field
        choice.life, choice.memories = getattr(social, 'life', None), getattr(social, 'memories', None)

    def request_reload(name, trigger, result, **extra):
        """Request a refit and retain the expected state until OpenKore acknowledges it."""
        nonlocal pending
        # Match the actual mon_control entries in r1_reload, including the default rule.
        rows = {'all': '0 0', **{str(k): ' '.join(v[0].split()[:2]) for k, v in result['mon'].items()}}
        rules = hashlib.sha256(''.join(f'{k} {rows[k]}\n' for k in sorted(rows)).encode('ascii')).hexdigest()
        expected = {'lockMap': result['config'].get('lockMap'), 'team': int(result['config'].get('r1_team', 0)),
                    'combat_rules': rules}
        pending = {'id': f'{name}-{time.time_ns()}', 'sent': time.time(), 'expected': expected,
                   'wary': result['me'].get('wary', []),
                   'gear': ((result.get('gear') or {}).get('buy') or {}).get('id')}
        m1.write(p['observer']/'reload.request', pending['id'])
        refit_log.append({'t': time.time(), 'id': pending['id'], 'trigger': trigger, 'expected': expected, **extra})

    try:
        while time.time() - started < seconds:
            for _ in range(5 if social else 1):
                interval = 2 if social else 10
                if deadline is not None:
                    interval = min(interval, max(0, deadline - time.time()))
                time.sleep(interval)
                if deadline is not None and time.time() >= deadline:
                    break
                if social:
                    # R3: the social controller reacts within seconds (a peer may only pass by);
                    # it sees only new own events and may hand one say to r1_act.
                    events = tail.poll()
                    request = social.step(tail.after(social_seen))
                    social_seen = tail.total
                    if request:
                        write_request(p['observer'], request)
                        if request.get('channel') != 'whisper':
                            social_log.append({'t': time.time(), **request})
            if deadline is not None and time.time() >= deadline:
                break
            if not alive(pid):
                reason = 'client_exited'; break
            sample = resources(pid, gpu=time.time() - gpu_t >= GPU_EVERY_S)
            if sample['gpu_used_mib'] is not None:
                gpu_last, gpu_t = sample['gpu_used_mib'], time.time()
            sample.update(gpu_used_mib=gpu_last, t=time.time()); res.append(sample)
            if sample['ram_available'] < ram_min:
                reason = 'ram_guard'; break
            # GPU over the shared limit (e.g. another app): keep playing without the chat model, which is the
            # only GPU user here; never stop for it (user decision 2026-12-14). It comes back once below.
            busy = sample['gpu_used_mib'] is not None and sample['gpu_used_mib'] >= GPU_MAX
            if busy and gpu_busy_since is None:
                gpu_busy_since = time.time()
            elif not busy and gpu_busy_since is not None:
                gpu_busy_s, gpu_busy_since = gpu_busy_s + time.time() - gpu_busy_since, None
            if social:
                social.gpu_busy = busy
                watched, stats = getattr(social, 'observed', None), getattr(social, 'stats', None)
                if watched and isinstance(stats, dict) and watched():  # Result 1: how long the user watched it
                    stats['observed_samples'] = stats.get('observed_samples', 0) + 1
            events = tail.poll()
            deaths = [e for e in events if e['type'] == 'died' and e['t'] > time.time() - DEATH_WINDOW_S]
            if len(deaths) >= DEATHS_MAX:
                reason = 'death_loop'; break
            samples = [e for e in events if e['type'] == 'sample' and e.get('connected')]
            died = [e for e in tail.after(deaths_seen) if e['type'] == 'died']
            for d in died:
                # A death marks its map as dangerous and asks for a new field decision.
                level = (d.get('level') or {}).get('base') or refit_level
                team = d.get('party_near', 0)
                m1.write(p['danger'], json.dumps(build_r1_profile.record_death(load(p['danger'], {}), d.get('map'),
                                                                               level, d['t'], team), indent=1))
            died_since_choice = died_since_choice or bool(died)
            deaths_seen = tail.total
            for e in tail.after(lessons_seen):
                lessons.note(e)
            if notebook:
                try:
                    for e in tail.after(lessons_seen):
                        notebook.note(e)
                    notebook.consider(social.life.state.get('goal') if social and social.life else None)
                    review = notebook.poll()
                    if review and notebook.valid(review):
                        # Keep advisory checks out of gameplay, inter-player chat and bridge requests.
                        reviews = (reviews + [dict(review, t=time.time())])[-32:]
                except Exception as error:  # optional research must not stop movement or combat
                    knowledge_error, notebook = type(error).__name__, None
            lessons_seen = tail.total
            why = 'death' if died_since_choice else 'party_left' if team_gone else None
            if samples:
                s = samples[-1]
                if deadline is not None and JOBS.get(s.get('job_id')) != policy['character']['job']:
                    reason = 'unexpected:job_mismatch'; break
                if approach and not pending and s['map'] == JOB_CHANGER[0] and \
                        max(abs(s['x'] - JOB_CHANGER[1]), abs(s['y'] - JOB_CHANGER[2])) <= APPROACH_NEAR:
                    reason = 'job10_ready'; break
                if approach and time.time() - approach > APPROACH_S:
                    reason = 'approach_timeout'; break
                if ready_for_first_job(s) and not approach and not pending and not choice.pending:
                    # Native approach: OpenKore's lockMap route to the Job Changer, at the sync point.
                    try:
                        result = prepare(runtime, policy_path, facts_of(s), JOB_CHANGER)
                    except ValueError as e:
                        refit_log.append({'t': time.time(), 'trigger': 'job10', 'error': str(e)})
                        reason = 'approach_error'; break
                    request_reload('job-changer', 'job10', result, goto=JOB_CHANGER)
                    approach = time.time()
                base = s['level']['base']
                if base > refit_level:
                    why = why or 'level_up'
                facts = facts_of(s)
                team = team_of(events, time.time()) if not approach and s['map'] == current_field(runtime) else 0
                if facts and team:
                    facts.update(team=team, support_map=s['map'])
                wary = lessons.wary()
                if facts:
                    facts['wary'] = wary
                if team < team_loaded and not pending and not approach:
                    # OpenKore is defensive until it confirms a profile that needs less support.
                    if not facts:
                        reason = 'missing_solo_facts'; break
                    try:
                        result = prepare(runtime, policy_path, facts)
                    except ValueError as e:
                        refit_log.append({'t': time.time(), 'trigger': 'party_left', 'error': str(e)})
                        if choice.pending:
                            # Finish draining an older planner request without applying its answer.
                            choice.pending['obsolete'] = True
                        solo = effective_policy(runtime, policy_path)
                        solo['character'] = {**facts, 'team': 0}
                        try:
                            retreat = FieldChoice(runtime)
                            retreat.start(solo, 'party_left')
                            destination = retreat.poll()['field_id']
                            result = prepare(runtime, policy_path, solo['character'])
                        except ValueError as failure:
                            refit_log.append({'t': time.time(), 'trigger': 'retreat', 'error': str(failure)})
                            reason = 'no_safe_solo_field'; break
                        request_reload(f'retreat-{base}', 'party_left', result, field=destination)
                    else:
                        request_reload(f'support-{base}', 'support_lost', result, team=team)
                meeting = None
                if (not why and facts and not pending and not choice.pending and not approach and social
                        and social.favors and not active_meet(runtime) and not social.plan_field()):
                    meeting = social.favors.route_due(social, time.time())
                    if meeting:
                        why = 'appointment'
                if (social and social.life and social.life.activities and facts and not why and not pending
                        and not choice.pending and not approach and not active_meet(runtime)):
                    life = social.life
                    goal = life.state.get('goal') or {}
                    life.shopping = None
                    if goal.get('kind') == 'gear' and goal.get('id') == gear_loaded and life.progress() >= 1:
                        shop_policy = applied_policy(runtime, policy_path)
                        shop_policy['character'] = facts
                        life.shopping = gear_buy(shop_policy, facts, gear_tables)
                    action = life.solo_action(time.time(), current_field(runtime), social.free_for_trip())
                    if action == 'explore':
                        why = 'explore'
                    elif action == 'supply':
                        life.todo.append({'action': 'town', 'kind': 'shopping', 'at': time.time(),
                                          'until': time.time() + 8, 'item': life.shopping})
                if why and facts and not pending and not choice.pending and not approach:
                    refit_level = max(refit_level, base)
                    policy = effective_policy(runtime, policy_path)
                    policy['character'] = facts
                    died_since_choice, team_gone = False, False
                    cut = time.time()
                    try:
                        recent = ([e for e in events if e['t'] >= since_decision] if since_decision >= tail.start
                                  else read_events(p['events'], since_decision))
                        choice.start(policy, why, field_history(recent), cut, meeting=meeting)
                        since_decision = cut
                    except ValueError as e:  # no validated option: keep the loaded profile
                        refit_log.append({'t': time.time(), 'facts': facts, 'error': str(e)})
                        if why == 'party_left':
                            reason = 'no_safe_solo_field'; break
                if (not why and facts and not pending and not choice.pending and not approach
                        and time.time() - gear_refit_t > GEAR_REFIT_S):
                    # Gear-only refit (e.g. after selling): same field, no planner request.
                    # The purchase is planned from exactly what prepare generates from.
                    policy = applied_policy(runtime, policy_path)
                    policy['character'] = facts
                    want = gear_buy(policy, facts, gear_tables)
                    if want and want != gear_loaded:
                        gear_refit_t = time.time()
                        try:
                            result = prepare(runtime, policy_path, facts)
                        except ValueError as e:
                            refit_log.append({'t': time.time(), 'trigger': 'gear', 'error': str(e)})
                            result = None
                        if result:
                            # Recorded as planned: even if the profile differs, the same
                            # facts never request the same refit again.
                            gear_loaded = want
                            request_reload(f'gear-{base}', 'gear', result, buy=want,
                                           profile_buy=((result.get('gear') or {}).get('buy') or {}).get('id'))
                if not SKILLS_OFF and facts and 'skills' in facts and not pending and not choice.pending and not approach:
                    policy = applied_policy(runtime, policy_path)
                    policy['character'] = facts
                    learned = build_r1_profile.skill_handles(policy)
                    if learned != skills_loaded:
                        skills_loaded = learned  # also on error: the same facts never retry
                        try:
                            result = prepare(runtime, policy_path, facts)
                        except ValueError as e:
                            refit_log.append({'t': time.time(), 'trigger': 'skills', 'error': str(e)})
                            result = None
                        if result:
                            request_reload(f'skills-{base}-{len(learned)}', 'skills', result, skills=learned)
                if social and facts and not pending and not choice.pending and not approach:
                    plan = social.take_plan()
                    if plan:
                        # R4: a field agreed over party chat, applied as this bot's own decision at the sync point.
                        plan_decision(runtime, plan, facts)
                        try:
                            result = prepare(runtime, policy_path, facts)
                        except ValueError as e:
                            refit_log.append({'t': time.time(), 'trigger': 'party_plan', 'error': str(e)})
                            result = None
                        if result:
                            request_reload(f'plan-{base}', 'party_plan', result, field=plan['field'], agreed_with=plan['with'])
                if (facts and (team != team_loaded or wary != wary_loaded) and time.time() - team_refit_t > TEAM_REFIT_S and not pending
                        and not choice.pending and not approach):
                    # R5: members joined or left this field, or a lesson was learned or outgrown: the monsters
                    # worth fighting change.
                    trigger = 'team' if team != team_loaded else 'lesson'
                    scared = set(wary) - set(wary_loaded)
                    before, team_refit_t = team_loaded, time.time()
                    try:
                        result = prepare(runtime, policy_path, facts)
                    except ValueError as e:
                        refit_log.append({'t': time.time(), 'trigger': trigger, 'team': team, 'wary': wary, 'error': str(e)})
                        result, team_gone = None, team < before or bool(scared)  # too dangerous without them: choose another field
                    if result:
                        request_reload(f'{trigger}-{base}-{team}', trigger, result, team=team, wary=wary)
                meet_now = meet_key(active_meet(runtime))
                if meet_now != meet_seen and facts and not pending and not choice.pending and not approach:
                    # R3 tests: the shared meeting point changed (box -> whole field, or cleared).
                    meet_seen = meet_now
                    try:
                        result = prepare(runtime, policy_path, facts)
                    except ValueError as e:
                        refit_log.append({'t': time.time(), 'trigger': 'meet', 'error': str(e)})
                        result = None
                    if result:
                        request_reload(f'meet-{base}', 'meet', result, meet=meet_now)
                decided = choice.poll() if facts and not pending else None
                if (decided and social and decided['decision'] not in ('party_plan', 'appointment')
                        and decided['field_id'] != decided['previous']):
                    social.propose(decided['field_id'])  # R4: an own move to another map is offered to the party
                if decided:
                    # Single sync point: regenerate from observed facts and the chosen field, then ask r1_reload.
                    try:
                        result = prepare(runtime, policy_path, facts)
                    except ValueError as e:
                        refit_log.append({'t': time.time(), 'field': decided['field_id'], 'error': str(e)})
                        if decided['trigger'] == 'party_left':
                            reason = 'solo_retreat_failed'; break
                        result = None
                    if result:
                        gear_loaded = ((result.get('gear') or {}).get('buy') or {}).get('id')
                        request_reload(f'refit-{base}', decided['trigger'], result, field=decided['field_id'],
                                       decision=decided['decision'], served_by=decided['served_by'],
                                       classes={k: sum(1 for v in result['kinds'].values() if v == k)
                                                for k in ('viable', 'spare', 'aggressive', 'threat')})
                        if decided['decision'] == 'appointment':
                            pending['appointment'] = social.favors.data.get('meeting')
            if pending:
                done = next((e for e in reversed(events) if e['type'] == 'reloaded' and e['id'] == pending['id']), None)
                if done and not done['ok']:
                    reason = 'reload_failed'; break
                if done:
                    # parseReload can report success while retaining old rules.
                    mismatch = [k for k, v in pending['expected'].items() if done.get(k) != v]
                    if mismatch:
                        refit_log.append({'t': time.time(), 'id': pending['id'], 'mismatch': mismatch})
                        reason = 'reload_not_applied'; break
                    team_loaded, wary_loaded, team_refit_t = done['team'], pending['wary'], time.time()
                    gear_loaded = pending['gear']
                    if pending.get('appointment'):
                        social.favors.route_loaded(pending['appointment'], done.get('lockMap'), time.time())
                    pending = None
                elif samples and SUPPLY_AI & set(samples[-1].get('ai', [])):
                    # r1_reload waits for a buy/sell/storage sequence to end: the wait starts after it.
                    pending['sent'] = time.time()
                elif time.time() - pending['sent'] > RELOAD_CONFIRM_S:
                    reason = 'reload_unconfirmed'; break
            # Over the kept window only; its first minute lacks context (a trade before it), already checked earlier.
            bad = [u for u in summarize(events, lock, started)['unexpected'] if u['kind'] != 'inventory_loss'
                   and (not tail.dropped or u['t'] >= tail.start + 60)]
            if bad:
                reason = f'unexpected:{bad[0]["kind"]}'; break
    except KeyboardInterrupt:
        reason = 'interrupted'
    except Exception as e:  # noqa: BLE001 - recorded in the summary, the client is stopped below
        reason = f'error:{type(e).__name__}: {e}'
        refit_log.append({'t': time.time(), 'error': traceback.format_exc(limit=4)})
    finally:
        try:
            if alive(pid):
                stop(runtime)
            else:
                forget_exited(runtime)
        except Exception as e:  # noqa: BLE001 - the summary must still be written
            refit_log.append({'t': time.time(), 'stop_error': f'{type(e).__name__}: {e}'})
        if notebook:
            try:
                notebook.close()
            except (OSError, ValueError, TypeError) as error:
                knowledge_error = type(error).__name__
        if social:
            try:
                if social.talker:
                    social.talker.service.close()
                social.close()
            except Exception as e:  # noqa: BLE001 - the summary must still be written
                refit_log.append({'t': time.time(), 'social_close_error': f'{type(e).__name__}: {e}'})
    tail.poll()
    events = read_events(p['events'], started) if tail.dropped else tail.events  # the whole session, once
    out = summarize(events, lock, started)
    out['session_review'] = review_session(events, hunt_field=lock)
    if 'knowledge' in options:
        out['knowledge'] = {'reviews': reviews, 'error': knowledge_error}
    out['field_decisions'] = [d for d in (json.loads(l) for l in p['decisions'].read_text(encoding='utf-8').splitlines())
                              if d['t'] >= started] if p['decisions'].exists() else []
    cpu = [r for r in res if r['cpu_s'] is not None]
    gpu = [r['gpu_used_mib'] for r in res if r['gpu_used_mib'] is not None]
    out['refit_requests'] = refit_log
    out['social_requests'] = social_log
    out['gpu_busy_s'] = round(gpu_busy_s + (time.time() - gpu_busy_since if gpu_busy_since is not None else 0))
    out['social_stats'] = (dict(social.stats, audience_only=social.AUDIENCE_ONLY)
                           if social and isinstance(getattr(social, 'stats', None), dict) else None)
    out['progress'] = progress_report(runtime, started, lock, events)
    out.update({'ram_min_gib': round(ram_min / 2**30, 2), 'stop_reason': reason, 'started': started, 'ended': time.time(), 'pid': pid,
                'resources': {'samples': len(res),
                              'cpu_pct_one_core': round(100 * (cpu[-1]['cpu_s'] - cpu[0]['cpu_s']) / (cpu[-1]['t'] - cpu[0]['t']), 2) if len(cpu) > 1 else None,
                              'client_ws_max_mib': round(max(r['client_ws'] for r in res) / 2**20) if res else None,
                              **{f'{k}_max_mib': round(max(v) / 2**20) for k in ('client_private', 'supervisor_ws',
                                                                                  'supervisor_private')
                                 if (v := [r[k] for r in res if r.get(k)])},
                              'ram_available_min_gib': round(min(r['ram_available'] for r in res) / 2**30, 2) if res else None,
                              'gpu_used_mib': [min(gpu), max(gpu)] if gpu else None}})
    m1.write(summary or p['summary'], json.dumps(out, indent=1))
    print(json.dumps({k: out[k] for k in ('stop_reason', 'span_s', 'kills', 'kills_per_h', 'base_exp_per_h', 'deaths', 'time_share_s')}))
    return out


def class_facts(log, events):
    """Policy facts after a completed first_job: class and job level from the server's
    confirmed result (the last observer sample may predate the job packet), the rest
    from that sample. None unless the step completed."""
    outcome = log.get('outcome')
    if not isinstance(outcome, dict) or outcome.get('status') != 'completed' or outcome.get('reason') != 'job_changed':
        return None
    samples = [e for e in events if e['type'] == 'sample' and e.get('connected')]
    facts = facts_of(dict(samples[-1], job_id=0)) if samples else None
    after = (outcome.get('evidence') or {}).get('after', {}).get('exp', '')
    if not facts or not re.fullmatch(r'\d+,\d+,\d+,\d+', after):
        return None
    base, _, job_level, _ = (int(v) for v in after.split(','))
    return {**facts, 'source': f'first_job {outcome["request_id"]} completed/job_changed', 'job': log['job'],
            'level': {'base': base, 'job': job_level}}


def class_refit(runtime, service=None, *, confirmed=None):
    """After a completed first-job step: field decision and profile for the new class."""
    p = paths(runtime)
    log = load(p['base']/'first-job.json', {})
    if confirmed is not None:
        # The class packet can arrive before the level reset. Use the later validated snapshot.
        outcome = log.get('outcome')
        if not isinstance(outcome, dict) or (outcome.get('status'), outcome.get('reason')) != ('completed', 'job_changed'):
            raise RuntimeError('no confirmed first job')
        evidence = outcome.get('evidence') or {}
        if (confirmed != log.get('confirmed') or confirmed['job'] != log.get('job')
                or confirmed['level']['job'] != 1
                or any(JOBS.get(evidence.get(k)) != confirmed['job'] for k in ('expected_job', 'observed_job'))):
            raise RuntimeError('inconsistent class or level after first job')
        facts = dict(confirmed, source=f'first_job {outcome["request_id"]} completed/job_changed')
    else:
        # Standalone mode may have only a connected sample from before the bridge started.
        facts = class_facts(log, read_events(p['events'], log.get('started', 0) - 3600))
        if not facts:
            raise RuntimeError('no completed first_job with observed facts')
    policy = effective_policy(runtime)
    policy['character'] = facts
    decided = FieldChoice(runtime, service).decide(policy, 'class_change')
    prepare(runtime, None, facts)
    return facts, decided


def fleet_watch(runtime, seconds, job, summary, ram_min):
    """One opt-in promotion per bot. Both watch legs and the bridge share one deadline."""
    from scripts.fleet_job import combined
    p = paths(runtime)
    deadline = time.time() + seconds
    first = watch(runtime, seconds, None, summary, ram_min, deadline=deadline)
    if first['stop_reason'] != 'job10_ready':
        return first
    out = dict(first)
    step = {'job': job, 'status': 'stopped', 'stage': 'precheck'}
    try:
        if deadline - time.time() < 60:
            step['reason'] = 'insufficient time for a confirmed first job'
            out['stop_reason'] = 'time_budget'
            return out
        if (p['base']/'first-job.json').exists() or (p['base']/'first-job.pending').exists():
            raise RuntimeError('previous first job requires review')
        if first['unexpected'] or any('stop_error' in e or 'social_close_error' in e for e in first['refit_requests']):
            raise RuntimeError('unclean stop before first job')
        if any((p['observer']/name).exists() for name in ('act.request', 'reload.request')):
            raise RuntimeError('unconsumed action before first job')
        step['stage'] = 'first_job'
        log = first_job(runtime, job, deadline=deadline)
        if not log.get('confirmed'):
            raise RuntimeError('class change unconfirmed')
        step.update(stage='class_refit', request_id=log['outcome']['request_id'])
        facts, decision = class_refit(runtime, confirmed=log['confirmed'])
        if facts['job'] != job or effective_policy(runtime)['character']['job'] != job:
            raise RuntimeError('new profile does not match the confirmed class')
        step.update(status='confirmed', field=decision['field_id'])
        (p['base']/'first-job.pending').unlink()
        out['stop_reason'] = 'time_budget'
        if deadline - time.time() >= 10:
            step['stage'] = 'resume'
            check_fleet_job(p['base'], job)
            start(runtime)
            check_fleet_job(p['base'], job)
            second = watch(runtime, max(0, deadline - time.time()), None,
                           p['base']/'fleet-resumed.json', ram_min, deadline=deadline)
            out = combined(first, second)
            if out['stop_reason'] in ('job10_ready', 'unexpected:job_mismatch'):
                raise RuntimeError('unexpected class observed after job change')
    except Exception as error:  # A failed step ends only this bot. No second attempt.
        step['reason'] = f'{type(error).__name__}: {error}'
        out['stop_reason'] = 'first_job_stopped'
        if (p['base']/'first-job.pending').exists():
            step['status'] = 'review_required'
        if (p['base']/'processes.json').exists():
            stop(runtime)
    finally:
        out['first_job'] = step
        out['ended'] = time.time()
        m1.write(summary, json.dumps(out, indent=1))
    return out


def campaign(runtime, seconds, job, summary_dir, ram_min=RAM_MIN, service=None):
    """One unattended run: auto until Job 10, the reconciled first-job step, the
    policy for the new class and auto again until the budget ends. Any other stop
    ends it; nothing is retried or resent."""
    p = paths(runtime)
    summary_dir.mkdir(parents=True, exist_ok=True)
    started, legs, n = time.time(), [], 0
    while time.time() - started < seconds - 60:
        n += 1
        start(runtime)
        out = watch(runtime, seconds - (time.time() - started), None, summary_dir/f'leg-{n}.json', ram_min, service)
        legs.append({'leg': n, 'stop_reason': out['stop_reason'], 'span_s': out['span_s']})
        if out['stop_reason'] != 'job10_ready':
            break
        log = first_job(runtime, job)
        legs.append({'first_job': log.get('outcome'), 'before': log.get('before'), 'after': log.get('after')})
        m1.write(summary_dir/'first-job.json', json.dumps(log, indent=1, default=str))
        try:
            facts, decided = class_refit(runtime, service)
        except RuntimeError as e:
            legs.append({'stop': str(e)}); break
        legs.append({'class_refit': facts, 'field': decided['field_id']})
    record = {'started': started, 'ended': time.time(), 'seconds': seconds, 'legs': legs,
              'interventions': 0, 'note': 'interventions counts manual actions during the campaign; it starts at 0 and '
                                          'any manual stop, restart or command ends the campaign'}
    m1.write(summary_dir/'campaign.json', json.dumps(record, indent=1, default=str))
    print(json.dumps(record, default=str))
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('preflight', 'prepare', 'start', 'watch', 'stop', 'report', 'progress', 'first-job',
                                            'campaign', 'class-refit'))
    # Only classes the profile generator knows (skill prefix, build): another class
    # would be changed irreversibly and then could not be refit.
    parser.add_argument('--job', default='Swordman', choices=sorted(set(JOBS.values()) - {'Novice'}))
    parser.add_argument('--continue-job', choices=sorted(set(JOBS.values()) - {'Novice'}),
                        help='fleet watch only: make one checked class change and resume')
    parser.add_argument('--runtime', required=True, type=Path)
    parser.add_argument('--seconds', type=int, default=3600)
    parser.add_argument('--since', type=float, default=0)
    parser.add_argument('--character', default='tarin', choices=sorted(CHARACTERS))
    parser.add_argument('--policy', type=Path, help="default: the character's config/r1-policy*.json")
    parser.add_argument('--summary', type=Path, help='summary path (default <character dir>/summary.json)')
    parser.add_argument('--ram-min-gib', type=float, default=RAM_MIN / 2**30,
                        help='stop below this free RAM (default 2; the user may lower it)')
    parser.add_argument('--no-inference', action='store_true', help='field decisions without the planner (the default)')
    parser.add_argument('--field-llm', action='store_true',
                        help='ask the cloud planner for field decisions (off by default: scale plan, local choice)')
    parser.add_argument('--out', type=Path, help='campaign: summaries directory')
    parser.add_argument('--no-skills', action='store_true', help='R2 A/B control arm: profiles without combat skills')
    args = parser.parse_args()
    if args.continue_job and (args.command != 'watch' or not args.summary or args.policy or args.field_llm or args.no_skills):
        parser.error('--continue-job requires watch --summary and the standard local character policy')
    use(args.character)
    global SKILLS_OFF
    SKILLS_OFF = args.no_skills
    service = None if args.no_inference or not args.field_llm \
        or args.command not in ('prepare', 'watch', 'campaign', 'class-refit') \
        else planner_service()
    try:
        run(args, service)
    finally:
        if service:
            service.close()


def run(args, service):
    if args.command == 'preflight':
        preflight(args.runtime)
    elif args.command == 'prepare':
        bind(args.runtime)
        policy = effective_policy(args.runtime, args.policy)
        print(json.dumps({k: v for k, v in FieldChoice(args.runtime, service).decide(policy, 'start').items()
                          if k in ('field_id', 'decision', 'served_by', 'reason', 'options')}))
        prepare(args.runtime, args.policy)
    elif args.command == 'start':
        start(args.runtime)
    elif args.command == 'watch' and args.continue_job:
        fleet_watch(args.runtime, args.seconds, args.continue_job, args.summary, int(args.ram_min_gib * 2**30))
    elif args.command == 'watch':
        watch(args.runtime, args.seconds, args.policy, args.summary, int(args.ram_min_gib * 2**30), service)
    elif args.command == 'class-refit':
        bind(args.runtime)
        facts, decided = class_refit(args.runtime, service)
        print(json.dumps({'facts': facts, 'field': decided['field_id'], 'decision': decided['decision'],
                          'served_by': decided['served_by']}))
    elif args.command == 'campaign':
        campaign(args.runtime, args.seconds, args.job, args.out or paths(args.runtime)['base']/'campaign',
                 int(args.ram_min_gib * 2**30), service)
    elif args.command == 'stop':
        stop(args.runtime)
    elif args.command == 'progress':
        print(json.dumps(progress_report(args.runtime, args.since, lock_map(effective_policy(args.runtime, args.policy))),
                         indent=1))
    elif args.command == 'first-job':
        log = first_job(args.runtime, args.job)
        print(json.dumps({k: log.get(k) for k in ('outcome', 'before', 'after')}, default=str))
    else:
        print(json.dumps(summarize(read_events(paths(args.runtime)['events'], args.since),
                                   lock_map(effective_policy(args.runtime, args.policy)), args.since or None), indent=1))


if __name__ == '__main__':
    main()
