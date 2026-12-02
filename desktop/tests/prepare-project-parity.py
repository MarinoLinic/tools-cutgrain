"""Read and validate existing project manifests without exporting any user media."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from runpy import run_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", type=Path)
    parser.add_argument("projects", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--exclude", action="append", default=[])
    args = parser.parse_args()
    sys.path.insert(0, str(args.engine.resolve()))
    inventory = Path(__file__).resolve().parents[1] / "scripts" / "audit-projects.py"
    manifests = run_path(str(inventory))["manifests"]
    from video_tools.model import duration, validate

    all_items = []
    skipped = []
    errors = []
    for path in manifests(args.projects):
        name = path.relative_to(args.projects).as_posix()
        if any(name.split("/")[0] == entry for entry in args.exclude):
            skipped.append(name)
            continue
        try:
            if path.stat().st_size > 8 * 1024 * 1024:
                raise ValueError("manifest is over 8 MiB")
            raw = path.read_bytes()
            value = validate(json.loads(raw.decode("utf-8-sig")), path.parent)
            all_items.append({"path": str(path.resolve()), "name": name,
                              "sha256": hashlib.sha256(raw).hexdigest(),
                              "validated": value, "seconds": duration(value)})
        except (OSError, ValueError, TypeError) as error:
            errors.append({"name": name, "reason": str(error)})
    report = {"projects": all_items, "invalid_in_baseline": errors, "excluded": skipped}
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"valid": len(all_items), "baseline_invalid": len(errors), "excluded": len(skipped)}))


if __name__ == "__main__":
    main()
