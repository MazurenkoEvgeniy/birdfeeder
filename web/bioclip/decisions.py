"""Conservative agreement policy; scores are not calibrated probabilities."""
from collections import defaultdict

def decide(detections,visit):
 hits=[d for d in detections if (visit.get('legacy') or visit['start']-1<=d['at']<=(visit.get('end') if visit.get('end') is not None else float('inf'))+1)]
 if not hits:return {'status':'unknown','reason':'no_bird_detection','bird_detected':None,'species':[]}
 by_species=defaultdict(list)
 for d in hits:
  if d['score']>=.55 and d['margin']>=.2 and d.get('cosine',0)>=.08 and d['species_id']!='unknown':by_species[d['species_id']].append(d)
 accepted=[]
 for sid,rows in by_species.items():
  if len({r['frame'] for r in rows})>=2:
   accepted.append({'id':sid,'scientific_name':rows[0]['scientific_name'],'russian_name':rows[0]['russian_name'],'score':round(sum(r['score'] for r in rows)/len(rows),4)})
 return {'status':'identified' if accepted else 'unknown','reason':'frame_agreement' if accepted else 'ambiguous','bird_detected':True,'species':accepted}
