import io,json,sqlite3,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import backfill_telegram_previews as recovery

class RecoveryTests(unittest.TestCase):
 def test_posters_and_video_frames_restore_once(self):
  with tempfile.TemporaryDirectory() as folder:
   db=Path(folder)/'site.sqlite3';status=Path(folder)/'status.json'
   with sqlite3.connect(db) as c:
    c.executescript('CREATE TABLE records(kind TEXT,id TEXT,data TEXT); CREATE TABLE thumbnails(clip_id TEXT PRIMARY KEY,captured_at REAL,jpeg BLOB);')
    for ident,mid in [('c1',1),('c2',2)]:
     c.execute('INSERT INTO records VALUES(?,?,?)',('clips',ident,json.dumps({'id':ident,'ended_at':10})))
     c.execute('INSERT INTO records VALUES(?,?,?)',('telegram_messages',ident,json.dumps({'clip_id':ident,'chat_id':'-100123','status':'sent','message_id':mid})))
   def open_url(url,**kwargs):
    if '/1?' in url:return io.BytesIO(b'<i class="tgme_widget_message_video_thumb" style="background-image:url(\'https://cdn4.telesco.pe/file/poster\')">')
    if '/2?' in url:return io.BytesIO(b'<video src="https://cdn4.telesco.pe/file/video.mp4">')
    if url.endswith('/poster'):return io.BytesIO(b'\xff\xd8poster')
    raise AssertionError('Unexpected external URL')
   with patch.object(recovery,'urlopen',side_effect=open_url),patch.object(recovery.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=b'\xff\xd8frame')) as ff,patch.object(recovery.time,'sleep'):
    recovery.recover(db,'ExampleChannel','-100123',status_path=status)
    self.assertEqual(json.loads(status.read_text())['saved'],2);self.assertEqual(ff.call_count,1)
   with sqlite3.connect(db) as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM thumbnails').fetchone()[0],2)
   with patch.object(recovery,'urlopen',side_effect=AssertionError('Already recovered')):
    recovery.recover(db,'ExampleChannel','-100123',status_path=status)
