use super::{PLANES, float_text, number, styled};
use anyhow::{Result, bail, ensure};
use serde_json::{Value, json};

const MAX_ACCENTS: usize = 32;
const MAX_ACCENT_SECONDS: f64 = 8.;
const MAX_TIMELINE_SECONDS: f64 = 128. * 86400.;

pub(super) fn catalog() -> Value {
    json!({
        "radial-pulse":{"label":"Radial pulse","duration":0.32,"strength":0.65},
        "rgb-pulse":{"label":"RGB pulse","duration":0.24,"strength":0.65},
        "exposure-pulse":{"label":"Exposure pulse","duration":0.24,"strength":0.65},
        "hue-cycle":{"label":"Hue cycle","duration":0.75,"strength":1.0},
        "light-sweep":{"label":"Light sweep","duration":0.5,"strength":0.52},
        "film-burn":{"label":"Film edge burn","duration":0.27,"strength":0.72},
        "edge-glow":{"label":"Luminous outlines","duration":0.27,"strength":0.62},
        "signal-lock":{"label":"Signal acquisition","duration":0.23,"strength":0.69},
        "locator-pulse":{"label":"Locator pulse","duration":0.33,"strength":0.76,"positioned":true},
        "diffraction-flare":{"label":"Diffraction flare","duration":0.24,"strength":0.83,"positioned":true},
        "ghost-trail":{"label":"Frame echoes","duration":0.3,"strength":0.65},
        "spectral-scan":{"label":"Spectral scan","duration":0.36,"strength":0.72},
        "shutter-smear":{"label":"Directional shutter smear","duration":0.23,"strength":0.76,"positioned":true,"directional":true}
    })
}

fn positioned(kind: &str) -> bool {
    ["locator-pulse", "diffraction-flare", "shutter-smear"].contains(&kind)
}
fn symmetric(kind: &str) -> bool {
    [
        "exposure-pulse",
        "light-sweep",
        "film-burn",
        "edge-glow",
        "spectral-scan",
    ]
    .contains(&kind)
        || positioned(kind)
}
fn pulse_shape(kind: &str) -> Result<(f64, f64)> {
    match kind {
        "radial-pulse" => Ok((0.22, 2.45)),
        "rgb-pulse" => Ok((0.21, 2.)),
        "signal-lock" => Ok((0.16, 2.15)),
        _ => bail!("Unknown effect accent type"),
    }
}

pub fn normalize_accents(raw: &Value, fps: Option<f64>, length: Option<f64>) -> Result<Value> {
    let rows = raw
        .as_array()
        .ok_or_else(|| anyhow::anyhow!("Effect accents must be a list of at most 32 entries"))?;
    ensure!(
        rows.len() <= MAX_ACCENTS,
        "Effect accents must be a list of at most 32 entries"
    );
    if rows.is_empty() {
        return Ok(json!([]));
    }
    let fps = fps.filter(|v| v.is_finite() && *v > 0.).ok_or_else(|| {
        anyhow::anyhow!("Timed effects need a project with a fixed output frame rate")
    })?;
    let length_frames = length.map(|v| (v * fps).round_ties_even() as i64);
    let longest = (MAX_ACCENT_SECONDS * fps).floor() as i64;
    let choices = catalog();
    let mut result = Vec::new();
    for row in rows {
        let fields = ["type", "start", "duration", "strength", "x", "y", "angle"];
        let object=row.as_object().ok_or_else(||anyhow::anyhow!("An effect accent supports type, start, duration, strength, position and direction where available"))?;
        ensure!(
            object.keys().all(|key| fields.contains(&key.as_str())),
            "An effect accent supports type, start, duration, strength, position and direction where available"
        );
        let kind = row
            .get("type")
            .and_then(Value::as_str)
            .ok_or_else(|| anyhow::anyhow!("Unknown effect accent type"))?;
        let defaults = choices
            .get(kind)
            .ok_or_else(|| anyhow::anyhow!("Unknown effect accent type"))?;
        let start = number(
            row.get("start").unwrap_or(&Value::Null),
            "accent start",
            0.,
            MAX_TIMELINE_SECONDS,
        )?;
        let span = number(
            row.get("duration").unwrap_or(&defaults["duration"]),
            "accent duration",
            0.001,
            MAX_ACCENT_SECONDS,
        )?;
        let strength = number(
            row.get("strength").unwrap_or(&defaults["strength"]),
            "accent strength",
            0.,
            1.,
        )?;
        let first = (start * fps).round_ties_even() as i64;
        let frames = longest.min(((span * fps).round_ties_even() as i64).max(1));
        if let Some(length) = length_frames {
            ensure!(
                first + frames <= length,
                "Effect accent must fit inside the clip or movie"
            );
        }
        let mut item = json!({"type":kind,"start":first as f64/fps,"duration":frames as f64/fps,"strength":strength});
        if positioned(kind) {
            for axis in ["x", "y"] {
                item[axis] = json!(number(
                    row.get(axis).unwrap_or(&json!(0.5)),
                    &format!("accent {axis}"),
                    0.,
                    1.
                )?);
            }
        } else {
            ensure!(
                row.get("x").is_none() && row.get("y").is_none(),
                "This effect does not accept a position"
            );
        }
        if kind == "shutter-smear" {
            item["angle"] = json!(number(
                row.get("angle").unwrap_or(&json!(0)),
                "accent angle",
                -180.,
                180.
            )?);
        } else {
            ensure!(
                row.get("angle").is_none(),
                "This effect does not accept a direction"
            );
        }
        result.push(item);
    }
    Ok(json!(result))
}

