use super::{PLANES, float_text};
use anyhow::{Result, bail};

fn luminance(plane: &str, dx: &str, dy: &str) -> String {
    let (x, y) = if plane == "lum" {
        ("X", "Y")
    } else {
        ("X/SW", "Y/SH")
    };
    format!("lum({x}+({dx}),{y}+({dy}))")
}

fn screen_print(plane: &str) -> String {
    if plane != "lum" {
        let tint = if plane == "cb" { 117 } else { 138 };
        return format!(".28*{plane}(X,Y)+.72*{tint}");
    }
    "st(0,max(3,W*.0058));st(1,lum(X,Y));st(2,mod((.866*X+.5*Y)/ld(0),1)-.5);st(3,mod((.866*Y-.5*X)/ld(0)+W,1)-.5);st(4,sqrt(clip((229-ld(1))/211,0,1))*.68);st(5,clip((ld(4)-hypot(ld(2),ld(3)))*6+.5,0,1));.37*ld(1)+.63*(225-188*ld(5))".into()
}

fn phosphor(plane: &str) -> String {
    let level = format!("clip(({}-22)/208,0,1)", luminance(plane, "0", "0"));
    if plane == "lum" {
        return format!("17+216*pow({level},.86)*(1-.23*pow(.5+.5*cos(2*PI*Y/max(2,H*.0043)),2))");
    }
    let target = if plane == "cb" { 114 } else { 97 };
    format!("128+({target}-128)*pow({level},.8)")
}

fn halation(plane: &str) -> String {
    let radius = "W/SW*.008";
    let taps = [
        ("1", "0"),
        ("-1", "0"),
        ("0", "1"),
        ("0", "-1"),
        ("0.68", "0.68"),
        ("-0.68", "-0.68"),
    ];
    let samples: Vec<String> = taps
        .into_iter()
        .map(|(x, y)| {
            let sample = luminance(plane, &format!("{x}*{radius}"), &format!("{y}*{radius}"));
            format!("clip(({sample}-148)/85,0,1)")
        })
        .collect();
    let state = format!("st(0,({})/6);", samples.join("+"));
    let original = format!("{plane}(X,Y)");
    if plane == "lum" {
        return format!("{state}{original}+max(0,235-{original})*.58*ld(0)");
    }
    let tint = if plane == "cb" { 85 } else { 184 };
    format!("{state}{original}+({tint}-{original})*.63*ld(0)")
}

pub(super) fn look_filter(kind: &str) -> Result<String> {
    let expressions: Vec<String> = PLANES
        .into_iter()
        .map(|plane| {
            let expression = match kind {
                "screen-print" => screen_print(plane),
                "phosphor" => phosphor(plane),
                "halation" => halation(plane),
                _ => String::new(),
            };
            format!("{plane}='{expression}'")
        })
        .collect();
    if !["screen-print", "phosphor", "halation"].contains(&kind) {
        bail!("Unknown image treatment");
    }
    Ok(format!("geq={}", expressions.join(":")))
}

pub(super) fn film_burn(plane: &str) -> String {
    let edge = "X/W+.10*sin(Y/H*14-ld(2)*7)+.05*sin(Y/H*36+N*.41)";
    let sweep = format!("1-(1.27*ld(2)-.14)+({edge})");
    let veil = format!("ld(0)*clip(1.2-({sweep}),0,1)*(.74+.22*sin(12*X/W+Y/H*7))");
    let target = match plane {
        "lum" => 235,
        "cb" => 80,
        _ => 182,
    };
    let original = format!("{plane}(X,Y)");
    format!("{original}+({target}-{original})*clip({veil},0,.94)")
}

pub(super) fn luminous_edges(plane: &str) -> String {
    let radius = "max(1,W/SW*.00235)";
    let left = luminance(plane, &format!("-1*{radius}"), "0");
    let right = luminance(plane, &format!("1*{radius}"), "0");
    let up = luminance(plane, "0", &format!("-1*{radius}"));
    let down = luminance(plane, "0", &format!("1*{radius}"));
    let alpha = format!("ld(0)*clip((abs({right}-{left})+abs({down}-{up})-24)/103,0,1)");
    let target = match plane {
        "lum" => 231,
        "cb" => 164,
        _ => 95,
    };
    let original = format!("{plane}(X,Y)");
    format!("{original}+({target}-{original})*({alpha})")
}

pub(super) fn signal_lock(plane: &str) -> String {
    let row = "floor(Y/H*18)";
    let tear = format!("if(eq(mod({row},7),2),1,if(eq(mod({row},7),3),.62,.14))");
    let distance = format!("W*.086*ld(0)*({tear})*(.72+.28*sin({row}*2.1))");
    let shift = if plane == "lum" {
        distance
    } else {
        format!(
            "({distance})*{}",
            if plane == "cb" { "1.34" } else { "0.72" }
        )
    };
    let displaced = format!("{plane}(min(W-1,X+({shift})),Y)");
    if plane == "lum" {
        let scan = ".24*ld(0)*pow(.5+.5*cos(PI*Y/max(1,H*.0014)),3)";
        return format!("{displaced}*(1-({scan}))+16*({scan})");
    }
    displaced
}

