"""Weekly summary; no camera access. Importing this module has no side effects."""
import datetime as dt
import html
import sqlite3
from collections import Counter
from zoneinfo import ZoneInfo
from visit_groups import group_visits

TZ=ZoneInfo('Europe/Moscow')
FIRST_WEEK=dt.date(2026,11,9)
VERSIONS=('bioclip-v2-grouped-20261109','bioclip-v3-verified-20261109','bioclip-v4-detail-20261110')

def week_due(sunday,dusk):
 evening=dt.datetime.combine(sunday,dt.time(20),TZ)
 return dusk+dt.timedelta(hours=1) if dusk>evening else evening

def candidate_week(now):
 sunday=now.date()-dt.timedelta(days=(now.weekday()+1)%7)
 return sunday-dt.timedelta(days=6),sunday

def summarize(c,start,windows):
 end=start+dt.timedelta(days=7)
 lo=dt.datetime.combine(start,dt.time(),TZ).timestamp();hi=dt.datetime.combine(end,dt.time(),TZ).timestamp()
 c.row_factory=sqlite3.Row
 raw=[dict(r) for r in c.execute('SELECT * FROM visits WHERE started_at>=? AND started_at<? ORDER BY started_at,id',(lo,hi))]
 groups=group_visits(raw,windows,now=hi+60)
 windows_by_date={r['local_date']:r for r in windows}
 groups=[g for g in groups if (w:=windows_by_date.get(dt.datetime.fromtimestamp(g['started_at'],TZ).date().isoformat())) and w['dawn_at']<=g['started_at']<w['dusk_at']]
 latest={r['id']:r['latest_ai_analysis_id'] for r in raw}
 analyses={r['id']:dict(r) for r in c.execute('SELECT id,status,model_version,analyzed_at FROM ai_analyses')}
 obs={};names={}
 for r in c.execute('SELECT b.analysis_id,s.id,s.russian_name FROM bird_observations b JOIN species s ON s.id=b.species_id'):
  obs.setdefault(r[0],set()).add(r[1]);names[r[1]]=r[2]
 counts=Counter();identified=unknown=0
 for g in groups:
  results=[analyses[latest[i]] for i in g['raw_event_ids'] if latest.get(i) in analyses]
  modern=[r for r in results if r['model_version'] in VERSIONS]
  if modern:results=[max(modern,key=lambda r:(VERSIONS.index(r['model_version']),r['analyzed_at'] or 0))]
  taxa=set().union(*(obs.get(r['id'],set()) for r in results if r['status']=='identified')) if results else set()
  if taxa:identified+=1;counts.update(taxa)
  elif any(r['status']=='unknown' for r in results):unknown+=1
 daily=Counter(dt.datetime.fromtimestamp(g['started_at'],TZ).date() for g in groups)
 hours=Counter(dt.datetime.fromtimestamp(g['started_at'],TZ).hour for g in groups)
 temps=[]
 for w in windows:
  temps.extend(r[0] for r in c.execute("SELECT temperature_c FROM temperature_measurements WHERE observed_at>=? AND observed_at<? AND status='valid' AND temperature_c IS NOT NULL",(w['dawn_at'],w['dusk_at'])))
 # New species require an earlier history; the first observed week is not a discovery baseline.
 earlier=c.execute('SELECT MIN(started_at) FROM visits').fetchone()[0]
 first_seen={r[0]:r[1] for r in c.execute("SELECT b.species_id,MIN(v.started_at) FROM visits v JOIN ai_analyses a ON a.id=v.latest_ai_analysis_id JOIN bird_observations b ON b.analysis_id=a.id WHERE a.status='identified' GROUP BY b.species_id")}
 new=[(names[sid],first_seen[sid]) for sid in counts if earlier is not None and earlier<lo and lo<=first_seen.get(sid,0)<hi]
 return dict(total=len(groups),groups=groups,counts=counts,names=names,identified=identified,unknown=unknown,daily=daily,hours=hours,temps=temps,new=new)

