use super::float_text;
use anyhow::{Result, bail, ensure};
use serde_json::{Value, json};

pub(super) fn catalog() -> Value {
    json!({"flash-cut":"White flash cut","glow-cut":"Warm bloom cut","aperture-cut":"Horizon aperture",
        "negative-flash":"Negative flash cut","radial-whip":"Radial zoom whip","negative-whip":"Negative flash into zoom whip",
        "whip-left":"Blurred whip left","whip-right":"Blurred whip right","rgb-tear":"RGB tear",
        "black-stutter":"Black-frame stutter","layered-dissolve":"Layered dissolve"})
}

pub(super) fn defaults() -> Value {
    let rows = [
        ("flash-cut", 4),
        ("glow-cut", 4),
        ("aperture-cut", 6),
        ("negative-flash", 1),
        ("radial-whip", 8),
        ("negative-whip", 8),
        ("whip-left", 5),
        ("whip-right", 5),
        ("rgb-tear", 16),
        ("black-stutter", 6),
        ("layered-dissolve", 6),
    ];
    rows.into_iter()
        .map(|(name, frames)| (name.to_string(), json!(frames as f64 / 24.)))
        .collect()
}

fn sample(source: &str, x: &str, y: &str) -> String {
    format!(
        "if(eq(PLANE,0),{source}0({x},{y}),if(eq(PLANE,1),{source}1({x},{y}),{source}2({x},{y})))"
    )
}

fn trail(source: &str, coordinates: Vec<(f64, String, String)>) -> String {
    let planes: Vec<String> = (0..3)
        .map(|plane| {
            let taps: Vec<String> = coordinates
                .iter()
                .map(|(weight, x, y)| format!("{}*{source}{plane}({x},{y})", float_text(*weight)))
                .collect();
            format!("({})", taps.join("+"))
        })
        .collect();
    format!(
        "if(eq(PLANE,0),{},if(eq(PLANE,1),{},{}))",
        planes[0], planes[1], planes[2]
    )
}

fn radial_smear(source: &str) -> String {
    let weights = [13, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2];
    let total: i32 = weights.iter().sum();
    let coordinates = weights
        .into_iter()
        .enumerate()
        .map(|(index, weight)| {
            let scale = 0.09 + 0.20 * index as f64;
            let zoom = format!("(1+{}*ld(2))", float_text(scale));
            (
                weight as f64 / total as f64,
                format!("W/2+(X-W/2)/{zoom}"),
                format!("H/2+(Y-H/2)/{zoom}"),
            )
        })
        .collect();
    trail(source, coordinates)
}

fn lateral_smear(source: &str, direction: i32) -> String {
    let orientation = if source == "a" { direction } else { -direction };
    let taps = [
        (0.46, 0.06),
        (0.39, 0.10),
        (0.32, 0.13),
        (0.25, 0.17),
        (0.19, 0.20),
        (0.13, 0.19),
        (0.07, 0.15),
    ];
    let coordinates = taps
        .into_iter()
        .map(|(shift, weight)| {
            let x = format!("X+({})*(W-1)*ld(2)", float_text(orientation as f64 * shift));
            let mirror = format!("abs(mod(({x})+W-1,2*(W-1))-(W-1))");
            (weight, mirror, "Y".into())
        })
        .collect();
    trail(source, coordinates)
}

