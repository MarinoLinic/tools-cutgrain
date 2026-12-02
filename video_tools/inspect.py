"""Read-only, frame-aware timeline inspection for AI editing clients."""
import math
from pathlib import Path
from .model import validate, number, frame_at_or_after, IMAGE_EXTENSIONS


def inspect_timeline(raw,base=None,at=None):
    from pathlib import Path
    from . import rust_core
    result = rust_core.call("inspect", project=raw, base=str(Path(base or Path.cwd()).resolve()), at=at)
    if not rust_core.legacy_needed(result):
        return result
    return _inspect_python(raw,base,at)


def _inspect_python(raw,base=None,at=None):
    p=validate(raw,base);fps=p['canvas']['fps'];cursor=0;clips=[];transitions=[];accents=[]
    def timing(start,end):
        return {'start':round(start/fps,6),'end':round(end/fps,6),'duration':round((end-start)/fps,6),
                'start_frame':start,'end_frame':end,'frames':end-start}
    def collect_accents(effects, clip, origin):
        for accent in effects.get('accents', []):
            first = origin + round(accent['start'] * fps)
            late = first + round(accent['duration'] * fps)
            accents.append({'index': len(accents) + 1, 'scope': 'clip' if clip else 'movie', 'clip': clip,
                            'type': accent['type'], 'strength': accent['strength'], 'local_start': accent['start'],
                            **{field: accent[field] for field in ('x', 'y', 'angle') if field in accent},
                            **timing(first, late)})
    collect_accents(p['effects'], None, 0)
    for i,c in enumerate(p['clips']):
        frames=round(c['duration']*fps);overlap=round(c['transition']['duration']*fps)
        image=Path(c['path']).suffix.lower() in IMAGE_EXTENSIONS
        frozen=c.get('freeze_at') is not None
        entry={'index':i+1,'path':c['path'],**timing(cursor,cursor+frames),'speed':c['speed'],'effects':c['effects'],
               'freeze_at':c.get('freeze_at'),'keyframes':c['keyframes'],'kind':'image' if image else 'freeze' if frozen else 'video'}
        sample=c['freeze_at'] if frozen else 0 if image else c['start']
        entry['source']={'start':sample,'end':sample if frozen or image else round(c['start']+c['duration']*c['speed'],6),
                         'held':frozen or image}
        if 'key' in c:
            entry['key']=c['key']
        clips.append(entry)
        collect_accents(c['effects'], i + 1, cursor)
        if overlap:
            transitions.append({'from_clip':i+1,'to_clip':i+2,'type':c['transition']['type'],'ease':c['transition']['ease'],
                                **timing(cursor+frames-overlap,cursor+frames)})
        cursor+=frames-overlap
    total=cursor/fps
    def items(key):
        result=[]
        for i,item in enumerate(p[key]):
            end=item['start']+item['duration'] if key=='audio_tracks' else item['end']
            first=frame_at_or_after(item['start'],fps);last=frame_at_or_after(end,fps)
            result.append({'index':i+1,**item,**timing(first,last),'requested_start':item['start'],'requested_end':end})
        return result
    markers = [{'index':i+1, **marker, 'frame':math.floor(marker['time']*fps+1e-8)}
               for i, marker in enumerate(p['markers'])]
    result={'status':'inspected','duration':round(total,6),'frames':cursor,'fps':fps,'canvas':p['canvas'],
            'clips':clips,'transitions':transitions,**{key:items(key) for key in ('texts','annotations','overlays','audio_tracks')},
            'effect_accents': accents,
            'markers':markers, 'music':p.get('music'), 'time_convention':'Seconds on the output timeline; end is exclusive. Frames begin at zero. No source probing or rendering.'}
    if at is not None:
        at=number(at,'inspect time',0,total);frame=math.floor(at*fps+1e-8)
        # A requested time at/after the exact end is outside the movie, not its last frame.
        frame=min(cursor,frame)
        result['at']={'requested_time':at,'frame':frame,'frame_time':round(frame/fps,6),'outside':frame>=cursor,
                      **{key:[item['index'] for item in result[key] if item['start_frame']<=frame<item['end_frame']]
                         for key in ('clips','texts','annotations','overlays','audio_tracks','effect_accents')},
                      'transitions':[t for t in transitions if t['start_frame']<=frame<t['end_frame']],
                      'music_active':bool(p.get('music')) and frame<cursor}
    return result
