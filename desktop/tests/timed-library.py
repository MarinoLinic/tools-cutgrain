"""Render and decode every timed effect in both clip and movie scope."""
import argparse
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def call(args):
    return subprocess.run(
        args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=180,
    ).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", type=Path)
    parser.add_argument("scratch", type=Path)
    args = parser.parse_args()
    args.scratch.mkdir(parents=True, exist_ok=False)
    os.environ["VT_WORK_DIR"] = str(args.scratch.resolve() / "ffmpeg")
    sys.path.insert(0, str(args.engine.resolve()))
    import numpy as np
    from PIL import Image, ImageDraw
    from video_tools import engine
    from video_tools.timed_effects import TIMED_EFFECTS

    width, height, fps = 160, 90, 30
    window = 36
    length = window * len(TIMED_EFFECTS)
    source = args.scratch.resolve() / "Moving bars.mp4"
    call(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i",
          f"testsrc2=s={width}x{height}:r={fps}:d={length / fps}",
          "-f", "lavfi", "-i", f"sine=frequency=550:sample_rate=48000:duration={length / fps}",
          "-c:v", "libx264", "-pix_fmt", "yuv420p", "-threads", "1",
          "-c:a", "aac", "-shortest", "-n", str(source)])
    base = {"version":1,"canvas":{"width":width,"height":height,"fps":fps},"clips":[
        {"path":str(source),"start":i * window / fps,"duration":window / fps,
         "transition":{"type":"cut"}} for i in range(len(TIMED_EFFECTS))
    ]}
    def render(project, label):
        output = args.scratch.resolve() / f"{label}.mp4"
        engine.render(project, output, quality=15)
        pixels = call(["ffmpeg", "-v", "error", "-nostdin", "-threads", "1", "-i", str(output),
                       "-map", "0:v:0", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"])
        assert len(pixels) == length * height * width * 3, (label, len(pixels))
        sound = call(["ffmpeg", "-v", "error", "-nostdin", "-threads", "1", "-i", str(output),
                      "-map", "0:a:0", "-f", "s16le", "pipe:1"])
        # Compare actual decoded PCM, including window boundaries.
        import hashlib
        return np.frombuffer(pixels, dtype=np.uint8).reshape((length, height, width, 3)), hashlib.sha256(sound).hexdigest()

    started = time.monotonic()
    prior, sound = render(base, "original")
    reports = {}
    snapshots = {}
    for location in ("clip", "movie"):
        project = copy.deepcopy(base)
        movie = []
        windows = []
        for i, (name, spec) in enumerate(TIMED_EFFECTS.items()):
            start = 6
            count = round(spec["duration"] * fps)
            accent = {"type":name, "start":start / fps, "strength":spec["strength"]}
            if spec.get("positioned"):
                accent.update(x=.52, y=.44)
            if spec.get("directional"):
                accent["angle"] = 33
            if location == "clip":
                project["clips"][i]["effects"] = {"accents":[accent]}
            else:
                movie.append({**accent, "start":(window * i + start) / fps})
            windows.append((name, window * i, start, count))
        if movie:
            project["effects"] = {"accents":movie}
        actual, final_sound = render(project, location)
        assert final_sound == sound, f"{location} effects changed audio packets"
        effects = {}
        for name, offset, first, count in windows:
            start = offset + first
            end = start + count
            def measured(a, b):
                return np.abs(a.astype(np.int16) - b.astype(np.int16)).mean(axis=(1, 2, 3))
            delta = measured(actual[start:end], prior[start:end])
            before = max(measured(actual[offset:offset + 2], prior[offset:offset + 2]))
            peak = int(delta.argmax())
            changed = float(delta[peak])
            effects[name] = {"peak_frame":start + peak, "mean_rgb_delta":round(changed, 4),
                             "mean_rgb_before":round(float(before), 4)}
            if location == "clip":
                snapshots[name] = (prior[start + peak], actual[start + peak])
        reports[location] = effects
    receipt = {"count":len(TIMED_EFFECTS), "size":[width, height], "fps":fps,
               "output_frames":length, "decoded_audio_same":True, "effects":reports,
               "verification_seconds":round(time.monotonic() - started, 2)}
    (args.scratch / "timed-library.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    # Keep one small contact sheet of actual decoded control and effect frames.
    column = 2 * width + 24
    row = height + 34
    picture = Image.new("RGB", (4 * column, 4 * row), "#222629")
    draw = ImageDraw.Draw(picture)
    for i, (name, (before, after)) in enumerate(snapshots.items()):
        x, y = (i % 4) * column + 9, (i // 4) * row + 9
        draw.text((x, y), TIMED_EFFECTS[name]["label"], fill="#f3eee7")
        picture.paste(Image.fromarray(before), (x, y + 20))
        picture.paste(Image.fromarray(after), (x + width + 5, y + 20))
    picture.save(args.scratch / "timed-effects-comparison.png")
    weak = {location:{name: values for name, values in entries.items() if values["mean_rgb_delta"] < .4}
            for location, entries in reports.items()}
    print(json.dumps({"count": len(TIMED_EFFECTS), "scopes": list(reports), "weak": weak,
                      "verification_seconds": receipt["verification_seconds"]}))
    if any(weak.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
