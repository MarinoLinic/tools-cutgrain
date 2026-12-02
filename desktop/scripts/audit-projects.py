"""Read existing project manifest structures without opening or copying their media."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path


LAYER_NAMES = ("clips", "texts", "overlays", "audio_tracks", "annotations", "markers")
SKIP = {".git", ".local", "__pycache__", "assets", "exports", "cache", "work", "frames"}


def manifests(root):
    for folder, dirs, names in os.walk(root):
        dirs[:] = [name for name in sorted(dirs) if name.lower() not in SKIP]
        for name in sorted(names):
            if name == "project.json" or name.endswith(("-project.json", ".project.json")):
                yield Path(folder) / name


def project_features(project):
    features = set()
    for key, value in project.items():
        if key in LAYER_NAMES or key in ("version", "canvas"):
            continue
        if value is not None and value != [] and value != {} and value is not False:
            features.add(key)
            if isinstance(value, dict):
                features.update(f"{key}.{child}" for child in value)
    for layer in LAYER_NAMES:
        entries = project.get(layer, [])
        if not isinstance(entries, list):
            continue
        for item in entries:
            if not isinstance(item, dict):
                continue
            features.add(layer)
            for key, value in item.items():
                if key in ("path", "name", "text", "key") or value is None or value is False or value == [] or value == {}:
                    continue
                features.add(f"{layer}.{key}")
                if key == "transition" and isinstance(value, dict) and value.get("type"):
                    features.add(f"transition:{value['type']}")
                if key == "effects" and isinstance(value, dict):
                    for effect in value.get("accents", []):
                        if isinstance(effect, dict) and effect.get("type"):
                            features.add(f"timed:{effect['type']}")
                if key == "font_face":
                    features.add(f"font:{value}")
    for effect in project.get("effects", {}).get("accents", []):
        if isinstance(effect, dict) and effect.get("type"):
            features.add(f"timed:{effect['type']}")
    return features


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("projects", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    features = Counter()
    collected = []
    skipped = []
    for path in manifests(args.projects):
        try:
            if path.stat().st_size > 8 * 1024 * 1024:
                raise ValueError("manifest is over 8 MiB")
            doc = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(doc, dict) or not isinstance(doc.get("clips"), list):
                raise ValueError("not a Video Tools project object")
            used = project_features(doc)
            features.update(used)
            collected.append({
                "manifest": path.relative_to(args.projects).as_posix(),
                "clips": len(doc["clips"]), "features": sorted(used),
            })
        except (OSError, ValueError, TypeError, AttributeError) as error:
            skipped.append({"manifest": path.relative_to(args.projects).as_posix(), "reason": str(error)})
    receipt = {"count": len(collected), "features": dict(sorted(features.items())),
               "projects": collected, "skipped": skipped}
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(f"Read {len(collected)} manifests, {len(features)} distinct feature fields, {len(skipped)} skipped")


if __name__ == "__main__":
    main()
