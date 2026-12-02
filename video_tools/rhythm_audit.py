"""Compare an edit's output events with explicitly selected soundtrack cues."""
from statistics import median
from bisect import bisect_left

from .model import number


EXPECTATIONS = ('cut', 'accent', 'hold')


def shot_pacing(cuts, checks, frames, fps, bpm):
    """Measure picture spans between the same transition anchors as the audit."""
    boundaries = [0, *(cut['frame'] for cut in cuts), frames]
    holds = [cue['target_frame'] for cue in checks if cue['action'] == 'hold' and cue['ok']]
    shots = []
    for clip, (start, end) in enumerate(zip(boundaries, boundaries[1:]), 1):
        length = end - start
        shots.append({'clip': clip, 'start_frame': start, 'end_frame': end, 'frames': length,
                      'beats': round(length * bpm / (60 * fps), 2) if bpm else None,
                      'planned_hold': any(start <= cue < end for cue in holds)})
    return {'median_frames': median(shot['frames'] for shot in shots),
            'shots': sorted(shots, key=lambda shot: (-shot['frames'], shot['start_frame']))}


def validate_cue(raw, time, fps, duration):
    if not isinstance(raw, dict) or set(raw) - {'action', 'offset_frames', 'tolerance_frames', 'phase'}:
        raise ValueError('A rhythm cue supports action, offset_frames, tolerance_frames and phase')
    action = raw.get('action')
    if action not in EXPECTATIONS:
        raise ValueError('Rhythm cue action must be cut, accent or hold')
    offset = number(raw.get('offset_frames', 0), 'cue offset frames', -20, 20)
    tolerance = number(raw.get('tolerance_frames', 1), 'cue tolerance frames', 0, 30)
    if not offset.is_integer() or not tolerance.is_integer():
        raise ValueError('Cue offset and tolerance must use whole frames')
    phase = raw.get('phase', 'start')
    if phase not in ('start', 'peak') or action != 'accent' and phase == 'peak':
        raise ValueError('Only timed accent cues can check an effect peak')
    target = round(time * fps) + int(offset)
    if not 0 <= target < round(duration * fps):
        raise ValueError('Rhythm cue target frame must be inside the movie')
    result = dict(action=action, offset_frames=int(offset), tolerance_frames=int(tolerance))
    if action == 'accent':
        result['phase'] = phase
    return result


def audit(raw, analysis=None, base=None):
    """Use the same frame clock as the editor. This measures scheduling."""
    from .inspect import inspect_timeline
    from .timed_effects import peak_frame_offset

    timeline = inspect_timeline(raw, base)
    fps = timeline['fps']
    overlaps = {item['to_clip']: item for item in timeline['transitions']}
    cuts = []
    for incoming in timeline['clips'][1:]:
        index = incoming['index']
        overlap = overlaps.get(index)
        first = incoming['start_frame']
        frame = first + overlap['frames'] // 2 if overlap else first
        cuts.append(dict(from_clip=index - 1, to_clip=index, frame=frame,
                         start_frame=first, end_frame=overlap['end_frame'] if overlap else first,
                         type=overlap['type'] if overlap else 'cut'))
    accents = [dict(frame=item['start_frame'], type=item['type']) for item in timeline['effect_accents']
               if item['strength'] > 0]
    accents += [dict(frame=item['start_frame'], type='overlay') for item in timeline['overlays'] if item['opacity'] > 0]
    peaks = []
    for item in timeline['effect_accents']:
        peak = peak_frame_offset(item['type'], item['frames'])
        if item['strength'] > 0 and peak is not None:
            peaks.append(dict(frame=item['start_frame'] + peak, type=item['type']))

    def nearest(at, points):
        return min(points, key=lambda point: (abs(point['frame'] - at), point['frame']), default=None)

    checks = []
    for marker in timeline['markers']:
        cue = marker.get('rhythm')
        if cue is None:
            continue
        anchor = round(marker['time'] * fps)
        target = anchor + cue['offset_frames']
        radius = cue['tolerance_frames']
        action = cue['action']
        expected = cuts if action != 'accent' else peaks if cue.get('phase') == 'peak' else accents
        candidate = nearest(target, expected)
        delta = candidate['frame'] - target if candidate else None
        matched = delta is not None and abs(delta) <= radius
        if action == 'hold':
            matched = not any(cut['start_frame'] <= target + radius
                              and max(cut['start_frame'], cut['end_frame'] - 1) >= target - radius for cut in cuts)
        checks.append({'index': marker['index'], 'label': marker['label'], 'time': marker['time'],
                       **cue, 'anchor_frame': anchor, 'target_frame': target, 'ok': matched if action == 'hold' else bool(matched),
                       'nearest_frame': candidate['frame'] if candidate else None, 'delta_frames': delta})

    hierarchy = (analysis or {}).get('hierarchy', {})
    events = hierarchy.get('events', [])
    if analysis and fps != analysis['fps']:
        raise ValueError('Analyze the soundtrack at the project frame rate before evaluation')
    counts = {'downbeat': 0, 'beat': 0, 'subbeat': 0, 'syncopation': 0, 'between': 0, 'outside': 0}
    lanes = {name: track['events'] for name, track in (analysis or {}).get('lanes', {}).items()}
    lane_times = {name: [event['time'] for event in points] for name, points in lanes.items()}
    measured_counts = {name: {'exact': 0, 'within_one_frame': 0} for name in lanes}
    for cut in cuts:
        at = cut['frame'] / fps
        in_range = analysis and analysis['offset'] <= at < analysis['offset'] + analysis['duration']
        point = min(events, key=lambda event: abs(event['time'] - at), default=None) if in_range else None
        delta = round(1000 * (at - point['time']), 2) if point else None
        # ±1 frame allows a deliberate one-frame lead. Tighter tolerances are
        # expressed by the explicit cue, which is checked above independently.
        kind = 'outside' if not in_range else point['kind'] if point and abs(delta) <= 1500 / fps else 'between'
        cut.update(time=at, nearest_event=point, delta_ms=delta, kind=kind)
        measured = {}
        if in_range:
            for name, points in lanes.items():
                i = bisect_left(lane_times[name], at)
                hit = min(points[max(0, i - 1):i + 1], key=lambda event: abs(at - event['time']), default=None)
                if hit is None:
                    continue
                frames_away = cut['frame'] - hit['frame']
                measured[name] = {'event': hit, 'delta_ms': round(1000 * (at - hit['time']), 2),
                                  'delta_frames': frames_away}
                measured_counts[name]['exact'] += frames_away == 0
                measured_counts[name]['within_one_frame'] += abs(frames_away) <= 1
        cut['measured_attacks'] = measured
        counts[kind] += 1
    pacing = shot_pacing(cuts, checks, timeline['frames'], fps, hierarchy.get('pulse_bpm'))
    return {'fps': fps, 'duration': timeline['frames'] / fps, 'cuts': cuts, 'cues': checks, 'pacing': pacing,
            'summary': {'cue_count': len(checks), 'cue_matches': sum(cue['ok'] for cue in checks),
                        'cuts_by_kind': counts, 'measured_attacks': measured_counts}}
