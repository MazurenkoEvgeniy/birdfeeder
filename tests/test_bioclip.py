import hashlib,json,sqlite3,sys,tempfile,unittest,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'controller/scripts'),str(ROOT/'web/bioclip')]
from feeder_bioclip import apply_result,job_id,VERSION
from decisions import decide

class BioClipTests(unittest.TestCase):
 def detection(self,frame,score=.9,margin=.7,species='x',at=2):
  return {'frame':frame,'at':at,'species_id':species,'scientific_name':'Parus major','russian_name':'Большая синица','score':score,'margin':margin,'cosine':.3}
 def test_conservative_agreement_and_temporal_overlap(self):
  visit={'start':1,'end':5};a=self.detection(0);b=self.detection(1)
  self.assertEqual(decide([a],visit)['status'],'unknown')
  self.assertEqual(decide([a,b],visit)['status'],'identified')
  self.assertEqual(decide([a,self.detection(0)],visit)['status'],'unknown')
  self.assertEqual(decide([a,self.detection(1,at=9)],visit)['status'],'unknown')
  self.assertEqual(decide([a,self.detection(1,score=.5)],visit)['status'],'unknown')
  self.assertEqual(decide([a,self.detection(1,margin=.1)],visit)['status'],'unknown')
  self.assertIsNone(decide([],visit)['bird_detected'])
 def test_primary_database_idempotence_and_clip_validation(self):
  c=sqlite3.connect(':memory:');c.executescript((ROOT/'database/schema.sql').read_text());c.execute('PRAGMA foreign_keys=ON')
  c.execute("INSERT INTO cameras(id,name,timezone,created_at,updated_at) VALUES('cam','test','Europe/Moscow',1,1)")
  c.execute("INSERT INTO visits(id,camera_id,started_at,source) VALUES('v','cam',1,'test')")
  c.execute("INSERT INTO visits(id,camera_id,started_at,source) VALUES('unrelated','cam',1,'test')")
  c.execute("INSERT INTO clips(id,camera_id,started_at,ended_at,duration_seconds,status) VALUES('c','cam',1,11,10,'ready')")
  c.execute("INSERT INTO visit_clips(id,visit_id,clip_id) VALUES('l','v','c')")
  sid=hashlib.sha256(b'Parus major').hexdigest()[:32]
  result={'clip_id':'c','version':VERSION,'model':'BioCLIP ViT-B/16','analyzed_at':10,'visits':[{'visit_id':'v','status':'identified','reason':'frame_agreement','bird_detected':True,'species':[{'id':sid,'scientific_name':'Parus major','russian_name':'Большая синица','score':.91}]},{'visit_id':'unrelated','status':'identified','species':[]}]}
  apply_result(c,job_id('c'),result);apply_result(c,job_id('c'),result)
  self.assertEqual(c.execute('SELECT count(*) FROM ai_analyses').fetchone()[0],1)
  self.assertEqual(c.execute('SELECT count(*) FROM bird_observations').fetchone()[0],1)
  self.assertEqual(c.execute("SELECT ai_status,bird_detected,bird_count FROM visits WHERE id='v'").fetchone(),('identified',1,None))
  self.assertIsNone(c.execute("SELECT latest_ai_analysis_id FROM visits WHERE id='unrelated'").fetchone()[0])
  self.assertFalse(c.execute('PRAGMA foreign_key_check').fetchall())
  with self.assertRaises(ValueError):apply_result(c,'bad-id',result)
