"""Lossless, resumable frame transfer through mirrors with small body limits."""
import base64,hashlib,json,os,re,time
from pathlib import Path
from urllib.error import HTTPError

def _spool_path(folder,ident):
 if not isinstance(ident,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',ident):raise ValueError('spool identity')
 return Path(folder)/(ident+'.json')

def load_prepared_job(folder,ident):
 path=_spool_path(folder,ident)
 if not path.exists():return None
 if time.time()-path.stat().st_mtime>86400:
  path.unlink();return None
 job=json.loads(path.read_text())
 if job.get('id')!=ident:raise ValueError('spool identity mismatch')
 return job

def save_prepared_job(folder,job):
 path=_spool_path(folder,job['id']);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
 old=load_prepared_job(folder,job['id'])
 if old is not None:return old
 temp=path.with_suffix('.tmp')
 with open(os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600),'w') as f:
  json.dump(job,f,ensure_ascii=False,allow_nan=False,separators=(',',':'));f.flush();os.fsync(f.fileno())
 temp.replace(path);return job

def clear_prepared_job(folder,ident):_spool_path(folder,ident).unlink(missing_ok=True)

def clean_prepared_jobs(folder):
 root=Path(folder)
 if not root.exists():return
 for path in root.iterdir():
  if path.is_file() and path.suffix in ('.json','.tmp') and time.time()-path.stat().st_mtime>86400:path.unlink()

UPLOAD_BUDGET=700000

def body_size(payload):
 return len(json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode())

def frame_packets(ident,parts,max_batch):
 packet={'id':ident,'upload_action':'frames','frames':[]}
 size=body_size(packet)
 for part in parts:
  added=body_size(part)+bool(packet['frames'])
  if packet['frames'] and (len(packet['frames'])>=max_batch or size+added>UPLOAD_BUDGET):
   yield packet
   packet={'id':ident,'upload_action':'frames','frames':[]}
   size=body_size(packet);added=body_size(part)
  if size+added>UPLOAD_BUDGET:
   yield {'id':ident,'upload_action':'frame',**part}
  else:
   packet['frames'].append(part);size+=added
 if packet['frames']:yield packet

def upload_job(request,cfg,job):
 if body_size(job)<=UPLOAD_BUDGET:
  try:return request(cfg,'/ai/jobs',job)
  except HTTPError as exc:
   if exc.code!=413:raise
 descriptors=[]
 for frame in job['frames']:
  raw=base64.b64decode(frame['jpeg'],validate=True)
  descriptors.append({'at':frame['at'],'view':frame.get('view','full'),'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})
 ident=job['id'];header={**job,'frames':descriptors}
 state=request(cfg,'/ai/jobs',{'id':ident,'upload_action':'begin','job':header})
 if state.get('id')!=ident:raise ValueError('upload identity')
 if state.get('state') in ('pending','running','done'):return state
 if state.get('state')!='uploading':raise ValueError('upload state')
 if state.get('restarted'):print('AI_UPLOAD_RESTARTED',ident,flush=True)
 received=state.get('received',[])
 print('AI_UPLOAD_PARTS',ident,'FRAMES',len(job['frames']),'RESUME',len(received),flush=True)
 parts=[{'index':index,'jpeg':frame['jpeg']} for index,frame in enumerate(job['frames']) if index not in received]
 advertised=state.get('max_batch')
 batch=min(8,advertised) if type(advertised) is int and advertised>=2 else 1
 payloads=frame_packets(ident,parts,batch) if batch>1 else ({'id':ident,'upload_action':'frame',**part} for part in parts)
 started=time.monotonic();requests=0
 def send_single(part):
  result=request(cfg,'/ai/jobs',{'id':ident,'upload_action':'frame',**part})
  if result.get('id')!=ident or result.get('index')!=part['index']:raise ValueError('frame acknowledgement')
 for payload in payloads:
  if payload['upload_action']=='frame':
   send_single({'index':payload['index'],'jpeg':payload['jpeg']});requests+=1
   continue
  try:
   requests+=1
   result=request(cfg,'/ai/jobs',payload)
  except HTTPError as exc:
   if exc.code!=413:raise
   for part in payload['frames']:send_single(part);requests+=1
   continue
  if result.get('id')!=ident or result.get('indices')!=[part['index'] for part in payload['frames']]:raise ValueError('batch acknowledgement')
 result=request(cfg,'/ai/jobs',{'id':ident,'upload_action':'commit'})
 if result.get('id')!=ident or result.get('state') not in ('pending','running','done'):raise ValueError('commit acknowledgement')
 print('AI_UPLOAD_TRANSFER',ident,'FRAMES',len(parts),'REQUESTS',requests,'SECONDS',round(time.monotonic()-started,2),flush=True)
 return result
