"""Verify decoded media and recover complete fragmented-MP4 units to a new file."""

import json
from pathlib import Path
import struct

from . import engine


COPY_BYTES = 1024 * 1024
MAX_BOXES = 1_000_000


def identity(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def check_source(path, before):
    if identity(path) != before:
        raise ValueError("The source changed during inspection. Stop recording before recovering it.")


def cancelled(runner):
    if runner.cancel.is_set():
        raise engine.Cancelled("Cancelled; recovery source and work files retained")


def _count_bytes(stream):
    count = 0
    while chunk := stream.read(COPY_BYTES):
        count += len(chunk)
    return count


def verify_media(source, require_audio=False, runner=None):
    """Strictly decode every ordinary video and audio track with bounded memory."""
    source = Path(source).expanduser().resolve(strict=True)
    runner = runner or engine.Runner()
    cancelled(runner)
    before = identity(source)
    info = engine.probe(source)
    streams = [s for s in info["streams"] if s.get("codec_type") in ("video", "audio")
               and not s.get("disposition", {}).get("attached_pic")]
    if not any(s["codec_type"] == "video" for s in streams):
        raise ValueError("Media verification requires a video track")
    if require_audio and not any(s["codec_type"] == "audio" for s in streams):
        raise ValueError("Expected audio is missing from this recording")
    duration = engine.media_duration(info)
    decoded = []
    for stream in streams:
        cancelled(runner)
        index, kind = int(stream["index"]), stream["codec_type"]
        args = ["-xerror", "-err_detect", "explode", "-i", source, "-map", f"0:{index}"]
        if kind == "video":
            args += ["-an", "-vf", "scale=1:1,format=gray", "-fps_mode", "passthrough",
                     "-threads:v", "1", "-c:v", "rawvideo", "-pix_fmt", "gray", "-f", "rawvideo", "-"]
        else:
            args += ["-vn", "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", "-f", "s16le", "-"]
        phase = f"Decoding complete {kind} track {index}"
        runner.emit(phase, message=phase)
        size = runner.run(args, phase, duration,
                          read_stdout=_count_bytes)
        if not size or kind == "audio" and size % 2:
            raise ValueError(f"Track {index} did not decode complete {kind} data")
        row = {"index": index, "type": kind, "codec": stream.get("codec_name")}
        if kind == "video":
            row["frames"] = size
        else:
            row.update(samples=size // 2, sample_rate=48000, decoded_seconds=size / 96000)
        decoded.append(row)
    check_source(source, before)
    return {"status": "verified", "source": str(source), "duration": duration,
            "decoded_tracks": decoded, "work_directory": str(runner.work)}


def complete_prefix(source, runner):
    """Find complete adjacent moof/mdat pairs in the supported source layout."""
    total = source.stat().st_size
    has_type = has_init = False
    fragment_start = None
    last_end = fragments = 0
    offset = 0
    with source.open("rb") as file:
        for _ in range(MAX_BOXES):
            cancelled(runner)
            if offset == total:
                break
            file.seek(offset)
            header = file.read(8)
            if len(header) < 8:
                break
            size, kind = struct.unpack(">I4s", header)
            header_size = 8
            if size == 1:
                extended = file.read(8)
                if len(extended) < 8:
                    break
                size = struct.unpack(">Q", extended)[0]
                header_size = 16
            if size == 0:
                raise ValueError("Open-ended MP4 boxes have no recoverable complete-unit boundary")
            if size < header_size:
                raise ValueError(f"Invalid MP4 box size at byte {offset}")
            if offset + size > total:
                if kind not in (b"moof", b"mdat"):
                    raise ValueError(f"Incomplete MP4 metadata at byte {offset}")
                break
            if kind == b"ftyp":
                if has_type or has_init or fragments:
                    raise ValueError("Multiple or misplaced MP4 file headers")
                has_type = True
            elif kind == b"moov":
                if not has_type or has_init or fragments or fragment_start is not None:
                    raise ValueError("Recovery requires one initialization box before the fragments")
                has_init = True
            elif kind == b"moof":
                if not has_init or fragment_start is not None:
                    raise ValueError("Unexpected MP4 fragment header")
                fragment_start = offset
            elif kind == b"mdat":
                if fragment_start is None:
                    raise ValueError("Recovery requires fragmented MP4; this file has no fragment header")
                fragments += 1
                last_end = offset + size
                fragment_start = None
            elif kind in (b"free", b"skip", b"styp", b"sidx"):
                if fragment_start is not None:
                    raise ValueError("Fragment header must be followed by its media data")
            elif kind == b"mfra" and fragments and fragment_start is None:
                # Final random-access metadata is unnecessary for the prefix remux.
                break
            else:
                raise ValueError(f"Unsupported MP4 box {kind!r} at byte {offset}")
            offset += size
        else:
            raise ValueError("MP4 contains too many boxes for bounded recovery")
    if not has_type or not has_init or not fragments:
        raise ValueError("No complete video fragment is available to recover")
    return {"complete_fragments": fragments, "retained_bytes": last_end,
            "source_bytes": total, "discarded_tail_bytes": total - last_end}


def recover_media(source, output, require_audio=False, runner=None):
    """Preserve a source and publish only a completely decoded remuxed prefix."""
    source = Path(source).expanduser().resolve(strict=True)
    target = engine.ensure_target(output, False, [source])
    if target.suffix.lower() != ".mp4":
        raise ValueError("Recovered output must end in .mp4")
    runner = runner or engine.Runner()
    cancelled(runner)
    before = identity(source)
    runner.emit("Inspecting complete recording fragments", message=f"Recovery work: {runner.work}")
    boundary = complete_prefix(source, runner)
    check_source(source, before)
    prefix = runner.work / "complete-prefix.mp4"
    remaining = boundary["retained_bytes"]
    runner.emit("Copying complete recording fragments", message="Copying complete recording fragments")
    with source.open("rb") as original, prefix.open("xb") as copy:
        while remaining:
            cancelled(runner)
            chunk = original.read(min(COPY_BYTES, remaining))
            if not chunk:
                raise ValueError("Recording ended before its complete fragment boundary")
            copy.write(chunk)
            remaining -= len(chunk)
    check_source(source, before)
    # Detect a corrupt complete unit before FFmpeg has any opportunity to remux it.
    prefix_verification = verify_media(prefix, require_audio, runner)
    staged = runner.work / "recovered.mp4"
    runner.emit("Finalizing recovered media", message="Finalizing recovered media")
    runner.run(["-xerror", "-err_detect", "explode", "-i", prefix, "-map", "0:V", "-map", "0:a?",
                "-map_metadata", "0", "-c", "copy", "-movflags", "+faststart", staged],
               "Finalizing recovered media", prefix_verification["duration"])
    verification = verify_media(staged, require_audio, runner)
    check_source(source, before)
    runner.emit("Publishing verified recovered media", message="Publishing verified recovered media")
    result = engine.publish(staged, target, cancel=runner.cancel)
    result.update(source=str(source), recovery=boundary, verification=verification,
                  work_directory=str(runner.work))
    try:
        (runner.work / "recovery.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    except OSError as error:
        # The verified output is already committed. Report the missing diagnostic separately.
        result["receipt_error"] = str(error)
    return result
