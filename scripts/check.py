#!/usr/bin/env python3
import ast, os, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
for p in ROOT.rglob('*.py'):
    if '.git' not in p.parts:ast.parse(p.read_text(),filename=str(p))
env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'}
for args,cwd in [(['scripts/check_secrets.py'],ROOT),(['-m','unittest','discover','-s','tests','-v'],ROOT),(['-m','unittest','-v','test_site.py'],ROOT/'web')]:
    subprocess.run([sys.executable,*args],cwd=cwd,env=env,check=True)
print('All Python, database and website checks passed')
