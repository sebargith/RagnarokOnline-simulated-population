"""R3 two-bot test runner: put Tarin and Nilo at the same meeting point, run both until a
goal is observed (or a time cap), stop both, and report what each bot perceived and did.

    python scripts/r3_pair.py --runtime <runtime> --goal greeted --meet prt_fild08:280:255:5 --max-seconds 600

The meeting point (runtime/shared/meet.json, read by run_r1 prepare) keeps both bots hunting
inside the same small box, so interactions happen in minutes instead of waiting for chance
encounters. Field planning is off (--no-inference) during the test; the meeting point is
cleared at the end. Goals are checks over the bots' own events (bridge/r1/r1_social.pl,
r1_act.pl), one function each in GOALS.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import run_r1  # noqa: E402
from agent.social import trade_line, write_request  # noqa: E402

PY = sys.executable
BOTS = {'tarin': 'Tarin', 'nilo': 'Nilo'}
POLL_S = 3


def events_since(runtime, bot, since):
    path = runtime/run_r1.CHARACTERS[bot]['dir']/'observer/events.jsonl'
    return [e for e in run_r1.read_events(path, since)]


def heard(events, speaker):
    return any(e['type'] == 'chat' and e.get('speaker') == speaker for e in events)


def greeted(by_bot):
    """S2: each bot heard the other's greeting, and nobody spoke more than once per peer."""
    ok = all(heard(by_bot[b], BOTS[o]) for b in by_bot for o in by_bot if o != b)
    return ok, {b: sum(1 for e in ev if e['type'] == 'act_done') for b, ev in by_bot.items()}


def conversation(by_bot, now=None, settle_s=20):
    """S3: a real exchange (each bot heard the other at least twice), then silence for settle_s,
    so a conversation that does not close shows up as a failure (more than MAX_TURNS lines)."""
    from agent.social import MAX_TURNS
    now = now or time.time()
    said = sorted((e['t'], b, e.get('text')) for b, ev in by_bot.items() for e in ev
                  if e['type'] == 'act_done' and e.get('action', 'say') == 'say')
    heard_n = {b: sum(1 for e in ev if e['type'] == 'chat' and e.get('speaker') in BOTS.values()
                      and e.get('speaker') != BOTS[b]) for b, ev in by_bot.items()}
    quiet = bool(said) and now - said[-1][0] >= settle_s
    ok = all(n >= 2 for n in heard_n.values()) and quiet
    return ok, {'lines': len(said), 'heard': heard_n, 'within_max_turns': len(said) <= MAX_TURNS,
                'transcript': [f'{BOTS[b]}: {text}' for _, b, text in said]}


def party(by_bot):
    """S4: each bot's latest party_state (the server's view) lists both bots, online, in the same party.
    formed_now tells a party formed in this run from one that already existed on the server."""
    names = set(BOTS.values())
    last = {b: next((e for e in reversed(ev) if e['type'] == 'party_state'), None) for b, ev in by_bot.items()}
    ok = all(s and s.get('joined') and names <= set(s.get('members', ())) and names <= set(s.get('online', ()))
             for s in last.values()) and len({s['party'] for s in last.values()}) == 1
    formed = any(e['type'] == 'act_done' and (e.get('action') == 'party_invite' or e.get('accept') is True)
                 for ev in by_bot.values() for e in ev)
    return ok, {'party': {b: s and {k: s.get(k) for k in ('party', 'leader', 'members', 'online')} for b, s in last.items()},
                'formed_now': formed}


