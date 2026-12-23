"""Install the R1 graphical observer on the local server (config/npc/r1-observer.txt).

Creates the one-row-per-observer table ragnarok.r1_observe (who the observer follows),
stages the NPC script with the observer account from config/r1-observer.json and adds
it to npc/scripts_custom.conf. Idempotent; refuses to overwrite a different script.
The running map-server is not reloaded: restart it (scripts/m1.py stop/start) to load it.
"""
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parent
RATHENA = WORKSPACE/'vendor/rathena'
RELATIVE = 'npc/custom/r1-observer.txt'
ENTRY = ('npc: ' + RELATIVE).encode('ascii')
TABLE = """CREATE TABLE IF NOT EXISTS ragnarok.r1_observe (
  account_id INT UNSIGNED NOT NULL PRIMARY KEY,
  target VARCHAR(30) NOT NULL,
  updated TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB;"""


def config():
    return json.loads((ROOT/'config/r1-observer.json').read_text(encoding='utf-8'))


def render(account_id, character='Visitor'):
    text = (ROOT/'config/npc/r1-observer.txt').read_text(encoding='utf-8')
    return text.replace('__OBSERVER_ACCOUNT__', str(int(account_id))).replace('__OBSERVER_CHARACTER__', character).encode('utf-8')


def sql(statement, workspace=WORKSPACE):
    """Run SQL with the local root client file (its values are never read here)."""
    return subprocess.run([str(workspace/'vendor/mariadb/bin/mariadb.exe'),
                           f'--defaults-file={workspace/"runtime/mariadb/root.ini"}', '-N', '-e', statement],
                          capture_output=True, text=True, timeout=20, check=True).stdout


def stage(root, content):
    target = root/RELATIVE
    conf = root/'npc/scripts_custom.conf'
    original = conf.read_bytes()
    normalize = lambda data: data.replace(b'\r\n', b'\n')
    if target.exists() and normalize(target.read_bytes()) != normalize(content):
        raise RuntimeError('Refusing to overwrite a different observer script')
    if not target.exists():
        with target.open('xb') as handle:
            handle.write(content)
    if not any(line.strip() == ENTRY for line in original.splitlines()):
        newline = b'\r\n' if b'\r\n' in original else b'\n'
        with conf.open('ab') as handle:
            if original and not original.endswith((b'\n', b'\r')):
                handle.write(newline)
            handle.write(ENTRY + newline)


if __name__ == '__main__':
    c = config()
    sql(TABLE)
    stage(RATHENA, render(c['account_id'], c['character']))
    print('Observer table ready and NPC staged; restart the map-server to load it.')
