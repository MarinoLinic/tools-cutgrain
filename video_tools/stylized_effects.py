"""Image treatments for printed, electronic, and optical material."""

import math

PLANES = ("lum", "cb", "cr")


def grade_filter(expression):
    return "geq=" + ":".join(f"{plane}='{expression(plane)}'" for plane in PLANES)


def _luminance(plane, dx="0", dy="0"):
    # Chroma expressions use their own plane coordinates. Sample luma from
    # the corresponding full-resolution position before comparing channels.
    x, y = ("X", "Y") if plane == "lum" else ("X/SW", "Y/SH")
    return f"lum({x}+({dx}),{y}+({dy}))"


def _screen_print(plane):
    if plane != "lum":
        tint = 117 if plane == "cb" else 138
        return f".28*{plane}(X,Y)+.72*{tint}"
    # Rotate the dot screen. The dot radius encodes ink coverage, and the
    # source image remains under the screen for readable fine detail.
    return (
        "st(0,max(3,W*.0058));st(1,lum(X,Y));"
        "st(2,mod((.866*X+.5*Y)/ld(0),1)-.5);"
        "st(3,mod((.866*Y-.5*X)/ld(0)+W,1)-.5);"
        "st(4,sqrt(clip((229-ld(1))/211,0,1))*.68);"
        "st(5,clip((ld(4)-hypot(ld(2),ld(3)))*6+.5,0,1));"
        ".37*ld(1)+.63*(225-188*ld(5))"
    )


def _phosphor(plane):
    level = f"clip(({_luminance(plane)}-22)/208,0,1)"
    if plane == "lum":
        scan = "1-.23*pow(.5+.5*cos(2*PI*Y/max(2,H*.0043)),2)"
        return f"17+216*pow({level},.86)*({scan})"
    target = 114 if plane == "cb" else 97
    return f"128+({target}-128)*pow({level},.8)"


def _halation(plane):
    # Scatter the bright parts of the image. Excluding the center tap makes
    # the orange-red spill visible just outside a light without fogging blacks.
    radius = "W/SW*.008"
    taps = ((1, 0), (-1, 0), (0, 1), (0, -1), (.68, .68), (-.68, -.68))
    samples = (_luminance(plane, f"{x}*{radius}", f"{y}*{radius}") for x, y in taps)
    scattered = "+".join(f"clip(({point}-148)/85,0,1)" for point in samples)
    state = f"st(0,({scattered})/6);"
    original = f"{plane}(X,Y)"
    if plane == "lum":
        return state + f"{original}+max(0,235-{original})*.58*ld(0)"
    tint = 85 if plane == "cb" else 184
    return state + f"{original}+({tint}-{original})*.63*ld(0)"


LOOKS = {
    "screen-print": ("Ink halftone", _screen_print),
    "phosphor": ("Phosphor monitor", _phosphor),
    "halation": ("Warm halation", _halation),
}


def look_filter(kind):
    return grade_filter(LOOKS[kind][1])


def film_burn(plane):
    # The irregular leak first appears at the edge, then pushes warm light
    # across the frame. Its holes retain picture structure through the flash.
    edge = "X/W+.10*sin(Y/H*14-ld(2)*7)+.05*sin(Y/H*36+N*.41)"
    sweep = f"1-(1.27*ld(2)-.14)+({edge})"
    veil = f"ld(0)*clip(1.2-({sweep}),0,1)*(.74+.22*sin(12*X/W+Y/H*7))"
    target = {"lum": 235, "cb": 80, "cr": 182}[plane]
    original = f"{plane}(X,Y)"
    return f"{original}+({target}-{original})*clip({veil},0,.94)"


def luminous_edges(plane):
    # Estimate two luma gradients. Blend cyan only where the structure
    # produces a strong edge, leaving the middle of the subject legible.
    radius = "max(1,W/SW*.00235)"
    left, right = (_luminance(plane, f"{sign}*{radius}") for sign in (-1, 1))
    up, down = (_luminance(plane, dy=f"{sign}*{radius}") for sign in (-1, 1))
    alpha = f"ld(0)*clip((abs({right}-{left})+abs({down}-{up})-24)/103,0,1)"
    target = {"lum": 231, "cb": 164, "cr": 95}[plane]
    original = f"{plane}(X,Y)"
    return f"{original}+({target}-{original})*({alpha})"


