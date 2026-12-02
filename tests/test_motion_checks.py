import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw

from video_tools import engine
from video_tools.motion_checks import check_scene


class MaskVisibilityTests(unittest.TestCase):
    def test_missing_limb_pixels_fail_while_contact_coordinates_pass(self):
        foot, calf = [], []
        for frame in range(1, 4):
            matte = Image.new("L", (10, 12))
            ImageDraw.Draw(matte).line((4, 1, 4, 10), fill=255, width=3)
            if frame == 2:
                ImageDraw.Draw(matte).rectangle((2, 5, 6, 6), fill=0)
            foot.append({"frame": frame, "point": [4, 10]})
            calf.append({"frame": frame, "point": [4, 5], "opacity": matte.getpixel((4, 5))/255})
        plan = {"tracks": {"foot": foot, "branch": foot, "calf": calf}, "checks": [
            {"kind": "contact", "track": "foot", "reference": "branch", "first": 1,
             "last": 3, "limit": .1, "every_frame": True},
            {"kind": "min-opacity", "track": "calf", "first": 1, "last": 3, "limit": .9},
        ]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, output = root/"mask-samples.json", root/"findings.json"
            source.write_text(json.dumps(plan))
            run = subprocess.run([sys.executable, "vt.py", "motion-check", str(source), "-o",
                                  str(output), "--print-json"], capture_output=True, text=True,
                                 creationflags=engine.HIDDEN)
            self.assertEqual(run.returncode, 1, run.stderr)
            report = json.loads(run.stdout)["results"][0]
            self.assertEqual(report["checks"][0]["violations"], [])
            self.assertEqual(report["checks"][1]["value"], 0)
            self.assertEqual(report["checks"][1]["violations"], [{"frame": 2, "value": 0}])
            self.assertEqual(report["checks"][1]["metric"], "minimum opacity")
        calf[1]["opacity"] = 1
        self.assertEqual(check_scene(plan)["status"], "passed")

    def test_minimum_opacity_requires_explicit_values_and_valid_threshold(self):
        plan = {"tracks": {"edge": [{"frame": 1, "point": [2, 3], "opacity": .5},
                                      {"frame": 2, "point": [2, 3], "opacity": .8}]},
                "checks": [{"kind": "min-opacity", "track": "edge", "first": 1, "last": 2, "limit": .5}]}
        self.assertEqual(check_scene(plan)["status"], "passed")
        plan["checks"][0]["limit"] = 1.01
        with self.assertRaisesRegex(ValueError, "cannot exceed one"):
            check_scene(plan)
        plan["checks"][0]["limit"] = .5
        del plan["tracks"]["edge"][0]["opacity"]
        with self.assertRaisesRegex(ValueError, "explicit measured opacity"):
            check_scene(plan)


if __name__ == "__main__":
    unittest.main()
