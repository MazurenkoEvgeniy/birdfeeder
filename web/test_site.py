import datetime as dt, importlib.util, json, tempfile, threading, unittest
from pathlib import Path
from unittest.mock import patch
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
 def test_compression_versioned_cache_and_conditional_get(self):
  import gzip,hashlib
  raw=(s.ROOT/'static/app.js').read_bytes();version=hashlib.sha256(raw).hexdigest()[:16]
  request=Request(self.url+'/app.js?v='+version,headers={'Accept-Encoding':'gzip'})
  with urlopen(request) as r:
   self.assertEqual(gzip.decompress(r.read()),raw);self.assertEqual(r.headers['Content-Encoding'],'gzip')
   self.assertIn('immutable',r.headers['Cache-Control']);etag=r.headers['ETag'];self.assertIn('Accept-Encoding',r.headers['Vary'])
  with self.assertRaises(HTTPError) as raised:urlopen(Request(self.url+'/app.js?v='+version,headers={'If-None-Match':etag}))
  self.assertEqual(raised.exception.code,304)
  with urlopen(self.url+'/app.js?v=old') as r:self.assertEqual(r.headers['Cache-Control'],'no-cache')
  with urlopen(Request(self.url+'/app.js',headers={'Accept-Encoding':'gzip;q=0'})) as r:
   self.assertIsNone(r.headers.get('Content-Encoding'));self.assertEqual(r.read(),raw)
  with urlopen(self.url+'/') as r:self.assertEqual(r.headers['Cache-Control'],'no-cache')
  with patch.object(s,'time') as clock:
   clock.time.return_value=1794390000
   self.assertEqual(self.req('/api/day')[1]['date'],'2026-11-11')
  with urlopen(Request(self.url+'/api/activity?month=2026-11',headers={'Accept-Encoding':'gzip'})) as r:
   self.assertEqual(r.headers['Cache-Control'],'no-store');self.assertEqual(json.loads(gzip.decompress(r.read()))['month'],'2026-11')

 def test_review_history_has_separate_access_and_rejects_stale_snapshots(self):
  import hashlib
  key='k'*43
  pending={'id':'review','name':'Птица','status':'pending','evidence':[]}
  payload={'revision':10,'key_hash':hashlib.sha256(key.encode()).hexdigest(),'reviews':[pending]}
  self.assertEqual(self.req('/sync/reviews',payload,auth=False)[0],401)
  self.assertEqual(self.req('/sync/reviews',payload)[0],200)
  self.assertEqual(self.req('/reviews/data',auth=False)[0],401)
  self.assertEqual(self.req('/reviews/data')[0],401)
  self.assertEqual(self.req('/sync/reviews',{**payload,'revision':9,'reviews':[]})[0],200)
  req=Request(self.url+'/reviews/data',headers={'Authorization':'Bearer '+key})
  with urlopen(req) as response:
   self.assertEqual(response.headers['Cache-Control'],'no-store')
   self.assertEqual(json.load(response),{'reviews':[pending]})
  with urlopen(self.url+'/reviews') as response:
   self.assertEqual(response.headers['Cache-Control'],'no-store')
  with s.connect() as db:
   self.assertNotIn('review_history',s.state(db))

 def test_images_do_not_load_statistics(self):
  jpeg=b'\xff\xd8test-image'
  with s.connect() as c:c.execute('INSERT INTO thumbnails VALUES(?,?,?)',('test-clip',100,jpeg))
  with patch.object(s,'replicated',side_effect=AssertionError('Image loaded statistics')):
   with urlopen(self.url+'/api/image/clip/test-clip.jpg') as response:self.assertEqual(response.read(),jpeg)
   self.assertEqual(self.req('/api/image/latest.jpg')[0],404)

 def test_indexed_results_preserve_analysis_selection(self):
  data={k:[] for k in s.TABLES}
  data['visits']=[{'id':'v1','started_at':100,'ended_at':105,'latest_ai_analysis_id':'a1'}, {'id':'v2','started_at':110,'ended_at':115}, {'id':'v3','started_at':200,'ended_at':205}]
  data['ai_analyses']=[{'id':'a1','visit_id':'v1','status':'identified','model_version':'old','analyzed_at':10}, {'id':'a2','visit_id':'v1','status':'unknown','analyzed_at':20}, {'id':'a3','visit_id':'v2','status':'identified','model_version':'bioclip-v4-detail-20261110','analyzed_at':30}]
  data['species']=[{'id':'bird','russian_name':'Синица'}]
  data['bird_observations']=[{'analysis_id':'a1','species_id':'bird','confidence':.8}, {'analysis_id':'a3','species_id':'bird','confidence':.9}]
  indexed=s.prepare_visits(data);plain={k:v for k,v in indexed.items() if k!='_indexes'}
  for visit in indexed['visits']:self.assertEqual(s.visit_ai(indexed,visit),s.visit_ai(plain,visit))
  self.assertEqual(s.single_visit_ai(indexed,data['visits'][0])['analyzed_at'],10)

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

 def test_trends_species_unique_visits_percent_and_daylight(self):
  data={k:[] for k in s.TABLES};a=dt.datetime(2026,11,9,7,tzinfo=s.TZ).timestamp()
  data['observation_days']=[{'local_date':'2026-11-09','dawn_at':a,'dusk_at':a+3600}]
  data['species']=[{'id':'tit','russian_name':'Tit'},{'id':'blue','russian_name':'Blue'}]
  for ident,offset in [('one',10),('two',18),('three',60),('unknown',120),('night',-100),('previous',-86400)]:
   aid='analysis-'+ident
   data['visits'].append({'id':ident,'started_at':a+offset,'ended_at':a+offset+3,'latest_ai_analysis_id':aid})
   data['ai_analyses'].append({'id':aid,'visit_id':ident,'status':'unknown' if ident=='unknown' else 'identified','model_version':'bioclip-v4-detail-20261110','analyzed_at':a+offset+100})
   data['bird_observations'].append({'analysis_id':aid,'species_id':'tit','confidence':.8})
   if ident=='two':
    data['bird_observations'].extend([{'analysis_id':aid,'species_id':'blue','confidence':.8},{'analysis_id':aid,'species_id':'tit','confidence':.9}])
  data=s.prepare_visits(data)
  for period in ('week','month'):
   result=s.trends_data(data,period,'2026-11-09',a+7200)
   ranking={r['id']:r for r in result['species_summary']}
   total=3 if period=='week' else 4
   self.assertEqual(result['summary']['total'],total)
   self.assertEqual(result['unidentified_visits'],1)
   self.assertEqual(ranking['tit']['visits'],2 if period=='week' else 3)
   self.assertEqual(ranking['blue']['visits'],1)
   self.assertEqual(ranking['blue']['percent'],round(100/total,1))
   self.assertEqual(ranking['tit']['percent'],round(ranking['tit']['visits']/total*100,1))
  self.assertEqual(s.day_data(data,'2026-11-09',a+7200)['unidentified_visits'],1)
  self.assertEqual(s.day_data(data,'2026-11-09',a+7200,50)['unidentified_visits'],1)
  # Cancelled latest analysis must hide the historical identified species.
  data['_indexes']['analyses']['three'][0]['status']='unknown'
  result=s.trends_data(data,'week','2026-11-09',a+7200)
  self.assertEqual(next(r for r in result['species_summary'] if r['id']=='tit')['visits'],1)
  self.assertEqual(result['unidentified_visits'],2)
  self.assertEqual(s.trends_data({k:[] for k in s.TABLES},'week','2026-11-09',a)['species_summary'],[])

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
  self.assertEqual(week['days'][0]['dawn_at'],a);self.assertEqual(week['days'][0]['dusk_at'],a+3600);self.assertEqual(week['days'][0]['daylight_seconds'],3600)
  self.assertEqual(week['days'][0]['first_at'],a+10);self.assertEqual(week['days'][0]['last_at'],a+10)
  self.assertEqual(week['days'][1]['first_at'],a+86400+10);self.assertEqual(week['days'][1]['last_at'],a+86400+1900)
  self.assertTrue(all(d['first_at'] is None and d['last_at'] is None for d in week['days'][3:]))
  self.assertIsNone(week['days'][2]['dawn_at']);self.assertIsNone(week['days'][2]['daylight_seconds'])
  self.assertTrue(all(d['state']=='future' for d in week['days'][3:]))
  self.assertEqual(len(s.trends_data(data,'month','2024-02-18',now)['days']),29)
  self.assertEqual(len(s.trends_data(data,'month','2026-11-18',now)['days']),30)
  empty=s.trends_data({k:[] for k in s.TABLES},'week','2026-11-08',now)
  self.assertEqual(empty['unidentified_visits'],0)
  self.assertIsNone(empty['summary']['average_rate']);self.assertIsNone(empty['summary']['best_day'])
  self.assertEqual(self.req('/api/trends?period=bad')[0],400)
  self.assertEqual(self.req('/api/trends?period=week&anchor=2026-11-08')[0],200)
  with urlopen(self.url+'/guests.js') as response:
   self.assertEqual(response.status,200);self.assertIn(b'function mountGuestRhythm',response.read())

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


 def test_public_telegram_links_in_day_and_visit(self):
  stamp=dt.datetime(2026,11,9,12,tzinfo=s.TZ).timestamp()
  records=[('visits',{'id':'v','started_at':stamp,'ended_at':stamp+10}),('clips',{'id':'c','started_at':stamp,'ended_at':stamp+10,'duration_seconds':10}),('visit_clips',{'id':'l','visit_id':'v','clip_id':'c'}),('telegram_messages',{'id':'m','clip_id':'c','status':'sent','chat_id':'-10012345','message_id':425})]
  payload={'source_id':'test','mode':'baseline','base':0,'sequence':1,'changes':[{'kind':k,'id':r['id'],'data':r} for k,r in records]}
  self.assertEqual(self.req('/sync',payload)[0],200)
  with patch.dict(s.TELEGRAM_CHANNELS,{'-10012345':'ExampleChannel'}):
   day=self.req('/api/day/2026-11-09')[1];visit=self.req('/api/visit/v')[1]
   self.assertEqual(day['visits'][0]['clips'][0]['telegram']['url'],'https://t.me/ExampleChannel/425')
   self.assertEqual(visit['clips'][0]['telegram']['url'],'https://t.me/ExampleChannel/425')
  self.assertEqual(s.telegram_url(records[-1][1]),'https://t.me/c/12345/425')
  self.assertIsNone(s.telegram_url({**records[-1][1],'message_id':0}))



 def test_thumbnail_archive_persists_and_binds_each_clip(self):
  import base64
  def image(ident,value):return {'clip_id':ident,'at':100,'base64':base64.b64encode(b'\xff\xd8'+value+b'\xff\xd9').decode()}
  stamp=dt.datetime(2026,11,9,12,tzinfo=s.TZ).timestamp()
  records=[]
  for i in [1,2]:
   records.extend([('visits',{'id':'v'+str(i),'started_at':stamp+i*30,'ended_at':stamp+i*30+10}),('clips',{'id':'c'+str(i),'ended_at':stamp+i+10}),('visit_clips',{'id':'l'+str(i),'clip_id':'c'+str(i),'visit_id':'v'+str(i)})])
  payload={'source_id':'test','mode':'baseline','base':0,'sequence':1,'changes':[{'kind':k,'id':r['id'],'data':r} for k,r in records],'image':image('c1',b'first')}
  self.assertEqual(self.req('/sync',payload)[0],200)
  self.assertEqual(self.req('/sync/images/status',{'ids':['c1','c2','unknown']})[1]['missing'],['c2'])
  self.assertEqual(self.req('/sync/images',{'images':[image('c2',b'second')]},auth=False)[0],401)
  self.assertEqual(self.req('/sync/images',{'images':[image('c2',b'second')]})[0],200)
  self.assertEqual(self.req('/sync/images',{'images':[image('c2',b'replacement')]})[0],200)
  # New latest picture and metadata deletion cannot remove a previous preview.
  self.assertEqual(self.req('/sync',{'source_id':'test','mode':'delta','base':1,'sequence':2,'changes':[],'image':image('c2',b'new-latest')})[0],200)
  s.initialize()
  for ident,value in [('c1',b'first'),('c2',b'second')]:
   with urlopen(self.url+'/api/image/clip/'+ident+'.jpg') as response:self.assertEqual(response.read(),b'\xff\xd8'+value+b'\xff\xd9')
  for i in [1,2]:self.assertEqual(self.req('/api/visit/v'+str(i))[1]['clips'][0]['image_url'],'/api/image/clip/c'+str(i)+'.jpg')
  day=self.req('/api/day/2026-11-09')[1];self.assertEqual({v['clips'][0]['image_url'] for v in day['visits']},{'/api/image/clip/c1.jpg','/api/image/clip/c2.jpg'})
  self.assertEqual(self.req('/sync/images',{'images':[image('../escape',b'bad')]})[0],400)
  self.assertEqual(self.req('/sync/images',{'images':[image('unknown',b'bad')]})[0],400)
  with s.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM thumbnails').fetchone()[0],2)



 def test_grouping_consistent_across_all_pages_and_old_links(self):
  stamp=dt.datetime(2026,11,9,7,59,57,tzinfo=s.TZ).timestamp()
  records=[('observation_days',{'id':'d','local_date':'2026-11-09','dawn_at':stamp-3600,'dusk_at':stamp+36000})]
  for ident,a,b in [('v1',0,2),('v2',8,11),('v3',22,30)]:records.append(('visits',{'id':ident,'started_at':stamp+a,'ended_at':stamp+b,'temperature_measurement_id':None}))
  records.extend([('clips',{'id':'c1','started_at':stamp,'ended_at':stamp+30,'duration_seconds':30}),('visit_clips',{'id':'l1','visit_id':'v1','clip_id':'c1'}),('visit_clips',{'id':'l2','visit_id':'v2','clip_id':'c1'})])
  records.extend([('species',{'id':'sp','russian_name':'Great tit','scientific_name':'Parus major'}),('ai_analyses',{'id':'a1','visit_id':'v1','status':'identified','analyzed_at':stamp+50}),('ai_analyses',{'id':'a2','visit_id':'v2','status':'identified','analyzed_at':stamp+51}),('bird_observations',{'id':'b1','analysis_id':'a1','species_id':'sp','confidence':.8}),('bird_observations',{'id':'b2','analysis_id':'a2','species_id':'sp','confidence':.9})])
  payload={'source_id':'test','mode':'baseline','base':0,'sequence':1,'changes':[{'kind':k,'id':r['id'],'data':r} for k,r in records]}
  self.assertEqual(self.req('/sync',payload)[0],200)
  day=self.req('/api/day/2026-11-09')[1];self.assertEqual(day['total'],2);self.assertEqual(day['raw_event_count'],3)
  first=next(v for v in day['visits'] if v['id']=='v1');self.assertEqual(len(first['clips']),1);self.assertEqual(first['event_count'],2);self.assertEqual(day['species_summary'][0]['visits'],1);self.assertEqual(len(first['ai']['species']),1)
  alias=self.req('/api/visit/v2')[1];self.assertEqual(alias['id'],'v1');self.assertEqual(alias['raw_event_ids'],['v1','v2'])
  self.assertEqual(self.req('/api/hour?date=2026-11-09&hour=7')[1]['total'],1);self.assertEqual(self.req('/api/hour?date=2026-11-09&hour=8')[1]['total'],1)
  calendar=self.req('/api/calendar?month=2026-11')[1];self.assertEqual(next(d for d in calendar['days'] if d['date']=='2026-11-09')['count'],2)
  activity=self.req('/api/activity?month=2026-11')[1];self.assertEqual(sum(cell['count'] for d in activity['days'] for cell in d['cells']),2)
  trends=self.req('/api/trends?period=month&anchor=2026-11-09')[1];self.assertEqual(trends['summary']['total'],2)
  with s.connect() as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM records WHERE kind='visits'").fetchone()[0],3)



 def test_grouped_ai_queue_limits_and_public_reasons(self):
  import base64
  jpeg=base64.b64encode(b'\xff\xd8test-only').decode()
  job={'id':'v2job','version':'bioclip-v2-grouped-20261109','clip_id':'clip','daylight':True,'selection':{'candidate_frames':18,'selected_frames':12,'token':'must-not-leak'},'visits':[{'id':'v','start':100,'end':120}],'frames':[{'at':100+i,'jpeg':jpeg} for i in range(12)]}
  self.assertEqual(self.req('/ai/jobs',job)[0],202)
  with s.ai_store.connect() as c:manifest=json.loads(c.execute("SELECT manifest FROM jobs WHERE id='v2job'").fetchone()[0])
  self.assertEqual(len(manifest['frames']),12);self.assertNotIn('token',manifest['selection']);self.assertEqual(manifest['version'],job['version'])
  job['id']='too-many';job['frames'].append({'at':119,'jpeg':jpeg});self.assertEqual(self.req('/ai/jobs',job)[0],400)
  job['frames'].pop();job.update(id='v3job',version='bioclip-v3-verified-20261109');self.assertEqual(self.req('/ai/jobs',job)[0],202)
  records=[('visits',{'id':'v','started_at':100,'ended_at':110}),('ai_analyses',{'id':'a','visit_id':'v','model_version':'bioclip-v2-grouped-20261109','status':'unknown','analyzed_at':200,'diagnostics':{'reason':'low_confidence','selected_frames':12,'bird_frames':4,'token':'must-not-leak'}})]
  payload={'source_id':'test','mode':'baseline','base':0,'sequence':1,'changes':[{'kind':k,'id':r['id'],'data':r} for k,r in records]};self.assertEqual(self.req('/sync',payload)[0],200)
  ai=self.req('/api/visit/v')[1]['ai'];self.assertEqual(ai['reason'],'low_confidence');self.assertEqual(ai['diagnostics']['bird_frames'],4);self.assertNotIn('token',ai['diagnostics'])


 def test_invalidated_analysis_does_not_show_historical_species(self):
  data={'ai_analyses':[{'id':'old','visit_id':'v','status':'failed','diagnostics':{'reason':'model_runtime_invalidated'}}],'species':[{'id':'tit','russian_name':'Great tit'}],'bird_observations':[{'analysis_id':'old','species_id':'tit','confidence':.99}]}
  ai=s.single_visit_ai(data,{'id':'v','latest_ai_analysis_id':'old'})
  self.assertEqual(ai['species'],[]);self.assertEqual(ai['reason'],'model_runtime_invalidated')


 def test_frame_upload_http_is_private_and_commits_only_complete_jobs(self):
  import hashlib,base64
  raw=b'\xff\xd8test-only';encoded=base64.b64encode(raw).decode()
  job={'id':'parts','version':'bioclip-v3-verified-20261109','clip_id':'clip','daylight':True,'visits':[{'id':'v','start':100,'end':110}],'frames':[{'at':101+i,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()} for i in range(2)]}
  begin={'id':'parts','upload_action':'begin','job':job}
  self.assertEqual(self.req('/ai/jobs',begin,auth=False)[0],401)
  self.assertEqual(self.req('/ai/jobs',begin)[1]['received'],[])
  self.assertEqual(self.req('/ai/jobs',{'id':'parts','upload_action':'commit'})[0],400)
  for i in range(2):self.assertEqual(self.req('/ai/jobs',{'id':'parts','upload_action':'frame','index':i,'jpeg':encoded})[0],202)
  result=self.req('/ai/jobs',{'id':'parts','upload_action':'commit'})
  self.assertEqual(result[0],202);self.assertEqual(result[1]['state'],'pending')
  with s.ai_store.connect() as c:
   self.assertEqual(c.execute('SELECT count(*) FROM jobs').fetchone()[0],1)
   self.assertEqual(c.execute('SELECT count(*) FROM upload_frames').fetchone()[0],0)

if __name__=='__main__':unittest.main()
