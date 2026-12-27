"""Run several bots at once (Result 4): staggered start, one supervisor (run_r1 watch) per bot, one health
line a minute and a single report. Each bot keeps its own supervisor, memory and guards; this only launches,
observes and stops them.

    python scripts/fleet.py run --runtime <runtime> --seconds 1800
    python scripts/fleet.py stop --runtime <runtime>        # after an interrupted run
"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import run_r1  # noqa: E402
from agent.deals import DealLedger, UNRESOLVED, server_count  # noqa: E402
from agent.session_review import review_fleet  # noqa: E402

BASE = [sys.executable, str(ROOT/'scripts/run_r1.py')]
POLL_S, STATUS_S, STALE_S = 5, 60, 20  # a bot is in game while its newest sample is at most STALE_S old
STAGGER_S = 5
STOP_WAIT_S = 90
WINDOW = re.compile(r'((?:[01][0-9]|2[0-3]):[0-5][0-9])-((?:[01][0-9]|2[0-3]):[0-5][0-9])')


class ScheduleError(ValueError):
    """Invalid schedule supplied before any clients were started."""


def scheduled_bots(bots, schedule, local):
    """Select once, before opening any bot directory. Daily local windows include the
    opening minute and exclude the closing minute. The session still runs for --seconds.
    """
    if not isinstance(schedule, dict) or set(schedule) != {'max_starts', 'windows'}:
        raise ScheduleError('schedule requires max_starts and windows')
    limit, windows = schedule['max_starts'], schedule['windows']
    if type(limit) is not int or not 1 <= limit <= 8:
        raise ScheduleError('max_starts must be an integer from 1 to 8')
    if not isinstance(windows, dict) or windows.keys() - run_r1.CHARACTERS.keys():
        raise ScheduleError('windows must map registered bot ids to daily periods')
    minute = local.strftime('%H:%M')
    available = set()
    for bot, periods in windows.items():
        if not isinstance(periods, list):
            raise ScheduleError(f'{bot} needs a list of HH:MM-HH:MM windows')
        for period in periods:
            match = isinstance(period, str) and WINDOW.fullmatch(period)
            if not match or match[1] == match[2]:
                raise ScheduleError(f'{bot} needs distinct start and end times in HH:MM-HH:MM')
            start, end = match.groups()
            inside = start <= minute < end if start < end else (minute >= start or minute < end)
            if inside:
                available.add(bot)
    selected, deferred = [], {}
    for bot in bots:
        if not windows.get(bot):
            deferred[bot] = 'no_windows'
        elif bot not in available:
            deferred[bot] = 'outside_window'
        elif len(selected) >= limit:
            deferred[bot] = 'max_starts'
        else:
            selected.append(bot)
    return selected, {'local_time': local.isoformat(timespec='seconds'), 'max_starts': limit,
                      'requested': bots, 'deferred': deferred}


def bot_dir(runtime, bot):
    return runtime/run_r1.CHARACTERS[bot]['dir']


def in_game(events, now):
    s = next((e for e in reversed(events) if e['type'] in ('sample', 'disconnected', 'in_game') and e['t'] <= now), None)
    return bool(s and s.get('connected') and now - s['t'] <= STALE_S)


def health(by_bot, now):
    """One status row: who is in game, kills, deaths and disconnects so far, by bot."""
    count = {k: {b: sum(1 for e in ev if e['type'] == t) for b, ev in by_bot.items()}
             for k, t in (('kills', 'kill'), ('deaths', 'died'), ('disconnects', 'disconnected'))}
    return {'in_game': sorted(b for b, ev in by_bot.items() if in_game(ev, now)), 'kills': count['kills'],
            'deaths': sum(count['deaths'].values()), 'disconnects': sum(count['disconnects'].values())}


def together_share(by_bot, start, end, step=10):
    """Share of [start, end] with every bot in game at once, from their own samples."""
    states = {b: iter(e for e in ev if e['type'] in ('sample', 'disconnected', 'in_game')) for b, ev in by_bot.items()}
    upcoming = {b: next(rows, None) for b, rows in states.items()}
    latest = {}
    points = [start + i * step for i in range(int((end - start) // step) + 1)] if end > start else []
    if not points or not states:
        return None
    ok = 0
    for p in points:
        for b, rows in states.items():
            while upcoming[b] and upcoming[b]['t'] <= p:
                latest[b], upcoming[b] = upcoming[b], next(rows, None)
        ok += all(b in latest and latest[b].get('connected') and p - latest[b]['t'] <= STALE_S for b in states)
    return round(ok / len(points), 3)


def parties(by_bot):
    """The last party each bot reported (the server's view): party name -> members of the fleet's reports."""
    out = {}
    for ev in by_bot.values():
        s = next((e for e in reversed(ev) if e['type'] == 'party_state'), None)
        if s and s.get('joined'):
            out[s['party']] = sorted(set(out.get(s['party'], [])) | set(s.get('members', ())))
    return out


def open_deals(runtime, bot):
    """Deals the bot's ledger has not reconciled yet."""
    path = bot_dir(runtime, bot)/'deals.sqlite'
    if not path.exists():
        return 0
    db = sqlite3.connect(f'file:{path.as_posix()}?mode=ro', uri=True)
    try:
        return db.execute('SELECT COUNT(*) FROM deal WHERE status IN (?, ?)', UNRESOLVED).fetchone()[0]
    finally:
        db.close()


def recover_deals(runtime, bot):
    """Inspect just this bot's journal before its client can change the balances."""
    base = bot_dir(runtime, bot)
    path = base/'deals.sqlite'
    if not path.exists():
        return {'status': 'clear'}
    name = run_r1.CHARACTERS[bot]['name']
    ledger = DealLedger(path, name)
    try:
        return ledger.recover(lambda item: server_count(runtime, name, item),
                              lambda since: run_r1.read_events(base/'observer/events.jsonl', since))
    finally:
        ledger.close()


def recorded_review(runtime, report):
    """Rebuild diagnostics from the original time window. No clients, service checks or file writes."""
    start, end = report['began'], report['ended']
    bots = report['bots']
    if not bots and isinstance(report.get('schedule'), dict) and report['schedule'].get('deferred') and end >= start:
        return {'began': start, 'ended': end, 'coverage': {}, 'session_review': {}, 'schedule': report['schedule']}
    if end <= start or not bots or any(b not in run_r1.CHARACTERS for b in bots):
        raise ValueError('invalid recorded fleet or session window')
    by_bot, coverage = {}, {}
    for bot in bots:
        observer = bot_dir(runtime, bot)/'observer'
        events = []
        # Rotation timestamps mark when a file stopped receiving events.
        archives = sorted(p for p in observer.glob('events-*.jsonl')
                          if p.stem[7:].isdigit() and int(p.stem[7:]) + 1 >= start)
        for path in [*archives, observer/'events.jsonl']:
            if not path.is_file():
                continue
            with path.open(encoding='utf-8', errors='replace') as lines:
                for line in lines:
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    if (isinstance(e, dict) and isinstance(e.get('t'), (int, float))
                            and start <= e['t'] <= end and e.get('type') and e['type'] != 'chat'):
                        events.append(e)
            if path.stem.startswith('events-') and int(path.stem[7:]) > end:
                break
        events.sort(key=lambda e: e['t'])
        by_bot[bot] = events
        samples = [e['t'] for e in events if e['type'] == 'sample' and e.get('connected')]
        coverage[bot] = {'samples': len(samples), 'first': samples[0] if samples else None,
                         'last': samples[-1] if samples else None}
    return {'began': start, 'ended': end, 'coverage': coverage,
            'session_review': review_fleet(by_bot, {b: run_r1.CHARACTERS[b]['name'] for b in bots})}


def step(runtime, bot, command, *extra):
    r = subprocess.run(BASE + [command, '--runtime', str(runtime), '--character', bot, *extra],
                       capture_output=True, text=True, timeout=180, cwd=ROOT)
    if r.returncode:
        raise RuntimeError(f'{bot} {command} failed: {(r.stdout + r.stderr).strip()[-400:]}')


def stop_all(runtime, bots):
    """Stop every bot still registered, whatever happened to its supervisor; returns the errors."""
    errors = []
    for bot in bots:
        # Cancel a transition even in the gap where neither client has a registry.
        try:
            (bot_dir(runtime, bot)/'fleet-first-job.active').unlink(missing_ok=True)
        except OSError as error:
            errors.append(f'{bot} cannot cancel first job: {type(error).__name__}')
    for bot in bots:
        if (bot_dir(runtime, bot)/'processes.json').exists():
            try:
                step(runtime, bot, 'stop')
            except (RuntimeError, subprocess.SubprocessError) as e:
                errors.append(str(e))
    return errors


def start_model():
    """The local chat model's server (people are answered with it): started here if it is not running.
    Returns the process to stop at the end, or None (already running, or not installed: plain replies)."""
    endpoint = json.loads((ROOT/'config/m2-operating.json').read_text(encoding='utf-8'))['endpoint']
    try:
        urllib.request.urlopen(endpoint + '/api/version', timeout=3).close()
        return None
    except OSError:
        pass
    exe = shutil.which('ollama')
    return exe and subprocess.Popen([exe, 'serve'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def stop_model(process):
    if process and process.poll() is None:  # with the model it may have loaded
        subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True)


def fleet(runtime, bots, seconds, stagger, ram_min_gib, out=None, *, recover=False, first_jobs=None, schedule=None):
    began = time.time()
    selection = None
    if schedule is not None:
        bots, selection = scheduled_bots(bots, schedule, datetime.fromtimestamp(began).astimezone())
        print(json.dumps({'selected': bots, 'schedule': selection}), flush=True)
    taken = [b for b in bots if (bot_dir(runtime, b)/'processes.json').exists()]
    if taken:
        raise SystemExit(f'already registered: {taken}; run "fleet.py stop" first')
    report = {'bots': bots, 'seconds': seconds, 'began': began, 'launch_s': {}, 'errors': []}
    if selection is not None:
        report['schedule'] = selection
    watchers, tails, summaries = {}, {}, {}
    model = start_model() if bots else None
    try:
        for bot in bots:
            base = bot_dir(runtime, bot)
            job = (first_jobs or {}).get(bot)
            if (base/'first-job.pending').exists():
                reason = f'{bot} interrupted class change requires review'
                report.setdefault('first_job', {})[bot] = {'status': 'review_required', 'reason': reason}
                report['errors'].append(reason)
                continue
            if recover:
                try:
                    report.setdefault('deal_recovery', {})[bot] = recover_deals(runtime, bot)
                except (OSError, ValueError, sqlite3.Error, TypeError, AttributeError) as error:
                    reason = f'{bot} deal recovery failed: {type(error).__name__}'
                    report.setdefault('deal_recovery', {})[bot] = {'status': 'blocked', 'reason': reason}
                    report['errors'].append(reason)
                    continue
            (base/'observer/act.request').unlink(missing_ok=True)  # left by an interrupted run
            step(runtime, bot, 'prepare')
            tails[bot] = run_r1.EventTail(base/'observer/events.jsonl', time.time())
            step(runtime, bot, 'start')
            if job:
                (base/'fleet-first-job.active').write_text(job, encoding='utf-8')
            summaries[bot] = base/'fleet-summary.json'
            summaries[bot].unlink(missing_ok=True)
            with (base/'fleet-watch.log').open('w', encoding='utf-8') as log:
                watchers[bot] = subprocess.Popen(
                    BASE + ['watch', '--runtime', str(runtime), '--character', bot, '--seconds',
                            str(seconds), '--ram-min-gib', str(ram_min_gib), '--summary', str(summaries[bot])]
                    + (['--continue-job', job] if job else []),
                    cwd=ROOT, stdout=log, stderr=log)
            report['launch_s'][bot] = round(time.time() - began)
            print(json.dumps({'started': bot, 't': report['launch_s'][bot]}), flush=True)
            time.sleep(stagger)
        full = time.time()  # every bot launched
        shown, ended = 0, set()
        while len(ended) < len(watchers):
            time.sleep(POLL_S)
            now = time.time()
            for bot, w in watchers.items():
                if bot not in ended and w.poll() is not None:
                    ended.add(bot)
                    print(json.dumps({'ended': bot, 't': round(now - began),
                                      'reason': run_r1.load(summaries[bot], {}).get('stop_reason')}), flush=True)
            if now - shown >= STATUS_S:
                shown = now
                print(json.dumps({'t': round(now - began), **health({b: t.poll() for b, t in tails.items()}, now)}),
                      flush=True)
    except KeyboardInterrupt:
        report['errors'].append('interrupted')
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        report['errors'].append(f'{type(e).__name__}: {e}')
    finally:
        if bots:
            report['errors'] += stop_all(runtime, bots)
        for w in watchers.values():
            try:
                w.wait(timeout=STOP_WAIT_S)  # it writes its summary once its client is gone
            except subprocess.TimeoutExpired:
                w.kill()
        stop_model(model)
    by_bot = {b: t.poll() for b, t in tails.items()}
    each = {b: run_r1.load(p, {}) for b, p in summaries.items()}
    for bot, summary in each.items():
        if 'first_job' in summary:
            report.setdefault('first_job', {})[bot] = summary['first_job']
            if summary['stop_reason'] == 'first_job_stopped':
                report['errors'].append(f"{bot} first job stopped: {summary['first_job']['reason']}")
        elif bot in (first_jobs or {}) and (bot_dir(runtime, bot)/'first-job.pending').exists():
            report.setdefault('first_job', {})[bot] = {'status': 'review_required', 'reason': 'interrupted'}
            report['errors'].append(f'{bot} interrupted first job')
    if watchers and len(watchers) == len(bots) and not report['errors']:
        # from the last launch settled in game to the first planned end
        first_end = began + min(report['launch_s'].values()) + seconds
        report['all_in_game_share'] = together_share(by_bot, full + 30, first_end - 15)
    report['session_review'] = review_fleet(by_bot, {b: run_r1.CHARACTERS[b]['name'] for b in by_bot})
    report['alerts'] = {b: row['alerts'] for b, row in report['session_review'].items() if row['alerts']}
    report['parties'] = parties(by_bot)
    report['open_deals'] = {}
    for bot in bots:
        try:
            report['open_deals'][bot] = open_deals(runtime, bot)
        except sqlite3.Error as error:
            report['open_deals'][bot] = None
            report['errors'].append(f'{bot} unreadable deal ledger: {type(error).__name__}')
    report['bots_report'] = {b: {**{k: s.get(k) for k in ('stop_reason', 'span_s', 'kills', 'kills_per_h', 'base_exp_per_h',
                                                          'deaths', 'disconnects', 'unexpected', 'skills', 'maps_visited',
                                                          'time_share_s', 'social_stats', 'resources')},
                                 'said': sum(1 for e in by_bot[b] if e['type'] == 'act_done' and e.get('action', 'say') == 'say')}
                             for b, s in each.items()}
    report['ended'] = time.time()
    if not bots and out is None:
        print(json.dumps(report), flush=True)
        return report
    out = out or runtime/'shared'/f"fleet-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k: report.get(k) for k in ('all_in_game_share', 'parties', 'open_deals', 'alerts', 'errors')}
                     | {'stop_reasons': {b: s.get('stop_reason') for b, s in each.items()}, 'report': str(out)},
                     ensure_ascii=False), flush=True)
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=('run', 'stop', 'review'))
    ap.add_argument('--report', type=Path, help='for review only, the original fleet JSON report')
    ap.add_argument('--runtime', required=True, type=Path)
    ap.add_argument('--bots', default=','.join(run_r1.CHARACTERS), help='comma-separated characters (default: all)')
    ap.add_argument('--seconds', type=int, default=1800)
    ap.add_argument('--stagger', type=float, default=STAGGER_S, help='seconds between two logins')
    ap.add_argument('--ram-min-gib', type=float, default=0.5)
    ap.add_argument('--out', type=Path)
    ap.add_argument('--schedule', type=Path, nargs='?', const=ROOT/'config/schedules.json', metavar='PATH',
                    help='select bots at startup by local time (default file config/schedules.json). '
                         'Closing a window never interrupts the session.')
    ap.add_argument('--recover-deals', action='store_true', help='verify interrupted exchanges before login')
    ap.add_argument('--first-job', action='append', default=[], metavar='BOT=CLASS',
                    help='opt in one bot to a checked first class, e.g. sela=Swordman (repeatable)')
    args = ap.parse_args()
    if (args.recover_deals or args.first_job or args.schedule) and args.command != 'run':
        ap.error('--recover-deals, --first-job and --schedule are only used with run')
    if args.command == 'review':
        if not args.report or args.out:
            ap.error('review requires --report and writes only to stdout')
        try:
            review = recorded_review(args.runtime.resolve(), json.loads(args.report.read_text(encoding='utf-8')))
        except (OSError, ValueError, KeyError, TypeError) as error:
            ap.error(str(error))
        print(json.dumps(review, indent=1, ensure_ascii=False))
        return 0 if all(row['samples'] for row in review['coverage'].values()) else 1
    if args.report:
        ap.error('--report is only used with review')
    bots = args.bots.split(',')
    unknown = [b for b in bots if b not in run_r1.CHARACTERS]
    if unknown or len(set(bots)) < len(bots):
        ap.error(f'unknown or repeated bots: {unknown or bots}')
    first_jobs = {}
    for assignment in args.first_job:
        bot, _, job = assignment.partition('=')
        if bot not in bots or bot in first_jobs or job not in set(run_r1.JOBS.values()) - {'Novice'}:
            ap.error(f'invalid or repeated --first-job assignment: {assignment}')
        first_jobs[bot] = job
    runtime = args.runtime.resolve()
    if args.command == 'stop':
        errors = stop_all(runtime, bots)
        print(json.dumps({'errors': errors}))
        return 1 if errors else 0
    schedule = None
    if args.schedule:
        try:
            schedule = json.loads(args.schedule.read_text(encoding='utf-8'))
            if not isinstance(schedule, dict):
                raise ValueError('expected a schedule object')
        except (OSError, ValueError) as error:
            ap.error(str(error))
    try:
        report = fleet(runtime, bots, args.seconds, args.stagger, args.ram_min_gib, args.out,
                       recover=args.recover_deals, first_jobs=first_jobs, schedule=schedule)
    except ScheduleError as error:
        ap.error(str(error))
    return 1 if report['errors'] else 0


if __name__ == '__main__':
    sys.exit(main())
