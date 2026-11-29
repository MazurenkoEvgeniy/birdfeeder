import base64,hashlib,json,os,sqlite3,sys,tempfile,time,unittest
from pathlib import Path
from urllib.error import HTTPError
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'web'),str(ROOT/'controller/scripts')]
import ai_store
from feeder_ai_upload import upload_job,load_prepared_job,save_prepared_job,clear_prepared_job

class FrameUploadTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.old_root=ai_store.ROOT;ai_store.ROOT=Path(self.tmp.name)
  self.raw=b'\xff\xd8'+os.urandom(99998)
  self.job={'id':'real-shape','version':'bioclip-v3-verified-20261109','clip_id':'clip','daylight':True,'selection':{'selected_frames':12},'visits':[{'id':'visit','start':100,'end':120}],'frames':[{'at':101+i,'jpeg':base64.b64encode(self.raw).decode()} for i in range(12)]}
 def tearDown(self):ai_store.ROOT=self.old_root;self.tmp.cleanup()
 def request(self,cfg,path,p):
  self.assertEqual(path,'/ai/jobs');self.assertLess(len(json.dumps(p).encode()),400000)
  if p.get('upload_action')=='frame':
   with ai_store.connect() as c:self.assertEqual(c.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
  result=ai_store.receive(p)
  result.pop('max_batch',None)
  return result
 def test_packets_resume_after_lost_ack_without_resending_received_frames(self):
  packets=[]
  def request(cfg,path,payload):
   self.assertLessEqual(len(json.dumps(payload,separators=(',',':')).encode()),700000)
   if payload.get('upload_action')=='frames':
    packets.append([part['index'] for part in payload['frames']])
    result=ai_store.receive(payload)
    if len(packets)==1:raise TimeoutError('lost batch reply')
    return result
   return ai_store.receive(payload)
  with self.assertRaises(TimeoutError):upload_job(request,{},self.job)
  with ai_store.connect() as conn:self.assertEqual(conn.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
  self.assertEqual(upload_job(request,{},self.job)['state'],'pending')
  self.assertEqual(packets,[list(range(5)),list(range(5,10)),[10,11]])
  with ai_store.connect() as conn:
   manifest=json.loads(conn.execute('SELECT manifest FROM jobs').fetchone()[0])
  self.assertTrue(all(Path(f['file']).read_bytes()==self.raw for f in manifest['frames']))
 def test_invalid_member_does_not_store_any_frame_from_batch(self):
  def request(cfg,path,payload):
   if payload.get('upload_action')=='frames':
    broken=[*payload['frames'][:-1],{**payload['frames'][-1],'jpeg':'/9g='}]
    return ai_store.receive({**payload,'frames':broken})
   return ai_store.receive(payload)
  with self.assertRaises(ValueError):upload_job(request,{},self.job)
  with ai_store.connect() as conn:
   self.assertEqual(conn.execute('SELECT count(*) FROM upload_frames').fetchone()[0],0)
 def test_proxy_body_limit_falls_back_to_individual_frames(self):
  actions=[]
  def request(cfg,path,payload):
   action=payload.get('upload_action')
   actions.append(action)
   if action=='frames':raise HTTPError('https://example.invalid',413,'Large body',None,None)
   return ai_store.receive(payload)
  self.assertEqual(upload_job(request,{},self.job)['state'],'pending')
  self.assertEqual(actions.count('frames'),3)
  self.assertEqual(actions.count('frame'),12)
 def test_large_upload_preserves_every_byte_and_creates_one_job(self):
  self.assertGreater(len(json.dumps(self.job)),1000000)
  self.assertEqual(upload_job(self.request,{},self.job)['state'],'pending')
  with ai_store.connect() as c:
   m=json.loads(c.execute('SELECT manifest FROM jobs').fetchone()[0]);self.assertEqual(c.execute('SELECT count(*) FROM uploads').fetchone()[0],0);self.assertEqual(c.execute('SELECT count(*) FROM upload_frames').fetchone()[0],0)
  self.assertEqual(len(m['frames']),12)
  for f in m['frames']:self.assertEqual(Path(f['file']).read_bytes(),self.raw)
  upload_job(self.request,{},self.job)
  with ai_store.connect() as c:self.assertEqual(c.execute('SELECT count(*) FROM jobs').fetchone()[0],1)
 def test_resume_after_lost_frame_acknowledgement(self):
  calls=[]
  def interrupted(cfg,path,p):
   result=self.request(cfg,path,p)
   if p.get('upload_action')=='frame' and p['index']==3:raise TimeoutError('lost reply')
   return result
  with self.assertRaises(TimeoutError):upload_job(interrupted,{},self.job)
  with ai_store.connect() as c:self.assertEqual(c.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
  def resumed(cfg,path,p):
   if p.get('upload_action')=='frame':calls.append(p['index'])
   return self.request(cfg,path,p)
  upload_job(resumed,{},self.job);self.assertEqual(calls,list(range(4,12)))
 def test_changed_uncommitted_manifest_restarts_without_mixing_frames(self):
  def interrupted(cfg,path,p):
   result=self.request(cfg,path,p)
   if p.get('upload_action')=='frame' and p['index']==2:raise TimeoutError('lost reply')
   return result
  with self.assertRaises(TimeoutError):upload_job(interrupted,{},self.job)
  new_raw=b'\xff\xd8'+b'b'*99998
  changed={**self.job,'frames':[{**f,'jpeg':base64.b64encode(new_raw).decode()} for f in self.job['frames'][:-1]]}
  begins=[]
  def restart(cfg,path,p):
   value=self.request(cfg,path,p)
   if p.get('upload_action')=='begin':begins.append(value)
   return value
  upload_job(restart,{},changed)
  self.assertEqual(begins[0]['received'],[]);self.assertTrue(begins[0]['restarted'])
  with ai_store.connect() as c:m=json.loads(c.execute('SELECT manifest FROM jobs').fetchone()[0])
  self.assertEqual(len(m['frames']),11)
  self.assertTrue(all(Path(f['file']).read_bytes()==new_raw for f in m['frames']))
  # A changed request after commit cannot replace the completed preparation.
  upload_job(self.request,{},self.job)
  with ai_store.connect() as c:self.assertEqual(len(json.loads(c.execute('SELECT manifest FROM jobs').fetchone()[0])['frames']),11)
 def test_saved_preparation_survives_upload_failure_and_ignores_new_extraction(self):
  spool=Path(self.tmp.name)/'spool';saved=save_prepared_job(spool,self.job)
  def interrupted(cfg,path,p):
   value=self.request(cfg,path,p)
   if p.get('upload_action')=='frame' and p['index']==3:raise TimeoutError('lost reply')
   return value
  with self.assertRaises(TimeoutError):upload_job(interrupted,{},saved)
  changed={**self.job,'frames':self.job['frames'][:-1]}
  self.assertEqual(len(save_prepared_job(spool,changed)['frames']),12)
  frozen=load_prepared_job(spool,self.job['id']);calls=[]
  def resume(cfg,path,p):
   if p.get('upload_action')=='frame':calls.append(p['index'])
   return self.request(cfg,path,p)
  upload_job(resume,{},frozen);self.assertEqual(calls,list(range(4,12)))
  clear_prepared_job(spool,self.job['id']);self.assertIsNone(load_prepared_job(spool,self.job['id']))
 def test_incomplete_and_corrupt_upload_never_reaches_worker(self):
  raw=self.raw;f={'at':101,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()};header={**self.job,'frames':[f,f]}
  ai_store.receive({'id':self.job['id'],'upload_action':'begin','job':header})
  with self.assertRaises(ValueError):ai_store.receive({'id':self.job['id'],'upload_action':'commit'})
  with self.assertRaises(ValueError):ai_store.receive({'id':self.job['id'],'upload_action':'frame','index':0,'jpeg':base64.b64encode(b'\xff\xd8wrong').decode()})
  ai_store.receive({'id':self.job['id'],'upload_action':'frame','index':0,'jpeg':base64.b64encode(raw).decode()})
  with ai_store.connect() as c:c.execute('UPDATE uploads SET created=?',(time.time()-86401,))
  with ai_store.connect() as c:
   self.assertEqual(c.execute('SELECT count(*) FROM uploads').fetchone()[0],0);self.assertEqual(c.execute('SELECT count(*) FROM upload_frames').fetchone()[0],0);self.assertEqual(c.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
 def test_413_fallback_does_not_hide_auth_errors(self):
  small={**self.job,'frames':self.job['frames'][:2]}
  def limited(cfg,path,p):
   if 'upload_action' not in p:raise HTTPError('https://test',413,'too large',{},None)
   return self.request(cfg,path,p)
  self.assertEqual(upload_job(limited,{},small)['state'],'pending')
  def denied(*args):raise HTTPError('https://test',401,'denied',{},None)
  with self.assertRaises(HTTPError) as error:upload_job(denied,{},small)
  self.assertEqual(error.exception.code,401)
