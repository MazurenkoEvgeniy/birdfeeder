import base64,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'controller/scripts'),str(ROOT/'web/bioclip'),str(ROOT/'web')]
from detail import deduplicate,select_crops,select_retry_crops,VERSION,RETRY_VERSION
from feeder_ai_sampling import plan_frames,extract_group
from feeder_bioclip_v2 import next_attempt,identity
from feeder_ai_upload import upload_job
import ai_store

class DetailTests(unittest.TestCase):
 def test_worker_dispatches_dense_strategy_only_for_new_retry_version(self):
  import worker
  with patch('detail_inference.infer_detail',return_value={'status':'ok'}) as infer:
   worker.infer({'version':RETRY_VERSION},None)
   self.assertTrue(infer.call_args.kwargs['detail_retry'])
   worker.infer({'version':VERSION},None)
   self.assertFalse(infer.call_args.kwargs['detail_retry'])
 def test_experiment_stages_frames_without_committing_production_jobs(self):
  import feeder_retry_experiment as trial
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);out=root/'trial';out.mkdir();storage=root/'.storage';storage.mkdir()
   (storage/'birdfeeder-site-sync.json').write_text('{}')
   selection={'eligible':1,'reason_counts':{'low_confidence':1},'sample':[{'group':{'id':'v','started_at':100,'ended_at':110},'sources':[{'id':'c'}],'events':[],'reason':'low_confidence'}]}
   (out/'selection.json').write_text(json.dumps(selection));calls=[]
   frames=[{'at':101,'view':'full','jpeg':base64.b64encode(b'\xff\xd8x').decode()}]
   with patch.object(trial,'ROOT',root),patch.object(trial,'OUT',out),patch.object(trial,'extract_group',return_value=(frames,{})),patch.object(trial,'request',side_effect=lambda cfg,p:(calls.append(p) or {'received':[]})):
    trial.main()
   self.assertEqual([p['upload_action'] for p in calls],['begin','frame'])
   self.assertEqual(json.loads((out/'v.json').read_text())['state'],'staged')
 def test_experiment_transport_retains_tls_hostname_and_reuses_connection(self):
  import feeder_retry_experiment as trial
  from unittest.mock import MagicMock
  connection=MagicMock();response=connection.getresponse.return_value;response.status=200;response.read.return_value=b'{"state":"uploading"}'
  trial.CONNECTION=None
  try:
   with patch.object(trial,'AddressHTTPSConnection',return_value=connection) as factory:
    cfg={'url':'https://example.test:8443','fallback_ips':['192.0.2.1'],'token':'test'}
    trial.request(cfg,{'id':'sample'});trial.request(cfg,{'id':'sample'})
    factory.assert_called_once_with('example.test',8443,'192.0.2.1',35)
    self.assertEqual(connection.request.call_count,2)
  finally:trial.CONNECTION=None
 def test_dense_retry_preserves_coverage_and_bounded_classification(self):
  rows=[{'frame':i,'at':i,'quality':i+1} for i in range(36)]
  selected=select_retry_crops(rows)
  self.assertEqual(len(selected),18)
  self.assertEqual({int(r['at']//6) for r in selected},set(range(6)))
  self.assertEqual(len({id(r) for r in selected}),18)
  self.assertEqual(select_retry_crops([]),[])
  self.assertEqual(len(select_retry_crops(rows,1)),1)
 def test_dense_retry_uses_new_times_and_full_frame_coverage(self):
  sources=[{'id':'c','started_at':100,'ended_at':120,'path':'recording.mp4'}];events=[{'started_at':101,'ended_at':119}]
  with patch('feeder_ai_sampling.subprocess.run',return_value=type('Result',(),{'returncode':0,'stdout':b'\xff\xd8frame'})()):
   frames,info=extract_group(sources,events,max_frames=36,retry=True,detail_retry=True)
  self.assertEqual(len(frames),36)
  self.assertEqual(sum(f['view']=='full' for f in frames),24)
  prior={r['at'] for r in plan_frames(sources,events,12,.75)}
  self.assertFalse(prior&{f['at'] for f in frames})
 def test_nested_partial_bird_removed_but_neighbour_retained(self):
  boxes=[[271,437,694,601],[538,465,680,575],[730,430,850,590]]
  self.assertEqual(set(deduplicate(boxes,[.7,.95,.8])),{0,2})
  self.assertEqual(len(deduplicate([[0,0,100,100],[80,0,180,100]],[.8,.9])),2)
 def test_crop_ranking_keeps_time_coverage_and_best_birds(self):
  rows=[{'frame':f,'at':f,'quality':q} for f in range(12) for q in (1,10,5)]
  selected=select_crops(rows)
  self.assertEqual(len(selected),18);self.assertEqual({r['frame'] for r in selected},set(range(12)))
  self.assertTrue(all(r['quality']>=5 for r in selected))
 def test_retry_is_shifted_bounded_and_only_for_unknown(self):
  sources=[{'id':'c','started_at':100,'ended_at':120}];events=[{'started_at':101,'ended_at':119}]
  a=plan_frames(sources,events,12,.75);b=plan_frames(sources,events,12,.25)
  self.assertFalse({r['at'] for r in a}&{r['at'] for r in b})
  g={'id':'v','raw_event_ids':['v'],'last_activity_at':120};first=identity(g,['c']);second=identity(g,['c'],True)
  self.assertIs(next_attempt(g,['c'],{},None,None),False)
  self.assertIsNone(next_attempt(g,['c'],{'ai:v2:submitted:v':first},'queued',None))
  meta={'ai:v2:done:v':first,'ai:v2:submitted:v':first}
  self.assertIsNone(next_attempt(g,['c'],meta,'identified','frame_agreement'))
  self.assertIs(next_attempt(g,['c'],meta,'unknown','no_bird_detection'),True)
  meta['ai:v2:submitted:v']=second
  self.assertIsNone(next_attempt(g,['c'],meta,'unknown','no_bird_detection'))
  old_second=identity(g,['c'],True,legacy_retry=True)
  self.assertIsNone(next_attempt(g,['c'],{'ai:v2:done:v':old_second},'unknown','no_bird_detection'))
  self.assertIsNone(next_attempt(g,['c'],{},'identified','frame_agreement'))
  self.assertNotEqual(second,old_second)
 def test_dense_retry_protocol_allows_36_but_keeps_first_pass_bounded(self):
  raw=base64.b64encode(b'\xff\xd8x').decode()
  job={'id':'retry-test','version':RETRY_VERSION,'clip_id':'clip','visits':[{'id':'v','start':100,'end':120}],'frames':[{'at':101+i/3,'jpeg':raw} for i in range(36)]}
  self.assertEqual(len(ai_store.validate_job(job)[3]),36)
  with self.assertRaises(ValueError):ai_store.validate_job({**job,'version':VERSION})
  with self.assertRaises(ValueError):ai_store.validate_job({**job,'frames':job['frames']+[job['frames'][0]]})
 def test_native_crop_precedes_scaling(self):
  sources=[{'id':'c','started_at':100,'ended_at':120,'path':'recording.mp4'}];events=[{'started_at':101,'ended_at':119}];commands=[]
  def run(cmd,**kwargs):
   commands.append(cmd);return type('Result',(),{'returncode':0,'stdout':b'\xff\xd8frame'})()
  with patch('feeder_ai_sampling.subprocess.run',run):frames,info=extract_group(sources,events)
  self.assertEqual(len(frames),12);self.assertEqual(info['detail_frames'],9)
  filters=[cmd[cmd.index('-vf')+1] for cmd in commands]
  self.assertTrue(all(f.index('crop=')<f.index('scale=') for f in filters if 'crop=' in f))
 def test_view_survives_staged_transfer(self):
  old=ai_store.ROOT
  try:
   with tempfile.TemporaryDirectory() as folder:
    ai_store.ROOT=Path(folder);raw=b'\xff\xd8'+b'x'*100000
    job={'id':'detail-test','version':VERSION,'clip_id':'clip','daylight':True,'visits':[{'id':'v','start':100,'end':120}],'frames':[{'at':101+i,'view':'feeder' if i%2 else 'full','jpeg':base64.b64encode(raw).decode()} for i in range(12)],'selection':{'retry_pass':1,'detail_frames':6}}
    upload_job(lambda cfg,path,p:ai_store.receive(p),{},job)
    with ai_store.connect() as c:m=json.loads(c.execute('select manifest from jobs').fetchone()[0])
    self.assertEqual([f['view'] for f in m['frames']],[f['view'] for f in job['frames']]);self.assertEqual(m['selection']['retry_pass'],1)
  finally:ai_store.ROOT=old