fn radial_pulse(sample: &str) -> String {
    let (cx, cy) = ("(W-1)/2", "(H-1)/2");
    let taps = [
        (0.24, 0.06),
        (0.36, 0.12),
        (0.48, 0.19),
        (0.60, 0.26),
        (0.72, 0.19),
        (0.84, 0.12),
        (0.96, 0.06),
    ];
    taps.into_iter()
        .map(|(scale, weight)| {
            let zoom = format!("(1+{}*ld(0))", float_text(scale));
            format!(
                "{}*{sample}({cx}+(X-{cx})/{zoom},{cy}+(Y-{cy})/{zoom})",
                float_text(weight)
            )
        })
        .collect::<Vec<_>>()
        .join("+")
}

fn rgb_pulse(sample: &str) -> String {
    let band = "mod(floor(Y*12/H)+floor((N-ld(1))/2),12)";
    let strip = format!("if(between({band},2,3),.76,if(eq({band},8),-1,0))");
    let chroma = match sample {
        "lum" => "0",
        "cb" => "0.017",
        _ => "-0.021",
    };
    let falloff = "(1-.72*clip((Y/H-.43)/.5,0,1))";
    let x = format!("clip(X+W*ld(0)*{falloff}*(.054*({strip})+({chroma})),0,W-1)");
    format!("{sample}({x},Y)")
}

fn exposure_pulse(sample: &str) -> String {
    if sample == "lum" {
        return "st(3,lum(X,Y));st(4,clip((ld(3)-16)/219,0,1));st(5,2.75*ld(0)*pow(ld(4),1.55));ld(3)+max(0,235-ld(3))*ld(5)/(1+ld(5))".into();
    }
    format!("128+({sample}(X,Y)-128)*(1-.15*ld(0))")
}

fn hue_cycle(sample: &str) -> String {
    if sample == "lum" {
        return "lum(X,Y)".into();
    }
    let (u, v) = ("(cb(X,Y)-128)", "(cr(X,Y)-128)");
    let (cosine, sine) = ("cos(-2*PI*ld(2))", "sin(-2*PI*ld(2))");
    let changed = if sample == "cb" {
        format!("{u}*{cosine}-{v}*{sine}")
    } else {
        format!("{v}*{cosine}+{u}*{sine}")
    };
    let original = if sample == "cb" { u } else { v };
    format!("clip(128+(1-ld(0))*{original}+ld(0)*({changed}),16,240)")
}

fn light_sweep(sample: &str) -> String {
    if sample != "lum" {
        return format!("{sample}(X,Y)");
    }
    let distance = "X/W+.19*(Y/H-.5)-(-.19+1.38*ld(2))";
    let band = format!("ld(0)*exp(-pow(({distance})/.145,2))");
    format!(
        "st(3,lum(X,Y));st(4,pow(clip((ld(3)-36)/199,0,1),.62));ld(3)+max(0,235-ld(3))*ld(4)*({band})"
    )
}

fn expression(kind: &str, sample: &str, row: &Value) -> Result<String> {
    Ok(match kind {
        "radial-pulse" => radial_pulse(sample),
        "rgb-pulse" => rgb_pulse(sample),
        "exposure-pulse" => exposure_pulse(sample),
        "hue-cycle" => hue_cycle(sample),
        "light-sweep" => light_sweep(sample),
        "film-burn" => styled::film_burn(sample),
        "edge-glow" => styled::luminous_edges(sample),
        "signal-lock" => styled::signal_lock(sample),
        "spectral-scan" => styled::spectral_scan(sample),
        "locator-pulse" => styled::locator_pulse(
            sample,
            row["x"].as_f64().unwrap(),
            row["y"].as_f64().unwrap(),
        ),
        "diffraction-flare" => styled::diffraction_flare(
            sample,
            row["x"].as_f64().unwrap(),
            row["y"].as_f64().unwrap(),
        ),
        "shutter-smear" => styled::shutter_smear(
            sample,
            row["x"].as_f64().unwrap(),
            row["y"].as_f64().unwrap(),
            row["angle"].as_f64().unwrap(),
        ),
        _ => bail!("Unknown effect accent type"),
    })
}

