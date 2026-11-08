import datetime as dt, importlib.util, json, tempfile, threading, unittest
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
import server as s

class SiteTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.ai_root=s.ai_store.ROOT;s.ai_store.ROOT=Path(self.tmp.name)/'ai';s.DB=Path(self.tmp.name)/'test.sqlite3';s.TOKEN='test-only';s.initialize()
  self.http=ThreadingHTTPServer(('127.0.0.1',0),s.Handler)
  threading.Thread(target=self.http.serve_forever,daemon=True).start();self.url='http://127.0.0.1:'+str(self.http.server_port)
 def tearDown(self):
  self.http.shutdown();self.http.server_close();s.ai_store.ROOT=self.ai_root;self.tmp.cleanup()
 def req(self,path,data=None,auth=True):
  req=Request(self.url+path,data=s.dumps(data) if data is not None else None,headers={'Authorization':'Bearer test-only'} if auth else {})
  try:
   with urlopen(req,timeout=3) as r:return r.status,json.load(r)
  except HTTPError as e:return e.code,json.load(e)
 def test_replication_auth_cursor_and_recovery(self):
  self.assertEqual(self.req('/sync/status',auth=False)[0],401)
  p={'source_id':'test','mode':'baseline','base':0,'sequence':3,'changes':[{'kind':'cameras','id':'cam','data':{'id':'cam','name':'Garden','password':'must not leak'}}]}
  self.assertEqual(self.req('/sync',p)[0],200)
  data,state=s.replicated();self.assertNotIn('password',data['cameras'][0])
  # A destination outage/restart preserves its acknowledged cursor and data.
  self.http.shutdown();self.http.server_close()
  with self.assertRaises(Exception):urlopen(self.url+'/health',timeout=1)
  s.initialize()
  self.http=ThreadingHTTPServer(('127.0.0.1',0),s.Handler)
  threading.Thread(target=self.http.serve_forever,daemon=True).start();self.url='http://127.0.0.1:'+str(self.http.server_port)
  self.assertEqual(self.req('/sync/status')[1]['sequence'],3)
  self.assertEqual(s.replicated()[0]['cameras'][0]['name'],'Garden')
  p.update(mode='delta',base=3,sequence=4,changes=[{'kind':'visits','id':'v','data':{'id':'v','started_at':100,'ended_at':110}}])
  self.assertEqual(self.req('/sync',p)[0],200)
  self.assertEqual(self.req('/sync',p)[0],409)
  self.assertEqual(len(s.replicated()[0]['visits']),1)
  # A malformed image rolls back changes and leaves the last good data available.
  p.update(base=4,sequence=5,changes=[{'kind':'visits','id':'v','data':None}],image={'base64':'bad','at':1,'clip_id':'c'})
  self.assertEqual(self.req('/sync',p)[0],400)
  self.assertEqual(self.req('/sync/status')[1]['sequence'],4)
  self.assertEqual(len(s.replicated()[0]['visits']),1)
  p.pop('image');self.assertEqual(self.req('/sync',p)[0],200)
  self.assertEqual(len(s.replicated()[0]['visits']),0)
  self.assertEqual(self.req('/.storage/birdfeeder.sqlite3')[0],404)
 def test_daylight_shared_clip_partial_coverage(self):
  data={k:[] for k in s.TABLES};a=dt.datetime(2026,11,8,7,tzinfo=s.TZ).timestamp();b=a+10*3600
  data['observation_days']=[{'id':'d','local_date':'2026-11-08','dawn_at':a,'dusk_at':b}]
  data['visits']=[{'id':'outside','started_at':a-1,'ended_at':a}, {'id':'v1','started_at':a+10,'ended_at':a+20},{'id':'v2','started_at':a+40,'ended_at':a+50}]
  data['clips']=[{'id':'clip','started_at':a+10,'ended_at':a+55,'duration_seconds':45,'sent':1}]
  data['visit_clips']=[{'visit_id':'v1','clip_id':'clip'},{'visit_id':'v2','clip_id':'clip'}]
  data['telegram_messages']=[{'clip_id':'clip','status':'sent','chat_id':'-1003810226325','message_id':123}]
  data['collection_sessions']=[{'started_at':a,'ended_at':b}]
  day=s.day_data(data,'2026-11-08',b+60)
  self.assertEqual(day['total'],2);self.assertEqual(day['duration_seconds'],45);self.assertEqual(day['clip_count'],1)
  self.assertEqual(day['published_count'],1);self.assertEqual(day['coverage']['state'],'complete');self.assertEqual(day['longest_gap']['seconds'],20)
  self.assertEqual(day['visits'][0]['clips'][0]['telegram']['url'],'https://t.me/c/3810226325/123')
  self.assertEqual(sum(p['count'] for p in day['periods']),2)
  data['collection_sessions'][0]['started_at']=a+3600
  self.assertEqual(s.day_data(data,'2026-11-08',b+60)['coverage']['state'],'partial')
  data['collection_sessions']=[]
  self.assertEqual(s.day_data(data,'2026-11-08',b+60)['coverage']['state'],'no_data')
 def test_pagination(self):
  data={k:[] for k in s.TABLES};a=dt.datetime(2026,11,8,10,tzinfo=s.TZ).timestamp()
  data['visits']=[{'id':str(i),'started_at':a+i,'ended_at':a+i+1} for i in range(62)]
  first=s.day_data(data,'2026-11-08',a+100);second=s.day_data(data,'2026-11-08',a+100,50)
  self.assertEqual(len(first['visits']),50);self.assertTrue(first['has_more']);self.assertEqual(len(second['visits']),12);self.assertFalse(second['has_more'])
  self.assertFalse(set(v['id'] for v in first['visits']) & set(v['id'] for v in second['visits']))

 def test_temperature_links_freshness_and_sync_allowlist(self):
  data={k:[] for k in s.TABLES}
  measurement={'id':'t','sensor_id':'28-000000592fb3','observed_at':1000,'temperature_c':-3.25,'status':'valid'}
  data['temperature_measurements']=[measurement]
  self.assertEqual(s.visit_temperature(data,{'started_at':1600,'temperature_measurement_id':'t'}),measurement)
  self.assertIsNone(s.visit_temperature(data,{'started_at':1601,'temperature_measurement_id':'t'}))
  self.assertIsNone(s.visit_temperature(data,{'started_at':999,'temperature_measurement_id':'t'}))
  self.assertEqual(s.temperatures(data,0,2000,1500)['current'],measurement)
  data['temperature_measurements'].append({'id':'error','observed_at':1400,'temperature_c':None,'status':'read_error'})
  self.assertIsNone(s.temperatures(data,0,2000,1500)['current'])
  self.assertEqual(s.temperatures(data,0,2000,1500)['average'],-3.25)
  p={'source_id':'test','mode':'baseline','base':0,'sequence':1,'changes':[{'kind':'temperature_measurements','id':'t','data':{**measurement,'local_path':'private'}}]}
  self.assertEqual(self.req('/sync',p)[0],200)
  self.assertNotIn('local_path',s.replicated()[0]['temperature_measurements'][0])

 def test_activity_coverage_normalization_and_hour_filter(self):
  data={k:[] for k in s.TABLES};a=dt.datetime(2026,11,8,7,tzinfo=s.TZ).timestamp();b=a+10*3600+1200
  data['observation_days']=[{'id':'d','local_date':'2026-11-08','dawn_at':a,'dusk_at':b}]
  data['collection_sessions']=[{'started_at':a+3600,'ended_at':a+5400},{'started_at':a+4200,'ended_at':a+5400}]
  data['visits']=[{'id':'v1','started_at':a+3610,'ended_at':a+3620},{'id':'v2','started_at':a+5500,'ended_at':a+5510},{'id':'outside','started_at':a-1,'ended_at':a}]
  data['temperature_measurements']=[{'id':'t','observed_at':a+3700,'temperature_c':-2,'status':'valid'}]
  result=s.activity_data(data,'2026-11',b+100)
  day=next(d for d in result['days'] if d['date']=='2026-11-08');cells={c['hour']:c for c in day['cells']}
  self.assertEqual(cells[8]['count'],2);self.assertEqual(cells[8]['observed_count'],1)
  self.assertEqual(cells[8]['observed_seconds'],1800);self.assertEqual(cells[8]['rate'],2)
  self.assertEqual(cells[8]['temperature_average'],-2);self.assertEqual(cells[8]['state'],'partial')
  self.assertIsNone(cells[7]['rate']);self.assertEqual(cells[7]['state'],'no_data')
  self.assertTrue(all(c['state']=='future' for c in result['days'][8]['cells']))
  hour=s.hour_data(data,'2026-11-08',8,b+100)
  self.assertEqual(hour['total'],2);self.assertEqual(set(v['id'] for v in hour['visits']),{'v1','v2'})
  data['collection_sessions']=[{'started_at':a,'ended_at':b}]
  cells={c['hour']:c for c in s.activity_data(data,'2026-11',b+100)['days'][7]['cells']}
  self.assertEqual(cells[9]['rate'],0);self.assertEqual(cells[9]['state'],'complete')
  self.assertEqual(cells[17]['observed_seconds'],1200);self.assertIsNone(cells[17]['rate'])
  self.assertEqual(self.req('/api/hour?date=2026-11-08&hour=24')[0],400)
  self.assertEqual(self.req('/api/activity?month=bad')[0],400)
  self.assertEqual(self.req('/api/activity?month=2026-11')[0],200)

 def test_trends_weighted_rates_complete_days_and_date_ranges(self):
  data={k:[] for k in s.TABLES};a=dt.datetime(2026,11,2,7,tzinfo=s.TZ).timestamp()
  for i in range(2):
   start=a+i*86400
   data['observation_days'].append({'id':str(i),'local_date':'2026-11-0'+str(2+i),'dawn_at':start,'dusk_at':start+3600})
  data['collection_sessions']=[{'started_at':a,'ended_at':a+3600},{'started_at':a+86400,'ended_at':a+86400+1800}]
  data['visits']=[{'id':'a','started_at':a+10},{'id':'b','started_at':a+86400+10},{'id':'c','started_at':a+86400+1900}]
  data['temperature_measurements']=[{'observed_at':a+100,'temperature_c':-4,'status':'valid'},{'observed_at':a+200,'temperature_c':None,'status':'read_error'},{'observed_at':a+3700,'temperature_c':25,'status':'valid'}]
  now=a+2*86400
  week=s.trends_data(data,'week','2026-11-04',now)
  self.assertEqual(week['start'],'2026-11-02');self.assertEqual(week['end'],'2026-11-08');self.assertEqual(len(week['days']),7)
  self.assertEqual(week['days'][0]['state'],'complete');self.assertEqual(week['days'][0]['temperature_average'],-4)
  self.assertEqual(week['days'][1]['state'],'partial');self.assertEqual(week['days'][1]['count'],2);self.assertEqual(week['days'][1]['observed_count'],1)
  self.assertEqual(week['summary']['total'],3);self.assertAlmostEqual(week['summary']['average_rate'],4/3,places=3)
  self.assertEqual(week['summary']['best_day']['date'],'2026-11-02')
  self.assertTrue(all(d['state']=='future' for d in week['days'][3:]))
  self.assertEqual(len(s.trends_data(data,'month','2024-02-18',now)['days']),29)
  self.assertEqual(len(s.trends_data(data,'month','2026-11-18',now)['days']),30)
  empty=s.trends_data({k:[] for k in s.TABLES},'week','2026-11-08',now)
  self.assertIsNone(empty['summary']['average_rate']);self.assertIsNone(empty['summary']['best_day'])
  self.assertEqual(self.req('/api/trends?period=bad')[0],400)
  self.assertEqual(self.req('/api/trends?period=week&anchor=2026-11-08')[0],200)

 def test_ai_queue_auth_duplicate_ack_and_visit_enrichment(self):
  import base64
  payload={'id':'job-1','clip_id':'c','visits':[{'id':'v','start':1,'end':10}],'daylight':True,'frames':[{'at':2,'jpeg':base64.b64encode(b'\xff\xd8test-only').decode()}]}
  self.assertEqual(self.req('/ai/jobs',payload,auth=False)[0],401)
  self.assertEqual(self.req('/ai/results',auth=False)[0],401)
  self.assertEqual(self.req('/ai/jobs',payload)[0],202)
  self.assertEqual(self.req('/ai/jobs',payload)[1]['state'],'pending')
  with s.ai_store.connect() as c:
   self.assertEqual(c.execute('SELECT count(*) FROM jobs').fetchone()[0],1)
   c.execute("UPDATE jobs SET state='done',result=? WHERE id='job-1'",(json.dumps({'clip_id':'c','visits':[]}),))
  self.assertEqual(len(self.req('/ai/results')[1]['results']),1)
  self.assertEqual(self.req('/ai/ack',{'ids':['job-1']})[0],200)
  self.assertFalse(self.req('/ai/results')[1]['results'])
  payload['id']='../escape';self.assertEqual(self.req('/ai/jobs',payload)[0],400)
  self.assertEqual(self.req('/ai/frames/job-1/0.jpg')[0],404)
  data={k:[] for k in s.TABLES}
  data['ai_analyses']=[{'id':'a','visit_id':'v','model':'BioCLIP ViT-B/16','status':'identified','analyzed_at':5}]
  data['species']=[{'id':'s','russian_name':'Большая синица','scientific_name':'Parus major'}]
  data['bird_observations']=[{'id':'b','analysis_id':'a','species_id':'s','confidence':.9}]
  enriched=s.visit_ai(data,{'id':'v','latest_ai_analysis_id':'a'})
  self.assertEqual(enriched['species'][0]['russian_name'],'Большая синица')
  self.assertNotIn('result_json',enriched)

if __name__=='__main__':unittest.main()
