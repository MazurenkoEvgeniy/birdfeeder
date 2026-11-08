#!/usr/bin/env python3
"""Upgrade v2 -> v3; create an exclusive online backup first."""
import argparse, sqlite3, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'controller/scripts'))
from feeder_temperature import migrate
from backup_db import backup

def upgrade(source,destination):
    with sqlite3.connect(source) as c:
        if c.execute('PRAGMA user_version').fetchone()[0]==3:return
    backup(source,destination)
    with sqlite3.connect(source,timeout=30) as c:
        c.execute('PRAGMA foreign_keys=ON');migrate(c)
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--db',required=True);p.add_argument('--backup',required=True);a=p.parse_args()
    if not Path(a.db).is_file():raise SystemExit('Existing database required')
    upgrade(a.db,a.backup)
