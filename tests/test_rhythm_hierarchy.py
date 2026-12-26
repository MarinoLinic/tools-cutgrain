"""Meter, independent transient classes, and frame-aware editorial intent."""
from array import array
import math
import subprocess
import tempfile
from pathlib import Path
import unittest
import wave

from PIL import Image, ImageDraw

from video_tools import engine
from video_tools.recipes import apply_recipe
from video_tools.rhythm import analyze
from video_tools.rhythm_audit import audit
from video_tools.rhythm_frames import check_encoded
from video_tools.rhythm_grid import _pulse_period


class HierarchyTests(unittest.TestCase):
    def test_stable_spectral_subdivision_recovers_the_fast_pulse(self):
        spectral_flux = [math.exp(-((n % 40 - 5) / 2.4) ** 2) for n in range(3200)]
        half_time_only = [math.exp(-((n % 80 - 5) / 2.4) ** 2) for n in range(3200)]
        self.assertEqual(_pulse_period(74.7, spectral_flux, .01), 40)
        self.assertGreater(_pulse_period(74.7, half_time_only, .01), 80)

    def test_real_analysis_separates_bars_beats_and_measured_subbeats_after_a_trim(self):
        sample_rate = 16000
        samples = array('h', [0]) * (sample_rate * 5)
        for start, frequency, level in [
            *((.37 + i * .4, 92, 9000) for i in range(11)),
            (1.37, 2700, 5600), (2.35, 1300, 6200),
        ]:
            offset = round(start * sample_rate)
            for n in range(round(sample_rate * .065)):
                samples[offset + n] += round(level * math.sin(2 * math.pi * n * frequency / sample_rate)
                                             * math.exp(-n / (sample_rate * .016)))
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'grid.wav'
            with wave.open(str(source), 'wb') as output:
                output.setparams((1, 2, sample_rate, 0, 'NONE', 'not compressed'))
                output.writeframes(samples.tobytes())
            r = analyze(source, start=.17, offset=2, duration=3.8, fps=30,
                        grid={'bpm': 150, 'downbeat': 2.2})
        grid = r['hierarchy']
        self.assertEqual((grid['pulse_bpm'], grid['phase']), (150., 'anchored'))
        downbeats = [e for e in grid['events'] if e['kind'] == 'downbeat']
        self.assertEqual([e['frame'] for e in downbeats[:3]], [66, 114, 162])
        self.assertAlmostEqual(downbeats[1]['source_time'], 1.97)
        self.assertTrue(any(e['kind'] == 'beat' and e['frame'] == 78 for e in grid['events']))
        self.assertTrue(any(e['kind'] == 'subbeat' and abs(e['time'] - 3.2) < .03
                            for e in grid['events']))
        for point in grid['events']:
            self.assertEqual(point['snap_time'], point['frame'] / 30)

    def test_audit_checks_cut_midpoint_pulse_peak_and_transition_free_hold(self):
        fps = 30
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'frame.png'
            Image.new('RGB', (96, 64)).save(source)
            project = {
                'canvas': {'fps': fps},
                'clips': [{'path': str(source), 'duration': 40 / fps,
                           'transition': {'type': 'flash-cut', 'duration': 5 / fps}},
                          {'path': str(source), 'duration': 40 / fps}],
                'effects': {'accents': [dict(type='exposure-pulse', start=45 / fps, duration=6 / fps)]},
                'markers': [
                    dict(time=38 / fps, label='Cut leads one frame', rhythm={'action': 'cut', 'offset_frames': -1, 'tolerance_frames': 0}),
                    dict(time=39 / fps, label='Overlap still surrounds the anchor', rhythm={'action': 'hold', 'tolerance_frames': 0}),
                    dict(time=40 / fps, label='Overlap is over', rhythm={'action': 'hold', 'tolerance_frames': 0}),
                    dict(time=47 / fps, label='Pulse peak', rhythm={'action': 'accent', 'phase': 'peak', 'tolerance_frames': 0}),
                    dict(time=47 / fps, label='Pulse starts earlier', rhythm={'action': 'accent', 'tolerance_frames': 0}),
                ],
            }
            analysis = {'fps': fps, 'offset': 0, 'duration': 75 / fps,
                        'hierarchy': {'pulse_bpm': 150, 'events': [{'kind': 'downbeat', 'time': 38 / fps, 'frame': 38}]},
                        'lanes': {'harmonic': {'events': [{'time': 42 / fps, 'frame': 42}]},
                                  'percussive': {'events': [{'time': 37 / fps, 'frame': 37}]}}}
            result = audit(project, analysis)
        self.assertEqual([check['ok'] for check in result['cues']], [True, False, True, True, False])
        self.assertEqual(result['cuts'][0]['frame'], 37)
        self.assertAlmostEqual(result['cuts'][0]['delta_ms'], -33.33)
        self.assertEqual(result['summary']['cuts_by_kind']['downbeat'], 1)
        self.assertEqual(result['cuts'][0]['measured_attacks']['harmonic']['delta_frames'], -5)
        self.assertEqual(result['summary']['measured_attacks'], {
            'harmonic': {'exact': 0, 'within_one_frame': 0},
            'percussive': {'exact': 1, 'within_one_frame': 1},
        })
        self.assertEqual(result['pacing']['median_frames'], 37.5)
        self.assertEqual(result['pacing']['shots'], [
            {'clip': 2, 'start_frame': 37, 'end_frame': 75, 'frames': 38, 'beats': 3.17, 'planned_hold': True},
            {'clip': 1, 'start_frame': 0, 'end_frame': 37, 'frames': 37, 'beats': 3.08, 'planned_hold': False},
        ])

    def test_decoded_check_distinguishes_an_aligned_cut_from_a_shifted_cut(self):
        with tempfile.TemporaryDirectory() as tmp:
            # A downward step must retain its magnitude across unsigned pixels.
            paths = [Path(tmp) / (color + '.png') for color in ('white', 'black')]
            for path in paths:
                Image.new('RGB', (96, 64), path.stem).save(path)
            p = {'canvas': {'width': 96, 'height': 64, 'fps': 30}, 'clips': [
                {'path': str(paths[0]), 'duration': .4, 'transition': {'type': 'cut'}},
                {'path': str(paths[1]), 'duration': .4},
            ]}
            output = Path(tmp) / 'observed.mp4'
            engine.render(p, output)
            authored = check_encoded(output, audit(p))
            p['clips'][0]['duration'] += 2 / 30
            p['clips'][1]['duration'] -= 2 / 30
            shifted = check_encoded(output, audit(p))
        self.assertEqual((authored['frames'], authored['summary']['at_cut']), (24, 1))
        self.assertGreater(authored['cuts'][0]['at_cut_change'], 200)
        self.assertEqual(shifted['summary']['near_cut'], 1)
        self.assertEqual(shifted['cuts'][0]['peak_delta_frames'], -2)

    def test_beat_punch_resolves_quickly_on_short_and_long_clips(self):
        short = apply_recipe({'duration': 6 / 30}, 'clips', 'beat-punch-in')
        long = apply_recipe({'duration': 4}, 'clips', 'beat-punch-out', {'zoom': 1.28, 'x': .64})
        self.assertLessEqual(short['keyframes'][1]['time'], .10)
        self.assertEqual(short['keyframes'][-1]['time'], 6 / 30)
        self.assertAlmostEqual(long['keyframes'][1]['time'], .10)
        self.assertAlmostEqual(long['keyframes'][-1]['time'], .26)
        self.assertEqual([point['x'] for point in long['keyframes']], [.64] * 3)
        self.assertGreater(long['keyframes'][0]['zoom'], long['keyframes'][1]['zoom'])

    def test_zoom_into_cut_reaches_full_zoom_on_the_last_visible_frame(self):
        for rate in (24, 30, 60):
            shot = apply_recipe({'duration': 1}, 'clips', 'zoom-into-cut', {'fps': rate, 'zoom': 1.22})
            opening, start, last = shot['keyframes']
            self.assertEqual((opening['time'], opening['zoom'], opening['ease']), (0, 1, 'hold'))
            self.assertLess(start['time'], last['time'])
            self.assertAlmostEqual(last['time'] * rate, rate - 1)
            self.assertEqual(last['zoom'], 1.22)
        short = apply_recipe({'duration': 2 / 30}, 'clips', 'zoom-into-cut')
        self.assertEqual([point['time'] for point in short['keyframes']], [0, 1 / 30])

    def test_encoded_outgoing_zoom_grows_through_the_cut_without_resetting(self):
        width, height = 160, 96
        with tempfile.TemporaryDirectory() as tmp:
            outgoing = Path(tmp) / 'outgoing.png'
            incoming = Path(tmp) / 'incoming.png'
            target = Path(tmp) / 'zoom.mp4'
            first = Image.new('RGB', (width, height), '#060606')
            ImageDraw.Draw(first).rectangle((60, 33, 99, 62), fill='white')
            first.save(outgoing)
            Image.new('RGB', (width, height), '#262626').save(incoming)
            shot = apply_recipe({'path': str(outgoing), 'duration': .6, 'transition': {'type': 'cut'}},
                                'clips', 'zoom-into-cut', {'zoom': 1.4})
            engine.render({'canvas': {'width': width, 'height': height, 'fps': 30}, 'clips': [shot,
                           {'path': str(incoming), 'duration': .2}]}, target)
            raw = subprocess.check_output([engine.executable('ffmpeg'), '-v', 'error', '-i', str(target),
                                           '-pix_fmt', 'gray', '-threads:v', '1', '-f', 'rawvideo', '-'])
        size = width * height
        areas = [sum(value >= 128 for value in raw[i:i + size]) for i in range(0, len(raw), size)]
        self.assertEqual(len(areas), 24)
        self.assertLess(abs(areas[0] - areas[11]), 25)
        self.assertLess(areas[14], areas[16])
        self.assertLess(areas[16], areas[17])
        self.assertGreater(areas[17], 1.65 * areas[0])
        self.assertEqual(areas[18], 0)


if __name__ == '__main__':
    unittest.main()
