"""Numeric keyframes only; no user-supplied filter expressions."""
from .model import number

EASINGS = ("linear", "smooth", "fast", "ease-in", "ease-out", "reference-in", "reference-out", "hold")
# Normalized screen-space samples from the ELYTRON/COLEOPTERA label change.
# These reproduce one measured move; they are not an Adobe Bezier importer.
REFERENCE_CURVES = {
    "reference-out": [(0,0),(.125,.007),(.25,.028),(.375,.061),(.5,.116),(.625,.198),(.75,.325),(.875,.560),(1,1)],
    "reference-in": [(0,0),(1/6,.295),(2/6,.707),(.5,.885),(4/6,.966),(5/6,.996),(1,1)],
}


def easing_value(u, mode):
    u=max(0,min(1,u))
    if mode in REFERENCE_CURVES:
        for (x,a),(y,b) in zip(REFERENCE_CURVES[mode],REFERENCE_CURVES[mode][1:]):
            if u<=y:return a+(b-a)*(u-x)/(y-x)
        return 1
    if mode=="smooth":return u*u*(3-2*u)
    if mode=="fast":return 4*u**3 if u<.5 else 1-(-2*u+2)**3/2
    if mode=="ease-in":return u**3
    if mode=="ease-out":return 1-(1-u)**3
    return u


def easing(u, mode):
    if mode in REFERENCE_CURVES:
        expr="1"
        points=REFERENCE_CURVES[mode]
        for (x,a),(y,b) in reversed(list(zip(points,points[1:]))):
            expr=f"if(lt({u},{y}),{a}+{(b-a)/(y-x)}*(({u})-{x}),{expr})"
        return expr
    if mode == "smooth":
        return f"(({u})*({u})*(3-2*({u})))"
    if mode == "fast":
        return f"if(lt({u},0.5),4*pow({u},3),1-pow(-2*({u})+2,3)/2)"
    if mode == "ease-in":
        return f"pow({u},3)"
    if mode == "ease-out":
        return f"(1-pow(1-({u}),3))"
    return u


def keyframes(raw, defaults, bounds, length):
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 64:
        raise ValueError("keyframes must be a list of at most 64 points")
    result, previous = [], dict(defaults)
    for point in raw:
        if not isinstance(point, dict) or set(point) - (set(defaults) | {"time", "ease"}):
            raise ValueError("Unknown keyframe field")
        at = number(point.get("time"), "keyframe time", 0, length)
        if result and at <= result[-1]["time"]:
            raise ValueError("Keyframe times must increase strictly")
        if point.get("ease", "linear") not in EASINGS:
            raise ValueError("Unknown keyframe easing")
        values = {k: number(point.get(k, previous[k]), k, *bounds[k]) for k in defaults}
        result.append({"time": at, "ease": point.get("ease", "linear"), **values})
        previous = values
    if result and result[0]["time"] > 0:
        result.insert(0, {"time": 0, "ease": "linear", **defaults})
    return result


def expression(points, key, clock, default):
    if not points:
        return str(default)
    expr = str(points[-1][key])
    for left, right in reversed(list(zip(points, points[1:]))):
        u = f"clip((({clock})-{left['time']})/{right['time']-left['time']},0,1)"
        u = easing(u, left["ease"])
        value = str(left[key]) if left["ease"] == "hold" else f"({left[key]}+({right[key]-left[key]})*({u}))"
        expr = f"if(lt({clock},{right['time']}),{value},{expr})"
    return expr


def fly_motion(raw, length, fps):
    if raw is None:
        raw = {"type": "none"}
    if not isinstance(raw, dict) or set(raw) - {"type", "duration", "ease", "travel"}:
        raise ValueError("Entrance/exit supports type, duration, ease and travel")
    kind=raw.get("type", "none")
    if kind not in ("none", "left", "right", "top", "bottom"):
        raise ValueError("Movement direction must be none, left, right, top or bottom")
    mode=raw.get("ease", "smooth")
    if mode not in EASINGS[:-1]:
        raise ValueError("Unknown movement easing")
    seconds=number(raw.get("duration", .48), "movement duration", .01, 10)
    seconds=round(seconds*fps)/fps
    if kind!="none" and (seconds < 1/fps or seconds > length+1e-6):
        raise ValueError("Movement must last at least one frame and fit inside the overlay")
    result = {"type": kind, "duration": seconds, "ease": mode}
    if "travel" in raw:
        result["travel"] = number(raw["travel"], "movement travel", .001, 4)
    return result


