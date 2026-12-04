"""Publish one introduction per newly identified species using its Telegram video."""
import asyncio,datetime as dt,fcntl,html,json,sqlite3,time
from pathlib import Path
from zoneinfo import ZoneInfo
DB=Path('/config/.storage/birdfeeder.sqlite3')
CATALOG=Path('/config/scripts/species_descriptions.ru.json')
PREFIX='new-species:'

def discoveries(c):
 c.row_factory=sqlite3.Row
 return c.execute("""SELECT s.id species_id,s.scientific_name,s.russian_name,v.id visit_id,v.started_at,a.analyzed_at
 FROM visits v JOIN ai_analyses a ON a.id=v.latest_ai_analysis_id
 JOIN bird_observations b ON b.analysis_id=a.id JOIN species s ON s.id=b.species_id
 WHERE a.status='identified' AND s.scientific_name <> ?
 ORDER BY v.started_at,v.id,s.id""", ('Passer sp',)).fetchall()

def initialize(c,now):
 if c.execute('SELECT 1 FROM meta WHERE k=?',(PREFIX+'initialized',)).fetchone():return False
 for row in discoveries(c):
  c.execute('INSERT OR IGNORE INTO meta VALUES(?,?)',(PREFIX+row['species_id'],json.dumps({'status':'baseline','at':now})))
 c.execute('INSERT INTO meta VALUES(?,?)',(PREFIX+'initialized',str(now)))
 return True

def candidates(c):
 seen=set();out=[]
 for row in discoveries(c):
  sid=row['species_id']
  if sid in seen:continue
  seen.add(sid)
  state=c.execute('SELECT v FROM meta WHERE k=?',(PREFIX+sid,)).fetchone()
  if state:
   value=json.loads(state[0])
   if value['status']!='retry' or time.time()-value['at']<900:continue
  out.append(dict(row))
 return out

def video_message(c,visit):
 # Search the complete derived visit, keeping its first linked published video.
 from visit_groups import group_visits
 stamp=dt.datetime.fromtimestamp(visit['started_at'],ZoneInfo('Europe/Moscow'))
 lo=stamp.replace(hour=0,minute=0,second=0,microsecond=0).timestamp();hi=lo+86400
 raw=[dict(r) for r in c.execute('SELECT * FROM visits WHERE started_at>=? AND started_at<?',(lo,hi))]
 windows=[dict(r) for r in c.execute('SELECT * FROM observation_days WHERE local_date=?',(stamp.date().isoformat(),))]
 group=next(g for g in group_visits(raw,windows,now=time.time()) if visit['visit_id'] in g['raw_event_ids'])
 ids=group['raw_event_ids'];marks=','.join('?' for _ in ids)
 row=c.execute(f"SELECT t.chat_id,t.message_id FROM visit_clips vc JOIN clips cl ON cl.id=vc.clip_id JOIN telegram_messages t ON t.clip_id=vc.clip_id WHERE vc.visit_id IN ({marks}) AND t.status='sent' AND t.message_id IS NOT NULL ORDER BY cl.started_at,t.published_at LIMIT 1",ids).fetchone()
 return dict(row) if row else None

def caption(visit,entry,total,temperature=None):
 esc=html.escape;at=dt.datetime.fromtimestamp(visit['started_at'],ZoneInfo('Europe/Moscow'))
 lines=['✨ <b>Новый гость у кормушки!</b>','',f'Впервые у кормушки — <b>{esc(entry["name"])}</b> 🐦','',f'Первый визит — <b>{at:%d.%m.%Y} в {at:%H:%M} МСК</b>.']
 if temperature is not None:lines.append(f'Температура возле кормушки: <b>{temperature:+.1f} °C</b>.')
 lines.extend(['',esc(entry['introduction']),'',esc(entry['behavior']),'','💡 '+esc(entry['fact']),'',f'Уже <b>{total} видов</b> в нашей истории наблюдений!'])
 return '\n'.join(lines)

