import datetime as dt
import importlib.util
from pathlib import Path
import sqlite3,sys,tempfile,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'controller/scripts'))
import feeder_weekly as w

class WeeklyTests(unittest.TestCase):
 def test_schedule(self):
  sunday=dt.date(2026,11,15)
  self.assertEqual(w.week_due(sunday,dt.datetime(2026,11,15,17,5,tzinfo=w.TZ)).hour,20)
  self.assertEqual(w.week_due(sunday,dt.datetime(2026,11,15,21,15,tzinfo=w.TZ)),dt.datetime(2026,11,15,22,15,tzinfo=w.TZ))
  self.assertEqual(w.candidate_week(dt.datetime(2026,11,16,10,tzinfo=w.TZ)),(dt.date(2026,11,9),sunday))
 def test_grouped_counts_statuses_and_coverage(self):
  c=sqlite3.connect(':memory:')
  c.executescript('CREATE TABLE visits(id TEXT,started_at REAL,ended_at REAL,latest_ai_analysis_id TEXT); CREATE TABLE ai_analyses(id TEXT,status TEXT,model_version TEXT,analyzed_at REAL); CREATE TABLE bird_observations(analysis_id TEXT,species_id TEXT); CREATE TABLE species(id TEXT,russian_name TEXT); CREATE TABLE temperature_measurements(observed_at REAL,temperature_c REAL,status TEXT); CREATE TABLE collection_sessions(started_at REAL,ended_at REAL,last_heartbeat_at REAL);')
  start=dt.date(2026,11,9);a=dt.datetime(2026,11,9,7,tzinfo=w.TZ).timestamp();windows=[{'local_date':'2026-11-09','dawn_at':a,'dusk_at':a+3600}]
  c.executemany('INSERT INTO visits VALUES(?,?,?,?)',[('one',a+10,a+15,'old'),('two',a+20,a+25,'new'),('three',a+60,a+65,'unknown'),('night',a-100,a-90,None),('failed',a+200,a+210,'failed')])
  c.executemany('INSERT INTO ai_analyses VALUES(?,?,?,?)',[('old','identified','old',1),('new','identified',w.VERSIONS[-1],2),('unknown','unknown',w.VERSIONS[-1],3),('failed','failed',w.VERSIONS[-1],4)])
  c.execute("INSERT INTO species VALUES('bird','Лазоревка')");c.executemany('INSERT INTO bird_observations VALUES(?,?)',[('old','bird'),('new','bird')])
  c.execute('INSERT INTO collection_sessions VALUES(?,?,?)',(a,a+3600,a+3600))
  r=w.summarize(c,start,windows)
  self.assertEqual((r['total'],r['identified'],r['unknown']),(3,1,1));self.assertEqual(r['counts']['bird'],1)
  self.assertTrue(w.complete(c,windows));c.execute('DELETE FROM collection_sessions');self.assertFalse(w.complete(c,windows))
  text=w.format_report(start,r,r,'https://example.test',True,False)
  self.assertIn('50% обработанных',text);self.assertIn('неполные',text);self.assertNotIn('BioCLIP',text);self.assertNotIn('чем за прошлую',text)
  c.close()
if __name__=='__main__':unittest.main()
