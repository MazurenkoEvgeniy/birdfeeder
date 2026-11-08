import sqlite3, sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'controller/scripts'))
from feeder_temperature import migrate,parse_reading,report_line,SENSOR

class TemperatureTests(unittest.TestCase):
 def setUp(self):
  self.c=sqlite3.connect(':memory:');self.c.execute('PRAGMA foreign_keys=ON')
  self.c.executescript("CREATE TABLE cameras(id TEXT PRIMARY KEY); INSERT INTO cameras VALUES('cam'); CREATE TABLE visits(id TEXT PRIMARY KEY,camera_id TEXT REFERENCES cameras(id),started_at REAL); CREATE TABLE sync_outbox(sequence INTEGER PRIMARY KEY,entity_type TEXT,entity_id TEXT,operation TEXT); PRAGMA user_version=2;")
  self.c.execute("INSERT INTO visits VALUES('historical','cam',800)");self.c.commit()
  migrate(self.c)
 def tearDown(self):self.c.close()
 def sample(self,ident,at,value=3.5,status='valid'):
  self.c.execute('INSERT INTO temperature_measurements VALUES(?,?,?,?,?)',(ident,SENSOR,at,value,status))
 def visit(self,ident,at):
  self.c.execute('INSERT INTO visits(id,camera_id,started_at) VALUES(?,?,?)',(ident,'cam',at))
  return self.c.execute('SELECT temperature_measurement_id FROM visits WHERE id=?',(ident,)).fetchone()[0]
 def test_fresh_stale_future_failed_and_boundary(self):
  self.sample('ok',1000)
  self.assertIsNone(self.visit('future',999))
  self.assertEqual(self.visit('fresh',1000),'ok')
  self.assertEqual(self.visit('boundary',1600),'ok')
  self.assertIsNone(self.visit('stale',1600.01))
  self.sample('bad',1100,None,'read_error')
  self.assertIsNone(self.visit('after-error',1101))
  self.sample('recovered',1200,3.7)
  self.assertEqual(self.visit('recovery',1201),'recovered')
  self.assertFalse(self.c.execute('PRAGMA foreign_key_check').fetchall())
 def test_idempotence_no_historical_backfill_and_sync(self):
  self.sample('ok',1000);self.c.commit();migrate(self.c)
  self.assertEqual(self.c.execute('PRAGMA user_version').fetchone()[0],3)
  self.assertIsNone(self.c.execute("SELECT temperature_measurement_id FROM visits WHERE id='historical'").fetchone()[0])
  self.assertEqual(self.c.execute('SELECT entity_type FROM sync_outbox').fetchone()[0],'temperature_measurements')
 def test_crc_negative_and_power_on(self):
  self.assertEqual(parse_reading('aa : crc=aa YES\naa t=-4250\n'),-4.25)
  for raw in ['aa : crc=bb NO\naa t=1000','aa YES\naa t=85000','aa YES\naa t=126000','aa YES\nbad']:
   with self.assertRaises(ValueError):parse_reading(raw)
 def test_report_missing_partial_and_stats(self):
  self.assertIn('нет измерений',report_line(self.c,0,10000))
  self.sample('a',1000,-2);self.sample('b',1300,4)
  line=report_line(self.c,0,10000)
  self.assertIn('-2.0…+4.0',line);self.assertIn('средняя +1.0',line);self.assertIn('неполные',line)
