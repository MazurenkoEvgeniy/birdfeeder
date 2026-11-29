"""Private, bounded inference queue. All HTTP callers must authenticate first."""
import base64,hashlib,math,json,os,re,sqlite3,time
from pathlib import Path
# Shared diagnostic allowlist is installed beside the server.
import sys
_shared=Path(__file__).resolve().parents[1]/'controller/scripts'
if _shared.is_dir():sys.path.insert(0,str(_shared))
from feeder_ai_details import public_details
ROOT=Path(os.environ.get('BIRDFEEDER_AI_ROOT','/var/lib/birdfeeder/ai'))
IDENT=re.compile(r'^[a-zA-Z0-9_-]{1,100}$')
def connect():
 ROOT.mkdir(parents=True,exist_ok=True,mode=0o700)
 c=sqlite3.connect(ROOT/'queue.sqlite3',timeout=15);c.row_factory=sqlite3.Row;c.execute('PRAGMA journal_mode=WAL');c.execute('PRAGMA busy_timeout=15000')
 c.execute('CREATE TABLE IF NOT EXISTS uploads(id TEXT PRIMARY KEY,manifest TEXT NOT NULL,created REAL NOT NULL)')
 c.execute('CREATE TABLE IF NOT EXISTS upload_frames(upload_id TEXT NOT NULL,frame_index INTEGER NOT NULL,jpeg BLOB NOT NULL,PRIMARY KEY(upload_id,frame_index))')
 c.execute('DELETE FROM uploads WHERE created<?',(time.time()-86400,))
 c.execute('DELETE FROM upload_frames WHERE upload_id NOT IN (SELECT id FROM uploads)')
 c.commit()
 c.execute('CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,manifest TEXT NOT NULL,state TEXT NOT NULL,created REAL NOT NULL,updated REAL NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,result TEXT,acknowledged REAL)')
 return c

def validate_job(p):
 ident=p.get('id');frames=p.get('frames');visits=p.get('visits')
 version=p.get('version','bioclip-v1-cpu-20261108')
 if version not in ('bioclip-v1-cpu-20261108','bioclip-v2-grouped-20261109','bioclip-v3-verified-20261109','bioclip-v4-detail-20261110','bioclip-v5-retry-20261115','watchmybirds-v1-20261118'):raise ValueError('version')
 maximum={'bioclip-v1-cpu-20261108':5,'bioclip-v5-retry-20261115':36,'watchmybirds-v1-20261118':24}.get(version,12)
 if not isinstance(ident,str) or not IDENT.fullmatch(ident) or not isinstance(frames,list) or not 1<=len(frames)<=maximum or not isinstance(visits,list) or not 1<=len(visits)<=100:raise ValueError('job')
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
  if not raw.startswith(b'\xff\xd8') or len(raw)>(500000 if version=='bioclip-v1-cpu-20261108' else 200000):raise ValueError('image')
  at=float(f['at'])
  if not math.isfinite(at) or not 0<at<4102444800:raise ValueError('time')
  view=f.get('view','full')
  if view not in ('full','feeder'):raise ValueError('frame view')
  raw_frames.append((at,raw,view))
 return ident,version,clean_visits,raw_frames

def enqueue(p):
 ident,version,clean_visits,raw_frames=validate_job(p)
 with connect() as c:
  c.execute('BEGIN IMMEDIATE')
  old=c.execute('SELECT state FROM jobs WHERE id=?',(ident,)).fetchone()
  if old:return {'id':ident,'state':old['state']}
  if c.execute("SELECT count(*) FROM jobs WHERE state IN ('pending','running')").fetchone()[0]>=200:raise OverflowError('queue full')
  folder=ROOT/'frames'/ident;folder.mkdir(parents=True,exist_ok=True,mode=0o700);clean_frames=[]
  for i,(at,raw,view) in enumerate(raw_frames):
   path=folder/f'{i}.jpg';path.write_bytes(raw);os.chmod(path,0o600);clean_frames.append({'at':at,'view':view,'file':str(path),'sha256':hashlib.sha256(raw).hexdigest()})
  manifest={'version':version,'selection':public_details(p.get('selection',{})),'id':ident,'clip_id':p['clip_id'],'visits':clean_visits,'frames':clean_frames,'daylight':p.get('daylight') is True}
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


MAX_UPLOAD_BATCH=8


