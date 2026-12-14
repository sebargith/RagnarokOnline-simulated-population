"""R2 combat skills A/B: each bot hunts solo in legs of fixed length, alternating the arm
(skills on / --no-skills) in a crossover (first bot starts with skills, the next without, ...),
so bot and time-of-run differences do not decide the comparison. Every leg is an ordinary
run_r1 prepare/start/watch/stop; the report keeps per-leg summaries and per-arm totals.

  python scripts/r2_skills_ab.py --runtime ../runtime --bots tarin,nilo --legs 2 --leg-seconds 1200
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

PY = sys.executable
KEYS = ('stop_reason', 'span_s', 'kills', 'kills_per_h', 'base_exp', 'job_exp', 'base_exp_per_h', 'job_exp_per_h',
        'level', 'maps_visited', 'deaths', 'disconnects', 'time_share_s', 'skills', 'unexpected')


def run(cmd):
    out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
    return out.returncode, (out.stdout + out.stderr)[-600:]


def arm(bot_index, leg):
    return 'skills' if (bot_index + leg) % 2 == 0 else 'control'


def totals(legs):
    """Per bot and arm: summed time, kills, exp and skill facts, with per-hour rates."""
    out = {}
    for leg in legs:
        for bot, s in leg['bots'].items():
            if not s.get('span_s'):
                continue
            row = out.setdefault(bot, {}).setdefault(s['arm'], {'span_s': 0, 'kills': 0, 'base_exp': 0, 'job_exp': 0,
                                                                 'skill_uses': 0, 'no_sp_loops': 0, 'deaths': 0})
            row['span_s'] += s['span_s']
            for k in ('kills', 'base_exp', 'job_exp'):
                row[k] += s.get(k) or 0
            sk = s.get('skills') or {}
            row['skill_uses'] += sum((sk.get('uses') or {}).values())
            row['no_sp_loops'] += sk.get('no_sp_loops', 0)
            row['deaths'] += len(s.get('deaths') or [])
    for bot in out.values():
        for row in bot.values():
            h = row['span_s'] / 3600
            row.update({f'{k}_per_h': round(row[k] / h) for k in ('kills', 'base_exp', 'job_exp')})
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--runtime', required=True, type=Path)
    ap.add_argument('--bots', default='tarin,nilo')
    ap.add_argument('--legs', type=int, default=2)
    ap.add_argument('--leg-seconds', type=int, default=1200)
    ap.add_argument('--ram-min-gib', type=float, default=2)
    ap.add_argument('--out', type=Path)
    args = ap.parse_args()
    runtime, bots = args.runtime.resolve(), args.bots.split(',')
    base = [PY, str(ROOT/'scripts/run_r1.py')]
    out_path = args.out or runtime/'shared'/f'r2-skills-ab-{time.strftime("%Y%m%d-%H%M%S")}.json'
    report = {'bots': bots, 'legs_planned': args.legs, 'leg_seconds': args.leg_seconds, 'started': time.time(), 'legs': []}

    def save():
        report['totals'] = totals(report['legs'])
        out_path.write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')

    for leg in range(args.legs):
        entry, watchers = {'leg': leg, 'started': time.time(), 'bots': {}, 'steps': []}, {}
        report['legs'].append(entry)
        try:
            for i, bot in enumerate(bots):
                flag = [] if arm(i, leg) == 'skills' else ['--no-skills']
                (runtime/run_r1.CHARACTERS[bot]['dir']/'observer/act.request').unlink(missing_ok=True)
                for step in (['prepare', '--no-inference'] + flag, ['start', '--ram-min-gib', str(args.ram_min_gib)]):
                    code, tail = run(base + [step[0], '--runtime', str(runtime), '--character', bot] + step[1:])
                    entry['steps'].append({'bot': bot, 'step': step[0], 'code': code, 'tail': tail})
                    if code:
                        raise SystemExit(f'{bot} {step[0]} failed: {tail}')
                summary = runtime/run_r1.CHARACTERS[bot]['dir']/f'r2-ab-leg{leg}.json'
                summary.unlink(missing_ok=True)
                watchers[bot] = (subprocess.Popen(base + ['watch', '--runtime', str(runtime), '--character', bot,
                                                          '--seconds', str(args.leg_seconds), '--no-inference',
                                                          '--ram-min-gib', str(args.ram_min_gib), '--summary', str(summary)]
                                                  + flag, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
                                 summary, arm(i, leg))
            for bot, (w, _, _) in watchers.items():
                w.wait(timeout=args.leg_seconds + 900)
        finally:
            for bot in bots:
                run(base + ['stop', '--runtime', str(runtime), '--character', bot])
            for bot, (w, summary, a) in watchers.items():
                try:
                    w.wait(timeout=120)
                except subprocess.TimeoutExpired:
                    w.kill()
                s = run_r1.load(summary, {})
                entry['bots'][bot] = {'arm': a, **{k: s.get(k) for k in KEYS}}
            save()
        if any(s.get('stop_reason') not in (None, 'time_budget') for s in entry['bots'].values()):
            report['aborted'] = {b: s.get('stop_reason') for b, s in entry['bots'].items()}
            break
    report['ended'] = time.time()
    save()
    print(out_path)


if __name__ == '__main__':
    main()
