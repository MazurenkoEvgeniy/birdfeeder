#!/usr/bin/env python3
"""CPU-only BioCLIP inference on completed-clip stills; no camera/API calls."""
import argparse,gc,hashlib,json,os,sqlite3,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import ai_store
from decisions import decide,decide_grouped,decide_accuracy,GROUPED_VERSION
from accuracy import VERSION as ACCURACY_VERSION,square_bounds,verified
from model_runtime import restore_cpu_buffers,text_cache_key,validate_text_features
MODEL_REVISION='ce901ab3c6a913f9e9ef94ce6d27761069f4f01c'
VERSION='bioclip-v1-cpu-20261108'
WATCH_VERSION='watchmybirds-v1-20261118'
WATCH_MODEL='WatchMyBirds EfficientNet-B2'

def prepare(load_detector=True):
 import torch,open_clip,numpy as np
 from huggingface_hub import hf_hub_download
 from torchvision import transforms
 from torchvision.models.detection import ssdlite320_mobilenet_v3_large,SSDLite320_MobileNet_V3_Large_Weights
 torch.set_num_threads(1)
 if torch.get_num_interop_threads()!=1:torch.set_num_interop_threads(1)
 labels=json.loads(Path(__file__).with_name('species.json').read_text())
 weight=hf_hub_download('imageomics/bioclip','open_clip_pytorch_model.bin',revision=MODEL_REVISION,local_files_only=not load_detector)
 model=open_clip.create_model('ViT-B-16',device='meta')
 state=torch.load(weight,map_location='cpu',mmap=True,weights_only=True)
 if 'state_dict' in state:state=state['state_dict']
 model.load_state_dict(state,assign=True);restore_cpu_buffers(model,torch);model.eval();del state
 cache=ai_store.ROOT/('text-'+text_cache_key(MODEL_REVISION,labels)+'.npy')
 if cache.exists():banks=torch.from_numpy(np.load(cache,allow_pickle=False))
 else:
  tokenizer=open_clip.get_tokenizer('ViT-B-16');banks=[]
  with torch.inference_mode():
   for mode in ('mixed','common'):
    vectors=[]
    for sci,ru,en in labels+[['unknown','Unknown','unidentified bird']]:
     prompts=([f'a photo of a {en}, {sci}.',f'a close-up photo of a {en}.',f'a photo of the bird {sci}.'] if mode=='mixed' else [f'a photo of {en}.',f'a close-up photo of {en}.'])
     emb=model.encode_text(tokenizer(prompts));emb=emb/emb.norm(dim=-1,keepdim=True);vec=emb.mean(0);vectors.append(vec/vec.norm())
    banks.append(torch.stack(vectors).T.contiguous())
  banks=torch.stack(banks);np.save(cache,banks.numpy(),allow_pickle=False)
 if tuple(banks.shape)!=(2,512,len(labels)+1):raise ValueError('text bank shape')
 for bank in banks:validate_text_features(bank,len(labels)+1,torch)
 features,verifier=banks
 visual=model.visual.eval();scale=float(model.logit_scale.exp().detach());del model;gc.collect()
 detector=ssdlite320_mobilenet_v3_large(weights=SSDLite320_MobileNet_V3_Large_Weights.COCO_V1,progress=False).eval() if load_detector else None
 normalize=transforms.Compose([transforms.Resize(224,interpolation=transforms.InterpolationMode.BICUBIC),transforms.CenterCrop(224),transforms.ToTensor(),transforms.Normalize((.48145466,.4578275,.40821073),(.26862954,.26130258,.27577711))])
 return torch,visual,scale,features,detector,normalize,labels,verifier

def infer(manifest,models):
 from detail import VERSION as DETAIL_VERSION,RETRY_VERSION
 if manifest.get('version') in (DETAIL_VERSION,RETRY_VERSION):
  from detail_inference import infer_detail
  return {**infer_detail(manifest,models,detail_retry=manifest.get('version')==RETRY_VERSION),'model_revision':MODEL_REVISION}
 from PIL import Image
 from torchvision.transforms.functional import to_tensor
 from torchvision.ops import nms
 torch,visual,scale,features,detector,normalize,labels,verifier=models;detections=[]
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
    if manifest.get('version')==ACCURACY_VERSION:crop=image.crop(square_bounds(box,image.size))
    emb=visual(normalize(crop).unsqueeze(0));emb=emb/emb.norm(dim=-1,keepdim=True);similarity=(emb@features)[0];probs=(scale*similarity).softmax(dim=0);top=probs.topk(2);k=int(top.indices[0]);score=float(top.values[0]);margin=score-float(top.values[1]);cosine=float(similarity[k])
    if k<len(labels):sci,ru,en=labels[k];sid=hashlib.sha256(sci.encode()).hexdigest()[:32]
    else:sci,ru,sid='','Неизвестный вид','unknown'
    detection={'frame':idx,'at':frame['at'],'species_id':sid,'scientific_name':sci,'russian_name':ru,'score':round(score,5),'margin':round(margin,5),'cosine':round(cosine,5),'box':[round(v,1) for v in box]}
    if manifest.get('version')==ACCURACY_VERSION:
     check_sim=(emb@verifier)[0];check_probs=(scale*check_sim).softmax(dim=0);check_top=check_probs.topk(2);check_k=int(check_top.indices[0])
     check_sid=hashlib.sha256(labels[check_k][0].encode()).hexdigest()[:32] if check_k<len(labels) else 'unknown'
     secondary={'species_id':check_sid,'score':float(check_top.values[0]),'margin':float(check_top.values[0]-check_top.values[1]),'cosine':float(check_sim[check_k])}
     detection.update(verified=verified(detection,secondary),secondary=secondary)
    detections.append(detection)
 return {'model':'BioCLIP ViT-B/16','version':manifest.get('version',VERSION),'model_revision':MODEL_REVISION,'analyzed_at':time.time(),'clip_id':manifest['clip_id'],'visits':[{'visit_id':v['id'],**(decide_accuracy(detections,v,manifest) if manifest.get('version')==ACCURACY_VERSION else decide_grouped(detections,v,manifest) if manifest.get('version')==GROUPED_VERSION else decide(detections,v))} for v in manifest['visits']],'detections':detections,'score_kind':'relative_softmax_not_probability'}

