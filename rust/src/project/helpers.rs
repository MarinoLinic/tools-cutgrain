use anyhow::{Context, Result, ensure};
use serde_json::{Map, Value, json};

use super::{field, num, number, object, put_num, round_frames, unknown_fields};

pub const EASINGS: &[&str] = &[
    "linear",
    "smooth",
    "fast",
    "ease-in",
    "ease-out",
    "reference-in",
    "reference-out",
    "hold",
];

pub fn is_color(value: &str) -> bool {
    value.len() == 7
        && value.starts_with('#')
        && value.as_bytes()[1..].iter().all(u8::is_ascii_hexdigit)
}

pub fn crop_spec(raw: &Value) -> Result<Value> {
    if raw.is_null() {
        return Ok(Value::Null);
    }
    let crop = object(raw, "crop")?;
    ensure!(
        !unknown_fields(&crop, &["x", "y", "width", "height"]),
        "crop needs x, y, width, height fractions"
    );
    let x = num(&crop, "x", 0.0, "crop x", 0.0, 1.0)?;
    let y = num(&crop, "y", 0.0, "crop y", 0.0, 1.0)?;
    let width = num(&crop, "width", 1.0, "crop width", 0.02, 1.0)?;
    let height = num(&crop, "height", 1.0, "crop height", 0.02, 1.0)?;
    ensure!(
        x + width <= 1.000001 && y + height <= 1.000001,
        "Crop extends outside source"
    );
    Ok(json!({"x":x,"y":y,"width":width,"height":height}))
}

pub fn audio_settings(raw: &Value, length: f64) -> Result<Value> {
    let mut audio = if raw.is_null() {
        Map::new()
    } else {
        object(raw, "audio")?
    };
    ensure!(
        !unknown_fields(&audio, &["preset", "fade_in", "fade_out"]),
        "audio supports preset, fade_in, fade_out"
    );
    let preset = field(&audio, "preset", &json!("none"))
        .as_str()
        .context("Audio preset must be none, voice or impulse-thin-voice")?
        .to_owned();
    ensure!(
        ["none", "voice", "impulse-thin-voice"].contains(&preset.as_str()),
        "Audio preset must be none, voice or impulse-thin-voice"
    );
    audio.entry("preset").or_insert(json!("none"));
    for key in ["fade_in", "fade_out"] {
        put_num(&mut audio, key, 0.0, key, 0.0, length)?;
    }
    Ok(Value::Object(audio))
}

pub fn keyframes(raw: &Value, defaults: &[(&str, f64, f64, f64)], length: f64) -> Result<Value> {
    if raw.is_null() {
        return Ok(json!([]));
    }
    let points = raw
        .as_array()
        .context("keyframes must be a list of at most 64 points")?;
    ensure!(
        points.len() <= 64,
        "keyframes must be a list of at most 64 points"
    );
    let mut previous: Map<String, Value> = defaults
        .iter()
        .map(|(key, value, _, _)| (key.to_string(), json!(value)))
        .collect();
    let initial = previous.clone();
    let mut result = Vec::<Value>::new();
    for raw_point in points {
        let point = object(raw_point, "Keyframe")?;
        ensure!(
            point
                .keys()
                .all(|key| ["time", "ease"].contains(&key.as_str())
                    || defaults.iter().any(|(name, _, _, _)| name == key)),
            "Unknown keyframe field"
        );
        let time = number(
            field(&point, "time", &Value::Null),
            "keyframe time",
            0.0,
            length,
        )?;
        ensure!(
            result
                .last()
                .is_none_or(|value| time > value["time"].as_f64().unwrap()),
            "Keyframe times must increase strictly"
        );
        let mode = point
            .get("ease")
            .unwrap_or(&json!("linear"))
            .as_str()
            .context("Unknown keyframe easing")?
            .to_owned();
        ensure!(EASINGS.contains(&mode.as_str()), "Unknown keyframe easing");
        let mut values = Map::new();
        for (key, _, low, high) in defaults {
            let value = number(field(&point, key, &previous[*key]), key, *low, *high)?;
            values.insert(key.to_string(), json!(value));
        }
        previous = values.clone();
        values.insert("time".into(), json!(time));
        values.insert("ease".into(), json!(mode));
        result.push(Value::Object(values));
    }
    if result
        .first()
        .is_some_and(|point| point["time"].as_f64().unwrap() > 0.0)
    {
        let mut point = initial;
        point.insert("time".into(), json!(0));
        point.insert("ease".into(), json!("linear"));
        result.insert(0, Value::Object(point));
    }
    Ok(json!(result))
}

