"""Read-only soundtrack onsets, beat candidates and waveform on the output clock."""
import math
import struct
from array import array
from pathlib import Path
from statistics import median

from . import engine
from .model import number
from .rhythm_grid import classify, validate_grid


MAX_DURATION = 600
MUSIC_RATE = 48000
ANALYSIS_RATE = 8000
HOP = .01
PRE_ROLL = .1
SAMPLES = int(ANALYSIS_RATE * HOP)
BYTES_PER_HOP = SAMPLES * 8 * 2
MIN_PERIOD = 29  # Analysis frames, approximately 207 BPM.
MAX_PERIOD = 120  # 50 BPM.


def _selection(source, start, end, requested, loop):
    info = engine.probe(source)
    if not any(s.get("codec_type") == "audio" for s in info["streams"]):
        raise ValueError("Soundtrack source has no audio stream")
    length = engine.media_duration(info)
    if start >= length:
        raise ValueError("Soundtrack start is beyond the media duration")
    stop = length if end is None else number(end, "source end", start, length)
    if stop - start < 1 / MUSIC_RATE:
        raise ValueError("Soundtrack source selection contains no audio samples")
    if loop and requested is None:
        raise ValueError("Set an analysis duration when looping the soundtrack")
    span = number(stop - start if requested is None else requested, "analysis duration", HOP, MAX_DURATION)
    return stop, span, length


