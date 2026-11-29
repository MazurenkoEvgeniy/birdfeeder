#!/usr/bin/env python3
"""One-time recovery of public Telegram video posters into the VPS photo archive."""
import argparse,html,json,re,sqlite3,time,subprocess
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor,as_completed
from urllib.parse import urlsplit
from urllib.request import urlopen


def recover(db,channel,chat_id,limit=None,status_path=None):
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{4,31}',channel):raise ValueError('channel')
    with sqlite3.connect(db,timeout=20) as c:
        c.execute('PRAGMA busy_timeout=20000')
        clips={r[0]:json.loads(r[1]) for r in c.execute("SELECT id,data FROM records WHERE kind='clips'")}
        saved={r[0] for r in c.execute('SELECT clip_id FROM thumbnails')}
        messages=[json.loads(r[0]) for r in c.execute("SELECT data FROM records WHERE kind='telegram_messages'")]
    pending={m['clip_id']:m for m in messages if str(m.get('chat_id'))==str(chat_id) and m.get('status')=='sent' and m['clip_id'] in clips and m['clip_id'] not in saved}
    result={'total':len(pending),'saved':0,'failed':0,'finished':False}
    def progress():
        if status_path:
            p=Path(status_path);tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(result));tmp.replace(p)
    progress()
    def one(item):
        ident,m=item
        try:
            mid=int(m['message_id'])
            if mid<=0:raise ValueError('message')
            with urlopen('https://t.me/'+channel+'/'+str(mid)+'?embed=1&mode=tme',timeout=15) as r:page=r.read(1000000).decode()
            tag=re.search(r'<i\b[^>]*class="tgme_widget_message_video_thumb"[^>]*>',page)
            def check_url(url):
                parsed=urlsplit(url)
                if parsed.scheme!='https' or not re.fullmatch(r'cdn[0-9]*\.telesco\.pe',parsed.hostname or '') or not parsed.path.startswith('/file/'):raise ValueError('media host')
                return url
            if tag:
                match=re.search(r"background-image:url\('([^']+)'\)",html.unescape(tag[0]))
                if not match:raise ValueError('poster URL')
                with urlopen(check_url(match[1]),timeout=15) as r:raw=r.read(300001)
            else:
                # Some posts have a playable video without a Telegram poster.
                video=re.search(r'<video\b[^>]*src="([^"]+)"',page)
                if not video:raise ValueError('video unavailable')
                url=check_url(html.unescape(video[1]))
                result_video=subprocess.run(['ffmpeg','-v','error','-threads','1','-rw_timeout','10000000','-ss','0.5','-i',url,'-frames:v','1','-vf','scale=640:-2','-q:v','5','-f','image2pipe','-c:v','mjpeg','pipe:1'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=35)
                if result_video.returncode:raise ValueError('video frame')
                raw=result_video.stdout
            if not 4<=len(raw)<=300000 or not raw.startswith(b'\xff\xd8'):raise ValueError('JPEG')
            at=clips[ident].get('ended_at') or clips[ident].get('started_at')
            with sqlite3.connect(db,timeout=20) as c:c.execute('INSERT OR IGNORE INTO thumbnails VALUES(?,?,?)',(ident,at,raw))
            return ident,None
        except Exception as exc:return ident,type(exc).__name__
        finally:time.sleep(.2)
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks=[pool.submit(one,item) for item in list(pending.items())[:limit]]
        for task in as_completed(tasks):
            ident,error=task.result()
            if error:
                result['failed']+=1;print('POSTER_FAILED',ident,error,flush=True)
            else:result['saved']+=1
            progress()
            if (result['saved']+result['failed'])%25==0:print('POSTERS_PROGRESS',json.dumps(result),flush=True)
    result['finished']=True;progress();print('POSTERS_DONE',json.dumps(result),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--db',required=True);p.add_argument('--channel',required=True);p.add_argument('--chat-id',required=True);p.add_argument('--limit',type=int);p.add_argument('--status');a=p.parse_args()
    recover(a.db,a.channel,a.chat_id,a.limit,a.status)
