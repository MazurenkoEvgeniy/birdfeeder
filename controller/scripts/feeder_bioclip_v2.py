#!/usr/bin/env python3
"""Grouped-visit recognition; existing v1 analyses remain as history."""
import fcntl,hashlib,json,math,os,sqlite3,time,uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from feeder_ai_sampling import VERSION,RETRY_VERSION,WATCH_VERSION,extract_group
from feeder_ai_details import public_details
from feeder_http import request_json
from feeder_ai_upload import upload_job,load_prepared_job,save_prepared_job,clear_prepared_job,clean_prepared_jobs
from urllib.error import HTTPError
from visit_groups import groups_from_db
import feeder_bioclip as legacy
ROOT=Path('/config');DB=ROOT/'.storage/birdfeeder.sqlite3'
GROUP_VERSIONS=('bioclip-v2-grouped-20261109','bioclip-v3-verified-20261109',VERSION,RETRY_VERSION,WATCH_VERSION)
WATCH_MODEL='WatchMyBirds EfficientNet-B2'

def request(cfg,path,payload=None):
    try:return request_json(cfg,path,payload,timeout=25)
    except HTTPError as exc:
        print('AI_HTTP_ERROR',exc.code,path,payload.get('upload_action','single') if payload else 'GET',flush=True);raise
def connect():
    c=sqlite3.connect(DB,timeout=20);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c

def identity(group,clip_ids,retry=False,legacy_retry=False,watch=False):
    value=[WATCH_VERSION if watch else VERSION,group['id'],group['raw_event_ids'],group['last_activity_at'],sorted(clip_ids)]
    if retry:value.append('retry-1' if legacy_retry else RETRY_VERSION)
    return hashlib.sha256(json.dumps(value,separators=(',',':')).encode()).hexdigest()

RETRY_REASONS={'no_bird_detection','low_confidence','prompt_disagreement','insufficient_evidence','conflicting_species','insufficient_frames','frame_extraction_failed'}
SCHEDULE_KEY='ai:v2:scheduling:first_since_retry'

def scheduled_groups(groups,raw,meta):
    prefer_retry=int(meta.get(SCHEDULE_KEY,'0'))>=3
    def order(group):
        repeat=bool(raw[group['id']].get('latest_ai_analysis_id'))
        return (not repeat if prefer_retry else repeat,group['started_at'])
    return sorted(groups,key=order)

def remember_scheduling(c,retry):
    row=c.execute('SELECT v FROM meta WHERE k=?',(SCHEDULE_KEY,)).fetchone()
    n=0 if retry else min(3,int(row[0] if row else '0')+1)
    c.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',(SCHEDULE_KEY,str(n)))

def next_attempt(group,clip_ids,meta,last_status,last_reason):
    first=identity(group,clip_ids);second=identity(group,clip_ids,True);old_second=identity(group,clip_ids,True,legacy_retry=True)
    done=meta.get('ai:v2:done:'+group['id']);submitted=meta.get('ai:v2:submitted:'+group['id'])
    if last_status=='identified' or done in (second,old_second) or submitted in (second,old_second):return None
    if done==first:
        return True if last_status in ('unknown','failed') and last_reason in RETRY_REASONS else None
    if submitted==first:return None
    return False

def remember(c,ident,group,clips,review=False):
    value={'visit_id':group['id'],'event_ids':group['raw_event_ids'],'clip_ids':[r['id'] for r in clips]}
    if review:value['review_only']=True
    c.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',('ai:v2:job:'+ident,json.dumps(value)))
    if not review:c.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',('ai:v2:latest:'+group['id'],ident))