def deal(by_bot, ledger_status=None, paid=False):
    """S5: one gift completed on both sides (r1_act) and reconciled by each bot's own ledger with the
    server's saved inventory. ledger_status(bot, id) -> status (the runner reads both ledgers as a verifier)."""
    done = {b: [e for e in ev if e['type'] == 'act_done' and e.get('result') == 'complete'
                and e.get('action') in ('deal_give', 'deal_receive') and (not paid or (e.get('zeny') or 0) > 0)]
            for b, ev in by_bot.items()}
    failed = {b: [e.get('error') for e in ev if e['type'] == 'act_failed' and str(e.get('action', '')).startswith('deal_')]
              for b, ev in by_bot.items()}
    asks = [f"{b}: {e.get('text')}" for b, ev in by_bot.items() for e in ev
            if e['type'] == 'act_done' and e.get('channel') == 'party']
    status = {b: [ledger_status(b, e['id']) if ledger_status else None for e in d] for b, d in done.items()}
    roles = {e['action'] for d in done.values() for e in d}
    ok = roles == {'deal_give', 'deal_receive'} and all(st and all(x == 'completed' for x in st) for st in status.values())
    return ok, {'deals': {b: [{k: e.get(k) for k in ('action', 'peer', 'item', 'amount', 'before', 'after', 'zeny',
                                                     'zeny_before', 'zeny_after', 'seconds')}
                              for e in d] for b, d in done.items()},
                'ledger': status, 'failed': failed, 'party_lines': asks}


def ledger_reader(runtime):
    import sqlite3

    def status(bot, key):
        path = runtime/run_r1.CHARACTERS[bot]['dir']/'deals.sqlite'
        if not path.exists():
            return None
        db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
        try:
            row = db.execute('SELECT status FROM deal WHERE id=?', (key,)).fetchone()
        finally:
            db.close()
        return row and row[0]
    return status


def sale(by_bot, ledger_status=None):
    """E5: one paid deal (zeny > 0) completed on both sides and reconciled (items and zeny) by both ledgers."""
    return deal(by_bot, ledger_status, paid=True)


def plan(by_bot):
    """R4: one bot proposed a field over party chat and the other agreed to that same field (both lines sent)."""
    from agent.social import AGREE_RE, PROPOSE_RE, STAY
    sent = [(e['t'], b, e.get('text') or '') for b, ev in by_bot.items() for e in ev
            if e['type'] == 'act_done' and e.get('action', 'say') == 'say' and e.get('channel') == 'party']
    for t, b, text in sorted(sent):
        m = PROPOSE_RE.match(text)
        if not m:
            continue
        agree = next(((t2, b2) for t2, b2, x in sorted(sent) if b2 != b and t2 >= t and AGREE_RE.match(x)
                      and AGREE_RE.match(x).group(1) == m.group(1)), None)
        refused = any(b2 != b and t2 >= t and x == STAY for t2, b2, x in sent)
        if agree:
            return True, {'field': m.group(1), 'proposer': b, 'agreed_by': agree[1], 'agreed_at': agree[0],
                          'seconds_to_agree': round(agree[0] - t, 1)}
        if refused:
            return False, {'field': m.group(1), 'proposer': b, 'refused': True}
    return False, {'proposals': [x for _, _, x in sent if PROPOSE_RE.match(x)]}


def plan_stats(by_bot, field, agreed_at):
    """R4 after the agreement: each bot's reload to the agreed lockMap and arrival there, and how much of the time
    both bots were on the same map (and on the agreed one), from their own samples paired within 6 s."""
    out = {}
    for bot, ev in by_bot.items():
        reload = next((e for e in ev if e['type'] == 'reloaded' and e.get('lockMap') == field and e.get('ok')), None)
        there = next((e for e in ev if e['type'] == 'sample' and e.get('map') == field and e['t'] >= agreed_at), None)
        out[bot] = {'reloaded_to_field': bool(reload), 'arrived_s': round(there['t'] - agreed_at) if there else None}
    maps = [[(e['t'], e.get('map')) for e in by_bot[k] if e['type'] == 'sample' and e.get('map')] for k in by_bot]
    rows = []
    for t, m in maps[0] if maps else []:
        row = [m]
        for other in maps[1:]:
            near = min(other, key=lambda x: abs(x[0] - t), default=None)
            if not near or abs(near[0] - t) > 6:
                break
            row.append(near[1])
        else:
            rows.append(row)
    out['samples_paired'] = len(rows)
    out['same_map_share'] = round(sum(1 for r in rows if len(set(r)) == 1) / len(rows), 2) if rows else None
    out['both_on_field_share'] = round(sum(1 for r in rows if set(r) == {field}) / len(rows), 2) if rows else None
    return out


