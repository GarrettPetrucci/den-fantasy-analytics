"""Shared PNG/HTML scene model, recomputed for each displayed subset."""
from statistics import median

from .layout import canvas_for, place, route_all, metrics, annotation_bounds
from .scales import x_bounds, y_bounds, signed_value
from .precision import geometry


def prepare_scene(players, names, position):
    # Pixel geometry may approximate; canonical statistics and JSON stay decimal.
    canonical_players = players
    players = geometry(players)
    canvas=canvas_for(position)
    xmin,xmax=x_bounds([p['projected'] for p in players])
    ymin,ymax=y_bounds([p['difference'] for p in players])
    sx=lambda x:canvas.left+(x-xmin)/(xmax-xmin)*(canvas.right-canvas.left)
    sy=lambda y:canvas.bottom-(y-ymin)/(ymax-ymin)*(canvas.bottom-canvas.top)
    cutoff=sx(median(p['projected'] for p in players));zero=sy(0)
    directions=[1 if p['difference']>ymax else -1 if p['difference']<ymin else 0 for p in players]
    points=[(sx(p['projected']),sy(max(ymin,min(ymax,p['difference'])))) for p in players]
    labels=[name+' '+signed_value(p['difference']) for p,name in zip(canonical_players,names)]
    boxes=place(points,labels,cutoff,zero,canvas)
    attachments=[annotation_bounds(box) for box in boxes]
    paths=route_all(points,boxes,cutoff,canvas,attachments)
    return dict(canvas=canvas, xmin=xmin,xmax=xmax,ymin=ymin,ymax=ymax,
                median=median(p['projected'] for p in players),cutoff=cutoff,zero=zero,
                points=points,boxes=boxes,paths=paths,attachments=attachments,directions=directions,
                metrics=metrics(points,boxes,paths))
