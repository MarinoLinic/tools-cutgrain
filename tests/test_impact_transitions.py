import os
import tempfile
"""Check encoded impact frames and their alignment in a composed review."""

from pathlib import Path
import subprocess
import unittest
from uuid import uuid4

from PIL import Image, ImageDraw

from video_tools import engine
from video_tools.impact_transitions import IMPACT_DEFAULTS, IMPACT_TRANSITIONS
from video_tools.model import project_from_files, validate
from video_tools.plans import edit_project
from video_tools.review import review_project


class ImpactTransitions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(os.environ.get("VT_TEST_DIR", tempfile.gettempdir())) / "video-tools-tests" / f"impact-{uuid4().hex[:8]}"
        cls.work.mkdir(parents=True)
        cls.first = cls.work / "rust.png"
        cls.second = cls.work / "blue.png"
        for path, bg, fg in ((cls.first, (84, 30, 20), (242, 100, 35)),
                             (cls.second, (17, 45, 94), (35, 195, 255))):
            image = Image.new("RGB", (128, 80), bg)
            draw = ImageDraw.Draw(image)
            draw.rectangle((23, 17, 105, 63), outline=fg, width=4)
            draw.line((0, 6, 127, 76), fill=fg, width=5)
            image.save(path)

    def frames(self, video):
        raw = subprocess.check_output([engine.executable("ffmpeg"), "-v", "error", "-i", str(video),
                                       "-an", "-pix_fmt", "rgb24", "-f", "rawvideo", "-threads", "1", "-"],
                                      creationflags=engine.HIDDEN)
        size = 128 * 80 * 3
        return [raw[i:i + size] for i in range(0, len(raw), size)]

    def test_impacts_have_correct_phase_and_clean_endpoints(self):
        first, middle, end = 12, 16, 20
        for kind in IMPACT_TRANSITIONS:
            with self.subTest(kind=kind):
                project = {"canvas": {"width": 128, "height": 80, "fps": 24}, "clips": [
                    {"path": str(self.first), "duration": 20 / 24,
                     "transition": {"type": kind, "duration": 8 / 24}},
                    {"path": str(self.second), "duration": 20 / 24, "transition": {"type": "cut"}},
                ]}
                output = self.work / f"{kind}.mp4"
                engine.render(project, output)
                frames = self.frames(output)
                self.assertEqual(len(frames), 32)
                self.assertLess(self.difference(frames[6], frames[first]), 2)
                self.assertLess(self.difference(frames[end], frames[26]), 2)
                if kind == "black-stutter":
                    self.assertLess(max(frames[middle - 2]), 5)
                    self.assertLess(max(frames[middle + 1]), 5)
                    self.assertLess(self.difference(frames[middle - 1], frames[6]), 2)
                    self.assertLess(self.difference(frames[middle], frames[26]), 2)
                else:
                    self.assertGreater(self.difference(frames[middle], frames[26]), 3)
                if kind == "flash-cut":
                    self.assertGreater(min(frames[middle]), 232)
                    self.assertGreater(self.difference(frames[middle + 1], frames[26]), 3)
                if kind == "glow-cut":
                    center = (36 * 128 + 69) * 3
                    corner = (70 * 128 + 8) * 3
                    self.assertGreater(self.difference(frames[middle][center:center + 3], frames[26][center:center + 3]),
                                       1.5 * self.difference(frames[middle][corner:corner + 3], frames[26][corner:corner + 3]))
                    self.assertGreater(frames[middle][center], frames[middle][center + 2] + 24)
                if kind == "negative-flash":
                    self.assertLess(self.difference(frames[middle + 1], frames[26]), 2)
                if kind == "negative-whip":
                    self.assertGreater(self.difference(frames[middle - 2], frames[6]), 35)
                if kind == "rgb-tear":
                    self.assertLess(self.difference(frames[middle - 1], frames[6]), 2)
                if kind == "layered-dissolve":
                    for point, nearest, other in (((64, 46), 26, 6), ((3, 74), 6, 26)):
                        x, y = point
                        pos = (y * 128 + x) * 3
                        area = slice(pos, pos + 3)
                        current = frames[middle][area]
                        self.assertLess(self.difference(current, frames[nearest][area]),
                                        self.difference(current, frames[other][area]))
                if kind == "aperture-cut":
                    core = slice((30 * 128 + 8) * 3, (30 * 128 + 9) * 3)
                    edge = slice((74 * 128 + 8) * 3, (74 * 128 + 9) * 3)
                    self.assertLess(self.difference(frames[middle][core], frames[26][core]), 5)
                    self.assertLess(self.difference(frames[middle][edge], frames[6][edge]), 5)
                    self.assertLess(self.difference(frames[middle + 3][edge], frames[26][edge]), 5)
                if kind == "radial-whip":
                    preview = self.work / "radial-range.mp4"
                    review_project(project, preview, start=14 / 24, end=21 / 24, width=128)
                    ranged = self.frames(preview)
                    self.assertEqual(len(ranged), 7)
                    for frame, received in zip(frames[14:21], ranged):
                        # Preview uses a lower output quality than the full render.
                        self.assertLess(self.difference(frame, received), 7)

    def difference(self, first, second):
        return sum(abs(a - b) for a, b in zip(first, second)) / len(first)

    def test_short_frame_aligned_project_can_be_validated_again(self):
        for fps in (23.976, 24, 30, 60):
            with self.subTest(fps=fps):
                project = {"canvas": {"width": 128, "height": 80, "fps": fps}, "clips": [
                    {"path": str(self.first), "duration": .1,
                     "transition": {"type": "negative-flash", "duration": 1 / fps}},
                    {"path": str(self.second), "duration": .1, "transition": {"type": "cut"}},
                ]}
                normalized = validate(project)
                self.assertEqual(normalized["clips"][0]["transition"]["duration"], 1 / fps)
                self.assertEqual(validate(normalized), normalized)

    def test_duration_caps_and_combined_overlaps_use_whole_frames(self):
        fps = 23.976
        project = {"canvas": {"width": 128, "height": 80, "fps": fps}, "clips": [
            {"path": str(self.first), "duration": 86400, "transition": {"type": "flash-cut", "duration": 10}},
            {"path": str(self.second), "duration": 15, "transition": {"type": "cut"}},
        ]}
        normalized = validate(project)
        self.assertEqual(validate(normalized), normalized)
        self.assertLessEqual(normalized["clips"][0]["duration"], 86400)
        self.assertLessEqual(normalized["clips"][0]["transition"]["duration"], 10)

        project["canvas"]["fps"] = 24
        project["clips"][0]["transition"]["duration"] = 2 / 24
        project["clips"].insert(1, {"path": str(self.second), "duration": 5 / 24,
                                    "transition": {"type": "flash-cut", "duration": 3 / 24}})
        with self.assertRaisesRegex(ValueError, "consume the entire clip"):
            validate(project)

    def test_impact_defaults_are_shared_by_project_and_guarded_edit(self):
        for kind, expected in IMPACT_DEFAULTS.items():
            with self.subTest(kind=kind):
                assets = [self.first, self.second]
                project = project_from_files(assets, transition=kind, fps=24)
                self.assertEqual(validate(project)["clips"][0]["transition"]["duration"], expected)
                baseline = project_from_files(assets, transition="cut", fps=24)
                changed, _ = edit_project(baseline, {"operations": [{"op": "set_transition",
                    "target": {"collection": "clips", "index": 1}, "value": {"type": kind}}]}, self.work)
                self.assertEqual(changed["clips"][0]["transition"]["duration"], expected)

    def test_single_frame_negative_decodes_at_fractional_fps(self):
        fps = 23.976
        project = {"canvas": {"width": 128, "height": 80, "fps": fps}, "clips": [
            {"path": str(self.first), "duration": 8 / fps,
             "transition": {"type": "negative-flash", "duration": 1 / fps}},
            {"path": str(self.second), "duration": 8 / fps, "transition": {"type": "cut"}},
        ]}
        output = self.work / "fractional-negative.mp4"
        engine.render(project, output)
        frames = self.frames(output)
        self.assertEqual(len(frames), 15)
        self.assertLess(self.difference(frames[2], frames[6]), 2)
        self.assertGreater(self.difference(frames[7], frames[8]), 25)
        self.assertLess(self.difference(frames[8], frames[14]), 2)

    def test_hue_rotation_uses_clip_time_in_export_and_preview(self):
        project = {"canvas": {"width": 128, "height": 80, "fps": 24}, "clips": [
            {"path": str(self.first), "duration": .5, "transition": {"type": "cut"}},
            {"path": str(self.second), "duration": 1, "effects": {"hue_speed": 360}},
        ]}
        output = self.work / "hue.mp4"
        engine.render(project, output)
        frames = self.frames(output)
        self.assertGreater(self.difference(frames[12], frames[24]), 25)
        review = self.work / "hue-range.mp4"
        review_project(project, review, start=.75, end=1.25, width=128)
        ranged = self.frames(review)
        self.assertEqual(len(ranged), 12)
        self.assertTrue(all(self.difference(first, second) < 5 for first, second in zip(frames[18:30], ranged)))