def apply_group_result(c,ident,result,registration=None):
    version=result.get('version')
    if version not in GROUP_VERSIONS or result.get('model')!=(WATCH_MODEL if version==WATCH_VERSION else 'BioCLIP ViT-B/16'):raise ValueError('result model/version')
    if registration is None:
        row=c.execute('SELECT v FROM meta WHERE k=?',('ai:v2:job:'+ident,)).fetchone()
        if not row:raise ValueError('unregistered job')
        registration=json.loads(row[0])
    events=registration.get('event_ids')
    if not isinstance(events,list) or not 1<=len(events)<=1000 or len(set(events))!=len(events) or registration['visit_id']!=events[0]:raise ValueError('registered events')
    if result.get('clip_id') is not None and result['clip_id'] not in registration['clip_ids']:raise ValueError('result clip')
    if len(result.get('visits',[]))!=1:raise ValueError('group result count')
    value=result['visits'][0]
    if value.get('visit_id')!=registration['visit_id']:raise ValueError('group identity')
    when=float(result['analyzed_at'])
    if not math.isfinite(when):raise ValueError('analysis time')
    if registration.get('review_only'):
        c.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',('ai:v2:reviewed:'+ident,str(value.get('reason',''))))
        return
    current=c.execute('SELECT v FROM meta WHERE k=?',('ai:v2:latest:'+registration['visit_id'],)).fetchone()
    if not current or current[0]!=ident:return
    reason=value.get('reason');status=value.get('status')
    if status not in ('identified','unknown'):raise ValueError('analysis status')
    if reason=='outside_daylight':status='skipped_night'
    elif reason in ('processing_error','frame_extraction_failed'):status='failed'
    elif reason=='expired':status='expired'
    elif reason in ('source_video_unavailable','no_video'):status='unavailable'
    summary=public_details({**value.get('diagnostics',{}),'reason':reason,'scope':'grouped_visit'})
    found=value.get('species',[])
    if not isinstance(found,list) or len(found)>10 or (status=='identified' and not found) or (status!='identified' and found):raise ValueError('species result')
    clean=[]
    for sp in found:
        sid=sp['id'];sci=sp['scientific_name'];name=sp['russian_name'];score=float(sp['score'])
        if sid!=hashlib.sha256(sci.encode()).hexdigest()[:32] or not math.isfinite(score) or not 0<=score<=1 or not 1<=len(name)<=120 or not 1<=len(sci)<=120:raise ValueError('species')
        clean.append((sid,sci,name,score))
    if clean:
        import feeder_review_store
        clean = feeder_review_store.stage(c, registration, result.get('clip_id'), clean)
        if not clean:
            status = 'unknown'
            summary['reason'] = 'awaiting_owner_review'
    for event_id in registration['event_ids']:
        # A reviewed event keeps its correction when a newer AI job arrives.
        if c.execute('SELECT 1 FROM meta WHERE k=?',('ai:manual:'+event_id,)).fetchone():continue
        current=c.execute('SELECT a.model_version FROM visits v JOIN ai_analyses a ON a.id=v.latest_ai_analysis_id WHERE v.id=?',(event_id,)).fetchone()
        ranks={version:index for index,version in enumerate(GROUP_VERSIONS,1)}
        if current and ranks.get(current[0],0)>ranks.get(result['version'],0):continue
        if version==WATCH_VERSION and status in ('failed','expired','unavailable') and current:continue
        if not c.execute('SELECT 1 FROM visits WHERE id=?',(event_id,)).fetchone():raise ValueError('missing event')
        aid=str(uuid.uuid5(uuid.NAMESPACE_URL,ident+':'+event_id))
        if not c.execute('SELECT 1 FROM ai_analyses WHERE id=?',(aid,)).fetchone():
            c.execute('INSERT INTO ai_analyses(id,visit_id,model,model_version,status,analyzed_at,result_json) VALUES(?,?,?,?,?,?,?)',(aid,event_id,result['model'],result['version'],status,when,json.dumps(summary)))
            for sid,sci,name,score in clean:
                c.execute('INSERT OR IGNORE INTO species(id,russian_name,scientific_name) VALUES(?,?,?)',(sid,name,sci))
                oid=str(uuid.uuid5(uuid.NAMESPACE_URL,aid+':'+sid))
                c.execute('INSERT OR IGNORE INTO bird_observations(id,analysis_id,species_id,bird_count,confidence) VALUES(?,?,?,NULL,?)',(oid,aid,sid,score))
        c.execute('UPDATE visits SET latest_ai_analysis_id=?,ai_status=?,bird_detected=COALESCE(?,bird_detected),updated_at=? WHERE id=?',(aid,status,1 if value.get('bird_detected') is True else None,time.time(),event_id))
    c.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',('ai:v2:done:'+registration['visit_id'],ident))

