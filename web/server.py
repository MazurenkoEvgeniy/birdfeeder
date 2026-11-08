#!/usr/bin/env python3
"""Public read-only feeder website and authenticated WB replication endpoint."""
import ai_store
import argparse, base64, datetime as dt, hmac, json, mimetypes, os, re, sqlite3, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote
from zoneinfo import ZoneInfo

TZ = ZoneInfo('Europe/Moscow')
ROOT = Path(__file__).resolve().parent
TABLES = {
 'temperature_measurements': 'id sensor_id observed_at temperature_c status'.split(),
 'cameras': 'id name timezone'.split(),
 'visits': 'id camera_id started_at ended_at source end_reason bird_detected bird_count ai_status legacy temperature_measurement_id latest_ai_analysis_id'.split(),
 'clips': 'id camera_id started_at ended_at duration_seconds status deleted_at legacy sent'.split(),
 'visit_clips': 'id visit_id clip_id'.split(),
 'telegram_messages': 'id clip_id chat_id message_id published_at status'.split(),
 'observation_days': 'id camera_id local_date dawn_at dusk_at report_due_at report_sent_at timezone'.split(),
 'collection_sessions': 'id camera_id started_at ended_at end_reason last_heartbeat_at'.split(),
 'ai_analyses': 'id visit_id model model_version status analyzed_at'.split(),
 'species': 'id russian_name scientific_name'.split(),
 'bird_observations': 'id analysis_id species_id bird_count confidence'.split(),
}

def dumps(obj):
 return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()

def connect():
 db = sqlite3.connect(DB, timeout=20)
 db.execute('PRAGMA journal_mode=WAL');db.execute('PRAGMA busy_timeout=20000')
 return db

def initialize():
 DB.parent.mkdir(parents=True, exist_ok=True)
 with connect() as c:
  c.executescript('CREATE TABLE IF NOT EXISTS records(kind TEXT,id TEXT,data TEXT,PRIMARY KEY(kind,id)); CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY,v TEXT);')

def state(c):
 return dict(c.execute('SELECT k,v FROM state'))

def replicated():
 with connect() as c:
  c.execute('BEGIN')
  rows=c.execute('SELECT kind,data FROM records').fetchall();s=state(c)
 result={k:[] for k in TABLES}
 for kind,raw in rows:
  if kind in result: result[kind].append(json.loads(raw))
 return result,s

def iso_date(value):
 date=dt.date.fromisoformat(value)
 if date.isoformat()!=value: raise ValueError('date')
 return date

def bounds(date):
 d=iso_date(date)
 return dt.datetime.combine(d,dt.time(),TZ).timestamp(),dt.datetime.combine(d+dt.timedelta(days=1),dt.time(),TZ).timestamp()

def coverage(records, start, end, now):
 if end<=start:return {'state':'not_started','seconds':0,'gap_seconds':0}
 intervals=[]
 for r in records:
  a=r.get('started_at')
  b=r.get('ended_at') or r.get('last_heartbeat_at')
  if a is not None and b is not None and b>start and a<end:intervals.append((max(start,a),min(end,b)))
 intervals.sort(); merged=[]
 for a,b in intervals:
  if b<a:continue
  if merged and a<=merged[-1][1]:merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
  else:merged.append((a,b))
 seconds=sum(b-a for a,b in merged);gap=max(0,end-start-seconds)
 return {'state':'complete' if gap<=90 else 'partial' if seconds else 'no_data','seconds':round(seconds),'gap_seconds':round(gap)}

