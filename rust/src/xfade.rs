//! Validated full-frame custom transitions; callers never supply FFmpeg expressions.

use crate::effects::float_text;
use anyhow::{Result, bail, ensure};

fn point_text(value: f64) -> String {
    if value == 0. || value == 1. {
        format!("{}", value as i32)
    } else {
        float_text(value)
    }
}

fn easing(u: &str, mode: &str) -> String {
    let reference: Option<&[(f64, f64)]> = match mode {
        "reference-out" => Some(&[
            (0., 0.),
            (0.125, 0.007),
            (0.25, 0.028),
            (0.375, 0.061),
            (0.5, 0.116),
            (0.625, 0.198),
            (0.75, 0.325),
            (0.875, 0.560),
            (1., 1.),
        ]),
        "reference-in" => Some(&[
            (0., 0.),
            (1. / 6., 0.295),
            (2. / 6., 0.707),
            (0.5, 0.885),
            (4. / 6., 0.966),
            (5. / 6., 0.996),
            (1., 1.),
        ]),
        _ => None,
    };
    if let Some(points) = reference {
        let mut expression = "1".to_owned();
        for pair in points.windows(2).rev() {
            let ((x, a), (y, b)) = (pair[0], pair[1]);
            expression = format!(
                "if(lt({u},{}),{}+{}*(({u})-{}),{expression})",
                point_text(y),
                point_text(a),
                float_text((b - a) / (y - x)),
                point_text(x)
            );
        }
        return expression;
    }
    match mode {
        "smooth" => format!("(({u})*({u})*(3-2*({u})))"),
        "fast" => format!("if(lt({u},0.5),4*pow({u},3),1-pow(-2*({u})+2,3)/2)"),
        "ease-in" => format!("pow({u},3)"),
        "ease-out" => format!("(1-pow(1-({u}),3))"),
        _ => u.to_owned(),
    }
}

fn sample(source: &str, x: &str, y: &str) -> String {
    format!(
        "if(eq(PLANE,0),{source}0({x},{y}),if(eq(PLANE,1),{source}1({x},{y}),{source}2({x},{y})))"
    )
}

pub fn push(kind: &str, ease: &str) -> Result<String> {
    ensure!(
        ["pushleft", "pushright", "pushup", "pushdown"].contains(&kind),
        "Unknown push transition: {kind}"
    );
    ensure!(
        [
            "linear",
            "smooth",
            "fast",
            "ease-in",
            "ease-out",
            "reference-in",
            "reference-out"
        ]
        .contains(&ease),
        "Unknown transition easing: {ease}"
    );
    let u = easing("(1-P)", ease);
    let horizontal = ["pushleft", "pushright"].contains(&kind);
    let negative = ["pushleft", "pushup"].contains(&kind);
    let (coord, other, extent) = if horizontal {
        ("X", "Y", "W")
    } else {
        ("Y", "X", "H")
    };
    let pos = if negative {
        format!("({coord}+{extent}*({u}))")
    } else {
        format!("({coord}-{extent}*({u}))")
    };
    let wrapped = if negative {
        format!("({pos}-{extent})")
    } else {
        format!("({pos}+{extent})")
    };
    let sample_at = |source, position: &str| {
        if horizontal {
            sample(source, position, other)
        } else {
            sample(source, other, position)
        }
    };
    let condition = if negative {
        format!("lt({pos},{extent})")
    } else {
        format!("gte({pos},0)")
    };
    Ok(format!(
        "if({condition},{},{})",
        sample_at("a", &pos),
        sample_at("b", &wrapped)
    ))
}

pub fn impulse(kind: &str) -> Result<String> {
    match kind {
        "impulse-light-leak" => Ok(concat!(
            "st(0,1-P);",
            "st(1,clip((ld(0)-0.30)/0.40,0,1));",
            "st(2,clip(1-2.4*abs(ld(0)-0.5),0,1)",
            "*(0.45+0.47*clip(1.18-X/W-0.5*Y/H+0.6*ld(0),0,1)));",
            "st(3,A*(1-ld(1))+B*ld(1));",
            "st(4,if(eq(PLANE,0),228,if(eq(PLANE,1),60+130*ld(1),78)));",
            "ld(3)+(ld(4)-ld(3))*ld(2)"
        )
        .to_owned()),
        "impulse-wrapped-zoom" => {
            let zoomed = sample(
                "a",
                "W/2+(X-W/2)/(1+2.8*ld(0))",
                "H/2+(Y-H/2)/(1+2.8*ld(0))",
            );
            let wrapped = sample("a", "mod(X+W/2,W)", "H/2+(Y-H/2)/(1+ld(1))");
            Ok(format!(
                "st(0,1-P);st(1,clip(1-2*ld(0),0,1));st(2,clip((abs(2*X/W-1)-(2*ld(0)-1))/0.3,0,1)*clip(1-(ld(0)-0.5)/0.34,0,1));if(lt(ld(0),0.5),{zoomed},B+({wrapped}-B)*ld(2))"
            ))
        }
        _ => bail!("Unknown Impulse Note transition: {kind}"),
    }
}
