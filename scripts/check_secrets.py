#!/usr/bin/env python3
"""Conservative pre-publication checks. No matched secret values in output."""
import re
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
PATTERNS={
 'telegram-token':re.compile(r'\b\d{8,12}:[A-Za-z0-9_-]{25,}\b'),
 'github-token':re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})'),
 'private-key':re.compile(r'-----BEGIN (?:OPENSSH |RSA |EC )?PRIVATE KEY-----'),
 'literal-url-credentials':re.compile(r'(?:rtsp|socks5h?)://[^\s{}\'"/]+:[^\s{}\'"/@]+@'),
}

def check():
    errors=[]
    for p in ROOT.rglob('*'):
        rel=p.relative_to(ROOT)
        if '.git' in rel.parts or '__pycache__' in rel.parts or not p.is_file():continue
        if p.suffix in {'.sqlite3','.db','.mp4','.jpg','.pem','.key'}:errors.append((str(rel),'forbidden-runtime-file'));continue
        try:text=p.read_text()
        except UnicodeDecodeError:errors.append((str(rel),'unreviewed-binary'));continue
        for label,pattern in PATTERNS.items():
            if pattern.search(text):errors.append((str(rel),label))
    if errors:
        for path,label in errors:print(path+': '+label)
        raise SystemExit('Secret scan failed; values withheld')
    print('Secret scan passed')

if __name__=='__main__':check()
