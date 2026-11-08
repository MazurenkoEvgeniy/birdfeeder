import importlib.util, json, sqlite3, sys, tempfile, time, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'controller/scripts')]
from init_db import initialize
from backup_db import backup
from motion_clip_common import should_finish
import feeder_db

class CoreTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'main.sqlite3'
  self.settings={'camera_id':feeder_db.CAM,'timezone':'Europe/Moscow'}
  initialize(self.path,ROOT/'database/schema.sql',self.settings,{'latitude':0,'longitude':0})
  self.previous=feeder_db.PATH;feeder_db.PATH=self.path
 def tearDown(self):feeder_db.PATH=self.previous;self.tmp.cleanup()
 def test_initialization_refuses_overwrite(self):
  with self.assertRaises(FileExistsError):initialize(self.path,ROOT/'database/schema.sql',self.settings,{'latitude':0,'longitude':0})
  with sqlite3.connect(self.path) as c:
   self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0],2)
   self.assertEqual(c.execute('SELECT count(*) FROM cameras').fetchone()[0],1)
   self.assertEqual(c.execute('SELECT count(*) FROM visits').fetchone()[0],0)
   self.assertEqual(c.execute('SELECT entity_type FROM sync_outbox').fetchone()[0],'cameras')
 def test_visit_clip_links_and_history(self):
  feeder_db.visit();feeder_db.end_visit();f=Path(self.tmp.name)/'clip.mp4';f.write_bytes(b'test-metadata-only')
  cid=feeder_db.clip(str(f),10,time.time()-10);feeder_db.mark_deleted(f)
  with feeder_db.connect() as c:
   self.assertEqual(c.execute('SELECT count(*) FROM visit_clips WHERE clip_id=?',(cid,)).fetchone()[0],1)
   self.assertIsNone(c.execute('SELECT local_path FROM clips WHERE id=?',(cid,)).fetchone()[0])
   self.assertEqual(c.execute('SELECT path FROM clips WHERE id=?',(cid,)).fetchone()[0],str(f))
   self.assertFalse(c.execute('PRAGMA foreign_key_check').fetchall())
   self.assertGreater(c.execute('SELECT count(*) FROM sync_outbox').fetchone()[0],3)
 def test_online_backup_and_exclusive_destination(self):
  feeder_db.visit();dest=Path(self.tmp.name)/'backup.sqlite3';backup(self.path,dest)
  with sqlite3.connect(dest) as c:self.assertEqual(c.execute('SELECT count(*) FROM visits').fetchone()[0],1)
  with self.assertRaises(FileExistsError):backup(self.path,dest)
 def test_recording_boundaries(self):
  self.assertFalse(should_finish(9.9,100,0))
  self.assertFalse(should_finish(10,100,96))
  self.assertTrue(should_finish(10,100,95))
  self.assertFalse(should_finish(59.9,100,100))
  self.assertTrue(should_finish(60,100,100))

if __name__=='__main__':unittest.main()
