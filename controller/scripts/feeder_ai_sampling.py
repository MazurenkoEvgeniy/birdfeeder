"""Activity-aware, bounded frame selection from completed local videos."""
import base64,io,math,subprocess,time
from itertools import zip_longest
from pathlib import Path
VERSION='bioclip-v4-detail-20261110'
RETRY_VERSION='bioclip-v5-retry-20261115'
WATCH_VERSION='watchmybirds-v1-20261118'
MAX_FRAMES=12
MAX_CANDIDATES=18


def plan_frames(sources,events,max_candidates=MAX_CANDIDATES,phase=.5):
    segments=[]
    for source in sources:
        intervals=[]
        for event in events:
            start=max(source['started_at'],event['started_at'])
            end=min(source['ended_at'],event.get('ended_at') or event['started_at']+.5)
            if end>start:intervals.append((start,end))
        merged=[]
        for start,end in sorted(intervals):
            if merged and start<=merged[-1][1]:merged[-1]=(merged[-1][0],max(end,merged[-1][1]))
            else:merged.append((start,end))
        segments.extend((start,end,source) for start,end in merged)
    segments.sort(key=lambda x:x[0]);total=sum(b-a for a,b,_ in segments)
    if not segments:return []
    count=min(max_candidates,max(2,int(total*4)))
    plan=[]
    for index in range(count):
        position=total*(index+phase)/count
        for start,end,source in segments:
            if position<=end-start:
                at=start+position
                if not plan or source['id']!=plan[-1]['source']['id'] or abs(at-plan[-1]['at'])>=.12:
                    plan.append({'at':at,'offset':at-source['started_at'],'source':source})
                break
            position-=end-start
    return plan


def sharpness(raw):
    try:
        from PIL import Image,ImageFilter,ImageStat
        with Image.open(io.BytesIO(raw)) as image:
            image=image.convert('L');w,h=image.size
            roi=image.crop((int(w*.12),int(h*.35),int(w*.67),h));roi.thumbnail((320,240))
            return float(ImageStat.Stat(roi.filter(ImageFilter.FIND_EDGES)).var[0])
    except ImportError:return 1.0


def extract_group(sources,events,max_frames=MAX_FRAMES,retry=False,detail_retry=False,watch=False,cover_sources=False):
    # Twelve evenly spaced instants; second pass samples between the first ones.
    if detail_retry:max_frames=min(36,max_frames)
    plan=plan_frames(sources,events,max_candidates=max_frames,phase=.13 if detail_retry or watch else (.25 if retry else .75))
    if cover_sources:
        by_source=[plan_frames([source],events,max_candidates=max_frames,phase=.58)
                   for source in sorted(sources,key=lambda item:item['started_at'])]
        plan=[item for items in zip_longest(*by_source) for item in items if item is not None][:max_frames]
    selected=[];errors=0;started=time.monotonic()
    for index,item in enumerate(plan):
        if (detail_retry or watch) and time.monotonic()-started>=90:break
        try:
            view='full' if watch else (('feeder' if index%3==2 else 'full') if detail_retry else ('full' if index%4==0 else 'feeder'))
            filters=("crop=iw*.55:ih*.65:iw*.12:ih*.35," if view=='feeder' else '')+"scale='min(1280,iw)':-2"
            process=subprocess.run(['ffmpeg','-v','error','-threads','1','-ss',str(round(max(0,item['offset']),3)),'-i',str(item['source']['path']),'-frames:v','1','-vf',filters,'-q:v','3','-f','image2pipe','-c:v','mjpeg','-threads','1','pipe:1'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=8)
            raw=process.stdout
            if process.returncode or not raw.startswith(b'\xff\xd8'):raise ValueError('frame extraction')
            if len(raw)>200000:
                from PIL import Image
                with Image.open(io.BytesIO(raw)) as image:
                    for quality in (85,75,65,55):
                        out=io.BytesIO();image.convert('RGB').save(out,format='JPEG',quality=quality);raw=out.getvalue()
                        if len(raw)<=200000:break
            if len(raw)>200000:raise ValueError('frame size')
            selected.append({'at':item['at'],'jpeg':base64.b64encode(raw).decode(),'view':view,'source_clip_id':item['source']['id']})
        except (OSError,ValueError,subprocess.SubprocessError):errors+=1
    source_clips=len({frame['source_clip_id'] for frame in selected}) if cover_sources else len(sources)
    return selected,{'candidate_frames':len(plan),'selected_frames':len(selected),'frame_errors':errors,'source_clips':source_clips,'retry_pass':2 if cover_sources else int(retry),'detail_frames':sum(f['view']=='feeder' for f in selected)}