def receive(p):
 """Receive bounded batches; enqueue only a complete, verified job."""
 action=p.get('upload_action')
 if action is None:return enqueue(p)
 ident=p.get('id')
 if action not in ('begin','frame','frames','commit') or not isinstance(ident,str) or not IDENT.fullmatch(ident):raise ValueError('upload action/id')
 with connect() as c:
  c.execute('BEGIN IMMEDIATE')
  job=c.execute('SELECT state FROM jobs WHERE id=?',(ident,)).fetchone()
  if job:
   c.execute('DELETE FROM upload_frames WHERE upload_id=?',(ident,));c.execute('DELETE FROM uploads WHERE id=?',(ident,))
   return {'id':ident,'state':job['state']}
  old=c.execute('SELECT manifest FROM uploads WHERE id=?',(ident,)).fetchone()
  if action=='begin':
   header=p['job'];frames=header.get('frames')
   if header.get('id')!=ident or not isinstance(frames,list):raise ValueError('upload header')
   # Validate job metadata with placeholders; actual JPEGs are checked on receipt.
   check={**header,'frames':[{'at':f['at'],'view':f.get('view','full'),'jpeg':'/9g='} for f in frames]}
   _,version,visits,_=validate_job(check);descriptors=[]
   for f in frames:
    size=f.get('bytes');digest=f.get('sha256')
    maximum=200000 if version!='bioclip-v1-cpu-20261108' else 500000
    if not isinstance(size,int) or isinstance(size,bool) or not 2<=size<=maximum or not isinstance(digest,str) or not re.fullmatch('[0-9a-f]{64}',digest):raise ValueError('frame descriptor')
    descriptors.append({'at':float(f['at']),'view':f.get('view','full'),'bytes':size,'sha256':digest})
   clean={'id':ident,'version':version,'clip_id':header['clip_id'],'visits':visits,'frames':descriptors,'selection':public_details(header.get('selection',{})),'daylight':header.get('daylight') is True}
   encoded=json.dumps(clean,sort_keys=True,separators=(',',':'))
   if len(encoded.encode())>30000:raise ValueError('upload metadata size')
   restarted=bool(old and old['manifest']!=encoded)
   if restarted:
    # Only uncommitted staging can be replaced. A committed job returned above.
    # Drop all old chunks together so frames from different preparations cannot mix.
    c.execute('DELETE FROM upload_frames WHERE upload_id=?',(ident,))
    c.execute('UPDATE uploads SET manifest=?,created=? WHERE id=?',(encoded,time.time(),ident))
   if not old:
    if c.execute('SELECT count(*) FROM uploads').fetchone()[0]>=20:raise OverflowError('upload staging full')
    c.execute('INSERT INTO uploads VALUES(?,?,?)',(ident,encoded,time.time()))
   received=[r[0] for r in c.execute('SELECT frame_index FROM upload_frames WHERE upload_id=? ORDER BY frame_index',(ident,))]
   return {'id':ident,'state':'uploading','received':received,'restarted':restarted,'max_batch':MAX_UPLOAD_BATCH}
  if not old:raise ValueError('upload not started')
  header=json.loads(old['manifest'])
  if action in ('frame','frames'):
   parts=[p] if action=='frame' else p.get('frames')
   if not isinstance(parts,list) or not 1<=len(parts)<=MAX_UPLOAD_BATCH:raise ValueError('batch size')
   indices=set();verified=[]
   for part in parts:
    if not isinstance(part,dict):raise ValueError('frame part')
    index=part.get('index')
    if not isinstance(index,int) or isinstance(index,bool) or not 0<=index<len(header['frames']) or index in indices:raise ValueError('frame index')
    indices.add(index)
    descriptor=header['frames'][index];raw=base64.b64decode(part['jpeg'],validate=True)
    if len(raw)!=descriptor['bytes'] or not raw.startswith(b'\xff\xd8') or hashlib.sha256(raw).hexdigest()!=descriptor['sha256']:raise ValueError('frame integrity')
    verified.append((ident,index,raw))
   c.executemany('INSERT OR IGNORE INTO upload_frames VALUES(?,?,?)',verified)
   result={'index':verified[0][1]} if action=='frame' else {'indices':[item[1] for item in verified]}
   return {'id':ident,'state':'uploading',**result}
  frames=c.execute('SELECT frame_index,jpeg FROM upload_frames WHERE upload_id=? ORDER BY frame_index',(ident,)).fetchall()
  if [f[0] for f in frames]!=list(range(len(header['frames']))):raise ValueError('upload incomplete')
  ready={**header,'frames':[{'at':d['at'],'view':d.get('view','full'),'jpeg':base64.b64encode(f['jpeg']).decode()} for d,f in zip(header['frames'],frames)]}
 result=enqueue(ready)
 with connect() as c:
  c.execute('DELETE FROM upload_frames WHERE upload_id=?',(ident,));c.execute('DELETE FROM uploads WHERE id=?',(ident,))
 return result
