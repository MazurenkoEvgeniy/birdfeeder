import sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'web/bioclip'))
from accuracy import square_bounds,verified
from decisions import decide_accuracy
from model_runtime import text_cache_key

class AccuracyTests(unittest.TestCase):
 def test_crop_preserves_long_bird_and_stays_square_at_edge(self):
  for box in ([300,450,600,550],[0,0,150,80],[1150,600,1270,715]):
   x1,y1,x2,y2=square_bounds(box,(1280,720))
   self.assertLessEqual(abs((x2-x1)-(y2-y1)),1)
   self.assertLessEqual(x1,box[0]);self.assertLessEqual(y1,box[1]);self.assertGreaterEqual(x2,box[2]);self.assertGreaterEqual(y2,box[3])
 def test_different_names_and_low_margin_cannot_confirm(self):
  a={'species_id':'blue'};b={'species_id':'great','score':.9,'margin':.8,'cosine':.3}
  self.assertFalse(verified(a,b));b['species_id']='blue';self.assertTrue(verified(a,b));b['margin']=.01;self.assertFalse(verified(a,b))
 def test_cross_prompt_and_temporal_confirmation(self):
  visit={'start':100,'end':110};manifest={'frames':[{'at':101},{'at':102}]}
  def det(t,f,ok=True):return {'frame':f,'at':t,'verified':ok,'species_id':'blue','scientific_name':'Cyanistes caeruleus','russian_name':'Blue tit','score':.9,'margin':.7,'cosine':.3}
  self.assertEqual(decide_accuracy([det(101,0,False),det(102,1,False)],visit,manifest)['reason'],'prompt_disagreement')
  self.assertEqual(decide_accuracy([det(101,0),det(101.1,1)],visit,manifest)['status'],'unknown')
  result=decide_accuracy([det(101,0),det(102,1)],visit,manifest)
  self.assertEqual(result['status'],'identified');self.assertEqual(result['species'][0]['scientific_name'],'Cyanistes caeruleus')
 def test_cache_is_separated_from_broken_runtime(self):
  import hashlib,json
  labels=[['Parus major','Great tit','great tit']]
  old=hashlib.sha256(('revision'+json.dumps(labels)).encode()).hexdigest()[:16]
  self.assertNotEqual(text_cache_key('revision',labels),old)
  self.assertNotEqual(text_cache_key('revision',labels),text_cache_key('other',labels))
