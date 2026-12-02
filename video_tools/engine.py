"""Bounded FFmpeg jobs. No shell strings; cancellable workers; validated publication."""
import json
import math
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from .model import validate, duration, number, frame_at_or_after, render_batches, IMAGE_EXTENSIONS, FORMATS
from .text import overlay

HIDDEN = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


class Cancelled(Exception):
    pass


def terminate_owned(proc):
    """Chocolatey launchers may spawn FFmpeg; stop only this owned process tree."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                       creationflags=HIDDEN, timeout=8)
    else:
        proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


def executable(name):
    override = os.environ.get(f"VT_{name.upper()}")
    found = shutil.which(override or name)
    if not found:
        raise ValueError(f"{name} is missing. Install FFmpeg and add its bin folder to PATH, or set VT_{name.upper()}.")
    return found


def probe(path):
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise ValueError(f"File not found: {p}")
    r = subprocess.run([executable("ffprobe"), "-v", "error", "-show_format", "-show_streams",
                        "-of", "json", str(p)], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", creationflags=HIDDEN, timeout=60)
    if r.returncode:
        raise ValueError(f"Cannot read {p.name}: {r.stderr.strip()}")
    info = json.loads(r.stdout)
    info["path"] = str(p)
    return info


def media_duration(info):
    values = [info.get("format", {}).get("duration")]
    values += [s.get("duration") for s in info.get("streams", [])]
    return max((float(v) for v in values if v not in (None, "N/A")), default=0)


class Runner:
    def __init__(self, callback=None, cancel=None, work_root=None):
        self.callback = callback or (lambda event: None)
        self.cancel = cancel or threading.Event()
        default = Path(tempfile.gettempdir()) / "video-tools"
        self.work = Path(work_root or os.environ.get("VT_WORK_DIR", default)) / (time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:10])
        self.work.mkdir(parents=True)
        self._sequence = 0

    def emit(self, phase, progress=0, message=""):
        self.callback({"phase": phase, "progress": round(min(1, max(0, progress)), 4), "message": message})

    def run(self, args, phase, expected, offset=0, span=1, *, read_stdout=None, cwd=None):
        if self.cancel.is_set():
            raise Cancelled("Cancelled; partial work preserved")
        ffmpeg = executable("ffmpeg")
        command = [str(Path(ffmpeg).resolve()) if cwd else ffmpeg,
                   "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
                   "-threads", "2", "-filter_threads", "1", "-filter_complex_threads", "1", "-nostats"]
        if read_stdout is None:
            command += ["-progress", "pipe:1"]
        command += [str(a) for a in args]
        self._sequence += 1
        log = self.work / f"ffmpeg-{self._sequence:03d}.log"
        (self.work / f"command-{self._sequence:03d}.json").write_text(json.dumps(command, ensure_ascii=False, indent=2), encoding="utf-8")
        with log.open("w", encoding="utf-8") as err:
            stdout_mode = {"text": True, "encoding": "utf-8", "errors": "replace"} if read_stdout is None else {}
            proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=err, creationflags=HIDDEN, cwd=cwd, **stdout_mode)
            def terminate_when_cancelled():
                while proc.poll() is None:
                    if self.cancel.wait(.1):
                        try:
                            terminate_owned(proc)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                        except OSError:
                            pass
                        return
            watcher = threading.Thread(target=terminate_when_cancelled, daemon=True)
            watcher.start()
            result = None
            try:
                if read_stdout is None:
                    for line in proc.stdout:
                        key, _, value = line.strip().partition("=")
                        if key == "out_time_us":
                            try:
                                self.emit(phase, offset + span * float(value) / 1_000_000 / max(.01, expected))
                            except ValueError:
                                pass
                else:
                    result = read_stdout(proc.stdout)
                code = proc.wait()
            except BaseException:
                terminate_owned(proc)
                raise
            finally:
                proc.stdout.close()
            watcher.join(timeout=.3)
        if self.cancel.is_set():
            raise Cancelled("Cancelled; partial work preserved")
        if code:
            detail = log.read_text(encoding="utf-8")[-4000:]
            raise ValueError(f"FFmpeg failed during {phase}: {detail}\nWork files: {self.work}")
        return result


def encoding(extension, quality=20, codec="h264", audio_bitrate=192):
    quality = int(number(quality, "quality", 0, 40))
    if extension not in FORMATS:
        raise ValueError(f"Unsupported format: {extension}; choose {', '.join(FORMATS)}")
    if extension == "gif":
        return ["-loop", "0"]
    if extension == "webm":
        if codec not in ("h264", "vp9"):
            raise ValueError("WebM uses VP9; H.265 is not compatible")
        return ["-c:v", "libvpx-vp9", "-crf", str(quality + 10), "-b:v", "0", "-cpu-used", "4",
                "-row-mt", "1", "-c:a", "libopus", "-b:a", "160k"]
    if extension == "avi":
        if codec != "h264":
            raise ValueError("AVI uses MPEG-4 for legacy compatibility; use MP4/MKV for other codecs")
        return ["-c:v", "mpeg4", "-q:v", "3", "-c:a", "libmp3lame", "-b:a", "192k"]
    if codec not in ("h264", "h265"):
        raise ValueError("MP4, MOV and MKV support h264 or h265 in this program")
    result = ["-c:v", "libx265" if codec == "h265" else "libx264", "-crf", str(quality),
              "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", f"{audio_bitrate}k", "-threads", "2"]
    if codec == "h265":
        result += ["-x265-params", "pools=2:frame-threads=2"]
        if extension in ("mp4", "mov"):
            result += ["-tag:v", "hvc1"]
    if extension in ("mp4", "mov"):
        result += ["-movflags", "+faststart"]
    return result


def ensure_target(target, overwrite=False, inputs=()):
    p = Path(target).expanduser().resolve()
    if p.exists() and not overwrite:
        raise ValueError(f"Output already exists: {p}. Choose another name or use --overwrite.")
    if p in {Path(i).resolve() for i in inputs}:
        raise ValueError("Output must not overwrite an input file")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def publish(staged, target, overwrite=False, expected=None, video=True, cancel=None):
    if cancel and cancel.is_set():
        raise Cancelled("Cancelled before publication")
    info = probe(staged)
    if Path(staged).stat().st_size < 64 or not info.get("streams"):
        raise ValueError("Render is empty; output was not published")
    if video and not any(s["codec_type"] == "video" for s in info["streams"]):
        raise ValueError("Render has no video; output was not published")
    actual = media_duration(info)
    if expected and actual and abs(actual - expected) > max(.25, expected * .002):
        raise ValueError(f"Render duration {actual:.3f}s differs from expected {expected:.3f}s; output was not published")
    # Copy to the output filesystem before a no-clobber atomic rename/link.
    pending = target.parent / f".{target.name}.{uuid.uuid4().hex[:10]}.partial"
    shutil.copyfile(staged, pending)
    if cancel and cancel.is_set():
        raise Cancelled(f"Cancelled; unpublished file retained at {pending}")
    if overwrite:
        # Preserve the previous completed output rather than delete it.
        if target.exists():
            backup = target.with_name(target.name + f".backup-{uuid.uuid4().hex[:8]}")
            target.rename(backup)
        os.rename(pending, target)
    elif os.name == "nt":
        os.rename(pending, target)  # Windows refuses an existing destination.
    else:
        os.link(pending, target)  # Atomic no-clobber; retained pending link is harmless.
    info["path"] = str(target)
    info.setdefault("format", {})["filename"] = str(target)
    return {"status": "saved", "files": [str(target)], "duration": actual,
            "bytes": target.stat().st_size, "media": info}


def fit_filter(w, h, fit):
    if fit == "contain":
        return f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
    return f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1"


def atempo(speed):
    parts = []
    while speed > 2:
        parts.append("atempo=2")
        speed /= 2
    while speed < .5:
        parts.append("atempo=0.5")
        speed *= 2
    return ",".join(parts + [f"atempo={speed}"])


def audio_filters(settings, length):
    parts = []
    if settings.get("preset") == "voice":
        parts += ["highpass=f=80", "lowpass=f=12000", "afftdn=nf=-25", "acompressor=threshold=.125:ratio=3:attack=10:release=150:makeup=1.5"]
    elif settings.get("preset") == "impulse-thin-voice":
        parts += ["highpass=f=600:p=1", "highpass=f=600:p=2:t=q:w=1"]
    if settings.get("fade_in"):
        parts.append(f"afade=t=in:st=0:d={settings['fade_in']}")
    if settings.get("fade_out"):
        parts.append(f"afade=t=out:st={length-settings['fade_out']}:d={settings['fade_out']}")
    return ",".join(parts)


def join_staged(clips, staged, fps):
    from .animation import push_expression, impulse_transition_expression
    from .impact_transitions import IMPACT_TRANSITIONS, impact_expression

    count = len(clips)
    args = []
    for stage in staged:
        args += ["-threads:v", "1", "-i", str(stage)]
    filters = []
    for i in range(count):
        # Matroska intermediates have millisecond timestamps. Rebuild the exact
        # output-frame clock before framesync, otherwise a 333 ms main frame can
        # repeat a 300 ms caption instead of its matching 333.333 ms motion frame.
        filters += [f"[{i}:v]fps={fps},settb=AVTB,setpts=PTS-STARTPTS[v{i}]", f"[{i}:a]asetpts=PTS-STARTPTS[a{i}]"]
    v, a, cursor = "v0", "a0", clips[0]["duration"]
    for i in range(1, count):
        trans = clips[i - 1]["transition"]
        d = trans["duration"]
        nv, na = f"joinedv{i}", f"joineda{i}"
        if d:
            transition = f"transition={trans['type']}"
            if trans["type"].startswith("push"):
                transition = f"transition=custom:expr='{push_expression(trans['type'],trans['ease'])}'"
            elif trans["type"] in ("impulse-light-leak", "impulse-wrapped-zoom"):
                transition = f"transition=custom:expr='{impulse_transition_expression(trans['type'])}'"
            elif trans["type"] in IMPACT_TRANSITIONS:
                transition = f"transition=custom:expr='{impact_expression(trans['type'], round(d * fps))}'"
            filters += [f"[{v}][v{i}]xfade={transition}:duration={d}:offset={cursor-d}[{nv}]",
                        f"[{a}][a{i}]acrossfade=d={d}:c1=tri:c2=tri[{na}]"]
        else:
            filters += [f"[{v}][v{i}]concat=n=2:v=1:a=0[{nv}]", f"[{a}][a{i}]concat=n=2:v=0:a=1[{na}]"]
        normalized = f"normalizedv{i}"
        filters.append(f"[{nv}]fps={fps},settb=AVTB,setpts=PTS-STARTPTS[{normalized}]")
        v, a = normalized, na
        cursor += clips[i]["duration"] - d
    return args, filters, v, a, cursor


def stage_batches(clips, staged, batches, fps, runner, finish):
    plans, outputs = [], []
    previous_frames = 0
    span = (finish - .55) / len(batches)
    for i, (first, end) in enumerate(batches):
        args, filters, v, a, seconds = join_staged(clips[first:end], staged[first:end], fps)
        frames = round(seconds * fps)
        samples = round((previous_frames + frames) * 48000 / fps) - round(previous_frames * 48000 / fps)
        previous_frames += frames
        filters += [f"[{v}]trim=end_frame={frames}[vout]",
                    f"[{a}]aresample=48000,asetpts=N/SR/TB,apad=whole_len={samples},"
                    f"atrim=end_sample={samples},asetpts=N/SR/TB[aout]"]
        script = runner.work / f"batch-{i:02d}.filters.txt"
        script.write_text(";\n".join(filters), encoding="utf-8")
        output = runner.work / f"batch-{i:02d}.mkv"
        args += ["-filter_complex_script", str(script), "-map", "[vout]", "-map", "[aout]",
                 "-c:v", "ffv1", "-level", "3", "-threads", "2", "-c:a", "pcm_s16le", str(output)]
        phase = f"Joining shots {first + 1} to {end}"
        runner.emit(phase, .55 + i * span)
        runner.run(args, phase, seconds, .55 + i * span, span)
        outputs.append(output)
        plans.append({"duration": frames / fps, "transition": {"type": "cut", "duration": 0}})
    return plans, outputs


def render(raw, target, base=None, overwrite=False, runner=None, quality=20, codec="h264", dry_run=False,
           review_start=None, review_end=None, still=False):
    from .effects import filters as effect_filters
    from .animation import expression, crop_filter, fly_position
    p = validate(raw, base)
    paths = [c["path"] for c in p["clips"] + p["overlays"] + p["audio_tracks"]] + ([p["music"]["path"]] if p.get("music") else [])
    paths += [o["mask"] for o in p["overlays"] if o.get("mask")]
    target = ensure_target(target, overwrite, paths)
    ext = target.suffix.lower().lstrip(".")
    total = duration(p)
    full_total = total
    fps = p["canvas"]["fps"]
    selection = None
    if review_start is not None or review_end is not None or still:
        first = math.floor(number(0 if review_start is None else review_start, "review start", 0, total) * fps + 1e-8)
        last = first + 1 if still else round(number(review_end if review_end is not None else total, "review end", 0, total) * fps)
        if not 0 <= first < last <= round(total * fps):
            raise ValueError("Review range must contain output frames inside the movie")
        selection = {"start": first / fps, "end": last / fps, "start_frame": first, "end_frame": last}
        total = last / fps
    if still and ext != "png":
        raise ValueError("Composed frame output must end in .png")
    enc = (["-c:v", "png", "-threads", "2", "-update", "1", "-frames:v", "1"] if still
           else encoding(ext, quality, codec, audio_bitrate=p["export"]["audio_bitrate"]))
    expected = (selection["end"] - selection["start"]) if selection else total
    if dry_run:
        return {"status": "planned", "files": [str(target)], "duration": expected, "project": p, "selection": selection}
    runner = runner or Runner()
    w, h, fps = (p["canvas"][k] for k in ("width", "height", "fps"))
    if selection:
        # Preserve the timeline origin and all incoming transition handles. Only
        # the prefix through the requested end is prepared in this first pass.
        cursor = 0
        prefix = []
        for clip in p["clips"]:
            if cursor >= total - .5 / fps:
                break
            prefix.append(clip)
            cursor += clip["duration"] - clip["transition"]["duration"]
        p["clips"] = prefix
        p["overlays"] = [o for o in p["overlays"] if o["start"] < total]
        p["texts"] = [t for t in p["texts"] if t["start"] < total]
        p["annotations"] = [a for a in p["annotations"] if a["start"] < total]
        p["audio_tracks"] = [a for a in p["audio_tracks"] if a["start"] < total]
    # Velocity edits often split one source into many timeline clips.
    # Cache only within this render, and refresh a source when it changes.
    sources = {}

    def identity(path):
        stat = Path(path).stat()
        return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns

    def source_info(path):
        before = identity(path)
        cached = sources.get(path)
        if cached is not None and cached[0] == before:
            return cached[1]
        info = probe(path)
        if identity(path) == before:
            sources[path] = before, info
        return info

    count = len(p["clips"])
    staged = []
    clip_start = 0
    for i, clip in enumerate(p["clips"]):
        if runner.cancel.is_set():
            raise Cancelled("Cancelled")
        runner.emit("Preparing clips", .55 * i / count, f"Clip {i + 1}/{count}: {Path(clip['path']).name}")
        clip_length = clip["duration"]
        if selection and i == count - 1:
            incoming = p["clips"][i - 1]["transition"]["duration"] if i else 0
            clip_length = min(clip_length, max(total - clip_start, incoming + 1 / fps))
        image = Path(clip["path"]).suffix.lower() in IMAGE_EXTENSIONS
        frozen=clip.get("freeze_at") is not None and not image
        info = source_info(clip["path"])
        if not any(s["codec_type"] == "video" for s in info["streams"]):
            raise ValueError(f"Not a picture or video: {clip['path']}")
        has_audio = not image and not frozen and any(s["codec_type"] == "audio" for s in info["streams"])
        source_end = clip["start"] + clip_length * clip["speed"]
        if frozen and clip["freeze_at"] >= media_duration(info):
            raise ValueError("Freeze time must lie inside the source video")
        if not image and not frozen and source_end > media_duration(info) + 1 / fps + .02:
            raise ValueError(f"Clip {i + 1} exceeds its source duration. Shorten it or adjust start/speed.")
        args = (["-loop", "1", "-framerate", fps, "-i", clip["path"]] if image else
                ["-ss", clip["freeze_at"] if frozen else clip["start"], "-i", clip["path"]])
        if not has_audio:
            args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        vf = crop_filter(clip["crop"]) + fit_filter(w, h, clip.get("fit", p["canvas"]["fit"]))
        if frozen:
            vf=f"trim=end_frame=1,loop=loop=-1:size=1:start=0,setpts=N/({fps}*TB),"+vf
        vf += f",setpts=(PTS-STARTPTS)/{clip['speed'] if not image else 1},fps={fps}"
        if clip["keyframes"] or (image or frozen) and clip["motion"] != "none":
            frames = max(1, round(clip["duration"] * fps))
            z = f"1+0.08*on/{frames}" if clip["motion"] == "zoom-in" else f"1.08-0.08*on/{frames}"
            if clip["keyframes"]:
                z = expression(clip["keyframes"], "zoom", f"on/{fps}", 1)
            x = expression(clip["keyframes"], "x", f"on/{fps}", .5)
            y = expression(clip["keyframes"], "y", f"on/{fps}", .5)
            vf += f",scale={w*2}:{h*2},zoompan=z='{z}':x='(iw-iw/zoom)*({x})':y='(ih-ih/zoom)*({y})':d=1:s={w}x{h}:fps={fps}"
        vf += ",format=yuv420p"
        ef = effect_filters(clip["effects"], fps=fps)
        if ef:
            vf += "," + ",".join(ef)
        af = f"aformat=sample_fmts=fltp:channel_layouts=stereo,{atempo(clip['speed'])},volume={clip['volume']},aresample=48000,apad,atrim=duration={clip_length},asetpts=PTS-STARTPTS"
        extra = audio_filters(clip["audio"], clip["duration"])
        if extra:
            af += "," + extra
        stage = runner.work / f"clip-{i:03d}.mkv"
        video_filter = ["-vf", vf]
        if len(vf) > 4096:
            script = runner.work / f"clip-{i:03d}-video-filter.txt"
            script.write_text(vf, encoding="utf-8")
            video_filter = ["-filter_script:v", str(script)]
        args += ["-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0", *video_filter, "-af", af,
                 "-t", clip_length, "-c:v", "libx264", "-crf", "16", "-preset", "ultrafast", "-threads", "2",
                 "-c:a", "pcm_s16le", str(stage)]
        runner.run(args, "Preparing clips", clip_length, .55 * i / count, .55 / count)
        staged.append(stage)
        clip_start += clip["duration"] - clip["transition"]["duration"]
    render_start = .55
    batches = render_batches(p["clips"], w, h)
    joined_clips = p["clips"]
    if len(batches) > 1:
        # The final preview input may be shorter than its authored clip.
        joined_clips = [*joined_clips[:-1], {**joined_clips[-1], "duration": clip_length}]
        render_start = .73
        joined_clips, staged = stage_batches(joined_clips, staged, batches, fps, runner, render_start)
    args, filters, v, a, _ = join_staged(joined_clips, staged, fps)
    index = len(staged)
    ef = effect_filters(p["effects"], fps=fps)
    if ef:
        filters.append(f"[{v}]{','.join(ef)}[effectv]")
        v = "effectv"
    for i, o in enumerate(p["overlays"]):
        image = Path(o["path"]).suffix.lower() in IMAGE_EXTENSIONS
        oinfo = source_info(o["path"])
        if not any(s["codec_type"] == "video" for s in oinfo["streams"]):
            raise ValueError("Overlay must contain an image or video")
        if not image and o["source_start"] >= media_duration(oinfo):
            raise ValueError("Overlay source start is beyond its video")
        args += (["-framerate", fps] if image else ["-stream_loop", "-1", "-ss", o["source_start"]]) + ["-i", o["path"]]
        ow = max(2, round(w * o["width"] / 2) * 2)
        source = f"{index}:v"
        index += 1
        if image:
            # Decode a static image once. Repeat the decoded frame instead of
            # reading and inflating the same full-size PNG for the whole movie.
            held = f"held_overlay{i}"
            filters.append(f"[{source}]loop=loop=-1:size=1:start=0,setpts=N/({fps}*TB)[{held}]")
            source = held
        if o.get("mask"):
            mi = source_info(o["mask"])
            if not any(s["codec_type"] == "video" for s in mi["streams"]):
                raise ValueError("Mask must contain video or an image")
            mask_image = Path(o["mask"]).suffix.lower() in IMAGE_EXTENSIONS
            if not mask_image and o["mask_start"] + o["end"] - o["start"] > media_duration(mi) + .05:
                raise ValueError("Mask is shorter than the selected overlay; use the matching source range")
            args += (["-loop", "1", "-framerate", fps] if mask_image else ["-ss", o["mask_start"]]) + ["-i", o["mask"]]
            stream = next(s for s in oinfo["streams"] if s["codec_type"] == "video")
            filters.append(f"[{index}:v]scale={stream['width']}:{stream['height']},format=gray,fps={fps},setpts=PTS-STARTPTS[mask{i}]")
            filters.append(f"[{source}]fps={fps},setpts=PTS-STARTPTS[masksrc{i}]")
            filters.append(f"[masksrc{i}][mask{i}]alphamerge[masked{i}]")
            source = f"masked{i}"
            index += 1
        width_expr = expression(o["keyframes"], "width", "t", o["width"])
        # Dynamic width is applied after fitting, preserving the selected source proportions.
        scale = fit_filter(ow, h, "cover") if o["fit"] == "cover" else f"scale={ow}:-2,setsar=1"
        overlay_frames = frame_at_or_after(o['end'] - o['start'], fps) + 2
        chain = f"setpts=PTS-STARTPTS,{crop_filter(o['crop'])}{scale},fps={fps},trim=end_frame={overlay_frames},format=rgba"
        if o.get("chroma"):
            c = o["chroma"]
            chain += f",colorkey=0x{c['color'][1:]}:{c['similarity']}:{c['blend']}"
        if o["keyframes"]:
            chain += f",scale=w='max(2,trunc({w}*({width_expr})/2)*2)':h=-2:eval=frame"
        rotation = expression(o["keyframes"], "rotation", "t", o["rotation"])
        if o["rotation"] or any(k["rotation"] for k in o["keyframes"]):
            chain += f",rotate=angle='({rotation})*PI/180':ow='ceil(hypot(iw,ih)/2)*2':oh='ceil(hypot(iw,ih)/2)*2':c=none"
        chain += f",colorchannelmixer=aa={o['opacity']}"
        if o["fade_in"]:
            chain += f",fade=t=in:st=0:d={o['fade_in']}:alpha=1"
        if o["fade_out"]:
            chain += f",fade=t=out:st={o['end']-o['start']-o['fade_out']}:d={o['fade_out']}:alpha=1"
        # Round the combined start and frame time once. Separately rounded
        # clocks can otherwise make framesync hold the preceding overlay frame.
        filters.append(f"[{source}]{chain},settb=AVTB,setpts=round((N/{fps}+{o['start']})/TB)[overlay{i}]")
        nv = f"overlayv{i}"
        x = expression(o["keyframes"], "x", f"(t-{o['start']})", o["x"])
        y = expression(o["keyframes"], "y", f"(t-{o['start']})", o["y"])
        ox = expression(o["keyframes"], "offset_x", f"(t-{o['start']})", o["offset_x"])
        oy = expression(o["keyframes"], "offset_y", f"(t-{o['start']})", o["offset_y"])
        px=fly_position(f"((W-w)*({x})+W*({ox}))",o["entrance"],o["exit"],"x",f"(t-{o['start']})",o["end"]-o["start"])
        py=fly_position(f"((H-h)*({y})+H*({oy}))",o["entrance"],o["exit"],"y",f"(t-{o['start']})",o["end"]-o["start"])
        first, end = (frame_at_or_after(o[key], fps) for key in ("start", "end"))
        # Gate in frames. Comparing seconds with AVTB PTS can lose a one-frame
        # graphic entirely when its timestamp rounds down by a microsecond.
        filters.append(f"[{v}][overlay{i}]overlay=x='{px}':y='{py}':enable='gte(n,{first})*lt(n,{end})':eof_action=repeat[{nv}]")
        v = nv
    if p["texts"] or p["annotations"]:
        from .text import caption_track
        track = caption_track(p["texts"],w,h,fps,total,runner,p["annotations"])
        args += ["-i",str(track)]
        filters.append(f"[{index}:v]settb=AVTB,setpts=PTS-STARTPTS[captionlayer]")
        filters.append(f"[{v}][captionlayer]overlay=0:0:eof_action=repeat[captioned]")
        index += 1
        v = "captioned"
    sounds = []
    for i, track in enumerate(p["audio_tracks"]):
        info = source_info(track["path"])
        if not any(s["codec_type"] == "audio" for s in info["streams"]):
            raise ValueError("Audio track has no audio stream")
        if track["source_start"] + track["duration"] > media_duration(info) + .05:
            raise ValueError("Audio track exceeds its source duration")
        args += ["-ss", track["source_start"], "-i", track["path"]]
        af = f"atrim=duration={track['duration']},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,volume={track['volume']}"
        extra = audio_filters(track["audio"], track["duration"])
        if extra:
            af += "," + extra
        # adelay can emit leading silence without timestamps after an input seek.
        # Establish a sample clock before timestamp-based padding and trimming.
        af += f",adelay={round(track['start']*48000)}S:all=1,asetpts=N/SR/TB,apad,atrim=duration={total}"
        filters.append(f"[{index}:a]{af}[sound{i}]")
        sounds.append((f"sound{i}", track["role"]))
        index += 1
    voices = [label for label, role in sounds if role == "voice"]
    if voices:
        filters.append(f"[{a}]" + "".join(f"[{label}]" for label in voices) + f"amix=inputs={1+len(voices)}:duration=first:normalize=0[voicemix]")
        a = "voicemix"
    if p.get("music"):
        music = p["music"]
        minfo = source_info(music["path"])
        if not any(s["codec_type"] == "audio" for s in minfo["streams"]):
            raise ValueError("Music file has no audio stream")
        if music["start"] >= media_duration(minfo):
            raise ValueError("Music start is beyond the audio file")
        if music.get("loop", True):
            args += ["-stream_loop", "-1"]
        args += ["-ss", music["start"], "-i", music["path"]]
        mf = f"aresample=48000,aformat=channel_layouts=stereo,volume={music['volume']},apad,atrim=duration={total},asetpts=PTS-STARTPTS"
        if music["fade_in"]:
            mf += f",afade=t=in:st=0:d={music['fade_in']}"
        if music["fade_out"]:
            mf += f",afade=t=out:st={full_total-music['fade_out']}:d={music['fade_out']}"
        filters.append(f"[{index}:a]{mf}[music]")
        if music.get("duck"):
            filters += [f"[{a}]asplit=2[voiceout][sidechain]", "[music][sidechain]sidechaincompress=threshold=.025:ratio=8:attack=15:release=300[ducked]"]
            filters.append("[voiceout][ducked]amix=inputs=2:duration=first:normalize=0[mixed]")
        else:
            filters.append(f"[{a}][music]amix=inputs=2:duration=first:normalize=0[mixed]")
        a = "mixed"
    sfx = [label for label, role in sounds if role == "sfx"]
    if sfx:
        filters.append(f"[{a}]" + "".join(f"[{label}]" for label in sfx) + f"amix=inputs={1+len(sfx)}:duration=first:normalize=0[sfxmix]")
        a = "sfxmix"
    if sounds or p.get("music"):
        filters.append(f"[{a}]alimiter=limit=.95:latency=1[limited]")
        a = "limited"
    # Prepared audio is 48 kHz PCM in a millisecond container. Its samples
    # remain continuous through joins, but its packet timestamps can drift.
    # Give AAC muxing and composed review the same exact sample clock.
    filters.append(f"[{a}]asettb=1/48000,asetpts=N[clockeda]")
    a = "clockeda"
    if selection:
        start_sample = round(selection["start"] * 48000)
        end_sample = round(selection["end"] * 48000)
        filters += [f"[{v}]trim=start_frame={selection['start_frame']}:end_frame={selection['end_frame']},setpts=PTS-STARTPTS[reviewv]",
                    f"[{a}]atrim=start_sample={start_sample}:end_sample={end_sample},asetpts=N[reviewa]"]
        v, a = "reviewv", "reviewa"
    else:
        # Container clocks can round the final duration just past one more
        # output frame, especially at fractional frame rates.
        filters.append(f"[{v}]trim=end_frame={round(total * fps)}[boundedv]")
        v = "boundedv"
    if ext == "gif":
        filters += [f"[{v}]fps=15,split[g1][g2]", "[g1]palettegen=stats_mode=diff[palette]",
                    "[g2][palette]paletteuse=dither=sierra2_4a[gif]"]
        v = "gif"
    script = runner.work / "filters.txt"
    script.write_text(";\n".join(filters), encoding="utf-8")
    final = runner.work / f"render.{ext}"
    args += ["-filter_complex_script", str(script), "-map", f"[{v}]"]
    if ext != "gif" and not still:
        args += ["-map", f"[{a}]"]
    else:
        # All filtergraph outputs must be consumed, including unused project audio.
        script.write_text(script.read_text(encoding="utf-8") + f";\n[{a}]anullsink", encoding="utf-8")
    args += ["-t", expected] + enc + [str(final)]
    runner.emit("Rendering", render_start, "Composing transitions, text and audio")
    runner.run(args, "Rendering", total, render_start, .98 - render_start)
    result = publish(final, target, overwrite, None if still else expected, cancel=runner.cancel)
    result["work_directory"] = str(runner.work)
    if selection:
        result["selection"] = selection
    runner.emit("Complete", 1, str(target))
    return result


def convert(source, target, *, start=0, end=None, width=None, height=None, fps=None,
            speed=1, volume=1, mute=False, codec="h264", quality=20, overwrite=False,
            runner=None, dry_run=False, fit="contain", effects=None):
    from .effects import filters as effect_filters
    ef = effect_filters(effects)
    start = number(start, "start", 0, 864000)
    end = number(end, "end", .001, 864000) if end is not None else None
    speed = number(speed, "speed", .25, 4)
    volume = number(volume, "volume", 0, 4)
    fps = number(fps, "fps", 1, 60) if fps is not None else None
    for key, value in (("width", width), ("height", height)):
        if value is not None:
            dimension = number(value, key, 64, 3840)
            if not dimension.is_integer() or int(dimension) % 2:
                raise ValueError(f"{key} must be an even integer")
    if fit not in ("cover", "contain"):
        raise ValueError("fit must be cover or contain")
    info = probe(source)
    if not any(s["codec_type"] == "video" for s in info["streams"]):
        raise ValueError("Input has no video stream; use a project for pictures")
    total = media_duration(info)
    if not 0 <= start < total or end is not None and not start < end <= total + .05:
        raise ValueError("Trim range must lie inside the video; end is an absolute time")
    if not .25 <= speed <= 4 or not 0 <= volume <= 4:
        raise ValueError("Speed must be 0.25–4; volume must be 0–4")
    expected = ((end if end is not None else total) - start) / speed
    target = ensure_target(target, overwrite, [source])
    ext = target.suffix.lstrip(".").lower()
    enc = encoding(ext, quality, codec)
    if dry_run:
        return {"status": "planned", "files": [str(target)], "duration": expected}
    runner = runner or Runner()
    args = ["-ss", start, "-i", str(Path(source).resolve())]
    vf = [f"setpts=(PTS-STARTPTS)/{speed}"]
    if width and height:
        vf += [fit_filter(width, height, fit)]
    elif height:
        vf += [f"scale=-2:{height}"]
    elif width:
        vf += [f"scale={width}:-2"]
    else:
        vf += ["pad=ceil(iw/2)*2:ceil(ih/2)*2"]
    if fps:
        vf += [f"fps={fps}"]
    vf += ef
    if ext == "gif":
        vf += ["fps=15", "split[a][b];[a]palettegen[p];[b][p]paletteuse"]
        args += ["-an"]
    elif mute:
        args += ["-an"]
    elif any(s["codec_type"] == "audio" for s in info["streams"]):
        args += ["-af", f"{atempo(speed)},volume={volume}"]
    args += ["-vf", ",".join(vf), "-map_metadata", "0", "-t", expected] + enc
    final = runner.work / f"converted.{ext}"
    runner.run(args + [str(final)], "Converting", expected)
    result = publish(final, target, overwrite, expected, cancel=runner.cancel)
    result["work_directory"] = str(runner.work)
    return result


def audio(source, target, start=0, end=None, volume=1, overwrite=False, runner=None):
    start = number(start, "start", 0, 864000)
    end = number(end, "end", .001, 864000) if end is not None else None
    volume = number(volume, "volume", 0, 4)
    info = probe(source)
    if not any(s["codec_type"] == "audio" for s in info["streams"]):
        raise ValueError("Input has no audio stream")
    total = media_duration(info)
    if not 0 <= start < total or end is not None and not start < end <= total + .05:
        raise ValueError("Trim range must lie inside the media")
    target = ensure_target(target, overwrite, [source])
    enc = {"mp3": ["-c:a", "libmp3lame", "-q:a", "0"], "wav": ["-c:a", "pcm_s16le"],
           "flac": ["-c:a", "flac"], "m4a": ["-c:a", "aac", "-b:a", "192k"],
           "opus": ["-c:a", "libopus", "-b:a", "160k"]}.get(target.suffix.lstrip(".").lower())
    if not enc:
        raise ValueError("Audio output must be mp3, wav, flac, m4a or opus")
    runner = runner or Runner()
    expected = (end if end is not None else total) - start
    final = runner.work / target.name
    runner.run(["-ss", start, "-i", str(Path(source).resolve()), "-t", expected, "-vn",
                "-af", f"volume={volume}"] + enc + [str(final)], "Extracting audio", expected)
    return publish(final, target, overwrite, expected, video=False, cancel=runner.cancel)


def thumbnail(source, target, timepoint=0, width=640, overwrite=False, runner=None):
    timepoint = number(timepoint, "thumbnail time", 0, 864000)
    width = int(number(width, "thumbnail width", 64, 3840))
    target = ensure_target(target, overwrite, [source])
    if target.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
        raise ValueError("Thumbnail output must be jpg, png or webp")
    runner = runner or Runner()
    final = runner.work / target.name
    runner.run(["-ss", timepoint, "-i", str(Path(source).resolve()), "-frames:v", "1",
                "-vf", f"scale={width}:-2", str(final)], "Making thumbnail", 1)
    return publish(final, target, overwrite, cancel=runner.cancel)
