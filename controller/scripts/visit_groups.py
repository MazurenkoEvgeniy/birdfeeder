"""Derived visits from raw motion intervals. Original event IDs are preserved."""
import datetime as dt
from zoneinfo import ZoneInfo

GAP_SECONDS = 10
ALGORITHM = 'motion-quiet-10s-v1'


def group_visits(rows, day_windows=(), timezone='Europe/Moscow', now=None):
    tz=ZoneInfo(timezone)
    windows={(r.get('camera_id',''),r['local_date']):r for r in day_windows}
    partitions={}
    for row in sorted(rows,key=lambda r:(r['started_at'],r['id'])):
        date=dt.datetime.fromtimestamp(row['started_at'],tz).date().isoformat()
        camera=row.get('camera_id','')
        window=windows.get((camera,date)) or windows.get(('',date))
        phase='calendar'
        if window:
            phase='before' if row['started_at']<window['dawn_at'] else 'after' if row['started_at']>=window['dusk_at'] else 'day'
        partitions.setdefault((camera,date,phase),[]).append(row)
    result=[]
    for rows in partitions.values():
        groups=[]
        for row in rows:
            start=row['started_at'];end=row.get('ended_at');activity_end=max(start,end if end is not None else start)
            if groups and start-groups[-1]['last_activity_at']<=GAP_SECONDS:
                current=groups[-1];current['raw_event_ids'].append(row['id'])
                current['last_activity_at']=max(current['last_activity_at'],activity_end)
                current['_incomplete']=current['_incomplete'] or end is None
                current['legacy']=bool(current.get('legacy') or row.get('legacy'))
            else:
                groups.append({**row,'raw_event_ids':[row['id']],'last_activity_at':activity_end,'_incomplete':end is None})
        for group in groups:
            incomplete=group.pop('_incomplete')
            settled=not incomplete and (now is None or now>=group['last_activity_at']+GAP_SECONDS)
            group.update(ended_at=group['last_activity_at'] if settled else None,event_count=len(group['raw_event_ids']),counting_algorithm=ALGORITHM,quiet_seconds=GAP_SECONDS)
            result.append(group)
    return sorted(result,key=lambda r:(r['started_at'],r['id']))


def groups_from_db(connection,start,end):
    cursor=connection.execute('SELECT * FROM visits WHERE started_at>=? AND started_at<? ORDER BY started_at,id',(start,end))
    names=[c[0] for c in cursor.description]
    return group_visits([dict(zip(names,row)) for row in cursor])
