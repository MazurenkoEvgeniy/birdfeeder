"""Isolated inference experiment; never writes production visit results."""
import collections,datetime as dt,hashlib,json,os,re,sqlite3,sys,threading,time
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.extend(['/opt/birdfeeder/bioclip','/opt/birdfeeder'])
from worker import prepare
from detail_inference import infer_detail

DAY=dt.datetime.now(ZoneInfo('Europe/Moscow')).date().isoformat()
ROOT=Path('/var/lib/birdfeeder/ai')/('retry-experiment-'+DAY)
PREFIX='trial'+DAY.replace('-','')+'_'
PATTERN=re.compile(re.escape(PREFIX)+r'([a-f0-9-]+)_n([1-3])_p([0-2])$')
STOP=threading.Event()

def collect():
 while not STOP.is_set():
  try:
   with sqlite3.connect(ROOT.parent/'queue.sqlite3',timeout=20) as c:
    c.row_factory=sqlite3.Row
    rows=c.execute('SELECT id,manifest FROM uploads WHERE id LIKE ?',(PREFIX+'%',)).fetchall();groups=collections.defaultdict(list)
    for r in rows:
     m=PATTERN.fullmatch(r['id'])
     if m:groups[m[1]].append((int(m[2]),int(m[3]),r['id'],json.loads(r['manifest'])))
    for gid,parts in groups.items():
     n=parts[0][0]
     if len(parts)!=n or {p[1] for p in parts}!=set(range(n)):continue
     frames=[];ready=True
     for _,part,ident,header in sorted(parts):
      raw=c.execute('SELECT frame_index,jpeg FROM upload_frames WHERE upload_id=? ORDER BY frame_index',(ident,)).fetchall()
      if len(raw)!=len(header['frames']):ready=False;break
      for index,row in enumerate(raw):
       descriptor=header['frames'][index];data=row['jpeg']
       if hashlib.sha256(data).hexdigest()!=descriptor['sha256']:raise ValueError('frame hash')
       frames.append((descriptor,data))
     if not ready:continue
     folder=ROOT/gid;folder.mkdir(mode=0o700,exist_ok=True);manifest={**parts[0][3],'id':gid,'frames':[]}
     for i,(descriptor,data) in enumerate(frames):
      file=folder/(str(i)+'.jpg');file.write_bytes(data);manifest['frames'].append({**descriptor,'file':str(file)})
     manifest['collected_at']=time.time();path=folder/'manifest.json';temp=folder/'manifest.tmp';temp.write_text(json.dumps(manifest));temp.replace(path)
     for _,_,ident,_ in parts:
      c.execute('DELETE FROM upload_frames WHERE upload_id=?',(ident,));c.execute('DELETE FROM uploads WHERE id=?',(ident,))
     c.commit();print('COLLECTED',gid,len(frames),flush=True)
  except Exception as e:print('COLLECT_ERROR',type(e).__name__,flush=True)
  STOP.wait(3)

def summary(started,setup):
 results=[]
 for path in ROOT.glob('*/result.json'):
  results.append(json.loads(path.read_text()))
 counts=collections.Counter(r['result']['visits'][0]['status'] for r in results)
 species=collections.Counter(s['russian_name'] for r in results for s in r['result']['visits'][0]['species'])
 data={'sample_target':40,'processed':len(results),'additional_identified':counts['identified'],'unknown':counts['unknown'],'species':dict(species),'elapsed_seconds':time.time()-started,'model_setup_seconds':setup,'inference_seconds':sum(r['inference_seconds'] for r in results),'cpu_seconds':sum(r['cpu_seconds'] for r in results),'failures':len(list(ROOT.glob('*/error.json'))),'updated_at':time.time()}
 tmp=ROOT/'summary.tmp';tmp.write_text(json.dumps(data,ensure_ascii=False));tmp.replace(ROOT/'summary.json');return data

def main():
 os.umask(0o077);ROOT.mkdir(mode=0o700,parents=True,exist_ok=True);started=time.time();models=None;setup=0
 threading.Thread(target=collect,daemon=True).start()
 while time.time()-started<4*3600:
  pending=[p for p in ROOT.glob('*/manifest.json') if not (p.parent/'result.json').exists() and not (p.parent/'error.json').exists()]
  for path in sorted(pending):
   try:
    if models is None:
     t=time.time();models=prepare();setup=time.time()-t;print('MODELS_READY',round(setup,1),flush=True)
    manifest=json.loads(path.read_text());t=time.time();cpu=time.process_time();result=infer_detail(manifest,models,detail_retry=True)
    record={'result':result,'baseline_status':'unknown','baseline_reason':manifest['selection'].get('reason'),'strategy':'dense-full-frame-quality-v1','inference_seconds':time.time()-t,'cpu_seconds':time.process_time()-cpu,'frame_count':len(manifest['frames'])}
    (path.parent/'result.json').write_text(json.dumps(record,ensure_ascii=False));print('RESULT',path.parent.name,result['visits'][0]['status'],round(record['inference_seconds'],1),flush=True)
   except Exception as e:
    (path.parent/'error.json').write_text(json.dumps({'type':type(e).__name__,'message':str(e)[:300]}));print('ERROR',path.parent.name,type(e).__name__,flush=True)
   s=summary(started,setup);print('PROGRESS',s['processed'],s['additional_identified'],flush=True)
  s=summary(started,setup)
  if s['processed']+s['failures']>=40:break
  time.sleep(3)
 STOP.set();print('EXPERIMENT_COMPLETE',json.dumps(summary(started,setup),ensure_ascii=False),flush=True)

if __name__=='__main__':main()
