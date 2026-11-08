"""Private, bounded inference queue. All HTTP callers must authenticate first."""
import base64,hashlib,math,json,os,re,sqlite3,time
from pathlib import Path
ROOT=Path(os.environ.get('BIRDFEEDER_AI_ROOT','/var/lib/birdfeeder/ai'))
IDENT=re.compile(r'^[a-zA-Z0-9_-]{1,100}$')
def connect():
 ROOT.mkdir(parents=True,exist_ok=True,mode=0o700)
 c=sqlite3.connect(ROOT/'queue.sqlite3',timeout=15);c.row_factory=sqlite3.Row;c.execute('PRAGMA journal_mode=WAL');c.execute('PRAGMA busy_timeout=15000')
 c.execute('CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,manifest TEXT NOT NULL,state TEXT NOT NULL,created REAL NOT NULL,updated REAL NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,result TEXT,acknowledged REAL)')
 return c

def enqueue(p):
 ident=p.get('id');frames=p.get('frames');visits=p.get('visits')
 if not isinstance(ident,str) or not IDENT.fullmatch(ident) or not isinstance(frames,list) or not 1<=len(frames)<=5 or not isinstance(visits,list) or not 1<=len(visits)<=100:raise ValueError('job')
 if not isinstance(p.get('clip_id'),str) or not IDENT.fullmatch(p['clip_id']):raise ValueError('clip')
 clean_visits=[]
 for v in visits:
  if not isinstance(v.get('id'),str) or not IDENT.fullmatch(v['id']):raise ValueError('visit')
  start=float(v['start']);end=float(v['end']) if v.get('end') is not None else None
  if not math.isfinite(start) or not 0<start<4102444800 or (end is not None and (not math.isfinite(end) or end<start)):raise ValueError('visit time')
  clean_visits.append({'id':v['id'],'start':start,'end':end,'legacy':bool(v.get('legacy'))})
 raw_frames=[]
 for f in frames:
  raw=base64.b64decode(f['jpeg'],validate=True)
  if not raw.startswith(b'\xff\xd8') or len(raw)>500000:raise ValueError('image')
  at=float(f['at'])
  if not math.isfinite(at) or not 0<at<4102444800:raise ValueError('time')
  raw_frames.append((at,raw))
 with connect() as c:
  c.execute('BEGIN IMMEDIATE')
  old=c.execute('SELECT state FROM jobs WHERE id=?',(ident,)).fetchone()
  if old:return {'id':ident,'state':old['state']}
  if c.execute("SELECT count(*) FROM jobs WHERE state IN ('pending','running')").fetchone()[0]>=200:raise OverflowError('queue full')
  folder=ROOT/'frames'/ident;folder.mkdir(parents=True,exist_ok=True,mode=0o700);clean_frames=[]
  for i,(at,raw) in enumerate(raw_frames):
   path=folder/f'{i}.jpg';path.write_bytes(raw);os.chmod(path,0o600);clean_frames.append({'at':at,'file':str(path),'sha256':hashlib.sha256(raw).hexdigest()})
  manifest={'id':ident,'clip_id':p['clip_id'],'visits':clean_visits,'frames':clean_frames,'daylight':p.get('daylight') is True}
  now=time.time();c.execute('INSERT INTO jobs(id,manifest,state,created,updated) VALUES(?,?,?,?,?)',(ident,json.dumps(manifest),'pending',now,now))
 return {'id':ident,'state':'pending'}

def results():
 with connect() as c:rows=c.execute("SELECT id,result FROM jobs WHERE state='done' AND acknowledged IS NULL ORDER BY created LIMIT 10").fetchall()
 return {'results':[{'id':r['id'],'result':json.loads(r['result'])} for r in rows]}
def acknowledge(ids):
 if not isinstance(ids,list) or len(ids)>10 or any(not isinstance(i,str) or not IDENT.fullmatch(i) for i in ids):raise ValueError('ack')
 with connect() as c:c.executemany("UPDATE jobs SET acknowledged=? WHERE id=? AND state='done'",[(time.time(),i) for i in ids])
 return {'ok':True}

def public_status():
 with connect() as c:
  counts=dict(c.execute('SELECT state,count(*) FROM jobs GROUP BY state'));last=c.execute("SELECT updated FROM jobs WHERE state='done' ORDER BY updated DESC LIMIT 1").fetchone()
 return {'model':'BioCLIP ViT-B/16','pending':counts.get('pending',0)+counts.get('running',0),'processed':counts.get('done',0),'last_completed_at':last[0] if last else None}
