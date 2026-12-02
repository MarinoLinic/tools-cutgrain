"""Expose the Video Tools argument parser as typed desktop command forms."""

import argparse
from inspect import getclosurevars
from math import isfinite

from video_tools import cli


# Presentation only. Flags, choices, defaults, help, and validation are read
# from the installed engine's parser. A new command remains visible even if it
# has no entry in these groups yet.
GROUPS = (
    ("production", "Create and export", (
        ("project", "Assemble a project"),
        ("render", "Render a project"),
        ("convert", "Batch convert"),
        ("pack", "Pack a portable copy"),
    )),
    ("review", "Review and inspect", (
        ("inspect", "Inspect a timeline"),
        ("review-delivery", "Verify a narrated delivery"),
        ("verify", "Verify recording playback"),
        ("recover", "Recover an interrupted recording"),
        ("frame", "Render a composed frame"),
        ("preview", "Preview a composed range"),
        ("review-media", "Review encoded video"),
        ("motion-check", "Check authored motion"),
        ("probe", "Inspect a media file"),
        ("thumbnail", "Extract a source frame"),
        ("validate", "Validate a project"),
    )),
    ("sound", "Sound and captions", (
        ("audio", "Extract or convert audio"),
        ("audio-cuts", "Render a cut audio stem"),
        ("pauses", "Analyze quiet spans"),
        ("rhythm", "Analyze a soundtrack"),
        ("rhythm-audit", "Audit cuts against rhythm"),
        ("captions", "Import timed captions"),
    )),
    ("assets", "Effects and assets", (
        ("graphic", "Prepare stock graphics"),
        ("focus-plate", "Defocus artwork"),
        ("matte", "Generate a person mask"),
        ("map-render", "Render an offline map"),
        ("effects", "List looks and color controls"),
        ("transitions", "List transitions"),
        ("presets", "List motion recipes"),
    )),
    ("maintenance", "Project revisions and setup", (
        ("apply", "Apply an edit plan"),
        ("restore", "Restore a project revision"),
        ("doctor", "Check runtime"),
    )),
)
HIDDEN_COMMANDS = frozenset({"gui"})
INTERNAL_FIELDS = frozenset({"help", "print_json"})
FIELD_LABELS = {
    "at": "At time",
    "beats_per_bar": "Beats per bar",
    "bpm": "Beats per minute",
    "dry_run": "Dry run",
    "end": "End time",
    "expected_sha256": "Expected SHA-256",
    "fps": "Frame rate (fps)",
    "hue_speed": "Hue rotation speed",
    "input": "Input file",
    "inputs": "Input files",
    "marker": "Marker number",
    "model": "Model file",
    "output": "Output path",
    "plan": "Plan JSON",
    "project": "Project JSON",
    "rgb_split": "RGB split",
    "scene": "Scene JSON",
    "start": "Start time",
}


