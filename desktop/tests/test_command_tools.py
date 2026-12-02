from collections import Counter
import argparse
import json
import unittest

from desktop_runtime import command_tools
from video_tools import cli


def choices_by_command():
    root = cli.parser()
    return next(
        action.choices for action in root._actions
        if isinstance(action, argparse._SubParsersAction)
    )


def example(field):
    if field["kind"] == "select":
        return field["choices"][0]
    if field["kind"] == "number":
        return min(field.get("max", 25), max(field.get("min", 0), 1))
    if field["kind"] == "checkbox":
        return True
    if field["kind"] == "time":
        return "00:02.30"
    return "C:\\Fictional shots\\line – two\\clip.mp4"


def example_value(field):
    raw = example(field)
    row = raw if field["arity"] == 1 else [raw] * field["arity"]
    return [row, row] if field["repeat"] else row


def valid_values(command, additional_field=None):
    fields = {field["id"]: field for field in command["fields"]}
    values = {
        key: example_value(field)
        for key, field in fields.items()
        if field["required"]
    }
    if additional_field:
        values[additional_field] = example_value(fields[additional_field])
    for group in command["exclusiveGroups"]:
        member = additional_field if additional_field in group["fields"] else group["fields"][0]
        if additional_field in group["fields"] or group["required"]:
            values[member] = example_value(fields[member])
    if command["id"] == "preview" and "start" in values:
        values["end"] = "00:04.30"
    return values


class CommandToolTests(unittest.TestCase):
    def setUp(self):
        self.catalog = command_tools.catalog()
        self.commands = {
            command["id"]: command
            for group in self.catalog["groups"]
            for command in group["commands"]
        }

    def test_every_engine_command_visible_and_each_argument_described_once(self):
        cli_commands = choices_by_command()
        self.assertEqual(self.commands.keys(), cli_commands.keys() - {"gui"})
        self.assertEqual(
            len(self.commands), sum(len(group["commands"]) for group in self.catalog["groups"]),
        )
        self.assertEqual(json.loads(json.dumps(self.catalog, ensure_ascii=False)), self.catalog)
        for command_id, command in self.commands.items():
            with self.subTest(command=command_id):
                cli_arguments = Counter(action.dest for action in cli_commands[command_id]._actions)
                self.assertEqual(
                    Counter(field["id"] for field in command["fields"]),
                    cli_arguments - Counter({"help": 1, "print_json": 1}),
                )
                for field in command["fields"]:
                    definition = next(
                        action for action in cli_commands[command_id]._actions if action.dest == field["id"]
                    )
                    self.assertEqual(field["choices"], list(definition.choices or ()))
                    self.assertEqual(field["default"], definition.default)

    def test_every_command_and_optional_argument_round_trips_shared_parser(self):
        root = cli.parser()
        for command_id, command in self.commands.items():
            for field_id in [None, *(field["id"] for field in command["fields"])]:
                with self.subTest(command=command_id, field=field_id):
                    values = valid_values(command, field_id)
                    argv = command_tools.argv({"command": command_id, "values": values})
                    parsed = root.parse_args(argv)
                    self.assertEqual(parsed.command, command_id)
                    self.assertTrue(parsed.print_json)
                    if field_id and isinstance(values[field_id], str):
                        field = next(field for field in command["fields"] if field["id"] == field_id)
                        if field["kind"] == "text":
                            self.assertEqual(getattr(parsed, field_id), values[field_id])

    def test_repeated_tuples_preserve_order_and_convert_with_engine_parsers(self):
        argv = command_tools.argv({
            "command": "review-media",
            "values": {
                "input": "movie.mp4",
                "output": "New review folder",
                "range": [["01:02.5", "01:03.5"], ["01:08", "01:09"]],
                "frame": [14, 41],
                "region": [0.1, 0.2, 0.3, 0.4],
            },
        })
        result = cli.parser().parse_args(argv)
        self.assertEqual(result.range, [[62.5, 63.5], [68, 69]])
        self.assertEqual(result.frame, [14, 41])
        self.assertEqual(result.region, [0.1, 0.2, 0.3, 0.4])

    def test_missing_fields_and_invalid_values_do_not_exit_the_host(self):
        bad = [
            ("preview", {"project": "test.json", "start": "1"}),
            ("preview", {"project": "test.json", "start": "1", "end": "2", "marker": 1}),
            ("preview", {"project": "test.json", "marker": 1, "end": "2"}),
            ("convert", {"inputs": "test.mp4"}),
            ("convert", {"inputs": ["test.mp4"], "effect": "made up"}),
            ("convert", {"inputs": ["test.mp4"], "quality": 99}),
            ("convert", {"inputs": ["test.mp4"], "quality": 2.5}),
            ("convert", {"inputs": ["test.mp4"], "overwrite": 1}),
            ("convert", {"inputs": ["test.mp4"], "print_json": False}),
            ("convert", {"inputs": ["test.mp4"], "start": "nan"}),
            ("frame", {"project": "test.json"}),
            ("review-media", {"input": "test.mp4", "output": "review", "range": [["1"]]}),
            ("focus-plate", {"input": "test.png", "output": "defocus.png", "radius": 4}),
            ("focus-plate", {"input": "test.png", "output": "defocus.png", "radius": 4, "matte": "mask.png", "softness": "map.png"}),
            ("gui", {}),
        ]
        for command, values in bad:
            with self.subTest(command=command, values=values), self.assertRaises(ValueError):
                command_tools.argv({"command": command, "values": values})

    def test_argument_boundary_treats_flag_shaped_paths_as_data(self):
        data = {
            "command": "convert",
            "values": {
                "inputs": ["--input.mp4", "C:\\A B\\& More 'quoted'.mov"],
                "output": "--no-write",
                "dry_run": True,
                "overwrite": False,
            },
        }
        argv = command_tools.argv(data)
        parsed = cli.parser().parse_args(argv)
        self.assertEqual(parsed.inputs, data["values"]["inputs"])
        self.assertEqual(parsed.output, data["values"]["output"])
        self.assertFalse(parsed.overwrite)
        self.assertTrue(parsed.dry_run)
