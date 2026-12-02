"""Small named motion recipes that expand into the shared numeric schema."""
import copy
from .model import number


RECIPES = {
    "label-enter-left": {"targets": ["texts", "overlays"], "anchor": "in", "duration": .2},
    "label-exit-right": {"targets": ["texts", "overlays"], "anchor": "out", "duration": 8 / 30},
    "picture-slide-left": {"targets": ["overlays"], "anchor": "in-and-out", "duration": .48},
    "camera-zoom-in": {"targets": ["clips"], "anchor": "stretch", "zoom": 1.25},
    "zoom-into-cut": {"targets": ["clips"], "anchor": "out", "zoom": 1.18, "duration": .20},
    "beat-punch-in": {"targets": ["clips"], "anchor": "in", "zoom": 1.20, "attack": .10, "release": .16},
    "beat-punch-out": {"targets": ["clips"], "anchor": "in", "zoom": 1.20, "attack": .10, "release": .16},
    "impulse-scale-125": {"targets": ["clips"], "anchor": "stretch", "zoom": 1.25, "ease": "linear"},
    "impulse-scale-150": {"targets": ["clips"], "anchor": "stretch", "zoom": 1.50, "ease": "linear"},
    "impulse-below-fade-appear": {
        "targets": ["texts", "overlays"], "anchor": "in", "direction": "bottom",
        "duration": 7 / 30, "travel": .0307291666666667, "fade": True,
    },
    "impulse-outro-type": {
        "targets": ["texts"], "anchor": "in", "duration": .698, "reveal_from": .14,
    },
}

# Durations from the saved Premiere preset keys. The edge direction follows the
# preset name. The shared smooth curve approximates Adobe's temporal tangents.
for direction, incoming, outgoing in (("left", .424737, .476383),
                                      ("right", .424737, .477044),
                                      ("top", .433767, .453699),
                                      ("bottom", .433767, .533096)):
    for anchor, duration in (("in", incoming), ("out", outgoing)):
        RECIPES[f"impulse-{direction}-{anchor}"] = {
            "targets": ["texts", "overlays"], "anchor": anchor,
            "duration": duration, "direction": direction,
        }


def apply_recipe(item, collection, name, options=None):
    from . import rust_core
    result = rust_core.call("apply_recipe", item=item, collection=collection, name=name, options=options)
    if not rust_core.legacy_needed(result):
        return result
    return _apply_recipe_python(item, collection, name, options)


def _apply_recipe_python(item, collection, name, options=None):
    if not isinstance(name, str) or name not in RECIPES:
        raise ValueError(f"Unknown motion recipe: {name}")
    spec = RECIPES[name]
    if collection not in spec["targets"]:
        raise ValueError(f"{name} applies to {', '.join(spec['targets'])}")
    options = {} if options is None else options
    allowed = ({"zoom", "duration", "fps", "x", "y"} if name == "zoom-into-cut"
               else {"zoom", "attack", "release", "x", "y"} if "attack" in spec
               else {"zoom"} if "zoom" in spec else {"duration"})
    if not isinstance(options, dict) or set(options) - allowed:
        raise ValueError(f"{name} accepts only {', '.join(allowed)}")
    result = copy.deepcopy(item)
    if "zoom" in spec:
        zoom = number(options.get("zoom", spec["zoom"]), "recipe zoom", 1, 8)
        result["motion"] = "none"
        if name == "zoom-into-cut":
            length = number(result["duration"], "clip duration", .001, 86400)
            fps = number(options.get("fps", 30), "output fps", 1, 60)
            last_frame = (round(length * fps) - 1) / fps
            if last_frame <= 0:
                raise ValueError("Zoom into cut needs at least two frames")
            travel = number(options.get("duration", spec["duration"]), "zoom travel", .01, 2)
            start = max(0., last_frame - max(1, round(travel * fps)) / fps)
            x = number(options.get("x", .5), "zoom horizontal center", 0, 1)
            y = number(options.get("y", .5), "zoom vertical center", 0, 1)
            result["keyframes"] = [{"time": start, "zoom": 1, "x": x, "y": y, "ease": "ease-in"},
                                   {"time": last_frame, "zoom": zoom, "x": x, "y": y}]
            if start > 0:
                result["keyframes"].insert(0, {"time": 0, "zoom": 1, "x": x, "y": y, "ease": "hold"})
            return result
        if "attack" in spec:
            length = number(result["duration"], "clip duration", .001, 86400)
            attack = min(length * .48, number(options.get("attack", spec["attack"]), "punch attack", .01, 2))
            release = min(length, attack + number(options.get("release", spec["release"]), "punch release", .01, 2))
            x = number(options.get("x", .5), "punch horizontal center", 0, 1)
            y = number(options.get("y", .5), "punch vertical center", 0, 1)
            base = 1 + (zoom - 1) * .09
            settle = 1 + (zoom - 1) * .27
            opening, hit = (base, zoom) if name == "beat-punch-in" else (zoom, base)
            result["keyframes"] = [{"time": 0, "zoom": opening, "x": x, "y": y, "ease": "ease-out"},
                                   {"time": attack, "zoom": hit, "x": x, "y": y, "ease": "smooth"},
                                   {"time": release, "zoom": settle, "x": x, "y": y}]
            return result
        result["keyframes"] = [
            {"time": 0, "zoom": 1, "x": .5, "y": .5, "ease": spec.get("ease", "smooth")},
            {"time": result["duration"], "zoom": zoom, "x": .5, "y": .5},
        ]
        return result
    seconds = number(options.get("duration", spec["duration"]), "recipe movement time", .01, 10)
    if "reveal_from" in spec:
        result["reveal"] = {"duration": seconds, "from": spec["reveal_from"]}
    elif "direction" in spec:
        key = "entrance" if spec["anchor"] == "in" else "exit"
        movement = {"type": spec["direction"], "duration": seconds, "ease": "smooth"}
        if "travel" in spec:
            movement["travel"] = spec["travel"]
        result[key] = movement
        if spec.get("fade"):
            result["fade_in"] = seconds
    elif name == "label-enter-left":
        result["entrance"] = {"type": "left", "duration": seconds, "ease": "reference-in"}
    elif name == "label-exit-right":
        result["exit"] = {"type": "right", "duration": seconds, "ease": "reference-out"}
    else:
        result["entrance"] = {"type": "right", "duration": seconds, "ease": "ease-out"}
        result["exit"] = {"type": "left", "duration": seconds, "ease": "ease-in"}
    return result
