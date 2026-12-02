"""Small, validated effect vocabulary; never accept raw FFmpeg expressions."""
from .model import number
from . import rust_core
from .stylized_effects import LOOKS, look_filter
from .timed_effects import validate_accents, accent_filters

PRESETS = {"none": "Original", "vivid": "Candy colors", "warm": "Warm glow",
           "cool": "Cool blue", "mono": "Black & white", "sepia": "Sepia",
           "retro": "Retro film", "vhs": "VHS", "dream": "Soft dream",
           "haunted": "Haunted twilight", "moonlight": "Moonlight", "faded": "Faded film",
           **{key: label for key, (label, _) in LOOKS.items()}}


def validate_effects(raw, *, fps=None, length=None):
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("effects must be an object")
    if set(raw) - {"preset", "brightness", "gamma", "contrast", "saturation", "hue", "hue_speed", "grain", "vignette", "blur", "sharpen", "rgb_split", "accents"}:
        raise ValueError("Unknown effect setting")
    out = dict(raw)
    out.setdefault("preset", "none")
    if out["preset"] not in PRESETS:
        raise ValueError("Unknown effect preset")
    for key, default, low, high in (("brightness", 0, -1, 1), ("gamma", 1, .3, 3), ("contrast", 1, .1, 3),
                                    ("saturation", 1, 0, 3), ("hue", 0, -180, 180), ("hue_speed", 0, -720, 720),
                                    ("grain", 0, 0, 40), ("vignette", 0, 0, 1),
                                    ("blur", 0, 0, 10), ("sharpen", 0, 0, 2), ("rgb_split", 0, 0, 20)):
        out[key] = number(out.get(key, default), key, low, high)
    if "accents" in out:
        out["accents"] = validate_accents(out["accents"], fps, length)
    return out


def filters(raw, *, fps=None):
    result = rust_core.call("effect_filters", effects=raw, fps=fps)
    if not rust_core.legacy_needed(result):
        return result
    return _filters_python(raw, fps=fps)


def _filters_python(raw, *, fps=None):
    e = validate_effects(raw, fps=fps)
    presets = {
        "none": [], "vivid": ["eq=saturation=1.3:contrast=1.08"],
        "warm": ["colorbalance=rs=.08:bs=-.06"],
        "cool": ["colorbalance=rs=-.05:bs=.1"], "mono": ["hue=s=0"],
        "sepia": ["colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131"],
        "retro": ["eq=saturation=.8:contrast=1.06:brightness=.02", "colorbalance=rs=.06:bs=-.04", "noise=alls=5:allf=t", "vignette=angle=PI/5"],
        "vhs": ["gblur=sigma=.5", "rgbashift=rh=2:bh=-2", "noise=alls=8:allf=t"],
        "dream": ["gblur=sigma=.7", "eq=brightness=.04:saturation=.9"],
        "haunted": ["eq=brightness=-.08:contrast=1.04:saturation=1.05", "colorbalance=rs=.025:bs=.045", "noise=alls=2:allf=t", "vignette=angle=PI/8"],
        "moonlight": ["eq=brightness=-.06:saturation=.75", "colorbalance=rs=-.04:bs=.09", "vignette=angle=PI/7"],
        "faded": ["eq=brightness=.015:contrast=.85:saturation=.75", "noise=alls=3:allf=t"]}
    look = e["preset"]
    result = list(presets[look]) if look in presets else ["format=yuv420p", look_filter(look)]
    if (e["brightness"], e["contrast"], e["saturation"], e["gamma"]) != (0, 1, 1, 1):
        result.append(f"eq=brightness={e['brightness']}:contrast={e['contrast']}:saturation={e['saturation']}:gamma={e['gamma']}")
    if e["hue_speed"]:
        result.append(f"hue=h='{e['hue']}+({e['hue_speed']})*t'")
    elif e["hue"]:
        result.append(f"hue=h={e['hue']}")
    if e["grain"]:
        result.append(f"noise=alls={e['grain']}:allf=t")
    if e["vignette"]:
        result.append(f"vignette=angle={e['vignette']}*PI/4")
    if e["blur"]:
        result.append(f"gblur=sigma={e['blur']}")
    if e["sharpen"]:
        result.append(f"unsharp=5:5:{e['sharpen']}:5:5:0")
    if e["rgb_split"]:
        shift=round(e['rgb_split'])
        result.append(f"rgbashift=rh={shift}:bh={-shift}")
    result.extend(accent_filters(e.get("accents", []), fps))
    return result
