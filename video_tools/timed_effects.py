"""Frame-scheduled visual accents on a continuing shot or timeline."""
import math

from .model import number
from .stylized_effects import (
    PLANES, diffraction_flare, film_burn, locator_pulse, luminous_edges, shutter_smear, signal_lock, spectral_scan,
)


TIMED_EFFECTS = {
    "radial-pulse": {"label": "Radial pulse", "duration": .32, "strength": .65},
    "rgb-pulse": {"label": "RGB pulse", "duration": .24, "strength": .65},
    "exposure-pulse": {"label": "Exposure pulse", "duration": .24, "strength": .65},
    "hue-cycle": {"label": "Hue cycle", "duration": .75, "strength": 1.},
    "light-sweep": {"label": "Light sweep", "duration": .5, "strength": .52},
    "film-burn": {"label": "Film edge burn", "duration": .27, "strength": .72},
    "edge-glow": {"label": "Luminous outlines", "duration": .27, "strength": .62},
    "signal-lock": {"label": "Signal acquisition", "duration": .23, "strength": .69},
    "locator-pulse": {"label": "Locator pulse", "duration": .33, "strength": .76, "positioned": True},
    "diffraction-flare": {"label": "Diffraction flare", "duration": .24, "strength": .83, "positioned": True},
    "ghost-trail": {"label": "Frame echoes", "duration": .3, "strength": .65},
    "spectral-scan": {"label": "Spectral scan", "duration": .36, "strength": .72},
    "shutter-smear": {"label": "Directional shutter smear", "duration": .23, "strength": .76,
                      "positioned": True, "directional": True},
}
MAX_ACCENTS = 32
MAX_ACCENT_SECONDS = 8
MAX_TIMELINE_SECONDS = 128 * 86400
PULSE_SHAPE = {"radial-pulse": (.22, 2.45), "rgb-pulse": (.21, 2.), "signal-lock": (.16, 2.15)}
POSITIONED_PULSES = {"locator-pulse": locator_pulse, "diffraction-flare": diffraction_flare, "shutter-smear": shutter_smear}
SYMMETRIC_PULSES = {"exposure-pulse", "light-sweep", "film-burn", "edge-glow", "spectral-scan", *POSITIONED_PULSES}


def validate_accents(raw, fps, length=None):
    if not isinstance(raw, list) or len(raw) > MAX_ACCENTS:
        raise ValueError(f"Effect accents must be a list of at most {MAX_ACCENTS} entries")
    if not raw:
        return []
    if fps is None:
        raise ValueError("Timed effects need a project with a fixed output frame rate")
    length_frames = round(length * fps) if length is not None else None
    longest = math.floor(MAX_ACCENT_SECONDS * fps)
    normalized = []
    for accent in raw:
        if not isinstance(accent, dict) or set(accent) - {"type", "start", "duration", "strength", "x", "y", "angle"}:
            raise ValueError("An effect accent supports type, start, duration, strength, position and direction where available")
        kind = accent.get("type")
        if not isinstance(kind, str) or kind not in TIMED_EFFECTS:
            raise ValueError("Unknown effect accent type")
        defaults = TIMED_EFFECTS[kind]
        start = number(accent.get("start"), "accent start", 0, MAX_TIMELINE_SECONDS)
        span = number(accent.get("duration", defaults["duration"]), "accent duration", .001, MAX_ACCENT_SECONDS)
        strength = number(accent.get("strength", defaults["strength"]), "accent strength", 0, 1)
        first = round(start * fps)
        frames = min(longest, max(1, round(span * fps)))
        if length_frames is not None and first + frames > length_frames:
            raise ValueError("Effect accent must fit inside the clip or movie")
        item = {"type": kind, "start": first / fps, "duration": frames / fps, "strength": strength}
        if defaults.get("positioned"):
            for axis in ("x", "y"):
                item[axis] = number(accent.get(axis, .5), f"accent {axis}", 0, 1)
        elif "x" in accent or "y" in accent:
            raise ValueError("This effect does not accept a position")
        if defaults.get("directional"):
            item["angle"] = number(accent.get("angle", 0), "accent angle", -180, 180)
        elif "angle" in accent:
            raise ValueError("This effect does not accept a direction")
        normalized.append(item)
    return normalized


def _radial_pulse(sample):
    # Weighted, same-frame samples along a ray keep the composition's center.
    cx, cy = "(W-1)/2", "(H-1)/2"
    taps = []
    for scale, weight in ((.24, .06), (.36, .12), (.48, .19), (.60, .26),
                          (.72, .19), (.84, .12), (.96, .06)):
        zoom = f"(1+{scale}*ld(0))"
        taps.append(f"{weight}*{sample}({cx}+(X-{cx})/{zoom},{cy}+(Y-{cy})/{zoom})")
    return "+".join(taps)


def _rgb_pulse(sample):
    # Colored edges stay visible between the strips that move as a unit.
    band = "mod(floor(Y*12/H)+floor((N-ld(1))/2),12)"
    strip = f"if(between({band},2,3),.76,if(eq({band},8),-1,0))"
    chroma = {"lum": 0, "cb": .017, "cr": -.021}[sample]
    falloff = "(1-.72*clip((Y/H-.43)/.5,0,1))"
    x = f"clip(X+W*ld(0)*{falloff}*(.054*({strip})+({chroma})),0,W-1)"
    return f"{sample}({x},Y)"


