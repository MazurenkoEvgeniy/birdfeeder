#!/usr/bin/env python3
"""CPU-only BioCLIP inference on completed-clip stills; no camera/API calls."""
import argparse,gc,hashlib,json,os,sqlite3,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import ai_store
from decisions import decide
MODEL_REVISION='ce901ab3c6a913f9e9ef94ce6d27761069f4f01c'
VERSION='bioclip-v1-cpu-20261108'

def prepare():
 import torch,open_clip,numpy as np
 from huggingface_hub import hf_hub_download
 from torchvision import transforms
 from torchvision.models.detection import ssdlite320_mobilenet_v3_large,SSDLite320_MobileNet_V3_Large_Weights
 torch.set_num_threads(1);torch.set_num_interop_threads(1)
 labels=json.loads(Path(__file__).with_name('species.json').read_text())
 weight=hf_hub_download('imageomics/bioclip','open_clip_pytorch_model.bin',revision=MODEL_REVISION)
 model=open_clip.create_model('ViT-B-16',device='meta')
 state=torch.load(weight,map_location='cpu',mmap=True,weights_only=True)
 if 'state_dict' in state:state=state['state_dict']
 model.load_state_dict(state,assign=True);model.eval();del state
 cache=ai_store.ROOT/('text-'+hashlib.sha256((MODEL_REVISION+json.dumps(labels)).encode()).hexdigest()[:16]+'.npy')
 if cache.exists():features=torch.from_numpy(np.load(cache,allow_pickle=False))
 else:
  tokenizer=open_clip.get_tokenizer('ViT-B-16');vectors=[]
  with torch.inference_mode():
   for sci,ru,en in labels+[['unknown','Неизвестный вид','unidentified bird']]:
    prompts=[f'a photo of a {en}, {sci}.',f'a close-up photo of a {en}.',f'a photo of the bird {sci}.']
    emb=model.encode_text(tokenizer(prompts));emb=emb/emb.norm(dim=-1,keepdim=True);vec=emb.mean(0);vectors.append(vec/vec.norm())
  features=torch.stack(vectors).T.contiguous();np.save(cache,features.numpy(),allow_pickle=False)
 visual=model.visual.eval();scale=float(model.logit_scale.exp().detach());del model;gc.collect()
 detector=ssdlite320_mobilenet_v3_large(weights=SSDLite320_MobileNet_V3_Large_Weights.COCO_V1,progress=False).eval()
 normalize=transforms.Compose([transforms.Resize(224,interpolation=transforms.InterpolationMode.BICUBIC),transforms.CenterCrop(224),transforms.ToTensor(),transforms.Normalize((.48145466,.4578275,.40821073),(.26862954,.26130258,.27577711))])
 return torch,visual,scale,features,detector,normalize,labels