pub fn fly_motion(raw: &Value, length: f64, fps: f64) -> Result<Value> {
    let motion = if raw.is_null() {
        Map::new()
    } else {
        object(raw, "Entrance/exit")?
    };
    ensure!(
        !unknown_fields(&motion, &["type", "duration", "ease", "travel"]),
        "Entrance/exit supports type, duration, ease and travel"
    );
    let kind =
        motion
            .get("type")
            .and_then(Value::as_str)
            .unwrap_or(if motion.contains_key("type") {
                ""
            } else {
                "none"
            });
    ensure!(
        ["none", "left", "right", "top", "bottom"].contains(&kind),
        "Movement direction must be none, left, right, top or bottom"
    );
    let mode =
        motion
            .get("ease")
            .and_then(Value::as_str)
            .unwrap_or(if motion.contains_key("ease") {
                ""
            } else {
                "smooth"
            });
    ensure!(
        EASINGS[..EASINGS.len() - 1].contains(&mode),
        "Unknown movement easing"
    );
    let duration =
        round_frames(num(&motion, "duration", 0.48, "movement duration", 0.01, 10.0)? * fps) as f64
            / fps;
    ensure!(
        kind == "none" || (duration >= 1.0 / fps && duration <= length + 1e-6),
        "Movement must last at least one frame and fit inside the overlay"
    );
    let mut result = json!({"type":kind,"duration":duration,"ease":mode});
    if let Some(travel) = motion.get("travel") {
        result["travel"] = json!(number(travel, "movement travel", 0.001, 4.0)?);
    }
    Ok(result)
}

pub fn normalize_motion_pair(
    item: &mut Map<String, Value>,
    length: f64,
    fps: f64,
    message: &str,
) -> Result<()> {
    let mut moving = 0.0;
    for key in ["entrance", "exit"] {
        let motion = fly_motion(field(item, key, &Value::Null), length, fps)?;
        if motion["type"] != "none" {
            moving += motion["duration"].as_f64().unwrap();
        }
        item.insert(key.into(), motion);
    }
    ensure!(moving <= length + 1e-6, "{message}");
    Ok(())
}

pub fn validate_annotations(raw: &Value, total: f64) -> Result<Value> {
    if raw.is_null() {
        return Ok(json!([]));
    }
    let mut annotations = raw
        .as_array()
        .cloned()
        .context("annotations must contain at most 64 outlines")?;
    ensure!(
        annotations.len() <= 64,
        "annotations must contain at most 64 outlines"
    );
    for value in &mut annotations {
        let mut annotation = object(value, "Annotation")?;
        let points = annotation
            .get("points")
            .and_then(Value::as_array)
            .context("An outline needs 2 to 512 normalized points")?;
        ensure!(
            (2..=512).contains(&points.len()),
            "An outline needs 2 to 512 normalized points"
        );
        let mut normalized = Vec::new();
        for point in points {
            let point = point
                .as_array()
                .filter(|point| point.len() == 2)
                .context("Each outline point needs [x,y]")?;
            normalized.push(json!([
                number(&point[0], "outline x", 0.0, 1.0)?,
                number(&point[1], "outline y", 0.0, 1.0)?
            ]));
        }
        annotation.insert("points".into(), json!(normalized));
        let start = put_num(&mut annotation, "start", 0.0, "outline start", 0.0, total)?;
        let end = put_num(
            &mut annotation,
            "end",
            total,
            "outline end",
            start + 0.01,
            total,
        )?;
        let length = end - start;
        for (key, default, low, high, name) in [
            ("draw_duration", 0.3, 0.0, length, "trace time"),
            ("fade_in", 0.0, 0.0, length, "outline fade in"),
            ("fade_out", 0.0, 0.0, length, "outline fade"),
            ("stroke", 0.004, 0.0005, 0.05, "outline stroke"),
            ("opacity", 1.0, 0.0, 1.0, "outline opacity"),
            ("fill_opacity", 0.0, 0.0, 1.0, "outline fill"),
        ] {
            put_num(&mut annotation, key, default, name, low, high)?;
        }
        annotation.entry("color").or_insert(json!("#ffffff"));
        ensure!(
            annotation["color"].as_str().is_some_and(is_color),
            "Outline color must be #RRGGBB"
        );
        ensure!(
            annotation.get("closed").is_none_or(Value::is_boolean),
            "outline.closed must be boolean"
        );
        annotation.entry("closed").or_insert(json!(true));
        *value = Value::Object(annotation);
    }
    Ok(json!(annotations))
}

