"""Transfer persistent previews from settled local MP4s; never read RTSP."""
import base64,json,os,sqlite3,subprocess,time
from pathlib import Path


def sync_thumbnails(db_path, request, root=Path('/config'), limit=3):
    now=time.time();allowed=(root/'telegram_videos/tapo_feeder').resolve()
    with sqlite3.connect('file:'+str(db_path)+'?mode=ro',uri=True,timeout=5) as c:
        c.row_factory=sqlite3.Row
        rows=[dict(r) for r in c.execute('SELECT id,local_path,ended_at FROM clips WHERE ended_at IS NOT NULL ORDER BY ended_at')]
    candidates=[]
    fallback=allowed/'latest.mp4'
    for i,row in enumerate(rows):
        path=Path(row['local_path']) if row['local_path'] else None
        # The latest file is usable only if its timestamp matches this clip.
        if (path is None or not path.is_file()) and i==len(rows)-1 and fallback.is_file() and abs(fallback.stat().st_mtime-row['ended_at'])<180 and now-fallback.stat().st_mtime>100:
            path=fallback
        if path is not None and path.is_file() and path.resolve().is_relative_to(allowed) and now-path.stat().st_mtime>5:
            candidates.append({**row,'path':path})
    if not candidates:return
    retries=root/'.storage/birdfeeder-thumbnail-retries.json'
    failures=json.loads(retries.read_text()) if retries.exists() else {}
    live={r['id'] for r in candidates};failures={k:v for k,v in failures.items() if k in live and now-v<3600}
    candidates=[r for r in candidates if r['id'] not in failures]
    # Bound inventory requests; retained local archives normally contain <1 day.
    candidates=candidates[:5000]
    missing=set(request('/sync/images/status',{'ids':[r['id'] for r in candidates]})['missing']) if candidates else set()
    images=[];attempts=0
    for row in candidates:
        if row['id'] not in missing:continue
        attempts+=1
        try:
            result=subprocess.run(['ffmpeg','-v','error','-threads','1','-ss','0.5','-i',str(row['path']),'-frames:v','1','-vf','scale=640:-2','-q:v','5','-f','image2pipe','-c:v','mjpeg','pipe:1'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=8)
            raw=result.stdout
            if result.returncode or not raw.startswith(b'\xff\xd8') or len(raw)>300000:raise ValueError('JPEG extraction')
            images.append({'clip_id':row['id'],'at':row['ended_at'],'base64':base64.b64encode(raw).decode()})
        except (OSError,ValueError,subprocess.SubprocessError):failures[row['id']]=now
        if attempts>=limit:break
    # Failed files are retried hourly; all successful IDs are tracked by VPS.
    tmp=retries.with_suffix('.tmp');tmp.write_text(json.dumps(failures));os.chmod(tmp,0o600);tmp.replace(retries)
    if images:
        saved=set(request('/sync/images',{'images':images})['saved'])
        if saved!={r['clip_id'] for r in images}:raise ValueError('Thumbnail acknowledgement')
        print('THUMBNAILS_OK saved=%s remaining=%s'%(len(saved),len(missing-saved)),flush=True)
