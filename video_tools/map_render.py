"""Compose cartography and titles, then stream map animation to FFmpeg."""

from bisect import bisect_right
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import subprocess
import threading

from PIL import Image, ImageDraw, ImageFont

from . import engine
from .map_scene import load_scene
from .text import font_path


@lru_cache(maxsize=48)
def font(role, size):
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    names = {
        "headline": (windows / "georgia.ttf", Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf")),
        "label": (windows / "segoeuib.ttf",),
        "body": (windows / "segoeui.ttf",),
        "date": (windows / "bahnschrift.ttf",),
    }
    for candidate in names[role]:
        if candidate.is_file():
            return ImageFont.truetype(str(candidate), size)
    return ImageFont.truetype(font_path(), size)


def fit_text(draw, text, role, preferred, maximum):
    face = font(role, preferred)
    width = draw.textlength(text, font=face)
    return font(role, max(8, int(preferred * maximum / width))) if width > maximum else face


class Film:
    def __init__(self, scene, size):
        try:
            from .map_globe import Globe, World
        except ImportError as e:
            if e.name != "numpy":
                raise
            raise ValueError("Map rendering needs NumPy in the Video Tools environment; see docs/MAPS.md") from None
        self.scene = scene
        self.size = size
        self.width, self.height = size
        self.scale = min(self.width / 1280, self.height / 720)
        factor = min(1, 896 / self.width, 504 / self.height)
        self.globe = Globe(World(scene), (round(self.width * factor), round(self.height * factor)))
        self.starts = [c["at"] for c in scene["chapters"]]
        self.paths = {}
        self.ticks = {}
        for chapter in scene["chapters"]:
            self.ticks[chapter["at"]] = [self.vector(*label["coordinates"]) for label in chapter["labels"]]
            self.paths[chapter["at"]] = [self.path(route["coordinates"]) for route in chapter["routes"]]
        self.shade = self.make_shade()

    @staticmethod
    def vector(lon, lat):
        from .map_globe import point
        return point(lon, lat)

    def pixels(self, value):
        return max(1, round(value * self.scale))

    def path(self, coords):
        import numpy as np
        vertices = [self.vector(*pair) for pair in coords]
        angles = [math.acos(float(np.clip(np.dot(a, b), -1, 1))) for a, b in zip(vertices, vertices[1:])]
        total = sum(angles)
        if not total:
            return []
        result = []
        traveled = 0
        for a, b, length in zip(vertices, vertices[1:], angles):
            if length < 1e-6:
                continue
            if length > math.pi - .001:
                raise ValueError("A route across antipodes needs a waypoint")
            steps = max(2, math.ceil(length / math.radians(.2)))
            sine = math.sin(length)
            for step in range(steps):
                mix = step / steps
                sample = (a * math.sin((1 - mix) * length) + b * math.sin(mix * length)) / sine
                result.append(((traveled + mix * length) / total, sample))
            traveled += length
        return result + [(1, vertices[-1])]

    def make_shade(self):
        tile = Image.new("L", (64, 64))
        tile.putdata([round(230 * max(0, (y/63 - .62) / .38) ** 1.5 +
                            160 * max(0, 1 - y/63 / .29) ** 1.55 +
                            124 * max(0, (1 - x/63 / .63)) ** 1.2 * max(0, 1 - abs(y/63-.7)/.42))
                      for y in range(64) for x in range(64)])
        return tile.resize(self.size, Image.Resampling.BILINEAR)

    def draw_routes(self, draw, camera, chapter, t):
        for route, samples in zip(chapter["routes"], self.paths[chapter["at"]]):
            phase = min(1, (t - route["start"]) / (route["end"] - route["start"]))
            if phase <= 0:
                continue
            last = None
            tip = None
            for along, point in samples:
                if along > phase:
                    break
                p = camera.project(point)
                if p and last:
                    tip = (last, p)
                    if not route["dashed"] or int(along * 58) % 2 == 0:
                        draw.line((last, p), fill="#5D392C", width=self.pixels(5))
                        draw.line((last, p), fill=route["color"], width=self.pixels(2.5))
                elif not p:
                    tip = None
                last = p
            if tip:
                (x0, y0), (x, y) = tip
                angle = math.atan2(y - y0, x - x0)
                sides = [(x - self.pixels(11) * math.cos(angle + bend),
                          y - self.pixels(11) * math.sin(angle + bend)) for bend in (-.57, .57)]
                draw.polygon([(x, y), *sides], fill=route["color"])

    def draw_labels(self, draw, camera, chapter, t):
        occupied = []
        margin = self.pixels(32)
        for label, point in zip(chapter["labels"], self.ticks[chapter["at"]]):
            xy = camera.project(point)
            if xy is None or t < label["at"]:
                continue
            x, y = xy
            region = label["kind"] == "region"
            face = font("headline" if region else "label", self.pixels(29 if region else 18))
            anchor = "mm" if region else ("lm" if label["align"] == "right" else "rm")
            step = 0 if region else self.pixels(11) * (1 if anchor == "lm" else -1)
            text = label["text"]
            box = draw.textbbox((x + step, y), text, font=face, anchor=anchor, stroke_width=self.pixels(3))
            if (box[0] < margin or box[2] > self.width - margin or box[1] < self.height * .18
                    or box[3] > self.height * .76 or any(
                        box[0] < r and box[2] > l and box[1] < b and box[3] > u for l, u, r, b in occupied)):
                continue
            occupied.append(box)
            if not region:
                radius = self.pixels(4)
                draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill="#F6DEAE",
                             outline="#43352C", width=self.pixels(1.5))
            draw.text((x + step, y), text, font=face, fill="#FFF4D9" if region else "#FFF9E8",
                      anchor=anchor, stroke_width=self.pixels(3 if region else 2), stroke_fill="#302C25")

    def draw_titles(self, draw, chapter, index, t):
        w, h, px = self.width, self.height, self.pixels
        x = px(48)
        accent, cream, muted = "#F4CD86", "#FFF4DE", "#E1DFC9"
        tiny, small = font("body", px(16)), font("date", px(22))
        title_layout = chapter["layout"] == "title"
        left = x
        y = px(34)
        strap = self.scene["subtitle"] if title_layout or len(self.starts) == 1 else self.scene["title"]
        if strap:
            draw.text((left, y), strap.upper(), font=font("label", px(14)), fill=accent, anchor="lt")
        if chapter["date"]:
            draw.text((w - x, y), chapter["date"], font=small, fill=accent, anchor="rt")
        draw.line((x, px(65), w - x, px(65)), fill="#B2A186", width=px(1))
        title = chapter["title"]
        detail = chapter["detail"]
        if title_layout:
            title_y = h * .73
            headline = fit_text(draw, title, "headline", px(74), w - 2*x)
        else:
            title_y = h * .81
            headline = fit_text(draw, title, "headline", px(47), w - 2*x)
        draw.text((left, title_y), title, font=headline, fill=cream, anchor="ls",
                  stroke_width=px(1), stroke_fill="#161D20")
        if detail:
            detail_face = fit_text(draw, detail, "body", px(22), w - 2*x)
            draw.text((left, title_y + px(31)), detail, font=detail_face, fill=muted, anchor="ls",
                      stroke_width=px(1), stroke_fill="#161D20")
        if chapter["legend"]:
            y = h - px(51)
            legend = chapter["legend"]
            widths = [draw.textlength(text, font=tiny) + px(31) for text, _ in legend]
            legend_size = min(px(16), max(8, int(px(16) * (w - 2*x) / sum(widths))))
            legend_font = font("body", legend_size)
            cursor = w - x
            for text, tint in reversed(legend):
                draw.text((cursor, y), text, font=legend_font, fill=cream, anchor="rm", stroke_width=1,
                          stroke_fill="#151D22")
                cursor -= draw.textlength(text, font=legend_font) + px(9)
                draw.rectangle((cursor-px(9), y-px(4), cursor, y+px(4)), fill=tint)
                cursor -= px(26)
        if self.scene["note"]:
            note = fit_text(draw, self.scene["note"], "body", px(13), w - 2*x)
            draw.text((x, h-px(20)), self.scene["note"], font=note, fill="#C3C6BD", anchor="ls")
        if len(self.starts) > 1:
            # Timed chapter marks share the same clock as the rendered map.
            y = h - px(9)
            whole = self.scene["duration"]
            span = w - 2*x
            draw.line((x, y, w-x, y), fill="#6B6D64", width=px(1))
            draw.line((x, y, x + t/whole*span, y), fill=accent, width=px(2))
            for tick in self.starts:
                at = x + tick/whole*span
                half = px(3 if tick == self.starts[index] else 2)
                draw.ellipse((at-half, y-half, at+half, y+half), fill=cream if tick <= t else "#6B6D64")

    def frame(self, t):
        from .map_globe import Camera, pose
        index = bisect_right(self.starts, t + 1e-9) - 1
        chapters = self.scene["chapters"]
        chapter = chapters[index]
        previous = chapters[max(0, index-1)]["layers"]
        blend = chapter["blend"]
        mix = min(1, max(0, (t - chapter["at"]) / blend)) if blend else 1
        frontier = chapter["frontier"]
        advance = min(1, max(0, (t - chapter["at"]) / frontier)) if frontier else 1
        advance = advance * advance * (3 - 2 * advance)
        values = pose(chapter["camera"], t)
        image = self.globe.frame(values, chapter["layers"], previous, mix, advance)
        if image.size != self.size:
            image = image.resize(self.size, Image.Resampling.BILINEAR)
        camera = Camera(values, self.size)
        draw = ImageDraw.Draw(image)
        self.draw_routes(draw, camera, chapter, t)
        image.paste("#0A1319", (0, 0, self.width, self.height), mask=self.shade)
        self.draw_labels(draw, camera, chapter, t)
        self.draw_titles(draw, chapter, index, t)
        return image


