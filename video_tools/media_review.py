"""Create frame sheets and sounded comparisons from an encoded video."""
from dataclasses import dataclass
from fractions import Fraction
import json
import math
from pathlib import Path
import uuid

from PIL import Image, ImageDraw, ImageFont, ImageStat

from . import engine


@dataclass(frozen=True)
class Video:
    path: Path
    duration: float
    rate: float
    count: int | None
    width: int
    height: int
    audio: bool


def read_video(path):
    path = Path(path).expanduser().resolve(strict=True)
    info = engine.probe(path)
    streams = info["streams"]
    video = next((item for item in streams if item["codec_type"] == "video"
                  and not item.get("disposition", {}).get("attached_pic")), None)
    if not video:
        raise ValueError(f"No playable video stream: {path}")
    rate = float(Fraction(video.get("avg_frame_rate", "0/1").replace("0/0", "0/1")))
    if not rate:
        rate = float(Fraction(video.get("r_frame_rate", "0/1").replace("0/0", "0/1")))
    stream_duration = video.get("duration")
    duration = float(stream_duration if stream_duration not in (None,"N/A") else engine.media_duration(info))
    if not math.isfinite(duration) or duration <= 0 or rate <= 0:
        raise ValueError(f"Video timing is unavailable: {path}")
    raw_count = str(video.get("nb_frames", ""))
    width, height = int(video["width"]), int(video["height"])
    rotation = next((entry.get("rotation", 0) for entry in video.get("side_data_list", ())
                     if "rotation" in entry), 0)
    if round(float(rotation)) % 180:
        width, height = height, width
    return Video(path, duration, rate, int(raw_count) if raw_count.isdecimal() else None,
                 width, height, any(item["codec_type"] == "audio" for item in streams))


