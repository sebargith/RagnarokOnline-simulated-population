"""R1 live panel: a local web page that follows the characters' observer events.

Read-only and light: it serves the pages on 127.0.0.1 and hands the browser only
the new lines of runtime/<character>/observer/events.jsonl (by byte offset).
No GPU, no game connection, no model; the client and the supervisor are untouched.

Every character in DIRS can be picked in the window (?bot=); /bots lists them with
their status and session numbers, /stats gives one character's session statistics
(scripts/run_r1.py summarize + agent/progress.py report over its events), and the
"game view" (/view) draws the current map from OpenKore's field files with the
character, its route, monsters, players, NPCs and portals from bridge/r1/r1_live.pl.
That plugin only writes runtime/<character>/observer/live.json while the view keeps
touching live.want, so a closed view costs the client nothing.

  python scripts/r1_panel.py --runtime "D:/Ragnarok Agents/runtime" --character nilo
  then open http://127.0.0.1:8790/

--window opens it as its own Windows window (Microsoft Edge in app mode, no browser
bars, its own profile under runtime/r1-panel/) on a free port. The page polls every
few seconds; the server stops once the window has been closed (no request for
IDLE_STOP_S), since Edge hands the window to another of its processes. tools/r1-panel.cmd starts it without a console.
"""
import argparse
import base64
import gzip
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # run as a script: make scripts.* and agent.* importable
    sys.path.insert(0, str(ROOT))
from agent import observed, session_review  # noqa: E402  (after the sys.path line above)
DIRS = {'tarin': 'r1', 'nilo': 'r1-nilo', 'sela': 'r1-sela', 'lia': 'r1-lia', 'bram': 'r1-bram'}  # scripts/run_r1.py CHARACTERS
NAMES = {'tarin': 'Tarin', 'nilo': 'Nilo', 'sela': 'Sela', 'lia': 'Lia', 'bram': 'Bram'}    # character names (CHARACTERS[...]['name'])
FIRST_BYTES = 3 * 2**20  # first load: at most the tail of the file
CHUNK_BYTES = 2**20      # each poll: at most this much new text
IDLE_STOP_S, FIRST_REQUEST_S = 90, 90  # --window: stop after the window is gone
FIELDS = ROOT.parent/'vendor/openkore/fields'  # OpenKore .fld2(.gz): uint16 width, height, then one byte per cell
SESSION_GAP_S = 120  # a new session starts at an in_game event after this long without events
STATS_EVERY_S = 10   # /stats recomputes a character at most this often


def names():
    """Item and monster names from the pinned tables, for display only."""
    out = {'items': {}, 'monsters': {}}
    for table in ('p5-equipment.json', 'p5-loot.json'):
        path = ROOT/'config'/table
        if path.exists():
            for iid, item in json.loads(path.read_text(encoding='utf-8')).get('items', {}).items():
                out['items'][iid] = item['name']
    path = ROOT/'config/p5-monsters.json'
    if path.exists():
        for mid, mob in json.loads(path.read_text(encoding='utf-8')).get('monsters', {}).items():
            out['monsters'][mid] = mob['name']
    out['items'].update({'512': 'Apple', '507': 'Red Herb', '601': 'Fly Wing', '602': 'Butterfly Wing'})
    return out


def visible_event(event):
    """Private events never reach the browser, even in legacy logs with unredacted text.

    Failed messages may omit their channel and still name the peer in the action ID.
    """
    if not isinstance(event, dict):
        return False
    if ('channel' in event or 'text' in event or event.get('type') in ('chat', 'favor')
            or event.get('action') in ('say', 'favor')
            or (event.get('type') in ('act_done', 'act_failed') and not event.get('action'))):
        return event.get('channel') in ('public', 'party')
    return True


def read_from(path, offset):
    """(next offset, events) after offset; only complete lines. offset < 0: start near the end."""
    if not path.exists():
        return 0, []
    size = path.stat().st_size
    first = offset < 0 or offset > size  # first load, or the file was rotated
    if first:
        offset = max(0, size - FIRST_BYTES)
    skip_partial = first and offset > 0
    with path.open('rb') as f:
        f.seek(offset)
        data = f.read(FIRST_BYTES if first else CHUNK_BYTES)
    end = data.rfind(b'\n')
    if end < 0:
        return offset, []
    data = data[:end + 1]
    lines = data.split(b'\n')
    if skip_partial:
        lines = lines[1:]
    events = []
    for line in lines:
        try:
            event = json.loads(line.decode('utf-8', errors='replace'))
            if visible_event(event):
                events.append(event)
        except ValueError:
            continue
    return offset + len(data), events


