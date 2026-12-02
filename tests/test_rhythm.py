"""Real FFmpeg analysis, audition and timeline clocks for soundtrack review."""
from array import array
import json
import math
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest
import wave
import numpy as np
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image

from video_tools import engine
from video_tools.rhythm import analyze
from video_tools.server import State, make_handler


RATE = 16000


class RhythmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = engine.Runner().work
        cls.beats = [.32 + i * .5 for i in range(9)]
        cls.music = cls.write_sound("stereo-beats.wav", 5.2, cls.beats,
                                    [.57 + i * .5 for i in range(9)], tonal=True)
        cls.bed = cls.write_sound("steady-bed.wav", 2, [], tonal=True)
        cls.irregular_times = [.19, .45, 1.18, 2.19, 2.52, 3.83]
        cls.irregular = cls.write_sound("irregular-attacks.wav", 4, cls.irregular_times)
        cls.loops = cls.write_sound("loop-attacks.wav", 2, [.22, .74, 1.51])
        cls.silence = cls.write_sound("silence.wav", 2, [])

    @classmethod
    def write_sound(cls, name, length, beats, accents=(), tonal=False):
        waveforms = [0.] * round(length * RATE)
        if tonal:
            waveforms = [.034 * math.sin(2 * math.pi * 332 * i / RATE) * min(1, i / (RATE * .3))
                         for i in range(len(waveforms))]
        for times, frequency, volume, decay in ((beats, 103, .83, 47), (accents, 2300, .024, 105)):
            for start in times:
                first = round(start * RATE)
                for i in range(min(len(waveforms) - first, round(.06 * RATE))):
                    elapsed = i / RATE
                    waveforms[first + i] += volume * math.sin(2 * math.pi * frequency * elapsed) * math.exp(-decay * elapsed)
        # Opposite stereo phases prevent analysis that simply sums to mono.
        samples = array("h", (side * int(value * 32767) for value in waveforms for side in (1, -1)))
        target = cls.work / name
        with wave.open(str(target), "wb") as output:
            output.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
            output.writeframes(samples.tobytes())
        return target

    def run_analysis(self, source, **settings):
        return analyze(source, runner=engine.Runner(work_root=self.work), **settings)

    def assert_near_events(self, events, times, field="time"):
        self.assertTrue(events)
        for expected in times:
            self.assertLessEqual(min(abs(entry[field] - expected) for entry in events), .021, (expected, events))

    def test_tonal_stereo_beats_snap_after_source_trim_and_offset(self):
        start, offset, fps = .17, 1.35, 23.976
        result = self.run_analysis(self.music, start=start, end=4.5, offset=offset, fps=fps)
        self.assertAlmostEqual(result["tempo_bpm"], 120, delta=1)
        self.assertGreater(result["confidence"], .42)
        times = [beat for beat in self.beats if beat < 4.5]
        self.assert_near_events(result["beats"], times, "source_time")
        self.assert_near_events(result["beats"], [offset + beat - start for beat in times])
        for beat in result["beats"]:
            self.assertEqual(beat["frame"], round(beat["time"] * fps))
            self.assertEqual(beat["snap_time"], beat["frame"] / fps)
            self.assertEqual(math.floor(beat["snap_time"] * fps + 1e-8), beat["frame"])
        self.assertEqual(result["waveform"]["start"], offset)
        self.assertGreater(max(result["waveform"]["peaks"]), .5)

    def test_irregular_attacks_and_silence_do_not_invent_a_beat(self):
        result = self.run_analysis(self.irregular)
        self.assert_near_events(result["onsets"], self.irregular_times)
        self.assertIsNone(result["tempo_bpm"])
        self.assertFalse(result["beats"])
        result = self.run_analysis(self.silence, duration=3)
        self.assertFalse(result["onsets"])
        self.assertFalse(result["beats"])
        self.assertIsNone(result["tempo_bpm"])
        self.assertEqual(max(result["waveform"]["peaks"]), 0)
        self.assertTrue(all(not lane["events"] for lane in result["lanes"].values()))

    def test_pitched_changes_and_percussion_keep_independent_attack_positions(self):
        samples = np.arange(4 * RATE) / RATE
        mix = np.zeros(samples.size)
        tonal = [.34, .94, 1.54, 2.14, 2.74, 3.34]
        drums = [.62, 1.22, 1.82, 2.42, 3.02, 3.62]
        for i, start in enumerate(tonal):
            selection = (samples >= start) & (samples < start + .26)
            t = samples[selection] - start
            phase = 2 * np.pi * (400 + 42 * i) * t + .15 * np.sin(2 * np.pi * 6 * t)
            envelope = np.minimum(t / .014, 1) * np.minimum((.26 - t) / .036, 1)
            mix[selection] += .35 * envelope * (np.sin(phase) + .36 * np.sin(2 * phase) + .18 * np.sin(3 * phase))
        rng = np.random.default_rng(945)
        for start in drums:
            selection = (samples >= start) & (samples < start + .075)
            t = samples[selection] - start
            mix[selection] += .35 * np.exp(-56 * t) * rng.uniform(-1, 1, len(t))
        source = self.work / "competing-stereo-attacks.wav"
        with wave.open(str(source), "wb") as output:
            output.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
            output.writeframes(np.int16(np.column_stack([mix, -mix]) * 32768).tobytes())
        report = self.run_analysis(source, start=.2, offset=1.1)
        for name, targets in (("harmonic", tonal), ("percussive", drums)):
            lane = report["lanes"][name]
            picks = [event for event in lane["events"] if event["strength"] >= .45]
            self.assertEqual(len(picks), len(targets))
            self.assert_near_events(picks, targets, "source_time")
            for event in picks:
                self.assertAlmostEqual(event["source_time"] + .9, event["time"])
                self.assertEqual(event["frame"], round(event["time"] * 30))
                self.assertEqual(event["kind"], name)

    def test_waveform_detail_retains_ten_millisecond_ranges_without_disk_pcm(self):
        result = self.run_analysis(self.loops, duration=18, loop=True)
        overview = result["waveform"]
        detail = overview["detail"]
        self.assertEqual(detail["step"], .01)
        self.assertEqual(len(detail["peaks"]), 1800)
        self.assertLessEqual(len(overview["peaks"]), 1200)
        self.assertEqual(overview["peaks"][11], max(detail["peaks"][22:24]))
        self.assertEqual(list(Path(result["work_directory"]).glob("*.pcm")), [])

    def test_streaming_decode_can_be_cancelled_during_processing(self):
        cancel = threading.Event()

        def cancel_after_samples(event):
            if event["phase"] == "Decoding soundtrack" and event["progress"] > .03:
                cancel.set()

        runner = engine.Runner(cancel_after_samples, cancel, work_root=self.work)
        with self.assertRaises(engine.Cancelled):
            analyze(self.loops, duration=45, loop=True, audition=True, runner=runner)
        self.assertTrue(cancel.is_set())

    def test_trim_keeps_edge_attacks_and_excludes_preroll(self):
        for start, expected in ((.31, .01), (.32, 0)):
            with self.subTest(start=start):
                result = self.run_analysis(self.music, start=start, duration=.58, audition=True)
                self.assertEqual(result["onsets"][0]["time"], expected)
                self.assertEqual(result["onsets"][0]["source_time"], .32)
                self.assertEqual(len(result["waveform"]["peaks"]), 58)
                self.assertAlmostEqual(engine.media_duration(engine.probe(result["files"][0])), .58, delta=.004)
        clipped_attack = self.run_analysis(self.music, start=.331, duration=.58)
        self.assertTrue(all(onset["time"] > .03 for onset in clipped_attack["onsets"]))
        steady = self.run_analysis(self.bed, start=.75, duration=.9)
        self.assertEqual(steady["onsets"], [])
        self.assertGreater(steady["waveform"]["peaks"][0], .025)

    def test_beat_pulse_resumes_after_gaps_at_the_new_phase(self):
        sections = [[start + i * .5 for i in range(9)] for start in (.31, 8.48, 16.89)]
        expected = sum(sections, [])
        track = self.write_sound("separate-phrases.wav", 22, expected)
        result = self.run_analysis(track)
        self.assertAlmostEqual(result["tempo_bpm"], 120, delta=1)
        self.assertEqual(len(result["beats"]), len(expected))
        self.assert_near_events(result["beats"], expected)
        self.assertTrue(all(min(abs(beat["time"] - time) for time in expected) <= .021 for beat in result["beats"]))

    def test_loops_wrap_source_times_and_pad_nonloop_audio(self):
        a = self.run_analysis(self.loops, start=.5, duration=3.12, loop=True, audition=True)
        self.assert_near_events(a["onsets"], [.24, 1.01, 1.72, 2.24, 3.01])
        self.assertAlmostEqual(a["onsets"][2]["source_time"], .22, delta=.021)
        b = self.run_analysis(self.loops, start=.5, end=1.2, duration=2.6, loop=True)
        self.assert_near_events(b["onsets"], [.24, .94, 1.64, 2.34])
        for entry in b["onsets"]:
            self.assertAlmostEqual(entry["source_time"], .74, delta=.021)
        c = self.run_analysis(self.loops, start=.5, duration=3.12, audition=True)
        self.assert_near_events(c["onsets"], [.24, 1.01])
        self.assertEqual(max(c["waveform"]["peaks"][-50:]), 0)
        for result in (a, c):
            info = engine.probe(result["files"][0])
            self.assertEqual(info["streams"][0]["codec_name"], "aac")
            self.assertAlmostEqual(engine.media_duration(info), result["duration"], delta=.004)

    def test_compressed_loop_cues_match_audition_and_editor_export(self):
        source = self.work / "aac-loop.m4a"
        ffmpeg = engine.executable("ffmpeg")
        subprocess.run([ffmpeg, "-v", "error", "-i", str(self.loops), "-c:a", "aac", str(source)],
                       check=True, capture_output=True)
        cover = self.work / "aac-cover.png"
        Image.new("RGB", (128, 128), "black").save(cover)
        movie = self.work / "aac-mixed.mp4"
        settings = {"canvas": {"width": 128, "height": 128, "fps": 25},
                    "clips": [{"path": str(cover), "duration": 3.12}],
                    "music": {"path": str(source), "start": .5, "loop": True, "volume": 1,
                              "fade_in": 0, "fade_out": 0}}
        engine.render(settings, movie, runner=engine.Runner(work_root=self.work))
        result = self.run_analysis(source, start=.5, duration=3.12, loop=True, audition=True)
        self.assertEqual(len(result["onsets"]), 5)
        decoded_onsets = []
        for path in (movie, result["files"][0]):
            decoded = array("h")
            decoded.frombytes(subprocess.check_output([ffmpeg, "-v", "error", "-i", str(path), "-vn",
                                                       "-ac", "2", "-ar", "48000", "-f", "s16le", "-"]))
            hop = 480  # 5ms, stereo.
            rms = [sum(v * v for v in decoded[i:i + hop]) / hop for i in range(0, len(decoded), hop)]
            attacks = [i * .005 for i in range(1, len(rms)) if rms[i - 1] < 1_000_000 <= rms[i]]
            self.assertEqual(len(attacks), 5)
            self.assert_near_events(result["onsets"], attacks)
            decoded_onsets.append(attacks)
        for exported, listened in zip(*decoded_onsets):
            self.assertAlmostEqual(exported, listened, delta=.005)

    def test_cli_report_and_previous_revision_are_preserved(self):
        target = self.work / "beat-report.json"
        command = [sys.executable, "-X", "utf8", str(Path(__file__).resolve().parents[1] / "vt.py"),
                   "rhythm", str(self.music), "--fps", "24", "-o", str(target), "--print-json"]
        first = subprocess.run(command, check=True, capture_output=True, encoding="utf-8")
        self.assertEqual(json.loads(first.stdout)["results"][0]["status"], "saved")
        pristine = target.read_bytes()
        rejected = subprocess.run(command, capture_output=True, encoding="utf-8")
        self.assertEqual(rejected.returncode, 1)
        self.assertEqual(target.read_bytes(), pristine)
        updated = subprocess.run(command + ["--overwrite", "--start", ".3"], check=True,
                                 capture_output=True, encoding="utf-8")
        report = json.loads(updated.stdout)["results"][0]
        self.assertEqual(Path(report["backup"]).read_bytes(), pristine)
        self.assertEqual(json.loads(target.read_bytes())["start"], .3)

    def test_open_project_probes_repeated_sources_once_per_request(self):
        still = self.work / "repeated-source.png"
        Image.new("RGB", (128, 72), (40, 65, 81)).save(still)
        manifest = self.work / "open-repeated.json"
        project = {"clips": [{"path": str(still), "duration": 1, "transition": {"type": "cut"}} for _ in range(8)],
                   "overlays": [{"path": str(still), "start": .5, "end": 1.2}],
                   "music": {"path": str(self.music)}, "export": {"audio_bitrate": 320}}
        manifest.write_text(json.dumps(project), encoding="utf-8")
        app = State(manifest)
        with ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app)) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            endpoint = f"http://127.0.0.1:{server.server_port}/api/load"
            try:
                request = Request(endpoint, data=json.dumps({"path": str(manifest)}).encode(),
                                  headers={"X-VT-Token": app.token})
                with patch.object(engine, "probe", wraps=engine.probe) as probe:
                    for expected in (2, 4):
                        with urlopen(request, timeout=15) as response:
                            loaded = json.load(response)
                        self.assertEqual(probe.call_count, expected)
                        self.assertEqual(len(loaded["items"]), 8)
                        self.assertEqual({item["id"] for item in loaded["items"]}, {loaded["overlays"][0]["id"]})
                        self.assertEqual(loaded["project"]["export"]["audio_bitrate"], 320)
            finally:
                server.shutdown()
                worker.join()

    def test_authenticated_job_serves_registered_audition(self):
        app = State()
        with ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app)) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            base = f"http://127.0.0.1:{server.server_port}"

            def request(route, payload=None, token=app.token, headers=None):
                request_headers = {"X-VT-Token": token, **(headers or {})}
                data = json.dumps(payload).encode() if payload is not None else None
                return urlopen(Request(base + route, data=data, headers=request_headers), timeout=5)

            def run_job(payload):
                with request("/api/start", payload) as response:
                    key = json.load(response)["id"]
                deadline = time.monotonic() + 12
                while time.monotonic() < deadline:
                    with request("/api/job?id=" + key) as response:
                        job = json.load(response)
                    if job["status"] not in ("queued", "running"):
                        return job
                    time.sleep(.04)
                self.fail("Rhythm job did not finish")

            try:
                with self.assertRaises(HTTPError) as denied:
                    request("/api/start", {"kind": "rhythm"}, token="wrong-token")
                self.assertEqual(denied.exception.code, 403)
                denied.exception.close()
                self.assertEqual(run_job({"kind": "rhythm", "source": str(self.music)})["status"], "failed")
                item = app.item(self.music)
                done = run_job({"kind": "rhythm", "source_id": item["id"], "start": .1, "duration": 2.6})
                self.assertEqual(done["status"], "complete", done["error"])
                with request("/media?id=" + done["result"]["id"], headers={"Range": "bytes=0-31"}) as preview:
                    self.assertEqual(preview.status, 206)
                    self.assertIn(b"ftyp", preview.read())
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    unittest.main()
