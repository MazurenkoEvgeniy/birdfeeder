#!/usr/bin/env python3
"""Bounded, motion-controlled FFmpeg recording. No credentials in diagnostics."""
import json,os,pathlib,subprocess,time

def should_finish(media_seconds,now,last_motion):
    return media_seconds>=60 or (media_seconds>=10 and now-last_motion>=5)

def record(cmd,folder,tmp,final):
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    st=os.statvfs(folder)
    if st.f_bavail*st.f_frsize<200*1024*1024:raise RuntimeError('Insufficient free space')
    progress=folder/'record-progress.txt'
    progress.write_text('')
    state=folder/'motion-live.json'
    start=time.monotonic()
    last_motion=start
    requested=False
    # Both recorders output constant 15 fps. Count video frames, not audio timestamps.
    # stdin remains available so q finalizes the MP4 normally.
    cmd=cmd[:1]+['-progress',str(progress),'-stats_period','0.2']+cmd[1:]
    with open(folder/'record-error.log','wb') as err:
        os.chmod(folder/'record-error.log',0o600)
        p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=err)
        try:
            while p.poll() is None:
                now=time.monotonic()
                if now-start>90:raise TimeoutError('Camera recording timed out')
                try:
                    s=json.loads(state.read_text())
                    if 0<=now-s['observed']<3:last_motion=max(last_motion,float(s['last_motion']))
                except (OSError,ValueError,KeyError,TypeError):pass
                secs=0.0
                for line in progress.read_text().splitlines():
                    if line.startswith('frame='):
                        try:secs=float(line.split('=',1)[1])/15
                        except ValueError:pass
                if not requested and should_finish(secs,now,last_motion):
                    p.stdin.write(b'q\n');p.stdin.flush();requested=True
                time.sleep(.2)
            if p.returncode:raise RuntimeError('FFmpeg capture failed; see private error log')
            probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_entries','format=duration:stream=codec_type,duration,nb_read_frames','-of','json',str(tmp)],timeout=10))
            v=next(x for x in probe['streams'] if x.get('codec_type')=='video')
            duration=float(v.get('duration',0));frames=int(v.get('nb_read_frames',0))
            if not 9.8<=duration<=61 or frames<duration*10:raise RuntimeError('Invalid video duration/frames: '+str(duration)+' / '+str(frames))
            os.chmod(tmp,0o600);os.replace(tmp,final)
            return {'file':str(final),'duration':duration,'size':final.stat().st_size,'frames':frames}
        finally:
            if p.poll() is None:
                p.kill()
                p.wait(timeout=5)
            p.stdin.close()
            tmp.unlink(missing_ok=True)
            progress.unlink(missing_ok=True)
