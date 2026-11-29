#!/usr/bin/env python3
"""Read-only replication from birdfeeder.sqlite3; never connects to a camera."""
import base64, fcntl, json, os, sqlite3, subprocess, time
from feeder_settings import load
SETTINGS=load()
from pathlib import Path
from feeder_http import request_json
from feeder_ai_details import public_details

TABLES={
 'temperature_measurements':'id sensor_id observed_at temperature_c status',
 'cameras':'id name timezone',
 'visits':'id camera_id started_at ended_at source end_reason bird_detected bird_count ai_status legacy temperature_measurement_id latest_ai_analysis_id',
 'clips':'id camera_id started_at ended_at duration_seconds status deleted_at legacy sent',
 'visit_clips':'id visit_id clip_id',
 'telegram_messages':'id clip_id chat_id message_id published_at status',
 'observation_days':'id camera_id local_date dawn_at dusk_at report_due_at report_sent_at timezone',
 'collection_sessions':'id camera_id started_at ended_at end_reason last_heartbeat_at',
 'ai_analyses':'id visit_id model model_version status analyzed_at result_json',
 'species':'id russian_name scientific_name',
 'bird_observations':'id analysis_id species_id bird_count confidence'}

def public_row(table,row):
 row=dict(row)
 if table=='ai_analyses':
  try:details=json.loads(row.pop('result_json',None) or '{}')
  except (ValueError,TypeError):details={}
  row['diagnostics']=public_details(details)
 return row

def main():
 config=Path('/config/.storage/birdfeeder-site-sync.json')
 cfg=json.loads(config.read_text());url=cfg['url'].rstrip('/')
 if not url.startswith('https://'):raise ValueError('HTTPS required')
 headers={'Authorization':'Bearer '+cfg['token'],'Content-Type':'application/json'}
 def request(path,payload=None):
  return request_json(cfg,path,payload,timeout=35)
 lock=open('/config/.storage/birdfeeder-site-sync.lock','w')
 try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:return
 status=request('/sync/status');base=int(status['sequence']);source=SETTINGS['source_id']
 if status.get('source_id') not in (None,source):raise ValueError('Unexpected destination source')
 db=sqlite3.connect('file:/config/.storage/birdfeeder.sqlite3?mode=ro',uri=True,timeout=5);db.row_factory=sqlite3.Row;db.execute('BEGIN')
 current=db.execute('SELECT COALESCE(MAX(sequence),0) FROM sync_outbox').fetchone()[0]
 if current<base:raise ValueError('Source database is older than destination; manual reconciliation required')
 mode='baseline' if not status.get('source_id') else 'delta';changes=[]
 if mode=='baseline':
  for table,fields in TABLES.items():
   for row in db.execute('SELECT '+','.join(fields.split())+' FROM '+table):
    row=public_row(table,row);changes.append({'kind':table,'id':row['id'],'data':row})
  sequence=current
 else:
  events=db.execute('SELECT sequence,entity_type,entity_id FROM sync_outbox WHERE sequence>? ORDER BY sequence LIMIT 1000',(base,)).fetchall()
  sequence=events[-1]['sequence'] if events else base
  seen=set()
  for event in reversed(events):
   table=event['entity_type'];ident=event['entity_id']
   if table not in TABLES:raise ValueError('Unknown outbox entity '+str(table))
   if (table,ident) in seen:continue
   seen.add((table,ident));row=db.execute('SELECT '+','.join(TABLES[table].split())+' FROM '+table+' WHERE id=?',(ident,)).fetchone()
   changes.append({'kind':table,'id':ident,'data':public_row(table,row) if row else None})
 payload={'source_id':source,'mode':mode,'base':base,'sequence':sequence,'changes':changes}
 # Extract a thumbnail from a completed local clip only; no RTSP/network stream reads.
 latest=db.execute("SELECT id,local_path,ended_at FROM clips WHERE local_path IS NOT NULL AND ended_at IS NOT NULL ORDER BY ended_at DESC LIMIT 1").fetchone()
 latest=dict(latest) if latest else None
 # Reports may already have removed the daily archive; the recording worker also
 # keeps latest.mp4. Only read a settled file, never an in-progress recording.
 fallback=Path('/config/telegram_videos/tapo_feeder/latest.mp4')
 if latest is None and fallback.is_file() and time.time()-fallback.stat().st_mtime>100:
  ended=fallback.stat().st_mtime
  known=db.execute('SELECT id,ended_at FROM clips ORDER BY ended_at DESC LIMIT 1').fetchone()
  ident=known['id'] if known and abs(known['ended_at']-ended)<180 else 'latest-file-'+str(int(ended))
  latest={'id':ident,'local_path':str(fallback),'ended_at':ended}
 db.close()
 thumb_state=config.with_name('birdfeeder-site-image.json')
 previous=json.loads(thumb_state.read_text()) if thumb_state.exists() else {}
 image_id=None
 retry_image=not latest or previous.get('failed_id')!=latest['id'] or time.time()-previous.get('failed_at',0)>3600
 if latest and retry_image and (mode=='baseline' or previous.get('id')!=latest['id']):
  path=Path(latest['local_path'])
  allowed=Path('/config/telegram_videos/tapo_feeder').resolve()
  if path.is_file() and path.resolve().is_relative_to(allowed):
   try:
    result=subprocess.run(['ffmpeg','-v','error','-threads','1','-i',str(path),'-frames:v','1','-vf','scale=640:-2','-q:v','5','-f','image2pipe','-c:v','mjpeg','pipe:1'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=15)
   except (subprocess.SubprocessError,OSError):result=None
   if result and result.returncode==0 and result.stdout.startswith(b'\xff\xd8') and len(result.stdout)<=300000:
    image_id=latest['id'];payload['image']={'clip_id':image_id,'at':latest['ended_at'],'base64':base64.b64encode(result.stdout).decode()}
   else:
    # An unreadable clip must not stop statistics replication or consume CPU
    # on every timer tick. Retry this optional thumbnail at most once an hour.
    previous.update(failed_id=latest['id'],failed_at=time.time())
    tmp=thumb_state.with_suffix('.tmp');tmp.write_text(json.dumps(previous));os.chmod(tmp,0o600);tmp.replace(thumb_state)
 response=request('/sync',payload)
 if response.get('sequence')!=sequence:raise ValueError('Destination did not acknowledge cursor')
 if image_id:
  tmp=thumb_state.with_suffix('.tmp');tmp.write_text(json.dumps({'id':image_id}));os.chmod(tmp,0o600);tmp.replace(thumb_state)
 print('SYNC_OK sequence=%s changes=%s pending=%s'%(sequence,len(changes),current-sequence),flush=True)
 try:
  from feeder_thumbnails import sync_thumbnails
  sync_thumbnails('/config/.storage/birdfeeder.sqlite3',request)
 except Exception as exc:print('THUMBNAILS_FAILED '+type(exc).__name__,flush=True)

if __name__=='__main__':
 try:main()
 except Exception as exc:
  # Only exception type: request URLs, secrets and payloads never enter journal.
  print('SYNC_FAILED '+type(exc).__name__,flush=True);raise SystemExit(1)
