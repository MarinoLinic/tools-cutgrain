"""Separate sustained pitched energy and transients for editorial cue finding."""

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view


LANES = ("harmonic", "percussive")
HOP = .005
WINDOW = 512
FFT = 1024


def _novelty(spectrum, suppress_vibrato):
    log = np.log1p(spectrum * 28)
    if suppress_vibrato:
        # A nearby frequency is still the same note when a string bends or vibrates.
        nearby = np.pad(log, ((0, 0), (1, 1)), mode="edge")
        previous = sliding_window_view(nearby, 3, axis=1).max(axis=-1)
    else:
        previous = log
    change = np.maximum(0, log[2:] - previous[:-2])
    strength = change.mean(axis=1)
    return np.pad(strength, (2, 0))


def _events(scores, start, stop, sensitivity, harmonic):
    active = scores[start:stop]
    scale = float(np.quantile(active, .95))
    if scale < .00004:
        return []
    floor = max(.000045, scale * .075)
    # Look a short distance to each side. Adjacent spectral peaks within a
    # single 60 ms attack should contribute only one cue.
    radius = round((.056 if harmonic else .038) / HOP)
    padded = np.pad(scores, radius)
    maximum = sliding_window_view(padded, 2 * radius + 1).max(axis=-1)
    maxima = np.flatnonzero((scores == maximum) & (scores > floor))
    result = []
    for peak in maxima:
        if not start <= peak < stop or peak < 3 or scores[peak] == scores[peak - 1]:
            continue
        context = scores[max(0, peak - 200):peak + 201]
        local = float(np.quantile(context, .92))
        density = float(np.median(context))
        rise = local - density
        if scores[peak] < max(floor, density + max(scale * .035, rise * (1.58 - sensitivity))):
            continue
        first = peak
        threshold = scores[peak] * .46
        while first > max(start, peak - 4) and scores[first - 1] > threshold:
            first -= 1
        # A centered window detects a rise slightly early. The short,
        # two-step difference also centers the comparison one hop earlier.
        heard = max(start, first + 2)
        if heard < stop:
            local_peak = max(floor, float(np.quantile(context, .985)))
            result.append((int(heard), min(1., float(scores[peak]) / (1.27 * local_peak))))
    return result


def analyze_lanes(samples, rate, preroll, span, sensitivity, cancelled):
    """Return raw measured events and normalized envelopes for both lanes."""
    data = np.frombuffer(samples, dtype=np.int16).reshape(-1, 2).astype(np.float32) / 32768
    step = round(rate * HOP)
    start = round(preroll / HOP)
    stop = start + round(span / HOP)
    if len(data) < step * 3 or np.max(np.abs(data)) < .0015:
        return {name: ([], []) for name in LANES}
    data = np.pad(data, ((WINDOW // 2, WINDOW // 2), (0, 0)), mode="edge")
    frames = sliding_window_view(data, WINDOW, axis=0)[::step][:stop]
    window = np.hanning(WINDOW).astype(np.float32)
    frequencies = np.fft.rfftfreq(FFT, 1 / rate)
    # Keep the electric bass out of the pitched lead lane. The separate
    # percussive lane still includes low broadband impact energy.
    harmonic_band = (frequencies >= 225) & (frequencies <= 3500)
    percussion_band = (frequencies >= 55) & (frequencies <= 3600)
    reach = 19
    scores = {name: [] for name in LANES}
    for first in range(0, len(frames), 384):
        cancelled()
        last = min(len(frames), first + 384)
        left, right = max(0, first - reach - 2), min(len(frames), last + reach)
        stereo = np.abs(np.fft.rfft(frames[left:right] * window, FFT)).astype(np.float32)
        power = np.sqrt(np.mean(stereo ** 2, axis=1)) / 24
        time_padded = np.pad(power, ((reach, reach), (0, 0)), mode="edge")
        tone = np.median(sliding_window_view(time_padded, 2 * reach + 1, axis=0), axis=-1)
        freq_padded = np.pad(power, ((0, 0), (8, 8)), mode="edge")
        pulse = np.median(sliding_window_view(freq_padded, 17, axis=1), axis=-1)
        denominator = tone ** 2 + pulse ** 2 + 1e-10
        masks = (tone ** 2 / denominator, pulse ** 2 / denominator)
        for name, mask, band in zip(LANES, masks, (harmonic_band, percussion_band), strict=True):
            curve = _novelty((power * mask)[:, band], name == "harmonic")
            scores[name].append(curve[first - left:last - left])

    lanes = {}
    for name in LANES:
        curve = np.concatenate(scores[name])
        curve = np.convolve(curve, [.16, .68, .16], mode="same")
        audible = curve[start:stop]
        scale = max(.00004, float(np.quantile(audible, .99)))
        envelope = np.minimum(1, audible / scale).tolist()
        lanes[name] = (_events(curve, start, min(stop, len(curve)), sensitivity, name == "harmonic"), envelope)
    return lanes
