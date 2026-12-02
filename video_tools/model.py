"""Validated, portable project format shared by the CLI and local GUI."""
import copy
import math
from pathlib import Path
from .caption_styles import FACES
from . import rust_core
from .impact_transitions import IMPACT_DEFAULTS, IMPACT_TRANSITIONS

TRANSITIONS = {
    "cut": "Cut", "fade": "Crossfade", "wipeleft": "Wipe left",
    "wiperight": "Wipe right", "wipeup": "Wipe up", "wipedown": "Wipe down",
    "slideleft": "Slide left", "slideright": "Slide right",
    "circleopen": "Circle reveal", "circleclose": "Circle close",
    "pixelize": "Pixel dissolve", "dissolve": "Random dissolve",
    "radial": "Clock wipe", "diagtl": "Diagonal wipe",
    "smoothleft": "Smooth slide", "zoomin": "Zoom in",
    "hlslice": "Horizontal blinds", "vdslice": "Vertical blinds",
    "fadeblack": "Fade through black", "fadewhite": "Fade through white",
    "hblur": "Blur dissolve", "smoothright": "Smooth slide right",
    "smoothup": "Smooth slide up", "smoothdown": "Smooth slide down",
    "squeezeh": "Horizontal squeeze", "squeezev": "Vertical squeeze",
    "pushleft": "Push left", "pushright": "Push right",
    "pushup": "Push up", "pushdown": "Push down",
    "impulse-light-leak": "Impulse Note light leak",
    "impulse-wrapped-zoom": "Impulse Note wrapped zoom",
    **IMPACT_TRANSITIONS,
}
FORMATS = ("mp4", "mkv", "mov", "webm", "avi", "gif")
AUDIO_PRESETS = {"none": "Original", "voice": "Voice cleanup", "impulse-thin-voice": "Thin voice"}
SIZES = {"portrait-480": (480, 854), "landscape-480": (854, 480),
         "square-480": (480, 480), "portrait-720": (720, 1280),
         "landscape-720": (1280, 720), "portrait-1080": (1080, 1920),
         "landscape-1080": (1920, 1080), "square-1080": (1080, 1080)}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}


def number(value, name, low, high):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None
    if not math.isfinite(result) or not low <= result <= high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return result


def frame_at_or_after(time, fps):
    """Return the first output frame in a half-open interval starting at time."""
    return math.ceil(time * fps - 1e-8)


def local_file(value, base):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("A local media path is required")
    p = Path(value).expanduser()
    p = (base / p).resolve() if not p.is_absolute() else p.resolve()
    if not p.is_file():
        raise ValueError(f"File not found: {p}")
    return str(p)


def crop_spec(raw):
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) - {"x", "y", "width", "height"}:
        raise ValueError("crop needs x, y, width, height fractions")
    c = {k: number(raw.get(k, d), "crop " + k, low, 1) for k, d, low in
         (("x", 0, 0), ("y", 0, 0), ("width", 1, .02), ("height", 1, .02))}
    if c["x"] + c["width"] > 1.000001 or c["y"] + c["height"] > 1.000001:
        raise ValueError("Crop extends outside source")
    return c


def audio_settings(raw, length):
    if raw is not None and not isinstance(raw, dict):
        raise ValueError("audio must be an object")
    a = dict(raw or {})
    if set(a) - {"preset", "fade_in", "fade_out"}:
        raise ValueError("audio supports preset, fade_in, fade_out")
    preset = a.get("preset", "none")
    if not isinstance(preset, str) or preset not in AUDIO_PRESETS:
        raise ValueError(f"Audio preset must be one of {', '.join(AUDIO_PRESETS)}")
    a.setdefault("preset", "none")
    for k in ("fade_in", "fade_out"):
        a[k] = number(a.get(k, 0), k, 0, length)
    return a


def transition_default(kind, fps):
    return max(1 / fps, IMPACT_DEFAULTS.get(kind, .5))


RENDER_PIXEL_BUDGET = 64_000_000


