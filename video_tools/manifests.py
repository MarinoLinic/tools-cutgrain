"""Validated atomic manifest publication with retained backups and writer locks."""
import hashlib
import json
import os
import shutil
import uuid
from contextlib import contextmanager, ExitStack
from pathlib import Path
from .model import validate, duration


def digest(data):
    return hashlib.sha256(data).hexdigest()


@contextmanager
def lock_manifests(paths):
    """Lock a persistent one-byte sidecar. Closing releases the OS lock."""
    with ExitStack() as stack:
        for path in sorted({Path(p).resolve() for p in paths}, key=lambda p: str(p).casefold()):
            path.parent.mkdir(parents=True, exist_ok=True)
            lock_path = path.with_name(f".{path.name}.vt-lock")
            stream = stack.enter_context(lock_path.open("a+b"))
            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    stack.callback(_unlock_windows, stream)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                raise ValueError(f"Another project writer is active: {path}") from error
        yield


def _unlock_windows(stream):
    import msvcrt
    stream.seek(0)
    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def write_manifest(raw, target, base=None, overwrite=False, locked=False):
    target = Path(target).expanduser().resolve()
    if target.suffix.lower() != ".json":
        raise ValueError("Project output must end in .json")
    validated = validate(raw, base)
    records = validated["clips"] + validated["overlays"] + validated["audio_tracks"]
    inputs = [item["path"] for item in records]
    inputs += [o["mask"] for o in validated["overlays"] if o.get("mask")]
    if validated.get("music"):
        inputs.append(validated["music"]["path"])
    if target in {Path(path).resolve() for path in inputs}:
        raise ValueError("Project output must not replace a media asset")
    # Serialize before taking any publication action, including creating backups.
    encoded = (json.dumps(raw, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    backup = publish_json_bytes(encoded, target, overwrite, locked)
    return {"status": "saved", "files": [str(target)], "duration": duration(validated),
            "manifest_sha256": digest(encoded), "backup": str(backup) if backup else None}


def publish_json_bytes(encoded, target, overwrite=False, locked=False):
    """Publish prepared JSON with one backup under the existing writer lock."""
    if not locked:
        with lock_manifests([target]):
            return publish_json_bytes(encoded, target, overwrite, locked=True)
    if target.exists() and not overwrite:
        raise ValueError(f"Output already exists: {target}. Choose another name or use --overwrite.")
    token = uuid.uuid4().hex[:12]
    pending = target.with_name(f".{target.name}.pending-{token}")
    with pending.open("xb") as stream:
        stream.write(encoded)
        stream.flush()
        os.fsync(stream.fileno())
    backup = None
    if target.exists():
        backup = target.with_name(f"{target.stem}.backup-{token}.json")
        # Copy before atomic replacement so a failed publication keeps a live project.
        with target.open("rb") as source, backup.open("xb") as dest:
            shutil.copyfileobj(source, dest)
            dest.flush()
            os.fsync(dest.fileno())
    if overwrite:
        os.replace(pending, target)
    elif os.name == "nt":
        os.rename(pending, target)
    else:
        os.link(pending, target)
    return backup


def relative_media(project, folder):
    """Rebase normalized paths for a new manifest without copying source files."""
    records = project["clips"] + project["overlays"] + project["audio_tracks"]
    if project.get("music"):
        records += [project["music"]]
    for item in records:
        try:
            item["path"] = Path(os.path.relpath(item["path"], folder)).as_posix()
        except ValueError:  # Different Windows drives need an absolute path.
            pass
    for item in project["overlays"]:
        if item.get("mask"):
            try:
                item["mask"] = Path(os.path.relpath(item["mask"], folder)).as_posix()
            except ValueError:
                pass
    return project
