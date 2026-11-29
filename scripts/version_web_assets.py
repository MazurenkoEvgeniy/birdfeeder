#!/usr/bin/env python3
"""Update immutable asset URLs whenever their contents change."""
import hashlib,re,sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]/'web/static'
p=root/'index.html';text=p.read_text()
updated=re.sub(r'(/(app.js|style.css|trends.js|activity.js|guests.js|favicon.svg))\?v=[^"\s]+',lambda m:m[1]+'?v='+hashlib.sha256((root/m[2]).read_bytes()).hexdigest()[:16],text)
if '--check' in sys.argv:
 if text!=updated:raise SystemExit('Asset versions are stale: run python3 scripts/version_web_assets.py')
else:p.write_text(updated)
