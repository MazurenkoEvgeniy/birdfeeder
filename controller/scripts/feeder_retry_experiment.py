"""Stage a frozen, stratified sample for an isolated VPS retry experiment.

Does not commit production AI jobs or modify visits/analyses.
"""
import base64,collections,datetime as dt,hashlib,json,math,random,sqlite3,time,sys
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.append('/config/scripts')
from feeder_ai_sampling import extract_group
from feeder_http import AddressHTTPSConnection
from urllib.parse import urlsplit
from visit_groups import groups_from_db

ROOT=Path('/config');DAY=dt.datetime.now(ZoneInfo('Europe/Moscow')).date().isoformat()
PREFIX='trial'+DAY.replace('-','')+'_'
OUT=ROOT/'.storage'/('retry-experiment-'+DAY)
CONNECTION=None

def request(cfg,payload):
 global CONNECTION
 for attempt in range(6):
  try:
   # Pin the already configured mirror TCP address; retain its TLS hostname.
   parsed=urlsplit(cfg['url'])
   if parsed.scheme!='https':raise ValueError('HTTPS required')
   if CONNECTION is None:CONNECTION=AddressHTTPSConnection(parsed.hostname,parsed.port or 443,(cfg.get('fallback_ips') or [parsed.hostname])[0],35)
   CONNECTION.request('POST',(parsed.path.rstrip('/') or '')+'/ai/jobs',json.dumps(payload,separators=(',',':')).encode(),{'Authorization':'Bearer '+cfg['token'],'Content-Type':'application/json'})
   response=CONNECTION.getresponse();raw=response.read()
   if not 200<=response.status<300:raise ValueError('upload HTTP '+str(response.status))
   return json.loads(raw)
  except Exception:
   if CONNECTION is not None:CONNECTION.close();CONNECTION=None
   if attempt==5:raise
   time.sleep(min(20,2**attempt))

def freeze(c,count=40):
 now=time.time();midnight=dt.datetime.combine(dt.date.fromisoformat(DAY),dt.time(),ZoneInfo('Europe/Moscow')).timestamp()
 groups=groups_from_db(c,midnight,now);pool=[]
 for g in groups:
  if g['ended_at'] is None or g['ended_at']>now-90:continue
  ids=g['raw_event_ids'];marks=','.join('?' for _ in ids)
  if c.execute('SELECT 1 FROM meta WHERE k IN ('+marks+')',['ai:manual:'+i for i in ids]).fetchone():continue
  rows=c.execute('SELECT v.*,a.status analysis_status,a.result_json FROM visits v LEFT JOIN ai_analyses a ON a.id=v.latest_ai_analysis_id WHERE v.id IN ('+marks+')',ids).fetchall()
  if not rows or any(r['analysis_status']=='identified' for r in rows):continue
  baseline=next((r for r in rows if r['id']==g['id']),rows[0])
  if baseline['analysis_status'] not in ('unknown','failed'):continue
  clips=[dict(r) for r in c.execute('SELECT DISTINCT cl.* FROM visit_clips vc JOIN clips cl ON cl.id=vc.clip_id WHERE vc.visit_id IN ('+marks+')',ids)]
  clips=[r for r in clips if r['local_path'] and Path(r['local_path']).is_file() and r['ended_at'] and r['ended_at']<now-90]
  if not clips:continue
  pool.append({'group':g,'events':[dict(r) for r in rows],'sources':[{**r,'path':r['local_path']} for r in clips],'reason':json.loads(baseline['result_json'] or '{}').get('reason','unknown')})
 rng=random.Random(int(DAY.replace('-','')));buckets=collections.defaultdict(list)
 for row in pool:buckets[row['reason']].append(row)
 for bucket in buckets.values():rng.shuffle(bucket)
 selected=[];target=min(count,len(pool))
 # Proportional strata, then sample remaining slots without replacing visits.
 for key in sorted(buckets):
  n=int(len(buckets[key])*target/max(1,len(pool)));selected.extend(buckets[key][:n]);buckets[key]=buckets[key][n:]
 rest=[r for b in buckets.values() for r in b];rng.shuffle(rest);selected.extend(rest[:target-len(selected)])
 selected.sort(key=lambda r:r['group']['started_at'])
 return {'day':DAY,'frozen_at':now,'eligible':len(pool),'sample':selected,'reason_counts':dict(collections.Counter(r['reason'] for r in selected))}

def main():
 OUT.mkdir(mode=0o700,parents=True,exist_ok=True);selection=OUT/'selection.json'
 if selection.exists():sample=json.loads(selection.read_text())
 else:
  with sqlite3.connect(ROOT/'.storage/birdfeeder.sqlite3',timeout=20) as c:
   c.row_factory=sqlite3.Row;sample=freeze(c)
  selection.write_text(json.dumps(sample));selection.chmod(0o600)
 cfg=json.loads((ROOT/'.storage/birdfeeder-site-sync.json').read_text());started=time.time()
 print('SAMPLE',len(sample['sample']),'ELIGIBLE',sample['eligible'],'REASONS',sample['reason_counts'],flush=True)
 for number,row in enumerate(sample['sample'],1):
  gid=row['group']['id'];done=OUT/(gid+'.json')
  if done.exists():continue
  begin=time.time();frames,info=extract_group(row['sources'],row['events'],max_frames=36,retry=True,detail_retry=True)
  if not frames:
   done.write_text(json.dumps({'state':'no_frames','seconds':time.time()-begin}));print('NO_FRAMES',number,gid,flush=True);continue
  parts=math.ceil(len(frames)/12)
  for part in range(parts):
   chunk=frames[part*12:(part+1)*12];ident=PREFIX+gid+'_n'+str(parts)+'_p'+str(part)
   descriptors=[]
   for frame in chunk:
    raw=base64.b64decode(frame['jpeg']);descriptors.append({'at':frame['at'],'view':frame['view'],'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})
   header={'id':ident,'version':'bioclip-v4-detail-20261110','clip_id':row['sources'][0]['id'],'visits':[{'id':gid,'start':row['group']['started_at'],'end':row['group']['ended_at']}],'frames':descriptors,'selection':{**info,'reason':row['reason']},'daylight':True}
   state=request(cfg,{'id':ident,'upload_action':'begin','job':header})
   for index,frame in enumerate(chunk):
    if index not in state.get('received',[]):request(cfg,{'id':ident,'upload_action':'frame','index':index,'jpeg':frame['jpeg']})
   # No commit: the production worker never sees experimental tasks.
  result={'state':'staged','frames':len(frames),'parts':parts,'seconds':time.time()-begin,'completed_at':time.time()};done.write_text(json.dumps(result))
  print('STAGED',number,gid,len(frames),'SECONDS',round(result['seconds'],1),flush=True)
 print('UPLOAD_COMPLETE','SECONDS',round(time.time()-started,1),flush=True)

if __name__=='__main__':main()