@lru_cache(maxsize=8)
def field(name):
    """{'w', 'h', 'cells': base64 bytes, row 0 = south} for a map, or None without a field file."""
    if not name or any(c in name for c in '/\\.:'):
        return None
    for path in (FIELDS/f'{name}.fld2.gz', FIELDS/f'{name}.fld2'):
        if path.exists():
            raw = path.read_bytes()
            raw = gzip.decompress(raw) if path.suffix == '.gz' else raw
            w, h = int.from_bytes(raw[0:2], 'little'), int.from_bytes(raw[2:4], 'little')
            cells = raw[4:4 + w * h]
            if len(cells) == w * h:
                return {'map': name, 'w': w, 'h': h, 'cells': base64.b64encode(cells).decode('ascii')}
    return None


def new_session(previous, event):
    return event.get('type') == 'in_game' and event['t'] - previous['t'] > SESSION_GAP_S


def session(events):
    """Events of the latest session: from the last in_game that follows a gap (a new client start)."""
    start = 0
    for i, e in enumerate(events):
        if i and new_session(events[i - 1], e):
            start = i
    return events[start:]


def session_events(path, start):
    """Keep only the last two sessions. Next refresh starts at the current session's byte offset."""
    previous, current = [], []
    if not path.exists():
        return 0, previous, current
    with path.open('rb') as f:
        f.seek(start)
        offset = start
        for line in f:
            at = offset
            offset += len(line)
            if not line.endswith(b'\n'):
                break
            try:
                event = json.loads(line.decode('utf-8', errors='replace'))
            except ValueError:
                continue
            if not isinstance(event, dict) or 'type' not in event or 't' not in event:
                continue
            if current and new_session(current[-1], event):
                previous, current, start = current, [], at
            current.append(event)
    return start, previous, current


def comparison(events):
    """Summarize a finished session once, without retaining its events or using today's field."""
    from scripts import run_r1
    samples = [e for e in events if e['type'] == 'sample' and e.get('connected')]
    if not samples:
        return None
    span = samples[-1]['t'] - samples[0]['t']
    levels = [e['level'] for e in samples if e.get('level')]
    kills = sum(e['type'] == 'kill' for e in events)
    xp = run_r1.exp_gained(levels)['base']
    return {'start': samples[0]['t'], 'span_s': round(span), 'kills_per_h': kills * 3600 / span if span > 0 else None,
            'base_exp_per_h': xp * 3600 / span if span > 0 and levels else None,
            'deaths': sum(e['type'] == 'died' for e in events)}


class Stats:
    """Session statistics per character, recomputed only when its events changed."""
    def __init__(self):
        self.cache = {}
        self.locks = {bot: threading.Lock() for bot in DIRS}

    def get(self, bot, base):
        path = base/'observer/events.jsonl'
        with self.locks[bot]:  # /bots and /stats can ask for the same character at once
            try:
                stat = path.stat()
            except FileNotFoundError:
                self.cache.pop(bot, None)
                return {'session': None}
            key = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
            hit = self.cache.get(bot)
            start, baseline = 0, None
            if hit:
                old, updated, cursor, out = hit
                if old == key:
                    return out
                if old[0] == key[0] and old[1] < key[1]:  # append, not rotation or truncation
                    if time.monotonic() - updated < STATS_EVERY_S:
                        return out
                    start, baseline = cursor, out.get('previous')
            start, previous, events = session_events(path, start)
            out = compute_stats(events, base)
            out['previous'] = comparison(previous) if previous else baseline
            self.cache[bot] = (key, time.monotonic(), start, out)
            return out


