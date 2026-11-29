import hashlib,importlib.util,json,sqlite3,sys,tempfile,time,unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'controller/scripts'),str(ROOT/'scripts'),str(ROOT/'web/bioclip')]
from feeder_ai_sampling import plan_frames,VERSION,RETRY_VERSION,WATCH_VERSION
from feeder_ai_details import public_details
from decisions import decide_grouped
from init_db import initialize
from feeder_bioclip_v2 import remember,apply_group_result,identity,scheduled_groups,remember_scheduling,SCHEDULE_KEY
from feeder_sparrow_backfill import backfill

class GroupedRecognitionTests(unittest.TestCase):
 def test_completed_review_can_be_published_without_overwriting_manual_labels(self):
  with tempfile.TemporaryDirectory() as folder:
   db=Path(folder)/'main.sqlite3';initialize(db,ROOT/'database/schema.sql',{'camera_id':'c','timezone':'Europe/Moscow'},{'latitude':0,'longitude':0})
   with sqlite3.connect(db) as c:
    c.row_factory=sqlite3.Row
    start=datetime(2026,11,27,8,tzinfo=ZoneInfo('Europe/Moscow')).timestamp()
    scientific='Passer montanus'
    sid=hashlib.sha256(scientific.encode()).hexdigest()[:32]
    jobs=[]
    c.execute("INSERT INTO meta VALUES('new-species:initialized','1')")
    for ident,at in [('first',start),('manual',start+120)]:
     c.execute('INSERT INTO visits(id,camera_id,started_at,ended_at,source) VALUES(?,?,?,?,?)',(ident,'c',at,at+5,'motion'))
     job='review-'+ident;clip='clip-'+ident
     c.execute("INSERT INTO clips(id,camera_id,started_at,ended_at,duration_seconds,status) VALUES(?,?,?,?,?,'available')",(clip,'c',at,at+5,5))
     registered_clips=[{'id':clip}]
     diagnostics={}
     if ident=='manual':
      registered_clips.append({'id':'clip-first'})
      diagnostics={'missing_source_clips':1,'source_clips':1}
     remember(c,job,{'id':ident,'raw_event_ids':[ident]},registered_clips,review=True)
     c.execute('INSERT INTO meta VALUES(?,?)',('ai:v2:reviewed:'+job,'frame_agreement'))
     jobs.append({'id':job,'frames_at':[at+1,at+2],'result':{'version':WATCH_VERSION,'model':'WatchMyBirds EfficientNet-B2','clip_id':clip,'analyzed_at':start+600,'visits':[{'visit_id':ident,'status':'identified','reason':'frame_agreement','diagnostics':diagnostics,'species':[{'id':sid,'scientific_name':scientific,'russian_name':'Полевой воробей','score':.8}]}]}})
    c.execute("INSERT INTO meta VALUES('ai:manual:manual','{}')")
    snapshot={'date':'2026-11-27','expected':2,'jobs':jobs}
    self.assertEqual(backfill(c,snapshot),{'applied':1,'protected':1,'unavailable':0,'covered_clips':2})
    self.assertIsNone(c.execute("SELECT latest_ai_analysis_id FROM visits WHERE id='manual'").fetchone()[0])
    self.assertEqual(c.execute('SELECT russian_name FROM species WHERE id=?',(sid,)).fetchone()[0],'Полевой воробей')
    self.assertEqual(json.loads(c.execute('SELECT v FROM meta WHERE k=?',('new-species:'+sid,)).fetchone()[0])['status'],'baseline')
    backfill(c,snapshot)
    self.assertEqual(c.execute('SELECT count(*) FROM ai_analyses').fetchone()[0],1)

 def test_first_passes_get_priority_with_one_retry_slot_after_three(self):
  groups=[{'id':'retry','started_at':10},{'id':'new','started_at':20}];raw={'retry':{'latest_ai_analysis_id':'a'},'new':{'latest_ai_analysis_id':None}}
  self.assertEqual([g['id'] for g in scheduled_groups(groups,raw,{})],['new','retry'])
  self.assertEqual([g['id'] for g in scheduled_groups(groups,raw,{SCHEDULE_KEY:'3'})],['retry','new'])
  c=sqlite3.connect(':memory:');c.execute('CREATE TABLE meta(k PRIMARY KEY,v)')
  for _ in range(3):remember_scheduling(c,False)
  self.assertEqual(c.execute('SELECT v FROM meta').fetchone()[0],'3')
  remember_scheduling(c,True);self.assertEqual(c.execute('SELECT v FROM meta').fetchone()[0],'0')
 def test_sampling_uses_activity_and_multiple_recordings(self):
  sources=[{'id':'c1','started_at':100,'ended_at':120,'path':'local1'},{'id':'c2','started_at':130,'ended_at':150,'path':'local2'}]
  events=[{'started_at':105,'ended_at':107},{'started_at':135,'ended_at':137}]
  frames=plan_frames(sources,events)
  self.assertEqual({f['source']['id'] for f in frames},{'c1','c2'})
  self.assertLessEqual(len(frames),18);self.assertGreaterEqual(len(frames),8)
  self.assertTrue(all(any(e['started_at']<=f['at']<=e['ended_at'] for e in events) for f in frames))
  self.assertEqual(plan_frames(sources,[{'started_at':180,'ended_at':190}]),[])
 def test_whole_visit_agreement_and_explanations(self):
  visit={'id':'v','start':100,'end':120};manifest={'frames':[{'at':101},{'at':115}],'selection':{'candidate_frames':4}}
  def detection(at,frame,species='tit',score=.8):return {'at':at,'frame':frame,'species_id':species,'score':score,'margin':.3,'cosine':.2,'scientific_name':'Parus major','russian_name':'Great tit'}
  result=decide_grouped([detection(101,0),detection(115,1)],visit,manifest)
  self.assertEqual(result['status'],'identified');self.assertEqual(result['diagnostics']['qualified_frames'],2)
  self.assertEqual(decide_grouped([],visit,manifest)['reason'],'no_bird_detection')
  self.assertEqual(decide_grouped([detection(101,0,score=.4)],visit,manifest)['reason'],'low_confidence')
  self.assertEqual(decide_grouped([detection(101,0)],visit,manifest)['reason'],'insufficient_evidence')
  self.assertEqual(decide_grouped([detection(101,0),detection(115,1,'sparrow')],visit,manifest)['reason'],'conflicting_species')
 def test_diagnostics_allowlist_hides_arbitrary_data(self):
  self.assertEqual(public_details({'reason':'low_confidence','selected_frames':12,'bird_frames':3,'token':'secret','path':'private','error':'sensitive'}),{'reason':'low_confidence','selected_frames':12,'bird_frames':3})
  self.assertNotIn('bird_frames',public_details({'bird_frames':True}))
 def test_group_import_preserves_history_and_deduplicates(self):
  with tempfile.TemporaryDirectory() as folder:
   db=Path(folder)/'main.sqlite3';initialize(db,ROOT/'database/schema.sql',{'camera_id':'c','timezone':'Europe/Moscow'},{'latitude':0,'longitude':0})
   with sqlite3.connect(db) as c:
    c.row_factory=sqlite3.Row
    for ident,start,end in [('v1',100,103),('v2',110,113)]:c.execute('INSERT INTO visits(id,camera_id,started_at,ended_at,source) VALUES(?,?,?,?,?)',(ident,'c',start,end,'motion'))
    c.execute("INSERT INTO ai_analyses(id,visit_id,model_version,status,analyzed_at) VALUES('old','v1','v1','unknown',10)")
    group={'id':'v1','raw_event_ids':['v1','v2'],'last_activity_at':113};clips=[{'id':'clip'}];ident=identity(group,['clip']);remember(c,ident,group,clips)
    scientific='Parus major';sid=hashlib.sha256(scientific.encode()).hexdigest()[:32]
    result={'version':VERSION,'model':'BioCLIP ViT-B/16','analyzed_at':20,'visits':[{'visit_id':'v1','status':'identified','reason':'frame_agreement','diagnostics':{'selected_frames':12,'bird_frames':4},'species':[{'id':sid,'scientific_name':scientific,'russian_name':'Great tit','score':.8}]}]}
    apply_group_result(c,ident,result);apply_group_result(c,ident,result)
    self.assertEqual(c.execute('SELECT COUNT(*) FROM visits').fetchone()[0],2);self.assertEqual(c.execute('SELECT COUNT(*) FROM ai_analyses').fetchone()[0],3);self.assertEqual(c.execute('SELECT COUNT(*) FROM bird_observations').fetchone()[0],2)
    self.assertTrue(all(r[0]=='identified' for r in c.execute('SELECT ai_status FROM visits')))
    before=[r[0] for r in c.execute('SELECT latest_ai_analysis_id FROM visits ORDER BY id')]
    c.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',('ai:v2:latest:v1','newer-job'));apply_group_result(c,ident,result)
    self.assertEqual(before,[r[0] for r in c.execute('SELECT latest_ai_analysis_id FROM visits ORDER BY id')])
    c.execute('INSERT INTO meta VALUES(?,?)',('ai:manual:v1',json.dumps({'reviewed':True})))
    newer=identity(group,['new-clip'],True);remember(c,newer,group,[{'id':'new-clip'}]);apply_group_result(c,newer,{**result,'version':RETRY_VERSION})
    after=[r[0] for r in c.execute('SELECT latest_ai_analysis_id FROM visits ORDER BY id')]
    self.assertEqual(after[0],before[0])
    self.assertNotEqual(after[1],before[1])
    self.assertEqual(c.execute('SELECT model_version FROM ai_analyses WHERE id=?',(after[1],)).fetchone()[0],RETRY_VERSION)
    c.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',('ai:v2:latest:v1',ident));apply_group_result(c,ident,result)
    self.assertEqual(after,[r[0] for r in c.execute('SELECT latest_ai_analysis_id FROM visits ORDER BY id')])
    import feeder_bioclip as legacy
    c.execute("INSERT INTO clips(id,camera_id,started_at,ended_at,duration_seconds,status) VALUES('clip','c',100,120,20,'available')")
    for vid in ['v1','v2']:c.execute('INSERT INTO visit_clips(id,visit_id,clip_id) VALUES(?,?,?)',('link-'+vid,vid,'clip'))
    old_result={'clip_id':'clip','version':legacy.VERSION,'model':'BioCLIP ViT-B/16','analyzed_at':30,'visits':[{'visit_id':v,'status':'unknown','species':[]} for v in ['v1','v2']]}
    legacy.apply_result(c,legacy.job_id('clip'),old_result)
    self.assertEqual(after,[r[0] for r in c.execute('SELECT latest_ai_analysis_id FROM visits ORDER BY id')])
    watch=identity(group,['clip'],watch=True)
    self.assertNotEqual(ident,watch)
    remember(c,watch,group,clips)
    watch_result={**result,'version':WATCH_VERSION,'model':'WatchMyBirds EfficientNet-B2'}
    broken={**watch_result,'visits':[{'visit_id':'v1','status':'unknown','reason':'processing_error','species':[]}]}
    apply_group_result(c,watch,broken)
    self.assertEqual(after,[r[0] for r in c.execute('SELECT latest_ai_analysis_id FROM visits ORDER BY id')])
    apply_group_result(c,watch,watch_result)
    later=[r[0] for r in c.execute('SELECT latest_ai_analysis_id FROM visits ORDER BY id')]
    self.assertEqual(later[0],before[0])
    self.assertNotEqual(later[1],after[1])
    remember(c,newer,group,[{'id':'new-clip'}])
    apply_group_result(c,newer,{**result,'version':RETRY_VERSION,'clip_id':'new-clip'})
    self.assertEqual(later,[r[0] for r in c.execute('SELECT latest_ai_analysis_id FROM visits ORDER BY id')])
    analysis_count=c.execute('SELECT count(*) FROM ai_analyses').fetchone()[0]
    remember(c,'review-job',group,clips,review=True)
    apply_group_result(c,'review-job',watch_result)
    self.assertEqual(c.execute("SELECT v FROM meta WHERE k='ai:v2:latest:v1'").fetchone()[0],newer)
    self.assertEqual(c.execute("SELECT v FROM meta WHERE k='ai:v2:reviewed:review-job'").fetchone()[0],'frame_agreement')
    self.assertEqual(c.execute('SELECT count(*) FROM ai_analyses').fetchone()[0],analysis_count)