GOALS = {'greeted': greeted, 'conversation': conversation, 'party': party, 'deal': deal, 'sale': sale, 'plan': plan}


SOLO_KILLS_PER_H = {'tarin': 305, 'nilo': 413}  # S1, 15 min, both on prt_fild08 without a party (none for sela yet)
CONVERSATION_GAP_S = 90


def hold_stats(by_bot, seconds, party_at_start=None):
    """Per bot while holding (S4 party hunting, S6 acceptance): kills/h against the solo reference, deaths,
    social activity (lines said/heard, conversations split by CONVERSATION_GAP_S, the longest one),
    time in a party with the other bot, gifts and their outcome."""
    from agent.social import MAX_TURNS
    out = {}
    names = set(BOTS.values())
    for bot, ev in by_bot.items():
        kills = sum(1 for e in ev if e['type'] == 'kill')
        said = [e for e in ev if e['type'] == 'act_done' and e.get('action', 'say') == 'say']
        heard = [e for e in ev if e['type'] == 'chat' and e.get('speaker') in names - {BOTS[bot]}]
        lines = sorted((e['t'], e.get('speaker') or BOTS[bot]) for e in said + heard
                       if e.get('channel') in ('public', 'whisper')
                       or (e.get('channel') == 'party' and not trade_line(e.get('text') or '')))
        convs = [len(r) for r in conversation_runs(lines)]
        party_s, since = 0.0, None
        start = (party_at_start or {}).get(bot)  # the party state carried into the hold (no event repeats it)
        if start and start.get('joined') and names <= set(start.get('online') or ()):
            since = min((e['t'] for e in ev), default=start['t'])
        for e in [e for e in ev if e['type'] == 'party_state']:
            together = e.get('joined') and names <= set(e.get('online') or ())
            if together and since is None:
                since = e['t']
            elif not together and since is not None:
                party_s += e['t'] - since; since = None
        if since is not None and ev:
            party_s += max(e['t'] for e in ev) - since
        hours = seconds / 3600 if seconds else 0
        out[bot] = {'kills': kills, 'kills_per_h': round(kills / hours, 1) if hours else None,
                    'vs_solo': round(kills / hours / SOLO_KILLS_PER_H[bot], 2) if hours and bot in SOLO_KILLS_PER_H else None,
                    'deaths': sum(1 for e in ev if e['type'] == 'died'),
                    'disconnects': sum(1 for e in ev if e['type'] == 'disconnected'),
                    'said': len(said), 'heard': len(heard),
                    'messages_per_h': round(len(said) / hours, 1) if hours else None,
                    'conversations': len(convs), 'longest_conversation': max(convs, default=0),
                    'conversation_loop': max(convs, default=0) > MAX_TURNS,
                    'party_s': round(party_s),
                    'deals': [{k: e.get(k) for k in ('action', 'peer', 'item', 'amount', 'before', 'after', 'result', 'error')}
                              for e in ev if e['type'] in ('act_done', 'act_failed')
                              and str(e.get('action', '')).startswith('deal_')],
                    'map': next((e.get('map') for e in reversed(ev) if e['type'] == 'sample'), None)}
    return out


