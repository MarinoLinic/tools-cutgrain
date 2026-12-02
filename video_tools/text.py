"""Rasterize portable Unicode overlays, including Windows color emoji."""
import os
import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageColor

from .caption_styles import face_path


def font_path(bold=True):
    candidates = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / ("arialbd.ttf" if bold else "arial.ttf"),
                  Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")]
    return next((str(p) for p in candidates if p.is_file()), "DejaVuSans.ttf")


def fonts(size, path=None):
    font = ImageFont.truetype(path or font_path(), size)
    emoji_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/seguiemj.ttf"
    emoji = ImageFont.truetype(str(emoji_path), size) if emoji_path.exists() else font
    return font, emoji


def runs(text, font, emoji):
    result = []
    for char in text:
        f = emoji if ord(char) >= 0x1F000 or 0x2600 <= ord(char) <= 0x27FF else font
        if result and result[-1][1] is f:
            result[-1] = (result[-1][0] + char, f)
        else:
            result.append((char, f))
    return result


def measure(text, font, emoji):
    return sum(f.getlength(s) for s, f in runs(text, font, emoji))


def wrap(text, width, font, emoji, balance=False):
    lines = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split():
            attempt = f"{line} {word}".strip()
            if line and measure(attempt, font, emoji) > width:
                lines.append(line)
                line = word
            else:
                line = attempt
            # A long URL/word must also fit, without running off canvas.
            while measure(line, font, emoji) > width and len(line) > 1:
                j = len(line) - 1
                while j > 1 and measure(line[:j], font, emoji) > width:
                    j -= 1
                lines.append(line[:j])
                line = line[j:]
        lines.append(line)
    if balance and len(lines) > 1 and "\n" not in text and " ".join(lines).split() == text.split():
        for row in range(len(lines)-2,-1,-1):
            words = (lines[row]+" "+lines[row+1]).split()
            alternatives = []
            for split in range(1,len(words)):
                first,second = " ".join(words[:split])," ".join(words[split:])
                left,right = measure(first,font,emoji),measure(second,font,emoji)
                if max(left,right) <= width:
                    orphan = 0 if 1 < split < len(words)-1 else width
                    alternatives.append((abs(left-right)+orphan,first,second))
            if alternatives:
                _,lines[row],lines[row+1] = min(alternatives)
    return lines


def overlay(spec, width, height, destination):
    image = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(image)
    max_width = int(width * spec.get("width", .88))
    size = int(spec["size"])
    for candidate in range(size, 7, -1):
        font, emoji = fonts(candidate, spec.get("font") or face_path(spec.get("font_face")))
        lines = wrap(spec["text"], max_width, font, emoji, spec.get("balance_lines",False))
        line_h = round(candidate * 1.3)
        block_h = len(lines) * line_h
        if block_h <= height * .70:
            size = candidate
            break
    if block_h > height * .70:
        raise ValueError("Text does not fit; shorten it or use several timed overlays")
    center = max(max_width / 2, min(width - max_width / 2, width * spec.get("x", .5)))
    top = max(12, min(height - block_h - 12, int(height * spec["y"] - block_h / 2)))
    if spec.get("box", False):
        draw.rounded_rectangle((max(4, center - max_width / 2 - 12), max(4, top - 12),
                                min(width - 4, center + max_width / 2 + 12), min(height - 4, top + block_h + 12)),
                               radius=14, fill=(15, 12, 18, 180))
    color = ImageColor.getrgb(spec.get("color", "#ffffff"))
    outline = spec.get("stroke_color", "#171019")
    stroke = max(1, round(size * spec.get("stroke_ratio", 1 / 22)))
    for i, line in enumerate(lines):
        x = center - measure(line, font, emoji) / 2
        y = top + i * line_h
        for s, f in runs(line, font, emoji):
            draw.text((x + 2, y + 3), s, font=f, anchor="lt", fill=(0, 0, 0, 190),
                      stroke_width=max(1, round(size / 16)), stroke_fill=(0, 0, 0, 220))
            draw.text((x, y), s, font=f, anchor="lt", fill=color,
                      stroke_width=stroke if f is font else 0,
                      stroke_fill=outline, embedded_color=True)
            x += f.getlength(s)
    image.save(destination)