def _exposure_pulse(sample):
    if sample == "lum":
        # Keep the toe at black and roll the lift off into reference white.
        return ("st(3,lum(X,Y));st(4,clip((ld(3)-16)/219,0,1));"
                "st(5,2.75*ld(0)*pow(ld(4),1.55));ld(3)+max(0,235-ld(3))*ld(5)/(1+ld(5))")
    return f"128+({sample}(X,Y)-128)*(1-.15*ld(0))"


def _hue_cycle(sample):
    if sample == "lum":
        return "lum(X,Y)"
    u, v = "(cb(X,Y)-128)", "(cr(X,Y)-128)"
    cosine, sine = "cos(-2*PI*ld(2))", "sin(-2*PI*ld(2))"
    changed = f"{u}*{cosine}-{v}*{sine}" if sample == "cb" else f"{v}*{cosine}+{u}*{sine}"
    original = u if sample == "cb" else v
    return f"clip(128+(1-ld(0))*{original}+ld(0)*({changed}),16,240)"


def _light_sweep(sample):
    # A soft diagonal glint sweeps the highlights while leaving black and
    # shadow detail intact. Chroma retains the source's color treatment.
    if sample != "lum":
        return f"{sample}(X,Y)"
    distance = "X/W+.19*(Y/H-.5)-(-.19+1.38*ld(2))"
    band = f"ld(0)*exp(-pow(({distance})/.145,2))"
    return (f"st(3,lum(X,Y));st(4,pow(clip((ld(3)-36)/199,0,1),.62));"
            f"ld(3)+max(0,235-ld(3))*ld(4)*({band})")


EXPRESSIONS = {"radial-pulse": _radial_pulse, "rgb-pulse": _rgb_pulse,
               "exposure-pulse": _exposure_pulse, "hue-cycle": _hue_cycle, "light-sweep": _light_sweep,
               "film-burn": film_burn, "edge-glow": luminous_edges, "signal-lock": signal_lock, "spectral-scan": spectral_scan}


def _envelope(kind, frames):
    if frames == 1 or kind == "hue-cycle":
        return "1"
    if kind in SYMMETRIC_PULSES:
        return "pow(sin(PI*ld(2)),1.65)"
    peak, release = PULSE_SHAPE[kind]
    return f"if(lt(ld(2),{peak}),pow(ld(2)/{peak},.55),pow((1-ld(2))/{1-peak},{release}))"


def peak_frame_offset(kind, frames):
    """Return the first sample at the maximum envelope, if one is defined."""
    if kind in ("hue-cycle", "ghost-trail"):
        return None
    if kind in SYMMETRIC_PULSES:
        return (frames - 1) // 2
    peak, release = PULSE_SHAPE[kind]

    def level(index):
        phase = (index + .5) / frames
        return (phase / peak) ** .55 if phase < peak else ((1 - phase) / (1 - peak)) ** release

    return max(range(frames), key=level)


def accent_filters(accents, fps):
    filters = []
    for index, accent in enumerate(accents):
        strength = accent["strength"]
        if not strength:
            continue
        first = round(accent["start"] * fps)
        frames = round(accent["duration"] * fps)
        kind = accent["type"]
        if kind == "ghost-trail":
            # tmix returns an older frame when disabled. Gate the composite
            # instead, so the input outside the accent retains its own PTS.
            weights = " ".join(f"{weight:.7g}" for weight in (.22 * strength, .43 * strength, .78 * strength, 1))
            clean, motion, echo = (f"accent{index}_{name}" for name in ("clean", "motion", "echo"))
            filters.append(
                f"split[{clean}][{motion}];[{motion}]tmix=frames=4:weights='{weights}'[{echo}];"
                f"[{clean}][{echo}]blend=all_expr=B:enable='between(n,{first},{first + frames - 1})'"
            )
            continue
        # Anchor a complete hue turn to the original first and last frame.
        # Very short accents sample each frame's center, so a one-frame hit is visible.
        closed = kind == "hue-cycle" and frames >= 3
        phase = f"(N-{first})/{frames-1}" if closed else f"(N-{first}+.5)/{frames}"
        state = f"st(1,{first});st(2,{phase});st(0,{strength}*{_envelope(kind, frames)});"
        if kind in POSITIONED_PULSES:
            geometry = [accent["x"], accent["y"]]
            if TIMED_EFFECTS[kind].get("directional"):
                geometry.append(accent["angle"])
            expressions = {sample: POSITIONED_PULSES[kind](sample, *geometry) for sample in PLANES}
        else:
            expressions = {sample: EXPRESSIONS[kind](sample) for sample in PLANES}
        planes = ":".join(f"{sample}='{state}{expression}'" for sample, expression in expressions.items())
        filters.append(f"geq={planes}:enable='between(n,{first + int(closed)},{first + frames - 1 - int(closed)})'")
    return filters
