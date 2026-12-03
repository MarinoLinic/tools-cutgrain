//! Validated effect vocabulary and FFmpeg filter construction shared by both interfaces.

use anyhow::{Result, bail, ensure};
use serde_json::{Map, Value, json};

mod impact;
mod styled;
mod timed;

pub(crate) use crate::project::number;
pub use impact::impact_expression;
pub use timed::{normalize_accents, peak_frame_offset};

pub(crate) const PLANES: [&str; 3] = ["lum", "cb", "cr"];

pub fn effect_catalog() -> Value {
    json!({"none":"Original","vivid":"Candy colors","warm":"Warm glow","cool":"Cool blue",
        "mono":"Black & white","sepia":"Sepia","retro":"Retro film","vhs":"VHS",
        "dream":"Soft dream","haunted":"Haunted twilight","moonlight":"Moonlight","faded":"Faded film",
        "screen-print":"Ink halftone","phosphor":"Phosphor monitor","halation":"Warm halation"})
}

pub fn effect_templates() -> Value {
    serde_json::from_str(include_str!("../../video_tools/effect_templates.json"))
        .expect("built-in effect templates are valid JSON")
}

pub fn timed_effect_catalog() -> Value {
    timed::catalog()
}
pub fn impact_catalog() -> Value {
    impact::catalog()
}
pub fn impact_defaults() -> Value {
    impact::defaults()
}

pub fn transition_catalog() -> Value {
    let mut values = json!({"cut":"Cut","fade":"Crossfade","wipeleft":"Wipe left",
        "wiperight":"Wipe right","wipeup":"Wipe up","wipedown":"Wipe down",
        "slideleft":"Slide left","slideright":"Slide right","circleopen":"Circle reveal",
        "circleclose":"Circle close","pixelize":"Pixel dissolve","dissolve":"Random dissolve",
        "radial":"Clock wipe","diagtl":"Diagonal wipe","smoothleft":"Smooth slide","zoomin":"Zoom in",
        "hlslice":"Horizontal blinds","vdslice":"Vertical blinds","fadeblack":"Fade through black",
        "fadewhite":"Fade through white","hblur":"Blur dissolve","smoothright":"Smooth slide right",
        "smoothup":"Smooth slide up","smoothdown":"Smooth slide down","squeezeh":"Horizontal squeeze",
        "squeezev":"Vertical squeeze","pushleft":"Push left","pushright":"Push right","pushup":"Push up",
        "pushdown":"Push down","impulse-light-leak":"Impulse Note light leak",
        "impulse-wrapped-zoom":"Impulse Note wrapped zoom"});
    values
        .as_object_mut()
        .unwrap()
        .extend(impact_catalog().as_object().unwrap().clone());
    values
}

/// Python's shortest float text keeps a decimal for integral floats and two exponent digits.
pub(crate) fn float_text(value: f64) -> String {
    let text = format!("{value:?}");
    if let Some((mantissa, exponent)) = text.split_once('e') {
        let exponent: i32 = exponent.parse().expect("Rust float exponent");
        format!("{mantissa}e{exponent:+03}")
    } else {
        text
    }
}

pub fn normalize_effects(raw: &Value, fps: f64, length: Option<f64>) -> Result<Value> {
    normalize(raw, Some(fps), length)
}

fn normalize(raw: &Value, fps: Option<f64>, length: Option<f64>) -> Result<Value> {
    let mut out = match raw {
        Value::Null => Map::new(),
        Value::Object(v) => v.clone(),
        _ => bail!("effects must be an object"),
    };
    let fields = [
        "preset",
        "brightness",
        "gamma",
        "contrast",
        "saturation",
        "hue",
        "hue_speed",
        "grain",
        "vignette",
        "blur",
        "sharpen",
        "rgb_split",
        "accents",
    ];
    ensure!(
        out.keys().all(|key| fields.contains(&key.as_str())),
        "Unknown effect setting"
    );
    out.entry("preset").or_insert(json!("none"));
    let preset = out["preset"]
        .as_str()
        .ok_or_else(|| anyhow::anyhow!("Unknown effect preset"))?;
    ensure!(
        effect_catalog().get(preset).is_some(),
        "Unknown effect preset"
    );
    for (name, default, low, high) in [
        ("brightness", 0., -1., 1.),
        ("gamma", 1., 0.3, 3.),
        ("contrast", 1., 0.1, 3.),
        ("saturation", 1., 0., 3.),
        ("hue", 0., -180., 180.),
        ("hue_speed", 0., -720., 720.),
        ("grain", 0., 0., 40.),
        ("vignette", 0., 0., 1.),
        ("blur", 0., 0., 10.),
        ("sharpen", 0., 0., 2.),
        ("rgb_split", 0., 0., 20.),
    ] {
        let value = number(out.get(name).unwrap_or(&json!(default)), name, low, high)?;
        out.insert(name.into(), json!(value));
    }
    if let Some(accents) = out.get("accents") {
        let value = normalize_accents(accents, fps, length)?;
        out.insert("accents".into(), value);
    }
    Ok(Value::Object(out))
}

