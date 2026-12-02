"""Copy media into portable project folders without removing originals."""
import hashlib
import shutil
from pathlib import Path
from .model import validate


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def save_bundle(raw, folder, base=None, overwrite=False):
    p = validate(raw, base)
    folder = Path(folder).expanduser().resolve()
    manifest = folder / "project.json"
    if manifest.exists() and not overwrite:
        raise ValueError(f"Project exists: {manifest}; use overwrite to keep a backup and replace it")
    if folder.is_file():
        raise ValueError("Project destination must be a folder")
    assets = folder / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (folder / "exports").mkdir(exist_ok=True)
    records = p["clips"] + p.get("overlays", []) + p.get("audio_tracks", []) + ([p["music"]] if p.get("music") else [])
    masks = [{"path": o["mask"], "owner": o} for o in p.get("overlays", []) if o.get("mask")]
    records += masks
    for item in records:
        source = Path(item["path"])
        item.setdefault("name", source.name)
        digest = file_hash(source)
        # Full hashes prevent equal-named, different-content imports from colliding.
        name = digest + source.suffix.lower()
        dest = assets / name
        if not dest.exists():
            shutil.copy2(source, dest)
        elif not dest.is_file() or file_hash(dest) != digest:
            raise ValueError(f"Conflicting asset: {dest}")
        item["path"] = "assets/" + name
        if "owner" in item:
            item["owner"]["mask"] = item["path"]
    p["managed"] = True
    p.setdefault("export", {"filename": "movie.mp4", "quality": 20, "codec": "h264"})
    # Validate the final relative manifest before writing anything authoritative.
    validate(p, folder)
    from .manifests import write_manifest
    saved = write_manifest(p, manifest, folder, overwrite)
    overview = folder / "PROJECT.md"
    if not overview.exists():
        overview.write_text("# Video project\n\nEdit `project.json` or open it in Video Tools. All timing and effects live in that file.\n\n- `assets/`: copied media; originals are preserved.\n- `exports/`: finished movies.\n- `project.json`: portable, readable timeline.\n\nRender from any folder with `vt render <path-to-project.json> --print-json`.\n", encoding="utf-8")
    return {**saved, "folder": str(folder)}


def default_output(raw, base, fmt=None):
    export = raw.get("export", {})
    name = export.get("filename", "movie.mp4")
    if fmt:
        name = Path(name).stem + "." + fmt
    return Path(base) / "exports" / name
