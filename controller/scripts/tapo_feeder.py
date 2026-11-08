#!/usr/bin/env python3
import asyncio,json,os,pathlib,threading,time,sys,fcntl
from urllib.parse import quote
import paho.mqtt.client as mqtt
from telegram import Bot
from telegram.request import HTTPXRequest
from motion_clip_common import record
from feeder_settings import load
SETTINGS=load()
import tapo_feeder_stats as stats
folder=pathlib.Path('/config/telegram_videos/tapo_feeder');folder.mkdir(parents=True,exist_ok=True,mode=0o700)
lock=open(folder/'worker.lock','w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
busy=threading.Lock();active=False;last_event=0.;last_start=0.
def status(**kw):
 p=folder/'status.tmp';p.write_text(json.dumps(dict(time=time.time(),**kw)));p.chmod(0o600);p.replace(folder/'status.json')
def entries():return json.load(open('/config/.storage/core.config_entries'))['data']['entries']
def pulse():
 heartbeat_at=0
 while True:
  if time.monotonic()-heartbeat_at>60:stats.feeder_db.heartbeat();heartbeat_at=time.monotonic()
  now=time.monotonic();p=folder/'motion-live.tmp';p.write_text(json.dumps({'observed':now,'last_motion':now if active and now-last_event<75 else 0}));p.replace(folder/'motion-live.json');time.sleep(.5)
async def send(path,test):
 c=json.load(open('/config/.storage/tapo-feeder-telegram.json'));proxy=next(e['data']['proxy_url'] for e in entries() if e['domain']=='telegram_bot' and e['data'].get('proxy_url'))
 async with Bot(c['token'],request=HTTPXRequest(proxy=proxy,connect_timeout=20,read_timeout=180,write_timeout=180)) as b:
  with open(path,'rb') as f:m=await b.send_video(c['chat_id'],f,supports_streaming=True,read_timeout=180,write_timeout=180)
 return m.message_id
def job(test=False):
 global last_start
 if not busy.acquire(False):return
 try:
  capture_started=time.time();last_start=time.monotonic();status(state='recording')
  d=next(e['data'] for e in entries() if e['domain']=='onvif' and e['data'].get('host')==SETTINGS['camera_host'])
  url='rtsp://'+quote(d['username'],safe='')+':'+quote(d['password'],safe='')+'@'+SETTINGS['camera_host']+':554'+SETTINGS['rtsp_path']
  tmp=folder/'latest.partial.mp4';final=folder/'latest.mp4'
  cmd=['ffmpeg','-hide_banner','-loglevel','error','-y','-rtsp_transport','tcp','-use_wallclock_as_timestamps','1','-fflags','+genpts+discardcorrupt','-i',url,'-t','60','-vf','fps=15','-map','0:v:0','-map','0:a:0?','-c:v','libx264','-preset','ultrafast','-crf','24','-threads','2','-pix_fmt','yuv420p','-c:a','aac','-b:a','64k','-movflags','+faststart',str(tmp)]
  r=record(cmd,folder,tmp,final);archived=stats.archive(final,r['duration'],capture_started);status(state='sending',**r)
  mid=asyncio.run(asyncio.wait_for(send(final,test),210));stats.sent(archived,mid);status(state='sent',message_id=mid,**r);print('VIDEO_SENT',mid,r['duration'],flush=True)
 except Exception as e:stats.error(type(e).__name__);status(state='error',error=type(e).__name__);print('JOB_ERROR',type(e).__name__,flush=True)
 finally:busy.release()
def message(c,u,m):
 global active,last_event
 if m.retain:return
 state=m.payload.decode();was_active=active;last_event=time.monotonic();active=state=='on'
 if active and not was_active:stats.visit()
 if not active and was_active:stats.feeder_db.end_visit(state)
 if active and last_event-last_start>=60:threading.Thread(target=job,daemon=True).start()
if '--test' in sys.argv:job(True);sys.exit()
threading.Thread(target=pulse,daemon=True).start()
c=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='tapo-feeder-recorder')
def connected(c,u,f,rc,p):
 stats.feeder_db.session_start();c.subscribe(SETTINGS['mqtt_topic'],qos=1)
def disconnected(c,u,flags,reason,properties):stats.feeder_db.session_end('mqtt_disconnected')
c.on_disconnect=disconnected
c.on_connect=connected;c.on_message=message;c.connect(SETTINGS['mqtt_host'],int(SETTINGS['mqtt_port']),60);status(state='waiting');c.loop_forever()
