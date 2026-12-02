"""Stock effect recipes round-trip and render on the project frame clock."""

from pathlib import Path
import subprocess
import unittest

from PIL import Image
from PIL import ImageChops

from video_tools import engine
from video_tools.graphic_presets import GRAPHIC_PRESETS, stock_graphic
from video_tools.model import validate
from video_tools.review import review_project


class GraphicPresetsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = engine.Runner().work
        cls.picture = cls.work / "slate.png"
        Image.new("RGB", (128, 72), (62, 74, 88)).save(cls.picture)

    def test_stock_recipes_fit_and_round_trip_at_the_timeline_edges(self):
        for fps in (23.976, 24, 60):
            length = 32 / fps
            project = {"canvas": {"width": 128, "height": 72, "fps": fps}, "clips": [
                {"path": str(self.picture), "duration": length, "transition": {"type": "cut"}},
            ]}
            for preset in GRAPHIC_PRESETS:
                for at in (None, 0, length):
                    with self.subTest(fps=fps, preset=preset, at=at):
                        project["overlays"] = stock_graphic(preset, at=at, duration=round(length, 6), fps=fps)
                        checked = validate(project)
                        self.assertEqual(validate(checked), checked)
                        self.assertTrue(all(Path(layer["path"]).is_file() for layer in checked["overlays"]))

    def test_encoded_opening_and_white_exposure_use_the_intended_frames(self):
        fps, length = 24, 2
        project = {"canvas": {"width": 128, "height": 72, "fps": fps}, "clips": [
            {"path": str(self.picture), "duration": length, "transition": {"type": "cut"}},
        ], "overlays": (stock_graphic("letterbox-open", at=.5, duration=length, fps=fps)
                        + stock_graphic("prismatic-ring", at=25 / fps, duration=length, fps=fps)
                        + stock_graphic("white-tick", at=1.5, duration=length, fps=fps))}
        output = self.work / "stock-effect.mp4"
        engine.render(project, output)
        raw = subprocess.check_output([engine.executable("ffmpeg"), "-v", "error", "-i", str(output),
                                       "-an", "-pix_fmt", "rgb24", "-f", "rawvideo", "-threads", "1", "-"],
                                      creationflags=engine.HIDDEN)
        size = 128 * 72 * 3

        def pixel(frame, y):
            pos = frame * size + (y * 128 + 64) * 3
            return raw[pos:pos+3]

        self.assertEqual(len(raw) // size, 48)
        self.assertLess(max(pixel(11, 1)), 5)
        self.assertGreater(min(pixel(11, 36)), 50)
        self.assertGreater(min(pixel(25, 1)), 50)
        self.assertGreater(min(pixel(36, 36)), 245)
        self.assertLess(max(pixel(35, 36)), 100)
        self.assertLess(max(pixel(37, 36)), 100)

        def picture(frame):
            return Image.frombytes("RGB", (128, 72), raw[frame * size:(frame + 1) * size])

        ring = ImageChops.difference(picture(30), picture(37))
        self.assertGreater(max(channel[1] for channel in ring.getextrema()), 25)
        self.assertLess(max(ring.getpixel((64, 36))), 7)
        self.assertLess(max(ring.getpixel((4, 4))), 7)

    def test_graphics_use_exact_frame_bounds_and_survive_a_one_frame_tail(self):
        for fps, frames, tail in ((24, 12, "prismatic-ring"), (23.976, 12, "prismatic-ring"),
                                  (29.97, 12, "scan-line"), (60, 12, "prismatic-ring")):
            with self.subTest(fps=fps, tail=tail):
                duration = round(frames / fps, 6)
                project = {"canvas": {"width": 128, "height": 72, "fps": fps}, "clips": [
                    {"path": str(self.picture), "duration": duration},
                ], "overlays": (stock_graphic("white-tick", at=2 / fps, duration=duration, fps=fps)
                                + stock_graphic(tail, at=duration, duration=duration, fps=fps))}
                output = self.work / f"half-open-{fps}.mp4"
                engine.render(project, output)
                raw = subprocess.check_output([engine.executable("ffmpeg"), "-v", "error", "-i", str(output),
                                               "-an", "-pix_fmt", "rgb24", "-f", "rawvideo", "-threads", "1", "-"],
                                              creationflags=engine.HIDDEN)
                size = 128 * 72 * 3
                self.assertEqual(len(raw), frames * size)
                prior, tick, after = (min(raw[frame * size:(frame + 1) * size]) for frame in (1, 2, 3))
                self.assertLess(prior, 100)
                self.assertGreater(tick, 245)
                self.assertLess(after, 100)
                before_tail, tail_frame = (Image.frombytes("RGB", (128, 72), raw[frame * size:(frame + 1) * size])
                                           for frame in (frames - 2, frames - 1))
                difference = ImageChops.difference(before_tail, tail_frame)
                self.assertGreater(max(channel[1] for channel in difference.getextrema()), 15)
                if fps == 24:
                    preview = self.work / "half-open-frame.png"
                    review_project(project, preview, start=2 / fps, width=128, still=True)
                    with Image.open(preview) as picture:
                        self.assertGreater(min(picture.convert("RGB").getpixel((64, 36))), 245)
