#!/usr/bin/env python3
"""WB -> private CPU inference queue -> primary WB SQLite. No RTSP reads."""
import base64,fcntl,hashlib,json,math,os,sqlite3,subprocess,time,uuid
from pathlib import Path
from feeder_http import request_json
ROOT=Path('/config');DB=ROOT/'.storage/birdfeeder.sqlite3'
VERSION='bioclip-v1-cpu-20261108'

def connect():
 c=sqlite3.connect(DB,timeout=20);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c

def request(cfg,path,payload=None):
 return request_json(cfg,path,payload,timeout=25)

def job_id(clip_id):return hashlib.sha256((VERSION+':'+clip_id).encode()).hexdigest()

def apply_result(c,ident,result):
 clip_id=result['clip_id']
 if ident!=job_id(clip_id) or result.get('version')!=VERSION:raise ValueError('result identity')
 if result.get('model')!='BioCLIP ViT-B/16':raise ValueError('model')
 for v in result['visits']:
  vid=v['visit_id']
  if c.execute('SELECT 1 FROM meta WHERE k=?',('ai:manual:'+vid,)).fetchone():continue
  modern=c.execute('SELECT a.model_version FROM visits v JOIN ai_analyses a ON a.id=v.latest_ai_analysis_id WHERE v.id=?',(vid,)).fetchone()
  if modern and modern[0] in ('bioclip-v2-grouped-20261109','bioclip-v3-verified-20261109','bioclip-v4-detail-20261110','bioclip-v5-retry-20261115','watchmybirds-v1-20261118'):continue
  if not c.execute('SELECT 1 FROM visit_clips WHERE visit_id=? AND clip_id=?',(vid,clip_id)).fetchone():continue
  aid=str(uuid.uuid5(uuid.NAMESPACE_URL,ident+':'+vid))
  if c.execute('SELECT 1 FROM ai_analyses WHERE id=?',(aid,)).fetchone():continue
  status=v['status'];reason=v.get('reason','')
  if status not in ('identified','unknown'):raise ValueError('status')
  if reason=='outside_daylight':status='skipped_night'
  elif reason=='expired':status='expired'
  elif reason=='processing_error':status='failed'
  now=time.time();when=float(result['analyzed_at'])
  if not math.isfinite(when):raise ValueError('time')
  summary={'clip_id':clip_id,'reason':reason,'scope':'sampled_frames_overlapping_visit','score_kind':'relative_softmax_not_probability'}
  c.execute('INSERT INTO ai_analyses(id,visit_id,model,model_version,status,analyzed_at,result_json) VALUES(?,?,?,?,?,?,?)',(aid,vid,result['model'],VERSION,status,when,json.dumps(summary)))
  found=v.get('species',[])
  if len(found)>10:raise ValueError('species count')
  for sp in found:
   sid=sp['id'];sci=sp['scientific_name'];name=sp['russian_name'];score=float(sp['score'])
   if sid!=hashlib.sha256(sci.encode()).hexdigest()[:32] or not 0<=score<=1 or len(name)>120 or len(sci)>120:raise ValueError('species')
   c.execute('INSERT OR IGNORE INTO species(id,russian_name,scientific_name) VALUES(?,?,?)',(sid,name,sci))
   oid=str(uuid.uuid5(uuid.NAMESPACE_URL,aid+':'+sid))
   c.execute('INSERT OR IGNORE INTO bird_observations(id,analysis_id,species_id,bird_count,confidence) VALUES(?,?,?,NULL,?)',(oid,aid,sid,score))
  bird=1 if v.get('bird_detected') is True else None
  c.execute('UPDATE visits SET latest_ai_analysis_id=?,ai_status=?,bird_detected=COALESCE(?,bird_detected),updated_at=? WHERE id=?',(aid,status,bird,now,vid))
 c.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',('ai:done:'+clip_id,ident))

def extract(path,started,duration):
 fractions=[min(.5,duration*.05),min(1.5,duration*.15),duration*.45,duration*.7,duration*.9]
 frames=[]
 for offset in fractions:
  p=subprocess.run(['ffmpeg','-v','error','-threads','1','-ss',str(round(offset,3)),'-i',str(path),'-frames:v','1','-vf','scale=1280:-2','-q:v','4','-f','image2pipe','-c:v','mjpeg','pipe:1'],capture_output=True,timeout=8)
  if p.returncode==0 and p.stdout.startswith(b'\xff\xd8') and len(p.stdout)<=500000:frames.append({'at':started+offset,'jpeg':base64.b64encode(p.stdout).decode()})
 return frames

def notify_error(kind):
 stamp=ROOT/'.storage/birdfeeder-ai-alert.json'
 try:
  last=json.loads(stamp.read_text()).get('at',0) if stamp.exists() else 0
  if time.time()-last>3600:
   from tapo_feeder_stats import alert
   alert('распознавания BioCLIP: '+kind)
   stamp.write_text(json.dumps({'at':time.time()}));os.chmod(stamp,0o600)
 except Exception:pass