pub(super) fn locator_pulse(plane: &str, x: f64, y: f64) -> String {
    let distance = format!(
        "hypot((X/W-{})*(W/SW)/(H/SH),Y/H-{})",
        float_text(x),
        float_text(y)
    );
    let radius = ".017+.086*ld(2)";
    let ring = format!(".82*exp(-pow((ld(3)-({radius}))/.0038,2))");
    let echo = format!(".34*exp(-pow((ld(3)-.68*({radius}))/.0028,2))");
    let core = ".84*exp(-pow(ld(3)/.013,2))";
    let state = format!("st(3,{distance});st(4,clip(ld(0)*({ring}+{echo}+{core}),0,1));");
    let target = match plane {
        "lum" => 235,
        "cb" => 150,
        _ => 110,
    };
    let original = format!("{plane}(X,Y)");
    format!("{state}{original}+({target}-{original})*ld(4)")
}

pub(super) fn diffraction_flare(plane: &str, x: f64, y: f64) -> String {
    let dx = format!("(X/W-{})*(W/SW)/(H/SH)", float_text(x));
    let dy = format!("(Y/H-{})", float_text(y));
    let state = format!("st(3,hypot({dx},{dy}));st(4,atan2({dy},{dx}));");
    let reach = ".13+.12*ld(2)";
    let spikes = format!(".82*pow(.5-.5*cos(6*ld(4)),27)*exp(-pow(ld(3)/({reach}),1.34))");
    let horizontal = ".35*pow(abs(cos(ld(4))),92)*exp(-pow(ld(3)/.102,1.36))";
    let core = ".89*exp(-pow(ld(3)/.034,2))+.24*exp(-pow(ld(3)/.13,2))";
    let alpha = format!("clip(ld(0)*({spikes}+{horizontal}+{core}),0,1)");
    let target = match plane {
        "lum" => 235,
        "cb" => 110,
        _ => 157,
    };
    let original = format!("{plane}(X,Y)");
    format!("{state}{original}+({target}-{original})*({alpha})")
}

pub(super) fn spectral_scan(plane: &str) -> String {
    let distance = "X/W-.28*(Y/H-.5)-(-.17+1.34*ld(2))";
    let original = format!("{plane}(X,Y)");
    let state = format!(
        "st(3,{distance});st(4,ld(0)*clip(({}-30)/135,0,1));",
        luminance(plane, "0", "0")
    );
    if plane == "lum" {
        return format!("{state}{original}+(235-{original})*.64*ld(4)*exp(-pow(ld(3)/.032,2))");
    }
    let (lead, tail) = if plane == "cb" { (175, 166) } else { (65, 194) };
    format!(
        "{state}st(5,.68*ld(4)*exp(-pow((ld(3)-.038)/.047,2)));st(6,.63*ld(4)*exp(-pow((ld(3)+.042)/.057,2)));{original}+({lead}-{original})*ld(5)+({tail}-{original})*ld(6)"
    )
}

// Match the Windows reference runtime's trigonometry rather than MinGW's
// alternate libm implementation, including its tiny residuals at cardinal angles.
#[cfg(windows)]
fn sin_cos(angle: f64) -> (f64, f64) {
    #[link(name = "ucrtbase", kind = "raw-dylib")]
    unsafe extern "C" {
        #[link_name = "sin"]
        fn ucrt_sin(value: f64) -> f64;
        #[link_name = "cos"]
        fn ucrt_cos(value: f64) -> f64;
    }
    // Both functions accept every finite input; the caller validated the angle.
    unsafe { (ucrt_sin(angle), ucrt_cos(angle)) }
}

#[cfg(not(windows))]
fn sin_cos(angle: f64) -> (f64, f64) {
    (angle.sin(), angle.cos())
}

pub(super) fn shutter_smear(plane: &str, x: f64, y: f64, angle: f64) -> String {
    let radians = angle.to_radians();
    let (sine, cosine) = sin_cos(radians);
    let dx = cosine * 0.032;
    let dy = sine * 0.032;
    let center = format!(
        "exp(-3.1*pow((X/W-{})/.50,2)-3.1*pow((Y/H-{})/.47,2))",
        float_text(x),
        float_text(y)
    );
    let state = format!("st(3,ld(0)*W*({center}));");
    let taps = [
        (0., 0.22),
        (0.16, 0.23),
        (0.31, 0.19),
        (0.47, 0.16),
        (0.64, 0.10),
        (0.81, 0.07),
        (1., 0.03),
    ];
    let terms: Vec<String> = taps
        .into_iter()
        .map(|(tap, weight)| {
            format!(
                "{}*{plane}(X+({})*ld(3),Y+({})*ld(3)*SH/SW)",
                float_text(weight),
                float_text(dx * tap),
                float_text(dy * tap)
            )
        })
        .collect();
    state + &terms.join("+")
}
