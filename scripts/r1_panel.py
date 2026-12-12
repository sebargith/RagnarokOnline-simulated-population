"""R1 live panel: a local web page that follows one character's observer events.

Read-only and light: it serves one HTML page on 127.0.0.1 and hands the browser
only the new lines of runtime/<character>/observer/events.jsonl (by byte offset).
No GPU, no game connection, no model; the client and the supervisor are untouched.

  python scripts/r1_panel.py --runtime "D:/Ragnarok Agents/runtime" --character nilo
  then open http://127.0.0.1:8790/

--window opens it as its own Windows window (Microsoft Edge in app mode, no browser
bars, its own profile under runtime/r1-panel/) on a free port. The page polls every
few seconds; the server stops once the window has been closed (no request for
IDLE_STOP_S), since Edge hands the window to another of its processes. tools/r1-panel.cmd starts it without a console.
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import threading
import time
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
DIRS = {'tarin': 'r1', 'nilo': 'r1-nilo'}  # scripts/run_r1.py CHARACTERS
FIRST_BYTES = 3 * 2**20  # first load: at most the tail of the file
CHUNK_BYTES = 2**20      # each poll: at most this much new text
IDLE_STOP_S, FIRST_REQUEST_S = 90, 90  # --window: stop after the window is gone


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
            events.append(json.loads(line.decode('utf-8', errors='replace')))
        except ValueError:
            continue
    return offset + len(data), events


def handler(base, page, labels, seen=None):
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
            if url.path == '/':
                self.send(page, 'text/html')
            elif url.path == '/events':
                offset = int(parse_qs(url.query).get('offset', ['-1'])[0])
                nxt, events = read_from(base/'observer/events.jsonl', offset)
                self.send(json.dumps({'offset': nxt, 'events': events}))
            elif url.path == '/state':
                field = base/'field.json'
                decision = json.loads(field.read_text(encoding='utf-8')) if field.exists() else {}
                self.send(json.dumps({'client_registered': (base/'processes.json').exists(),
                                      'field': {k: decision.get(k) for k in ('field_id', 'decision', 'reason',
                                                                             'served_by', 't', 'trigger')}}))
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


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--runtime', required=True, type=Path)
    parser.add_argument('--character', default='nilo', choices=sorted(DIRS))
    parser.add_argument('--port', type=int, default=8790)
    parser.add_argument('--window', action='store_true', help='open as its own window; port 0 = any free port')
    args = parser.parse_args()
    base = args.runtime.resolve()/DIRS[args.character]
    page = (ROOT/'tools/r1_panel.html').read_text(encoding='utf-8').replace('__CHARACTER__', args.character.title())
    port, seen = (0, [None]) if args.window else (args.port, None)
    server = ThreadingHTTPServer(('127.0.0.1', port), handler(base, page, names(), seen))
    url = f'http://127.0.0.1:{server.server_address[1]}/'
    if args.window:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        opened = time.time()
        window(url, args.runtime.resolve()/'r1-panel/edge-profile', args.character.title())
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