def format_report(start,result,previous,site_url,partial=False,comparable=False):
 end=start+dt.timedelta(days=6);r=result;esc=html.escape
 lines=[f'🐦 <b>Неделя у кормушки · {start:%d.%m}–{end:%d.%m.%Y}</b>','',f'За неделю — <b>{r["total"]} визитов</b>']
 n=len(r['counts']);word='вид' if n%10==1 and n%100!=11 else 'вида' if n%10 in (2,3,4) and n%100 not in (12,13,14) else 'видов'
 lines.extend([f'В гостях замечено <b>{n} {word} птиц</b>','','<b>Кто прилетал</b>'])
 short={'Обыкновенная лазоревка':'Лазоревка','Обыкновенный поползень':'Поползень'}
 lines.extend(f'{esc(short.get(r["names"][sid],r["names"][sid]))} — {count} визитов' for sid,count in r['counts'].most_common())
 if not n:lines.append('Виды пока не определены.')
 for name,at in r['new']:
  stamp=dt.datetime.fromtimestamp(at,TZ);lines.extend(['',f'✨ <b>Новый гость недели — {esc(short.get(name,name))}!</b>',f'Первое распознанное появление: {stamp:%d.%m} в {stamp:%H:%M}.'])
 if r['groups']:
  day,count=max(r['daily'].items(),key=lambda x:x[1]);hour,count_hour=max(r['hours'].items(),key=lambda x:x[1])
  early=min(r['groups'],key=lambda g:dt.datetime.fromtimestamp(g['started_at'],TZ).time());late=max(r['groups'],key=lambda g:dt.datetime.fromtimestamp(g['started_at'],TZ).time())
  e=dt.datetime.fromtimestamp(early['started_at'],TZ);l=dt.datetime.fromtimestamp(late['started_at'],TZ)
  weekdays=('понедельник','вторник','среда','четверг','пятница','суббота','воскресенье')
  lines.extend(['',f'📈 Самый активный день — <b>{weekdays[day.weekday()]}, {count} визитов</b>',f'🕘 Любимое время гостей — <b>{hour:02d}:00–{hour+1:02d}:00</b>',f'🌅 Самый ранний гость — <b>{e:%H:%M}, {e:%d.%m}</b>',f'🌇 Самый поздний гость — <b>{l:%H:%M}, {l:%d.%m}</b>'])
 if r['temps']:lines.extend(['',f'🌡 Температура за неделю: <b>{min(r["temps"]):+.1f}…{max(r["temps"]):+.1f} °C</b>'])
 if comparable and previous['total']:
  change=(r['total']-previous['total'])/previous['total']*100
  lines.extend(['',f'🔄 Визитов на <b>{abs(change):.0f}% '+('больше' if change>0 else 'меньше')+'</b>, чем за прошлую неделю.' if change else '🔄 Столько же визитов, сколько за прошлую неделю.'])
 else:lines.extend(['','🔄 Сравнение появится после двух полных недель наблюдений.'])
 processed=r['identified']+r['unknown']
 if processed:lines.extend(['',f'🔎 Вид определён в <b>{r["identified"]/processed:.0%} обработанных визитов</b>.'])
 if partial:lines.extend(['','Наблюдения за неделю неполные.'])
 if site_url:lines.extend(['',f'📊 <a href="{esc(site_url.rstrip("/")+"/#/activity/week/"+start.isoformat(),quote=True)}">Вся статистика за неделю</a>'])
 return '\n'.join(lines)

def complete(c,windows):
 sessions=c.execute('SELECT started_at,COALESCE(ended_at,last_heartbeat_at) FROM collection_sessions').fetchall()
 for w in windows:
  a,b=w['dawn_at'],w['dusk_at'];intervals=sorted((max(a,x),min(b,y)) for x,y in sessions if y is not None and x<b and y>a);covered=0;right=a
  for x,y in intervals:
   if y>right:covered+=y-max(right,x);right=y
  if b-a-covered>90:return False
 return True

def main(preview=False,date=None):
 import asyncio,fcntl,json,pathlib,time
 from astral import Observer
 from astral.sun import dawn,dusk
 import tapo_feeder_stats as daily
 now=dt.datetime.now(TZ);start,sunday=candidate_week(now)
 if date:
  start=dt.date.fromisoformat(date)
  if start.weekday()!=0:raise ValueError('Week must start on Monday')
  sunday=start+dt.timedelta(days=6)
 if start<FIRST_WEEK:return
 cfg=json.load(open('/config/.storage/tapo-feeder-location.json'));observer=Observer(latitude=cfg['latitude'],longitude=cfg['longitude'])
 def windows_for(monday):
  out=[]
  for n in range(7):
   day=monday+dt.timedelta(days=n);out.append({'local_date':day.isoformat(),'dawn_at':dawn(observer,date=day,depression=6,tzinfo=TZ).timestamp(),'dusk_at':dusk(observer,date=day,depression=6,tzinfo=TZ).timestamp()})
  return out
 current=windows_for(start);due=week_due(sunday,dt.datetime.fromtimestamp(current[-1]['dusk_at'],TZ))
 if not preview and now<due:return
 lock=open('/config/telegram_videos/tapo_feeder/weekly-report.lock','w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 key='weekly:'+start.isoformat()
 with daily.db() as c:
  if not preview:
   if c.execute('SELECT 1 FROM reports WHERE period=?',(key,)).fetchone():return
   last=c.execute('SELECT v FROM meta WHERE k=?',('attempt:'+key,)).fetchone()
   if last and time.time()-float(last[0])<900:return
  # Keep summary and coverage on one consistent snapshot.
  c.execute('BEGIN');previous_windows=windows_for(start-dt.timedelta(days=7));r=summarize(c,start,current);previous=summarize(c,start-dt.timedelta(days=7),previous_windows)
  text=format_report(start,r,previous,getattr(daily,'SETTINGS',{}).get('site_url') or 'https://feeder.80.85.154.237.sslip.io:8443',not complete(c,current),complete(c,current) and complete(c,previous_windows))
 if preview:print(text,flush=True);print('DUE',due.isoformat(),flush=True);return
 with daily.db() as c:c.execute('INSERT OR REPLACE INTO meta VALUES (?,?)',('attempt:'+key,str(time.time())))
 # Existing sender formats plain text; this report already contains safe HTML.
 old_formatter=daily.report_html
 try:
  daily.report_html=lambda value:value
  mid=asyncio.run(asyncio.wait_for(daily.sendtext(text),75))
 finally:daily.report_html=old_formatter
 with daily.db() as c:c.execute('INSERT INTO reports VALUES (?,?)',(key,mid))
 print('WEEKLY_REPORT_SENT',start,mid,flush=True)

if __name__=='__main__':
 import sys
 preview='--preview' in sys.argv
 try:main(preview,next((a.split('=',1)[1] for a in sys.argv if a.startswith('--date=')),None))
 except Exception as exc:
  print('WEEKLY_REPORT_FAILED',type(exc).__name__,flush=True)
  if not preview:
   import tapo_feeder_stats as daily
   daily.alert('недельного отчёта: '+type(exc).__name__)
  raise SystemExit(1)
