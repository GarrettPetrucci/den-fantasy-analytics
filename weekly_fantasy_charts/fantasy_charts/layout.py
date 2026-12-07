"""Deterministic label placement, obstacle-aware routes, and measured conflicts."""
from dataclasses import dataclass
from functools import lru_cache
import heapq
import math

AXIS_PADDING = 8
CONNECTOR_CLEARANCE = 4
MIN_CONNECTOR_CLEARANCE = 1


@dataclass(frozen=True)
class Canvas:
    width: int = 1800
    height: int = 1200
    left: int = 150
    top: int = 210

    @property
    def right(self): return self.width-80

    @property
    def bottom(self): return self.height-200


def canvas_for(position):
    return Canvas(2600, 1800) if position == 'FLEX' else Canvas(2100, 1400) if position in ('WR','RB') else Canvas()


def intersects(a, b, gap=2):
    return a[0] < b[0]+b[2]+gap and a[0]+a[2]+gap > b[0] and a[1] < b[1]+b[3]+gap and a[1]+a[3]+gap > b[1]


@lru_cache(maxsize=4096)
def text_width(text):
    from pathlib import Path
    from PIL import ImageFont
    path = Path('C:/Windows/Fonts/seguisb.ttf')
    if path.is_file():
        return math.ceil(ImageFont.truetype(str(path), 18).getlength(text))
    return math.ceil(len(text)*12)


def segment_hits_box(a, b, rect, padding=0):
    """Liang-Barsky closed rectangle intersection, including tangency."""
    x,y,w,h = rect
    x -= padding; y -= padding; w += 2*padding; h += 2*padding
    dx,dy = b[0]-a[0],b[1]-a[1]
    lo,hi = 0.,1.
    for p,q in ((-dx,a[0]-x),(dx,x+w-a[0]),(-dy,a[1]-y),(dy,y+h-a[1])):
        if abs(p) < 1e-10:
            if q < 0: return False
        elif p < 0:
            lo = max(lo,q/p)
        else:
            hi = min(hi,q/p)
        if lo > hi: return False
    return True


def segments_cross(a,b,c,d):
    """Count proper intersections, T contacts, and collinear shared lengths."""
    def cross(p,q,r): return (q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0])
    v = cross(a,b,c),cross(a,b,d),cross(c,d,a),cross(c,d,b)
    if all(abs(x)<1e-8 for x in v):
        axis = 0 if abs(a[0]-b[0]) >= abs(a[1]-b[1]) else 1
        return min(max(a[axis],b[axis]),max(c[axis],d[axis]))-max(min(a[axis],b[axis]),min(c[axis],d[axis])) > .1
    if v[0]*v[1] > 1e-8 or v[2]*v[3] > 1e-8: return False
    return True


def paths_cross(first, second):
    for i,(a,b) in enumerate(zip(first,first[1:])):
        for j,(c,d) in enumerate(zip(second,second[1:])):
            if i==j==0 and math.dist(a,c)<.1:
                # Ignore only the shared data origin, never a shared run.
                if abs((b[0]-a[0])*(d[1]-c[1])-(b[1]-a[1])*(d[0]-c[0]))>1e-8:
                    continue
            if segments_cross(a,b,c,d): return True
    return False


def path_length(path):
    return sum(math.dist(a,b) for a,b in zip(path,path[1:]))


def path_hits(path, box, padding=0):
    return any(segment_hits_box(a,b,box,padding) for a,b in zip(path,path[1:]))


def endpoint(point, box):
    x,y,w,h=box
    return (min(max(point[0],x),x+w),min(max(point[1],y),y+h))


def annotation_bounds(box):
    """Content bounds without the layout box's trailing safety padding.

    Browser export snaps the last coordinate to the actual font/logo bounds.
    The larger layout rectangle remains the obstacle for unrelated routes.
    """
    x,y,w,h=box
    return (x,y-1,w-8,h+2)