class Stall:
    """Ends a run early instead of waiting out its time: before the goal, no new social event from either bot
    for GOAL_IDLE_S once both are in game; while holding, a bot without a kill and without moving for
    HOLD_IDLE_S. Prints one status line per STATUS_S (elapsed, kills, position, last social event age)."""
    GOAL_IDLE_S, HOLD_IDLE_S, STATUS_S = 150, 240, 60
    # 'map' counts as progress: a bot on a supply run (town and back) is busy, not stuck
    SOCIAL = ('seen', 'chat', 'act_done', 'act_failed', 'party_state', 'party_invite', 'party_change', 'deal_offer', 'map')

    def __init__(self, since, meet_map=None):
        self.since, self.status_t, self.meet_map = since, since, meet_map

    def check(self, by_bot, now, goal):
        social = [e['t'] for ev in by_bot.values() for e in ev if e['type'] in self.SOCIAL]
        rows = {}
        for bot, ev in by_bot.items():
            samples = [e for e in ev if e['type'] == 'sample' and e.get('connected')]
            kills = [e['t'] for e in ev if e['type'] == 'kill']
            moved = [samples[i]['t'] for i in range(1, len(samples))
                     if (samples[i]['x'], samples[i]['y']) != (samples[i - 1]['x'], samples[i - 1]['y'])]
            active = max(kills[-1:] + moved[-1:] + [samples[0]['t'] if samples else self.since])
            rows[bot] = {'kills': len(kills), 'pos': samples and (samples[-1]['x'], samples[-1]['y']),
                         'idle_s': round(now - active), 'in_game': bool(samples)}
        if now - self.status_t >= self.STATUS_S:
            self.status_t = now
            print(json.dumps({'status': round(now - self.since), 'social_idle_s': round(now - max(social, default=self.since)),
                              **rows}), flush=True)
        if goal:
            ready = [min(e['t'] for e in ev if e['type'] == 'sample') for ev in by_bot.values()
                     if any(e['type'] == 'sample' for e in ev)]
            # while a bot is away from the meeting map (supplying), the clock restarts
            away = [now for ev in by_bot.values() for e in [next((x for x in reversed(ev) if x['type'] == 'sample'), None)]
                    if e and self.meet_map and e.get('map') != self.meet_map]
            if len(ready) == len(by_bot) and now - max(social + ready + away) > self.GOAL_IDLE_S:
                return self._alert(f'no social progress for {self.GOAL_IDLE_S} s before the goal', rows)
        else:
            idle = [b for b, r in rows.items() if r['in_game'] and r['idle_s'] > self.HOLD_IDLE_S]
            if idle:
                return self._alert(f'{", ".join(idle)} without a kill or a step for {self.HOLD_IDLE_S} s', rows)
        return None

    def _alert(self, why, rows):
        alert = {'ALERT': why, 'bots': rows}
        print(json.dumps(alert), flush=True)
        return alert


def warm_chat_model(timeout=200):
    """Load the local chat model before the bots start (its cold load can exceed a minute)."""
    import urllib.request
    from inference.roles import candidate, load_roles
    doc = load_roles()
    config, model, _ = candidate(doc, doc['roles']['chat']['primary'])
    body = json.dumps({'model': model, 'prompt': '', 'keep_alive': config.get('keep_alive', '30m')}).encode()
    started = time.time()
    with urllib.request.urlopen(urllib.request.Request(config['endpoint'] + '/api/generate', body,
                                                       {'Content-Type': 'application/json'}), timeout=timeout) as r:
        r.read()
    return round(time.time() - started, 1)


def run(cmd, timeout=180):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=ROOT)
    return r.returncode, (r.stdout + r.stderr).strip().splitlines()[-1:] if (r.stdout or r.stderr) else []


def timeline(by_bot):
    kinds = ('seen', 'chat', 'act_done', 'act_failed', 'party_invite', 'party_change', 'party_state', 'deal_offer',
             'deal_result')  # act_done/act_failed of deals carry item, amount and the client counts
    rows = []
    for bot, events in by_bot.items():
        for e in events:
            if e['type'] in kinds and not (e['type'] == 'act_failed' and str(e.get('error', '')).startswith('peer ')):
                rows.append({'t': round(e['t'], 1), 'bot': bot, 'type': e['type'],
                             **{k: e[k] for k in ('event', 'name', 'channel', 'speaker', 'text', 'error', 'action', 'party',
                                                  'members', 'to', 'peer', 'item', 'amount', 'before', 'after',
                                                  'result') if e.get(k) is not None and e.get(k) != ''}})
    return sorted(rows, key=lambda r: r['t'])


