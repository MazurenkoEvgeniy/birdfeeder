import json,sqlite3,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'controller/scripts'))
import feeder_new_species as n
class NewSpeciesTests(unittest.TestCase):
 def test_baseline_and_first_visit(self):
  c=sqlite3.connect(':memory:')
  c.executescript('CREATE TABLE meta(k TEXT PRIMARY KEY,v TEXT);CREATE TABLE visits(id TEXT,started_at REAL,latest_ai_analysis_id TEXT);CREATE TABLE ai_analyses(id TEXT,status TEXT,analyzed_at REAL);CREATE TABLE species(id TEXT,scientific_name TEXT,russian_name TEXT);CREATE TABLE bird_observations(analysis_id TEXT,species_id TEXT);')
  c.execute("INSERT INTO species VALUES('old','Old bird','Old')");c.execute("INSERT INTO ai_analyses VALUES('a','identified',2)");c.execute("INSERT INTO visits VALUES('v',1,'a')");c.execute("INSERT INTO bird_observations VALUES('a','old')")
  self.assertTrue(n.initialize(c,10));self.assertEqual(n.candidates(c),[])
  c.execute("INSERT INTO species VALUES('new','New bird','New')");c.execute("INSERT INTO ai_analyses VALUES('b','identified',20)");c.execute("INSERT INTO visits VALUES('later',15,'b')");c.execute("INSERT INTO visits VALUES('first',11,'b')");c.execute("INSERT INTO bird_observations VALUES('b','new')")
  c.execute("INSERT INTO species VALUES('sparrow','Passer sp','Воробей')");c.execute("INSERT INTO bird_observations VALUES('b','sparrow')")
  self.assertFalse(n.initialize(c,21));self.assertEqual([row['visit_id'] for row in n.candidates(c)],['first'])
  c.execute('INSERT INTO meta VALUES(?,?)',('new-species:new',json.dumps({'status':'sent','at':20})));self.assertEqual(n.candidates(c),[])
  c.execute('UPDATE meta SET v=? WHERE k=?',(json.dumps({'status':'uncertain','at':20}),'new-species:new'));self.assertEqual(n.candidates(c),[])
 def test_catalog_and_caption_safety(self):
  root=Path(__file__).resolve().parents[1];catalog=json.loads((root/'content/species_descriptions.ru.json').read_text())['species'];models=json.loads((root/'web/bioclip/species.json').read_text())
  self.assertEqual({r['scientific_name'] for r in catalog},{r[0] for r in models})
  for entry in catalog:self.assertLess(len(n.caption({'started_at':1794320000},entry,33,2.5)),4096)
  entry={**catalog[0],'name':'<bird> & test'};self.assertIn('&lt;bird&gt; &amp; test',n.caption({'started_at':1794320000},entry,1))
if __name__=='__main__':unittest.main()
