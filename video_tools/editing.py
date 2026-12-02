"""Reviewable pause edits and caption import. No speech recognition or uploads."""
import re
from pathlib import Path
from . import engine
from .model import audio_settings, local_file, number


def pause_ranges(length, silences, padding=.12, minimum_keep=.18):
    """Remove only interiors of long quiet spans; retain breath space at both edges."""
    cuts = []
    for start, end in silences:
        a, b = max(0, start + padding), min(length, end - padding)
        if b > a:
            cuts.append((a, b))
    keep, cursor = [], 0
    for a, b in sorted(cuts):
        if a > cursor:
            keep.append([cursor, a])
        cursor = max(cursor, b)
    if cursor < length:
        keep.append([cursor, length])
    # Tiny isolated islands are kept with neighboring context, not silently thrown away.
    merged = []
    for a, b in keep:
        if merged and b-a < minimum_keep:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return merged


def pauses(source, threshold=-38, minimum=.45, padding=.12, runner=None, start=0, end=None):
    threshold = number(threshold, "silence threshold dB", -80, -10)
    minimum = number(minimum, "minimum silence", .1, 10)
    padding = number(padding, "speech padding", 0, 1)
    info = engine.probe(source)
    if not any(s["codec_type"] == "audio" for s in info["streams"]):
        raise ValueError("Pause detection needs an audio stream")
    length = engine.media_duration(info)
    start = number(start, "analysis start", 0, length)
    end = number(end if end is not None else length, "analysis end", start+.01, length)
    length = end-start
    runner = runner or engine.Runner()
    # Runner retains info-level silencedetect stderr and owns cancellation of FFmpeg.
    runner.run(["-loglevel", "info", "-ss", start, "-i", str(Path(source).resolve()), "-t", length,
                "-vn", "-af", f"silencedetect=noise={threshold}dB:d={minimum}", "-f", "null", "-"], "Finding pauses", length)
    log = (runner.work / f"ffmpeg-{runner._sequence:03d}.log").read_text(encoding="utf-8")
    ranges, opened = [], None
    for kind, value in re.findall(r"silence_(start|end):\s*(-?[\d.]+)", log):
        value = max(0, min(length, float(value)))
        if kind == "start":
            opened = value
        elif opened is not None:
            ranges.append([opened, value]); opened = None
    if opened is not None:
        ranges.append([opened, length])
    keep = [[a+start, b+start] for a,b in pause_ranges(length, ranges, padding)]
    return {"status": "inspected", "source": str(Path(source).resolve()), "source_duration": engine.media_duration(info),
            "selection": [start,end], "threshold_db": threshold, "minimum_silence": minimum, "padding": padding,
            "silences": [[a+start,b+start] for a,b in ranges], "keep": keep,
            "duration": sum(b-a for a,b in keep), "removed_seconds": length-sum(b-a for a,b in keep),
            "warning": "Amplitude-based suggestions. Listen for quiet words and intentional pauses before using the cuts.",
            "work_directory": str(runner.work)}


def pause_project(report, width=854, height=480, fps=30):
    info = engine.probe(report["source"])
    if not any(s["codec_type"] == "video" for s in info["streams"]):
        raise ValueError("For audio-only recordings use audio-cuts with the saved pause plan")
    clips = []
    # Round inwards to complete output frames, preserving source A/V synchronization.
    for a,b in report["keep"]:
        length = int((b-a)*fps+.00001)/fps
        if length >= .1:
            clips.append({"path": report["source"], "start": a, "duration": length,
                          "transition": {"type": "cut"}, "audio": {"fade_in": .005, "fade_out": .005}})
    if not clips:
        raise ValueError("No usable segments found; adjust the threshold or padding")
    return {"version": 1, "canvas": {"width":width,"height":height,"fps":fps}, "clips": clips}


def anchored_audio_cuts(report, base):
    """Build a sample-aligned stem from ordered phrases, gaps and explicit joins."""
    segments = report.get("segments")
    if not isinstance(segments, list) or not 1 <= len(segments) <= 128 or "keep" in report:
        raise ValueError("Choose 1 to 128 anchored segments or a keep list")
    filters, labels, args = [], [], []
    sources = {}
    rate, cursor, earliest_overlap = 48000, 0, 0
    crossfades = {"linear": "tri", "equal-power": "qsin"}

    def add_gap(samples, name):
        if samples:
            filters.append(f"anullsrc=r={rate}:cl=stereo,atrim=end_sample={samples},"
                           f"aformat=sample_fmts=fltp[{name}]")
            labels.append(f"[{name}]")

    for i, segment in enumerate(segments):
        if not isinstance(segment, dict) or set(segment) - {"path", "start", "source_start", "duration", "volume", "audio", "crossfade"}:
            raise ValueError("Segment supports path, start, source_start, duration, volume, audio and crossfade")
        path = local_file(segment.get("path"), base)
        if path not in sources:
            info = engine.probe(path)
            if not any(stream["codec_type"] == "audio" for stream in info["streams"]):
                raise ValueError(f"Source has no audio: {path}")
            sources[path] = engine.media_duration(info)
        start = number(segment.get("start"), "segment start", 0, 86400)
        duration = number(segment.get("duration"), "segment duration", 1/rate, 86400)
        source_start = number(segment.get("source_start", 0), "segment source start", 0, sources[path])
        if source_start + duration > sources[path] + 1/rate:
            raise ValueError(f"Segment {i + 1} exceeds its source duration")
        first, end = round(start * rate), round((start + duration) * rate)
        if end <= first:
            raise ValueError(f"Segment {i + 1} has no output samples")
        overlap = max(0, cursor - first)
        mode = segment.get("crossfade")
        if overlap:
            if not isinstance(mode, str) or mode not in crossfades or first < earliest_overlap or end <= cursor:
                raise ValueError(f"Segment {i + 1} overlaps. Specify a linear or equal-power crossfade between adjacent clips.")
        elif mode is not None:
            raise ValueError(f"Segment {i + 1} has a crossfade without an overlap")
        add_gap(max(0, first - cursor), f"gap{i}")
        volume = number(segment.get("volume", 1), "segment volume", 0, 4)
        effects = engine.audio_filters(audio_settings(segment.get("audio"), duration), duration)
        args += ["-threads", "1", "-ss", source_start, "-i", path]
        chain = (f"[{i}:a]aresample={rate},aformat=sample_fmts=fltp:channel_layouts=stereo,"
                 f"atrim=end_sample={end-first},asetpts=N/SR/TB,volume={volume}")
        if effects:
            chain += f",{effects}"
        filters.append(f"{chain},apad=whole_len={end-first},atrim=end_sample={end-first},asetpts=N/SR/TB[seg{i}]")
        if overlap:
            curve = crossfades[mode]
            previous = labels.pop()
            filters.append(f"{previous}[seg{i}]acrossfade=ns={overlap}:c1={curve}:c2={curve}[joined{i}]")
            labels.append(f"[joined{i}]")
        else:
            labels.append(f"[seg{i}]")
        earliest_overlap = max(first + 1, cursor)
        cursor = end

    total = number(report.get("duration", cursor/rate), "stem duration", (cursor-.5)/rate, 86400)
    end = round(total*rate)
    if end < cursor:
        raise ValueError("Stem duration ends before the final segment")
    add_gap(end - cursor, "tail")
    filters.append("".join(labels) + f"concat=n={len(labels)}:v=0:a=1[out]")
    return args, filters, end/rate, list(sources)