def route(events, hunt, supply_ai, max_gap=15):
    """Map stays of the session in order: map, entry time, seconds, kills and the activity that
    filled most of the stay (same classes as run_r1.summarize's time share)."""
    out = []
    samples = [e for e in events if e.get('type') == 'sample' and e.get('connected')]
    for a, b in zip(samples, samples[1:] + [None]):
        if not out or out[-1]['map'] != a['map']:
            out.append({'map': a['map'], 't': a['t'], 's': 0.0, 'kills': 0, 'share': {}})
        if b is not None:
            dt = min(b['t'] - a['t'], max_gap)
            state = ('dead' if a.get('dead') else 'supply' if supply_ai & set(a.get('ai', [])) else
                     ('rest' if a.get('sitting') else 'hunt') if a['map'] in hunt else 'travel')
            out[-1]['s'] += dt
            out[-1]['share'][state] = out[-1]['share'].get(state, 0) + dt
    stays = iter(out)
    stay, nxt = next(stays, None), None
    if stay:
        nxt = next(stays, None)
        for e in events:
            if e.get('type') != 'kill':
                continue
            while nxt and e['t'] >= nxt['t']:
                stay, nxt = nxt, next(stays, None)
            if e['t'] >= stay['t']:
                stay['kills'] += 1
    for r in out:
        share = r.pop('share')
        r['s'] = round(r['s'])
        r['activity'] = max(share, key=share.get) if share else 'travel'
    return out


def compute_stats(events, base):
    from scripts import run_r1
    from agent import progress
    samples = [e for e in events if e.get('type') == 'sample' and e.get('connected')]
    if not samples:
        return {'session': None}
    lock = read_record(base/'field.json').get('field_id')
    summary = run_r1.summarize(events, lock or samples[-1]['map'])
    review = session_review.review_session(events, hunt_field=lock)
    stalls = review['stationary']
    longest = max(stalls, key=lambda span: span['seconds'], default={})
    hunt = {lock or samples[-1]['map']} | {e['lockMap'] for e in events if e.get('type') == 'reloaded' and e.get('ok')
                                           and e.get('lockMap') and e['lockMap'] not in run_r1.build_r1_profile.SUPPLY_MAPS}
    report = progress.report(events, tables()['equipment'], tables()['loot'], hunt)
    first, last = samples[0], samples[-1]
    return {'session': {
        'start': first['t'], 'last': last['t'], 'span_s': summary['span_s'],
        'kills': summary['kills'], 'kills_per_h': summary['kills_per_h'],
        'base_exp': summary['base_exp'], 'job_exp': summary['job_exp'],
        'base_exp_per_h': summary['base_exp_per_h'], 'job_exp_per_h': summary['job_exp_per_h'],
        'deaths': len(summary['deaths']), 'teleports': summary['teleports'], 'flees': len(summary['flees']),
        'zeny': {'start': first.get('zeny'), 'end': last.get('zeny')},
        'level': summary['level'], 'time_share_s': summary['time_share_s'], 'maps': summary['maps_visited'],
        'unexpected': len(summary['unexpected']) if 'unexpected' in summary else None},
        'review': {'alerts': review['alerts'], 'follow_samples': review['follow_samples'],
                   'follow_signals': review['follow_signals'],
                   'speech': {k: review['speech'][k] for k in ('public_and_party', 'exact_repeats', 'repeated_greetings')},
                   'stops': len(stalls), 'longest': {k: longest.get(k) for k in ('map', 'start', 'seconds')},
                   # Match the observer's "healed" event for incoming heals and buffs.
                   'support_sent': sum(sum(players.values()) for skill, players in summary['skills']['party_uses'].items()
                                       if skill in ('28', '29', '34')),
                   'support_received': sum(e['type'] == 'healed' for e in events)},
        'by_monster': [{k: r.get(k) for k in ('name', 'name_id', 'kills', 'ttk_s_median', 'hits_per_kill',
                                              'miss_rate', 'dmg_taken_per_kill')}
                       for r in merge_monsters(report.get('by_monster', []))][:8],
        'route': route(events, hunt, run_r1.SUPPLY_AI)[-40:],
        'by_field': report.get('by_field', {}),
        'wealth': report.get('wealth'), 'power': {k: report['power'][k] for k in ('start', 'end')}
        if report.get('power') else None}


def merge_monsters(rows):
    """progress.report splits a monster by gear set; the panel shows one row per monster."""
    out = {}
    for r in rows:
        m = out.setdefault(r['name_id'], {'name': r['name'], 'name_id': r['name_id'], 'kills': 0, '_w': []})
        m['kills'] += r['kills']
        m['_w'].append(r)
    merged = []
    for m in out.values():
        def avg(key):
            vals = [(r[key], r['measured']) for r in m['_w'] if r.get(key) is not None and r.get('measured')]
            n = sum(w for _, w in vals)
            return round(sum(v * w for v, w in vals) / n, 2) if n else None
        merged.append({'name': m['name'], 'name_id': m['name_id'], 'kills': m['kills'],
                       'ttk_s_median': avg('ttk_s_median'), 'hits_per_kill': avg('hits_per_kill'),
                       'miss_rate': avg('miss_rate'), 'dmg_taken_per_kill': avg('dmg_taken_per_kill')})
    return sorted(merged, key=lambda r: -r['kills'])