def main():
 cfg=json.loads((ROOT/'.storage/birdfeeder-site-sync.json').read_text())
 if not cfg['url'].startswith('https://'):raise ValueError('HTTPS required')
 lock=open(ROOT/'.storage/birdfeeder-bioclip.lock','w')
 try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:return
 # Applying a response and all its observations is one primary-DB transaction.
 response=request(cfg,'/ai/results');acks=[]
 for item in response['results']:
  with connect() as c:apply_result(c,item['id'],item['result'])
  acks.append(item['id'])
  if any(v.get('reason')=='processing_error' for v in item['result']['visits']):notify_error('ошибка обработки кадров на VPS')
 if acks:request(cfg,'/ai/ack',{'ids':acks})
 with connect() as c:
  clips=c.execute("SELECT c.* FROM clips c WHERE c.local_path IS NOT NULL AND c.ended_at<? AND EXISTS(SELECT 1 FROM visit_clips vc WHERE vc.clip_id=c.id) AND NOT EXISTS(SELECT 1 FROM meta m WHERE m.k='ai:submitted:'||c.id) ORDER BY c.started_at LIMIT 1",(time.time()-90,)).fetchall()
 for clip in clips:
  path=Path(clip['local_path']);allowed=ROOT/'telegram_videos/tapo_feeder'
  if not path.is_file() or not path.resolve().is_relative_to(allowed.resolve()):
   with connect() as c:
    c.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',('ai:submitted:'+clip['id'],'unavailable'))
    c.execute("UPDATE visits SET ai_status='unavailable' WHERE latest_ai_analysis_id IS NULL AND id IN (SELECT visit_id FROM visit_clips WHERE clip_id=?)",(clip['id'],))
   continue
  with connect() as c:
   visits=[{'id':v['id'],'start':v['started_at'],'end':v['ended_at'],'legacy':bool(v['legacy'])} for v in c.execute('SELECT v.* FROM visits v JOIN visit_clips vc ON vc.visit_id=v.id WHERE vc.clip_id=? LIMIT 100',(clip['id'],))]
   daytime=c.execute('SELECT 1 FROM observation_days WHERE camera_id=? AND dawn_at<=? AND dusk_at>?',(clip['camera_id'],clip['started_at'],clip['started_at'])).fetchone() is not None
  frames=extract(path,clip['started_at'],clip['duration_seconds'])
  if not frames:raise ValueError('No valid clip frames')
  ident=job_id(clip['id']);job={'id':ident,'clip_id':clip['id'],'visits':visits,'daylight':daytime,'frames':frames}
  accepted=request(cfg,'/ai/jobs',job)
  if accepted.get('id')!=ident:raise ValueError('Acknowledgement')
  with connect() as c:
   c.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',('ai:submitted:'+clip['id'],ident))
   c.executemany("UPDATE visits SET ai_status='queued',updated_at=? WHERE id=? AND latest_ai_analysis_id IS NULL",[(time.time(),v['id']) for v in visits])
  print('AI_SUBMITTED',ident,'FRAMES',len(frames),'DAYLIGHT',daytime,flush=True)
 print('AI_IMPORT',len(acks),flush=True)

def report_line(c,start,end):
 from visit_groups import groups_from_db
 groups=groups_from_db(c,start,end)
 rows=c.execute("SELECT v.id,a.id,a.status,a.model_version,a.analyzed_at FROM visits v LEFT JOIN ai_analyses a ON a.id=v.latest_ai_analysis_id WHERE v.started_at>=? AND v.started_at<?",(start,end)).fetchall()
 analyses={r[0]:r[1:] for r in rows};observations={}
 for aid,sid,name in c.execute("SELECT b.analysis_id,s.id,s.russian_name FROM bird_observations b JOIN species s ON s.id=b.species_id"):
  observations.setdefault(aid,{})[sid]=name
 counts={};names={};identified=unknown=0
 versions=('bioclip-v2-grouped-20261109','bioclip-v3-verified-20261109','bioclip-v4-detail-20261110','bioclip-v5-retry-20261115','watchmybirds-v1-20261118')
 for group in groups:
  results=[analyses[i] for i in group['raw_event_ids'] if i in analyses and analyses[i][0]]
  modern=[r for r in results if r[2] in versions]
  if modern:results=[max(modern,key=lambda r:(versions.index(r[2]),r[3] or 0))]
  taxa={sid:name for aid,status,version,at in results if status=='identified' for sid,name in observations.get(aid,{}).items()}
  if taxa:
   identified+=1
   for sid,name in taxa.items():counts[sid]=counts.get(sid,0)+1;names[sid]=name
  elif any(r[1]=='unknown' for r in results):unknown+=1
 short={'Обыкновенная лазоревка':'Лазоревка','Обыкновенный поползень':'Поползень'}
 n=len(counts);word='вид' if n%10==1 and n%100!=11 else 'вида' if n%10 in (2,3,4) and n%100 not in (12,13,14) else 'видов'
 lines=[f'🐦 Кто прилетал сегодня — {n} {word}','']
 lines.extend(f'{short.get(names[sid],names[sid])} — {count} визитов' for sid,count in sorted(counts.items(),key=lambda x:-x[1]))
 processed=identified+unknown
 if processed:
  lines.extend(['',f'🔎 Вид определён в {identified/processed:.0%} обработанных визитов',f'В {unknown} визитах вид остался неизвестным.'])
 else:lines.extend(['Распознавание ещё не завершено.'])
 return '\n\n'+'\n'.join(lines)

if __name__=='__main__':
 try:main()
 except Exception as exc:
  print('AI_TRANSFER_FAILED',type(exc).__name__,flush=True)
  # Existing admin bot; never publish errors to the feeder channel.
  notify_error(type(exc).__name__)
  raise SystemExit(1)
