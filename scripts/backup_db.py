#!/usr/bin/env python3
"""Online SQLite backup with exclusive destination and integrity verification."""
import argparse, os, sqlite3
from pathlib import Path
from urllib.parse import quote

def backup(source,destination):
    src=Path(source).resolve();dst=Path(destination).resolve()
    if not src.is_file():raise FileNotFoundError(src)
    dst.parent.mkdir(parents=True,exist_ok=True)
    fd=os.open(dst,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
    a=sqlite3.connect('file:'+quote(str(src),safe='/')+'?mode=ro',uri=True,timeout=30)
    try:
        b=sqlite3.connect(dst)
        try:
            a.backup(b)
            if b.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('Backup integrity check failed')
        finally:b.close()
    except Exception:
        dst.unlink(missing_ok=True);raise
    finally:a.close()
    return dst

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('source');p.add_argument('destination');a=p.parse_args();print('Backup verified:',backup(a.source,a.destination))