def day_data(data,date,now,offset=0):
 midnight,next_midnight=bounds(date)
 solar=next((d for d in data['observation_days'] if d['local_date']==date),None)
 start=solar.get('dawn_at') if solar else None;end=solar.get('dusk_at') if solar else None
 known=start is not None and end is not None
 a,b=(start,end) if known else (midnight,next_midnight)
 visits=sorted((v for v in data['visits'] if a<=v['started_at']<b),key=lambda v:v['started_at'])
 clip_by_id={v['id']:v for v in data['clips']}
 links={}
 for link in data['visit_clips']:links.setdefault(link['visit_id'],[]).append(link['clip_id'])
 messages={}
 for m in data['telegram_messages']:
  if m.get('status')=='sent' and m.get('message_id') and str(m.get('chat_id','')).startswith('-100'):
   messages[m['clip_id']]={'message_id':m['message_id'],'url':'https://t.me/c/'+str(m['chat_id'])[4:]+'/'+str(m['message_id'])}
 clip_ids={k for v in visits for k in links.get(v['id'],[]) if k in clip_by_id}
 # A clip without a recovered legacy visit association still counts in its recording day.
 clip_ids.update(c['id'] for c in data['clips'] if a<=(c.get('ended_at') or c.get('started_at',0))<b)
 clips=[clip_by_id[k] for k in clip_ids]
 duration=sum(c.get('duration_seconds') or 0 for c in clips)
 periods=[]
 if known:
  step=(end-start)/3
  for i,name in enumerate(['Утро','День','Вечер']):
   lo=start+i*step;hi=start+(i+1)*step
   count=sum(lo<=v['started_at']<hi for v in visits)
   periods.append({'name':name,'start':lo,'end':hi,'count':count,'percent':round(count/len(visits)*100) if visits else 0})
 gaps=[]
 for prev,nxt in zip(visits,visits[1:]):
  pe=prev.get('ended_at')
  if pe is not None and nxt['started_at']>pe:gaps.append({'start':pe,'end':nxt['started_at'],'seconds':nxt['started_at']-pe})
 longest=max(gaps,key=lambda g:g['seconds']) if gaps else None
 hourly={str(h):0 for h in range(24)}
 for v in visits:hourly[str(dt.datetime.fromtimestamp(v['started_at'],TZ).hour)]+=1
 peak=max(hourly,key=hourly.get) if visits else None
 cov=coverage(data['collection_sessions'],a,min(b,now),now)
 if not known:cov['state']='unknown_sun'
 enriched=[]
 for v in reversed(visits):
  row={**v,'clips':[],'temperature':visit_temperature(data,v),'ai':visit_ai(data,v)}
  for cid in links.get(v['id'],[]):
   if cid in clip_by_id:row['clips'].append({**clip_by_id[cid],'telegram':messages.get(cid)})
  enriched.append(row)
 species_counts={}
 for visit in visits:
  for sp in visit_ai(data,visit)['species']:
   key=sp['id'];entry=species_counts.setdefault(key,{**sp,'visits':0});entry['visits']+=1
 return {'species_summary':sorted(species_counts.values(),key=lambda r:-r['visits']),'temperature':temperatures(data,a,b,now),'date':date,'solar':solar,'total':len(visits),'clip_count':len(clips),'published_count':sum(bool(c.get('sent')) or c['id'] in messages for c in clips),'duration_seconds':round(duration,1),'longest_clip_seconds':max((c.get('duration_seconds') or 0 for c in clips),default=0),'first_at':visits[0]['started_at'] if visits else None,'last_at':visits[-1]['started_at'] if visits else None,'periods':periods,'longest_gap':longest,'peak_hour':int(peak) if peak is not None else None,'peak_count':hourly.get(peak,0),'hourly':hourly,'coverage':cov,'finished':known and now>=end,'visits':enriched[offset:offset+50],'offset':offset,'has_more':offset+50<len(visits)}

def visit_ai(data,visit):
 rows=[a for a in data['ai_analyses'] if a['visit_id']==visit['id']]
 analysis=next((a for a in rows if a['id']==visit.get('latest_ai_analysis_id')),None) or max(rows,key=lambda a:a.get('analyzed_at') or 0,default=None)
 if not analysis:return {'status':visit.get('ai_status','pending'),'species':[]}
 taxa={s['id']:s for s in data['species']};species=[]
 for obs in data['bird_observations']:
  if obs['analysis_id']==analysis['id'] and obs.get('species_id') in taxa:
   species.append({**taxa[obs['species_id']],'score':obs.get('confidence')})
 return {'status':analysis['status'],'model':analysis.get('model'),'version':analysis.get('model_version'),'analyzed_at':analysis.get('analyzed_at'),'species':species}

def visit_temperature(data,visit):
 measurement=next((r for r in data.get('temperature_measurements',[]) if r['id']==visit.get('temperature_measurement_id')),None)
 if measurement and measurement.get('status')=='valid' and 0<=visit['started_at']-measurement['observed_at']<=600:
  return measurement
 return None

