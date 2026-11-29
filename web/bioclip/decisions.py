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

GROUPED_VERSION='bioclip-v2-grouped-20261109'

def decide_grouped(detections,visit,manifest):
    result=decide(detections,visit)
    end=visit.get('end') if visit.get('end') is not None else float('inf')
    hits=[d for d in detections if visit['start']-1<=d['at']<=end+1]
    frames=[f for f in manifest['frames'] if visit['start']-1<=f['at']<=end+1]
    qualified=[d for d in hits if d['score']>=.55 and d['margin']>=.2 and d.get('cosine',0)>=.08 and d['species_id']!='unknown']
    diagnostics={**manifest.get('selection',{}),'selected_frames':len(frames),'bird_frames':len({d['frame'] for d in hits}),'qualified_frames':len({d['frame'] for d in qualified}),'candidate_species':len({d['species_id'] for d in qualified})}
    if result['status']=='identified':reason='frame_agreement'
    elif len(frames)<2:reason='insufficient_frames'
    elif not hits:reason='no_bird_detection'
    elif not qualified:reason='low_confidence'
    elif diagnostics['qualified_frames']<2:reason='insufficient_evidence'
    else:reason='conflicting_species'
    return {**result,'reason':reason,'diagnostics':diagnostics}


def decide_accuracy(detections,visit,manifest):
    end=visit.get('end') if visit.get('end') is not None else float('inf')
    hits=[d for d in detections if visit['start']-1<=d['at']<=end+1]
    checked=[d for d in detections if d.get('verified') is True]
    result=decide_grouped(checked,visit,manifest)
    result['diagnostics']['bird_frames']=len({d['frame'] for d in hits})
    if hits:result['bird_detected']=True
    if hits and not any(d.get('verified') is True for d in hits):result['reason']='prompt_disagreement'
    # Require distinct frames separated in time, not two copies of one instant.
    accepted=[]
    for sp in result['species']:
        rows=[d for d in checked if d['species_id']==sp['id'] and visit['start']-1<=d['at']<=end+1 and d['score']>=.55 and d['margin']>=.2 and d.get('cosine',0)>=.08]
        if max(d['at'] for d in rows)-min(d['at'] for d in rows)>=.5:accepted.append(sp)
    if result['species'] and not accepted:result.update(status='unknown',reason='insufficient_evidence')
    result['species']=accepted
    return result
