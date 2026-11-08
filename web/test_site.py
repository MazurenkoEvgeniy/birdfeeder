import datetime as dt, importlib.util, json, tempfile, threading, unittest
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
import server as s

class SiteTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();s.DB=Path(self.tmp.name)/'test.sqlite3';s.TOKEN='test-only';s.initialize()
  self.http=ThreadingHTTPServer(('127.0.0.1',0),s.Handler)
  threading.Thread(target=self.http.serve_forever,daemon=True).start();self.url='http://127.0.0.1:'+str(self.http.server_port)
 def tearDown(self):
  self.http.shutdown();self.http.server_close();self.tmp.cleanup()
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

if __name__=='__main__':unittest.main()
