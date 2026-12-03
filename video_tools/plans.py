"""Guarded, grouped recipe edits for AI clients and reversible local revisions."""
import copy
import json
import re
import uuid
from pathlib import Path
from .impact_transitions import IMPACT_DEFAULTS
from .inspect import inspect_timeline
from .manifests import digest, lock_manifests, relative_media, write_manifest
from .model import number, transition_default, validate
from .recipes import apply_recipe


COLLECTIONS = ("clips", "texts", "overlays", "annotations", "audio_tracks")
OPERATIONS = {
    "set_transition": {"target", "value"},
    "apply_preset": {"target", "preset", "options"},
    "set_hold": {"target", "freeze_at", "duration"},
    "set_timing": {"target", "values", "motion"},
    "add_annotation": {"value"},
}
TIMING_FIELDS = {
    "clips": {"start", "duration", "speed"},
    "texts": {"start", "end"},
    "overlays": {"start", "end", "source_start", "mask_start"},
    "annotations": {"start", "end", "draw_duration", "fade_in", "fade_out"},
    "audio_tracks": {"start", "duration", "source_start"},
}


def resolve_target(project, target):
    if not isinstance(target, dict) or set(target) - {"collection", "index", "key"}:
        raise ValueError("Target needs a collection and one index or key")
    collection = target.get("collection")
    if collection not in COLLECTIONS:
        raise ValueError(f"Unknown target collection: {collection}")
    if ("index" in target) == ("key" in target):
        raise ValueError("Choose exactly one target index or key")
    items = project[collection]
    if "key" in target:
        key = target["key"]
        if not isinstance(key, str) or not key.strip():
            raise ValueError("Target key must be a nonempty string")
        matches = [i for i, item in enumerate(items) if item.get("key") == key]
        if len(matches) != 1:
            raise ValueError(f"Target key must identify exactly one {collection} item: {key}")
        index = matches[0]
    else:
        value = number(target["index"], "target index", 1, max(1, len(items)))
        if not value.is_integer() or value > len(items):
            raise ValueError(f"Target index is outside {collection}")
        index = int(value) - 1
    return collection, index, items[index]


def change_timing(item, collection, operation, fps):
    values = operation.get("values")
    if not isinstance(values, dict) or not values or set(values) - TIMING_FIELDS[collection]:
        raise ValueError(f"Invalid timing fields for {collection}")
    mode = operation.get("motion", "preserve")
    if mode not in ("preserve", "stretch"):
        raise ValueError("Timing motion must be preserve or stretch")
    old_length = item["duration"] if collection in ("clips", "audio_tracks") else item["end"] - item["start"]
    item.update({key: number(value, key, 0, 864000) for key, value in values.items()})
    if collection == "clips" and "duration" in values:
        item["duration"] = round(number(item["duration"], "clip duration", .1, 86400) * fps) / fps
    if mode == "stretch":
        if collection not in ("clips", "overlays"):
            raise ValueError("Motion stretching applies to clips or overlays")
        new_length = item["duration"] if collection == "clips" else item["end"] - item["start"]
        new_length = number(new_length, "new movement span", .01, 86400)
        for point in item.get("keyframes", []):
            point["time"] *= new_length / old_length


def edit_project(raw, plan, base):
    if not isinstance(plan, dict) or set(plan) - {"version", "expected_sha256", "label", "operations"}:
        raise ValueError("Edit plan contains unknown fields")
    if plan.get("version", 1) != 1:
        raise ValueError("Unsupported edit plan version")
    label = plan.get("label", "AI edit")
    if not isinstance(label, str) or not label.strip() or len(label) > 200:
        raise ValueError("Edit label needs 1 to 200 characters")
    operations = plan.get("operations")
    if not isinstance(operations, list) or not 1 <= len(operations) <= 64:
        raise ValueError("An edit plan needs 1 to 64 operations")
    if any(isinstance(op, dict) and op.get("op") in ("roll_cut", "set_effects") for op in operations):
        from . import rust_core

        edited = rust_core.call("edit_project", project=raw, plan=plan, base=str(base))
        if rust_core.legacy_needed(edited):
            raise ValueError("Install the Cutgrain Rust core to roll cuts or apply effect templates")
        return edited["project"], edited["operations"]
    project = validate(raw, base)
    targets = []
    for step, operation in enumerate(operations, 1):
        if not isinstance(operation, dict) or not isinstance(operation.get("op"), str) or operation["op"] not in OPERATIONS:
            raise ValueError(f"Operation {step} has an unknown op")
        kind = operation["op"]
        if set(operation) - (OPERATIONS[kind] | {"op"}):
            raise ValueError(f"Operation {step} has unknown fields")
        if kind == "add_annotation":
            value = operation.get("value")
            if not isinstance(value, dict):
                raise ValueError("add_annotation needs a value object")
            project["annotations"].append(copy.deepcopy(value))
            targets.append((kind, "annotations", len(project["annotations"]) - 1))
            continue
        collection, index, item = resolve_target(project, operation.get("target"))
        if kind == "set_transition":
            value = operation.get("value")
            if collection != "clips" or not isinstance(value, dict) or set(value) - {"type", "duration", "ease"}:
                raise ValueError("set_transition needs a clip and type/duration/ease value")
            target = value.get("type")
            if (isinstance(target, str) and target in IMPACT_DEFAULTS and "duration" not in value
                    and target != item["transition"]["type"]):
                value = {**value, "duration": transition_default(target, project["canvas"]["fps"])}
            item["transition"] = {**item["transition"], **value}
        elif kind == "apply_preset":
            project[collection][index] = apply_recipe(item, collection, operation.get("preset"), operation.get("options"))
        elif kind == "set_hold":
            if collection != "clips" or "freeze_at" not in operation:
                raise ValueError("set_hold needs a clip and freeze_at source time or null")
            item["freeze_at"] = operation["freeze_at"]
            if item["freeze_at"] is not None:
                item["speed"] = 1
            if "duration" in operation:
                item["duration"] = operation["duration"]
        elif kind == "set_timing":
            change_timing(item, collection, operation, project["canvas"]["fps"])
        targets.append((kind, collection, index))
    # Validate the complete candidate, allowing related operations to repair
    # temporary timing inconsistencies before any authoritative file is written.
    project = validate(project, base)
    accepted = [{"op": kind, "target": {"collection": collection, "index": index + 1},
                 "value": copy.deepcopy(project[collection][index])} for kind, collection, index in targets]
    return project, accepted


