"""R5 third agent (docs/R5_THREE_AGENTS.md): one NEW pre-Renewal novice, Sela, created like the server does.

Never initializes or resets a database and never updates a row: INSERT only, idempotent. The character gets
what rAthena's char server gives a new one with this client (conf/char_athena.conf start_items_pre and char.cpp
defaults: stats 1, 48 status points, HP 40/SP 11, 0 Zeny, Knife and Cotton Shirt equipped). Declared adjustment,
approved by the user on 2026-12-13: last and save point in Prontera instead of a start_point_pre training map,
because the training-grounds tutorial code was retired (lot D). No extra items, Zeny or experience.
The password is generated into runtime/r5/secrets.json and never printed.

    python scripts/create_r5_character.py --runtime <runtime>
"""
import argparse
import json
from pathlib import Path
import secrets
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import m1  # noqa: E402
from scripts.run_r1 import bind_runtime  # noqa: E402

ACCOUNT, USERID, NAME = 2000032, 'r5novice', 'Sela'
START = ('prontera', 156, 191)  # declared adjustment: walkable, near the centre (run_r1.walkable_share = 1.0)
START_ITEMS = [(1201, 1, 2), (2301, 1, 16)]  # Knife (right hand), Cotton Shirt (armor)
STATUS_POINTS, HP, SP = 48, 40, 11


def query(sql):
    """Read-only query; tab-separated rows."""
    out = subprocess.run([str(m1.DB/'mariadb.exe'), f'--defaults-file={m1.RUN/"mariadb/root.ini"}', '-N', '-B', '-e', sql],
                         capture_output=True, text=True, creationflags=m1.FLAGS)
    if out.returncode:
        raise RuntimeError(f'mariadb exited {out.returncode}: {out.stderr.strip()[:200]}')
    return [line.split('\t') for line in out.stdout.splitlines() if line]


def create(runtime):
    bind_runtime(runtime)  # vendor/ and runtime/ of the shared workspace
    secret_path = m1.RUN/'r5/secrets.json'
    if not secret_path.exists():
        m1.write(secret_path, json.dumps({'password': secrets.token_hex(10)}))
    password = json.loads(secret_path.read_text())['password']
    if query(f"SELECT 1 FROM ragnarok.`char` WHERE name='{NAME}' AND account_id<>{ACCOUNT}"):
        raise RuntimeError(f'Name {NAME} belongs to another account')
    if query(f"SELECT 1 FROM ragnarok.login WHERE userid='{USERID}' AND account_id<>{ACCOUNT}"):
        raise RuntimeError(f'User id {USERID} belongs to another account')
    items = ' UNION '.join(f'SELECT {i} nameid,{a} amount,{e} equip' for i, a, e in START_ITEMS)
    m1.sql(f"""USE ragnarok;
INSERT IGNORE INTO login(account_id,userid,user_pass,sex,email)
VALUES({ACCOUNT},'{USERID}','{password}','F','r5@localhost');
INSERT INTO `char`(account_id,char_num,name,class,base_level,job_level,zeny,status_point,str,agi,vit,`int`,dex,luk,max_hp,hp,max_sp,sp,last_map,last_x,last_y,save_map,save_x,save_y,sex)
SELECT {ACCOUNT},0,'{NAME}',0,1,1,0,{STATUS_POINTS},1,1,1,1,1,1,{HP},{HP},{SP},{SP},'{START[0]}',{START[1]},{START[2]},'{START[0]}',{START[1]},{START[2]},'F'
WHERE NOT EXISTS(SELECT 1 FROM `char` WHERE account_id={ACCOUNT});
SET @character_created = ROW_COUNT();
INSERT INTO inventory(char_id,nameid,amount,equip,identify)
SELECT c.char_id,i.nameid,i.amount,i.equip,1 FROM `char` c JOIN ({items}) i
WHERE c.account_id={ACCOUNT} AND @character_created = 1;
""")
    row = query(f"SELECT char_id,name,class,base_level,job_level,zeny,status_point,save_map FROM ragnarok.`char` "
                f"WHERE account_id={ACCOUNT}")
    if not row or row[0][1] != NAME:
        raise RuntimeError('Character was not created')
    inv = query(f"SELECT nameid,amount,equip FROM ragnarok.inventory WHERE char_id={row[0][0]} ORDER BY nameid")
    print(json.dumps({'character': dict(zip(('char_id', 'name', 'class', 'base_level', 'job_level', 'zeny',
                                             'status_point', 'save_map'), row[0])), 'inventory': inv}))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--runtime', required=True, type=Path)
    create(parser.parse_args().runtime)


if __name__ == '__main__':
    main()