def omit_short_connector(index, points, boxes, path):
    """Omit only isolated, horizontal dot-to-adjacent-logo connections."""
    if len(path)!=2 or path_length(path)>14: return False
    p=points[index];x,y,w,h=boxes[index]
    if p[0]>=x or abs(path[-1][1]-p[1])>.01 or not y+2<=p[1]<=y+h-2: return False
    distance=x-p[0]
    return all(math.dist(p,q)>=24 and math.dist(q,endpoint(q,boxes[index]))>=distance+10
               for j,q in enumerate(points) if j!=index)


def title_boxes(canvas, cutoff):
    return [(canvas.left+12,canvas.top+10,235,55), (cutoff+12,canvas.top+10,225,55),
            (canvas.left+12,canvas.bottom-65,215,55), (cutoff+12,canvas.bottom-65,225,55)]


def label_candidates(point,width,canvas):
    x,y=point; height=26
    # Close positions on all sides before searching more distant slots.
    result=[]
    for distance in (0,30,60,90,120,160,210,270,340,430,540,680):
        for dy in ((0,) if distance==0 else (-distance,distance)):
            for bx in (x+12,x-width-12,x-width/2):
                result.append((bx,y+dy-height/2,width,height))
        if distance:
            for dx in (-distance,distance):
                for dy in (0,-distance/2,distance/2):
                    result.append((x+dx-width/2,y+dy-height/2,width,height))
    return result


def place(points, labels, cutoff, zero, canvas):
    reserved=title_boxes(canvas,cutoff)+[
        (cutoff-AXIS_PADDING,canvas.top,AXIS_PADDING*2,canvas.bottom-canvas.top),
        (canvas.left,zero-AXIS_PADDING,canvas.right-canvas.left,AXIS_PADDING*2)]
    dots=[(x-7,y-7,14,14) for x,y in points]
    boxes=[None]*len(points); direct=[]
    # Dense anchors get first access to nearby free space. Data order is retained.
    density=[sum(math.dist(p,q)<110 for q in points) for p in points]
    order=sorted(range(len(points)),key=lambda i:(-density[i],points[i][1],points[i][0],i))
    for index in order:
        point=points[index]; width=text_width(labels[index])+36
        occupied=[b for b in boxes if b is not None]
        def valid(box):
            x,y,w,h=box
            return (x>=canvas.left+6 and x+w<=canvas.right-6 and y>=canvas.top+6 and y+h<=canvas.bottom-6
                    and not any(intersects(box,b) for b in reserved+dots+occupied))
        best=None; best_score=math.inf
        for box in label_candidates(point,width,canvas):
            if not valid(box): continue
            route=[point,endpoint(point,box)]
            length=path_length(route)
            if length > best_score: continue
            score=length + 120*sum(paths_cross(route,r) for r in direct)
            score+=350*sum(path_hits(r,box,2) for r in direct)
            score+=150*sum(path_hits(route,b,2) for b in occupied)
            score+=90*sum(path_hits(route,d) for j,d in enumerate(dots) if j!=index and math.dist(point,points[j])>15)
            if score < best_score:
                best,best_score=box,score
        if best is None:
            free=((x,y,width,26) for y in range(canvas.top+10,canvas.bottom-30,32)
                  for x in range(canvas.left+8,canvas.right-int(width)-8,20))
            best=min((b for b in free if valid(b)),key=lambda b:math.dist(point,endpoint(point,b)),default=None)
        if best is None:
            raise ValueError(f'No collision-free label slot for {labels[index]}')
        boxes[index]=best;direct.append([point,endpoint(point,best)])
    return boxes


def simplify(path):
    result=[]
    for p in path:
        if result and math.dist(p,result[-1])<.01: continue
        if len(result)>1:
            a,b=result[-2:]
            if abs((b[0]-a[0])*(p[1]-b[1])-(b[1]-a[1])*(p[0]-b[0]))<1e-7:
                result.pop()
        result.append(p)
    return result


