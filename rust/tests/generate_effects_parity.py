"""Freeze the existing Python effect contract for the Rust migration."""

import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
os.environ["VT_RUST_CORE_DISABLE"] = "1"
sys.path.insert(0, str(ROOT))
from video_tools.effects import PRESETS, filters, validate_effects
from video_tools.impact_transitions import IMPACT_DEFAULTS, IMPACT_TRANSITIONS, impact_expression
from video_tools.model import TRANSITIONS
from video_tools.timed_effects import TIMED_EFFECTS, peak_frame_offset


rows = []


def record(label, raw, fps=24.0, length=None):
    row = {"label": label, "raw": raw, "fps": fps, "length": length}
    try:
        row["normalized"] = validate_effects(raw, fps=fps, length=length)
        row["filters"] = filters(raw, fps=fps)
        row["valid"] = True
    except (ValueError, TypeError, KeyError) as error:
        row.update(valid=False, error=str(error))
    rows.append(row)


record("defaults", None)
for preset in PRESETS:
    record("preset-" + preset, {"preset": preset})
for name in TIMED_EFFECTS:
    for frames in (1, 3, 7):
        record(f"accent-{name}-{frames}", {"accents": [{"type": name, "start": 4 / 29.97,
              "duration": frames / 29.97}]}, 29.97, 3)
    record("zero-" + name, {"accents": [{"type": name, "start": 0, "strength": 0}]})
for angle in (-180, -135, -90, -30, 0, 30, 45, 90, 180):
    record(f"shutter-angle-{angle}", {"accents": [{"type": "shutter-smear", "start": 0,
           "x": 0.123456, "y": 0.8, "angle": angle}]}, 30)
record("adjustments", {"brightness": ".25", "gamma": 2.0, "contrast": 0.25, "saturation": 0.1,
       "hue": -150.5, "hue_speed": 3.25, "grain": 4.5, "vignette": 0.78, "blur": 2.1,
       "sharpen": .8, "rgb_split": 2.5})
record("small-decimal", {"brightness": 1e-8, "blur": .0001})
record("numeric-string-separators", {"grain": "1_0", "brightness": "0.2_5"})
record("numeric-string-unicode", {"grain": "\u0661\u0660", "brightness": "\uff10.\uff12\uff15"})
record("invalid-numeric-separators", {"grain": "1__0"})
record("tiny-echo", {"accents": [{"type": "ghost-trail", "start": 0, "strength": 1e-12}]})
record("frame-ties-even", {"rgb_split": 3.5, "accents": [{"type":"exposure-pulse", "start": 2.5 / 24,
       "duration": 2.5 / 24}]}, 24)
record("many-accents", {"accents": [{"type":name,"start":index / 24,"duration":1 / 24}
       for index,name in enumerate(TIMED_EFFECTS)]}, 24, 2)
for index, raw in enumerate((True, [], {"unexpected": 1}, {"brightness": True}, {"gamma": None},
    {"contrast": ".09"}, {"preset": []}, {"preset": "missing"}, {"accents": []},
    {"accents": [{"type":"rgb-pulse", "start":0,"x":.5}]},
    {"accents": [{"type":"locator-pulse", "start":0,"angle":0}]},
    {"accents": [{"type":"shutter-smear", "start":0,"angle":181}]},
    {"accents": [{"type":"exposure-pulse", "start":0}] * 33})):
    record("validation-" + str(index), raw)
record("outside-length", {"accents": [{"type":"exposure-pulse", "start":1,"duration":.2}]}, 24, 1)

payload = {"filters": rows,
    "impacts": [{"kind":kind,"frames":frames,"expression":impact_expression(kind,frames)}
                for kind in IMPACT_TRANSITIONS for frames in (1,3,8,16)],
    "peaks": [{"kind":kind,"frames":frames,"peak":peak_frame_offset(kind,frames)}
              for kind in TIMED_EFFECTS for frames in (1,2,3,7,8,13,24)],
    "catalogs": {"presets":PRESETS,"timed":TIMED_EFFECTS,"impacts":IMPACT_TRANSITIONS,
                 "impact_defaults":IMPACT_DEFAULTS,"transitions":TRANSITIONS}}
target = Path(__file__).with_name("fixtures") / "effects-parity.json"
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
print(f"Wrote {len(rows)} normalization/filter cases, {len(payload['impacts'])} transitions, and {len(payload['peaks'])} peak cases.")
