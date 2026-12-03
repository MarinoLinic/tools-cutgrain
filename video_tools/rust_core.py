"""Temporary in-process adapter for the Windows desktop compatibility runtime."""

import ctypes
import functools
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
_UNAVAILABLE = object()


@functools.lru_cache(maxsize=1)
def _load():
    if os.environ.get("VT_RUST_CORE_DISABLE") == "1":
        return None
    configured = os.environ.get("VT_RUST_CORE_LIBRARY")
    if os.name == "nt":
        binary = "vt_core.dll"
    elif sys.platform == "darwin":
        binary = "libvt_core.dylib"
    else:
        binary = "libvt_core.so"
    filename = Path(configured) if configured else ROOT / ".local/rust" / binary
    if not filename.is_file() and not configured:
        return None
    library = ctypes.CDLL(str(filename.resolve(strict=True)))
    library.vt_core_request.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    library.vt_core_request.restype = ctypes.c_void_p
    library.vt_core_free.argtypes = [ctypes.c_void_p]
    library.vt_core_free.restype = None
    return library


def call(operation, **fields):
    library = _load()
    if library is None:
        return _UNAVAILABLE
    request = json.dumps({"op": operation, **fields}, ensure_ascii=False, allow_nan=False).encode("utf-8")
    buffer = library.vt_core_request(request, len(request))
    if not buffer:
        raise RuntimeError("The Rust editing core returned no result")
    try:
        result = json.loads(ctypes.string_at(buffer))
    finally:
        library.vt_core_free(buffer)
    if "error" in result:
        raise ValueError(result["error"])
    return result["value"]


def available():
    return _load() is not None


def legacy_needed(result):
    return result is _UNAVAILABLE