def temperatures(data,start,end,now):
 rows=sorted((r for r in data.get('temperature_measurements',[]) if start<=r['observed_at']<end),key=lambda r:r['observed_at'])
 valid=[r['temperature_c'] for r in rows if r.get('status')=='valid' and isinstance(r.get('temperature_c'),(int,float))]
 all_rows=[r for r in data.get('temperature_measurements',[]) if r['observed_at']<=now]
 last=max(all_rows,key=lambda r:r['observed_at']) if all_rows else None
 current=last if last and last.get('status')=='valid' and 0<=now-last['observed_at']<=600 else None
 expected=max(1,(min(end,now)-start)/300)
 return {'current':current,'last_attempt_at':last['observed_at'] if last else None,'min':min(valid) if valid else None,'max':max(valid) if valid else None,'average':round(sum(valid)/len(valid),2) if valid else None,'count':len(valid),'partial':len(valid)<expected*.9,'series':rows}

def calendar_data(data,month,now):
 if not re.fullmatch(r'\d{4}-\d{2}',month):raise ValueError('month')
 start=iso_date(month+'-01');today=dt.datetime.fromtimestamp(now,TZ).date();out=[]
 for n in range(31):
  date=start+dt.timedelta(days=n)
  if date.month!=start.month:break
  day=day_data(data,date.isoformat(),now)
  out.append({'date':date.isoformat(),'count':day['total'],'state':'future' if date>today else day['coverage']['state'],'has_events':bool(day['total'] or day['clip_count'])})
 return out

def hour_window(data,date,hour):
 midnight,_=bounds(date);a=midnight+hour*3600;b=a+3600
 solar=next((r for r in data['observation_days'] if r['local_date']==date),None)
 return (max(a,solar['dawn_at']),min(b,solar['dusk_at']),True) if solar else (a,b,False)

def observed_intervals(records,start,end):
 intervals=[]
 for r in records:
  a=r.get('started_at');b=r.get('ended_at') or r.get('last_heartbeat_at')
  if a is not None and b is not None and a<end and b>start:intervals.append((max(a,start),min(b,end)))
 merged=[]
 for a,b in sorted(intervals):
  if b<=a:continue
  if merged and a<=merged[-1][1]:merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
  else:merged.append((a,b))
 return merged

def activity_data(data,month,now):
 if not re.fullmatch(r'\d{4}-\d{2}',month):raise ValueError('month')
 first=iso_date(month+'-01');today=dt.datetime.fromtimestamp(now,TZ).date()
 # Bucket once rather than repeatedly scanning all visits for each cell.
 visits={};measurements={}
 for v in data['visits']:
  stamp=dt.datetime.fromtimestamp(v['started_at'],TZ)
  if stamp.strftime('%Y-%m')==month:visits.setdefault((stamp.date().isoformat(),stamp.hour),[]).append(v)
 for r in data.get('temperature_measurements',[]):
  stamp=dt.datetime.fromtimestamp(r['observed_at'],TZ)
  if stamp.strftime('%Y-%m')==month:measurements.setdefault((stamp.date().isoformat(),stamp.hour),[]).append(r)
 solar_hours=[]
 for r in data['observation_days']:
  if r['local_date'].startswith(month):
   solar_hours.extend([dt.datetime.fromtimestamp(r['dawn_at'],TZ).hour,dt.datetime.fromtimestamp(r['dusk_at']-.001,TZ).hour])
 hours=list(range(min(solar_hours),max(solar_hours)+1)) if solar_hours else list(range(7,18))
 days=[]
 for n in range(31):
  date=first+dt.timedelta(days=n)
  if date.month!=first.month:break
  ds=date.isoformat();cells=[]
  for hour in hours:
   a,b,known=hour_window(data,ds,hour)
   if date>today or a>=now:state_name='future'
   elif known and b<=a:state_name='outside'
   else:state_name='pending'
   vs=[v for v in visits.get((ds,hour),[]) if a<=v['started_at']<b]
   intervals=observed_intervals(data['collection_sessions'],a,min(b,now)) if known and state_name=='pending' else []
   seconds=sum(y-x for x,y in intervals)
   observed=sum(any(x<=v['started_at']<y for x,y in intervals) for v in vs)
   if state_name=='pending':state_name='unknown_sun' if not known else 'no_data' if seconds==0 else 'partial' if seconds<3599 else 'complete'
   values=[r['temperature_c'] for r in measurements.get((ds,hour),[]) if a<=r['observed_at']<min(b,now) and r.get('status')=='valid' and r.get('temperature_c') is not None]
   cells.append({'hour':hour,'count':len(vs),'observed_count':observed,'observed_seconds':round(seconds,1),'rate':round(observed*3600/seconds,2) if seconds>=1800 else None,'state':state_name,'temperature_average':round(sum(values)/len(values),2) if values else None,'temperature_samples':len(values)})
  days.append({'date':ds,'cells':cells})
 return {'month':month,'hours':hours,'days':days,'minimum_observation_seconds':1800}

