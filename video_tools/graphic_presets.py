"""Editable picture layers for common music-video accents."""

from pathlib import Path

from .model import number


GRAPHIC_PRESETS = {
    "letterbox-open": "Letterbox opening",
    "scan-line": "Exposure scan line",
    "amber-flare": "Amber flare",
    "starburst": "Starburst",
    "white-tick": "White exposure frame",
    "prismatic-ring": "Prismatic ring",
}

ART = Path(__file__).resolve().parent / "assets" / "rhythm"


def _layer(asset, name, start, end, **overrides):
    return {"path": str(ART / asset), "name": name, "start": start, "end": end,
            "width": 1, "x": .5, "y": .5, **overrides}


def stock_graphic(preset, *, at=None, duration, fps=30):
    """Expand a preset into normal, portable overlay specs on the output clock."""
    if not isinstance(preset, str) or preset not in GRAPHIC_PRESETS:
        raise ValueError("Choose a stock graphic effect")
    fps = number(fps, "frames per second", 1, 60)
    duration = number(duration, "timeline duration", 1 / fps - 1e-6, 128 * 86400)
    total = round(duration * fps)
    default = min(1.5 if preset == "letterbox-open" else 1, duration / 3)
    at = min(duration, number(default if at is None else at, "graphic time", 0, duration + 1e-6))
    from . import rust_core
    result = rust_core.call("graphic", root=str(ART.parents[2]), preset=preset, at=at, duration=duration, fps=fps)
    if not rust_core.legacy_needed(result):
        return result
    at_frame = min(total - 1, round(at * fps))

    def length(reference_frames):
        return max(1, round(reference_frames * fps / 24))

    def stop(frame):
        return min(duration, frame / fps)

    if preset == "letterbox-open":
        opening = min(length(13), total - at_frame)
        end = stop(at_frame + opening)
        return [_layer("letterbox-120.png", f"Letterbox {side} bar", 0, end, y=y,
                       exit={"type": side, "duration": opening / fps, "ease": "ease-in"})
                for side, y in (("top", 0), ("bottom", 1))]

    if preset == "scan-line":
        start, end = at_frame / fps, stop(at_frame + length(11))
        span = end - start
        edge = 0 if total - at_frame == 1 else min(length(2) / fps, span / 2)
        rows = (434, 434, 527, 453, 490, 564, 379, 360, 434, 397, 398)
        # The graphic is 30 px tall in its 720 px reference view. Position
        # its center on the measured visible scan row at each timing step.
        points = [{"time": max(0, span * step / 11 - 1e-6),
                   "y": (row - 15) / 690, "ease": "hold"} for step, row in enumerate(rows)]
        return [_layer("amber-ignition.png", "Warm exposure veil", start, end, opacity=.26, fade_in=edge, fade_out=edge),
                _layer("exposure-strip.png", "Moving exposure scan line", start, end, y=points[0]["y"], opacity=.73,
                       fade_in=edge, fade_out=edge, keyframes=points)]

    if preset == "white-tick":
        return [_layer("white-frame.png", GRAPHIC_PRESETS[preset], at_frame / fps, stop(at_frame + 1), fit="cover")]

    if preset == "prismatic-ring":
        return [_layer("prismatic-ring.mov", GRAPHIC_PRESETS[preset], at_frame / fps,
                       stop(at_frame + length(11)), opacity=.76)]

    amber = preset == "amber-flare"
    first = max(0, at_frame - length(1))
    start = first / fps
    end = stop(at_frame + length(9 if amber else 6))
    rise = (at_frame - first) / fps
    tail = end - at_frame / fps
    hold = min(max(0, tail - 1 / fps), 1 / fps) if amber else 0
    return [_layer("amber-ignition.png" if amber else "crossfire-rays.png", GRAPHIC_PRESETS[preset],
                   start, end, opacity=.85 if amber else .91, fade_in=rise, fade_out=tail - hold)]
