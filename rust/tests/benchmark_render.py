"""Measure one render-scoped optimization on a repeated-source velocity edit."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def worker(checkout, source, output):
    sys.path.insert(0, str(checkout))
    from video_tools import engine

    original_probe = engine.probe
    source_probes = 0

    def counted(path):
        nonlocal source_probes
        if Path(path).resolve() == source:
            source_probes += 1
        return original_probe(path)

    engine.probe = counted
    recipe = {"version": 1, "canvas": {"width": 128, "height": 72, "fps": 24},
              "clips": [{"path": str(source), "start": index / 48, "duration": .25,
                         "speed": speed, "transition": {"type": "cut"}}
                        for index, speed in enumerate([.83, 1.23, 1.31] * 4)]}
    started = time.perf_counter()
    result = engine.render(recipe, output)
    return {"seconds": time.perf_counter() - started, "source_probes": source_probes,
            "duration": result["duration"]}


def ffmpeg(*args):
    return subprocess.check_output([os.environ.get("VT_FFMPEG", "ffmpeg"),
                                    "-v", "error", "-nostdin", *map(str, args)], timeout=40)


def decoded_digest(movie):
    payload = ffmpeg("-i", movie, "-map", "0:v:0", "-map", "0:a:0", "-f", "framemd5", "-")
    return hashlib.sha256(payload).hexdigest()


def measure(args):
    scratch = args.scratch.resolve()
    scratch.mkdir(parents=True, exist_ok=False)
    source = scratch / "source.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=128x72:r=24:d=2",
           "-f", "lavfi", "-i", "sine=frequency=550:sample_rate=48000:duration=2",
           "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-shortest", "-n", source)
    env = {**os.environ, "VT_RUST_CORE_DISABLE": "1", "VT_WORK_DIR": str(scratch / "work")}
    cases = {"original": args.original.resolve(), "cached": ROOT}
    records = {case: [] for case in cases}
    decoded = set()
    for trial in range(3):
        for case in (tuple(cases) if trial % 2 == 0 else tuple(reversed(cases))):
            output = scratch / f"{case}-{trial}.mp4"
            result = subprocess.run([sys.executable, "-B", __file__, "--worker", str(cases[case]), str(source), str(output)],
                                    env=env, encoding="utf-8", capture_output=True, check=True, timeout=90)
            records[case].append(json.loads(result.stdout))
            decoded.add(decoded_digest(output))
    assert len(decoded) == 1, "The cached render differs after decode"
    assert all(row["source_probes"] == 12 for row in records["original"])
    assert all(row["source_probes"] == 1 for row in records["cached"])
    receipt = {"fixture": "12 velocity segments from one 128x72 source", "decoded_equal": True,
               "measurements": records,
               "median_seconds": {case: statistics.median(row["seconds"] for row in rows)
                                  for case, rows in records.items()}}
    (scratch / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        print(json.dumps(worker(*map(Path, sys.argv[2:]))))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("original", type=Path, help="Checkout before the render optimization")
        parser.add_argument("scratch", type=Path)
        measure(parser.parse_args())