def hour_data(data,date,hour,now,offset=0):
 a,b,known=hour_window(data,date,hour)
 subset={**data,'visits':[v for v in data['visits'] if a<=v['started_at']<b]}
 result=day_data(subset,date,now,offset)
 return {'date':date,'hour':hour,'total':result['total'],'visits':result['visits'],'offset':offset,'has_more':result['has_more'],'solar_known':known}

def trends_data(data,period,anchor,now):
 if period not in ('week','month'):raise ValueError('period')
 date=iso_date(anchor);start=date-dt.timedelta(days=date.weekday()) if period=='week' else date.replace(day=1)
 dates=[start+dt.timedelta(days=n) for n in range(7 if period=='week' else 31)]
 if period=='month':dates=[d for d in dates if d.month==start.month]
 today=dt.datetime.fromtimestamp(now,TZ).date();days=[]
 for d in dates:
  ds=d.isoformat();midnight,next_midnight=bounds(ds)
  solar=next((r for r in data['observation_days'] if r['local_date']==ds),None)
  a,b=(solar['dawn_at'],solar['dusk_at']) if solar else (midnight,next_midnight)
  visits=[v for v in data['visits'] if a<=v['started_at']<b]
  intervals=observed_intervals(data['collection_sessions'],a,min(b,now)) if solar else []
  seconds=sum(y-x for x,y in intervals);observed=sum(any(x<=v['started_at']<y for x,y in intervals) for v in visits)
  finished=bool(solar and now>=b);gap=max(0,min(b,now)-a-seconds)
  future=d>today or a>=now
  state_name='future' if future else 'unknown_sun' if not solar else 'no_data' if not seconds else 'complete' if finished and gap<=90 else 'partial'
  values=[r['temperature_c'] for r in data.get('temperature_measurements',[]) if a<=r['observed_at']<min(b,now) and r.get('status')=='valid' and r.get('temperature_c') is not None] if solar else []
  days.append({'date':ds,'count':len(visits),'observed_count':observed,'observed_seconds':round(seconds,1),'rate':round(observed*3600/seconds,3) if seconds>=1800 else None,'state':state_name,'finished':finished,'temperature_average':round(sum(values)/len(values),2) if values else None,'temperature_samples':len(values)})
 eligible=[d for d in days if d['rate'] is not None];seconds=sum(d['observed_seconds'] for d in eligible)
 complete=[d for d in days if d['state']=='complete' and d['rate'] is not None]
 return {'period':period,'anchor':anchor,'start':dates[0].isoformat(),'end':dates[-1].isoformat(),'days':days,'summary':{'total':sum(d['count'] for d in days),'average_rate':round(sum(d['observed_count'] for d in eligible)*3600/seconds,3) if seconds else None,'observed_seconds':round(sum(d['observed_seconds'] for d in days),1),'complete_days':len(complete),'best_day':max(complete,key=lambda d:d['rate']) if complete else None}}

