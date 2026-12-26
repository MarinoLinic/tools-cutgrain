"""Measure decoded picture changes near the planned cut frames."""
import math
from statistics import median

import numpy as np

from . import engine
from .media_review import read_video


SAMPLE_WIDTH = 112
SAMPLE_HEIGHT = 64
MAX_CUT_REVIEW_SECONDS = 600


def _picture_changes(stream, frames, runner):
    size = SAMPLE_WIDTH * SAMPLE_HEIGHT
    previous = np.frombuffer(stream.read(size), dtype=np.uint8)
    if len(previous) != size:
        raise ValueError('The export contains no complete decoded video frame')
    changes = [0.]
    delta = np.empty(size, dtype=np.int16)
    while block := stream.read(size):
        if len(block) != size:
            raise ValueError('The decoded export ends in an incomplete frame')
        if len(changes) >= frames:
            raise ValueError('The rendered file contains more frames than the project')
        if len(changes) % 120 == 0:
            runner.emit('Checking rendered picture', .04 + .91 * len(changes) / frames)
        current = np.frombuffer(block, dtype=np.uint8)
        # Widen before subtraction so cuts from light to dark cannot wrap.
        np.subtract(current, previous, dtype=np.int16, out=delta)
        np.abs(delta, out=delta)
        changes.append(int(delta.sum()) / size)
        previous = current
    return changes


def check_encoded(source, edit, *, runner=None):
    """Use zero-based decoded frames; transitions are tested over their span."""
    video = read_video(source)
    fps, length = edit['fps'], edit['duration']
    frames = round(fps * length)
    if length > MAX_CUT_REVIEW_SECONDS:
        raise ValueError('The decoded cut check supports exports up to ten minutes')
    if (not math.isclose(video.rate, fps, rel_tol=5e-6) or abs(video.duration - length) > .5 / fps
            or video.count is not None and video.count != frames):
        raise ValueError('The rendered file must match the project frame rate and duration')
    runner = runner or engine.Runner()
    runner.emit('Checking rendered picture', .03, 'Decoding each output frame in order')
    changes = runner.run(['-xerror', '-i', video.path, '-map', '0:V:0', '-an', '-fps_mode', 'passthrough',
                          '-vf', f'scale={SAMPLE_WIDTH}:{SAMPLE_HEIGHT}:flags=area,format=gray',
                          '-pix_fmt', 'gray', '-threads:v', 1, '-f', 'rawvideo', '-'],
                         'Decoding rendered picture', length,
                         read_stdout=lambda stream: _picture_changes(stream, frames, runner))
    if len(changes) != frames:
        raise ValueError(f'Expected {frames} decoded video frames and counted {len(changes)}')

    samples = []
    for cut in edit['cuts']:
        planned, left, right = cut['frame'], cut['start_frame'], cut['end_frame']
        hard_cut = cut['type'] == 'cut'
        first = max(1, left - 3 if hard_cut else left)
        last = min(frames - 1, right + 3 if hard_cut else right)
        peak = max(range(first, last + 1), key=lambda i: (changes[i], -abs(i - planned)))
        context = changes[max(1, first - 8):first] + changes[last + 1:last + 9]
        threshold = max(4., 1.8 * median(context) if context else 4.)
        if changes[peak] < threshold:
            status = 'subtle'
        elif not hard_cut:
            status = 'in_transition'
        elif changes[planned] >= .86 * changes[peak]:
            status = 'at_cut'
        else:
            status = 'near_cut'
        samples.append({'from_clip': cut['from_clip'], 'to_clip': cut['to_clip'], 'type': cut['type'],
                        'status': status, 'planned_frame': planned, 'peak_frame': peak,
                        'peak_delta_frames': peak - planned, 'at_cut_change': round(changes[planned], 3),
                        'peak_change': round(changes[peak], 3), 'background_change': round(median(context), 3) if context else 0.})
    totals = {status: sum(s['status'] == status for s in samples)
              for status in ('at_cut', 'in_transition', 'near_cut', 'subtle')}
    return {'source': str(video.path), 'fps': fps, 'duration': length, 'frames': frames, 'cuts': samples,
            'summary': totals, 'measurement': 'Mean absolute grayscale change from the preceding decoded frame, on a 0–255 scale.'}
