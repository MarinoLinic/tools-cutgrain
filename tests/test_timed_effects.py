"""Render localized visual accents on an uninterrupted motion source."""
import copy
from pathlib import Path
import subprocess
import unittest

from video_tools import engine
from video_tools.effects import filters as effect_filters
from video_tools.model import validate
from video_tools.review import review_project
from video_tools.timed_effects import MAX_ACCENTS, TIMED_EFFECTS, accent_filters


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

    def test_locator_uses_editable_picture_coordinates_and_stays_in_its_window(self):
        project = self.project()
        effect = {**self.accent("locator-pulse", 1, 3), "x": .72, "y": .36}
        project["effects"] = {"accents": [effect]}
        normalized = validate(project)
        self.assertEqual(normalized["effects"]["accents"][0], effect)
        chain = ["geq=lum=29:cb=128:cr=128", *accent_filters([effect], FPS)]
        raw = subprocess.check_output([
            engine.executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", f"nullsrc=s={WIDTH}x{HEIGHT}:r={FPS}",
            "-vf", ",".join(chain), "-frames:v", "5", "-pix_fmt", "yuv420p", "-c:v", "rawvideo",
            "-threads", "1", "-f", "rawvideo", "-"
        ])
        size = WIDTH * HEIGHT * 3 // 2
        center = round(.36 * HEIGHT) * WIDTH + round(.72 * WIDTH)
        elsewhere = HEIGHT // 2 * WIDTH + WIDTH // 2
        self.assertEqual(raw[:size], raw[4 * size:])
        self.assertGreater(raw[2 * size + center], 174)
        self.assertEqual(raw[2 * size + elsewhere], 29)

    def test_diffraction_flare_keeps_off_axis_dark_and_spikes_local_to_its_frames(self):
        effect = {**self.accent("diffraction-flare", 1, 3), "x": .37, "y": .56}
        chain = ["geq=lum=29:cb=128:cr=128", *accent_filters([effect], FPS)]
        raw = subprocess.check_output([
            engine.executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", f"nullsrc=s={WIDTH}x{HEIGHT}:r={FPS}",
            "-vf", ",".join(chain), "-frames:v", "5", "-pix_fmt", "yuv420p", "-c:v", "rawvideo",
            "-threads", "1", "-f", "rawvideo", "-"
        ])
        size = WIDTH * HEIGHT * 3 // 2
        self.assertEqual(len(raw), 5 * size)
        self.assertEqual(raw[:size], raw[-size:])
        x, y = round(.37 * WIDTH), round(.56 * HEIGHT)
        center = y * WIDTH + x
        spike = center - 14 * WIDTH
        off_axis = center - 12 * WIDTH + 7
        self.assertGreater(raw[2 * size + center], 190)
        self.assertGreater(raw[2 * size + spike] - raw[2 * size + off_axis], 40)
        self.assertEqual(raw[2 * size + WIDTH - 1], 29)

    def test_shutter_smear_trails_opposite_the_configured_direction(self):
        width, height = 400, 100
        effect = {**self.accent("shutter-smear", 1, 3), "x": .5, "y": .5, "angle": -180}
        setup = "geq=lum='if(between(X,197,203),226,25)':cb=128:cr=128"
        chain = [setup, *accent_filters([effect], FPS)]
        raw = subprocess.check_output([
            engine.executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", f"nullsrc=s={width}x{height}:r={FPS}",
            "-vf", ",".join(chain), "-frames:v", "5", "-pix_fmt", "yuv420p", "-c:v", "rawvideo",
            "-threads", "1", "-f", "rawvideo", "-"
        ])
        size = width * height * 3 // 2
        middle = 2 * size + height // 2 * width
        self.assertEqual(raw[:size], raw[-size:])
        self.assertGreater(raw[middle + 208], 55)
        self.assertEqual(raw[middle + 192], 25)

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

    def test_temporal_echo_keeps_the_current_frame_outside_the_accent(self):
        width, height = 96, 40
        setup = "geq=lum='20+10*N':cb=128:cr=128"
        chain = [setup, *accent_filters([self.accent("ghost-trail", 3, 3)], FPS)]
        raw = subprocess.check_output([
            engine.executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", f"nullsrc=s={width}x{height}:r={FPS}",
            "-vf", ",".join(chain), "-frames:v", "9", "-pix_fmt", "yuv420p", "-c:v", "rawvideo",
            "-threads", "1", "-f", "rawvideo", "-"
        ])
        size = width * height * 3 // 2
        self.assertEqual(len(raw), 9 * size)
        levels = list(raw[::size])
        self.assertEqual(levels[:3], [20, 30, 40])
        self.assertTrue(all(20 + 10 * frame - 14 < levels[frame] < 20 + 10 * frame for frame in range(3, 6)))
        self.assertEqual(levels[6:], [80, 90, 100])

    def test_halation_scatters_only_bright_light_into_nearby_dark_pixels(self):
        width, height = 320, 160
        setup = "geq=lum='if(between(X,153,166)*between(Y,72,87),228,20)':cb=128:cr=128"
        chain = [setup, *effect_filters({"preset": "halation"})]
        raw = subprocess.check_output([
            engine.executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", f"nullsrc=s={width}x{height}",
            "-vf", ",".join(chain), "-frames:v", "1", "-pix_fmt", "yuv420p", "-c:v", "rawvideo",
            "-threads", "1", "-f", "rawvideo", "-"
        ])
        self.assertGreater(raw[80 * width + 152], 32)
        self.assertEqual(raw[80 * width + 80], 20)

    def test_one_frame_exposure_preserves_black_and_white(self):
        levels = (16, 24, 85, 150, 212, 235)
        luma = "+".join(f"{level}*eq(floor(X/16),{i})" for i, level in enumerate(levels))
        filters = [f"geq=lum='{luma}':cb=128:cr=128",
                   *accent_filters([self.accent("exposure-pulse", 1, 1)], FPS)]
        raw = subprocess.check_output([engine.executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                                       f"nullsrc=s=96x32:r={FPS}", "-vf", ",".join(filters), "-frames:v", "3",
                                       "-pix_fmt", "yuv420p", "-c:v", "rawvideo", "-threads", "1", "-f", "rawvideo", "-"])
        size = 96 * 32 * 3 // 2
        samples = [tuple(raw[frame * size + 96 * 16 + x] for x in range(8, 96, 16))
                   for frame in range(3)]
        self.assertEqual(samples[0], levels)
        self.assertEqual(samples[2], levels)
        black, shadow, dark, lit, highlight, white = samples[1]
        self.assertEqual((black, white), (16, 235))
        self.assertLessEqual(shadow, 27)
        self.assertGreater(dark, 105)
        self.assertGreater(lit, 180)
        self.assertLess(212, highlight)
        self.assertLess(highlight, white)

    def test_light_sweep_crosses_only_its_scheduled_frames(self):
        filters = ["geq=lum='if(lt(Y,8),16,140)':cb=128:cr=128",
                   *accent_filters([self.accent('light-sweep', 1, 17)], FPS)]
        raw = subprocess.check_output([engine.executable('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i',
                                       f'nullsrc=s=96x32:r={FPS}', '-vf', ','.join(filters), '-frames:v', '19',
                                       '-pix_fmt', 'yuv420p', '-c:v', 'rawvideo', '-threads', '1', '-f', 'rawvideo', '-'])
        size = 96 * 32 * 3 // 2
        position = []
        for frame in (5, 9, 13):
            start = frame * size + 16 * 96
            row = raw[start:start + 96]
            position.append(row.index(max(row)))
            self.assertGreater(max(row), 165)
            self.assertEqual(set(raw[frame * size:frame * size + 96]), {16})
        self.assertTrue(position[0] < position[1] < position[2])
        self.assertEqual(raw[:size], raw[18 * size:19 * size])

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
