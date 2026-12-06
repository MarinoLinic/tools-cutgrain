"""Private desktop media-bin entries, keyed by the saved project path."""

from hashlib import sha256
import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import sleep


MAX_ENTRIES = 128
MAX_TIME = 86400.0
MAX_BYTES = 512 * 1024


def _storage_file(root, project):
    if not isinstance(project, str) or not project.lower().endswith(".json"):
        raise ValueError("Choose a saved video project")
    origin = Path(project).resolve(strict=True)
    if not origin.is_file():
        raise ValueError("Choose a saved video project")
    key = sha256(os.path.normcase(str(origin)).encode("utf-8")).hexdigest()
    return root / (key + ".json")


def _marks(raw):
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("Source marks must be an object")

    def time(field, allowed_empty=False):
        value = raw.get(field)
        if value is None and allowed_empty:
            return None
        if type(value) not in (int, float) or not 0 <= value <= MAX_TIME or not math.isfinite(value):
            raise ValueError("Source marks need finite, nonnegative times")
        return value

    start, end, still = time("start"), time("end", allowed_empty=True), time("still")
    if (end is not None and end < start) or still == 0:
        raise ValueError("Source marks must leave a usable range")
    return {"start": start, "end": end, "still": still}


def _retry_file_access(operation, *arguments):
    # Replace and open can briefly block each other on Windows.
    attempts = 20
    for attempt in range(attempts):
        try:
            return operation(*arguments)
        except PermissionError as error:
            if (os.name != "nt" or getattr(error, "winerror", None) not in {None, 5, 32, 33}
                    or attempt == attempts - 1):
                raise
            sleep(.025)


def read_bin(root, project):
    filename = _storage_file(root, project)
    try:
        with _retry_file_access(filename.open, "rb") as stream:
            payload = stream.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return []
    if len(payload) > MAX_BYTES:
        raise ValueError("Saved project media is too large to open")
    entries = json.loads(payload)
    return [entry for entry in entries if Path(entry["path"]).is_file()]


def write_bin(root, project, entries, registered):
    filename = _storage_file(root, project)
    if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
        raise ValueError("Save up to 128 project media entries")
    clean = {}
    for entry in entries:
        path = Path(entry["path"]).resolve()
        if path not in registered:
            raise ValueError("Import the source before saving it in the project media bin")
        clean[str(path)] = {"path": str(path), "marks": _marks(entry.get("marks"))}
    if not clean and not filename.exists():
        return
    payload = json.dumps(list(clean.values()), ensure_ascii=False).encode("utf-8")
    if len(payload) > MAX_BYTES:
        raise ValueError("Saved project media is too large")
    root.mkdir(exist_ok=True, parents=True)
    pending = None
    try:
        with NamedTemporaryFile(dir=root, prefix="media-bin-", delete=False) as handle:
            pending = Path(handle.name)
            handle.write(payload)
        _retry_file_access(os.replace, pending, filename)
        pending = None
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)
