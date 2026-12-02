import os
import tempfile
"""Regressions for composed reviews, anchored edits and guarded publication."""
import copy
import json
import math
import subprocess
import sys
import threading
import unittest
import uuid
from array import array
from pathlib import Path
from unittest.mock import patch
from PIL import Image, ImageChops, ImageStat, ImageFilter
from video_tools import engine
from video_tools.manifests import digest, lock_manifests, write_manifest
from video_tools.plans import apply_plan, restore_project
from video_tools.review import review_project
from video_tools.inspect import inspect_timeline


ROOT = Path(__file__).resolve().parents[1]


class AgentWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(os.environ.get("VT_TEST_DIR", tempfile.gettempdir())) / "video-tools-agent-workflow" / uuid.uuid4().hex[:10]
        cls.work.mkdir(parents=True)
        cls.picture = cls.work / "picture.png"
        Image.new("RGB", (160, 100), "#a05020").save(cls.picture)
        cls.marker = cls.work / "marker.png"
        Image.new("RGBA", (20, 20), "#00ddff").save(cls.marker)
        cls.video = cls.work / "source.mp4"
        subprocess.run([engine.executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=160x100:rate=30:duration=3", "-f", "lavfi", "-i",
                        "sine=frequency=440:duration=3:sample_rate=48000", "-c:v", "libx264",
                        "-threads", "2", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(cls.video)],
                       check=True, capture_output=True)

    def project(self):
        return {"canvas": {"width": 160, "height": 100, "fps": 30},
                "clips": [{"key": "opening", "path": str(self.video), "duration": 1.5,
                           "transition": {"type": "pushleft", "duration": .3}},
                          {"key": "hold", "path": str(self.video), "freeze_at": .6, "duration": 2,
                           "transition": {"type": "cut"}},
                          {"path": str(self.picture), "duration": .6, "transition": {"type": "cut"}}],
                "texts": [{"key": "label", "text": "Wing cover", "start": .3, "end": 2.8, "size": 14,
                           "exit": {"type": "right", "duration": .4, "ease": "ease-in"}}],
                "overlays": [{"path": str(self.marker), "start": .4, "end": 2.6, "width": .15,
                              "keyframes": [{"time": 0, "x": 0}, {"time": 2.2, "x": 1}]}],
                "annotations": [{"points": [[.2, .2], [.8, .2], [.8, .8]], "start": 1.3, "end": 2,
                                 "draw_duration": .3}],
                "audio_tracks": [{"path": str(self.video), "start": 1.1, "source_start": .2,
                                  "duration": 1.2, "role": "voice", "volume": .3}],
                "music": {"path": str(self.video), "volume": .1, "loop": True, "fade_out": .4}}

    def manifest(self):
        folder = self.work / uuid.uuid4().hex[:8]
        folder.mkdir()
        path = folder / "project.json"
        path.write_text(json.dumps(self.project()), encoding="utf-8")
        return path

    def plan(self, source, operations):
        return {"version": 1, "label": "Explain wing cover", "expected_sha256": digest(source.read_bytes()),
                "operations": operations}

    def decoded(self, source, at):
        data = subprocess.check_output([engine.executable("ffmpeg"), "-v", "error", "-ss", str(at),
                                        "-i", str(source), "-frames:v", "1", "-an", "-f", "rawvideo",
                                        "-pix_fmt", "rgb24", "-threads", "1", "-"])
        return Image.frombytes("RGB", (160, 100), data)

    def test_frame_and_range_match_full_composition_inside_transition(self):
        project = self.project()
        original = copy.deepcopy(project)
        full = self.work / "full.mp4"
        engine.render(project, full, quality=20)
        frame = self.work / "composite.png"
        result = review_project(project, frame, start=1.31, still=True, width=160)
        self.assertEqual(result["selection"]["start_frame"], 39)
        # PNG retains chroma detail that the H.264 reference subsamples. Compare
        # lightly filtered pictures so the assertion measures composition/timing.
        difference = ImageChops.difference(self.decoded(full, 1.3).filter(ImageFilter.GaussianBlur(1)),
                                          Image.open(frame).convert("RGB").filter(ImageFilter.GaussianBlur(1)))
        self.assertLess(sum(ImageStat.Stat(difference).mean) / 3, 3)
        preview = self.work / "range.mp4"
        result = review_project(project, preview, start=1.2, end=1.4, width=160)
        self.assertAlmostEqual(result["duration"], .2, delta=.04)
        # The short preview uses a different H.264 GOP and CRF. Spatial averages
        # compare transition placement without treating quantization as motion.
        difference = ImageChops.difference(self.decoded(full, 1.3).resize((20, 12)),
                                          self.decoded(preview, .1).resize((20, 12)))
        self.assertLess(sum(ImageStat.Stat(difference).mean) / 3, 3)
        self.assertFalse((Path(result["work_directory"]) / "clip-002.mkv").exists())
        self.assertEqual(project, original)
        # Mixed audio must use the same timeline window, including existing fades.
        def samples(path, start, end):
            data = subprocess.check_output([engine.executable("ffmpeg"), "-v", "error", "-ss", str(start),
                                            "-i", str(path), "-t", str(end-start), "-vn", "-ac", "1",
                                            "-ar", "48000", "-f", "f32le", "-"])
            values = array("f")
            values.frombytes(data)
            return (sum(x*x for x in values) / len(values)) ** .5
        self.assertAlmostEqual(samples(full, 1.23, 1.37), samples(preview, .03, .17), delta=.01)

    def test_large_render_batches_preserve_picture_and_mixed_audio_at_a_cut(self):
        project = self.project()
        normal, batched = (self.work / f"composition-{kind}.mp4" for kind in ("normal", "batched"))
        engine.render(project, normal, quality=20)
        with patch("video_tools.model.RENDER_PIXEL_BUDGET", 2 * 160 * 100):
            result = engine.render(project, batched, quality=20)
            self.assertEqual([p.name for p in Path(result["work_directory"]).glob("batch-*.mkv")],
                             ["batch-00.mkv", "batch-01.mkv"])
            self.assertEqual(int(result["media"]["streams"][0]["nb_frames"]), 114)
            crossed = self.work / "batch-range.mp4"
            result = review_project(project, crossed, start=3.1, end=3.4, width=160)
            self.assertEqual(result["selection"]["end_frame"] - result["selection"]["start_frame"], 9)
        for second in (1.3, 3.166666, 3.2, 3.233333, 3.7):
            diff = ImageChops.difference(self.decoded(normal, second), self.decoded(batched, second))
            self.assertLess(sum(ImageStat.Stat(diff).mean) / 3, 3)

        def pcm(path):
            raw = subprocess.check_output([engine.executable("ffmpeg"), "-v", "error", "-i", str(path),
                                           "-vn", "-ac", "1", "-f", "f32le", "-"])
            samples = array("f")
            samples.frombytes(raw)
            return samples

        self.assertLess(max(abs(a - b) for a, b in zip(pcm(normal), pcm(batched), strict=True)), .01)

    def test_late_range_uses_the_same_audio_samples_after_mixed_joins(self):
        soundtrack = self.work / "joined-audio.wav"
        subprocess.run([engine.executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                        "anoisesrc=color=pink:seed=71:sample_rate=48000:duration=9",
                        "-af", "highpass=f=200,lowpass=f=3500", "-c:a", "pcm_s16le", str(soundtrack)],
                       check=True, capture_output=True)
        fps, start, end = 24, 180, 185
        project = {"canvas": {"width": 160, "height": 100, "fps": fps},
                   "clips": [{"path": str(self.picture), "duration": frames / fps,
                              "transition": {"type": "fade", "duration": overlap / fps} if overlap else {"type": "cut"}}
                             for frames, overlap in ((28, 6), (56, 0), (68, 6), (55, 0))],
                   "music": {"path": str(soundtrack), "volume": .5, "loop": False},
                   "export": {"audio_bitrate": 320}}
        full = self.work / "joined-full.mp4"
        preview = self.work / "joined-preview.mp4"
        engine.render(project, full)
        review_project(project, preview, start=start / fps, end=end / fps, width=160)

        def recorded(path):
            raw = subprocess.check_output([engine.executable("ffmpeg"), "-v", "error", "-i", str(path),
                                           "-map", "0:a:0", "-ac", "1", "-ar", "48000", "-f", "f32le", "-"])
            data = array("f")
            data.frombytes(raw)
            return data

        origin = start * 48000 // fps
        matching = recorded(full)[origin + 3000:origin + 6000]
        excerpt = recorded(preview)[3000:6000]
        self.assertEqual(len(excerpt), len(matching))
        dot = sum(a * b for a, b in zip(matching, excerpt))
        power = math.sqrt(sum(a * a for a in matching) * sum(b * b for b in excerpt))
        self.assertGreater(dot / power, .99)

    def test_review_boundaries_and_dry_run(self):
        for start, end in ((-1, .2), (1, .5), (3.8, 4)):
            with self.subTest(start=start), self.assertRaises(ValueError):
                review_project(self.project(), self.work / "never.mp4", start=start, end=end)
        path = self.work / "dry-review.png"
        result = review_project(self.project(), path, start=0, still=True, dry_run=True)
        self.assertEqual(result["status"], "planned")
        self.assertFalse(path.exists())
        last = review_project(self.project(), self.work / "last.png", start=3.79, still=True)
        self.assertEqual(last["selection"]["end_frame"], 114)

    def test_marker_preview_uses_chronological_index_and_clamps_to_movie(self):
        project = self.project()
        project["markers"] = [{"time": 3.7, "label": "Final hold"},
                              {"time": 0, "label": " Opening "}]
        timeline = inspect_timeline(project)
        self.assertEqual(timeline["markers"], [
            {"index": 1, "time": 0, "label": "Opening", "frame": 0},
            {"index": 2, "time": 3.7, "label": "Final hold", "frame": 111},
        ])
        target = self.work / "marker-preview.mp4"
        result = review_project(project, target, marker=2, width=160)
        self.assertEqual(result["review"]["marker"]["label"], "Final hold")
        self.assertEqual(result["selection"]["start_frame"], 66)
        self.assertEqual(result["selection"]["end_frame"], 114)
        with self.assertRaisesRegex(ValueError, "marker index"):
            review_project(project, target, marker=0)
        with self.assertRaisesRegex(ValueError, "explicit preview range"):
            review_project(project, target, start=0, marker=1)
        project["markers"][0]["time"] = 3.8
        with self.assertRaisesRegex(ValueError, "before the movie ends"):
            inspect_timeline(project)

    def test_grouped_apply_restore_and_relative_paths(self):
        source = self.manifest()
        original = source.read_bytes()
        operations = [{"op": "apply_preset", "target": {"collection": "texts", "key": "label"},
                       "preset": "label-exit-right"},
                      {"op": "set_hold", "target": {"collection": "clips", "key": "hold"},
                       "freeze_at": .8, "duration": 3},
                      {"op": "set_timing", "target": {"collection": "texts", "key": "label"},
                       "values": {"end": 3.8}}]
        plan = self.plan(source, operations)
        result = apply_plan(source, plan, in_place=True)
        self.assertEqual(Path(result["backup"]).read_bytes(), original)
        self.assertEqual(result["manifest_sha256"], digest(source.read_bytes()))
        raw = json.loads(source.read_text())
        self.assertEqual(raw["clips"][1]["freeze_at"], .8)
        self.assertAlmostEqual(raw["texts"][0]["exit"]["duration"], 8/30)
        self.assertFalse(Path(raw["clips"][0]["path"]).is_absolute())
        self.assertEqual(len(result["accepted"]), 3)
        with self.assertRaisesRegex(ValueError, "changed since inspection"):
            apply_plan(source, plan, in_place=True)
        before_restore = source.read_bytes()
        restored = restore_project(source, result["backup"], digest(before_restore))
        self.assertEqual(Path(restored["backup"]).read_bytes(), before_restore)
        self.assertEqual(json.loads(source.read_text())["clips"][1]["freeze_at"], .6)
        # A new destination has correctly rebased media and leaves the input intact.
        unchanged = source.read_bytes()
        fresh_plan = self.plan(source, [{"op": "set_transition", "target": {"collection": "clips", "index": 1},
                                       "value": {"type": "fade", "duration": .2}}])
        output = source.parent / "other" / "edited.json"
        apply_plan(source, fresh_plan, output)
        self.assertEqual(source.read_bytes(), unchanged)
        from video_tools.cli import read_project
        from video_tools.model import validate
        raw, base = read_project(output)
        self.assertEqual(validate(raw, base)["clips"][0]["path"], str(self.video.resolve()))

    def test_invalid_plan_and_dry_run_leave_state_intact(self):
        source = self.manifest()
        original = source.read_bytes()
        plan = self.plan(source, [{"op": "set_hold", "target": {"collection": "clips", "index": 2}, "freeze_at": .7},
                                  {"op": "add_annotation", "value": {"points": [[2, 0], [1, 1]]}}])
        output = source.parent / "bad.json"
        with self.assertRaises(ValueError):
            apply_plan(source, plan, output)
        self.assertEqual(source.read_bytes(), original)
        self.assertFalse(output.exists())
        self.assertEqual(list(source.parent.glob("*.backup-*.json")), [])
        plan["operations"] = plan["operations"][:1]
        result = apply_plan(source, plan, output, dry_run=True)
        self.assertEqual(result["status"], "planned")
        self.assertFalse(output.exists())
        self.assertEqual(source.read_bytes(), original)

    def test_motion_anchor_and_explicit_stretch(self):
        source = self.manifest()
        plan = self.plan(source, [{"op": "apply_preset", "target": {"collection": "clips", "index": 2},
                                  "preset": "camera-zoom-in"},
                                 {"op": "set_timing", "target": {"collection": "clips", "index": 2},
                                  "values": {"duration": 3}, "motion": "stretch"},
                                 {"op": "set_timing", "target": {"collection": "texts", "index": 1},
                                  "values": {"end": 3.8}}])
        result = apply_plan(source, plan, dry_run=True)
        self.assertEqual(result["project"]["clips"][1]["keyframes"][-1]["time"], 3)
        self.assertEqual(result["project"]["texts"][0]["exit"]["duration"], .4)

    def test_writer_lock_and_publication_failure_preserve_project(self):
        source = self.manifest()
        original = source.read_bytes()
        plan = self.plan(source, [{"op": "set_hold", "target": {"collection": "clips", "index": 2}, "freeze_at": .7}])
        errors = []
        def competing_writer():
            try:
                apply_plan(source, plan, in_place=True)
            except ValueError as error:
                errors.append(str(error))
        with lock_manifests([source]):
            thread = threading.Thread(target=competing_writer)
            thread.start()
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
        self.assertTrue(errors)
        with patch("video_tools.manifests.os.replace", side_effect=OSError("simulated publication failure")):
            with self.assertRaises(OSError):
                apply_plan(source, plan, in_place=True)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(len(list(source.parent.glob("project.backup-*.json"))), 1)

    def test_cli_summary_and_source_protection(self):
        source = self.manifest()
        plan = self.plan(source, [{"op": "set_hold", "target": {"collection": "clips", "index": 2}, "freeze_at": .7}])
        path = source.parent / "plan.json"
        path.write_text(json.dumps(plan), encoding="utf-8")
        command = [sys.executable, "-X", "utf8", str(ROOT / "vt.py")]
        result = subprocess.run(command + ["validate", str(source), "--print-json"],
                                capture_output=True, text=True, encoding="utf-8", cwd=self.work)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["results"][0]["status"], "valid")
        result = subprocess.run(command + ["apply", str(source), str(path), "--dry-run", "--print-json"],
                                capture_output=True, text=True, encoding="utf-8", cwd=self.work)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["results"][0]["status"], "planned")
        result = subprocess.run(command + ["frame", str(source), "--at", "1.3", "--width", "160",
                                          "-o", str(source.parent / "cli-frame.png"), "--print-json"],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["results"][0]["selection"]["start_frame"], 39)
        with self.assertRaisesRegex(ValueError, "media asset"):
            write_manifest({"clips": [{"path": str(path), "duration": 1}]}, path, overwrite=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