def fit(width, height):
    return (f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1")


def decoded_samples(video, width, height, times, frames, overview, interval, runner):
    scale = fit(width, height)
    bytes_per_frame = width * height * 3

    def capture(inputs, filters, count):
        result = runner.run(["-xerror",*inputs,"-map","0:V:0","-an","-vf",filters,"-fps_mode","vfr",
                             "-frames:v",count,"-pix_fmt","rgb24","-threads:v",1,"-f","rawvideo","-"],
                            f"Sampling {video.path.name}",video.duration,
                            read_stdout=lambda stream: stream.read())
        if len(result) != bytes_per_frame * count:
            raise ValueError(f"Couldn't decode every requested frame from {video.path.name}")
        return [Image.frombytes("RGB", (width,height), result[i:i+bytes_per_frame])
                for i in range(0,len(result),bytes_per_frame)]

    sampled = {}
    if overview:
        sampled = dict(zip(overview,capture(
            ["-i",str(video.path)],f"fps=1/{interval:.12f}:start_time=0:round=up,{scale}",len(overview)
        ),strict=True))
    for time in times:
        picture = sampled.get(time)
        if picture is None:
            picture = capture(["-ss",f"{time:.9f}","-i",str(video.path)],scale,1)[0]
        yield picture
    if frames:
        select = "+".join(f"eq(n\\,{frame-1})" for frame in frames)
        yield from capture(["-i", str(video.path)], f"select={select},{scale}", len(frames))


def region_pixels(picture, region):
    x,y,width,height = region
    w,h = picture.size
    left,top = min(w-1,round(x*w)),min(h-1,round(y*h))
    return left,top,max(left+1,round((x+width)*w)),max(top+1,round((y+height)*h))


def region_summary(picture, region):
    luma = picture.crop(region_pixels(picture,region)).convert("L")
    stats = ImageStat.Stat(luma)
    return {"luma_mean":round(stats.mean[0],3),"luma_stdev":round(stats.stddev[0],3)}


def draw_guides(picture, horizontal, vertical, region):
    if not (horizontal or vertical or region):
        return
    lines = ImageDraw.Draw(picture, "RGBA")
    w,h = picture.size
    for y in horizontal:
        row = round(y*(h-1))
        lines.line((0,row,w-1,row), fill=(255,186,65,190), width=1)
    for x in vertical:
        column = round(x*(w-1))
        lines.line((column,0,column,h-1), fill=(62,222,255,190), width=1)
    if region:
        left,top,right,bottom = region_pixels(picture,region)
        lines.rectangle((left,top,right-1,bottom-1), outline=(119,242,173,215), width=1)


def sheets(stage, labels, pictures, comparison, guides):
    count = 4 if comparison else 6
    columns = 2 if comparison else 3
    panes = 2 if comparison else 1
    w, h = pictures[0].size
    font = ImageFont.load_default(size=14)
    files = []
    for offset in range(0,len(labels),count):
        page_labels = labels[offset:offset+count]
        page_columns = min(columns, len(page_labels))
        page_rows = math.ceil(len(page_labels) / columns)
        page = Image.new("RGB",(page_columns*(panes*w+18)+10,page_rows*(h+50)+9),"#202832")
        text = ImageDraw.Draw(page)
        for i, label in enumerate(page_labels):
            x, y = 10 + (i%columns)*(panes*w+18), 8 + (i//columns)*(h+50)
            text.text((x,y),label,fill="#f6e8d7",font=font)
            items = ((comparison[offset+i],pictures[offset+i]) if comparison else (pictures[offset+i],))
            for pane,picture in enumerate(items):
                draw_guides(picture,*guides)
                page.paste(picture,(x+pane*w,y+22))
                if comparison:
                    text.text((x+pane*w+5,y+h+26),("Earlier","Current")[pane],
                              fill="#bacbd4",font=font)
        name = f"frames-{len(files)+1:02}.jpg"
        page.save(stage/name,quality=93)
        files.append(name)
    return files


def motion_clip(target, current, baseline, start, stop, width, height, runner):
    length = stop-start
    videos = [baseline,current] if baseline else [current]
    inputs = [arg for video in videos for arg in
              ("-ss",f"{start:.9f}","-t",f"{length:.9f}","-i",str(video.path))]
    job = []
    if baseline:
        scale = f"setpts=PTS-STARTPTS,{fit(width,height)},fps={min(current.rate,60):.8f}"
        job = ["-filter_complex",f"[0:V:0]{scale}[a];[1:V:0]{scale}[b];[a][b]hstack=shortest=1[out]",
               "-map","[out]","-map","1:a:0?"]
    else:
        job = ["-map","0:V:0","-map","0:a:0?","-vf",fit(width,height)]
    runner.run(["-xerror",*inputs,*job,"-t",f"{length:.9f}","-c:v","libx264","-crf",21,"-threads:v",4,
                "-pix_fmt","yuv420p","-c:a","aac","-b:a","160k","-movflags","+faststart",target],
               "Encoding review excerpt",length)
    result = engine.probe(target)
    actual = engine.media_duration(result)
    if not math.isclose(actual,length,abs_tol=max(.12,2/current.rate)):
        raise ValueError(f"Review excerpt expected {length:.3f}s and rendered {actual:.3f}s")
    return actual


def review_media(source, output, *, against=None, at=(), frames=(), cuts=(), ranges=(),
                 interval=None, width=360, guide_y=(), guide_x=(), region=None, runner=None):
    current = read_video(source)
    prior = read_video(against) if against else None
    output = Path(output).expanduser().resolve()
    if output.exists():
        raise FileExistsError(f"Review folder already exists: {output}")
    if not 96 <= width <= 768:
        raise ValueError("Review width must be 96 to 768 pixels per video")
    if any(not math.isfinite(v) or not 0 <= v <= 1 for v in (*guide_y,*guide_x)):
        raise ValueError("Guide positions must be fractions between 0 and 1")
    if region is not None:
        x,y,w,h = region
        if (not all(map(math.isfinite,region)) or min(x,y)<0 or min(w,h)<=0
                or x+w>1.0000001 or y+h>1.0000001):
            raise ValueError("The measurement region must have positive size and fit within the picture")
    width -= width%2
    height = max(2,round(width*current.height/current.width/2)*2)
    if height > 1728:
        raise ValueError("Use a smaller pane width for an unusually tall source")
    span = min(current.duration,prior.duration) if prior else current.duration
    timestamps = list(at)
    overview = []
    if interval is not None:
        if not math.isfinite(interval) or interval <= 0 or span/interval > 120:
            raise ValueError("Pick a positive interval that gives at most 120 samples")
        overview = [i*interval for i in range(math.ceil(span/interval))]
        timestamps.extend(overview)
    if any(f<1 for f in (*frames,*cuts)):
        raise ValueError("Frame numbers start at 1")
    counts = [video.count for video in (current,prior) if video and video.count]
    final = min(counts) if counts else None
    indices = sorted({*frames, *(f+step for f in cuts for step in (-2,-1,0,1)
                                  if f+step>=1 and (final is None or f+step<=final))})
    if final is not None and any(f>final for f in (*frames,*cuts)):
        raise ValueError("A requested frame is beyond the end of the shorter video")
    if not timestamps and not indices and not ranges:
        limit = max(0.,span-1/min(video.rate for video in (current,prior) if video))
        timestamps = [i*limit/11 for i in range(12)]
    if not timestamps and not indices and ranges and (region or guide_x or guide_y):
        timestamps = [(start+stop)*.5 for start,stop in ranges]
    timestamps = sorted(set(timestamps))
    if len(timestamps)+len(indices)>120:
        raise ValueError("A review is limited to 120 sample positions")
    estimated_pixels = (len(timestamps)+len(indices))*width*height*(2 if prior else 1)
    if estimated_pixels*3 > 224*1024**2:
        raise ValueError("Use fewer sample positions or a smaller pane width for this review")
    if any(not math.isfinite(t) or not 0<=t<span for t in timestamps):
        raise ValueError("Sample times must fall within both videos")
    if len(ranges)>12:
        raise ValueError("A review is limited to 12 clips")
    if any(not all(map(math.isfinite,(start,stop))) or not 0<=start<stop<=span
           or stop-start>120 for start,stop in ranges):
        raise ValueError("Each motion excerpt must stay within both videos and run at most 120 seconds")
    output.parent.mkdir(parents=True,exist_ok=True)
    stage = output.with_name(f".{output.name}-{uuid.uuid4().hex[:10]}")
    stage.mkdir()
    runner = runner or engine.Runner()
    labels = [f"At {t:.3f}s" for t in timestamps] + [f"Frame {f}" for f in indices]
    files = []
    measurements = []
    if labels:
        settings = (width,height,timestamps,indices,overview,interval,runner)
        current_stills = list(decoded_samples(current,*settings))
        earlier_stills = list(decoded_samples(prior,*settings)) if prior else []
        if region:
            for index,label in enumerate(labels):
                sample = {"sample":label,"current":region_summary(current_stills[index],region)}
                if prior:
                    sample["earlier"] = region_summary(earlier_stills[index],region)
                measurements.append(sample)
        files = sheets(stage,labels,current_stills,earlier_stills,(guide_y,guide_x,region))
    clips = []
    for index,(start,stop) in enumerate(ranges,1):
        name = f"motion-{index:02}.mp4"
        actual = motion_clip(stage/name,current,prior,start,stop,width,height,runner)
        clips.append({"file":name,"start":start,"end":stop,"duration":actual})
        files.append(name)
    report = {"source":str(current.path),"against":str(prior.path) if prior else None,
              "times":timestamps,"frames":indices,"cut_frames":list(cuts),
              "guide_x":list(guide_x),"guide_y":list(guide_y),"region":region,
              "measurements":measurements,"clips":clips,"files":files}
    (stage/"review.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    stage.rename(output)
    return {"status":"saved","files":[str(output/name) for name in (*files,"review.json")],
            "review":report}