def render_batches(clips, width, height):
    """Bound the number of simultaneous decoded inputs, splitting at cuts."""
    limit = RENDER_PIXEL_BUDGET // (width * height)
    batches = []
    first = 0
    while first < len(clips):
        end = min(first + limit, len(clips))
        if end < len(clips):
            while end > first and clips[end - 1]['transition']['duration']:
                end -= 1
        if end == first:
            raise ValueError('A continuous transition run exceeds the render memory budget. Add a cut or lower the resolution.')
        batches.append((first, end))
        first = end
    return batches


def validate(raw, base=None):
    result = rust_core.call("validate", project=raw, base=str(Path(base or Path.cwd()).resolve()))
    if not rust_core.legacy_needed(result):
        return result
    return _validate_python(raw, base)


def _validate_python(raw, base=None):
    if not isinstance(raw, dict):
        raise ValueError("Project must be a JSON object")
    p = copy.deepcopy(raw)
    if p.get("version", 1) != 1:
        raise ValueError("Unsupported project version; expected 1")
    base = Path(base or Path.cwd()).resolve()
    canvas = p.setdefault("canvas", {})
    if not isinstance(canvas, dict):
        raise ValueError("canvas must be an object")
    for key, default in (("width", 854), ("height", 480)):
        n = number(canvas.get(key, default), key, 64, 3840)
        if not n.is_integer() or int(n) % 2:
            raise ValueError(f"{key} must be an even integer")
        canvas[key] = int(n)
    canvas["fps"] = number(canvas.get("fps", 30), "fps", 1, 60)
    if canvas.get("fit", "cover") not in ("cover", "contain"):
        raise ValueError("canvas.fit must be cover or contain")
    canvas.setdefault("fit", "cover")
    from .effects import validate_effects
    if not isinstance(p.get("clips"), list) or not 1 <= len(p["clips"]) <= 128:
        raise ValueError("A project needs 1 to 128 clips (join longer projects in batches)")
    fps = canvas["fps"]
    shortest_clip = min(.1, max(1, round(.1 * fps)) / fps)
    shortest_transition = min(.05, 1 / fps)
    longest_clip_frames = math.floor(86400 * fps)
    longest_transition_frames = math.floor(10 * fps)
    for i, clip in enumerate(p["clips"]):
        if not isinstance(clip, dict):
            raise ValueError(f"Clip {i + 1} must be an object")
        clip["path"] = local_file(clip.get("path"), base)
        clip["duration"] = number(clip.get("duration", 3), "clip duration", shortest_clip, 86400)
        # Align boundaries with output frames to keep transitions and audio in sync.
        clip["duration"] = min(longest_clip_frames, max(1, round(clip["duration"] * fps))) / fps
        clip["effects"] = validate_effects(clip.get("effects"), fps=fps, length=clip["duration"])
        clip["start"] = number(clip.get("start", 0), "clip start", 0, 864000)
        clip["speed"] = number(clip.get("speed", 1), "clip speed", .25, 4)
        if clip.get("freeze_at") is not None:
            if Path(clip['path']).suffix.lower() in IMAGE_EXTENSIONS:
                raise ValueError("freeze_at applies to video; images are already still")
            clip["freeze_at"]=number(clip["freeze_at"],"freeze source time",0,864000)
            if clip["speed"]!=1:raise ValueError("A freeze frame has no playback speed; use speed 1")
        clip["volume"] = number(clip.get("volume", 1), "clip volume", 0, 4)
        clip["crop"] = crop_spec(clip.get("crop"))
        clip["audio"] = audio_settings(clip.get("audio"), clip["duration"])
        from .animation import keyframes, fly_motion
        clip["keyframes"] = keyframes(clip.get("keyframes"), {"zoom": 1, "x": .5, "y": .5},
                                      {"zoom": (1, 8), "x": (0, 1), "y": (0, 1)}, clip["duration"])
        if clip.get("motion", "none") not in ("none", "zoom-in", "zoom-out"):
            raise ValueError("motion must be none, zoom-in or zoom-out")
        clip.setdefault("motion", "none")
        if clip.get("fit", canvas["fit"]) not in ("cover", "contain"):
            raise ValueError("Clip fit must be cover or contain")
        transition = clip.setdefault("transition", {"type": "fade"})
        if not isinstance(transition, dict) or transition.get("type", "fade") not in TRANSITIONS:
            raise ValueError(f"Clip {i + 1}: unknown transition")
        transition.setdefault("type", "fade")
        from .animation import EASINGS
        transition.setdefault("ease", "fast" if transition["type"].startswith("push") else "linear")
        if transition["ease"] not in EASINGS[:-1]:
            raise ValueError("Unknown transition easing")
        transition["duration"] = (0 if transition["type"] == "cut" or i == len(p["clips"]) - 1
                                  else number(transition.get("duration", transition_default(transition["type"], fps)),
                                              "transition duration", shortest_transition, 10))
        transition["duration"] = min(longest_transition_frames, round(transition["duration"] * fps)) / fps
        if transition["type"] != "cut" and i < len(p["clips"]) - 1 and transition["duration"] <= 0:
            raise ValueError("Transition is shorter than one output frame")
    for i, clip in enumerate(p["clips"]):
        incoming = p["clips"][i - 1]["transition"]["duration"] if i else 0
        overlap_frames = round(incoming * fps) + round(clip["transition"]["duration"] * fps)
        if overlap_frames >= round(clip["duration"] * fps):
            raise ValueError(f"Clip {i + 1}: transitions consume the entire clip; shorten transitions or lengthen clip")
    render_batches(p["clips"], canvas["width"], canvas["height"])
    total = duration(p)
    p["effects"] = validate_effects(p.get("effects"), fps=fps, length=total)
    from .rhythm_grid import validate_grid
    if "rhythm_grid" in p:
        p["rhythm_grid"] = validate_grid(p["rhythm_grid"])
    markers = p.setdefault("markers", [])
    if not isinstance(markers, list) or len(markers) > 128:
        raise ValueError("markers must be a list of at most 128 timeline markers")
    for marker in markers:
        if (not isinstance(marker, dict) or not {"time", "label"} <= set(marker)
                or set(marker) - {"time", "label", "rhythm"}):
            raise ValueError("Each marker needs time and label, with an optional rhythm cue")
        label = marker["label"]
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 120:
            raise ValueError("Marker label must contain 1 to 120 characters")
        marker["label"] = label.strip()
        marker["time"] = number(marker["time"], "marker time", 0, total)
        if marker["time"] >= round(total*canvas["fps"])/canvas["fps"]:
            raise ValueError("Marker time must be before the movie ends")
        if "rhythm" in marker:
            from .rhythm_audit import validate_cue
            marker["rhythm"] = validate_cue(marker["rhythm"], marker["time"], fps, total)
    markers.sort(key=lambda marker: marker["time"])
    from .annotations import validate_annotations
    p["annotations"]=validate_annotations(p.get("annotations"),total)
    overlays = p.setdefault("overlays", [])
    if not isinstance(overlays, list) or len(overlays) > 32:
        raise ValueError("overlays must be a list of at most 32 images or videos")
    for o in overlays:
        if not isinstance(o, dict):
            raise ValueError("Overlay must be an object")
        o["path"] = local_file(o.get("path"), base)
        for key, default, low, high in (("start", 0, 0, total), ("source_start", 0, 0, 864000),
                                       ("opacity", 1, 0, 1), ("width", 1, .02, 1),
                                       ("x", 0, 0, 1), ("y", 0, 0, 1),
                                       ("offset_x", 0, -4, 4), ("offset_y", 0, -4, 4)):
            o[key] = number(o.get(key, default), "overlay " + key, low, high)
        o["end"] = number(o.get("end", total), "overlay end", o["start"] + .01, total)
        if o.get("fit", "contain") not in ("contain", "cover"):
            raise ValueError("Overlay fit must be contain or cover")
        o.setdefault("fit", "contain")
        o["rotation"] = number(o.get("rotation", 0), "overlay rotation", -360, 360)
        o["crop"] = crop_spec(o.get("crop"))
        for k in ("fade_in", "fade_out"):
            o[k] = number(o.get(k, 0), k, 0, o["end"] - o["start"])
        o["keyframes"] = keyframes(o.get("keyframes"), {k: o[k] for k in ("width", "x", "y", "rotation", "offset_x", "offset_y")},
                                  {"width": (.02, 1), "x": (0, 1), "y": (0, 1), "rotation": (-360, 360), "offset_x": (-4,4), "offset_y": (-4,4)}, o["end"]-o["start"])
        from .animation import fly_motion
        for key in ("entrance","exit"):
            o[key]=fly_motion(o.get(key),o["end"]-o["start"],canvas["fps"])
        moving=sum(o[key]["duration"] for key in ("entrance","exit") if o[key]["type"]!="none")
        if moving > o["end"]-o["start"]+1e-6:
            raise ValueError("Entrance and exit durations overlap; shorten the moves or lengthen the overlay")
        if o.get("mask"):
            o["mask"] = local_file(o["mask"], base)
            o["mask_start"] = number(o.get("mask_start",o["source_start"]),"mask source start",0,864000)
        chroma = o.get("chroma")
        if chroma is not None:
            import re
            if not isinstance(chroma, dict) or not re.fullmatch(r"#[0-9a-fA-F]{6}", chroma.get("color", "")):
                raise ValueError("chroma.color must be #RRGGBB")
            o["chroma"] = {"color": chroma["color"], "similarity": number(chroma.get("similarity", .12), "chroma similarity", .01, 1),
                           "blend": number(chroma.get("blend", .05), "chroma blend", 0, 1)}
    export = p.setdefault("export", {"filename": "movie.mp4", "quality": 20, "codec": "h264"})
    if not isinstance(export, dict):
        raise ValueError("export must be an object")
    name = export.setdefault("filename", "movie.mp4")
    if not isinstance(name, str) or not name or any(c in name for c in '/\\:<>\"|?*') or Path(name).suffix.lower()[1:] not in FORMATS:
        raise ValueError("export.filename must be a video filename without folder separators")
    export["quality"] = number(export.get("quality", 20), "export quality", 0, 40)
    if export["quality"] != int(export["quality"]):
        raise ValueError("export quality must be an integer")
    bitrate = number(export.get("audio_bitrate", 192), "AAC export bitrate", 96, 320)
    if not bitrate.is_integer():
        raise ValueError("AAC export bitrate must be a whole number of kbps")
    export["audio_bitrate"] = int(bitrate)
    if export.get("codec", "h264") not in ("h264", "h265", "vp9"):
        raise ValueError("Unknown export codec")
    export.setdefault("codec", "h264")
    texts = p.setdefault("texts", [])
    if not isinstance(texts, list) or len(texts) > 256:
        raise ValueError("texts must be a list of at most 256 overlays")
    for t in texts:
        if not isinstance(t, dict) or not isinstance(t.get("text"), str) or len(t["text"]) > 2000:
            raise ValueError("Each overlay needs text (up to 2000 characters)")
        t["start"] = number(t.get("start", 0), "text start", 0, total)
        t["end"] = number(t.get("end", total), "text end", t["start"] + .01, total)
        t["size"] = number(t.get("size", canvas["width"] / 14), "text size", 8, 500)
        t["y"] = number(t.get("y", .5), "text vertical position", .05, .95)
        t["width"] = number(t.get("width", .88), "text width", .1, .98)
        t["x"] = number(t.get("x", .5), "text horizontal position", 0, 1)
        if "font_face" in t and t["font_face"] not in FACES:
            raise ValueError("Unknown caption font face")
        if "stroke_ratio" in t:
            t["stroke_ratio"] = number(t["stroke_ratio"], "caption stroke ratio", .015, .22)
        if "balance_lines" in t and not isinstance(t["balance_lines"],bool):
            raise ValueError("Caption balance_lines must be true or false")
        if "stroke_color" in t:
            stroke = t["stroke_color"]
            if (not isinstance(stroke, str) or len(stroke) != 7 or stroke[0] != "#"
                    or any(c not in "0123456789abcdefABCDEF" for c in stroke[1:])):
                raise ValueError("Caption stroke color must be #RRGGBB")
        for k in ("fade_in", "fade_out"):
            t[k] = number(t.get(k, 0), k, 0, t["end"] - t["start"])
        reveal = t.get("reveal")
        if reveal is not None:
            if not isinstance(reveal, dict) or set(reveal) - {"duration", "from"}:
                raise ValueError("Text reveal supports duration and from")
            t["reveal"] = {
                "duration": number(reveal.get("duration"), "text reveal duration", .01, t["end"] - t["start"]),
                "from": number(reveal.get("from", 0), "starting reveal width", 0, 1),
            }
        for key in ("entrance","exit"):
            t[key]=fly_motion(t.get(key),t["end"]-t["start"],canvas["fps"])
        moving=sum(t[key]["duration"] for key in ("entrance","exit") if t[key]["type"]!="none")
        if moving > t["end"]-t["start"]+1e-6:
            raise ValueError("Text entrance and exit durations overlap")
    if p.get("music"):
        music = p["music"]
        if not isinstance(music, dict):
            raise ValueError("music must be an object")
        music["path"] = local_file(music.get("path"), base)
        music["start"] = number(music.get("start", 0), "music start", 0, 864000)
        music["volume"] = number(music.get("volume", .65), "music volume", 0, 4)
        music["fade_in"] = number(music.get("fade_in", .15), "music fade in", 0, total)
        music["fade_out"] = number(music.get("fade_out", .5), "music fade out", 0, total)
        if not isinstance(music.get("duck", False), bool):
            raise ValueError("music.duck must be true or false")
    tracks = p.setdefault("audio_tracks", [])
    if not isinstance(tracks, list) or len(tracks) > 64:
        raise ValueError("audio_tracks must contain at most 64 timed sounds")
    for track in tracks:
        if not isinstance(track, dict):
            raise ValueError("Audio track must be an object")
        track["path"] = local_file(track.get("path"), base)
        track["start"] = number(track.get("start", 0), "audio timeline start", 0, total)
        track["source_start"] = number(track.get("source_start", 0), "audio source start", 0, 864000)
        track["duration"] = number(track.get("duration", total-track["start"]), "audio duration", .01, total-track["start"])
        track["volume"] = number(track.get("volume", 1), "audio volume", 0, 4)
        if track.get("role", "sfx") not in ("voice", "sfx"):
            raise ValueError("Audio role must be voice or sfx")
        track.setdefault("role", "sfx")
        track["audio"] = audio_settings(track.get("audio"), track["duration"])
    p["version"] = 1
    return p


def duration(p):
    fps = p["canvas"]["fps"]
    frames = sum(round(c["duration"] * fps) - round(c["transition"]["duration"] * fps) for c in p["clips"])
    return round(frames / fps, 6)


def project_from_files(paths, seconds=3, transition="fade", overlap=None,
                       size="landscape-480", fps=30, text="", music=None):
    w, h = SIZES[size]
    overlap = transition_default(transition, fps) if overlap is None else overlap
    p = {"version": 1, "canvas": {"width": w, "height": h, "fps": fps, "fit": "cover"},
         "clips": [{"path": str(Path(f).resolve()), "duration": seconds,
                    "transition": {"type": transition, "duration": overlap}} for f in paths], "texts": []}
    if text:
        p["texts"] = [{"text": text, "size": w / 14, "y": .5, "box": False}]
    if music:
        p["music"] = {"path": str(Path(music).resolve()), "volume": .65, "loop": True}
    return p
