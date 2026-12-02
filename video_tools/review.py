"""Composed frame/range review using the same project renderer and timeline."""
from pathlib import Path
from . import engine
from .model import validate, number, duration


def review_project(raw, target, base=None, *, start=None, end=None, marker=None, width=640, still=False,
                   overwrite=False, dry_run=False, runner=None):
    project = validate(raw, base)
    selected_marker = None
    if marker is not None:
        if still or start is not None or end is not None:
            raise ValueError("Choose a timeline marker or an explicit preview range")
        if type(marker) is not int or not 1 <= marker <= len(project["markers"]):
            raise ValueError("Choose a marker index from the inspected timeline")
        selected_marker = project["markers"][marker-1]
        at = selected_marker["time"]
        start, end = max(0, at-1.5), min(duration(project), at+3.5)
    if start is None:
        start = 0
    width = number(width, "review width", 64, 3840)
    if not width.is_integer() or int(width) % 2:
        raise ValueError("Review width must be an even integer")
    suffix = Path(target).suffix.lower()
    if suffix != (".png" if still else ".mp4"):
        raise ValueError("Use .png for a frame or .mp4 for a range preview")
    original_width = project["canvas"]["width"]
    # The small default avoids accidental full-resolution intermediates. Do not
    # upscale a small source canvas merely because the default is 640 pixels.
    scale = max(min(int(width) / original_width, 1), 64 / project["canvas"]["height"])
    actual_width = max(64, round(original_width * scale / 2) * 2)
    height = max(64, round(project["canvas"]["height"] * scale / 2) * 2)
    project["canvas"].update(width=actual_width, height=height)
    for text in project["texts"]:
        text["size"] = max(8, text["size"] * scale)
    result = engine.render(project, target, overwrite=overwrite, runner=runner, quality=26,
                           dry_run=dry_run, review_start=start, review_end=end, still=still)
    result["review"] = {"kind": "frame" if still else "range", "width": actual_width, "height": height,
                        "processing": "Timeline prefix through the requested end, including transition handles"}
    if selected_marker is not None:
        result["review"]["marker"] = {"index": marker, **selected_marker}
    return result