pub fn validate_grid(raw: &Value) -> Result<Value> {
    if raw.is_null() {
        return Ok(Value::Null);
    }
    let grid = object(raw, "Rhythm grid")?;
    ensure!(
        !unknown_fields(&grid, &["bpm", "downbeat", "beats_per_bar"]),
        "Rhythm grid supports bpm, downbeat and beats_per_bar"
    );
    let meter = num(&grid, "beats_per_bar", 4.0, "beats per bar", 2.0, 12.0)?;
    ensure!(meter.fract() == 0.0, "Beats per bar must be a whole number");
    let bpm = match grid.get("bpm") {
        Some(value) if !value.is_null() => json!(number(value, "pulse tempo", 50.0, 240.0)?),
        _ => Value::Null,
    };
    let downbeat = match grid.get("downbeat") {
        Some(value) if !value.is_null() => json!(number(value, "downbeat time", 0.0, 864000.0)?),
        _ => Value::Null,
    };
    Ok(json!({"bpm":bpm,"downbeat":downbeat,"beats_per_bar":meter as i64}))
}

pub fn validate_cue(raw: &Value, time: f64, fps: f64, duration: f64) -> Result<Value> {
    let cue = object(raw, "A rhythm cue")?;
    ensure!(
        !unknown_fields(
            &cue,
            &["action", "offset_frames", "tolerance_frames", "phase"]
        ),
        "A rhythm cue supports action, offset_frames, tolerance_frames and phase"
    );
    let action = cue
        .get("action")
        .and_then(Value::as_str)
        .context("Rhythm cue action must be cut, accent or hold")?;
    ensure!(
        ["cut", "accent", "hold"].contains(&action),
        "Rhythm cue action must be cut, accent or hold"
    );
    let offset = num(&cue, "offset_frames", 0.0, "cue offset frames", -20.0, 20.0)?;
    let tolerance = num(
        &cue,
        "tolerance_frames",
        1.0,
        "cue tolerance frames",
        0.0,
        30.0,
    )?;
    ensure!(
        offset.fract() == 0.0 && tolerance.fract() == 0.0,
        "Cue offset and tolerance must use whole frames"
    );
    let phase = cue
        .get("phase")
        .and_then(Value::as_str)
        .unwrap_or(if cue.contains_key("phase") {
            ""
        } else {
            "start"
        });
    ensure!(
        ["start", "peak"].contains(&phase) && (action == "accent" || phase != "peak"),
        "Only timed accent cues can check an effect peak"
    );
    let target = round_frames(time * fps) + offset as i64;
    ensure!(
        target >= 0 && target < round_frames(duration * fps),
        "Rhythm cue target frame must be inside the movie"
    );
    let mut result =
        json!({"action":action,"offset_frames":offset as i64,"tolerance_frames":tolerance as i64});
    if action == "accent" {
        result["phase"] = json!(phase);
    }
    Ok(result)
}