def fly_position(base, move_in, move_out, axis, clock, length):
    """Move the entire overlay beyond the canvas, including at full-frame width."""
    result=base
    dimension,extent=("W","w") if axis=="x" else ("H","h")
    negative,positive=("left","right") if axis=="x" else ("top","bottom")
    for motion, entering in ((move_in,True),(move_out,False)):
        if motion["type"] not in (negative,positive):
            continue
        d=motion["duration"]
        u=f"clip(({clock})/{d},0,1)" if entering else f"clip((({clock})-{length-d})/{d},0,1)"
        p=easing(u,motion["ease"])
        amount=f"(1-({p}))" if entering else f"({p})"
        # One extra pixel guarantees no sliver remains at the canvas edge.
        if "travel" in motion:
            travel = motion["travel"] * (-1 if motion["type"] == negative else 1)
            displacement = f"{dimension}*({travel})"
        else:
            edge = f"(-{extent}-1)" if motion["type"] == negative else f"({dimension}+1)"
            displacement = f"({edge})-({base})"
        result = f"({result})+({displacement})*({amount})"
    return result


def push_expression(kind, mode):
    from . import rust_core
    result = rust_core.call("push", kind=kind, ease=mode)
    if not rust_core.legacy_needed(result):
        return result
    return _push_expression_python(kind, mode)


def _push_expression_python(kind, mode):
    """Directional full-frame push with adjustable temporal easing."""
    u=easing("(1-P)",mode)
    horizontal=kind in ("pushleft","pushright")
    negative=kind in ("pushleft","pushup")
    coord,other,extent=("X","Y","W") if horizontal else ("Y","X","H")
    pos=f"({coord}+{extent}*({u}))" if negative else f"({coord}-{extent}*({u}))"
    wrapped=f"({pos}-{extent})" if negative else f"({pos}+{extent})"
    def sample(source,position):
        x,y=(position,other) if horizontal else (other,position)
        return f"if(eq(PLANE,0),{source}0({x},{y}),if(eq(PLANE,1),{source}1({x},{y}),{source}2({x},{y})))"
    condition=f"lt({pos},{extent})" if negative else f"gte({pos},0)"
    return f"if({condition},{sample('a',pos)},{sample('b',wrapped)})"


def impulse_transition_expression(kind):
    from . import rust_core
    result = rust_core.call("impulse", kind=kind)
    if not rust_core.legacy_needed(result):
        return result
    return _impulse_transition_expression_python(kind)


def _impulse_transition_expression_python(kind):
    """Independent visual approximations from the exported Impulse Note frames."""
    if kind == "impulse-light-leak":
        # A bright green diagonal moves into cool blue before the veil recedes.
        # xfade works in YUV for the project's staged video.
        return (
            "st(0,1-P);"
            "st(1,clip((ld(0)-0.30)/0.40,0,1));"
            "st(2,clip(1-2.4*abs(ld(0)-0.5),0,1)"
            "*(0.45+0.47*clip(1.18-X/W-0.5*Y/H+0.6*ld(0),0,1)));"
            "st(3,A*(1-ld(1))+B*ld(1));"
            "st(4,if(eq(PLANE,0),228,if(eq(PLANE,1),60+130*ld(1),78)));"
            "ld(3)+(ld(4)-ld(3))*ld(2)"
        )
    if kind == "impulse-wrapped-zoom":
        # Magnify around center, then carry the outgoing frame around both
        # sides briefly as the incoming frame takes the center.
        def sample(x, y):
            return f"if(eq(PLANE,0),a0({x},{y}),if(eq(PLANE,1),a1({x},{y}),a2({x},{y})))"

        zoomed = sample("W/2+(X-W/2)/(1+2.8*ld(0))", "H/2+(Y-H/2)/(1+2.8*ld(0))")
        wrapped = sample("mod(X+W/2,W)", "H/2+(Y-H/2)/(1+ld(1))")
        return (
            "st(0,1-P);st(1,clip(1-2*ld(0),0,1));"
            "st(2,clip((abs(2*X/W-1)-(2*ld(0)-1))/0.3,0,1)"
            "*clip(1-(ld(0)-0.5)/0.34,0,1));"
            f"if(lt(ld(0),0.5),{zoomed},B+({wrapped}-B)*ld(2))"
        )
    raise ValueError(f"Unknown Impulse Note transition: {kind}")


def crop_filter(crop):
    if not crop:
        return ""
    return f"crop=w=iw*{crop['width']}:h=ih*{crop['height']}:x=iw*{crop['x']}:y=ih*{crop['y']},"