pub fn effect_filters(raw: &Value, fps: Option<f64>) -> Result<Vec<String>> {
    let e = normalize(raw, fps, None)?;
    let look = e["preset"].as_str().expect("normalized preset");
    let fixed: Option<Vec<&str>> = match look {
        "none" => Some(vec![]),
        "vivid" => Some(vec!["eq=saturation=1.3:contrast=1.08"]),
        "warm" => Some(vec!["colorbalance=rs=.08:bs=-.06"]),
        "cool" => Some(vec!["colorbalance=rs=-.05:bs=.1"]),
        "mono" => Some(vec!["hue=s=0"]),
        "sepia" => Some(vec![
            "colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131",
        ]),
        "retro" => Some(vec![
            "eq=saturation=.8:contrast=1.06:brightness=.02",
            "colorbalance=rs=.06:bs=-.04",
            "noise=alls=5:allf=t",
            "vignette=angle=PI/5",
        ]),
        "vhs" => Some(vec![
            "gblur=sigma=.5",
            "rgbashift=rh=2:bh=-2",
            "noise=alls=8:allf=t",
        ]),
        "dream" => Some(vec!["gblur=sigma=.7", "eq=brightness=.04:saturation=.9"]),
        "haunted" => Some(vec![
            "eq=brightness=-.08:contrast=1.04:saturation=1.05",
            "colorbalance=rs=.025:bs=.045",
            "noise=alls=2:allf=t",
            "vignette=angle=PI/8",
        ]),
        "moonlight" => Some(vec![
            "eq=brightness=-.06:saturation=.75",
            "colorbalance=rs=-.04:bs=.09",
            "vignette=angle=PI/7",
        ]),
        "faded" => Some(vec![
            "eq=brightness=.015:contrast=.85:saturation=.75",
            "noise=alls=3:allf=t",
        ]),
        _ => None,
    };
    let mut result = if let Some(fixed) = fixed {
        fixed.into_iter().map(str::to_owned).collect()
    } else {
        vec!["format=yuv420p".into(), styled::look_filter(look)?]
    };
    let val = |key: &str| e[key].as_f64().expect("normalized effect number");
    let text = |key: &str| float_text(val(key));
    if (
        val("brightness"),
        val("contrast"),
        val("saturation"),
        val("gamma"),
    ) != (0., 1., 1., 1.)
    {
        result.push(format!(
            "eq=brightness={}:contrast={}:saturation={}:gamma={}",
            text("brightness"),
            text("contrast"),
            text("saturation"),
            text("gamma")
        ));
    }
    if val("hue_speed") != 0. {
        result.push(format!("hue=h='{}+({})*t'", text("hue"), text("hue_speed")));
    } else if val("hue") != 0. {
        result.push(format!("hue=h={}", text("hue")));
    }
    if val("grain") != 0. {
        result.push(format!("noise=alls={}:allf=t", text("grain")));
    }
    if val("vignette") != 0. {
        result.push(format!("vignette=angle={}*PI/4", text("vignette")));
    }
    if val("blur") != 0. {
        result.push(format!("gblur=sigma={}", text("blur")));
    }
    if val("sharpen") != 0. {
        result.push(format!("unsharp=5:5:{}:5:5:0", text("sharpen")));
    }
    if val("rgb_split") != 0. {
        let shift = val("rgb_split").round_ties_even() as i64;
        result.push(format!("rgbashift=rh={shift}:bh={}", -shift));
    }
    result.extend(timed::accent_filters(
        e.get("accents").unwrap_or(&json!([])),
        fps,
    )?);
    Ok(result)
}