def render_map(scene, target, *, at=None, start=0, end=None, width=None, audio=None, quality=21,
               overwrite=False, runner=None):
    scene = load_scene(scene)
    if audio and at is not None:
        raise ValueError("Audio is available only for video output")
    audio = Path(audio).expanduser().resolve() if audio else None
    target = engine.ensure_target(target, overwrite, scene["inputs"] | ({audio} if audio else set()))
    suffix = ".png" if at is not None else ".mp4"
    if target.suffix.lower() != suffix:
        raise ValueError(f"Map output must end in {suffix}")
    fps, frames = scene["fps"], scene["frames"]
    if at is not None and not 0 <= at < scene["duration"]:
        raise ValueError("Frame time must be within the map duration")
    if at is None:
        end = scene["duration"] if end is None else end
        if not 0 <= start < end <= scene["duration"]:
            raise ValueError("Map range must be within the map duration")
    first = math.floor(at * fps + 1e-9) if at is not None else round(start * fps)
    last = first + 1 if at is not None else min(frames, round(end * fps))
    if first >= last:
        raise ValueError("Map range needs at least one frame")
    selected_width = width or scene["width"]
    size = (selected_width // 2 * 2, max(2, round(selected_width / scene["width"] * scene["height"] / 2) * 2))
    if size[1] > 1080:
        raise ValueError("Map review height must not exceed 1080")
    if audio and not any(s["codec_type"] == "audio" for s in engine.probe(audio)["streams"]):
        raise ValueError("Map audio input needs an audio stream")
    runner = runner or engine.Runner()
    if runner.cancel.is_set():
        raise engine.Cancelled("Cancelled")
    film = Film(scene, size)
    staged = runner.work / ("map" + suffix)
    if at is not None:
        film.frame(first / fps).save(staged)
    else:
        encode_map(film, staged, fps, first, last, audio, quality, runner)
    result = engine.publish(staged, target, overwrite, (last-first)/fps if at is None else None,
                            cancel=runner.cancel)
    result.update(frames=last-first, start=first/fps, end=last/fps, work_directory=str(runner.work))
    return result


def encode_map(film, staged, fps, first, last, audio, quality, runner):
    expected = (last-first) / fps
    command = [engine.executable("ffmpeg"), "-hide_banner", "-loglevel", "error", "-nostdin",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{film.width}x{film.height}", "-r",
               str(fps), "-i", "pipe:0"]
    if audio:
        command += ["-ss", str(first/fps), "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0",
                    "-af", "apad", "-t", str(expected)]
    command += engine.encoding("mp4", quality) + [str(staged)]
    (runner.work / "map-command.json").write_text(json.dumps(command, indent=2), encoding="utf-8")
    log = runner.work / "map-encoder.log"
    done = threading.Event()
    with log.open("wb") as err:
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=err, creationflags=engine.HIDDEN)

        def watch():
            while not done.wait(.1):
                if runner.cancel.is_set():
                    engine.terminate_owned(proc)
                    return

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        try:
            for i in range(first, last):
                if runner.cancel.is_set():
                    raise engine.Cancelled("Cancelled; partial map retained")
                proc.stdin.write(film.frame(i/fps).tobytes())
                if (i-first) % max(1, fps*2) == 0 or i == last-1:
                    runner.emit("Rendering map", (i-first+1)/(last-first),
                                f"Map frame {i-first+1}/{last-first}")
            proc.stdin.close()
            if proc.wait(timeout=60) and not runner.cancel.is_set():
                raise ValueError(f"Map encoder failed: {log.read_text(encoding='utf-8', errors='replace')[-2500:]}")
        except (BrokenPipeError, OSError) as e:
            if not runner.cancel.is_set():
                raise ValueError(f"Map pipeline failed; log: {log}") from e
        finally:
            done.set()
            engine.terminate_owned(proc)
            if not proc.stdin.closed:
                proc.stdin.close()
            watcher.join(timeout=10)
    if runner.cancel.is_set():
        raise engine.Cancelled("Cancelled; partial map retained")
