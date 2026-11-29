import feeder_db
from visit_groups import groups_from_db
from feeder_settings import load
SETTINGS=load()
from astral import Observer
from astral.sun import dawn,dusk
import asyncio,collections,datetime as dt,json,os,pathlib,shutil,sqlite3,sys,time,threading,fcntl
from zoneinfo import ZoneInfo
from telegram import Bot
from telegram.request import HTTPXRequest
ROOT=pathlib.Path('/config/telegram_videos/tapo_feeder');ARCH=ROOT/'daily';ARCH.mkdir(parents=True,exist_ok=True,mode=0o700)
DB=feeder_db.PATH;TZ=ZoneInfo(SETTINGS['timezone'])
def db():return feeder_db.connect()
def visit():feeder_db.visit()
def archive(path,duration,started=None):
 ts=time.time();dest=ARCH/(str(time.time_ns())+'.mp4');shutil.copy2(path,dest);dest.chmod(0o600)
 feeder_db.clip(str(dest),duration,started)
 return str(dest)
def sent(path,message_id=None):feeder_db.sent(path,message_id)
def config():
 es=json.load(open('/config/.storage/core.config_entries'))['data']['entries'];old=next(e['data'] for e in es if e['domain']=='telegram_bot' and e['data'].get('proxy_url'));return old
def report_html(text):
 import html,re
 lines=[]
 for line in text.splitlines():
  safe=html.escape(line)
  if line.startswith(('🐦 Итоги ','🐦 Кто прилетал сегодня','🌤 Активность в течение светового дня')):safe='<b>'+safe+'</b>'
  elif re.match(r'^.+ — \d+ визитов$',line) and not line.startswith(('📈','Утро','День','Вечер')):
   name,rest=safe.split(' — ',1);safe='<b>'+name+'</b> — '+rest
  elif line.startswith('🔎 Вид определён в '):safe=re.sub(r'(\d+% обработанных визитов)',r'<b>\1</b>',safe)
  elif line.startswith(('Визитов к кормушке:','Видеороликов:','Общая длительность записей:')):
   label,value=safe.split(': ',1);safe=label+': <b>'+value+'</b>'
  lines.append(safe)
 return '\n'.join(lines)

async def sendtext(text,error=False):
 old=config();new=json.load(open('/config/.storage/tapo-feeder-telegram.json'));token=old['api_key'] if error else new['token'];chat=SETTINGS['error_chat_id'] if error else new['chat_id']
 async with Bot(token,request=HTTPXRequest(proxy=old['proxy_url'],connect_timeout=15,read_timeout=45,write_timeout=45)) as b:return (await b.send_message(chat,text if error else report_html(text),parse_mode=None if error else 'HTML')).message_id
async def edittext(text,message_id):
 old=config();new=json.load(open('/config/.storage/tapo-feeder-telegram.json'))
 async with Bot(new['token'],request=HTTPXRequest(proxy=old['proxy_url'],connect_timeout=15,read_timeout=45,write_timeout=45)) as b:
  await b.edit_message_text(chat_id=new['chat_id'],message_id=message_id,text=report_html(text),parse_mode='HTML')
 return message_id
def alert(kind):
 try:asyncio.run(asyncio.wait_for(sendtext('Фотокормушка: ошибка '+kind+'. Проверьте контроллер.',True),60))
 except Exception as e:print('ALERT_FAILED',type(e).__name__,flush=True)
def error(kind):threading.Thread(target=alert,args=(kind,),daemon=True).start()
def cleanup(cutoff=None):
 cutoff=time.time()-86400 if cutoff is None else cutoff
 for p in ARCH.glob('*.mp4'):
  if p.stat().st_mtime<=cutoff:p.unlink();feeder_db.mark_deleted(p)
 p=ROOT/'latest.mp4'
 if p.exists() and p.stat().st_mtime<time.time()-86400:p.unlink()
def daylight(day):
 cfg=json.load(open('/config/.storage/tapo-feeder-location.json'))
 obs=Observer(latitude=cfg['latitude'],longitude=cfg['longitude'],elevation=0)
 a,b=dawn(obs,date=day,depression=6,tzinfo=TZ),dusk(obs,date=day,depression=6,tzinfo=TZ)
 feeder_db.day_record(day,a,b)
 return a,b
def extra_metrics(vis,start,end,since,now,groups):
 lines=[]
 gaps=[(prev['ended_at'],nxt['started_at']) for prev,nxt in zip(groups,groups[1:]) if prev.get('ended_at') is not None and nxt['started_at']>prev['ended_at']]
 if gaps:
  left,right=max(gaps,key=lambda pair:pair[1]-pair[0]);seconds=round(right-left)
  duration=(f'{seconds//3600} ч {(seconds%3600)//60} мин' if seconds>=3600 else f'{seconds//60} мин {seconds%60:02d} сек')
  clock=lambda t:dt.datetime.fromtimestamp(t,TZ).strftime('%H:%M')
  lines.append(f'⏳ Самый долгий перерыв между визитами: {duration} ({clock(left)}–{clock(right)})')
 else:lines.append('⏳ Самый долгий перерыв между визитами: недостаточно визитов для расчёта')
 prev_start,prev_end=daylight(start.date()-dt.timedelta(days=1))
 if since<=prev_start.timestamp() and now>=end:
  with db() as c:previous=len(groups_from_db(c,prev_start.timestamp(),prev_end.timestamp()))
  delta=len(vis)-previous
  if previous:
   if delta==0:comparison=f'столько же, сколько вчера ({previous})'
   else:comparison=f'на {abs(delta)} '+('больше' if delta>0 else 'меньше')+f' ({delta/previous:+.0%}); вчера — {previous}'
  else:comparison=f'вчера — 0, сегодня — {len(vis)}'
  lines.append('🔄 По сравнению со вчера: '+comparison)
 else:lines.append('🔄 Сравнение со вчера: появится после двух полных дней наблюдений')
 span=(end-start)/3;bounds=[start,start+span,start+span*2,end]
 lines.append('🌤 Активность в течение светового дня:')
 for i,label in enumerate(['Утро','День','Вечер']):
  n=sum(bounds[i].timestamp()<=t<bounds[i+1].timestamp() for t in vis);share=f' — {n/len(vis):.0%}' if vis else ''
  lines.append(f'{label} ({bounds[i]:%H:%M}–{bounds[i+1]:%H:%M}): {n} визитов'+share)
 return '\n\n'+'\n'.join(lines)
