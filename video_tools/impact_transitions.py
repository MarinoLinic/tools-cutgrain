"""Short, frame-addressed transition expressions for rhythmic edits."""

IMPACT_TRANSITIONS = {
    "flash-cut": "White flash cut",
    "glow-cut": "Warm bloom cut",
    "aperture-cut": "Horizon aperture",
    "negative-flash": "Negative flash cut",
    "radial-whip": "Radial zoom whip",
    "negative-whip": "Negative flash into zoom whip",
    "whip-left": "Blurred whip left",
    "whip-right": "Blurred whip right",
    "rgb-tear": "RGB tear",
    "black-stutter": "Black-frame stutter",
    "layered-dissolve": "Layered dissolve",
}

# Reference-native timings in seconds. Other output rates snap to whole frames.
IMPACT_DEFAULTS = {name: frames / 24 for name, frames in (
    ("flash-cut", 4), ("glow-cut", 4), ("aperture-cut", 6), ("negative-flash", 1), ("radial-whip", 8),
    ("negative-whip", 8), ("whip-left", 5), ("whip-right", 5),
    ("rgb-tear", 16), ("black-stutter", 6), ("layered-dissolve", 6),
)}


def _sample(source, x, y):
    return f"if(eq(PLANE,0),{source}0({x},{y}),if(eq(PLANE,1),{source}1({x},{y}),{source}2({x},{y})))"


def _trail(source, coordinates):
    # Select the plane once for the whole trail instead of at every tap.
    planes = ["(" + "+".join(f"{weight}*{source}{plane}({x},{y})" for weight, x, y in coordinates) + ")"
              for plane in (0, 1, 2)]
    return f"if(eq(PLANE,0),{planes[0]},if(eq(PLANE,1),{planes[1]},{planes[2]}))"


def _radial_smear(source):
    # Densely spaced samples keep the long zoom streak continuous on objects
    # with a thin silhouette. The taper retains a readable central subject.
    coordinates = []
    weights = (13, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2)
    total = sum(weights)
    for index, weight in enumerate(weights):
        scale = .09 + .20 * index
        zoom = f"(1+{scale}*ld(2))"
        coordinates.append((weight / total, f"W/2+(X-W/2)/{zoom}", f"H/2+(Y-H/2)/{zoom}"))
    return _trail(source, coordinates)


def _lateral_smear(source, direction):
    # Reflect exposed edges. Outgoing and incoming travel in the same direction.
    orientation = direction if source == "a" else -direction
    coordinates = []
    for shift, weight in ((.46, .06), (.39, .10), (.32, .13), (.25, .17), (.19, .20), (.13, .19), (.07, .15)):
        x = f"X+({orientation * shift})*(W-1)*ld(2)"
        mirror = f"abs(mod(({x})+W-1,2*(W-1))-(W-1))"
        coordinates.append((weight, mirror, "Y"))
    return _trail(source, coordinates)


def impact_expression(kind, frames):
    from . import rust_core
    result = rust_core.call("impact_expression", kind=kind, frames=frames)
    if not rust_core.legacy_needed(result):
        return result
    return _impact_expression_python(kind, frames)


