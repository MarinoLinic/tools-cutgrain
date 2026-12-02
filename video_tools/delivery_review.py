"""Check a narrated export's decoded clock and measured audio alignment."""

import json
import math
import os
from pathlib import Path

import numpy as np

from . import engine


RATE = 12000


def finite(value, label, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a number")
    value = float(value)
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{label} must be between {low} and {high}")
    return value


def pcm(path, start, end, runner):
    data = runner.run(
        ["-ss", f"{start:.9f}", "-i", path, "-t", f"{end-start:.9f}",
         "-map", "0:a:0", "-vn", "-ac", 1, "-ar", RATE,
         "-c:a", "pcm_f32le", "-f", "f32le", "-"],
        "Measuring delivery audio", end-start, read_stdout=lambda stream: stream.read(),
    )
    samples = np.frombuffer(data, dtype="<f4").astype(np.float64)
    if abs(len(samples)-round((end-start)*RATE)) > 4:
        raise ValueError(f"Incomplete audio window in {Path(path).name}")
    if not np.all(np.isfinite(samples)):
        raise ValueError(f"Nonfinite audio samples in {Path(path).name}")
    return samples


def alignment(pattern, candidate, leading_samples):
    """Normalized correlation over a bounded search, preserving polarity."""
    count = len(pattern)
    if count < RATE // 5 or len(candidate) < count:
        raise ValueError("An audio window could not be decoded completely")
    pattern = pattern - pattern.mean()
    energy = float(np.dot(pattern, pattern))
    if energy < count * 1e-10:
        raise ValueError("A reference alignment window contains no usable signal")
    sums = np.concatenate(([0.0], np.cumsum(candidate)))
    squares = np.concatenate(([0.0], np.cumsum(candidate * candidate)))
    variance = squares[count:] - squares[:-count] - (sums[count:] - sums[:-count]) ** 2 / count
    divisor = np.sqrt(np.maximum(variance, 0) * energy)
    dots = np.correlate(candidate, pattern, mode="valid")
    scores = np.divide(dots, divisor, out=np.full_like(dots, -1), where=divisor > 1e-12)
    index = int(np.argmax(scores))
    return float(scores[index]), (index-leading_samples) / RATE


def review_delivery(plan_path, encoded, output=None, runner=None):
    plan_path = Path(plan_path).expanduser().resolve(strict=True)
    encoded = Path(encoded).expanduser().resolve(strict=True)
    destination = Path(output).expanduser().resolve() if output else None
    if destination and destination.exists():
        raise FileExistsError(f"Delivery report already exists: {destination}")
    plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    if plan.get("version") != 1:
        raise ValueError("Delivery review plan version must be 1")
    fps = finite(plan["fps"], "fps", 1, 120)
    frames = finite(plan["total_frames"], "total_frames", 1, fps*1200)
    if not frames.is_integer():
        raise ValueError("total_frames must be an integer")
    duration = frames / fps
    correlation_limit = finite(plan.get("min_correlation", .95), "min_correlation", 0, 1)
    offset_limit = finite(plan.get("max_offset_ms", 12), "max_offset_ms", 0, 80) / 1000
    search = finite(plan.get("search_ms", 80), "search_ms", 1, 200) / 1000
    if search <= offset_limit:
        raise ValueError("search_ms must exceed max_offset_ms")

    def source(value):
        return (plan_path.parent / value).resolve(strict=True)

    voice = source(plan["voice"])
    windows = plan.get("windows", [])
    if not isinstance(windows, list) or not 1 <= len(windows) <= 64:
        raise ValueError("Use 1 to 64 voice or listening windows")
    normalized = []
    for window in windows:
        kind = window["kind"]
        if kind not in {"voice", "listen"}:
            raise ValueError("Window kind must be voice or listen")
        start = finite(window["start"], "window start", 0, duration)
        stop = finite(window["end"], "window end", 0, duration)
        if not .2 <= stop-start <= 10:
            raise ValueError("Audio windows must last 0.2 to 10 seconds")
        reference = source(window["reference"]) if "reference" in window else voice
        reference_start = finite(window.get("reference_start", start), "reference_start", 0, 86400)
        normalized.append((window, kind, start, stop, reference, reference_start))

    runner = runner or engine.Runner()
    info = engine.probe(encoded)
    video = next((s for s in info["streams"] if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    sound = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    if not video or not sound:
        raise ValueError("Delivery needs both a playable video stream and an audio stream")

    # One byte per decoded video frame bounds memory while decoding both complete streams.
    decoded = runner.run(
        ["-xerror", "-i", encoded, "-map", "0:V:0", "-an", "-vf", "scale=1:1,format=gray",
         "-fps_mode", "passthrough", "-threads:v", 1, "-c:v", "rawvideo", "-pix_fmt", "gray",
         "-f", "rawvideo", "-", "-map", "0:a:0", "-vn", "-f", "null", os.devnull],
        "Decoding complete delivery", duration, read_stdout=lambda stream: stream.read(),
    )
    findings = []
    if len(decoded) != int(frames):
        findings.append(f"Expected {int(frames)} decoded frames, found {len(decoded)}")
    rate = video.get("avg_frame_rate", "0/1")
    numerator, denominator = map(float, rate.split("/"))
    actual_rate = numerator/denominator if denominator else 0
    if not math.isclose(actual_rate, fps, rel_tol=1e-5, abs_tol=1e-6):
        findings.append(f"Expected {fps:g} fps, found {actual_rate:g}")
    for name in ("width", "height"):
        if name in plan and video[name] != plan[name]:
            findings.append(f"Expected {name} {plan[name]}, found {video[name]}")
    audio_duration = sound.get("duration")
    if audio_duration not in (None, "N/A") and abs(float(audio_duration)-duration) > 1/fps:
        findings.append("Audio duration differs from the intended frame clock")
    measured = []
    for window, kind, start, stop, reference, reference_start in normalized:
        row = {"label": window.get("label", kind), "kind": kind, "start": start, "end": stop,
               "findings": []}
        if kind == "listen":
            dry = pcm(voice, start, stop, runner)
            mixed = pcm(encoded, start, stop, runner)
            if not len(dry) or not len(mixed):
                raise ValueError("A listening window could not be decoded")
            row["voice_rms"] = float(np.sqrt(np.mean(dry*dry)))
            row["encoded_rms"] = float(np.sqrt(np.mean(mixed*mixed)))
            if row["voice_rms"] > finite(window.get("voice_rms_max", .003), "voice_rms_max", 0, 1):
                row["findings"].append("Narration is present in the listening gap")
            if row["encoded_rms"] < finite(window.get("encoded_rms_min", .01), "encoded_rms_min", 0, 1):
                row["findings"].append("The listening example is below its required level")
        if kind == "voice" or "reference" in window:
            pattern = pcm(reference, reference_start, reference_start + stop-start, runner)
            candidate_start, candidate_end = max(0, start-search), min(duration, stop+search)
            candidate = pcm(encoded, candidate_start, candidate_end, runner)
            correlation, delta = alignment(pattern, candidate, round((start-candidate_start)*RATE))
            row.update(correlation=round(correlation, 6), offset_ms=round(delta*1000, 4))
            if correlation < correlation_limit:
                row["findings"].append("Encoded sound differs from the reference")
            if abs(delta) > offset_limit + .5/RATE:
                row["findings"].append("Encoded sound falls outside the alignment tolerance")
        measured.append(row)
    report = {"status": "violations" if findings or any(w["findings"] for w in measured) else "passed",
              "plan": str(plan_path), "encoded": str(encoded), "decoded_frames": len(decoded),
              "fps": actual_rate, "duration": duration, "width": video["width"], "height": video["height"],
              "findings": findings, "windows": measured,
              "limits": "Technical evidence only. Review picture continuity, anatomy, wording, and audibility separately."}
    if destination:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("x", encoding="utf-8") as file:
            json.dump(report, file, indent=2)
            file.write("\n")
        report["files"] = [str(destination)]
    return report