@lru_cache(maxsize=1)
def tables():
    from scripts import build_r1_profile
    return {'equipment': build_r1_profile.build_policy.load_equipment(),
            'loot': json.loads((ROOT/'config/p5-loot.json').read_text(encoding='utf-8'))['items']}


def last_sample(path, tail=256 * 1024):
    """Latest sample in this connection and newest event time, reading only the tail."""
    if not path.exists():
        return None, None
    size = path.stat().st_size
    with path.open('rb') as f:
        f.seek(max(0, size - tail))
        lines = f.read().split(b'\n')
    newest = None
    for line in reversed(lines):
        try:
            e = json.loads(line.decode('utf-8', errors='replace'))
        except ValueError:
            continue
        if not visible_event(e):
            continue
        newest = newest or e.get('t')
        if e.get('type') in ('disconnected', 'in_game'):
            break
        if e.get('type') == 'sample':
            return (e if e.get('connected') else None), newest
    return None, newest


def bots(runtime, stats):
    out = []
    for bot, d in sorted(DIRS.items()):
        base = runtime/d
        s, newest = last_sample(base/'observer/events.jsonl')
        try:
            report = stats.get(bot, base)
        except Exception:  # statistics are optional for the list
            report = {}
        sess = report.get('session')
        out.append({'bot': bot, 'name': bot.title(), 'registered': (base/'processes.json').exists(),
                    'sample_t': s and s.get('t'), 'party_near': s and s.get('party_near'),
                    'alerts': report.get('review', {}).get('alerts'),
                    'last_t': newest, 'map': s and s.get('map'), 'x': s and s.get('x'), 'y': s and s.get('y'),
                    'level': s and s.get('level'), 'job_id': s and s.get('job_id'),
                    'hp': s and s.get('hp'), 'hp_max': s and s.get('hp_max'), 'dead': s and s.get('dead'),
                    'session': sess and {k: sess[k] for k in ('span_s', 'kills', 'kills_per_h', 'base_exp_per_h',
                                                              'job_exp_per_h', 'deaths')}})
    return out


def read_record(path):
    try:
        record = json.loads(path.read_text(encoding='utf-8'))
        return record if isinstance(record, dict) else {}
    except (OSError, ValueError):
        return {}


def panel_state(base):
    """Project only the chosen field, goal and local decision. No memories or planner context."""
    field = read_record(base/'field.json')
    life = read_record(base/'life.json')

    def select(record, keys):
        if not isinstance(record, dict):
            return {}
        return {k: record[k] for k in keys if k in record and isinstance(record[k], (str, int, float))}

    return {'client_registered': (base/'processes.json').exists(),
            'field': select(field, ('field_id', 'decision', 'reason', 'served_by', 't', 'trigger', 'previous')),
            'goal': select(life.get('goal'), ('kind', 'n', 'item', 'price', 'reserve')),
            'activity': select(life.get('activity'), ('kind', 'reason'))}


def live(base):
    """Ask r1_live for frames (touch live.want) and return the newest one, if any."""
    observer = base/'observer'
    if not observer.is_dir():
        return {}
    want = observer/'live.want'
    try:
        want.touch()
    except OSError:
        pass
    path = observer/'live.json'
    for _ in range(3):  # the plugin replaces the file atomically; a race only costs a retry
        try:
            frame = json.loads(path.read_bytes().decode('utf-8', errors='replace'))
            frame['age_s'] = round(time.time() - frame.get('t', 0), 2)
            return frame
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            time.sleep(0.02)
    return {}