def main():
    cfg=json.loads((ROOT/'.storage/birdfeeder-site-sync.json').read_text())
    lock=open(ROOT/'.storage/birdfeeder-bioclip.lock','w')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:return
    spool=ROOT/'.storage/birdfeeder-ai-prepared';clean_prepared_jobs(spool)
    response=request(cfg,'/ai/results');acks=[]
    for item in response['results']:
        with connect() as c:
            if item['result'].get('version') in GROUP_VERSIONS:apply_group_result(c,item['id'],item['result'])
            else:
                old={**item['result'],'visits':[v for v in item['result']['visits'] if not c.execute('SELECT 1 FROM visits v JOIN ai_analyses a ON a.id=v.latest_ai_analysis_id WHERE v.id=? AND a.model_version IN (?,?)',(v['visit_id'],VERSION,RETRY_VERSION)).fetchone()]}
                legacy.apply_result(c,item['id'],old)
        acks.append(item['id'])
    if acks:request(cfg,'/ai/ack',{'ids':acks})
    now=time.time();allowed=(ROOT/'telegram_videos/tapo_feeder').resolve()
    with connect() as c:
        groups=groups_from_db(c,now-86400,now)
        raw={r['id']:dict(r) for r in c.execute('SELECT * FROM visits WHERE started_at>=?',(now-86400,))}
        clips={r['id']:dict(r) for r in c.execute('SELECT * FROM clips WHERE ended_at IS NOT NULL')}
        links={}
        for r in c.execute('SELECT visit_id,clip_id FROM visit_clips'):links.setdefault(r[0],set()).add(r[1])
        meta=dict(c.execute("SELECT k,v FROM meta WHERE k LIKE 'ai:v2:%' OR k LIKE 'ai:manual:%'"))
        analyses={r['id']:dict(r) for r in c.execute('SELECT id,status,result_json FROM ai_analyses')}
        windows=c.execute('SELECT dawn_at,dusk_at FROM observation_days').fetchall()
    enable=ROOT/'.storage/birdfeeder-watchmybirds-start'
    watch_since=float(enable.read_text().strip()) if enable.is_file() else None
    review_file=ROOT/'.storage/birdfeeder-watch-review-day'
    review_day=review_file.read_text().strip() if review_file.is_file() else ''
    timezone=ZoneInfo('Europe/Moscow')
    for group in scheduled_groups(groups,raw,meta):
        if any('ai:manual:'+i in meta for i in group['raw_event_ids']):continue
        if group['ended_at'] is None or group['ended_at']>now-90:continue
        if not any(a<=group['started_at']<b for a,b in windows):continue
        clip_ids={cid for event_id in group['raw_event_ids'] for cid in links.get(event_id,()) if cid in clips}
        if any(clips[cid]['ended_at']>now-90 for cid in clip_ids):continue
        last=analyses.get(raw[group['id']].get('latest_ai_analysis_id'),{})
        last_reason=json.loads(last.get('result_json') or '{}').get('reason')
        watch=watch_since is not None
        review=False
        if watch:
            if group['started_at']<watch_since:continue
            retry=False
            ident=identity(group,clip_ids,watch=True)
            review=bool(review_day and datetime.fromtimestamp(group['started_at'],timezone).date().isoformat()==review_day)
            if review:
                ident=hashlib.sha256((ident+':sparrow-review:'+review_day).encode()).hexdigest()
                if any('ai:v2:'+prefix+':'+ident in meta for prefix in ('reviewed','review-submitted')):continue
            elif any(meta.get('ai:v2:'+prefix+':'+group['id'])==ident for prefix in ('done','submitted')):continue
        else:
            retry=next_attempt(group,clip_ids,meta,last.get('status'),last_reason)
            if retry is None:continue
            ident=identity(group,clip_ids,retry)
        job=load_prepared_job(spool,ident)
        job_version=WATCH_VERSION if watch else (RETRY_VERSION if retry else VERSION)
        if job is not None:
            if job.get('version')!=job_version or job.get('visits',[{}])[0].get('id')!=group['id'] or job.get('clip_id') not in clip_ids:raise ValueError('prepared job metadata')
            print('AI_PREPARED_RESUME',group['id'],'FRAMES',len(job['frames']),flush=True)
        sources=[]
        for cid in sorted(clip_ids):
            clip=clips[cid];path=Path(clip['local_path']) if clip['local_path'] else None
            if path and path.is_file() and path.resolve().is_relative_to(allowed):sources.append({**clip,'path':path})
        if job is None and not sources:continue
        events=[raw[i] for i in group['raw_event_ids']]
        with connect() as c:remember(c,ident,group,[clips[cid] for cid in clip_ids],review=review)
        if job is None:
            frames,selection=extract_group(sources,events,max_frames=24 if watch else (36 if retry else 12),retry=retry,detail_retry=retry,watch=watch,cover_sources=review)
            selection['missing_source_clips']=len(clip_ids)-selection['source_clips']
            if len(frames)<2:
                reason='frame_extraction_failed' if selection['frame_errors'] else 'insufficient_frames'
                result={'model':WATCH_MODEL if watch else 'BioCLIP ViT-B/16','version':job_version,'analyzed_at':time.time(),'visits':[{'visit_id':group['id'],'status':'unknown','reason':reason,'species':[],'diagnostics':selection}]}
                with connect() as c:apply_group_result(c,ident,result);remember_scheduling(c,retry)
                print('AI_GROUP_NO_FRAMES',group['id'],flush=True);break
            job=save_prepared_job(spool,{'id':ident,'version':job_version,'clip_id':sources[0]['id'],'visits':[{'id':group['id'],'start':group['started_at'],'end':group['ended_at'],'legacy':False}],'frames':frames,'selection':selection,'daylight':True})
        accepted=upload_job(request,cfg,job)
        if accepted.get('id')!=ident:raise ValueError('job acknowledgement')
        with connect() as c:
            if review:
                c.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',('ai:v2:review-submitted:'+ident,group['id']))
            else:
                c.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',('ai:v2:submitted:'+group['id'],ident))
                c.executemany("UPDATE visits SET ai_status='queued',updated_at=? WHERE id=? AND latest_ai_analysis_id IS NULL",[(time.time(),i) for i in group['raw_event_ids']])
                remember_scheduling(c,retry)
        clear_prepared_job(spool,ident)
        print('AI_GROUP_SUBMITTED',group['id'],'VERSION',job_version,'EVENTS',len(events),'FRAMES',len(job['frames']),flush=True);break
    print('AI_GROUP_IMPORT',len(acks),flush=True)

if __name__=='__main__':
    try:main()
    except Exception as exc:
        print('AI_GROUP_FAILED',type(exc).__name__,flush=True);legacy.notify_error(type(exc).__name__);raise SystemExit(1)