def route_one(index, points, boxes, titles, existing, canvas, attachment=None, clearance=CONNECTOR_CLEARANCE):
    start=points[index]; box=attachment or boxes[index]
    # A true marker can lie inside a reserved quadrant-heading strip in a
    # sparse subset. Let its route leave that strip; player obstacles stay hard.
    obstacles=[b for j,b in enumerate(boxes) if j!=index]+[
        title for title in titles if not segment_hits_box(start,start,title)]
    obstacles += [(x-6,y-6,12,12) for j,(x,y) in enumerate(points) if j!=index and math.dist(start,(x,y))>16]
    x,y,w,h=box
    sides=[(x,y+h/2),(x+w,y+h/2)]
    if start[0]>x+w/2: sides.reverse()
    ports=sides+[(x+w/2,y),(x+w/2,y+h)]
    def approach(port):
        if port[0]==x: return (x-8,port[1])
        if port[0]==x+w: return (x+w+8,port[1])
        return (port[0],port[1]-8 if port[1]==y else port[1]+8)
    def clear(path):
        return not any(path_hits(path,b,clearance) for b in obstacles)
    def score(path):
        horizontal=abs(path[-1][1]-path[-2][1])<.01
        return path_length(path)+14*(len(path)-2)+160*sum(paths_cross(path,r) for r in existing)+(0 if horizontal else 18)
    best=None;best_score=math.inf
    def consider(path):
        nonlocal best,best_score
        path=simplify(path)
        if len(path)<2: return
        if path_length(path)+14*(len(path)-2) >= best_score: return
        if not clear(path): return
        gx,gy,gw,gh=boxes[index]
        # Prefix segments must clear the entire reserved annotation, including
        # font overhang. Only the final side approach may enter its spare padding
        # before the browser snaps it to the exact visible content boundary.
        if any(segment_hits_box(a,b,(gx+.05,gy-.95,gw-.1,gh+1.9))
               for a,b in zip(path[:-1],path[1:-1])): return
        # Do not enter the target annotation before the final segment endpoint.
        if any(segment_hits_box(a,b,(x+1,y+1,w-2,h-2)) for a,b in zip(path,path[1:])): return
        value=score(path)
        if value<best_score: best,best_score=path,value
    for port in ports:
        a=approach(port)
        consider([start,a,port])
        consider([start,(a[0],start[1]),a,port])
        consider([start,(start[0],a[1]),a,port])
    # Expand to nearby obstacle-edge lanes only if simple routes still conflict.
    if best is None or any(paths_cross(best,r) for r in existing):
        near=[b for b in obstacles if segment_hits_box(start,endpoint(start,box),b,70)]
        xs={start[0]-12,start[0]+12,x-4,x+w+4}
        ys={start[1]-12,start[1]+12,y-4,y+h+4}
        for a,b,c,d in near:
            xs.update((a-3,a+c+3));ys.update((b-3,b+d+3))
        for port in ports:
            a=approach(port)
            for lane in sorted(xs,key=lambda v:abs(v-start[0])):
                if canvas.left+2<lane<canvas.right-2:
                    consider([start,(lane,start[1]),(lane,a[1]),a,port])
            for lane in sorted(ys,key=lambda v:abs(v-start[1])):
                if canvas.top+2<lane<canvas.bottom-2:
                    consider([start,(start[0],lane),(a[0],lane),a,port])
    if best is None:
        # Rare blocked corridors: search a local orthogonal lattice, then retain
        # an explicitly measured direct fallback rather than dropping a player.
        # The nearest attachment can lie in a corridor narrower than the grid.
        # Search the other edges too, without moving the marker or annotation.
        for port in dict.fromkeys(ports):
            a=approach(port)
            if not clear([a,port]): continue
            gx,gy,gw,gh=boxes[index]
            candidate=grid_route(start,a,obstacles+[(gx,gy-1,gw,gh+2)],canvas,clearance=clearance)
            if candidate:
                consider(candidate+[port])
    if best is None and clearance>MIN_CONNECTOR_CLEARANCE:
        # Keep the original hard floor; expose preferred-margin misses in metrics.
        return route_one(index,points,boxes,titles,existing,canvas,attachment,MIN_CONNECTOR_CLEARANCE)
    a=approach(ports[0])
    return best or simplify([start,(a[0],start[1]),a,ports[0]])