def report(test=False,refresh_existing=False,preview=False,day=None):
 now=dt.datetime.now(TZ);start,end=daylight(dt.date.fromisoformat(day) if day else now.date());due=end+dt.timedelta(minutes=15)
 if not test and not preview and now<due:return
 key='civil:'+end.date().isoformat()
 with db() as c:
  existing=c.execute('SELECT message_id FROM reports WHERE period=?',(key,)).fetchone()
  if refresh_existing and not existing:raise ValueError('Existing report required')
  if not test and existing and not refresh_existing and not preview:return
  if not test and not refresh_existing and not preview:
   attempt=c.execute('SELECT v FROM meta WHERE k=?',('attempt:'+key,)).fetchone()
   if attempt and time.time()-float(attempt[0])<900:return
  since=float(c.execute('SELECT v FROM meta WHERE k=?',('started',)).fetchone()[0])
  stop=min(end,now)
  groups=groups_from_db(c,start.timestamp(),stop.timestamp());vis=[g['started_at'] for g in groups]
  clips=list(c.execute('SELECT duration,sent FROM clips WHERE ts-duration>=? AND ts-duration<?',(start.timestamp(),stop.timestamp())))
 head=('🧪 Тестовый отчёт\n' if test else '')+'🐦 Итоги '+end.strftime('%d.%m.%Y')
 seconds=round((end-start).total_seconds());span=f'{seconds//3600} ч {(seconds%3600)//60:02d} мин'
 text=head+f'\n\n🌤 Период наблюдений: {start:%H:%M}–{end:%H:%M} МСК\nПродолжительность светового дня: {span}'
 if not vis:text+='\n\n🐦 Сегодня визитов к кормушке не зафиксировано. Ждём пернатых гостей!'
 else:
  hours=collections.Counter(dt.datetime.fromtimestamp(t,TZ).replace(minute=0,second=0,microsecond=0) for t in vis)
  peak,count=max(hours.items(),key=lambda x:x[1]);total=round(sum(r[0] for r in clips));longest=round(max((r[0] for r in clips),default=0));clock=lambda t:dt.datetime.fromtimestamp(t,TZ).strftime('%H:%M')
  text+=f'\n\nВизитов к кормушке: {len(vis)}\nВидеороликов: {sum(r[1] for r in clips)}\nОбщая длительность записей: {total//60} мин {total%60:02d} сек\n\n🌅 Первый визит: {clock(vis[0])}\n🌇 Последний визит: {clock(vis[-1])}\n📈 Самый оживлённый час: {peak:%H:%M}–{peak+dt.timedelta(hours=1):%H:%M} — {count} визитов\n🎬 Самый длинный визит на видео: {longest} секунд'
 text+=extra_metrics(vis,start,end,since,now,groups)
 from feeder_temperature import report_line
 with db() as c:text+=report_line(c,start.timestamp(),stop.timestamp())
 from feeder_bioclip import report_line as species_report_line
 with db() as c:text+=species_report_line(c,start.timestamp(),stop.timestamp())
 if since>start.timestamp():text+='\n\nСтатистика собирается с '+dt.datetime.fromtimestamp(since,TZ).strftime('%d.%m, %H:%M')+'.'
 if test and now<end:text+='\nСветовой день ещё не завершён; данные на '+now.strftime('%H:%M')+'.'
 if SETTINGS['site_url']:text+=f"\n\n📊 Статистика и визиты за день:\n{SETTINGS['site_url'].rstrip('/')}/#/day/{end.date().isoformat()}"
 if preview:
  print(text,flush=True);return text
 if refresh_existing:
  mid=asyncio.run(asyncio.wait_for(edittext(text,existing[0]),75));print('REPORT_UPDATED',mid,'VISITS',len(vis),flush=True);return text
 if not test:
  with db() as c:c.execute('INSERT OR REPLACE INTO meta VALUES (?,?)',('attempt:'+key,str(time.time())))
 mid=asyncio.run(asyncio.wait_for(sendtext(text),75));print('REPORT_SENT',mid,'VISITS',len(vis),'CLIPS',len(clips),flush=True)
 if not test:
  with db() as c:c.execute('INSERT INTO reports VALUES (?,?)',(key,mid))
  feeder_db.report_sent(end.date())
  # Video retention is age-based; the report does not shorten it.
if __name__=='__main__':
 l=open(ROOT/'report.lock','w');fcntl.flock(l,fcntl.LOCK_EX|fcntl.LOCK_NB)
 try:
  if '--cleanup' in sys.argv:cleanup()
  else:report('--test' in sys.argv,'--refresh-existing' in sys.argv,'--preview' in sys.argv,next((a.split('=',1)[1] for a in sys.argv if a.startswith('--date=')),None))
 except Exception as e:
  if '--preview' in sys.argv:print('REPORT_PREVIEW_FAILED',type(e).__name__)
  else:alert('отчёта/очистки: '+type(e).__name__)
  raise SystemExit(1)
