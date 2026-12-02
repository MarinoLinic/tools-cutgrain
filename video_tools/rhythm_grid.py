"""Separate the musical pulse, bar starts, and optional measured accents."""
import math
from bisect import bisect_left, bisect_right
from statistics import median

from .model import number


KINDS = ('downbeat', 'beat', 'subbeat', 'syncopation')


def validate_grid(raw):
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) - {'bpm', 'downbeat', 'beats_per_bar'}:
        raise ValueError('Rhythm grid supports bpm, downbeat and beats_per_bar')
    meter = number(raw.get('beats_per_bar', 4), 'beats per bar', 2, 12)
    if not meter.is_integer():
        raise ValueError('Beats per bar must be a whole number')
    return {
        'bpm': number(raw['bpm'], 'pulse tempo', 50, 240) if raw.get('bpm') is not None else None,
        'downbeat': number(raw['downbeat'], 'downbeat time', 0, 864000) if raw.get('downbeat') is not None else None,
        'beats_per_bar': int(meter),
    }


def _normalize(values):
    ordered = sorted(values)
    if not ordered:
        return []
    scale = max(.015, ordered[round((len(ordered) - 1) * .94)])
    return [min(3., value / scale) for value in values]


def _recurrence(values, lag):
    mean = sum(values) / len(values)
    centered = [value - mean for value in values]
    energy = sum(x * x for x in centered)
    if not energy:
        return 0.
    return sum(x * y for x, y in zip(centered[lag:], centered)) / energy


def _pulse_period(legacy_bpm, upper, hop):
    """Allow a fast pulse when upper-band recurrence supports the subdivision."""
    if legacy_bpm is None:
        return None
    original = 60 / (legacy_bpm * hop)
    if legacy_bpm > 115 or len(upper) < 8 * original:
        return original
    # Require repeated evidence. A single short roll or loud fill cannot turn
    # a moderate tempo into double time by itself.
    blocks = [upper[i:i + 640] for i in range(0, len(upper), 640)]
    blocks = [block for block in blocks if len(block) >= 6 * original]
    if not blocks:
        return original
    fast = range(max(25, round(original / 2) - 2), round(original / 2) + 3)
    upper_slow = median(_recurrence(block, round(original)) for block in blocks)
    choices = {lag: median(_recurrence(block, lag) for block in blocks) for lag in fast}
    lag = max(choices, key=choices.get)
    if choices[lag] >= max(.16, .75 * upper_slow):
        return float(lag)
    return original


def _auto_anchor(period, meter, evidence, bass, legacy_points):
    # Correlate multiple positions within the bar. Include a modest weight
    # from the prior beat tracker so one noisy band cannot set the grid phase.
    bar = period * meter
    reference = {point[0] for point in legacy_points}

    def score(phase):
        total = count = 0
        for n in range(math.ceil((len(evidence) - phase) / bar)):
            i = phase + n * bar
            for beat in range(meter):
                j = round(i + beat * period)
                if j >= len(evidence):
                    break
                left, right = max(0, j - 2), j + 3
                strength = max(evidence[left:right])
                total += strength + (.36 * max(bass[left:right]) if beat == 0 else 0)
                total += .08 * any(k in reference for k in range(left, right))
                count += 1
        return total / max(1, count)

    return float(max(range(max(1, round(bar))), key=score))


def classify(*, bands, spectrum, peaks, origin, span, offset, hop, legacy_bpm, legacy_points,
             attacks, grid, event):
    """Use a selected grid when supplied; expose inferred timing separately."""
    settings = validate_grid(grid) or validate_grid({})
    meter, bpm, downbeat = (settings[key] for key in ('beats_per_bar', 'bpm', 'downbeat'))
    if not peaks or max(peaks[origin:], default=0) < .0015:
        return dict(pulse_bpm=None, beats_per_bar=meter, phase='none', events=[])
    bass, mid, high = (_normalize(row[origin:]) for row in bands)
    audio = peaks[origin:]
    upper = [.58 * m + .42 * h for m, h in zip(mid, high)]
    evidence = [.29 * b + .71 * u for b, u in zip(bass, upper)]
    spectral_flux = _normalize(spectrum[origin:]) or upper
    period = 60 / (bpm * hop) if bpm else _pulse_period(legacy_bpm, spectral_flux, hop)
    rows = []
    covered = set()
    attack_positions = [attack[0] for attack in attacks]
    if period:
        anchor = ((downbeat - offset) / hop if downbeat is not None else
                  _auto_anchor(period, meter, evidence, bass, legacy_points))
        first = math.ceil(-anchor / period - 1e-8)
        final = math.ceil((span / hop - anchor) / period - 1e-8)
        for ordinal in range(first, final):
            grid_hop = anchor + ordinal * period
            guess = round(grid_hop)
            # Keep the exact grid after a user anchors it. For an estimated
            # grid, a nearby transient may supply the displayed event time.
            radius = max(2, min(5, round(period * .12)))
            left, right = max(0, guess - radius), min(guess + radius + 1, len(audio))
            if right <= left or max(audio[max(0, left - 8):right + 8], default=0) < .003:
                continue
            best = max(range(left, right), key=lambda i: evidence[i] - .055 * abs(i - guess))
            first_attack = bisect_left(attack_positions, grid_hop - radius)
            last_attack = bisect_right(attack_positions, grid_hop + radius)
            marked = attacks[first_attack:last_attack]
            matched = max(marked, key=lambda hit: hit[1] - .12 * abs(hit[0] - grid_hop) / radius, default=None)
            if matched:
                covered.add(matched[0])
            hit = matched[0] if matched else best
            measured = hit * hop if matched or evidence[best] >= .58 else None
            grid_time = max(0., grid_hop * hop)
            elapsed = measured if downbeat is None and measured is not None else grid_time
            kind = 'downbeat' if ordinal % meter == 0 else 'beat'
            rows.append(event(elapsed, min(1., evidence[best] / 1.8), kind,
                              grid_time=grid_time + offset,
                              attack_time=None if measured is None else measured + offset,
                              beat_in_bar=ordinal % meter + 1))
    else:
        anchor = 0.
    for point, strength, low in attacks:
        if point in covered:
            continue
        elapsed = point * hop
        if not 0 <= elapsed < span:
            continue
        grid_pos = (point - anchor) / period if period else 0.
        phase = grid_pos % 1
        subdivision = round(phase * 4) / 4
        in_grid = bool(period and 0 < subdivision < 1 and abs(phase - subdivision) <= .10)
        kind = 'subbeat' if in_grid else 'syncopation'
        if low >= .48 or bass[point] >= 1.6:
            attack = 'low'
        elif high[point] > 1.25 * mid[point]:
            attack = 'bright'
        else:
            attack = 'mixed'
        rows.append(event(elapsed, strength, kind, attack_time=elapsed + offset, attack=attack))
    rows.sort(key=lambda item: item['time'])
    return dict(pulse_bpm=round(60 / (period * hop), 2) if period else None,
                beats_per_bar=meter, phase=('anchored' if downbeat is not None else 'estimated') if period else 'none',
                events=rows)
