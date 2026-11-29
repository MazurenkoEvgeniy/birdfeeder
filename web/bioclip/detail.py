"""Bounded bird-crop ranking and duplicate suppression for the detail pipeline."""
import math
VERSION='bioclip-v4-detail-20261110'
RETRY_VERSION='bioclip-v5-retry-20261115'

def deduplicate(boxes,scores,limit=3):
    # Prefer the whole bird over a nested head/wing, even with lower confidence.
    area=lambda b:max(0,b[2]-b[0])*max(0,b[3]-b[1])
    keep=[]
    for i in sorted(range(len(boxes)),key=lambda i:area(boxes[i]),reverse=True):
        a=boxes[i];aa=area(a)
        if aa<=0:continue
        duplicate=False
        for j in keep:
            b=boxes[j];ab=area(b)
            inter=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
            if inter/min(aa,ab)>=.85 or inter/(aa+ab-inter)>=.45:duplicate=True;break
        if not duplicate:keep.append(i)
    return sorted(keep,key=lambda i:scores[i],reverse=True)[:limit]

def crop_quality(image,box,confidence):
    from PIL import ImageFilter,ImageStat
    bird=image.crop(tuple(int(x) for x in box)).convert('L')
    area=bird.width*bird.height
    if min(bird.size)<20:return 0.0
    bird.thumbnail((160,160))
    # Exclude artificial crop edges from the sharpness score.
    edge=bird.filter(ImageFilter.FIND_EDGES)
    if min(edge.size)>4:edge=edge.crop((2,2,edge.width-2,edge.height-2))
    sharp=ImageStat.Stat(edge).var[0]
    return float(confidence)*math.log1p(area)*math.log1p(sharp)

def select_crops(rows,limit=18):
    # One best bird per instant first, then additional birds. Retain time coverage.
    by_frame={}
    for row in rows:by_frame.setdefault(row['frame'],[]).append(row)
    first=[];extra=[]
    for group in by_frame.values():
        group.sort(key=lambda r:r['quality'],reverse=True);first.append(group[0]);extra.extend(group[1:])
    if len(first)>limit:
        first.sort(key=lambda r:r['at']);first=[max(first[i*len(first)//limit:(i+1)*len(first)//limit],key=lambda r:r['quality']) for i in range(limit)]
    return sorted(first+sorted(extra,key=lambda r:r['quality'],reverse=True)[:max(0,limit-len(first))],key=lambda r:(r['at'],r['frame']))

def select_retry_crops(rows,limit=18):
    """Rank sharp bird crops across six time bins, retaining other birds too."""
    if not rows or limit<=0:return []
    lo=min(r['at'] for r in rows);hi=max(r['at'] for r in rows)
    bins=[[] for _ in range(6)]
    for row in rows:
        index=min(5,int((row['at']-lo)*6/max(hi-lo,.001)))
        bins[index].append(row)
    selected=[];chosen=set()
    for bucket in bins:
        used_frames=set()
        for row in sorted(bucket,key=lambda r:-r['quality']):
            if row['frame'] in used_frames:continue
            selected.append(row);chosen.add(id(row));used_frames.add(row['frame'])
            if len(used_frames)>=2 or len(selected)>=limit:break
        if len(selected)>=limit:break
    for row in sorted(rows,key=lambda r:-r['quality']):
        if len(selected)>=limit:break
        if id(row) not in chosen:selected.append(row);chosen.add(id(row))
    return sorted(selected,key=lambda r:(r['at'],r['frame']))
