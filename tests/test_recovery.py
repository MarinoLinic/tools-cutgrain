"""Generated recordings exercise publication, strict decode, and interruption boundaries."""

import hashlib
import json
import os
import tempfile
from pathlib import Path
import struct
import subprocess
import sys
import threading
import unittest
from unittest import mock
import uuid

from video_tools import engine
from video_tools.recovery import recover_media, verify_media


ROOT = Path(__file__).resolve().parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def boxes(data):
    offset = 0
    while offset + 8 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, offset)
        if size == 1:
            size = struct.unpack_from(">Q", data, offset + 8)[0]
        if not size:
            size = len(data) - offset
        yield kind, offset, size
        offset += size


class RecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ.get("VT_TEST_DIR", tempfile.gettempdir())) / "obs-recovery-20261202" / uuid.uuid4().hex[:12]
        cls.root.mkdir(parents=True)
        cls.fragmented = cls.root / "fragmented.mp4"
        cls.silent = cls.root / "silent.mp4"
        cls.regular = cls.root / "regular.mp4"
        source = [engine.executable("ffmpeg"), "-hide_banner", "-v", "error", "-nostdin",
                  "-f", "lavfi", "-i", "testsrc2=size=128x72:rate=12:duration=3",
                  "-f", "lavfi", "-i", "sine=frequency=997:sample_rate=48000:duration=3",
                  "-map", "0:v", "-map", "1:a", "-map", "1:a", "-c:v", "libx264",
                  "-threads:v", "1", "-preset", "ultrafast", "-g", "12", "-keyint_min", "12",
                  "-sc_threshold", "0", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k"]
        subprocess.run(source + ["-movflags", "+empty_moov+frag_keyframe+default_base_moof",
                                 "-flush_packets", "1", str(cls.fragmented)], check=True,
                       capture_output=True, creationflags=engine.HIDDEN)
        for target, maps in ((cls.silent, ["-map", "0:v", "-an"]),
                             (cls.regular, ["-map", "0:v", "-map", "0:a"])):
            command = [engine.executable("ffmpeg"), "-v", "error", "-nostdin", "-i", str(cls.fragmented),
                       *maps, "-c", "copy"]
            if target == cls.silent:
                command += ["-movflags", "+empty_moov+frag_keyframe+default_base_moof"]
            subprocess.run(command + [str(target)], check=True, capture_output=True, creationflags=engine.HIDDEN)
        data = cls.fragmented.read_bytes()
        media = [row for row in boxes(data) if row[0] == b"mdat"]
        assert len(media) == 3, media
        cls.interrupted = cls.root / "interrupted čćž.mp4"
        _, start, size = media[-1]
        cls.interrupted.write_bytes(data[:start + size // 2])
        cls.corrupt = cls.root / "corrupt-middle.mp4"
        corrupt = bytearray(cls.interrupted.read_bytes())
        _, start, size = media[0]
        corrupt[start + 8:start + size] = b"\xff" * (size - 8)
        cls.corrupt.write_bytes(corrupt)
        cls.early = cls.root / "early.mp4"
        first_fragment = next(row for row in boxes(data) if row[0] == b"moof")
        cls.early.write_bytes(data[:first_fragment[1]])

    def runner(self, callback=None, cancel=None):
        return engine.Runner(callback, cancel, work_root=self.root / "work")

    def output(self, stem):
        return self.root / (stem + "-" + uuid.uuid4().hex[:6] + ".mp4")

    def test_verify_counts_every_decoded_track(self):
        result = verify_media(self.fragmented, True, self.runner())
        self.assertEqual(result["status"], "verified")
        self.assertEqual([r["frames"] for r in result["decoded_tracks"] if r["type"] == "video"], [36])
        audio = [r for r in result["decoded_tracks"] if r["type"] == "audio"]
        self.assertEqual(len(audio), 2)
        self.assertTrue(all(r["samples"] > 48000 * 2.9 for r in audio))

    def test_recover_complete_prefix_preserves_source_and_audio(self):
        before = sha(self.interrupted)
        target = self.output("recovered čćž")
        phases = []
        result = recover_media(self.interrupted, target, True,
                               self.runner(lambda event: phases.append(event["phase"])))
        self.assertEqual(result["recovery"]["complete_fragments"], 2)
        self.assertGreater(result["recovery"]["discarded_tail_bytes"], 0)
        self.assertEqual(result["verification"]["decoded_tracks"][0]["frames"], 24)
        self.assertEqual(len(result["verification"]["decoded_tracks"]), 3)
        self.assertEqual(sha(self.interrupted), before)
        self.assertIn("Finalizing recovered media", phases)
        self.assertEqual(phases[-1], "Publishing verified recovered media")
        self.assertEqual(verify_media(target, True, self.runner())["decoded_tracks"][0]["frames"], 24)

    def test_recover_complete_recording_preserves_all_frames(self):
        result = recover_media(self.fragmented, self.output("complete"), True, self.runner())
        self.assertEqual(result["recovery"]["complete_fragments"], 3)
        self.assertEqual(result["verification"]["decoded_tracks"][0]["frames"], 36)

    def test_strict_verification_rejects_truncated_or_corrupt_media(self):
        for source in (self.interrupted, self.corrupt):
            with self.subTest(source=source), self.assertRaises(ValueError):
                verify_media(source, True, self.runner())

    def test_no_complete_unit_or_corrupt_interior_never_publishes(self):
        for source in (self.early, self.corrupt, self.regular):
            target = self.output("failed")
            before = sha(source)
            with self.subTest(source=source), self.assertRaises(ValueError):
                recover_media(source, target, True, self.runner())
            self.assertFalse(target.exists())
            self.assertEqual(sha(source), before)

    def test_expected_audio_and_no_overwrite_guards(self):
        for function in (lambda: verify_media(self.silent, True, self.runner()),
                         lambda: recover_media(self.silent, self.output("missing-audio"), True, self.runner())):
            with self.assertRaisesRegex(ValueError, "Expected audio"):
                function()
        target = self.output("existing")
        target.write_bytes(b"existing user output")
        with self.assertRaises(ValueError):
            recover_media(self.interrupted, target, True, self.runner())
        self.assertEqual(target.read_bytes(), b"existing user output")
        with self.assertRaises(ValueError):
            recover_media(self.interrupted, self.interrupted, True, self.runner())

    def test_cancel_before_work_and_before_publication(self):
        for phase in (None, "Publishing verified recovered media"):
            event = threading.Event()
            if phase is None:
                event.set()
            def cancel_at(event_data):
                if event_data["phase"] == phase:
                    event.set()
            target = self.output("cancelled")
            with self.assertRaises(engine.Cancelled):
                recover_media(self.interrupted, target, True, self.runner(cancel_at, event))
            self.assertFalse(target.exists())

    def test_destination_created_at_publication_is_preserved(self):
        target = self.output("racing")
        def reserve(event):
            if event["phase"] == "Publishing verified recovered media":
                target.write_bytes(b"new output from another task")
        with self.assertRaises(OSError):
            recover_media(self.interrupted, target, True, self.runner(reserve))
        self.assertEqual(target.read_bytes(), b"new output from another task")

    def test_receipt_write_failure_keeps_successful_output_visible(self):
        target = self.output("receipt-error")
        original = Path.write_text
        def write(path, *args, **kwargs):
            if path.name == "recovery.json":
                raise OSError("diagnostic disk write failed")
            return original(path, *args, **kwargs)
        with mock.patch.object(Path, "write_text", write):
            result = recover_media(self.interrupted, target, True, self.runner())
        self.assertEqual(result["status"], "saved")
        self.assertIn("diagnostic disk write failed", result["receipt_error"])
        self.assertTrue(target.is_file())

    def test_normal_cli_paths(self):
        target = self.output("cli")
        env = {**os.environ, "VT_WORK_DIR": str(self.root / "cli-work")}
        for args in (["recover", str(self.interrupted), "-o", str(target), "--require-audio"],
                     ["verify", str(target), "--require-audio"]):
            result = subprocess.run([sys.executable, "-X", "utf8", "vt.py", *args, "--print-json"],
                                    capture_output=True, text=True, encoding="utf-8",
                                    creationflags=engine.HIDDEN, cwd=ROOT, env=env)
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            self.assertEqual(json.loads(result.stdout)["exit_code"], 0)
        repeated = subprocess.run([sys.executable, "-X", "utf8", "vt.py", "recover", str(self.interrupted),
                                   "-o", str(target), "--print-json"], capture_output=True,
                                  text=True, encoding="utf-8", creationflags=engine.HIDDEN, cwd=ROOT, env=env)
        self.assertEqual(repeated.returncode, 1)
        self.assertEqual(json.loads(repeated.stdout)["results"][0]["status"], "failed")


if __name__ == "__main__":
    unittest.main()
