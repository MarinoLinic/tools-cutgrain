"""Check frame-indexed landmarks exported from an animation scene."""

import json
import math
from pathlib import Path


def gravity_drop(origin, velocity, gravity, ground, age):
    """Position a detached clump and hold it at its first ground contact."""
    x,y = origin
    vx,vy = velocity
    if gravity <= 0 or age < 0:
        raise ValueError("A drop needs positive gravity and a nonnegative age")
    if y >= ground:
        return (x,ground),age
    impact = max(0., (-vy + math.sqrt(max(0., vy*vy + 2*gravity*(ground-y))))/gravity)
    airborne = min(age,impact)
    return (x + vx*airborne, y + vy*airborne + gravity*airborne**2/2), max(0.,age-impact)


def amount(value, label, minimum=0.):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value < minimum):
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


def frame_number(value):
    if type(value) is not int or value < 1:
        raise ValueError("Motion samples use one-based integer frames")
    return value


def read_tracks(tracks):
    if not isinstance(tracks, dict) or not tracks:
        raise ValueError("Provide named motion tracks")
    parsed = {}
    for name, track in tracks.items():
        if not isinstance(track, list) or not track:
            raise ValueError(f"Track {name!r} has no samples")
        clock = {}
        for item in track:
            frame = frame_number(item["frame"])
            point = tuple(amount(v, "coordinate", -math.inf) for v in item["point"])
            if frame in clock or len(point) not in (2, 3):
                raise ValueError(f"Invalid or repeated sample for {name!r} at frame {frame}")
            opacity = amount(item.get("opacity", 1.), "opacity")
            if opacity > 1:
                raise ValueError("Motion sample opacity cannot exceed one")
            clock[frame] = (point, opacity)
        parsed[name] = clock
    return parsed


def samples(tracks, name, frames):
    if name not in tracks:
        raise ValueError(f"Unknown motion track {name!r}")
    track = tracks[name]
    for frame in frames:
        if frame not in track:
            raise ValueError(f"Track {name!r} is missing frame {frame}")
    return [track[frame] for frame in frames]


def check_scene(plan):
    tracks = read_tracks(plan.get("tracks"))
    checks = plan.get("checks")
    if not isinstance(checks, list) or not checks:
        raise ValueError("Provide at least one motion check")
    results = []
    for check in checks:
        kind = check["kind"]
        first,last = frame_number(check["first"]),frame_number(check["last"])
        if not first <= last < first + 20000:
            raise ValueError("Use an ordered range of at most 20,000 frames")
        frames = range(first, last+1)
        name = check["track"]
        points = samples(tracks, name, frames)
        metric = {"contact":"separation","step":"displacement per frame",
                  "fall":"upward displacement per frame","fade":"opacity increase per frame",
                  "opacity-step":"opacity change per frame", "min-opacity":"minimum opacity"}.get(kind)
        limit = amount(check["limit"], "tolerance")
        if kind == "contact":
            target = samples(tracks, check["reference"], frames)
            observed = [math.dist(a,b) for (a,_),(b,_) in zip(points,target,strict=True)]
        elif kind == "step":
            observed = [0.] + [math.dist(a,b) for (a,_),(b,_) in zip(points,points[1:])]
        elif kind in {"fall", "fade"}:
            # A fall in screen coordinates advances down Y. A fade advances
            # toward transparency, with its ending level checked separately.
            values = [point[1] for point,_ in points] if kind == "fall" else [-opacity for _,opacity in points]
            observed = [0.] + [max(0., a-b) for a,b in zip(values,values[1:])]
        elif kind == "opacity-step":
            observed = [0.] + [abs(a-b) for (_,a),(_,b) in zip(points,points[1:])]
        elif kind == "min-opacity":
            if limit > 1:
                raise ValueError("Minimum opacity cannot exceed one")
            if any("opacity" not in item for item in plan["tracks"][name] if first <= item["frame"] <= last):
                raise ValueError("Minimum opacity checks need explicit measured opacity samples")
            observed = [opacity for _,opacity in points]
        else:
            raise ValueError(f"Unknown motion check {kind!r}")
        if kind == "min-opacity":
            distance,frame = min(zip(observed,frames,strict=True),key=lambda sample: sample[0])
            failures = [{"frame":f,"value":round(value,6)}
                        for f,value in zip(frames,observed,strict=True) if value < limit]
        elif kind == "contact" and not check.get("every_frame", False):
            distance,frame = min(zip(observed,frames,strict=True))
            failures = [{"frame":frame,"value":round(distance,6)}] if distance > limit else []
            metric = "closest separation"
        else:
            distance,frame = max(zip(observed,frames,strict=True),key=lambda sample: sample[0])
            failures = [{"frame":f,"value":round(value,6)}
                        for f,value in zip(frames,observed,strict=True) if value > limit]
        if kind == "fade" and "end_opacity" in check:
            ending = amount(check["end_opacity"], "end opacity")
            if ending > 1:
                raise ValueError("Ending opacity cannot exceed one")
            if points[-1][1] > ending:
                failures.append({"frame":last,"value":round(points[-1][1],6),"reason":"opacity at end"})
        if kind == "fall" and "minimum_drop" in check:
            minimum = amount(check["minimum_drop"], "minimum drop")
            actual = points[-1][0][1] - points[0][0][1]
            if actual < minimum:
                failures.append({"frame":last,"value":round(actual,6),"reason":"insufficient descent"})
        results.append({"label":check.get("label",name),"kind":kind,"metric":metric,"first":first,"last":last,
                        "value":round(distance,6),"frame":frame,"limit":limit,"violations":failures})
    return {"status":"violations" if any(row["violations"] for row in results) else "passed",
            "checks":results}


def motion_check(plan_path, output=None):
    plan_path = Path(plan_path).resolve(strict=True)
    report = check_scene(json.loads(plan_path.read_text(encoding="utf-8-sig")))
    if output:
        path = Path(output).resolve()
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open("x",encoding="utf-8") as stream:
            json.dump(report,stream,indent=2)
            stream.write("\n")
        report["files"] = [str(path)]
    return report
