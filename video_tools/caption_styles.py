"""Reusable preset values for editable, timed narration captions."""

from pathlib import Path
import os


FACES = {
    "story-serif": ("constanb.ttf", "Constantia", True),
    "reading-serif": ("cambriab.ttf", "Cambria", True),
    "caption-sans": ("segoeuib.ttf", "Segoe UI", True),
    "pixel-mono": ("consolab.ttf", "Consolas", True),
}

CAPTION_STYLES = {
    "storybook": {"font_face": "story-serif", "size_ratio": .069, "color": "#fff4dc",
                  "stroke_color": "#282013", "stroke_ratio": .062, "y": .848, "width": .80},
    "storybook-reading": {"font_face": "reading-serif", "size_ratio": 44 / 540, "color": "#fff4e3",
                          "stroke_color": "#2b2118", "stroke_ratio": .070, "y": .845, "width": .82},
    "short-bold": {"font_face": "caption-sans", "size_ratio": .067, "color": "#fffdf5",
                   "stroke_color": "#202223", "stroke_ratio": .075, "y": .848, "width": .80},
    "pixel": {"font_face": "pixel-mono", "size_ratio": .064, "color": "#fff2cb",
              "stroke_color": "#282439", "stroke_ratio": .072, "y": .848, "width": .82},
}


def face_path(face):
    if face not in FACES:
        return None
    path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / FACES[face][0]
    return str(path) if path.is_file() else None


def caption_defaults(name, canvas_width, duration):
    """Produce per-cue defaults so editable overrides stay authoritative."""
    from . import rust_core
    result = rust_core.call("caption_defaults", style=name, width=canvas_width, duration=duration)
    if not rust_core.legacy_needed(result):
        return result
    if name not in CAPTION_STYLES:
        raise ValueError(f"Unknown caption style {name!r}")
    style = CAPTION_STYLES[name]
    defaults = {key: value for key, value in style.items() if key != "size_ratio"}
    defaults["size"] = max(8, round(canvas_width * style["size_ratio"]))
    defaults["fade_in"] = min(.088, duration * .23)
    defaults["balance_lines"] = True
    defaults["entrance"] = {"type": "bottom", "duration": min(.135, duration * .32),
                              "ease": "smooth", "travel": .012}
    return defaults
