#!/usr/bin/env python3
"""Initialize a new controller database. Existing files are never overwritten."""
import argparse, json, os, sqlite3, time
from pathlib import Path

def initialize(path, schema, settings, location):
    path=Path(path)
    if path.exists():raise FileExistsError('Database already exists; use a backup/restore procedure')
    if not isinstance(location.get('latitude'),(int,float)) or not isinstance(location.get('longitude'),(int,float)):
        raise ValueError('Set feeder latitude and longitude before initialization')
    if not -90<=location['latitude']<=90 or not -180<=location['longitude']<=180:raise ValueError('Invalid coordinates')
    path.parent.mkdir(parents=True,exist_ok=True)
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
    try:
        with sqlite3.connect(path) as c:
            c.executescript(Path(schema).read_text())
            c.execute('PRAGMA journal_mode=WAL');c.execute('PRAGMA foreign_keys=ON')
            now=time.time()
            c.execute('INSERT INTO cameras(id,name,latitude,longitude,timezone,created_at,updated_at) VALUES(?,?,?,?,?,?,?)',(settings['camera_id'],'Кормушка',location['latitude'],location['longitude'],settings['timezone'],now,now))
            c.execute('INSERT INTO meta(k,v) VALUES(?,?)',('started',str(now)))
            assert c.execute('PRAGMA quick_check').fetchone()[0]=='ok'
            assert not c.execute('PRAGMA foreign_key_check').fetchall()
        return path
    except Exception:
        path.unlink(missing_ok=True)
        raise

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--path',required=True);p.add_argument('--schema',default='database/schema.sql');p.add_argument('--settings',required=True);p.add_argument('--location',required=True);a=p.parse_args()
    print('Initialized',initialize(a.path,a.schema,json.loads(Path(a.settings).read_text()),json.loads(Path(a.location).read_text())))