def signal_lock(plane):
    # Dark interlaced rows and several linked horizontal bands pull in one
    # direction during acquisition, then resolve together.
    row = "floor(Y/H*18)"
    tear = f"if(eq(mod({row},7),2),1,if(eq(mod({row},7),3),.62,.14))"
    distance = f"W*.086*ld(0)*({tear})*(.72+.28*sin({row}*2.1))"
    shift = distance if plane == "lum" else f"({distance})*{1.34 if plane == 'cb' else .72}"
    displaced = f"{plane}(min(W-1,X+({shift})),Y)"
    if plane == "lum":
        scan = ".24*ld(0)*pow(.5+.5*cos(PI*Y/max(1,H*.0014)),3)"
        return f"{displaced}*(1-({scan}))+16*({scan})"
    return displaced


def locator_pulse(plane, x, y):
    # Radius is expressed in output heights so the rings remain circular.
    distance = f"hypot((X/W-{x})*(W/SW)/(H/SH),Y/H-{y})"
    radius = ".017+.086*ld(2)"
    ring = f".82*exp(-pow((ld(3)-({radius}))/.0038,2))"
    echo = f".34*exp(-pow((ld(3)-.68*({radius}))/.0028,2))"
    core = ".84*exp(-pow(ld(3)/.013,2))"
    state = f"st(3,{distance});st(4,clip(ld(0)*({ring}+{echo}+{core}),0,1));"
    target = {"lum": 235, "cb": 150, "cr": 110}[plane]
    original = f"{plane}(X,Y)"
    return state + f"{original}+({target}-{original})*ld(4)"


def diffraction_flare(plane, x, y):
    # The long six-point pattern sits over two shorter horizontal rays.
    dx = f"(X/W-{x})*(W/SW)/(H/SH)"
    dy = f"(Y/H-{y})"
    state = f"st(3,hypot({dx},{dy}));st(4,atan2({dy},{dx}));"
    reach = ".13+.12*ld(2)"
    spikes = f".82*pow(.5-.5*cos(6*ld(4)),27)*exp(-pow(ld(3)/({reach}),1.34))"
    horizontal = ".35*pow(abs(cos(ld(4))),92)*exp(-pow(ld(3)/.102,1.36))"
    core = ".89*exp(-pow(ld(3)/.034,2))+.24*exp(-pow(ld(3)/.13,2))"
    alpha = f"clip(ld(0)*({spikes}+{horizontal}+{core}),0,1)"
    target = {"lum": 235, "cb": 110, "cr": 157}[plane]
    original = f"{plane}(X,Y)"
    return state + f"{original}+({target}-{original})*({alpha})"


def spectral_scan(plane):
    # A narrow bright center and two staggered color bands travel together.
    # Luma gates the effect so it reads as light on surfaces, not fog.
    distance = "X/W-.28*(Y/H-.5)-(-.17+1.34*ld(2))"
    original = f"{plane}(X,Y)"
    state = f"st(3,{distance});st(4,ld(0)*clip(({_luminance(plane)}-30)/135,0,1));"
    if plane == "lum":
        return state + f"{original}+(235-{original})*.64*ld(4)*exp(-pow(ld(3)/.032,2))"
    lead, tail = (175, 166) if plane == "cb" else (65, 194)
    return (state + "st(5,.68*ld(4)*exp(-pow((ld(3)-.038)/.047,2)));"
            "st(6,.63*ld(4)*exp(-pow((ld(3)+.042)/.057,2)));"
            f"{original}+({lead}-{original})*ld(5)+({tail}-{original})*ld(6)")


def shutter_smear(plane, x, y, angle):
    # Angle describes travel clockwise from the right. Samples trail behind
    # that motion and their weights decrease toward the older end.
    radians = math.radians(angle)
    dx = math.cos(radians) * .032
    dy = math.sin(radians) * .032
    center = f"exp(-3.1*pow((X/W-{x})/.50,2)-3.1*pow((Y/H-{y})/.47,2))"
    state = f"st(3,ld(0)*W*({center}));"
    trailing = "+".join(
        f"{weight}*{plane}(X+({dx * tap})*ld(3),Y+({dy * tap})*ld(3)*SH/SW)"
        for tap, weight in ((0, .22), (.16, .23), (.31, .19), (.47, .16), (.64, .10), (.81, .07), (1, .03))
    )
    return state + trailing
