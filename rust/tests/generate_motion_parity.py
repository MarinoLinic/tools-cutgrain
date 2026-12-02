"""Freeze reference motion recipe expansion before removing the Python runtime."""

import copy
import json
import os
from pathlib import Path
import sys

os.environ["VT_RUST_CORE_DISABLE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from video_tools.recipes import RECIPES, apply_recipe

cases = []


def record(name, collection, options=None, duration=3):
    item = {"duration": duration, "id": "preserved", "effects": {"preset": "warm"},
            "keyframes": [{"time": 0, "zoom": 1.1}], "extra": {"items": [1, 2]}}
    before = copy.deepcopy(item)
    row = {"name": name, "collection": collection, "options": options, "item": item}
    try:
        row["result"] = apply_recipe(item, collection, name, options)
        row["valid"] = True
    except (ValueError, KeyError, TypeError) as error:
        row.update(valid=False, error=str(error))
    assert item == before
    cases.append(row)


for name, spec in RECIPES.items():
    for collection in spec["targets"]:
        record(name, collection)
        record(name, collection, {"zoom": "1.8"} if "zoom" in spec else {"duration": ".37"})
    record(name, "wrong")
    record(name, spec["targets"][0], {"unexpected": 1})
for name in ("beat-punch-in", "beat-punch-out"):
    for length in (.001, .01, .1, .2, 1, 100):
        record(name, "clips", {"attack": .25, "release": .5, "x": .3, "y": .7}, length)
    record(name, "clips", {"zoom": 8, "attack": 2, "release": 2})
    record(name, "clips", {"attack": True})
for fps in (1, 24, 29.97, 30, 60):
    for length in (.001, 1 / fps, 1.5 / fps, 2.5 / fps, 4 / fps, .5, 3):
        record("zoom-into-cut", "clips", {"fps": fps, "duration": .1, "x": .125, "y": .875}, length)
for options in (True, [], {"duration": 0}, {"zoom": 9}, {"fps": 0}, {"x": -1}):
    record("zoom-into-cut", "clips", options)
record("camera-zoom-in", "clips", {}, "3.25")
record("camera-zoom-in", "clips", {"zoom": "1.2_5"})
record("camera-zoom-in", "clips", {"zoom": "\u0661.\u0662\u0665"})
record("camera-zoom-in", "clips", {"zoom": "1._25"})
record("missing", "clips")
target = Path(__file__).with_name("fixtures") / "motion-parity.json"
target.write_text(json.dumps({"catalog": RECIPES, "cases": cases}, indent=2) + "\n", encoding="utf-8", newline="\n")
print(f"Wrote {len(RECIPES)} recipe specs and {len(cases)} expansion/validation cases.")
