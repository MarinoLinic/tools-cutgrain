import tempfile
import unittest
from pathlib import Path

from desktop_runtime.project_media import read_bin, write_bin


class ProjectMediaBinTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.root = base / "private"
        self.project = base / "project.json"
        self.alt = base / "another.json"
        self.source = base / "A coastal source.mp4"
        for path in (self.project, self.alt, self.source):
            path.write_bytes(b"fixture")
        self.entry = {"path": str(self.source), "marks": {"start": 0.4, "end": 1.5, "still": 3}}

    def test_roundtrip_is_private_and_keyed_by_project(self):
        write_bin(self.root, str(self.project), [self.entry], {self.source})
        self.assertEqual(read_bin(self.root, str(self.project)), [self.entry])
        self.assertEqual(read_bin(self.root, str(self.alt)), [])
        self.assertEqual(self.project.read_bytes(), b"fixture")
        self.assertEqual(self.source.read_bytes(), b"fixture")

    def test_invalid_write_keeps_previous_bin(self):
        write_bin(self.root, str(self.project), [self.entry], {self.source})
        with self.assertRaisesRegex(ValueError, "Import the source"):
            write_bin(self.root, str(self.project), [self.entry], set())
        invalid = {**self.entry, "marks": {"start": 0.4, "end": 0.2, "still": 1}}
        with self.assertRaisesRegex(ValueError, "usable range"):
            write_bin(self.root, str(self.project), [invalid], {self.source})
        self.assertEqual(read_bin(self.root, str(self.project)), [self.entry])

    def test_clear_and_skip_an_unavailable_source(self):
        write_bin(self.root, str(self.project), [self.entry], {self.source})
        self.source.unlink()
        self.assertEqual(read_bin(self.root, str(self.project)), [])
        write_bin(self.root, str(self.project), [], set())
        self.assertEqual(read_bin(self.root, str(self.project)), [])
