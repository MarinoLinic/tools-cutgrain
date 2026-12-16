"""Render localized visual accents on an uninterrupted motion source."""
import copy
from pathlib import Path
import subprocess
import unittest

from video_tools import engine
from video_tools.model import validate
from video_tools.review import review_project
from video_tools.timed_effects import MAX_ACCENTS, TIMED_EFFECTS


FPS = 23.976
WIDTH, HEIGHT = 160, 96


class TimedEffectsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = engine.Runner().work
        cls.source = cls.work / "continuous-source.mp4"
        subprocess.run([engine.executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                        f"testsrc2=size={WIDTH}x{HEIGHT}:rate={FPS}:duration=4", "-f", "lavfi", "-i",
                        "sine=frequency=660:sample_rate=48000:duration=4", "-c:v", "libx264", "-threads", "1",
                        "-c:a", "aac", "-shortest", str(cls.source)], check=True, capture_output=True)

    def project(self):
        return {"canvas": {"width": WIDTH, "height": HEIGHT, "fps": FPS},
                "clips": [{"path": str(self.source), "start": .15, "duration": 72 / FPS}]}

    def accent(self, kind, frame, frames, strength=1):
        return {"type": kind, "start": frame / FPS, "duration": frames / FPS, "strength": strength}

    def decoded_frames(self, path):
        raw = subprocess.check_output([engine.executable("ffmpeg"), "-v", "error", "-i", str(path), "-an",
                                       "-pix_fmt", "rgb24", "-c:v", "rawvideo", "-threads", "1", "-f", "rawvideo", "-"])
        size = WIDTH * HEIGHT * 3
        return [raw[i:i + size] for i in range(0, len(raw), size)]

    def audio_hash(self, path):
        return subprocess.check_output([engine.executable("ffmpeg"), "-v", "error", "-i", str(path),
                                        "-map", "0:a:0", "-c:a", "copy", "-f", "hash", "-"])

    @staticmethod
    def difference(a, b):
        return sum(abs(x - y) for x, y in zip(a, b)) / len(a)

    def test_accents_change_only_intended_windows_and_preserve_sound(self):
        project = self.project()
        clean = self.work / "clean.mp4"
        engine.render(project, clean)
        settings = [self.accent(kind, first, length) for kind, first, length in
                    (("radial-pulse", 5, 9), ("rgb-pulse", 18, 7), ("exposure-pulse", 29, 9), ("hue-cycle", 47, 13))]
        project["clips"][0]["effects"] = {"accents": settings[:3]}
        project["effects"] = {"accents": settings[3:]}
        output = self.work / "accented.mp4"
        engine.render(project, output)
        baseline, movie = self.decoded_frames(clean), self.decoded_frames(output)
        self.assertEqual((len(baseline), len(movie)), (72, 72))
        difference = [self.difference(a, b) for a, b in zip(movie, baseline)]
        outside = [i for i in range(72) if not any(round(s["start"] * FPS) <= i <
                   round((s["start"] + s["duration"]) * FPS) for s in settings)]
        self.assertLess(max(difference[i] for i in outside), 4)
        for peak in (7, 19, 33, 53):
            self.assertGreater(difference[peak], 7, difference)
        self.assertGreater(difference[7], difference[11])
        self.assertGreater(difference[19], difference[23])
        self.assertLess(max(difference[47], difference[59]), 4)
        self.assertGreater(sum(movie[33]) / len(movie[33]), sum(baseline[33]) / len(baseline[33]) + 18)
        self.assertEqual(self.audio_hash(clean), self.audio_hash(output))

        first, last = 20, 61
        preview = self.work / "accented-review.mp4"
        review_project(project, preview, start=first / FPS, end=last / FPS, width=WIDTH)
        ranged = self.decoded_frames(preview)
        self.assertEqual(len(ranged), last - first)
        self.assertLess(max(self.difference(a, b) for a, b in zip(ranged, movie[first:last])), 8)

    def test_global_and_clip_frames_and_validation(self):
        project = self.project()
        project["clips"] = [dict(project["clips"][0], duration=24 / FPS,
                                 transition={"type": "fade", "duration": 3 / FPS}),
                            dict(project["clips"][0], duration=30 / FPS)]
        project["clips"][1]["effects"] = {"accents": [self.accent("radial-pulse", 29, 1)]}
        project["effects"] = {"accents": [self.accent("hue-cycle", 50, 1)]}
        normalized = validate(project)
        self.assertEqual(validate(normalized), normalized)
        self.assertEqual(set(TIMED_EFFECTS), {"radial-pulse", "rgb-pulse", "exposure-pulse", "hue-cycle",
                                            "light-sweep", "film-burn", "edge-glow", "signal-lock",
                                            "locator-pulse", "diffraction-flare", "ghost-trail", "spectral-scan", "shutter-smear"})
        for entry in (self.accent("rgb-pulse", 51, 1), self.accent("rgb-pulse", 50, 2),
                      self.accent("rgb-pulse", 0, 2, 1.1), self.accent("exposure-pulse", -1, 1),
                      {"type": "rgb-pulse", "start": 0, "raw_filter": "null"},
                      {"type": "rgb-pulse", "start": 0, "x": .5},
                      {"type": "locator-pulse", "start": 0, "y": 1.01},
                      {"type": "locator-pulse", "start": 0, "angle": 45},
                      {"type": "shutter-smear", "start": 0, "angle": -181},
                      {"type": ["hue-cycle"], "start": 0}):
            with self.subTest(entry=entry):
                invalid = copy.deepcopy(project)
                invalid["effects"] = {"accents": [entry]}
                with self.assertRaises(ValueError):
                    validate(invalid)
        project["effects"] = {"accents": [self.accent("exposure-pulse", 0, 1)] * (MAX_ACCENTS + 1)}
        with self.assertRaisesRegex(ValueError, "at most"):
            validate(project)

    def test_archival_grades_and_temporal_accents_render(self):
        project = self.project()
        source = project["clips"][0]
        project["clips"] = [
            {**source, "duration": 18 / FPS, "transition": {"type":"cut"},
             "effects": {"preset": grade, "accents": [self.accent(effect, 7, 6)]}}
            for grade, effect in (("screen-print", "film-burn"), ("phosphor", "signal-lock"), ("halation", "edge-glow"))
        ]
        base = copy.deepcopy(project)
        for clip in base["clips"]:
            clip["effects"].pop("accents")
        first = self.work / "new-looks-baseline.mp4"
        second = self.work / "new-looks-accented.mp4"
        engine.render(base, first)
        project["effects"] = {"accents": [self.accent("ghost-trail", 3, 4, .92),
                                          self.accent("spectral-scan", 12, 7)]}
        engine.render(project, second)
        before, after = self.decoded_frames(first), self.decoded_frames(second)
        self.assertEqual((len(before), len(after)), (54, 54))
        for start in (7, 25, 43):
            self.assertGreater(max(self.difference(before[n], after[n]) for n in range(start, start + 6)), 4)
        self.assertGreater(max(self.difference(before[n], after[n]) for n in range(3, 7)), 1)
        self.assertGreater(max(self.difference(before[n], after[n]) for n in range(16, 18)), 3)
        # A fine screening pattern changes the encoder's rate decisions in
        # nearby frames. The raw frame selection is checked independently.
        self.assertLess(max(self.difference(before[n], after[n]) for n in (0, 20, 34, 40, 53)), 8)
        self.assertEqual(self.audio_hash(first), self.audio_hash(second))

    def test_many_clip_accents_use_filter_script_on_windows(self):
        project = self.project()
        project["clips"][0]["duration"] = 16 / FPS
        project["clips"][0]["effects"] = {"accents": [self.accent("radial-pulse", i, 1, .1)
                                                       for i in range(12)]}
        runner = engine.Runner(work_root=self.work)
        result = engine.render(project, self.work / "many-accents.mp4", runner=runner)
        script = Path(result["work_directory"]) / "clip-000-video-filter.txt"
        self.assertGreater(script.stat().st_size, 4096)
        self.assertEqual(len(self.decoded_frames(result["files"][0])), 16)


if __name__ == "__main__":
    unittest.main()