def party_chat(by_bot, near_max=9):
    """R3 party chat (docs/R3_PARTY_CHAT.md): conversations over party chat (fixed trade lines excluded, both bots'
    own sent lines, split by CONVERSATION_GAP_S) and the largest distance between the bots while each one lasted,
    from both bots' own position samples on the same map (cells, Chebyshev as the server counts them)."""
    said = sorted((e['t'], BOTS[b], e.get('text')) for b, ev in by_bot.items() for e in ev
                  if e['type'] == 'act_done' and e.get('action', 'say') == 'say' and e.get('channel') == 'party'
                  and not trade_line(e.get('text') or ''))
    runs = conversation_runs(said)
    pos = {b: [(e['t'], e.get('map'), e.get('x'), e.get('y')) for e in ev if e['type'] == 'sample' and e.get('x') is not None]
           for b, ev in by_bot.items()}
    out = []
    for run in runs:
        t0, t1 = run[0][0] - 5, run[-1][0] + 5
        far = None
        keys = {v: k for k, v in BOTS.items()}
        talkers = sorted({keys[who] for _, who, _ in run if who in keys})
        pair = talkers[:2] if len(talkers) >= 2 else list(pos)[:2]  # the two who talked (R5: one floor)
        a, b = (pos.get(k, []) for k in pair) if len(pair) == 2 else ([], [])
        for ta, ma, xa, ya in (p for p in a if t0 <= p[0] <= t1):
            near = min((p for p in b if abs(p[0] - ta) <= 6), key=lambda p: abs(p[0] - ta), default=None)
            if near and near[1] == ma:
                d = max(abs(xa - near[2]), abs(ya - near[3]))
                far = d if far is None else max(far, d)
        out.append({'lines': len(run), 'speakers': sorted({who for _, who, _ in run}), 'max_distance': far,
                    'transcript': [f'{who}: {text}' for _, who, text in run]})
    return {'conversations': out, 'far_conversation': any(c['lines'] >= 4 and (c['max_distance'] or 0) > near_max
                                                           for c in out),
            # R5: a conversation run with more than two speakers means a third member broke into an open floor
            'floor_violations': floor_violations(said),
            'answers_per_request': answers_per_request(by_bot)}


def conversation_runs(lines):
    """Split (t, speaker, ...) lines into conversations: a gap over CONVERSATION_GAP_S, or a third speaker after two
    (R5: with three bots one pair may start talking right after another pair closed its conversation)."""
    runs, cur, who = [], [], set()
    for line in lines:
        if cur and (line[0] - cur[-1][0] > CONVERSATION_GAP_S or (line[1] not in who and len(who) >= 2)):
            runs.append(cur); cur, who = [], set()
        cur.append(line); who.add(line[1])
    if cur:
        runs.append(cur)
    return runs


def floor_violations(said):
    """R5: replay the party floor every bot derives (a run closes after MAX_TURNS lines or IDLE_S of silence) and
    count runs with a third speaker in them."""
    from agent.social import IDLE_S, MAX_TURNS
    runs, cur = [], []
    for t, who, _ in said:
        if cur and (t - cur[-1][0] > IDLE_S or len(cur) >= MAX_TURNS):
            runs.append(cur); cur = []
        cur.append((t, who))
    if cur:
        runs.append(cur)
    return sum(1 for r in runs if len({who for _, who in r}) > 2)