def _commands(root):
    subparsers = next(
        action for action in root._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    help_by_name = {
        record.dest: record.help for record in subparsers._get_subactions()
    }
    return {
        name: (parser, help_by_name.get(name, ""))
        for name, parser in subparsers.choices.items()
        if name not in HIDDEN_COMMANDS
    }


def _actions(command_parser):
    return [
        action for action in command_parser._actions
        if action.dest not in INTERNAL_FIELDS
    ]


def _flag(action):
    return next(
        (option for option in action.option_strings if option.startswith("--")),
        action.option_strings[0] if action.option_strings else None,
    )


def _kind(action):
    if isinstance(action, argparse._StoreTrueAction):
        return "checkbox", {}
    if action.type is cli.seconds:
        return "time", {}
    if action.type is int:
        return "number", {"integer": True}
    if action.type is float:
        return "number", {"integer": False}
    if action.type is None or action.type is str:
        return "text", {}
    # Numeric bounds are captured by the engine's shared bounded() factory.
    if getattr(action.type, "__qualname__", "").endswith("bounded.<locals>.parse"):
        bounds = getclosurevars(action.type).nonlocals
        return "number", {
            "min": bounds["low"], "max": bounds["high"], "integer": bounds["integer"],
        }
    # Keep other converters reachable and let the shared parser validate them.
    return "text", {}


def _chooser(command, field):
    if field in {"project", "plan", "scene", "backup"}:
        # --project on pauses is a new output file.
        return None if command == "pauses" else "project"
    if field in {"audio", "music"} or field == "input" and command == "rhythm":
        return "audio"
    if field in {
        "input", "inputs", "against", "encoded", "subtitles",
        "model", "matte", "softness",
    }:
        return "media"
    return None


def _field(command, action):
    kind, settings = _kind(action)
    append = isinstance(action, argparse._AppendAction)
    if action.nargs not in (None, 0, "?", "+", "*") and not isinstance(action.nargs, int):
        raise ValueError(f"{command} uses an unsupported field shape ({action.dest})")
    if action.nargs == 0 and kind != "checkbox":
        raise ValueError(f"{command} uses an unsupported switch ({action.dest})")
    flag = _flag(action)
    key = action.dest
    choices = list(action.choices or ())
    help_text = action.help or ""
    if command == "preview" and key in {"start", "end"}:
        help_text = "Use seconds or MM:SS."
    if command == "preview" and key == "marker":
        help_text = "Use the marker’s number in the timeline."
    if key == "dry_run" and not help_text:
        help_text = "Show what the tool would do without writing the output."
    if key == "output" and "caller's current folder" in help_text:
        help_text = (
            "Uses the project’s export folder when configured. Other exports default to the tool output folder."
            if command == "render" else "File or folder. Defaults to the tool output folder."
        )
    if kind == "time" and "seconds" not in help_text.lower():
        help_text = " ".join(filter(None, (help_text, "Use seconds or MM:SS.")))
    default = action.default
    return {
        "id": key,
        "label": FIELD_LABELS.get(key, key.replace("_", " ").capitalize()),
        "help": help_text,
        "flag": flag,
        "required": action.required and action.nargs != "*",
        "repeat": append or action.nargs in ("+", "*"),
        "append": append,
        "arity": action.nargs if isinstance(action.nargs, int) and action.nargs > 0 else 1,
        "metavar": list(action.metavar) if isinstance(action.metavar, tuple) else None,
        "kind": "select" if choices else kind,
        "choices": choices,
        "default": default if default is not argparse.SUPPRESS else None,
        "chooser": _chooser(command, key),
        "multiline": key == "text" and kind == "text",
        "isCurrentProject": key == "project" and command != "pauses",
        **settings,
    }


def catalog():
    """Return all user-input shapes supported by the installed engine."""
    known = _commands(cli.parser())
    groups = []
    remaining = set(known)

    def describe(command, label):
        command_parser, help_text = known[command]
        fields = [_field(command, action) for action in _actions(command_parser)]
        field_ids = {field["id"] for field in fields}
        exclusive = []
        for group in command_parser._mutually_exclusive_groups:
            ids = [
                action.dest for action in group._group_actions
                if action.dest in field_ids
            ]
            if ids:
                exclusive.append({"fields": ids, "required": group.required})
        remaining.remove(command)
        return {
            "id": command, "label": label, "help": help_text,
            "fields": fields, "exclusiveGroups": exclusive,
        }

    for group_id, label, entries in GROUPS:
        commands = [describe(name, title) for name, title in entries if name in remaining]
        if commands:
            groups.append({"id": group_id, "label": label, "commands": commands})
    if remaining:
        groups.append({
            "id": "other", "label": "Other tools",
            "commands": [
                describe(name, name.replace("-", " ").capitalize())
                for name in sorted(remaining)
            ],
        })
    return {"groups": groups}


def _value_token(command, action, value):
    field = _field(command, action)
    if field["kind"] == "number":
        if type(value) not in (int, float):
            raise ValueError(f"{field['label']} must be a number")
        # isfinite() converts large ints to float, which may overflow.
        try:
            finite = isfinite(value)
        except OverflowError:
            finite = False
        if not finite:
            raise ValueError(f"{field['label']} must be finite")
        if field["integer"]:
            if value != int(value):
                raise ValueError(f"{field['label']} must be a whole number")
            return str(int(value))
        return str(value)
    if field["kind"] == "time" and type(value) in (int, float):
        value = str(value)
    if not isinstance(value, str) or "\0" in value:
        raise ValueError(f"{field['label']} must be text")
    return value


def _values(command, action, supplied):
    """Yield the token list for each occurrence of an argument."""
    if isinstance(action, argparse._AppendAction):
        if not isinstance(supplied, list):
            raise ValueError(f"{action.dest} must be a list")
        values = supplied
    else:
        values = [supplied]
    for value in values:
        variable = action.nargs in ("+", "*")
        fixed = type(action.nargs) is int and action.nargs > 0
        if fixed or variable:
            if not isinstance(value, list):
                raise ValueError(f"{action.dest} takes multiple values")
            if fixed and len(value) != action.nargs:
                raise ValueError(f"{action.dest} needs {action.nargs} values")
            if action.nargs == "+" and not value:
                raise ValueError(f"{action.dest} needs at least one value")
            yield [_value_token(command, action, item) for item in value]
        else:
            yield [_value_token(command, action, value)]


def _raise_parse_error(message):
    raise ValueError(message)


def argv(data):
    """Build and prevalidate engine argv without passing command text or a shell."""
    if not isinstance(data, dict):
        raise ValueError("Choose a tool and its fields")
    name = data.get("command")
    values = data.get("values")
    root = cli.parser()
    commands = _commands(root)
    if not isinstance(name, str) or name not in commands:
        raise ValueError("Unknown desktop tool")
    if not isinstance(values, dict):
        raise ValueError("Tool fields must be an object")

    command_parser, _ = commands[name]
    actions = _actions(command_parser)
    allowed = {action.dest for action in actions}
    if unknown := values.keys() - allowed:
        raise ValueError("Unknown tool fields: " + ", ".join(sorted(unknown)))

    options = []
    positionals = []
    for action in actions:
        if action.dest not in values:
            continue
        supplied = values[action.dest]
        flag = _flag(action)
        if isinstance(action, argparse._StoreTrueAction):
            if type(supplied) is not bool:
                raise ValueError(f"{action.dest} must be true or false")
            if supplied:
                options.append(flag)
            continue
        for tokens in _values(name, action, supplied):
            if not flag:
                positionals.extend(tokens)
            elif len(tokens) == 1 and action.nargs not in ("+", "*"):
                options.append(f"{flag}={tokens[0]}")
            else:
                options.extend([flag, *tokens])

    if any("--print-json" in action.option_strings for action in command_parser._actions):
        options.append("--print-json")
    result = [name, *options]
    if positionals:
        result.extend(["--", *positionals])

    # The CLI owns type/choice/required/exclusivity validation. The HTTP handler
    # returns its message without printing usage or exiting the server.
    root.error = command_parser.error = _raise_parse_error
    parsed = root.parse_args(result)
    if name == "preview" and (parsed.start is None) != (parsed.end is None):
        raise ValueError("Choose both the start and end times, or a marker.")
    return result
