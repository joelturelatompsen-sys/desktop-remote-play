def crop_box(width,height,client,rectangles):
    x,y,w,h = client
    if min(width,height,w,h) <= 0:
        raise ValueError("Invalid frame geometry")
    if (w,h) == (width,height):
        return 0,0,width,height
    candidates = []
    for l,t,r,b in rectangles:
        rw,rh = r-l,b-t
        if rw <= 0 or rh <= 0 or not (l <= x and t <= y and r >= x+w and b >= y+h):
            continue
        sx,sy = width/rw,height/rh
        if not (.25 <= sx <= 4 and .25 <= sy <= 4) or abs(sx/sy-1) > .08:
            continue
        score = abs(sx/sy-1)*10 + abs(sx-1)+abs(sy-1)
        box = (max(0,round((x-l)*sx)),max(0,round((y-t)*sy)),
               min(width,round((x+w-l)*sx)),min(height,round((y+h-t)*sy)))
        if box[2]>box[0] and box[3]>box[1]:
            candidates.append((score,box))
    return min(candidates)[1] if candidates else (0,0,width,height)
