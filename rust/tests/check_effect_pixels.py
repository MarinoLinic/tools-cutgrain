"""Compare Rust-generated filter expressions with the frozen Python pixel output.

Pass the built editing-core DLL (or an effects-only JSON exporter executable)
and an output receipt path. The DLL path exercises the normal in-process bridge;
no media is written or installed by this check.
"""

import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import shutil
import subprocess


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("core", type=Path)
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    fixture = json.loads(Path(__file__).with_name("fixtures").joinpath("effects-parity.json").read_text(encoding="utf-8"))
    if args.core.suffix.lower() == ".dll":
        library = ctypes.CDLL(str(args.core.resolve(strict=True)))
        library.vt_core_request.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
        library.vt_core_request.restype = ctypes.c_void_p
        library.vt_core_free.argtypes = [ctypes.c_void_p]
        library.vt_core_free.restype = None

        def call(operation, **fields):
            request = json.dumps({"op": operation, **fields}, allow_nan=False).encode("utf-8")
            buffer = library.vt_core_request(request, len(request))
            if not buffer:
                raise RuntimeError("The editing core returned no result")
            try:
                result = json.loads(ctypes.string_at(buffer))
            finally:
                library.vt_core_free(buffer)
            if "error" in result:
                raise RuntimeError(result["error"])
            return result["value"]

        actual = {
            "filters": [{"label": row["label"], "filters": call("effect_filters", effects=row["raw"], fps=row["fps"])}
                        for row in fixture["filters"] if row["valid"]],
            "impacts": [{"kind": row["kind"], "frames": row["frames"],
                         "expression": call("impact_expression", kind=row["kind"], frames=row["frames"])}
                        for row in fixture["impacts"]],
        }
    else:
        result = subprocess.run([str(args.core.resolve())], input=json.dumps(fixture), capture_output=True, text=True, check=True)
        actual = json.loads(result.stdout)
    filters = {row["label"]: row["filters"] for row in actual["filters"]}
    impacts = {(row["kind"], row["frames"]): row["expression"] for row in actual["impacts"]}
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("Installed FFmpeg is required")

    def render(graph, impact=False):
        command = [ffmpeg, "-hide_banner", "-v", "error", "-nostdin", "-filter_complex_threads", "1",
                   "-f", "lavfi", "-i", "testsrc2=s=96x64:r=29.97:d=0.75"]
        if impact:
            command += ["-f", "lavfi", "-i", "smptebars=s=96x64:r=29.97:d=0.75"]
        command += ["-filter_complex", graph, "-map", "[out]", "-an", "-threads", "1", "-f", "framemd5", "-"]
        result = subprocess.run(command, capture_output=True, timeout=30)
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))
        return hashlib.sha256(result.stdout).hexdigest()

    rows = []
    for row in fixture["filters"]:
        label = row["label"]
        selected = label.startswith("preset-") or label.startswith("shutter-angle-") or (label.startswith("accent-") and label.endswith("-7"))
        if not selected:
            continue
        def graph(chain):
            return "[0:v]format=yuv420p," + (",".join(chain) or "null") + "[out]"
        expected = render(graph(row["filters"]))
        observed = render(graph(filters[label]))
        if observed != expected:
            raise AssertionError(f"Pixel mismatch for {label}")
        rows.append({"case": label, "framemd5_sha256": observed})
    for row in fixture["impacts"]:
        if row["frames"] != 8:
            continue
        def graph(expression):
            return "[0:v]settb=AVTB,format=yuv444p[a];[1:v]settb=AVTB,format=yuv444p[b];" + f"[a][b]xfade=transition=custom:duration={8/29.97}:offset=0.25:expr='{expression}',format=yuv420p[out]"
        expected = render(graph(row["expression"]), True)
        observed = render(graph(impacts[row["kind"], 8]), True)
        if observed != expected:
            raise AssertionError(f"Pixel mismatch for {row['kind']}")
        rows.append({"case": row["kind"], "framemd5_sha256": observed})
    receipt = {"passed": len(rows), "core": str(args.core.resolve()),
               "core_sha256": hashlib.sha256(args.core.read_bytes()).hexdigest(),
               "stimulus": "96x64 moving test pattern, 29.97 fps, 0.75 seconds", "results": rows}
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(f"Passed {len(rows)} exact decoded-frame comparisons.")


if __name__ == "__main__":
    main()
