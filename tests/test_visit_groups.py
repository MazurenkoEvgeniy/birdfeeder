import ast,collections,datetime as dt,io,sqlite3,sys,tempfile,time,unittest
from contextlib import redirect_stdout
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'controller/scripts'),str(ROOT/'scripts')]
from visit_groups import group_visits,groups_from_db
from init_db import initialize

class VisitGroupTests(unittest.TestCase):
 def test_exact_gap_overlap_stable_ids_and_source_preservation(self):
  rows=[{'id':'a','started_at':100,'ended_at':102},{'id':'b','started_at':112,'ended_at':115},{'id':'c','started_at':125.001,'ended_at':130}]
  original=[r.copy() for r in rows];groups=group_visits(rows)
  self.assertEqual([g['raw_event_ids'] for g in groups],[['a','b'],['c']]);self.assertEqual(groups[0]['ended_at'],115);self.assertEqual(groups[0]['id'],'a');self.assertEqual(rows,original)
  self.assertEqual(group_visits(rows,now=120)[0]['ended_at'],None)
  self.assertEqual(group_visits(rows,now=125)[0]['ended_at'],115)
  overlap=group_visits([{'id':'a','started_at':100,'ended_at':150},{'id':'b','started_at':110,'ended_at':120},{'id':'c','started_at':159,'ended_at':160}])
  self.assertEqual(len(overlap),1);self.assertEqual(overlap[0]['last_activity_at'],160)
 def test_daylight_midnight_and_cameras_are_separate(self):
  start=dt.datetime(2026,11,9,7,tzinfo=ZoneInfo('Europe/Moscow')).timestamp()
  rows=[{'id':'before','camera_id':'c','started_at':start-2,'ended_at':start-1},{'id':'day','camera_id':'c','started_at':start+1,'ended_at':start+2},{'id':'other','camera_id':'other','started_at':start+1,'ended_at':start+2}]
  self.assertEqual(len(group_visits(rows,[{'camera_id':'c','local_date':'2026-11-09','dawn_at':start,'dusk_at':start+3600}])),3)
  midnight=start-7*3600
  self.assertEqual(len(group_visits([{'id':'a','started_at':midnight-2,'ended_at':midnight-1},{'id':'b','started_at':midnight+1,'ended_at':midnight+2}])),2)
 def test_wb_report_preview_uses_same_groups_without_sending(self):
  with tempfile.TemporaryDirectory() as folder:
   path=Path(folder)/'wb.sqlite3';initialize(path,ROOT/'database/schema.sql',{'camera_id':'c','timezone':'Europe/Moscow'},{'latitude':0,'longitude':0})
   tz=ZoneInfo('Europe/Moscow');start=dt.datetime(2026,11,9,7,tzinfo=tz);end=start+dt.timedelta(hours=10);stamp=start.timestamp()
   with sqlite3.connect(path) as c:
    c.execute("INSERT OR REPLACE INTO meta VALUES('started',?)",(str(stamp-864000),))
    for ident,a,b in [('a',0,2),('b',12,15),('c',26,30)]:c.execute('INSERT INTO visits(id,camera_id,started_at,ended_at,source) VALUES(?,?,?,?,?)',(ident,'c',stamp+a,stamp+b,'onvif_motion'))
    self.assertEqual(len(groups_from_db(c,stamp,end.timestamp())),2)
   module=ast.parse((ROOT/'controller/scripts/tapo_feeder_stats.py').read_text());nodes=[n for n in module.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in ['extra_metrics','report']]
   def database():return sqlite3.connect(path)
   def daylight(day):
    s=dt.datetime.combine(day,dt.time(7),tz);return s,s+dt.timedelta(hours=10)
   namespace={'dt':dt,'TZ':tz,'time':time,'collections':collections,'db':database,'daylight':daylight,'groups_from_db':groups_from_db,'SETTINGS':{'site_url':''}}
   exec(compile(ast.Module(body=nodes,type_ignores=[]),'report-preview','exec'),namespace)
   with redirect_stdout(io.StringIO()):text=namespace['report'](preview=True,day='2026-11-09')
   self.assertIn('Визитов к кормушке: 2',text);self.assertIn('0 мин 11 сек',text)
   with sqlite3.connect(path) as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM reports').fetchone()[0],0);self.assertEqual(c.execute('SELECT COUNT(*) FROM visits').fetchone()[0],3)