async def publish(message,text):
 from telegram import Bot
 from telegram.request import HTTPXRequest
 import tapo_feeder_stats as daily
 cfg=json.load(open('/config/.storage/tapo-feeder-telegram.json'));old=daily.config()
 async with Bot(cfg['token'],request=HTTPXRequest(proxy=old['proxy_url'],connect_timeout=20,read_timeout=60,write_timeout=60)) as bot:
  # Telegram copies the existing media; the video need not remain on WB.
  if len(html.unescape(__import__('re').sub('<[^>]*>','',text)).encode('utf-16-le'))//2<=1024:
   result=await bot.copy_message(chat_id=cfg['chat_id'],from_chat_id=message['chat_id'],message_id=message['message_id'],caption=text,parse_mode='HTML')
   return result.message_id
  # Longer descriptions remain one post: media with first paragraph, full text as reply.
  result=await bot.copy_message(chat_id=cfg['chat_id'],from_chat_id=message['chat_id'],message_id=message['message_id'],caption='✨ Новый гость у кормушки!',parse_mode=None)
  try:
   await bot.send_message(chat_id=cfg['chat_id'],text=text,parse_mode='HTML',reply_to_message_id=result.message_id)
  except Exception:
   # Preserve copied message identity before notifying the administrator.
   raise PartialPublication(result.message_id)
  return result.message_id

class PartialPublication(Exception):
 pass

def main(preview=False,init_only=False):
 from feeder_review_store import CONFIG as review_config
 if review_config.exists() and not preview and not init_only:
  print('NEW_SPECIES_DELEGATED_TO_OWNER_REVIEW',flush=True)
  return
 lock=open('/config/.storage/feeder-new-species.lock','w')
 try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:return
 c=sqlite3.connect(DB,timeout=20);c.row_factory=sqlite3.Row
 catalog={r['scientific_name']:r for r in json.loads(CATALOG.read_text())['species']}
 if not preview:
  with c:created=initialize(c,time.time())
  if created:print('NEW_SPECIES_BASELINE_CREATED',flush=True)
 if init_only:c.close();return
 for visit in candidates(c):
  entry=catalog.get(visit['scientific_name'])
  if entry is None:raise ValueError('Missing species description')
  message=video_message(c,visit)
  if not message:
   print('NEW_SPECIES_WAIT_VIDEO',visit['scientific_name'],flush=True);continue
  total=len({r['species_id'] for r in discoveries(c)})
  measurement=c.execute("SELECT t.temperature_c FROM visits v JOIN temperature_measurements t ON t.id=v.temperature_measurement_id WHERE v.id=? AND t.status='valid' AND v.started_at-t.observed_at BETWEEN 0 AND 600",(visit['visit_id'],)).fetchone()
  text=caption(visit,entry,total,measurement[0] if measurement else None)
  if preview:print(text,flush=True);continue
  key=PREFIX+visit['species_id'];claim={'status':'sending','at':time.time(),'visit_id':visit['visit_id']}
  with c:c.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',(key,json.dumps(claim)))
  try:
   mid=asyncio.run(publish(message,text))
  except Exception as exc:
   from telegram.error import BadRequest,RetryAfter
   claim['status']='retry' if isinstance(exc,(BadRequest,RetryAfter)) else 'uncertain'
   if isinstance(exc,PartialPublication):claim['message_id']=exc.args[0]
   with c:c.execute('UPDATE meta SET v=? WHERE k=?',(json.dumps(claim),key))
   raise
  claim.update(status='sent',message_id=mid)
  with c:c.execute('UPDATE meta SET v=? WHERE k=?',(json.dumps(claim),key))
  print('NEW_SPECIES_SENT',visit['scientific_name'],mid,flush=True)
  break
 c.close()

if __name__=='__main__':
 import sys
 try:main('--preview' in sys.argv,'--initialize' in sys.argv)
 except Exception as exc:
  print('NEW_SPECIES_FAILED',type(exc).__name__,flush=True)
  if '--preview' not in sys.argv:
   try:
    stamp=Path('/config/.storage/feeder-new-species-alert.json')
    last=json.loads(stamp.read_text()).get('at',0) if stamp.exists() else 0
    if time.time()-last>3600:
     from tapo_feeder_stats import alert
     alert('поста о новом виде: '+type(exc).__name__)
     stamp.write_text(json.dumps({'at':time.time()}));stamp.chmod(0o600)
   except Exception:pass
  raise SystemExit(1)