def infer(manifest,models):
 from PIL import Image
 from torchvision.transforms.functional import to_tensor
 from torchvision.ops import nms
 torch,visual,scale,features,detector,normalize,labels=models;detections=[]
 with torch.inference_mode():
  for idx,frame in enumerate(manifest['frames']):
   with Image.open(frame['file']) as src:image=src.convert('RGB')
   if image.width*image.height>2500000:raise ValueError('oversize')
   boxes=[];scores=[]
   # A second, overlapping feeder crop improves small-bird detection. No new stream.
   for region in [(0,0,image.width,image.height),(0,0,round(image.width*.75),image.height),(round(image.width*.12),round(image.height*.35),round(image.width*.67),image.height)]:
    view=image.crop(region)
    pred=detector([to_tensor(view)])[0]
    for box,score,label in zip(pred['boxes'],pred['scores'],pred['labels']):
     if int(label)==16 and float(score)>=.4:
      box=box+torch.tensor([region[0],region[1],region[0],region[1]]);boxes.append(box);scores.append(score)
   if not boxes:continue
   keep=nms(torch.stack(boxes),torch.stack(scores),.45)[:3]
   for box_idx in keep:
    box=boxes[int(box_idx)].tolist();x1,y1,x2,y2=box;pad=.12*max(x2-x1,y2-y1)
    crop=image.crop((max(0,int(x1-pad)),max(0,int(y1-pad)),min(image.width,int(x2+pad)),min(image.height,int(y2+pad))))
    if min(crop.size)<20:continue
    emb=visual(normalize(crop).unsqueeze(0));emb=emb/emb.norm(dim=-1,keepdim=True);similarity=(emb@features)[0];probs=(scale*similarity).softmax(dim=0);top=probs.topk(2);k=int(top.indices[0]);score=float(top.values[0]);margin=score-float(top.values[1]);cosine=float(similarity[k])
    if k<len(labels):sci,ru,en=labels[k];sid=hashlib.sha256(sci.encode()).hexdigest()[:32]
    else:sci,ru,sid='','Неизвестный вид','unknown'
    detections.append({'frame':idx,'at':frame['at'],'species_id':sid,'scientific_name':sci,'russian_name':ru,'score':round(score,5),'margin':round(margin,5),'cosine':round(cosine,5),'box':[round(v,1) for v in box]})
 return {'model':'BioCLIP ViT-B/16','version':VERSION,'model_revision':MODEL_REVISION,'analyzed_at':time.time(),'clip_id':manifest['clip_id'],'visits':[{'visit_id':v['id'],**decide(detections,v)} for v in manifest['visits']],'detections':detections,'score_kind':'relative_softmax_not_probability'}

def release_frames(manifest):
 for f in manifest.get('frames',[]):
  p=Path(f['file'])
  if p.is_relative_to(ai_store.ROOT/'frames'):p.unlink(missing_ok=True)

def main():
 os.umask(0o077);ai_store.connect().close();now=time.time()
 with ai_store.connect() as c:
  c.execute("UPDATE jobs SET state='pending' WHERE state='running' AND updated<?",(now-600,))
  rows=c.execute("SELECT * FROM jobs WHERE state='pending' ORDER BY created LIMIT 3").fetchall()
 if '--prepare' in sys.argv:prepare();print('MODEL_READY',flush=True);return
 models=None
 for row in rows:
  manifest=json.loads(row['manifest'])
  with ai_store.connect() as c:c.execute("UPDATE jobs SET state='running',updated=?,attempts=attempts+1 WHERE id=?",(time.time(),row['id']))
  try:
   if time.time()-row['created']>86400 or not manifest['daylight']:
    reason='expired' if time.time()-row['created']>86400 else 'outside_daylight'
    result={'model':'BioCLIP ViT-B/16','version':VERSION,'analyzed_at':time.time(),'clip_id':manifest['clip_id'],'visits':[{'visit_id':v['id'],'status':'unknown','reason':reason,'bird_detected':None,'species':[]} for v in manifest['visits']]}
   else:
    if models is None:models=prepare()
    result=infer(manifest,models)
   with ai_store.connect() as c:c.execute("UPDATE jobs SET state='done',result=?,updated=? WHERE id=?",(json.dumps(result),time.time(),row['id']))
   release_frames(manifest);print('AI_DONE',row['id'],'DETECTIONS',len(result.get('detections',[])),flush=True)
  except Exception as exc:
   print('AI_FAILED',row['id'],type(exc).__name__,flush=True)
   with ai_store.connect() as c:
    if row['attempts']>=2:
     result={'model':'BioCLIP ViT-B/16','version':VERSION,'analyzed_at':time.time(),'clip_id':manifest['clip_id'],'visits':[{'visit_id':v['id'],'status':'unknown','reason':'processing_error','bird_detected':None,'species':[]} for v in manifest['visits']]}
     c.execute("UPDATE jobs SET state='done',result=?,updated=? WHERE id=?",(json.dumps(result),time.time(),row['id']));release_frames(manifest)
    else:c.execute("UPDATE jobs SET state='pending',updated=? WHERE id=?",(time.time(),row['id']))
 # Hard expiry even if the model could not run; no frame retained beyond one day.
 for p in (ai_store.ROOT/'frames').glob('*/*.jpg'):
  if time.time()-p.stat().st_mtime>86400:p.unlink(missing_ok=True)

if __name__=='__main__':main()
