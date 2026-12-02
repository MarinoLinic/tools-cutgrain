"""Timed vector traces on output-canvas coordinates, rasterized locally."""
import math
import re
from PIL import Image, ImageDraw
from .model import number


def validate_annotations(raw,total):
    if raw is None:raw=[]
    if not isinstance(raw,list) or len(raw)>64:
        raise ValueError("annotations must contain at most 64 outlines")
    for a in raw:
        if not isinstance(a,dict):raise ValueError("Annotation must be an object")
        points=a.get('points')
        if not isinstance(points,list) or not 2<=len(points)<=512:
            raise ValueError("An outline needs 2 to 512 normalized points")
        clean=[]
        for p in points:
            if not isinstance(p,list) or len(p)!=2:raise ValueError("Each outline point needs [x,y]")
            clean.append([number(p[0],'outline x',0,1),number(p[1],'outline y',0,1)])
        a['points']=clean
        a['start']=number(a.get('start',0),'outline start',0,total)
        a['end']=number(a.get('end',total),'outline end',a['start']+.01,total)
        a['draw_duration']=number(a.get('draw_duration',.3),'trace time',0,a['end']-a['start'])
        a['fade_in']=number(a.get('fade_in',0),'outline fade in',0,a['end']-a['start'])
        a['fade_out']=number(a.get('fade_out',0),'outline fade',0,a['end']-a['start'])
        a['stroke']=number(a.get('stroke',.004),'outline stroke',.0005,.05)
        a['opacity']=number(a.get('opacity',1),'outline opacity',0,1)
        a['fill_opacity']=number(a.get('fill_opacity',0),'outline fill',0,1)
        a.setdefault('color','#ffffff')
        if not isinstance(a['color'],str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',a['color']):
            raise ValueError("Outline color must be #RRGGBB")
        if not isinstance(a.get('closed',True),bool):raise ValueError("outline.closed must be boolean")
        a.setdefault('closed',True)
    return raw


def draw_annotation(canvas,spec,at):
    if not spec['start']<=at+1e-7<spec['end']:return
    width,height=canvas.size;scale=2
    layer=Image.new('RGBA',(width*scale,height*scale));draw=ImageDraw.Draw(layer)
    points=[(x*width*scale,y*height*scale) for x,y in spec['points']]
    if spec['closed']:points.append(points[0])
    progress=min(1,max(0,(at-spec['start'])/spec['draw_duration'])) if spec['draw_duration'] else 1
    lengths=[math.dist(a,b) for a,b in zip(points,points[1:])];remaining=sum(lengths)*progress
    traced=[points[0]]
    for a,b,length in zip(points,points[1:],lengths):
        if remaining>=length:
            traced.append(b);remaining-=length
        elif length:
            traced.append((a[0]+(b[0]-a[0])*remaining/length,a[1]+(b[1]-a[1])*remaining/length));break
    fade_in = spec.get('fade_in', 0)
    alpha = spec['opacity'] * min(1, (at - spec['start']) / fade_in if fade_in else 1,
                                   (spec['end'] - at) / spec['fade_out'] if spec['fade_out'] else 1)
    alpha = max(0, alpha)
    rgb=tuple(int(spec['color'][i:i+2],16) for i in (1,3,5))
    if spec['closed'] and progress>=1 and spec['fill_opacity']:
        draw.polygon(points,fill=(*rgb,round(255*alpha*spec['fill_opacity'])))
    if progress>0 and len(traced)>1:
        draw.line(traced,fill=(*rgb,round(255*alpha)),width=max(1,round(spec['stroke']*width*scale)),joint='curve')
    canvas.alpha_composite(layer.resize((width,height),Image.Resampling.LANCZOS))