class Handler(BaseHTTPRequestHandler):
 server_version='Feeder'
 def setup(self):
  super().setup();self.connection.settimeout(30)
 def log_message(self,fmt,*args):
  # Do not log authentication headers or payloads.
  if '/sync' not in self.path:super().log_message(fmt,*args)
 def reply(self,code,obj):
  body=dumps(obj);self.send_response(code);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
 def authorized(self):
  supplied=self.headers.get('Authorization','')
  return bool(TOKEN) and hmac.compare_digest(supplied,'Bearer '+TOKEN)
 def do_GET(self):
  try:self.get()
  except (ValueError,KeyError,TypeError):self.reply(400,{'error':'Некорректный запрос'})
  except (BrokenPipeError,ConnectionResetError):pass
  except Exception as e:
   print('request error:',type(e).__name__,flush=True);self.reply(500,{'error':'Не удалось получить данные'})
 def get(self):
  parsed=urlsplit(self.path);path=unquote(parsed.path);q=parse_qs(parsed.query);now=time.time()
  if path=='/ai/results':
   if not self.authorized():return self.reply(401,{'error':'Unauthorized'})
   return self.reply(200,ai_store.results())
  if path=='/sync/status':
   if not self.authorized():return self.reply(401,{'error':'Unauthorized'})
   with connect() as c:s=state(c)
   return self.reply(200,{'sequence':int(s.get('sequence',0)),'source_id':s.get('source_id')})
  if path=='/health':return self.reply(200,{'ok':True})
  if path.startswith('/api/'):
   data,s=replicated();today=dt.datetime.fromtimestamp(now,TZ).date().isoformat()
   if path=='/api/meta':
    dates=[v['started_at'] for v in data['visits']]
    return self.reply(200,{'now':now,'today':today,'synced_at':float(s.get('synced_at',0)) or None,'camera_name':data['cameras'][0].get('name') if data['cameras'] else 'Кормушка','first_date':dt.datetime.fromtimestamp(min(dates),TZ).date().isoformat() if dates else None,'image_at':float(s.get('image_at',0)) or None,'image_clip_id':s.get('image_clip_id')})
   if path=='/api/trends':return self.reply(200,trends_data(data,q.get('period',['week'])[0],q.get('anchor',[today])[0],now))
   if path=='/api/activity':return self.reply(200,activity_data(data,q.get('month',[today[:7]])[0],now))
   if path=='/api/hour':
    date=q.get('date',[today])[0];hour=int(q.get('hour',['0'])[0]);offset=int(q.get('offset',['0'])[0])
    if not 0<=hour<=23 or not 0<=offset<=1000000:raise ValueError('hour/offset')
    return self.reply(200,hour_data(data,date,hour,now,offset))
   if path=='/api/calendar':return self.reply(200,{'days':calendar_data(data,q.get('month',[today[:7]])[0],now)})
   if path.startswith('/api/day/'):
    date=path.removeprefix('/api/day/');offset=int(q.get('offset',['0'])[0])
    if not 0<=offset<=1000000:raise ValueError('offset')
    result=day_data(data,date,now,offset)
    prev=day_data(data,(iso_date(date)-dt.timedelta(days=1)).isoformat(),now)
    if result['finished'] and result['coverage']['state']=='complete' and prev['finished'] and prev['coverage']['state']=='complete':
     result['comparison']={'previous':prev['total'],'delta':result['total']-prev['total'],'percent':round((result['total']-prev['total'])/prev['total']*100) if prev['total'] else None}
    else:result['comparison']=None
    return self.reply(200,result)
   if path.startswith('/api/visit/'):
    vid=path.removeprefix('/api/visit/');v=next((v for v in data['visits'] if v['id']==vid),None)
    if not v:return self.reply(404,{'error':'Визит не найден'})
    date=dt.datetime.fromtimestamp(v['started_at'],TZ).date().isoformat();day=day_data(data,date,now)
    # Visit can be beyond the first page or outside civil twilight.
    clipids={l['clip_id'] for l in data['visit_clips'] if l['visit_id']==vid}
    clips=[]
    for c in data['clips']:
     if c['id'] not in clipids:continue
     ms=[m for m in data['telegram_messages'] if m['clip_id']==c['id'] and m.get('status')=='sent' and str(m.get('chat_id','')).startswith('-100')]
     m=ms[-1] if ms else None
     clips.append({**c,'telegram':{'url':'https://t.me/c/'+str(m['chat_id'])[4:]+'/'+str(m['message_id'])} if m else None})
    return self.reply(200,{**v,'date':date,'clips':clips,'temperature':visit_temperature(data,v),'ai':visit_ai(data,v)})
   if path=='/api/image/latest.jpg':
    image=s.get('image_base64')
    if not image:return self.reply(404,{'error':'Снимок ещё не получен'})
    body=base64.b64decode(image);self.send_response(200);self.send_header('Content-Type','image/jpeg');self.send_header('Cache-Control','public,max-age=60');self.send_header('Content-Length',str(len(body)));self.end_headers();return self.wfile.write(body)
   return self.reply(404,{'error':'Не найдено'})
  if path not in ('/','/index.html','/app.js','/activity.js','/trends.js','/style.css','/favicon.svg'):return self.reply(404,{'error':'Не найдено'})
  file=ROOT/'static'/('index.html' if path=='/' else path[1:])
  if not file.is_file():return self.reply(404,{'error':'Не найдено'})
  body=file.read_bytes();self.send_response(200);self.send_header('Content-Type',mimetypes.guess_type(file)[0] or 'application/octet-stream');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'");self.send_header('Cache-Control','no-cache');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
 def do_POST(self):
  if self.path in ('/ai/jobs','/ai/ack'):
   if not self.authorized():return self.reply(401,{'error':'Unauthorized'})
   try:
    length=int(self.headers.get('Content-Length','0'))
    if not 0<length<=4000000:return self.reply(413,{'error':'Body too large'})
    payload=json.loads(self.rfile.read(length))
    result=ai_store.enqueue(payload) if self.path=='/ai/jobs' else ai_store.acknowledge(payload['ids'])
    return self.reply(202 if self.path=='/ai/jobs' else 200,result)
   except OverflowError:return self.reply(429,{'error':'Queue full'})
   except (ValueError,KeyError,TypeError):return self.reply(400,{'error':'Invalid AI request'})
   except Exception:return self.reply(500,{'error':'AI queue unavailable'})
  if self.path!='/sync':return self.reply(404,{'error':'Not found'})
  if not self.authorized():return self.reply(401,{'error':'Unauthorized'})
  try:
   length=int(self.headers.get('Content-Length','0'))
   if not 0<length<=16000000:return self.reply(413,{'error':'Body too large'})
   p=json.loads(self.rfile.read(length));sequence=int(p['sequence']);base=int(p['base']);source=p['source_id'];mode=p['mode']
   if not isinstance(source,str) or not 1<=len(source)<=100 or mode not in ('baseline','delta') or sequence<base or base<0:raise ValueError('Envelope')
   changes=p['changes'];clean=[]
   if not isinstance(changes,list) or len(changes)>100000:raise ValueError('Changes')
   for ch in changes:
    kind=ch['kind'];ident=ch['id'];row=ch.get('data')
    if kind not in TABLES or not isinstance(ident,str) or len(ident)>160:raise ValueError('Entity')
    if row is not None:
     if not isinstance(row,dict) or row.get('id')!=ident:raise ValueError('Row')
     row={k:row[k] for k in TABLES[kind] if k in row}
    clean.append((kind,ident,json.dumps(row,ensure_ascii=False) if row is not None else None))
   with connect() as c:
    c.execute('BEGIN IMMEDIATE');s=state(c);old=int(s.get('sequence',0))
    if mode=='delta' and (source!=s.get('source_id') or base!=old):return self.reply(409,{'error':'Cursor mismatch','sequence':old})
    if mode=='baseline':
     if s.get('source_id') and (source!=s['source_id'] or sequence<old):return self.reply(409,{'error':'Baseline mismatch'})
     c.execute('DELETE FROM records')
    for kind,ident,row in clean:
     if row is None:c.execute('DELETE FROM records WHERE kind=? AND id=?',(kind,ident))
     else:c.execute('INSERT INTO records VALUES(?,?,?) ON CONFLICT(kind,id) DO UPDATE SET data=excluded.data',(kind,ident,row))
    values={'sequence':str(sequence),'source_id':source,'synced_at':str(time.time())}
    image=p.get('image')
    if image:
     raw=base64.b64decode(image['base64'],validate=True)
     if len(raw)>300000 or not raw.startswith(b'\xff\xd8'):raise ValueError('Image')
     values.update(image_base64=image['base64'],image_at=str(float(image['at'])),image_clip_id=str(image['clip_id']))
    c.executemany('INSERT INTO state VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v',values.items())
   return self.reply(200,{'ok':True,'sequence':sequence})
  except (ValueError,KeyError,TypeError,json.JSONDecodeError):return self.reply(400,{'error':'Invalid sync payload'})
  except Exception as e:
   print('sync error:',type(e).__name__,flush=True);return self.reply(500,{'error':'Sync failed'})

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--bind',default='127.0.0.1');parser.add_argument('--port',type=int,default=8099);parser.add_argument('--data',default='/var/lib/birdfeeder/site.sqlite3');args=parser.parse_args()
 DB=Path(args.data);TOKEN=os.environ.get('FEEDER_SYNC_TOKEN','');os.umask(0o077);initialize()
 print('Feeder listening',args.bind,args.port,flush=True)
 ThreadingHTTPServer((args.bind,args.port),Handler).serve_forever()
