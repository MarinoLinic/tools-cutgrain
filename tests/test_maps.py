"""Check that an offline recipe advances map state at its original frame clock."""

import importlib.util
import json
import subprocess
import unittest

from PIL import Image, ImageChops, ImageStat

from video_tools import engine
from video_tools.map_render import render_map


@unittest.skipUnless(importlib.util.find_spec("numpy"), "Optional map renderer requires NumPy")
class MapTests(unittest.TestCase):
    def test_frontier_crosses_space_instead_of_blending(self):
        import numpy as np
        from video_tools.map_globe import distance_to, frontier_arrival

        old = np.zeros((27, 41), dtype=np.uint8)
        new = np.zeros_like(old)
        old[5:22, 6:24] = 1
        new[5:22, 12:34] = 1
        arrival = frontier_arrival(old, new, wrap=False)
        self.assertLess(arrival[13, 24], arrival[13, 32])  # Expansion starts at the old edge.
        self.assertLess(arrival[13, 6], arrival[13, 11])  # Retreat starts at the outer edge.
        half = np.where(arrival <= .5, new, old)
        self.assertTrue(half[13, 25] and half[13, 11])
        self.assertFalse(half[13, 33] or half[13, 6])
        seeds = np.array([[True, False, False, False, False]])
        self.assertEqual(distance_to(seeds, wrap=True)[0, -1], 1)

    def test_antimeridian_fill_and_range_match_single_frame(self):
        runner = engine.Runner()
        work = runner.work
        world = {
            "type": "Feature", "properties": {"ADM0_A3": "SEA"},
            "geometry": {"type": "Polygon", "coordinates": [
                [[169, -11], [-169, -11], [-169, 11], [169, 11], [169, -11]],
                [[178, -2], [-178, -2], [-178, 2], [178, 2], [178, -2]],
            ]},
        }
        (work / "land.geojson").write_text(json.dumps(world), encoding="utf-8")
        camera = {"lon": 179, "lat": 0, "distance": .55, "pitch": 12, "roll": 4}
        manifest = {
            "title": "Test", "width": 320, "height": 180, "fps": 8, "duration": 1,
            "base": {"land": "land.geojson"},
            "layers": [{"id": "east", "source": "land.geojson", "feature": "SEA", "color": "#efb45d"}],
            "chapters": [
                {"at": 0, "title": "Start", "camera": [{"at": 0, **camera}]},
                {"at": .5, "title": "End", "camera": [{"at": .5, **camera}], "layers": ["east"], "blend": 0},
            ],
        }
        recipe = work / "fixture.json"
        recipe.write_text(json.dumps(manifest), encoding="utf-8")
        before, after, clip = (work / name for name in ("before.png", "after.png", "clip.mp4"))
        render_map(recipe, before, at=.25)
        render_map(recipe, after, at=.5)
        result = render_map(recipe, clip, start=.5, end=.875, quality=17)
        self.assertEqual(result["frames"], 3)
        self.assertAlmostEqual(result["duration"], .375, delta=.015)
        with Image.open(before) as a, Image.open(after) as b:
            self.assertGreater(b.getpixel((200, 85))[0] - a.getpixel((200, 85))[0], 25)
            self.assertEqual(a.getpixel((160, 86)), b.getpixel((160, 86)))  # Polygon hole
            raw = subprocess.check_output([
                engine.executable("ffmpeg"), "-v", "error", "-i", str(clip),
                "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-threads", "1", "-",
            ])
            delta = ImageChops.difference(b, Image.frombytes("RGB", b.size, raw))
            self.assertLess(max(ImageStat.Stat(delta).mean), 5)
        with self.assertRaisesRegex(ValueError, "already exists"):
            render_map(recipe, clip)
        with self.assertRaisesRegex(ValueError, "must not overwrite an input"):
            render_map(recipe, work / "land.geojson", overwrite=True)