def grid_route(start, end, obstacles, canvas, clearance=MIN_CONNECTOR_CLEARANCE):
    step=10
    key=lambda p:(round((p[0]-canvas.left)/step),round((p[1]-canvas.top)/step))
    point=lambda k:(canvas.left+k[0]*step,canvas.top+k[1]*step)
    first=key(start); goal=key(end)
    def blocked(a,b):
        for rect in obstacles:
            if segment_hits_box(end,end,rect):
                # The target boundary is reachable, but its interior stays
                # blocked. Ignoring the whole target creates self-crossings.
                x,y,w,h=rect
                if segment_hits_box(a,b,(x+.6,y+.6,w-1.2,h-1.2)): return True
            elif segment_hits_box(a,b,rect,clearance+.5):
                return True
        return False
    # A blocked terminal cannot be reached at this clearance. Reject it before
    # exploring the canvas; other label edges (or the original floor) may work.
    if blocked(start,start) or blocked(end,end): return None
    queue=[(0,0,first)];cost={first:0};previous={}
    while queue and len(cost)<18000:
        _,current_cost,current=heapq.heappop(queue)
        p=point(current)
        if math.dist(p,end)<22 and not blocked(p,end):
            path=[end,p]
            while current in previous:
                current=previous[current];path.append(point(current))
            path.append(start)
            return simplify(list(reversed(path)))
        for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):
            nxt=(current[0]+dx,current[1]+dy);q=point(nxt)
            if not (canvas.left+2<=q[0]<=canvas.right-2 and canvas.top+2<=q[1]<=canvas.bottom-2): continue
            if current_cost+step>=cost.get(nxt,math.inf): continue
            a=start if current==first else p
            if blocked(a,q): continue
            cost[nxt]=current_cost+step;previous[nxt]=current
            heapq.heappush(queue,(cost[nxt]+math.dist(q,end),cost[nxt],nxt))
    return None


def route_all(points, boxes, cutoff, canvas, attachments=None):
    titles=title_boxes(canvas,cutoff)
    paths=[None]*len(points)
    order=sorted(range(len(points)),key=lambda i:math.dist(points[i],endpoint(points[i],boxes[i])))
    for i in order:
        paths[i]=route_one(i,points,boxes,titles,[r for r in paths if r],canvas,attachments[i] if attachments else None)
    # Coordinate descent improves crossing/length cost without moving dots.
    for i in reversed(order):
        paths[i]=route_one(i,points,boxes,titles,[r for j,r in enumerate(paths) if j!=i],canvas,attachments[i] if attachments else None)
    for i,path in enumerate(paths):
        if omit_short_connector(i,points,boxes,path): paths[i]=[]
    return paths


def metrics(points,boxes,paths):
    return dict(
        label_collisions=sum(intersects(b,c,0) for i,b in enumerate(boxes) for c in boxes[:i]),
        connector_crossings=sum(paths_cross(r,s) for i,r in enumerate(paths) for s in paths[:i]),
        connector_label_hits=sum(path_hits(r,b,.2) for i,r in enumerate(paths) for j,b in enumerate(boxes) if i!=j),
        connector_dot_hits=sum(path_hits(r,(p[0]-4,p[1]-4,8,8)) for i,r in enumerate(paths) for j,p in enumerate(points)
                               if i!=j and math.dist(points[i],p)>16),
        preferred_clearance_hits=sum(path_hits(r,b,CONNECTOR_CLEARANCE) for i,r in enumerate(paths) for j,b in enumerate(boxes) if i!=j),
        omitted_short_connectors=sum(not r for r in paths),
        mean_connector_length=round(sum(map(path_length,paths))/max(1,len(paths)),1),
        max_connector_length=round(max(map(path_length,paths),default=0),1))