def answers_per_request(by_bot, window_s=30):
    """R5: party trade answers (offer, sale or decline) to each request within window_s; more than one is a duplicate."""
    from agent.social import DECLINE_RE, OFFER_RE, REQUEST_RE, SALE_RE
    said = sorted((e['t'], b, e.get('text') or '') for b, ev in by_bot.items() for e in ev
                  if e['type'] == 'act_done' and e.get('action', 'say') == 'say' and e.get('channel') == 'party')
    out = []
    for t, b, text in said:
        if REQUEST_RE.match(text):
            out.append(sum(1 for t2, b2, x in said if b2 != b and 0 <= t2 - t <= window_s
                           and any(r.match(x) for r in (OFFER_RE, SALE_RE, DECLINE_RE))))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--runtime', required=True, type=Path)
    ap.add_argument('--goal', required=True, choices=sorted(GOALS))
    ap.add_argument('--meet', required=True, help='map:x:y[:radius], inside the hunt field of both bots')
    ap.add_argument('--max-seconds', type=int, default=600)
    ap.add_argument('--reset-social', action='store_true', help='forget greeting cooldowns (social.json) first')
    ap.add_argument('--hold-seconds', type=int, default=0,
                    help='keep both bots playing this long after the goal (e.g. hunting as a party), then stop')
    ap.add_argument('--leave-party', action='store_true', help='both bots leave their party before stopping')
    ap.add_argument('--fixture', type=json.loads, default=None,
                    help='declared test adjustments per character, e.g. \'{"Tarin": {"stock": {"507": 20}}}\'; '
                         'written to runtime/shared/r3-fixture.json for this run only and recorded in the report')
    ap.add_argument('--ram-min-gib', type=float, default=0.5)
    ap.add_argument('--bots', default='tarin,nilo', help='comma-separated characters of run_r1 (R5: tarin,nilo,sela)')
    ap.add_argument('--out', type=Path, help='report path (default <runtime>/shared/r3-<goal>-<time>.json)')
    args = ap.parse_args()
    BOTS.clear()
    BOTS.update({b: run_r1.CHARACTERS[b]['name'] for b in args.bots.split(',')})
    runtime = args.runtime.resolve()
    base = [PY, str(ROOT/'scripts/run_r1.py')]
    started = time.time()
    report = {'goal': args.goal, 'meet': args.meet, 'started': started, 'steps': []}
    from agent.social import SocialController
    if args.goal in ('conversation', 'party', 'deal', 'sale', 'plan') and not SocialController.AUDIENCE_ONLY:
        # model for every reply (old mode): load it before the bots start; with an audience rule it loads on demand
        report['chat_model_load_s'] = warm_chat_model()
    fixture_path = runtime/'shared/r3-fixture.json'
    if args.fixture:
        fixture_path.write_text(json.dumps(args.fixture, indent=1), encoding='utf-8')
        report['fixture'] = args.fixture
    meet = run_r1.set_meet(runtime, args.meet, args.max_seconds + 600)
    report['meet_box'] = meet
    watchers = {}
    try:
        for bot in BOTS:
            if args.reset_social:
                (runtime/run_r1.CHARACTERS[bot]['dir']/'social.json').unlink(missing_ok=True)
            # a request left by an interrupted run (e.g. its party_leave) must not run at the next login
            (runtime/run_r1.CHARACTERS[bot]['dir']/'observer/act.request').unlink(missing_ok=True)
            for step in (['prepare', '--no-inference'], ['start', '--ram-min-gib', str(args.ram_min_gib)]):
                code, tail = run(base + [step[0], '--runtime', str(runtime), '--character', bot] + step[1:])
                report['steps'].append({'bot': bot, 'step': step[0], 'code': code, 'tail': tail})
                if code:
                    raise SystemExit(f'{bot} {step[0]} failed: {tail}')
            summary = runtime/run_r1.CHARACTERS[bot]['dir']/f'r3-{args.goal}.json'
            watchers[bot] = (subprocess.Popen(base + ['watch', '--runtime', str(runtime), '--character', bot,
                                                      # the goal phase plus the hold: the hold must not be cut short
                                                      '--seconds', str(args.max_seconds + args.hold_seconds), '--no-inference',
                                                      '--ram-min-gib', str(args.ram_min_gib), '--summary', str(summary)],
                                              cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL), summary)
        met, detail = False, None
        watch_ = Stall(time.time(), meet['map'])
        while time.time() - started < args.max_seconds + 60:
            time.sleep(POLL_S)
            by_bot = {b: events_since(runtime, b, started) for b in BOTS}
            met, detail = (GOALS[args.goal](by_bot, ledger_reader(runtime)) if args.goal in ('deal', 'sale')
                           else GOALS[args.goal](by_bot))
            if args.goal == 'plan' and detail and detail.get('refused'):
                break  # the other bot refused: nothing to hold
            if met or any(w.poll() is not None for w, _ in watchers.values()):
                break
            alert = watch_.check(by_bot, time.time(), goal=True)
            if alert:
                report['stalled'] = alert
                break
        report.update(goal_met=met, goal_detail=detail, seconds_to_goal=round(time.time() - started) if met else None)
        if met and args.hold_seconds:
            # Hunt as a party on the whole field (no box): each supervisor reloads its profile.
            if args.goal == 'plan':
                run_r1.set_meet(runtime, None, 0)  # R4: each bot now follows its own field.json (the agreed field)
            else:
                run_r1.set_meet(runtime, meet['map'], args.hold_seconds + 600)
            hold_start = time.time()
            hold_end = hold_start + args.hold_seconds
            watch_ = Stall(hold_start)
            while time.time() < hold_end and all(w.poll() is None for w, _ in watchers.values()):
                time.sleep(POLL_S)
                alert = watch_.check({b: events_since(runtime, b, hold_start) for b in BOTS}, time.time(), goal=False)
                if alert:
                    report['stalled'] = alert
                    break
            report['held_s'] = round(time.time() - hold_start)
            before = {b: next((e for e in reversed(events_since(runtime, b, started)) if e['type'] == 'party_state'
                               and e['t'] < hold_start), None) for b in BOTS}
            held = {b: events_since(runtime, b, hold_start) for b in BOTS}
            report['hold'] = hold_stats(held, report['held_s'], before)
            report['party_chat'] = party_chat(held)
            if args.goal == 'plan' and detail and detail.get('field'):
                agreed = {b: events_since(runtime, b, detail['agreed_at'] - 1) for b in BOTS}
                report['plan'] = plan_stats(agreed, detail['field'], detail['agreed_at'])
    finally:
        if args.leave_party:
            for bot in BOTS:
                write_request(runtime/run_r1.CHARACTERS[bot]['dir']/'observer',
                              {'id': f'party_leave-{bot}-{int(time.time())}', 'action': 'party_leave'})
            time.sleep(8)
        for bot in BOTS:
            run(base + ['stop', '--runtime', str(runtime), '--character', bot])
        for bot, (w, summary) in watchers.items():
            try:
                w.wait(timeout=120)
            except subprocess.TimeoutExpired:
                w.kill()
            s = run_r1.load(summary, {})
            report.setdefault('bots', {})[bot] = {k: s.get(k) for k in ('stop_reason', 'span_s', 'kills', 'kills_per_h', 'resources', 'deaths',
                                                                       'unexpected', 'disconnects', 'social_requests',
                                                                       'social_stats')}
        run_r1.set_meet(runtime, None, 0)
        fixture_path.unlink(missing_ok=True)
    by_bot = {b: events_since(runtime, b, started) for b in BOTS}
    report['timeline'] = timeline(by_bot)
    report['ended'] = time.time()
    out = args.out or runtime/'shared'/f"r3-{args.goal}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k: report.get(k) for k in ('goal', 'goal_met', 'seconds_to_goal', 'goal_detail', 'stalled')}
                     | {'report': str(out)}, ensure_ascii=False))
    return 0 if report.get('goal_met') else 1


if __name__ == '__main__':
    sys.exit(main())
