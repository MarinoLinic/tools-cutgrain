"""Freeze custom push and Impulse Note xfade expressions from the reference core."""

import json
import os
from pathlib import Path
import sys

os.environ["VT_RUST_CORE_DISABLE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from video_tools.animation import EASINGS, impulse_transition_expression, push_expression

fixture = {
    "push": [{"kind":kind,"ease":ease,"expression":push_expression(kind,ease)}
             for kind in ("pushleft","pushright","pushup","pushdown") for ease in EASINGS[:-1]],
    "impulse": [{"kind":kind,"expression":impulse_transition_expression(kind)}
                for kind in ("impulse-light-leak","impulse-wrapped-zoom")],
}
Path(__file__).with_name("fixtures").joinpath("xfade-parity.json").write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8", newline="\n")
print(f"Wrote {len(fixture['push'])} push and {len(fixture['impulse'])} Impulse Note expressions.")
