"""Read and validate offline geographic animation recipes."""

import json
from pathlib import Path

from PIL import ImageColor

from .model import number


def entries(raw, label, maximum, minimum=0):
    if not isinstance(raw, list) or not minimum <= len(raw) <= maximum:
        raise ValueError(f"{label} needs {minimum}–{maximum} items")
    return raw


def objects(raw, label, maximum, minimum=0):
    items = entries(raw, label, maximum, minimum)
    if any(not isinstance(item, dict) for item in items):
        raise ValueError(f"{label} must contain JSON objects")
    return items


def words(raw, label, maximum, optional=False):
    if not isinstance(raw, str) or len(raw) > maximum or (not optional and not raw.strip()):
        raise ValueError(f"{label} needs text up to {maximum} characters")
    return raw


def color(raw):
    if not isinstance(raw, str) or len(raw) != 7 or not raw.startswith("#"):
        raise ValueError("Map colors must use #RRGGBB")
    return ImageColor.getrgb(raw)


def position(raw):
    entries(raw, "Coordinates [longitude, latitude]", 2, 2)
    return (number(raw[0], "longitude", -180, 180), number(raw[1], "latitude", -90, 90))


def keyframes(raw, start, end):
    points = []
    for item in objects(raw, "Camera", 128, 1):
        at = number(item["at"], "camera time", start, end)
        if (not points and at != start) or (points and at <= points[-1][0]):
            raise ValueError("Camera times must start at the chapter and increase")
        points.append((at, *position([item["lon"], item["lat"]]),
                       number(item["distance"], "camera distance", .025, 12),
                       number(item.get("pitch", 0), "camera pitch", -65, 65),
                       number(item.get("roll", 0), "camera roll", -180, 180)))
    return points


def site(item, start, end):
    kind, align = item.get("kind", "city"), item.get("align", "right")
    if kind not in ("city", "region") or align not in ("right", "left"):
        raise ValueError("Label kind must be city or region; align must be right or left")
    return {"text": words(item["text"], "Map label", 60), "coordinates": position(item["coordinates"]),
            "kind": kind, "align": align, "at": number(item.get("at", start), "label time", start, end)}


def route(item, start, end):
    begin = number(item["start"], "route start", start, end)
    finish = number(item["end"], "route end", begin, end)
    if finish == begin:
        raise ValueError("Route end must follow its start")
    dashed = item.get("dashed", True)
    if not isinstance(dashed, bool):
        raise ValueError("Route dashed must be true or false")
    return {"coordinates": [position(p) for p in entries(item["coordinates"], "Route points", 256, 2)],
            "start": begin, "end": finish, "color": color(item.get("color", "#F7D889")), "dashed": dashed}


def load_scene(path):
    path = Path(path).expanduser().resolve()
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("A map recipe must be a JSON object")
    inputs = {path}

    def asset(value):
        if not isinstance(value, str) or not value:
            raise ValueError("Map assets need local file paths")
        file = (path.parent / value).resolve()
        if not file.is_file():
            raise ValueError(f"Map asset missing: {file}")
        inputs.add(file)
        return file

    if raw.get("version", 1) != 1:
        raise ValueError("Unsupported map recipe version")
    width = number(raw.get("width", 1280), "map width", 320, 1920)
    height = number(raw.get("height", 720), "map height", 180, 1080)
    fps = number(raw.get("fps", 24), "map FPS", 1, 60)
    if width % 2 or height % 2 or fps % 1:
        raise ValueError("Map width and height must be even, and FPS must be an integer")
    duration = number(raw["duration"], "map duration", .1, 600)
    frames = round(duration * fps)
    if not frames or abs(duration * fps - frames) > 1e-6:
        raise ValueError("Map duration must end on a frame boundary")
    base_raw = raw["base"]
    if not isinstance(base_raw, dict):
        raise ValueError("Map base must be a JSON object")
    base = {"land": asset(base_raw["land"])}
    for key in ("lakes", "terrain", "countries"):
        if key in base_raw:
            base[key] = asset(base_raw[key])
    if "detail_bounds" in base_raw:
        west, south, east, north = entries(base_raw["detail_bounds"], "Detail bounds", 4, 4)
        west, south = position([west, south])
        east, north = position([east, north])
        if east <= west or north <= south or max(east-west, north-south) > 90:
            raise ValueError("Detail bounds need a non-wrapping region up to 90 degrees wide and tall")
        base["detail_bounds"] = west, south, east, north

    layers = {}
    for layer in objects(raw.get("layers", []), "Map layers", 96):
        identifier = words(layer["id"], "Layer ID", 64)
        if identifier in layers:
            raise ValueError(f"Duplicate map layer: {identifier}")
        layers[identifier] = {"source": asset(layer["source"]), "color": color(layer["color"]),
                              "opacity": number(layer.get("opacity", .78), "layer opacity", 0, 1),
                              "feature": words(layer.get("feature", ""), "Feature selector", 100, True)}

    chapters = []
    chapter_items = objects(raw["chapters"], "Map chapters", 100, 1)
    starts = [number(chapter["at"], "chapter start", 0, duration) for chapter in chapter_items]
    if starts[0] != 0 or any(a >= b for a, b in zip(starts, starts[1:] + [duration])):
        raise ValueError("Map chapters must start at zero and increase before the end")
    for item, start, end in zip(chapter_items, starts, starts[1:] + [duration]):
        selected = entries(item.get("layers", []), "Chapter layers", 32)
        if any(not isinstance(identifier, str) or identifier not in layers for identifier in selected) or len(set(selected)) != len(selected):
            raise ValueError("Chapter layers must reference unique existing layer IDs")
        chapters.append({
            "at": start, "end": end, "layers": tuple(selected),
            "date": words(item.get("date", ""), "Chapter date", 28, True),
            "title": words(item["title"], "Chapter title", 76),
            "detail": words(item.get("detail", ""), "Chapter detail", 120, True),
            "camera": keyframes(item["camera"], start, end),
            "labels": [site(label, start, end) for label in objects(item.get("labels", []), "Labels", 64)],
            "routes": [route(line, start, end) for line in objects(item.get("routes", []), "Routes", 30)],
            "legend": [(words(value["label"], "Legend", 44), color(value["color"]))
                       for value in objects(item.get("legend", []), "Legend", 6)],
            "blend": number(item.get("blend", .65 if chapters and not item.get("frontier") else 0),
                            "Layer fade", 0, min(4, end - start)),
            "frontier": number(item.get("frontier", 0), "Frontier movement", 0, end - start),
            "layout": item.get("layout", "title" if not chapters else "chapter"),
        })
        if chapters[-1]["frontier"] and (not start or chapters[-1]["blend"]):
            raise ValueError("Frontier movement needs a previous chapter and cannot run with a layer fade")
        if chapters[-1]["layout"] not in ("title", "chapter"):
            raise ValueError("Chapter layout must be title or chapter")
    return {"path": path, "inputs": inputs, "base": base, "layers": layers, "chapters": chapters,
            "title": words(raw["title"], "Film title", 76), "subtitle": words(raw.get("subtitle", ""), "Subtitle", 80, True),
            "note": words(raw.get("note", ""), "Map note", 110, True), "frames": frames,
            "width": int(width), "height": int(height), "fps": int(fps), "duration": duration}