def check_hash(expected, actual):
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise ValueError("expected_sha256 must be the inspected source manifest's SHA-256")
    if expected.lower() != actual:
        raise ValueError(f"Project changed since inspection. Expected {expected.lower()}, found {actual}. Inspect again before editing.")


def apply_plan(source, plan, output=None, *, in_place=False, overwrite=False, dry_run=False):
    source = Path(source).expanduser().resolve()
    if output is not None and in_place:
        raise ValueError("Choose an output file or --in-place")
    target = source if in_place else Path(output or (Path.cwd() / f"{source.stem}-edited.json")).expanduser().resolve()
    if target == source and not in_place:
        raise ValueError("Use --in-place explicitly to revise the source project")
    if not isinstance(plan, dict):
        raise ValueError("Edit plan must be a JSON object")
    if dry_run:
        return _apply_locked(source, plan, target, in_place, overwrite, True)
    with lock_manifests([source, target]):
        return _apply_locked(source, plan, target, in_place, overwrite, False)


def _apply_locked(source, plan, target, in_place, overwrite, dry_run):
    original = source.read_bytes()
    before_hash = digest(original)
    check_hash(plan.get("expected_sha256"), before_hash)
    raw = json.loads(original.decode("utf-8-sig"))
    project, accepted = edit_project(raw, plan, source.parent)
    before = inspect_timeline(raw, source.parent)
    after = inspect_timeline(project)
    for accepted_operation in accepted:
        operation_target = accepted_operation["target"]
        collection = operation_target["collection"]
        if collection == "movie":
            continue
        index = operation_target["index"] - 1
        for name, timeline in (("before_span", before), ("after_span", after)):
            items = timeline[collection]
            accepted_operation[name] = ({key: items[index][key] for key in
                                         ("start", "end", "start_frame", "end_frame")}
                                        if index < len(items) else None)
    relative_media(project, target.parent)
    project["_revision"] = {"id": uuid.uuid4().hex, "label": plan.get("label", "AI edit"),
                            "before_sha256": before_hash, "operations": len(accepted)}
    details = {"accepted": accepted, "before_duration": before["duration"], "duration": after["duration"],
               "before_frames": before["frames"], "frames": after["frames"], "before_sha256": before_hash,
               "revision": project["_revision"]}
    if dry_run:
        return {"status": "planned", "files": [str(target)], "project": project, **details}
    # Recheck the inspected bytes before publication, including for writers that
    # do not participate in this program's OS lock protocol.
    check_hash(before_hash, digest(source.read_bytes()))
    result = write_manifest(project, target, target.parent, overwrite or in_place, locked=True)
    return {**result, **details}


def restore_project(source, backup, expected_sha256, dry_run=False):
    source = Path(source).expanduser().resolve()
    backup = Path(backup).expanduser().resolve()
    if source == backup:
        raise ValueError("Choose a different backup file")
    if dry_run:
        return _restore_locked(source, backup, expected_sha256, True)
    with lock_manifests([source, backup]):
        return _restore_locked(source, backup, expected_sha256, False)


def _restore_locked(source, backup, expected, dry_run):
    current_hash = digest(source.read_bytes())
    check_hash(expected, current_hash)
    project = validate(json.loads(backup.read_text(encoding="utf-8-sig")), backup.parent)
    relative_media(project, source.parent)
    project["_revision"] = {"id": uuid.uuid4().hex, "label": f"Restore {backup.name}",
                            "before_sha256": current_hash, "operations": 1}
    if dry_run:
        return {"status": "planned", "files": [str(source)], "project": project}
    check_hash(current_hash, digest(source.read_bytes()))
    return write_manifest(project, source, source.parent, overwrite=True, locked=True)