class RealGame:
    """The graphical observer (config/r1-observer.json, config/npc/r1-observer.txt): which bot the
    observer account follows, and the user's game client. The user logs in; nothing here does."""
    def __init__(self, runtime, sql=None, running=None, launch=None):
        self.runtime = runtime
        self.config = json.loads((ROOT/'config/r1-observer.json').read_text(encoding='utf-8'))
        if sql is None:
            from scripts.install_observer import sql
        self.sql = sql
        self.running = running or self._running
        self.launch = launch or self._launch

    def _running(self):
        out = subprocess.run(['tasklist', '/FI', f'IMAGENAME eq {self.config["client_exe"]}', '/NH'],
                             capture_output=True, text=True, timeout=10).stdout
        return self.config['client_exe'].lower() in out.lower()

    def client(self):
        """The user's auto-login launcher when it exists (its contents are never read), else the plain one."""
        auto = self.runtime/self.config.get('client_autologin', '')
        return auto if 'client_autologin' in self.config and auto.is_file() else self.runtime/self.config['client']

    def _launch(self):
        cmd = self.client()
        subprocess.Popen(['cmd', '/c', str(cmd)], cwd=str(cmd.parent),
                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

    def target(self):
        rows = self.sql(f'SELECT target FROM ragnarok.r1_observe WHERE account_id = {int(self.config["account_id"])}')
        return rows.strip() or None

    def follow(self, name):
        if name not in {b.title() for b in DIRS}:  # only known bot names reach SQL
            raise ValueError('unknown bot')
        self.sql(f"REPLACE INTO ragnarok.r1_observe (account_id, target) VALUES "
                 f"({int(self.config['account_id'])}, '{name}')")

    def account(self):
        """The observer's login, read on demand from the user's account file and only for the user's
        panel: Username/Password/Character lines; nothing else of the file is returned."""
        text = (self.runtime/self.config['account_file']).read_text(encoding='utf-8')
        out = {}
        for line in text.splitlines():
            key, sep, value = line.partition(':')
            if sep and key.strip() in ('Username', 'Password', 'Character'):
                out[key.strip().lower()] = value.strip()
        return out

    def status(self, bot=None, launch=False):
        out = {'observer': self.config['character']}
        try:
            if bot:
                self.follow(bot.title())
            out['target'] = self.target()
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            out['error'] = f'{type(error).__name__}: {error}'.splitlines()[0][:200]
        out['client_running'] = self.running()
        out['autologin'] = self.client().name != Path(self.config['client']).name
        if launch and not out['client_running'] and 'error' not in out:
            self.launch()
            out['launched'] = True
        return out


def gate_status():
    """Shared inference quota (inference/shared_gate.py) as the bots see it; read-only."""
    try:
        from inference.roles import RUNTIME, shared_gate
        doc = json.loads((ROOT/'config/model-roles.json').read_text(encoding='utf-8'))
        spec = doc.get('shared_gate')
        if spec and not (RUNTIME/spec['path']).exists():  # never create the bots' gate from the panel
            return {'cloud_tokens_today': 0, 'cloud_daily_tokens': spec['cloud_daily_tokens'], 'cloud_cooldown_s': 0}
        gate = shared_gate(doc)
        return gate.status() if gate else {'error': 'shared gate disabled'}
    except Exception as error:  # the panel must keep working whatever the gate state
        return {'error': f'{type(error).__name__}: {error}'.splitlines()[0][:200]}


def handler(runtime, pages, labels, first_bot, seen=None, game=None):
    stats = Stats()
    class Panel(BaseHTTPRequestHandler):
        def send(self, body, kind='application/json'):
            raw = body.encode('utf-8') if isinstance(body, str) else body
            self.send_response(200)
            self.send_header('Content-Type', kind + '; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if seen is not None:
                seen[0] = time.time()
            url = urlparse(self.path)
            query = parse_qs(url.query)
            bot = query.get('bot', [first_bot])[0]
            if bot not in DIRS:
                return self.send_error(404)
            base = runtime/DIRS[bot]
            if url.path in pages:
                self.send(pages[url.path], 'text/html')
            elif url.path == '/bots':
                self.send(json.dumps({'first': first_bot, 'bots': bots(runtime, stats)}))
            elif url.path == '/stats':
                self.send(json.dumps(stats.get(bot, base)))
            elif url.path == '/gate':
                self.send(json.dumps(gate_status()))
            elif url.path == '/account':
                # Only the panel page itself: same host, no cross-site request (DNS rebinding, other tabs).
                host = self.headers.get('Host', '')
                if (not game or host.split(':')[0] not in ('127.0.0.1', 'localhost')
                        or self.headers.get('Sec-Fetch-Site', 'same-origin') != 'same-origin'):
                    return self.send_error(403)
                try:
                    self.send(json.dumps(game.account()))
                except OSError:
                    self.send(json.dumps({'error': 'account file not found'}))
            elif url.path == '/game':
                follow = query.get('follow', ['0'])[0] == '1'
                if follow:
                    observed.mark(runtime, NAMES[bot])
                self.send(json.dumps(game.status(bot if follow else None, query.get('launch', ['0'])[0] == '1')
                                     if game else {'error': 'observer unavailable'}))
            elif url.path == '/live':
                self.send(json.dumps(live(base)))
            elif url.path == '/field':
                data = field(query.get('map', [''])[0])
                self.send(json.dumps(data)) if data else self.send_error(404)
            elif url.path == '/events':
                if query.get('watching', ['0'])[0] == '1':  # the page is visible: the user reads this bot's chat
                    observed.mark(runtime, NAMES[bot])
                offset = int(query.get('offset', ['-1'])[0])
                nxt, events = read_from(base/'observer/events.jsonl', offset)
                self.send(json.dumps({'offset': nxt, 'events': events}))
            elif url.path == '/state':
                self.send(json.dumps(panel_state(base)))
            elif url.path == '/names':
                self.send(json.dumps(labels))
            else:
                self.send_error(404)

        def log_message(self, *args):
            pass
    return Panel


EDGE = [Path(os.environ.get(v, '')) / 'Microsoft/Edge/Application/msedge.exe'
        for v in ('ProgramFiles(x86)', 'ProgramFiles', 'LocalAppData')]


def window(url, profile, title):
    """Edge app window with its own profile (no browser bars or tabs)."""
    edge = next((p for p in EDGE if p.is_file()), None)
    if not edge:
        raise SystemExit('Microsoft Edge not found; open the URL in any browser instead: ' + url)
    profile.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen([str(edge), f'--app={url}', f'--user-data-dir={profile}', '--window-size=1200,820',
                             '--no-first-run', '--no-default-browser-check', '--disable-sync',
                             '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
                             f'--class=R1Panel{title}'])


def close_previous(profile):
    """One panel at a time: stop earlier panel servers and the Edge app windows of this panel's own
    profile (nothing else of Edge), so reopening replaces the window instead of adding one."""
    if os.name != 'nt':
        return
    me = os.getpid()
    script = (
        "$p = '%s'; $me = %d;"
        "Get-CimInstance Win32_Process | Where-Object {"
        " ($_.Name -eq 'msedge.exe' -and $_.CommandLine -like ('*--user-data-dir=' + $p + '*')) -or"
        " ($_.Name -in 'python.exe','pythonw.exe' -and $_.CommandLine -like '*r1_panel.py*' -and $_.ProcessId -ne $me"
        "  -and $_.ProcessId -ne (Get-CimInstance Win32_Process -Filter \"ProcessId=$me\").ParentProcessId)"
        "} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    ) % (str(profile).replace("'", "''"), me)
    subprocess.run(['powershell', '-NoProfile', '-Command', script], capture_output=True, timeout=30,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--runtime', required=True, type=Path)
    parser.add_argument('--character', default='nilo', choices=sorted(DIRS))
    parser.add_argument('--port', type=int, default=8790)
    parser.add_argument('--window', action='store_true', help='open as its own window; port 0 = any free port')
    args = parser.parse_args()
    runtime = args.runtime.resolve()
    pages = {'/': (ROOT/'tools/r1_panel.html').read_text(encoding='utf-8'),
             '/view': (ROOT/'tools/r1_view.html').read_text(encoding='utf-8')}
    port, seen = (0, [None]) if args.window else (args.port, None)
    profile = runtime/'r1-panel/edge-profile'
    if args.window:
        close_previous(profile)
    try:
        game = RealGame(runtime)
    except (OSError, ValueError):
        game = None
    server = ThreadingHTTPServer(('127.0.0.1', port), handler(runtime, pages, names(), args.character, seen, game))
    url = f'http://127.0.0.1:{server.server_address[1]}/'
    if args.window:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        opened = time.time()
        window(url, profile, args.character.title())
        while (time.time() - seen[0] < IDLE_STOP_S) if seen[0] else (time.time() - opened < FIRST_REQUEST_S):
            time.sleep(2)
        server.shutdown()
        return
    print(f'R1 panel for {args.character.title()}: {url}  (Ctrl+C to stop)')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