pub fn impact_expression(kind: &str, frames: i64) -> Result<String> {
    ensure!(frames > 0, "Transition must contain at least one frame");
    let middle = frames / 2;
    let mut prefix = format!("st(0,clip(floor((1-P)*{frames}+0.5),0,{frames}));");
    let incoming = format!("gte(ld(0),{middle})");
    let cut = format!("if({incoming},B,A)");
    if kind == "layered-dissolve" {
        let distance = "clip(abs(X/W-0.55)*1.65+abs(Y/H-0.55)*1.05,0,1)";
        let progress = format!("ld(0)/{frames}");
        let weight = format!("clip(ld(1)+1.36*ld(1)*(1-ld(1))*(1-2*{distance}),0,1)");
        return Ok(format!(
            "{prefix}st(1,{progress});st(2,{weight});A+(B-A)*ld(2)*ld(2)*(3-2*ld(2))"
        ));
    }
    if kind == "black-stutter" {
        let dark = "if(eq(PLANE,0),16,128)";
        let flashes = if frames >= 4 {
            format!(
                "eq(ld(0),{})+eq(ld(0),{})",
                middle - if frames >= 6 { 2 } else { 1 },
                middle + 1
            )
        } else {
            format!("eq(ld(0),{middle})")
        };
        return Ok(format!("{prefix}if({flashes},{dark},{cut})"));
    }
    if kind == "negative-flash" {
        let inverted = format!("if(eq(PLANE,0),clip(251-{cut},16,235),clip(256-{cut},16,240))");
        return Ok(format!("{prefix}if(eq(ld(0),{middle}),{inverted},{cut})"));
    }
    if kind == "aperture-cut" {
        let distance = "abs(Y/H-(.435+.145*pow(X/W-.46,2)))";
        let phase = format!("clip((ld(0)-{middle})/{},0,1)", (frames - middle).max(1));
        let width = ".25+.39*pow(ld(1),.63)";
        let reveal = format!("if({incoming},clip((({width})-ld(2))/.045+.5,0,1),0)");
        let tail = format!(
            "if({incoming},pow(1-ld(1),2),.18*pow(ld(0)/{},2))",
            middle.max(1)
        );
        let spark = format!(".77*({tail})*exp(-pow(ld(2)/.032,2)-pow((X/W-.35)/.58,2))");
        let light = "if(eq(PLANE,0),235,if(eq(PLANE,1),146,105))";
        return Ok(format!(
            "{prefix}st(1,{phase});st(2,{distance});st(3,{reveal});st(4,{spark});(A+(B-A)*ld(3))*(1-ld(4))+({light})*ld(4)"
        ));
    }
    let attack = format!("ld(0)/{}", middle.max(1));
    let release = format!("({frames}-ld(0))/{}", (frames - middle).max(1));
    prefix += &format!("st(2,pow(if({incoming},{release},{attack}),1.65));");
    if kind == "flash-cut" {
        let white = "if(eq(PLANE,0),235,128)";
        let alpha = format!(
            "0.96*pow(clip(1-abs(ld(0)-{middle})/{},0,1),1.4)",
            float_text((frames as f64 * 0.38).max(1.8))
        );
        let smear = format!(
            "if(eq(ld(2),0),{cut},if({incoming},{},{}))",
            radial_smear("b"),
            radial_smear("a")
        );
        return Ok(format!(
            "{prefix}st(2,ld(2)*0.48);st(1,{alpha});{smear}*(1-ld(1))+({white})*ld(1)"
        ));
    }
    if kind == "glow-cut" {
        let falloff = "exp(-5.5*pow(X/W-0.54,2)-7.0*pow(Y/H-0.46,2))";
        let light = "if(eq(PLANE,0),235,if(eq(PLANE,1),88,168))";
        return Ok(format!(
            "{prefix}st(3,0.78*ld(2)*{falloff});{cut}*(1-ld(3))+({light})*ld(3)"
        ));
    }
    if kind == "radial-whip" || kind == "negative-whip" {
        let mut whip = format!(
            "if(eq(ld(2),0),{cut},if({incoming},{},{}))",
            radial_smear("b"),
            radial_smear("a")
        );
        if kind == "negative-whip" {
            let flash = (middle - if frames >= 6 { 2 } else { 1 }).max(0);
            let inverted = "if(eq(PLANE,0),clip(251-A,16,235),128)";
            whip = format!("if(eq(ld(0),{flash}),{inverted},{whip})");
        }
        return Ok(prefix + &whip);
    }
    if kind == "whip-left" || kind == "whip-right" {
        let direction = if kind == "whip-left" { 1 } else { -1 };
        let smear = format!(
            "if({incoming},{},{})",
            lateral_smear("b", direction),
            lateral_smear("a", direction)
        );
        return Ok(format!("{prefix}if(eq(ld(2),0),{cut},{smear})"));
    }
    if kind == "rgb-tear" {
        let row = "floor(Y*21/H)";
        let band = format!("(mod({row}+floor(ld(0)*0.5),4)-1.5)");
        let region = format!("if(lt(Y,0.62*H),1,if(eq(mod({row},7),1),0.75,0.18))");
        let split = "if(eq(PLANE,0),0,if(eq(PLANE,1),0.022,-0.028))";
        let displaced = format!("clip(X+W*ld(2)*{region}*({band}*0.09+{split}),0,W-1)");
        return Ok(format!(
            "{prefix}if({incoming},{},A)",
            sample("b", &displaced, "Y")
        ));
    }
    bail!("Unknown impact transition: {kind}")
}
