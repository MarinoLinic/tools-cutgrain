"""Differential checks for the native CLI and shared desktop Rust core."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import shutil
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[2]


def compare(baseline, candidate, label):
    if isinstance(baseline, dict) and isinstance(candidate, dict):
        assert baseline.keys() == candidate.keys(), (label, set(baseline) ^ set(candidate))
        for key in baseline:
            compare(baseline[key], candidate[key], f"{label}.{key}")
    elif isinstance(baseline, list) and isinstance(candidate, list):
        assert len(baseline) == len(candidate), label
        for index, (old, new) in enumerate(zip(baseline, candidate)):
            compare(old, new, f"{label}[{index}]")
    elif isinstance(baseline, float) and not isinstance(candidate, bool) and isinstance(candidate, (int, float)):
        assert math.isclose(baseline, candidate, rel_tol=1e-12, abs_tol=1e-12), (label, baseline, candidate)
    else:
        assert baseline == candidate, (label, baseline, candidate)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scratch", type=Path)
    parser.add_argument("--python", type=Path, default=sys.executable)
    parser.add_argument("--rust", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=13)
    args = parser.parse_args()
    scratch = args.scratch.resolve()
    scratch.mkdir(parents=True, exist_ok=False)
    ffmpeg = os.environ.get("VT_FFMPEG", "ffmpeg")
    work = {**os.environ, "VT_WORK_DIR": str(scratch / "work"), "VT_COMPAT_ROOT": str(ROOT)}
    legacy = {**work, "VT_RUST_CORE_DISABLE": "1"}
    native = {**work, "VT_RUST_CORE_DISABLE": "0", "VT_RUST_CORE_LIBRARY":
              str(args.rust.resolve().parent / "vt_core.dll")}
    python = [str(Path(args.python).resolve()), "-B", "-X", "utf8", str(ROOT / "vt.py")]
    rust = [str(args.rust.resolve())]
    hwnd = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    def cli(mode, command, *values, expected=0):
        executable, env = {"python": (python, legacy), "rust": (rust, native),
                           "desktop_core": (python, native)}[mode]
        began = time.perf_counter_ns()
        process = subprocess.run([*executable, command, *map(str, values), "--print-json"],
                                 cwd=scratch, env=env, capture_output=True, timeout=60, encoding="utf-8",
                                 creationflags=hwnd)
        elapsed = (time.perf_counter_ns() - began) / 1e6
        assert process.returncode == expected, (mode, command, process.returncode, process.stderr, process.stdout)
        value = json.loads(process.stdout)
        assert value["exit_code"] == expected and value["cancelled"] is False
        return value["results"], elapsed

    def media(*values):
        return subprocess.check_output([ffmpeg, "-nostdin", "-v", "error", *map(str, values)],
                                       timeout=45, creationflags=hwnd)

    def hash_output(path):
        result = []
        for options in (("-map", "0:v:0", "-pix_fmt", "yuv420p", "-f", "rawvideo"),
                        ("-map", "0:a:0", "-f", "s16le")):
            content = media("-i", path, *options, "-")
            assert content, options
            result.append(hashlib.sha256(content).hexdigest())
        return result

    source = scratch / "Caf\u00e9 #1.mp4"
    media("-f", "lavfi", "-i", "testsrc2=s=192x108:r=30:d=3",
          "-f", "lavfi", "-i", "sine=frequency=550:sample_rate=48000:duration=3",
          "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p",
          "-c:a", "aac", "-shortest", "-n", source)
    project = scratch / "Timeline \u017e.json"
    project.write_text(json.dumps({
        "version": 1, "canvas": {"width": 192, "height": 108, "fps": 30},
        "clips": [
            {"key": "original", "path": source.name, "start": .1, "duration": 1,
             "speed": 1.23, "transition": {"type": "rgb-tear", "duration": .2},
             "effects": {"accents": [{"type": "shutter-smear", "start": .1,
                                      "duration": .2, "strength": .7, "angle": 35}]}},
            {"path": source.name, "start": .4, "duration": 1, "speed": .83}],
        "markers": [{"time": .5, "label": "Accent"}],
        "custom_metadata": {"kept": True},
    }, ensure_ascii=False), encoding="utf-8-sig")
    initial_bytes = project.read_bytes()

    comparisons = [("effects", ()), ("transitions", ()), ("presets", ()),
                   ("graphic", ("scan-line", "--at", "1.65", "--duration", "1.8")),
                   ("validate", (project,)), ("inspect", (project, "--at", ".9")),
                   ("probe", (source,))]
    checked = []
    for command, values in comparisons:
        original, _ = cli("python", command, *values)
        converted, _ = cli("rust", command, *values)
        compare(original, converted, command)
        checked.append(command)

    for mode in ("python", "rust"):
        folder = scratch / mode
        folder.mkdir()
        cli(mode, "convert", source, "--speed", "1.23", "--start", ".2", "--end", "1.6",
            "--effect", "screen-print", "--hue-speed", "-37", "--output", folder / "convert.mp4")
        cli(mode, "thumbnail", source, "--at", ".45", "--output", folder / "frame.png")
        cli(mode, "audio", source, "--start", ".2", "--end", "1.6", "--output", folder / "track.wav")
    compare(hash_output(scratch / "python/convert.mp4"), hash_output(scratch / "rust/convert.mp4"), "conversion output")
    baseline_still, candidate_still = [media("-i", scratch / mode / "frame.png", "-f", "rawvideo", "-")
                                       for mode in ("python", "rust")]
    assert baseline_still == candidate_still
    compare(hashlib.sha256((scratch / "python/track.wav").read_bytes()).hexdigest(),
            hashlib.sha256((scratch / "rust/track.wav").read_bytes()).hexdigest(), "audio output")
    checked.extend(("converted pixels and PCM", "thumbnail pixels", "audio output"))

    rendered = {}
    for mode in ("python", "desktop_core"):
        target = scratch / f"render-{mode}.mp4"
        cli(mode, "render", project, "--output", target)
        rendered[mode] = hash_output(target)
    compare(rendered["python"], rendered["desktop_core"], "project render through desktop core adapter")
    checked.append("composed velocity project decoded pixels and PCM")

    project_report = cli("rust", "inspect", project)[0][0]
    plan = scratch / "Guarded plan.json"
    plan.write_text(json.dumps({"expected_sha256": project_report["manifest_sha256"],
        "operations": [{"op": "set_timing", "target": {"collection": "clips", "index": 1},
                        "values": {"speed": 1.31}},
                       {"op": "apply_preset", "target": {"collection": "clips", "index": 2},
                        "preset": "impulse-scale-125"}]}), encoding="utf-8")
    outputs = {}
    for mode in ("python", "rust"):
        out = scratch / mode / "revised.json"
        process = cli(mode, "apply", project, plan, "--output", out, "--dry-run")[0][0]
        assert not out.exists()
        process["project"]["_revision"].pop("id")
        process["revision"].pop("id")
        process.pop("files")
        outputs[mode] = process
    compare(outputs["python"], outputs["rust"], "guarded timing preview")
    assert project.read_bytes() == initial_bytes
    checked.append("guarded timing preview and protected original")

    first = scratch / "collision.mp4"
    protected = scratch / "collision-converted.mp4"
    shutil.copyfile(source, first)
    shutil.copyfile(source, protected)
    before = protected.read_bytes()
    for mode in ("python", "rust"):
        failure, _ = cli(mode, "convert", first, protected, "--overwrite", expected=1)
        assert "must not overwrite an input file" in failure[0]["error"], failure
        assert protected.read_bytes() == before
        assert not (scratch / "collision-converted-converted.mp4").exists()
    checked.append("batch overwrite rejection before touching any input")

    if args.iterations < 1:
        return
    timings = {}
    for command, values in [("effects", ()), ("validate", (project,)), ("inspect", (project, "--at", "0.9"))]:
        samples = {mode: [] for mode in ("python", "rust")}
        for index in range(args.iterations):
            order = ("python", "rust") if index % 2 == 0 else ("rust", "python")
            for mode in order:
                samples[mode].append(round(cli(mode, command, *values)[1], 3))
        timings[command] = {
            mode: {"median_ms": round(statistics.median(numbers), 3),
                   "range_ms": [min(numbers), max(numbers)], "samples_ms": numbers}
            for mode, numbers in samples.items()
        }
    receipt = {"checks": checked, "alternating_process_launches_per_command": args.iterations,
               "timings": timings, "contains_private_inputs": False}
    (scratch / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({**receipt, "timings": {command: {name: mode["median_ms"] for name, mode in modes.items()}
                                             for command, modes in timings.items()}}, indent=2))


if __name__ == "__main__":
    main()