def release_frames(manifest):
 for f in manifest.get('frames',[]):
  p=Path(f['file'])
  if p.is_relative_to(ai_store.ROOT/'frames'):p.unlink(missing_ok=True)

def monitor_attempt(job,started,clock,outcome,error='',version='',retry_pass=0):
 # Monitoring is best effort and contains no frames, keys or model inputs.
 try:
  record={'job':job,'started':started,'finished':time.time(),'duration':round(max(0,time.monotonic()-clock),3),'outcome':outcome,'error':error,'version':version,'retry_pass':retry_pass}
  print('AI_MONITOR '+json.dumps(record,separators=(',',':')),flush=True)
 except Exception:pass

def main():
 os.umask(0o077);ai_store.connect().close();now=time.time()
 with ai_store.connect() as c:
  c.execute("UPDATE jobs SET state='pending' WHERE state='running' AND updated<?",(now-600,))
  rows=c.execute("SELECT * FROM jobs WHERE state='pending' ORDER BY created LIMIT 3").fetchall()
 if '--prepare' in sys.argv:prepare();print('MODEL_READY',flush=True);return
 models=None
 watch_models=None
 sparrow_models=None

 def score_sparrows(crops):
  nonlocal sparrow_models
  if sparrow_models is None:sparrow_models=models or prepare(load_detector=False)
  from sparrow_review import classify_crops
  return classify_crops(crops,sparrow_models)

 for row in rows:
  manifest=json.loads(row['manifest'])
  watch=manifest.get('version')==WATCH_VERSION
  model=WATCH_MODEL if watch else 'BioCLIP ViT-B/16'
  with ai_store.connect() as c:c.execute("UPDATE jobs SET state='running',updated=?,attempts=attempts+1 WHERE id=?",(time.time(),row['id']))
  monitor_started=time.time();monitor_clock=time.monotonic();monitor_outcome='done';monitor_error=''
  try:
   if time.time()-row['created']>86400 or not manifest['daylight']:
    monitor_outcome='skipped'
    reason='expired' if time.time()-row['created']>86400 else 'outside_daylight'
    result={'model':model,'version':manifest.get('version',VERSION),'analyzed_at':time.time(),'clip_id':manifest['clip_id'],'visits':[{'visit_id':v['id'],'status':'unknown','reason':reason,'bird_detected':None,'species':[]} for v in manifest['visits']]}
   elif watch:
    import watchmybirds
    if watch_models is None:watch_models=watchmybirds.load()
    result=watchmybirds.infer(manifest,watch_models,score_sparrows=score_sparrows)
   else:
    if models is None:models=prepare()
    result=infer(manifest,models)
   with ai_store.connect() as c:c.execute("UPDATE jobs SET state='done',result=?,updated=? WHERE id=?",(json.dumps(result),time.time(),row['id']))
   release_frames(manifest);print('AI_DONE',row['id'],'DETECTIONS',len(result.get('detections',[])),flush=True)
  except Exception as exc:
   monitor_outcome='failed' if row['attempts']>=2 else 'retry';monitor_error=type(exc).__name__
   print('AI_FAILED',row['id'],type(exc).__name__,flush=True)
   with ai_store.connect() as c:
    if row['attempts']>=2:
     result={'model':model,'version':manifest.get('version',VERSION),'analyzed_at':time.time(),'clip_id':manifest['clip_id'],'visits':[{'visit_id':v['id'],'status':'unknown','reason':'processing_error','bird_detected':None,'species':[]} for v in manifest['visits']]}
     c.execute("UPDATE jobs SET state='done',result=?,updated=? WHERE id=?",(json.dumps(result),time.time(),row['id']));release_frames(manifest)
    else:c.execute("UPDATE jobs SET state='pending',updated=? WHERE id=?",(time.time(),row['id']))
  finally:
   monitor_attempt(row['id'],monitor_started,monitor_clock,monitor_outcome,monitor_error,manifest.get('version',''),manifest.get('selection',{}).get('retry_pass',0))
 # Hard expiry even if the model could not run; no frame retained beyond one day.
 for p in (ai_store.ROOT/'frames').glob('*/*.jpg'):
  if time.time()-p.stat().st_mtime>86400:p.unlink(missing_ok=True)

if __name__=='__main__':main()
