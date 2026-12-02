import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import wave

import numpy as np

from video_tools import engine
from video_tools.delivery_review import alignment, review_delivery


class DeliveryReviewTests(unittest.TestCase):
    def test_alignment_preserves_offset_and_rejects_empty_reference(self):
        signal = np.random.default_rng(42).normal(size=6000)
        candidate = np.pad(signal, (132, 108)) * .4
        correlation, offset = alignment(signal, candidate, 120)
        self.assertAlmostEqual(correlation, 1, places=10)
        self.assertAlmostEqual(offset, .001, places=10)
        with self.assertRaisesRegex(ValueError, "no usable signal"):
            alignment(np.zeros(6000), np.zeros(6240), 120)

    def fixture(self, root):
        rate = 48000
        t = np.arange(rate*3)/rate
        rng = np.random.default_rng(47)
        voice = (.11*np.sin(2*np.pi*(170*t+37*t*t)) + .018*rng.normal(size=len(t)))
        voice[rate:2*rate] = 0
        mixed = voice.copy()
        mixed[rate:2*rate] = .08*np.sin(2*np.pi*640*t[:rate])
        for name, samples in (("voice.wav", voice), ("mixed.wav", mixed)):
            with wave.open(str(root/name), "wb") as writer:
                writer.setnchannels(1)
                writer.setsampwidth(2)
                writer.setframerate(rate)
                writer.writeframes((samples*32767).astype("<i2").tobytes())
        subprocess.run([engine.executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=s=160x96:r=10:d=3", "-i", str(root/"mixed.wav"),
                        "-c:v", "libx264", "-threads:v", "1", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "128k", str(root/"movie.mp4")],
                       check=True, creationflags=engine.HIDDEN)
        plan = {"version": 1, "fps": 10, "total_frames": 30, "width": 160, "height": 96,
                "voice": "voice.wav", "windows": [
                    {"label": "opening", "kind": "voice", "start": .2, "end": .85},
                    {"label": "sound", "kind": "listen", "start": 1.1, "end": 1.9},
                    {"label": "ending", "kind": "voice", "start": 2.2, "end": 2.85},
                ]}
        path = root/"plan.json"
        path.write_text(json.dumps(plan))
        return path, plan

    def test_normal_cli_decode_sync_gaps_failure_and_output_protection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan_path, plan = self.fixture(root)
            report_path = root/"report.json"
            command = [sys.executable, "vt.py", "review-delivery", str(plan_path),
                       "--encoded", str(root/"movie.mp4"), "-o", str(report_path), "--print-json"]
            run = subprocess.run(command, capture_output=True, text=True, creationflags=engine.HIDDEN,
                                 env={**__import__("os").environ, "VT_WORK_DIR": str(root/"work")})
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads(run.stdout)["results"][0]
            self.assertEqual(report["status"], "passed")
            self.assertEqual(report["decoded_frames"], 30)
            self.assertGreater(report["windows"][0]["correlation"], .98)
            self.assertLess(abs(report["windows"][2]["offset_ms"]), 1)
            self.assertEqual(report["windows"][1]["voice_rms"], 0)
            original = report_path.read_bytes()
            repeated = subprocess.run(command, capture_output=True, text=True, creationflags=engine.HIDDEN)
            self.assertNotEqual(repeated.returncode, 0)
            self.assertEqual(report_path.read_bytes(), original)
            plan["total_frames"] = 31
            plan["windows"][0]["reference_start"] = .23
            plan["windows"][1]["start"] = .7
            plan["windows"][1]["end"] = 1.5
            plan_path.write_text(json.dumps(plan))
            report = review_delivery(plan_path, root/"movie.mp4", runner=engine.Runner(work_root=root/"work"))
            self.assertEqual(report["status"], "violations")
            self.assertTrue(any("decoded frames" in f for f in report["findings"]))
            self.assertGreater(abs(report["windows"][0]["offset_ms"]), 20)
            self.assertIn("Narration is present in the listening gap", report["windows"][1]["findings"])
            plan["windows"][0]["reference_start"] = 2.9
            plan_path.write_text(json.dumps(plan))
            with self.assertRaisesRegex(ValueError, "Incomplete audio window"):
                review_delivery(plan_path, root/"movie.mp4", runner=engine.Runner(work_root=root/"work"))


if __name__ == "__main__":
    unittest.main()
