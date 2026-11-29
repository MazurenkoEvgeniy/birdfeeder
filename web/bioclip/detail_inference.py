"""Detail pass: detect first, rank bird crops, then classify a bounded selection."""
import hashlib,time
from accuracy import square_bounds,verified
from decisions import decide_accuracy
from detail import VERSION,deduplicate,crop_quality,select_crops,select_retry_crops

def infer_detail(manifest,models,detail_retry=False):
 from PIL import Image
 from torchvision.transforms.functional import to_tensor
 torch,visual,scale,features,detector,normalize,labels,verifier=models
 candidates=[];detections=[];suppressed=0;bird_frames=set()
 with torch.inference_mode():
  for idx,frame in enumerate(manifest['frames']):
   with Image.open(frame['file']) as src:image=src.convert('RGB')
   if image.width*image.height>2500000:raise ValueError('oversize')
   w,h=image.size
   regions=[(0,0,w,h)]
   if frame.get('view')=='feeder':regions.extend([(0,0,round(w*.65),h),(round(w*.35),0,w,h)])
   else:
    regions.append((round(w*.12),round(h*.35),round(w*.67),h))
    if detail_retry:regions.extend([(0,0,round(w*.7),h),(round(w*.3),0,w,h)])
   boxes=[];scores=[]
   for region in regions:
    pred=detector([to_tensor(image.crop(region))])[0]
    for box,score,label in zip(pred['boxes'],pred['scores'],pred['labels']):
     if int(label)==16 and float(score)>=.4:
      boxes.append((box+torch.tensor([region[0],region[1],region[0],region[1]])).tolist());scores.append(float(score))
   keep=deduplicate(boxes,scores);suppressed+=len(boxes)-len(keep)
   if keep:bird_frames.add(idx)
   for i in keep:
    box=boxes[i];quality=crop_quality(image,box,scores[i])
    if quality<=0:continue
    crop=image.crop(square_bounds(box,image.size));crop.thumbnail((512,512))
    candidates.append({'frame':idx,'at':frame['at'],'box':box,'quality':quality,'crop':crop})
  selected=(select_retry_crops if detail_retry else select_crops)(candidates)
  for row in selected:
   emb=visual(normalize(row['crop']).unsqueeze(0));emb=emb/emb.norm(dim=-1,keepdim=True)
   sim=(emb@features)[0];top=(scale*sim).softmax(dim=0).topk(2);k=int(top.indices[0])
   sci,ru,en=labels[k] if k<len(labels) else ('','Неизвестный вид','')
   sid=hashlib.sha256(sci.encode()).hexdigest()[:32] if sci else 'unknown'
   d={'frame':row['frame'],'at':row['at'],'box':row['box'],'quality':round(row['quality'],3),'species_id':sid,'scientific_name':sci,'russian_name':ru,'score':float(top.values[0]),'margin':float(top.values[0]-top.values[1]),'cosine':float(sim[k])}
   check=(emb@verifier)[0];ctop=(scale*check).softmax(dim=0).topk(2);ck=int(ctop.indices[0])
   secondary={'species_id':hashlib.sha256(labels[ck][0].encode()).hexdigest()[:32] if ck<len(labels) else 'unknown','score':float(ctop.values[0]),'margin':float(ctop.values[0]-ctop.values[1]),'cosine':float(check[ck])}
   d.update(secondary=secondary,verified=verified(d,secondary));detections.append(d)
 visits=[]
 for visit in manifest['visits']:
  result=decide_accuracy(detections,visit,manifest)
  result['diagnostics'].update(detected_crops=len(candidates),classified_crops=len(selected),suppressed_crops=suppressed)
  visits.append({'visit_id':visit['id'],**result})
 return {'model':'BioCLIP ViT-B/16','version':manifest.get('version',VERSION),'analyzed_at':time.time(),'clip_id':manifest['clip_id'],'visits':visits,'detections':detections,'score_kind':'relative_softmax_not_probability'}