def caption_track(texts, width, height, fps, total, runner, annotations=()):
    """One VFR PNG stream instead of keeping hundreds of full-canvas inputs open."""
    frames = max(1, round(total*fps))
    boundaries = {0,frames}
    paths = []
    for a in annotations:
        for point in (a['start'],a['end']):
            boundaries.add(min(frames,max(0,math.ceil(point*fps-1e-8))))
        for begin,end in ((a['start'],a['start']+max(a['draw_duration'],a['fade_in'])),
                          (a['end']-a['fade_out'],a['end'])):
            if end>begin:boundaries.update(range(max(0,math.floor(begin*fps)),min(frames,math.ceil(end*fps))+1))
    for i,t in enumerate(texts):
        path = runner.work / f'text-{i:03d}.png'
        overlay(t,width,height,path); paths.append(path)
        for point in (t['start'],t['end']):
            boundaries.add(min(frames,max(0,math.ceil(point*fps-1e-8))))
        for a,b in ((t['start'],t['start']+t['fade_in']), (t['end']-t['fade_out'],t['end'])):
            if b>a:
                boundaries.update(range(max(0,round(a*fps)),min(frames,round(b*fps))+1))
        if t.get('reveal'):
            begin = t['start']
            end = begin + t['reveal']['duration']
            boundaries.update(range(max(0,math.floor(begin*fps)),min(frames,math.ceil(end*fps))+1))
        for key in ('entrance','exit'):
            m=t[key]
            if m['type']!='none':
                a=t['start'] if key=='entrance' else t['end']-m['duration']
                b=a+m['duration']
                boundaries.update(range(max(0,math.floor(a*fps)),min(frames,math.ceil(b*fps))+1))
    events=sorted(boundaries)
    concat=[]
    for j,(frame,next_frame) in enumerate(zip(events,events[1:])):
        if runner.cancel.is_set():
            from .engine import Cancelled
            raise Cancelled('Cancelled while preparing captions')
        at=frame/fps
        canvas=Image.new('RGBA',(width,height))
        from .annotations import draw_annotation
        for a in annotations:draw_annotation(canvas,a,at)
        for t,path in zip(texts,paths):
            if t['start'] <= at+1e-7 < t['end']:
                opacity=min(1,(at-t['start'])/t['fade_in'] if t['fade_in'] else 1,
                            (t['end']-at)/t['fade_out'] if t['fade_out'] else 1)
                with Image.open(path) as original:
                    layer=original.convert('RGBA')
                bounds=layer.getbbox()
                if opacity<1:
                    layer.putalpha(layer.getchannel('A').point(lambda x: round(x*max(0,opacity))))
                reveal = t.get('reveal')
                if reveal and at < t['start'] + reveal['duration']:
                    progress = max(0, (at - t['start']) / reveal['duration'])
                    edge = round(width * (reveal['from'] + (1 - reveal['from']) * progress))
                    if edge == 0:
                        continue
                    layer = layer.crop((0, 0, edge, height))
                from .animation import easing_value
                dx=dy=0
                if bounds:
                    for key in ('entrance','exit'):
                        m=t[key]
                        if m['type']=='none':continue
                        u=(at-t['start'])/m['duration'] if key=='entrance' else (at-t['end']+m['duration'])/m['duration']
                        amount=1-easing_value(u,m['ease']) if key=='entrance' else easing_value(u,m['ease'])
                        travel = m.get('travel')
                        if m['type']=='left':dx+=round((-width*travel if travel else -bounds[2]-1)*amount)
                        if m['type']=='right':dx+=round((width*travel if travel else width-bounds[0]+1)*amount)
                        if m['type']=='top':dy+=round((-height*travel if travel else -bounds[3]-1)*amount)
                        if m['type']=='bottom':dy+=round((height*travel if travel else height-bounds[1]+1)*amount)
                canvas.alpha_composite(layer,(dx,dy))
        path=runner.work/f'caption-state-{j:04d}.png';canvas.save(path)
        safe=path.as_posix().replace("'", "'\\''")
        concat += [f"file '{safe}'",f'option framerate {fps}',f'duration {(next_frame-frame)/fps:.10f}']
    # A terminal frame gives the final interval an explicit duration in the VFR container.
    concat += [f"file '{safe}'",f'option framerate {fps}']
    listing=runner.work/'captions-concat.txt';listing.write_text('\n'.join(concat)+'\n',encoding='utf-8')
    output=runner.work/'captions.mov'
    runner.run(['-f','concat','-safe','0','-i',str(listing),'-an','-fps_mode','vfr','-c:v','png',
                '-pix_fmt','rgba','-threads','2',str(output)],'Preparing captions',total, .5,.05)
    return output