def _impact_expression_python(kind, frames):
    """Return an xfade expression with a cut at the overlap's center frame."""
    middle = frames // 2
    prefix = f"st(0,clip(floor((1-P)*{frames}+0.5),0,{frames}));"
    incoming = f"gte(ld(0),{middle})"
    cut = f"if({incoming},B,A)"
    if kind == "layered-dissolve":
        # Reveal the incoming interior first while the outgoing foreground
        # and outer edges linger. The spatial lead fades to zero at both ends.
        distance = "clip(abs(X/W-0.55)*1.65+abs(Y/H-0.55)*1.05,0,1)"
        progress = f"ld(0)/{frames}"
        weight = f"clip(ld(1)+1.36*ld(1)*(1-ld(1))*(1-2*{distance}),0,1)"
        return f"{prefix}st(1,{progress});st(2,{weight});A+(B-A)*ld(2)*ld(2)*(3-2*ld(2))"
    if kind == "black-stutter":
        dark = "if(eq(PLANE,0),16,128)"
        flashes = (
            f"eq(ld(0),{middle - (2 if frames >= 6 else 1)})+eq(ld(0),{middle + 1})"
            if frames >= 4 else f"eq(ld(0),{middle})"
        )
        return f"{prefix}if({flashes},{dark},{cut})"
    if kind == "negative-flash":
        inverted = f"if(eq(PLANE,0),clip(251-{cut},16,235),clip(256-{cut},16,240))"
        return f"{prefix}if(eq(ld(0),{middle}),{inverted},{cut})"
    if kind == "aperture-cut":
        # On the hit, open a wide slit around a shallow arc in the incoming
        # picture. The outgoing image still reads on the approach and edges.
        distance = "abs(Y/H-(.435+.145*pow(X/W-.46,2)))"
        phase = f"clip((ld(0)-{middle})/{max(1, frames-middle)},0,1)"
        width = ".25+.39*pow(ld(1),.63)"
        reveal = f"if({incoming},clip((({width})-ld(2))/.045+.5,0,1),0)"
        tail = f"if({incoming},pow(1-ld(1),2),.18*pow(ld(0)/{max(1,middle)},2))"
        spark = f".77*({tail})*exp(-pow(ld(2)/.032,2)-pow((X/W-.35)/.58,2))"
        light = "if(eq(PLANE,0),235,if(eq(PLANE,1),146,105))"
        return f"{prefix}st(1,{phase});st(2,{distance});st(3,{reveal});st(4,{spark});(A+(B-A)*ld(3))*(1-ld(4))+({light})*ld(4)"
    # Strength ramps up and releases on opposite sides of the cut. The final
    # endpoint uses the original incoming picture without color or displacement.
    attack = f"ld(0)/{max(1, middle)}"
    release = f"({frames}-ld(0))/{max(1, frames - middle)}"
    prefix += f"st(2,pow(if({incoming},{release},{attack}),1.65));"
    if kind == "flash-cut":
        white = "if(eq(PLANE,0),235,128)"
        alpha = f"0.96*pow(clip(1-abs(ld(0)-{middle})/{max(1.8, frames * .38)},0,1),1.4)"
        smear = f"if(eq(ld(2),0),{cut},if({incoming},{_radial_smear('b')},{_radial_smear('a')}))"
        return f"{prefix}st(2,ld(2)*0.48);st(1,{alpha});{smear}*(1-ld(1))+({white})*ld(1)"
    if kind == "glow-cut":
        # A warm, soft optical center blooms on either side of the hard swap.
        # The outer picture stays recognizable while the light reaches its peak.
        falloff = "exp(-5.5*pow(X/W-0.54,2)-7.0*pow(Y/H-0.46,2))"
        light = "if(eq(PLANE,0),235,if(eq(PLANE,1),88,168))"
        return f"{prefix}st(3,0.78*ld(2)*{falloff});{cut}*(1-ld(3))+({light})*ld(3)"
    if kind in ("radial-whip", "negative-whip"):
        whip = f"if(eq(ld(2),0),{cut},if({incoming},{_radial_smear('b')},{_radial_smear('a')}))"
        if kind == "negative-whip":
            flash = max(0, middle - (2 if frames >= 6 else 1))
            inverted = "if(eq(PLANE,0),clip(251-A,16,235),128)"
            whip = f"if(eq(ld(0),{flash}),{inverted},{whip})"
        return prefix + whip
    if kind in ("whip-left", "whip-right"):
        direction = 1 if kind == "whip-left" else -1
        smear = f"if({incoming},{_lateral_smear('b', direction)},{_lateral_smear('a', direction)})"
        return f"{prefix}if(eq(ld(2),0),{cut},{smear})"
    if kind == "rgb-tear":
        # The source holds clean through the cut's approach. Horizontal tears
        # and offset chroma then pull apart the upper incoming picture first.
        row = "floor(Y*21/H)"
        band = f"(mod({row}+floor(ld(0)*0.5),4)-1.5)"
        region = f"if(lt(Y,0.62*H),1,if(eq(mod({row},7),1),0.75,0.18))"
        split = "if(eq(PLANE,0),0,if(eq(PLANE,1),0.022,-0.028))"
        displaced = f"clip(X+W*ld(2)*{region}*({band}*0.09+{split}),0,W-1)"
        return f"{prefix}if({incoming},{_sample('b', displaced, 'Y')},A)"
    raise ValueError(f"Unknown impact transition: {kind}")
