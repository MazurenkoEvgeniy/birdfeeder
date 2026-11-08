from feeder_settings import load
SETTINGS=load()
import sqlite3,pathlib,time,uuid,json,datetime as dt
from zoneinfo import ZoneInfo
PATH=pathlib.Path('/config/.storage/birdfeeder.sqlite3')
CAM=SETTINGS['camera_id']
def uid():return str(uuid.uuid4())
def connect():
 c=sqlite3.connect(PATH,timeout=30);c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA busy_timeout=30000');return c
def visit():
 with connect() as c:
  c.execute("INSERT INTO visits(id,camera_id,started_at,source) VALUES (?,?,?,?)",(uid(),CAM,time.time(),'onvif_motion'))
def end_visit(reason='motion_off'):
 with connect() as c:c.execute('UPDATE visits SET ended_at=?,end_reason=?,updated_at=? WHERE camera_id=? AND ended_at IS NULL AND end_reason IS NULL',(time.time(),reason,time.time(),CAM))
def clip(path,duration,started=None):
 now=time.time();started=started or now-duration;ident=uid()
 with connect() as c:
  c.execute("INSERT INTO clips(id,camera_id,started_at,ended_at,duration_seconds,size_bytes,local_path,path,status,expires_at) VALUES (?,?,?,?,?,?,?,?,?,?)",(ident,CAM,started,now,duration,pathlib.Path(path).stat().st_size,path,path,'ready',now+86400))
  c.execute('INSERT INTO visit_clips(id,visit_id,clip_id) SELECT lower(hex(randomblob(16))),id,? FROM visits WHERE camera_id=? AND started_at<=? AND (ended_at>=? OR (ended_at IS NULL AND end_reason IS NULL))',(ident,CAM,now,started))
 return ident
def sent(path,message_id=None):
 with connect() as c:
  row=c.execute('SELECT id FROM clips WHERE path=?',(path,)).fetchone()
  if not row:return
  c.execute('UPDATE clips SET sent=1,updated_at=? WHERE id=?',(time.time(),row[0]))
  if message_id is not None:
   chat=json.load(open('/config/.storage/tapo-feeder-telegram.json'))['chat_id']
   c.execute('INSERT INTO telegram_messages(id,clip_id,chat_id,message_id,published_at,status) VALUES (?,?,?,?,?,?)',(uid(),row[0],str(chat),message_id,time.time(),'sent'))
def mark_deleted(path):
 with connect() as c:c.execute('UPDATE clips SET local_path=NULL,deleted_at=?,updated_at=? WHERE path=?',(time.time(),time.time(),str(path)))
def day_record(day,start,end):
 cfg=json.load(open('/config/.storage/tapo-feeder-location.json'));now=time.time()
 with connect() as c:c.execute('INSERT OR IGNORE INTO observation_days(id,camera_id,local_date,dawn_at,dusk_at,report_due_at,latitude,longitude,timezone,twilight_depression) VALUES (?,?,?,?,?,?,?,?,?,?)',(uid(),CAM,str(day),start.timestamp(),end.timestamp(),end.timestamp()+900,cfg['latitude'],cfg['longitude'],SETTINGS['timezone'],6))
def report_sent(day):
 with connect() as c:c.execute('UPDATE observation_days SET report_sent_at=?,updated_at=? WHERE camera_id=? AND local_date=?',(time.time(),time.time(),CAM,str(day)))
def session_start():
 now=time.time()
 with connect() as c:
  row=c.execute('SELECT id FROM collection_sessions WHERE camera_id=? AND ended_at IS NULL',(CAM,)).fetchone()
  if row:return
  c.execute('INSERT INTO collection_sessions(id,camera_id,started_at,last_heartbeat_at) VALUES (?,?,?,?)',(uid(),CAM,now,now))
def heartbeat():
 with connect() as c:c.execute('UPDATE collection_sessions SET last_heartbeat_at=?,updated_at=? WHERE camera_id=? AND ended_at IS NULL',(time.time(),time.time(),CAM))
def session_end(reason='disconnected'):
 with connect() as c:c.execute('UPDATE collection_sessions SET ended_at=?,end_reason=?,updated_at=? WHERE camera_id=? AND ended_at IS NULL',(time.time(),reason,time.time(),CAM))