def _decode(source, start, explicit_end, stop, span, loop, audition, runner):
    """Sample the first audio stream after the same input seek used by Music."""
    listening = runner.work / "soundtrack-audition.m4a"
    take = round(span * MUSIC_RATE)
    options = ["-stream_loop", "-1"] if loop and explicit_end is None else []
    options += ["-ss", f"{start:.9f}", "-i", source]
    prepare = f"aresample={MUSIC_RATE},aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=N/SR/TB"
    audio = "[0:a:0]" + prepare
    if explicit_end is not None and stop - start < span:
        section = round((stop - start) * MUSIC_RATE)
        audio += f",atrim=end_sample={section}"
        if loop:
            audio += f",aloop=loop=-1:size={section}"
    audio += f",apad=whole_len={take},atrim=end_sample={take},asetpts=N/SR/TB"
    audio += ",asplit=2[listen][feed]" if audition else "[feed]"
    graph = [audio]
    hop = round(MUSIC_RATE * HOP)
    available = round(min(start, PRE_ROLL) * MUSIC_RATE)
    preroll_hops = (available + hop - 1) // hop
    feed = "feed"
    if available:
        # Seed the band's filters with preceding audio, leaving the actual mix
        # and audition on their existing source seek and output sample clocks.
        seek = max(0, start - available / MUSIC_RATE)
        options += ["-ss", f"{seek:.9f}", "-i", source]
        leading = preroll_hops * hop - available
        graph += [f"[1:a:0]{prepare},apad=whole_len={available},atrim=end_sample={available},"
                  f"adelay={leading}S:all=1,asetpts=N/SR/TB[pre]",
                  "[pre][feed]concat=n=2:v=0:a=1,asetpts=N/SR/TB[continuous]"]
        feed = "continuous"
    spectrum_name = "rhythm-flux.txt"
    spectrum_key = "lavfi.aspectralstats.1.flux"
    graph += [
        f"[{feed}]aresample={ANALYSIS_RATE},asplit=3[wave][bands][spectrum]",
        "[bands]acrossover=split='180 1800':order=2nd[bass][mid][treble]",
        "[wave][bass][mid][treble]join=inputs=4:channel_layout=7.1:"
        "map=0.0-FL|0.1-FR|1.0-FC|1.1-LFE|2.0-BL|2.1-BR|3.0-SL|3.1-SR[analysis]",
        f"[spectrum]highpass=f=350,aspectralstats=win_size={SAMPLES * 4}:overlap=0.75:measure=flux,"
        f"ametadata=mode=print:key={spectrum_key}:file={spectrum_name},anullsink",
    ]
    options += ["-filter_complex", ";".join(graph), "-map", "[analysis]", "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1"]
    if audition:
        options += ["-map", "[listen]", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", listening.resolve()]
    runner.emit("Decoding soundtrack", .03, "Reading the selected soundtrack")
    features = runner.run(options, "Decoding soundtrack", span,
                          read_stdout=lambda stream: _features(stream, span, preroll_hops, runner), cwd=runner.work)
    if len(features[0]) <= preroll_hops or audition and listening.stat().st_size < 64:
        raise ValueError("No audio could be decoded in the selected soundtrack range")
    metadata = runner.work / spectrum_name
    with metadata.open(encoding="utf-8") as stream:
        spectrum = [float(line.partition('=')[2]) for line in stream if line.startswith(spectrum_key + '=')]
    return features, spectrum, listening if audition else None, preroll_hops


def _features(stream, duration, preroll_hops, runner):
    """Stereo band-level rises at 10ms and the original peak envelope."""
    peaks, flux = [], []
    bands = [[], [], []]
    levels = [[], [], []]
    previous = [0., 0., 0.]
    stereo = array("h")
    while block := stream.read(BYTES_PER_HOP):
        if len(peaks) % 200 == 0:
            if runner.cancel.is_set():
                raise engine.Cancelled("Cancelled during soundtrack analysis")
            processed = max(0, len(peaks) - preroll_hops) * HOP
            runner.emit("Decoding soundtrack", .03 + .66 * processed / duration)
        samples = struct.unpack(f"<{len(block) // 2}h", block)
        stereo.extend(sample for offset in range(0, len(samples), 8) for sample in samples[offset:offset + 2])
        wave = samples[0::8] + samples[1::8]
        peaks.append(max(max(wave), -min(wave)) / 32768)
        rises = []
        for band in range(3):
            channel = 2 + band * 2
            values = samples[channel::8] + samples[channel + 1::8]
            rms = math.sqrt(sum(v * v for v in values) / len(values))
            levels[band].append(rms / 32768)
            level = math.log1p(rms / 128)
            rises.append(max(0, level - previous[band]))
            previous[band] = level
        for values, rise in zip(bands, rises):
            values.append(rise)
        flux.append(.48 * rises[0] + .30 * rises[1] + .22 * rises[2])
    return peaks, flux, bands, levels, stereo


def _detect(flux, bass, peaks, sensitivity, preroll_hops):
    if len(flux) < 3 or max(peaks[preroll_hops:], default=0) < .0015:
        return []
    # Normalize against strong events and an adaptive local floor, maintaining
    # headroom for dense, compressed mixes and quieter passages.
    scores = [.7 * flux[i] + .2 * flux[max(0, i - 1)] + .1 * flux[min(len(flux) - 1, i + 1)]
              for i in range(len(flux))]
    ordered = sorted(scores[preroll_hops:])
    reference = max(.08, ordered[int((len(ordered) - 1) * .94)])
    minimum = max(.025, reference * (1.24 - .98 * sensitivity))
    neighborhoods = [median(scores[max(0, i - 35):i + 85]) for i in range(0, len(scores), 50)]
    pending = []
    for i in range(len(scores)):
        floor = max(minimum, neighborhoods[i // 50] * (3.7 - 2.1 * sensitivity))
        following = scores[i + 1] if i + 1 < len(scores) else 0
        if scores[i] < floor or not scores[max(0, i - 1)] <= scores[i] > following:
            continue
        if i == 0 and peaks[2] >= .7 * peaks[0]:
            continue  # A steady bed already present at file entry is not an attack.
        if pending and i - pending[-1] < 8:
            if scores[i] > scores[pending[-1]]:
                pending[-1] = i
        else:
            pending.append(i)
    candidates = []
    for peak in pending:
        # The attack can start before its energy crest (especially a bass hit).
        # Follow its connected rise back at most 30ms for a useful edit cue.
        first = peak
        lead_floor = max(minimum * .55, scores[peak] * .24)
        while first > max(0, peak - 3) and scores[first - 1] >= lead_floor:
            first -= 1
        if first >= preroll_hops:
            candidates.append((first - preroll_hops, scores[peak], bass[peak]))
    if not candidates:
        return []
    attack_levels = sorted(score for _, score, _ in candidates)
    scale = max(.08, attack_levels[round((len(attack_levels) - 1) * .90)])
    return [(i, min(1., score / scale), min(1., low / scale)) for i, score, low in candidates]


def _beat_grid(onsets):
    """Infer a plausible pulse, then follow nearby measured attacks on that pulse."""
    if len(onsets) < 4:
        return None, 0., [], []
    length = onsets[-1][0] + 1
    weights = [.22 + .52 * strength + .26 * low for _, strength, low in onsets]
    pulses = [0.] * length
    for (index, _, _), weight in zip(onsets, weights):
        for distance, level in enumerate((1., .96, .79, .55, .28, .09)):
            for i in {index - distance, index + distance}:
                if 0 <= i < length:
                    pulses[i] = max(pulses[i], weight * level)

    def recurrence(lag):
        available = [(i, weight) for (i, _, _), weight in zip(onsets, weights) if i + lag < length]
        if len(available) < 3:
            return 0.
        supported = sum(weight * pulses[i + lag] for i, weight in available)
        normalization = sum(weight for _, weight in available)
        return supported / normalization * min(1., len(available) / (len(onsets) * .64))

    recurrences = [0.] * MIN_PERIOD + [recurrence(lag) for lag in range(MIN_PERIOD, MAX_PERIOD * 2 + 1)]
    scores = {lag: .76 * recurrences[lag] + .24 * recurrences[2 * lag] - .065 * abs(math.log2(lag / 52))
              for lag in range(MIN_PERIOD, MAX_PERIOD + 1)}
    lag = max(scores, key=scores.get)
    if recurrences[lag] < .28 or scores[lag] < .23:
        return None, 0., [], []

    interval = float(lag)
    if MIN_PERIOD < lag < MAX_PERIOD:
        left, middle, right = (scores[lag - 1], scores[lag], scores[lag + 1])
        if left + right < 2 * middle:
            interval += .5 * (left - right) / (left - 2 * middle + right)

    def follow(first, end):
        chain_scores = weights[first:end]
        links = [-1] * (end - first)
        for i in range(first, end):
            for j in range(i - 1, first - 1, -1):
                distance = onsets[i][0] - onsets[j][0]
                if distance > 3.22 * interval:
                    break
                beats = round(distance / interval)
                tolerance = max(4.5, interval * .13) * math.sqrt(max(beats, 1))
                delta = abs(distance - beats * interval)
                if 1 <= beats <= 3 and delta <= tolerance:
                    score = chain_scores[j - first] + weights[i] - .20 * (beats - 1) - .58 * (delta / tolerance) ** 2
                    if score > chain_scores[i - first]:
                        chain_scores[i - first], links[i - first] = score, j - first
        path = []
        i = max(range(len(chain_scores)), key=chain_scores.__getitem__)
        while i >= 0:
            path.append(i + first)
            i = links[i]
        return list(reversed(path))

    strongest = follow(0, len(onsets))
    if len(strongest) < 4:
        return None, 0., [], []

    def gaps(path):
        return [onsets[b][0] - onsets[a][0] for a, b in zip(path, path[1:])]

    distances = gaps(strongest)
    multiples = [round(distance / interval) for distance in distances]
    estimated = sum(distance for distance, count in zip(distances, multiples) if count == 1)
    single_steps = multiples.count(1)
    interval = estimated / single_steps if single_steps else median(d / n for d, n in zip(distances, multiples))

    # Long pauses and sections can reset the pulse's phase. Follow another
    # credible run on each side without inventing cues through those gaps.
    sections = [strongest]
    remaining = [(0, strongest[0]), (strongest[-1] + 1, len(onsets))]
    while remaining:
        first, end = remaining.pop()
        if end - first < 4:
            continue
        path = follow(first, end)
        if len(path) < 4:
            continue
        interval_count = sum(round(d / interval) for d in gaps(path))
        if (len(path) - 1) / interval_count < .64:
            continue
        sections.append(path)
        remaining.extend(((first, path[0]), (path[-1] + 1, end)))
    step_count = sum(len(path) - 1 for path in sections)
    agreed_periods = sum(max(1, round(d / interval)) for path in sections for d in gaps(path))
    coverage = min(1., step_count / agreed_periods)
    matched_span = sum(onsets[path[-1]][0] - onsets[path[0]][0] for path in sections) / max(1, length - 1 - onsets[0][0])
    points = [onsets[i] for path in sorted(sections, key=lambda part: part[0]) for i in path]
    confidence = min(1., recurrences[lag] * (.6 + .4 * coverage) * (.55 + .45 * matched_span))
    bpm = 60 / (interval * HOP)
    alternatives = []
    for ratio in (.5, 2.):
        other_lag = round(lag / ratio)
        neighbors = [i for i in range(other_lag - 2, other_lag + 3) if i in scores]
        if not neighbors:
            continue
        other = max(neighbors, key=scores.get)
        if recurrences[other] >= .28 and scores[other] >= max(.23, scores[lag] - .13):
            alternatives.append(round(bpm * ratio, 1))
    return round(bpm, 1), round(confidence, 3), points, alternatives


def analyze(source, *, start=0., end=None, offset=0., duration=None, fps=30., loop=False,
            sensitivity=.5, audition=False, grid=None, runner=None):
    """Return measured attacks and optional beat suggestions. No edits are applied."""
    from .rhythm_lanes import HOP as LANE_HOP, analyze_lanes

    source = Path(source).expanduser().resolve()
    start = number(start, "source start", 0, 864000)
    offset = number(offset, "timeline offset", 0, 864000)
    fps = number(fps, "frames per second", 1, 60)
    sensitivity = number(sensitivity, "sensitivity", 0, 1)
    grid = validate_grid(grid)
    if not isinstance(loop, bool):
        raise ValueError("Loop must be true or false")
    stop, span, source_duration = _selection(source, start, end, duration, loop)
    runner = runner or engine.Runner()
    (peaks, flux, bands, levels, stereo), spectrum, listening, preroll_hops = _decode(source, start, end, stop, span, loop, audition, runner)
    runner.emit("Measuring rhythm", .72, "Finding attacks and estimating tempo")
    candidates = _detect(flux, bands[0], peaks, sensitivity, preroll_hops)
    tempo, confidence, beat_candidates, alternatives = _beat_grid(candidates)
    if runner.cancel.is_set():
        raise engine.Cancelled("Cancelled during soundtrack analysis")

    def clock_point(elapsed, strength):
        source_time = start + elapsed
        if loop and source_time >= stop:
            repeat_start = start if end is not None else 0.
            source_time = repeat_start + (source_time - stop) % (stop - repeat_start)
        time = offset + elapsed
        frame = round(time * fps)
        return {"time": round(time, 6), "source_time": round(source_time, 6),
                "frame": frame, "snap_time": frame / fps, "strength": round(strength, 3)}

    def candidate(entry):
        return clock_point(entry[0] * HOP, entry[1])

    def event(elapsed, strength, kind, **details):
        return {**clock_point(elapsed, strength), 'kind': kind, **details}

    hierarchy = classify(bands=bands, spectrum=spectrum, peaks=peaks, origin=preroll_hops, span=span, offset=offset, hop=HOP,
                         legacy_bpm=tempo, legacy_points=beat_candidates, attacks=candidates, grid=grid, event=event)
    def waveform(values, detail_hops=1, hop=HOP):
        def envelope(stride):
            return {"start": offset, "step": round(hop * stride, 6),
                    "peaks": [round(max(values[i:i + stride]), 4) for i in range(0, len(values), stride)]}

        stride = max(detail_hops, math.ceil(len(values) / 1200))
        out = envelope(stride)
        if stride > detail_hops:
            out["detail"] = envelope(detail_hops)
        return out

    band_waveforms = {}
    for name, track in zip(("bass", "mid", "high"), levels):
        values = track[preroll_hops:]
        scale = max(.001, sorted(values)[round((len(values) - 1) * .96)])
        band_waveforms[name] = waveform([min(1., level / scale) for level in values], detail_hops=2)
    def check_cancelled():
        if runner.cancel.is_set():
            raise engine.Cancelled("Cancelled during harmonic and percussion analysis")

    runner.emit("Separating attack lanes", .86, "Comparing sustained pitches with transient attacks")
    lead = preroll_hops * HOP
    separated = analyze_lanes(stereo, ANALYSIS_RATE, lead, span, sensitivity, check_cancelled)
    lanes = {}
    for name, (hits, values) in separated.items():
        cues = [event(i * LANE_HOP - lead, strength, name) for i, strength in hits]
        lanes[name] = {"events": cues, "waveform": waveform(values, detail_hops=2, hop=LANE_HOP)}
    result = {"status": "inspected", "source": str(source), "source_duration": source_duration,
              "start": start, "end": stop, "offset": offset, "duration": span, "fps": fps,
              "loop": loop, "sensitivity": sensitivity, "tempo_bpm": tempo, "confidence": confidence,
              "alternate_tempos_bpm": alternatives,
              "beats": [candidate(entry) for entry in beat_candidates],
              "onsets": [candidate(entry) for entry in candidates],
              "hierarchy": hierarchy, "grid": grid, "lanes": lanes,
              "waveform": waveform(peaks[preroll_hops:]), "band_waveforms": band_waveforms,
              "work_directory": str(runner.work)}
    if listening:
        result.update(files=[str(listening)], bytes=listening.stat().st_size)
    return result