def audio_keep_ranges(report, base):
    source = local_file(report.get("source"), base)
    info = engine.probe(source)
    if not any(s["codec_type"] == "audio" for s in info["streams"]):
        raise ValueError("Source has no audio")
    ranges = report.get("keep")
    if not isinstance(ranges, list) or not 1 <= len(ranges) <= 512:
        raise ValueError("keep needs 1 to 512 source ranges")
    filters, labels, previous, total = [], [], 0, 0
    for i, pair in enumerate(ranges):
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("Each keep range needs [start, end]")
        a = number(pair[0], "keep start", previous, engine.media_duration(info))
        b = number(pair[1], "keep end", a+.01, engine.media_duration(info))
        d = b-a; previous = b; total += d
        filters.append(f"[0:a]atrim=start={a}:end={b},asetpts=PTS-STARTPTS,afade=t=in:d=0.005,afade=t=out:st={max(0,d-.005)}:d=0.005[s{i}]")
        labels.append(f"[s{i}]")
    filters.append("".join(labels)+f"concat=n={len(ranges)}:v=0:a=1[out]")
    return ["-i", source], filters, total, [source]


def audio_cuts(report, target, overwrite=False, runner=None, *, base=None):
    if not isinstance(report, dict):
        raise ValueError("Audio edit plan must be an object")
    base = Path(base or Path.cwd())
    build = anchored_audio_cuts if "segments" in report else audio_keep_ranges
    args, filters, total, sources = build(report, base)
    target = engine.ensure_target(target, overwrite, sources)
    enc = {"wav":["-c:a","pcm_s16le"], "flac":["-c:a","flac"], "mp3":["-c:a","libmp3lame","-q:a","2"],
           "m4a":["-c:a","aac","-b:a","192k"], "opus":["-c:a","libopus","-b:a","128k"]}.get(target.suffix[1:].lower())
    if not enc:
        raise ValueError("Choose WAV, FLAC, MP3, M4A or Opus")
    runner = runner or engine.Runner()
    script = runner.work / "audio-cuts.txt"; script.write_text(";\n".join(filters), encoding="utf-8")
    staged = runner.work / target.name
    runner.run(args+["-filter_complex_script",str(script),"-map","[out]"]+enc+[str(staged)], "Editing audio", total)
    result = engine.publish(staged,target,overwrite,total,video=False,cancel=runner.cancel)
    result["work_directory"] = str(runner.work)
    return result


def captions(text, size=34, y=.82, *, style=None, canvas_width=None):
    """SRT and plain WebVTT cues. Reject malformed timing rather than invent it."""
    def stamp(value):
        parts = value.replace(",", ".").split(":")
        return sum(float(v)*60**i for i,v in enumerate(reversed(parts)))
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r", "").strip()):
        lines = block.splitlines()
        at = next((i for i,l in enumerate(lines) if "-->" in l), None)
        if at is None:
            continue
        match = re.fullmatch(r"\s*([\d:.,]+)\s+-->\s+([\d:.,]+)(?:\s+.*)?", lines[at])
        if not match:
            raise ValueError("Malformed caption timestamp")
        start,end = map(stamp, match.groups())
        if not 0 <= start < end:
            raise ValueError("Caption end must follow its start")
        words = re.sub(r"<[^>]+>", "", "\n".join(lines[at+1:])).strip()
        if words:
            cues.append({"text":words,"start":start,"end":end,"size":size,"y":y,"width":.88})
    if not cues or len(cues) > 256:
        raise ValueError("Expected 1 to 256 timed SRT/WebVTT captions")
    if style:
        from .caption_styles import caption_defaults
        if not isinstance(canvas_width,(int,float)) or not 64 <= canvas_width <= 7680:
            raise ValueError("Styled captions need a valid canvas width")
        for cue in cues:
            cue.update(caption_defaults(style,canvas_width,cue["end"]-cue["start"]))
    return cues
