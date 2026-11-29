import json,os,sqlite3,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'controller/scripts'))
from feeder_thumbnails import sync_thumbnails

class ThumbnailTests(unittest.TestCase):
 def test_bounds_acknowledgement_and_failed_file_backoff(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);(root/'.storage').mkdir();videos=root/'telegram_videos/tapo_feeder';videos.mkdir(parents=True)
   db=root/'test.sqlite3'
   with sqlite3.connect(db) as c:
    c.execute('CREATE TABLE clips(id TEXT,local_path TEXT,ended_at REAL)')
    for i in range(5):
     p=videos/(str(i)+'.mp4');p.write_bytes(b'local-only');os.utime(p,(time.time()-60,time.time()-60));c.execute('INSERT INTO clips VALUES(?,?,?)',(str(i),str(p),100+i))
   uploaded=[]
   def request(path,payload):
    if path.endswith('/status'):return {'missing':payload['ids']}
    uploaded.extend(payload['images']);return {'saved':[r['clip_id'] for r in payload['images']]}
   with patch('feeder_thumbnails.subprocess.run',side_effect=[SimpleNamespace(returncode=1,stdout=b''),SimpleNamespace(returncode=0,stdout=b'\xff\xd8jpeg')]) as ff:
    sync_thumbnails(db,request,root,limit=2);self.assertEqual(ff.call_count,2)
   self.assertEqual([r['clip_id'] for r in uploaded],['1'])
   with patch('feeder_thumbnails.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=b'\xff\xd8jpeg')) as ff:
    sync_thumbnails(db,request,root,limit=1);self.assertIn('/1.mp4',ff.call_args.args[0][8])
   self.assertIn('0',json.loads((root/'.storage/birdfeeder-thumbnail-retries.json').read_text()))
