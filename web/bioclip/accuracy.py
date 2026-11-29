"""Conservative cross-prompt verification, with the whole detection retained."""
VERSION='bioclip-v3-verified-20261109'

def square_bounds(box,size,padding=.12):
    x1,y1,x2,y2=box;w,h=size
    side=max(x2-x1,y2-y1)*(1+2*padding)
    cx=(x1+x2)/2;cy=(y1+y2)/2
    sx=max(0,min(w-side,cx-side/2)) if side<=w else cx-side/2
    sy=max(0,min(h-side,cy-side/2)) if side<=h else cy-side/2
    return round(sx),round(sy),round(sx+side),round(sy+side)

def verified(primary,secondary):
    return (primary['species_id']==secondary['species_id'] and primary['species_id']!='unknown'
            and secondary['score']>=.2 and secondary['margin']>=.05 and secondary['cosine']>=.08)