fn envelope(kind: &str, frames: i64) -> Result<String> {
    if frames == 1 || kind == "hue-cycle" {
        return Ok("1".into());
    }
    if symmetric(kind) {
        return Ok("pow(sin(PI*ld(2)),1.65)".into());
    }
    let (peak, release) = pulse_shape(kind)?;
    Ok(format!(
        "if(lt(ld(2),{}),pow(ld(2)/{},.55),pow((1-ld(2))/{},{}))",
        float_text(peak),
        float_text(peak),
        float_text(1. - peak),
        float_text(release)
    ))
}

pub fn peak_frame_offset(kind: &str, frames: i64) -> Result<Option<i64>> {
    ensure!(frames > 0, "Effect accent must contain at least one frame");
    if kind == "hue-cycle" || kind == "ghost-trail" {
        return Ok(None);
    }
    if symmetric(kind) {
        return Ok(Some((frames - 1) / 2));
    }
    let (peak, release) = pulse_shape(kind)?;
    let mut best = (0, f64::NEG_INFINITY);
    for index in 0..frames {
        let phase = (index as f64 + 0.5) / frames as f64;
        let level = if phase < peak {
            (phase / peak).powf(0.55)
        } else {
            ((1. - phase) / (1. - peak)).powf(release)
        };
        if level > best.1 {
            best = (index, level);
        }
    }
    Ok(Some(best.0))
}

fn general7(value: f64) -> String {
    let scientific = format!("{value:.6e}");
    let (mantissa, exponent) = scientific.split_once('e').unwrap();
    let exponent: i32 = exponent.parse().unwrap();
    if !(-4..7).contains(&exponent) {
        let mantissa = mantissa.trim_end_matches('0').trim_end_matches('.');
        format!("{mantissa}e{exponent:+03}")
    } else {
        let precision = (6 - exponent).max(0) as usize;
        let text = format!("{value:.precision$}");
        if text.contains('.') {
            text.trim_end_matches('0').trim_end_matches('.').into()
        } else {
            text
        }
    }
}

pub(super) fn accent_filters(accents: &Value, fps: Option<f64>) -> Result<Vec<String>> {
    let rows = accents
        .as_array()
        .ok_or_else(|| anyhow::anyhow!("Effect accents must be a list"))?;
    if rows.is_empty() {
        return Ok(vec![]);
    }
    let fps = fps.ok_or_else(|| anyhow::anyhow!("Timed effects need a fixed frame rate"))?;
    let mut filters = Vec::new();
    for (index, row) in rows.iter().enumerate() {
        let strength = row["strength"].as_f64().unwrap();
        if strength == 0. {
            continue;
        }
        let first = (row["start"].as_f64().unwrap() * fps).round_ties_even() as i64;
        let frames = (row["duration"].as_f64().unwrap() * fps).round_ties_even() as i64;
        let kind = row["type"].as_str().unwrap();
        if kind == "ghost-trail" {
            let weights = [0.22 * strength, 0.43 * strength, 0.78 * strength, 1.]
                .into_iter()
                .map(general7)
                .collect::<Vec<_>>()
                .join(" ");
            let (clean, motion, echo) = (
                format!("accent{index}_clean"),
                format!("accent{index}_motion"),
                format!("accent{index}_echo"),
            );
            filters.push(format!("split[{clean}][{motion}];[{motion}]tmix=frames=4:weights='{weights}'[{echo}];[{clean}][{echo}]blend=all_expr=B:enable='between(n,{first},{})'",first+frames-1));
            continue;
        }
        let closed = kind == "hue-cycle" && frames >= 3;
        let phase = if closed {
            format!("(N-{first})/{}", frames - 1)
        } else {
            format!("(N-{first}+.5)/{frames}")
        };
        let state = format!(
            "st(1,{first});st(2,{phase});st(0,{}*{});",
            float_text(strength),
            envelope(kind, frames)?
        );
        let mut expressions = Vec::new();
        for sample in PLANES {
            expressions.push(format!(
                "{sample}='{state}{}'",
                expression(kind, sample, row)?
            ));
        }
        let closed = i64::from(closed);
        filters.push(format!(
            "geq={}:enable='between(n,{},{})'",
            expressions.join(":"),
            first + closed,
            first + frames - 1 - closed
        ));
    }
    Ok(filters)
}
