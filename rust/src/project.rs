//! Shared project normalization and frame-aware timeline inspection.

use anyhow::{Context, Result, ensure};
use serde_json::{Map, Value, json};
use std::collections::HashMap;
use std::path::{Path, PathBuf};

mod helpers;
pub mod plans;
#[cfg(test)]
mod tests;
pub use helpers::{
    EASINGS, audio_settings, crop_spec, fly_motion, keyframes, validate_annotations,
};

pub const IMAGE_EXTENSIONS: &[&str] = &["jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff"];
pub const FORMATS: &[&str] = &["mp4", "mkv", "mov", "webm", "avi", "gif"];
pub const TRANSITIONS: &[&str] = &[
    "cut",
    "fade",
    "wipeleft",
    "wiperight",
    "wipeup",
    "wipedown",
    "slideleft",
    "slideright",
    "circleopen",
    "circleclose",
    "pixelize",
    "dissolve",
    "radial",
    "diagtl",
    "smoothleft",
    "zoomin",
    "hlslice",
    "vdslice",
    "fadeblack",
    "fadewhite",
    "hblur",
    "smoothright",
    "smoothup",
    "smoothdown",
    "squeezeh",
    "squeezev",
    "pushleft",
    "pushright",
    "pushup",
    "pushdown",
    "impulse-light-leak",
    "impulse-wrapped-zoom",
    "flash-cut",
    "glow-cut",
    "aperture-cut",
    "negative-flash",
    "radial-whip",
    "negative-whip",
    "whip-left",
    "whip-right",
    "rgb-tear",
    "black-stutter",
    "layered-dissolve",
];

pub fn number(raw: &Value, name: &str, low: f64, high: f64) -> Result<f64> {
    let value = match raw {
        Value::Number(value) => value.as_f64(),
        Value::String(value) => parse_numeric_string(value),
        _ => None,
    }
    .with_context(|| format!("{name} must be a number"))?;
    ensure!(
        value.is_finite() && value >= low && value <= high,
        "{name} must be between {low} and {high}"
    );
    Ok(value)
}

fn parse_numeric_string(raw: &str) -> Option<f64> {
    // Match Python float() for numeric strings, including decimal Unicode
    // digits and digit separators. JSON numbers themselves never use these.
    const DECIMAL_ZEROES: &[u32] = &[
        0x30, 0x660, 0x6f0, 0x7c0, 0x966, 0x9e6, 0xa66, 0xae6, 0xb66, 0xbe6, 0xc66, 0xce6, 0xd66,
        0xde6, 0xe50, 0xed0, 0xf20, 0x1040, 0x1090, 0x17e0, 0x1810, 0x1946, 0x19d0, 0x1a80, 0x1a90,
        0x1b50, 0x1bb0, 0x1c40, 0x1c50, 0xa620, 0xa8d0, 0xa900, 0xa9d0, 0xa9f0, 0xaa50, 0xabf0,
        0xff10, 0x104a0, 0x10d30, 0x11066, 0x110f0, 0x11136, 0x111d0, 0x112f0, 0x11450, 0x114d0,
        0x11650, 0x116c0, 0x11730, 0x118e0, 0x11950, 0x11c50, 0x11d50, 0x11da0, 0x11f50, 0x16a60,
        0x16ac0, 0x16b50, 0x1d7ce, 0x1d7d8, 0x1d7e2, 0x1d7ec, 0x1d7f6, 0x1e140, 0x1e2f0, 0x1e4f0,
        0x1e950, 0x1fbf0,
    ];
    let mapped: String = raw
        .trim()
        .chars()
        .map(|ch| {
            let code = u32::from(ch);
            DECIMAL_ZEROES
                .iter()
                .find(|&&zero| code >= zero && code < zero + 10)
                .map_or(ch, |&zero| char::from(b'0' + (code - zero) as u8))
        })
        .collect();
    let bytes = mapped.as_bytes();
    for (index, &byte) in bytes.iter().enumerate() {
        if byte == b'_'
            && !(index > 0
                && index + 1 < bytes.len()
                && bytes[index - 1].is_ascii_digit()
                && bytes[index + 1].is_ascii_digit())
        {
            return None;
        }
    }
    mapped.replace('_', "").parse().ok()
}

pub fn round_frames(value: f64) -> i64 {
    value.round_ties_even() as i64
}

pub fn round_seconds(value: f64) -> f64 {
    // Rust's decimal formatting, like Python round(x, 6), rounds the represented
    // binary float directly instead of first multiplying and changing its value.
    format!("{value:.6}").parse().unwrap_or(value)
}

pub fn frame_at_or_after(time: f64, fps: f64) -> i64 {
    (time * fps - 1e-8).ceil() as i64
}

pub fn frame_at(time: f64, fps: f64) -> i64 {
    (time * fps + 1e-8).floor() as i64
}

pub fn duration(project: &Value) -> f64 {
    let fps = project["canvas"]["fps"].as_f64().unwrap_or(30.0);
    let frames: i64 = project["clips"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|clip| {
            round_frames(clip["duration"].as_f64().unwrap_or(0.0) * fps)
                - round_frames(clip["transition"]["duration"].as_f64().unwrap_or(0.0) * fps)
        })
        .sum();
    round_seconds(frames as f64 / fps)
}

pub fn render_batches(clips: &[Value], width: u64, height: u64) -> Result<Vec<(usize, usize)>> {
    let pixels = width
        .checked_mul(height)
        .context("Render dimensions overflow")?;
    ensure!(pixels > 0, "Render dimensions must be positive");
    let limit = (64_000_000 / pixels) as usize;
    let mut result = Vec::new();
    let mut first = 0;
    while first < clips.len() {
        let mut end = (first + limit).min(clips.len());
        if end < clips.len() {
            while end > first
                && clips[end - 1]["transition"]["duration"]
                    .as_f64()
                    .unwrap_or(0.0)
                    != 0.0
            {
                end -= 1;
            }
        }
        ensure!(
            end > first,
            "A continuous transition run exceeds the render memory budget. Add a cut or lower the resolution."
        );
        result.push((first, end));
        first = end;
    }
    Ok(result)
}

pub fn transition_default(kind: &str, fps: f64) -> f64 {
    let frames = match kind {
        "flash-cut" | "glow-cut" => Some(4),
        "aperture-cut" | "black-stutter" | "layered-dissolve" => Some(6),
        "negative-flash" => Some(1),
        "radial-whip" | "negative-whip" => Some(8),
        "whip-left" | "whip-right" => Some(5),
        "rgb-tear" => Some(16),
        _ => None,
    };
    (1.0 / fps).max(frames.map_or(0.5, |frames| f64::from(frames) / 24.0))
}

pub(super) fn object(raw: &Value, name: &str) -> Result<Map<String, Value>> {
    raw.as_object()
        .cloned()
        .with_context(|| format!("{name} must be an object"))
}

pub(super) fn field<'a>(
    object: &'a Map<String, Value>,
    key: &str,
    default: &'a Value,
) -> &'a Value {
    object.get(key).unwrap_or(default)
}

pub(super) fn num(
    object: &Map<String, Value>,
    key: &str,
    default: f64,
    name: &str,
    low: f64,
    high: f64,
) -> Result<f64> {
    number(field(object, key, &json!(default)), name, low, high)
}

pub(super) fn put_num(
    object: &mut Map<String, Value>,
    key: &str,
    default: f64,
    name: &str,
    low: f64,
    high: f64,
) -> Result<f64> {
    let value = num(object, key, default, name, low, high)?;
    object.insert(key.into(), json!(value));
    Ok(value)
}

pub(super) fn unknown_fields(object: &Map<String, Value>, allowed: &[&str]) -> bool {
    object.keys().any(|key| !allowed.contains(&key.as_str()))
}

fn string_choice<'a>(
    object: &'a Map<String, Value>,
    key: &str,
    default: &'a str,
    choices: &[&str],
    message: &str,
) -> Result<&'a str> {
    let value = match object.get(key) {
        Some(value) => value.as_str().context(message.to_owned())?,
        None => default,
    };
    ensure!(choices.contains(&value), "{message}");
    Ok(value)
}

pub fn truthy(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::Bool(value) => *value,
        Value::Number(value) => value.as_f64() != Some(0.0),
        Value::String(value) => !value.is_empty(),
        Value::Array(value) => !value.is_empty(),
        Value::Object(value) => !value.is_empty(),
    }
}

pub fn portable_path(path: &Path) -> String {
    let value = path.to_string_lossy();
    if let Some(unc) = value.strip_prefix(r"\\?\UNC\") {
        format!(r"\\{unc}")
    } else {
        value.strip_prefix(r"\\?\").unwrap_or(&value).to_owned()
    }
}

fn expanded(path: &str) -> Result<PathBuf> {
    if path == "~" || path.starts_with("~/") || path.starts_with("~\\") {
        let home = std::env::var_os("USERPROFILE")
            .or_else(|| std::env::var_os("HOME"))
            .context("Cannot expand the home directory")?;
        Ok(PathBuf::from(home).join(path.get(2..).unwrap_or("")))
    } else {
        Ok(PathBuf::from(path))
    }
}

fn media_name(raw: &Value) -> Result<&str> {
    raw.as_str()
        .filter(|name| !name.trim().is_empty())
        .context("A local media path is required")
}

pub fn local_file(raw: &Value, base: &Path) -> Result<String> {
    resolve_file(media_name(raw)?, base)
}

fn resolve_file(name: &str, base: &Path) -> Result<String> {
    let path = expanded(name)?;
    let absolute = if path.is_absolute() {
        path
    } else {
        base.join(path)
    };
    ensure!(absolute.is_file(), "File not found: {}", absolute.display());
    Ok(portable_path(&absolute.canonicalize()?))
}

// Split clips often share a file. Resolve each exact spelling once per
// validation, never across project folders, edit steps or publication.
struct ProjectFiles<'a> {
    base: &'a Path,
    resolved: HashMap<String, String>,
}

impl ProjectFiles<'_> {
    fn resolve(&mut self, raw: &Value) -> Result<String> {
        let name = media_name(raw)?;
        if let Some(path) = self.resolved.get(name) {
            return Ok(path.clone());
        }
        let path = resolve_file(name, self.base)?;
        self.resolved.insert(name.to_owned(), path.clone());
        Ok(path)
    }
}

fn is_image(path: &str) -> bool {
    Path::new(path)
        .extension()
        .and_then(|value| value.to_str())
        .is_some_and(|value| IMAGE_EXTENSIONS.contains(&value.to_ascii_lowercase().as_str()))
}

fn array(raw: &Value, name: &str, limit: usize) -> Result<Vec<Value>> {
    let value = raw
        .as_array()
        .with_context(|| format!("{name} must be a list"))?;
    ensure!(value.len() <= limit, "{name} has more than {limit} entries");
    Ok(value.clone())
}

pub fn validate(raw: &Value, base: &Path) -> Result<Value> {
    let mut files = ProjectFiles {
        base,
        resolved: HashMap::new(),
    };
    let mut project = object(raw, "Project")?;
    let version = project.get("version").unwrap_or(&Value::Null);
    ensure!(
        version.is_null() && !project.contains_key("version")
            || version.as_f64() == Some(1.0)
            || *version == Value::Bool(true),
        "Unsupported project version; expected 1"
    );
    let mut canvas = object(field(&project, "canvas", &json!({})), "canvas")?;
    for (key, default) in [("width", 854.0), ("height", 480.0)] {
        let value = num(&canvas, key, default, key, 64.0, 3840.0)?;
        ensure!(
            value.fract() == 0.0 && value as i64 % 2 == 0,
            "{key} must be an even integer"
        );
        canvas.insert(key.into(), json!(value as i64));
    }
    let fps = put_num(&mut canvas, "fps", 30.0, "fps", 1.0, 60.0)?;
    string_choice(
        &canvas,
        "fit",
        "cover",
        &["cover", "contain"],
        "canvas.fit must be cover or contain",
    )?;
    canvas.entry("fit").or_insert(json!("cover"));
    let default_fit = canvas["fit"].as_str().unwrap().to_owned();
    let width = canvas["width"].as_u64().unwrap();
    let height = canvas["height"].as_u64().unwrap();
    project.insert("canvas".into(), Value::Object(canvas));
    let mut clips = array(field(&project, "clips", &Value::Null), "clips", 128)?;
    ensure!(
        !clips.is_empty(),
        "A project needs 1 to 128 clips (join longer projects in batches)"
    );
    let clip_count = clips.len();
    let shortest = 0.1_f64.min(1_i64.max(round_frames(0.1 * fps)) as f64 / fps);
    for (index, value) in clips.iter_mut().enumerate() {
        let mut clip = object(value, &format!("Clip {}", index + 1))?;
        let path = files.resolve(field(&clip, "path", &Value::Null))?;
        clip.insert("path".into(), json!(path));
        let length = num(&clip, "duration", 3.0, "clip duration", shortest, 86400.0)?;
        let length = (86400.0 * fps)
            .floor()
            .min(round_frames(length * fps).max(1) as f64)
            / fps;
        clip.insert("duration".into(), json!(length));
        let effects = crate::effects::normalize_effects(
            field(&clip, "effects", &Value::Null),
            fps,
            Some(length),
        )?;
        clip.insert("effects".into(), effects);
        put_num(&mut clip, "start", 0.0, "clip start", 0.0, 864000.0)?;
        let speed = put_num(&mut clip, "speed", 1.0, "clip speed", 0.25, 4.0)?;
        if clip.get("freeze_at").is_some_and(|value| !value.is_null()) {
            ensure!(
                !is_image(&path),
                "freeze_at applies to video; images are already still"
            );
            let frozen = number(&clip["freeze_at"], "freeze source time", 0.0, 864000.0)?;
            clip.insert("freeze_at".into(), json!(frozen));
            ensure!(
                speed == 1.0,
                "A freeze frame has no playback speed; use speed 1"
            );
        }
        put_num(&mut clip, "volume", 1.0, "clip volume", 0.0, 4.0)?;
        let crop = crop_spec(field(&clip, "crop", &Value::Null))?;
        clip.insert("crop".into(), crop);
        let audio = audio_settings(field(&clip, "audio", &Value::Null), length)?;
        clip.insert("audio".into(), audio);
        let points = keyframes(
            field(&clip, "keyframes", &Value::Null),
            &[
                ("zoom", 1.0, 1.0, 8.0),
                ("x", 0.5, 0.0, 1.0),
                ("y", 0.5, 0.0, 1.0),
            ],
            length,
        )?;
        clip.insert("keyframes".into(), points);
        string_choice(
            &clip,
            "motion",
            "none",
            &["none", "zoom-in", "zoom-out"],
            "motion must be none, zoom-in or zoom-out",
        )?;
        clip.entry("motion").or_insert(json!("none"));
        string_choice(
            &clip,
            "fit",
            &default_fit,
            &["cover", "contain"],
            "Clip fit must be cover or contain",
        )?;
        let mut transition = object(
            field(&clip, "transition", &json!({"type":"fade"})),
            "transition",
        )?;
        let kind = string_choice(
            &transition,
            "type",
            "fade",
            TRANSITIONS,
            "Unknown transition",
        )?
        .to_owned();
        transition.entry("type").or_insert(json!("fade"));
        let easing = if kind.starts_with("push") {
            "fast"
        } else {
            "linear"
        };
        string_choice(
            &transition,
            "ease",
            easing,
            &EASINGS[..EASINGS.len() - 1],
            "Unknown transition easing",
        )?;
        transition.entry("ease").or_insert(json!(easing));
        let span = if kind == "cut" || index == clip_count - 1 {
            0.0
        } else {
            num(
                &transition,
                "duration",
                transition_default(&kind, fps),
                "transition duration",
                0.05_f64.min(1.0 / fps),
                10.0,
            )?
        };
        let span = (10.0 * fps).floor().min(round_frames(span * fps) as f64) / fps;
        ensure!(
            kind == "cut" || index == clip_count - 1 || span > 0.0,
            "Transition is shorter than one output frame"
        );
        transition.insert("duration".into(), json!(span));
        clip.insert("transition".into(), Value::Object(transition));
        *value = Value::Object(clip);
    }
    for (index, clip) in clips.iter().enumerate() {
        let incoming = if index == 0 {
            0.0
        } else {
            clips[index - 1]["transition"]["duration"].as_f64().unwrap()
        };
        let overlap = round_frames(incoming * fps)
            + round_frames(clip["transition"]["duration"].as_f64().unwrap() * fps);
        ensure!(
            overlap < round_frames(clip["duration"].as_f64().unwrap() * fps),
            "Clip {}: transitions consume the entire clip; shorten transitions or lengthen clip",
            index + 1
        );
    }
    render_batches(&clips, width, height)?;
    project.insert("clips".into(), Value::Array(clips));
    let total = duration(&Value::Object(project.clone()));
    let effects = crate::effects::normalize_effects(
        field(&project, "effects", &Value::Null),
        fps,
        Some(total),
    )?;
    project.insert("effects".into(), effects);
    if let Some(grid) = project.get("rhythm_grid") {
        let grid = helpers::validate_grid(grid)?;
        project.insert("rhythm_grid".into(), grid);
    }
    let mut markers = array(field(&project, "markers", &json!([])), "markers", 128)?;
    for marker in &mut markers {
        let mut entry = object(marker, "Marker")?;
        ensure!(
            entry.contains_key("time")
                && entry.contains_key("label")
                && !unknown_fields(&entry, &["time", "label", "rhythm"]),
            "Each marker needs time and label, with an optional rhythm cue"
        );
        let label = entry["label"]
            .as_str()
            .context("Marker label must contain 1 to 120 characters")?
            .trim();
        ensure!(
            !label.is_empty() && label.chars().count() <= 120,
            "Marker label must contain 1 to 120 characters"
        );
        entry.insert("label".into(), json!(label));
        let time = put_num(&mut entry, "time", 0.0, "marker time", 0.0, total)?;
        ensure!(
            time < round_frames(total * fps) as f64 / fps,
            "Marker time must be before the movie ends"
        );
        if let Some(cue) = entry.get("rhythm") {
            let cue = helpers::validate_cue(cue, time, fps, total)?;
            entry.insert("rhythm".into(), cue);
        }
        *marker = Value::Object(entry);
    }
    markers.sort_by(|left, right| {
        left["time"]
            .as_f64()
            .unwrap()
            .total_cmp(&right["time"].as_f64().unwrap())
    });
    project.insert("markers".into(), json!(markers));
    let annotations = validate_annotations(field(&project, "annotations", &Value::Null), total)?;
    project.insert("annotations".into(), annotations);
    let overlays = normalize_overlays(
        field(&project, "overlays", &json!([])),
        &mut files,
        total,
        fps,
    )?;
    project.insert("overlays".into(), overlays);
    let export = normalize_export(field(
        &project,
        "export",
        &json!({"filename":"movie.mp4","quality":20,"codec":"h264"}),
    ))?;
    project.insert("export".into(), export);
    let texts = normalize_texts(
        field(&project, "texts", &json!([])),
        width as f64,
        total,
        fps,
    )?;
    project.insert("texts".into(), texts);
    if project.get("music").is_some_and(truthy) {
        let music = normalize_music(&project["music"], &mut files, total)?;
        project.insert("music".into(), music);
    }
    let tracks = normalize_audio_tracks(
        field(&project, "audio_tracks", &json!([])),
        &mut files,
        total,
    )?;
    project.insert("audio_tracks".into(), tracks);
    project.insert("version".into(), json!(1));
    Ok(Value::Object(project))
}

fn normalize_overlays(
    raw: &Value,
    files: &mut ProjectFiles<'_>,
    total: f64,
    fps: f64,
) -> Result<Value> {
    let mut overlays = array(raw, "overlays", 32)?;
    for value in &mut overlays {
        let mut overlay = object(value, "Overlay")?;
        let source = files.resolve(field(&overlay, "path", &Value::Null))?;
        overlay.insert("path".into(), json!(source));
        for (key, default, low, high) in [
            ("start", 0.0, 0.0, total),
            ("source_start", 0.0, 0.0, 864000.0),
            ("opacity", 1.0, 0.0, 1.0),
            ("width", 1.0, 0.02, 1.0),
            ("x", 0.0, 0.0, 1.0),
            ("y", 0.0, 0.0, 1.0),
            ("offset_x", 0.0, -4.0, 4.0),
            ("offset_y", 0.0, -4.0, 4.0),
        ] {
            put_num(
                &mut overlay,
                key,
                default,
                &format!("overlay {key}"),
                low,
                high,
            )?;
        }
        let start = overlay["start"].as_f64().unwrap();
        let end = put_num(
            &mut overlay,
            "end",
            total,
            "overlay end",
            start + 0.01,
            total,
        )?;
        let length = end - start;
        string_choice(
            &overlay,
            "fit",
            "contain",
            &["contain", "cover"],
            "Overlay fit must be contain or cover",
        )?;
        overlay.entry("fit").or_insert(json!("contain"));
        put_num(
            &mut overlay,
            "rotation",
            0.0,
            "overlay rotation",
            -360.0,
            360.0,
        )?;
        let crop = crop_spec(field(&overlay, "crop", &Value::Null))?;
        overlay.insert("crop".into(), crop);
        for key in ["fade_in", "fade_out"] {
            put_num(&mut overlay, key, 0.0, key, 0.0, length)?;
        }
        let defaults: Vec<_> = [
            ("width", 0.02, 1.0),
            ("x", 0.0, 1.0),
            ("y", 0.0, 1.0),
            ("rotation", -360.0, 360.0),
            ("offset_x", -4.0, 4.0),
            ("offset_y", -4.0, 4.0),
        ]
        .into_iter()
        .map(|(key, low, high)| (key, overlay[key].as_f64().unwrap(), low, high))
        .collect();
        let points = keyframes(
            field(&overlay, "keyframes", &Value::Null),
            &defaults,
            length,
        )?;
        overlay.insert("keyframes".into(), points);
        helpers::normalize_motion_pair(
            &mut overlay,
            length,
            fps,
            "Entrance and exit durations overlap; shorten the moves or lengthen the overlay",
        )?;
        if overlay.get("mask").is_some_and(truthy) {
            let mask = files.resolve(&overlay["mask"])?;
            overlay.insert("mask".into(), json!(mask));
            let source_start = overlay["source_start"].as_f64().unwrap();
            put_num(
                &mut overlay,
                "mask_start",
                source_start,
                "mask source start",
                0.0,
                864000.0,
            )?;
        }
        if overlay.get("chroma").is_some_and(|value| !value.is_null()) {
            let chroma = object(&overlay["chroma"], "chroma")?;
            let color = chroma
                .get("color")
                .and_then(Value::as_str)
                .filter(|value| helpers::is_color(value))
                .context("chroma.color must be #RRGGBB")?;
            let normalized = json!({"color":color,"similarity":num(&chroma,"similarity",0.12,"chroma similarity",0.01,1.0)?,"blend":num(&chroma,"blend",0.05,"chroma blend",0.0,1.0)?});
            overlay.insert("chroma".into(), normalized);
        }
        *value = Value::Object(overlay);
    }
    Ok(json!(overlays))
}

fn normalize_export(raw: &Value) -> Result<Value> {
    let mut export = object(raw, "export")?;
    let filename = export
        .get("filename")
        .cloned()
        .unwrap_or(json!("movie.mp4"));
    let filename = filename
        .as_str()
        .filter(|name| {
            !name.is_empty() && !name.contains(['/', '\\', ':', '<', '>', '"', '|', '?', '*'])
        })
        .context("export.filename must be a video filename without folder separators")?;
    let extension = Path::new(filename)
        .extension()
        .and_then(|value| value.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    ensure!(
        FORMATS.contains(&extension.as_str()),
        "export.filename must be a video filename without folder separators"
    );
    export.entry("filename").or_insert(json!(filename));
    let quality = put_num(&mut export, "quality", 20.0, "export quality", 0.0, 40.0)?;
    ensure!(quality.fract() == 0.0, "export quality must be an integer");
    let bitrate = num(
        &export,
        "audio_bitrate",
        192.0,
        "AAC export bitrate",
        96.0,
        320.0,
    )?;
    ensure!(
        bitrate.fract() == 0.0,
        "AAC export bitrate must be a whole number of kbps"
    );
    export.insert("audio_bitrate".into(), json!(bitrate as i64));
    string_choice(
        &export,
        "codec",
        "h264",
        &["h264", "h265", "vp9"],
        "Unknown export codec",
    )?;
    export.entry("codec").or_insert(json!("h264"));
    Ok(Value::Object(export))
}

fn normalize_texts(raw: &Value, width: f64, total: f64, fps: f64) -> Result<Value> {
    let mut texts = array(raw, "texts", 256)?;
    for value in &mut texts {
        let mut text = object(value, "Text")?;
        ensure!(
            text.get("text")
                .and_then(Value::as_str)
                .is_some_and(|value| value.chars().count() <= 2000),
            "Each overlay needs text (up to 2000 characters)"
        );
        let start = put_num(&mut text, "start", 0.0, "text start", 0.0, total)?;
        let end = put_num(&mut text, "end", total, "text end", start + 0.01, total)?;
        let length = end - start;
        for (key, default, low, high, name) in [
            ("size", width / 14.0, 8.0, 500.0, "text size"),
            ("y", 0.5, 0.05, 0.95, "text vertical position"),
            ("width", 0.88, 0.1, 0.98, "text width"),
            ("x", 0.5, 0.0, 1.0, "text horizontal position"),
        ] {
            put_num(&mut text, key, default, name, low, high)?;
        }
        if text.contains_key("font_face") {
            string_choice(
                &text,
                "font_face",
                "",
                &["story-serif", "reading-serif", "caption-sans", "pixel-mono"],
                "Unknown caption font face",
            )?;
        }
        if text.contains_key("stroke_ratio") {
            put_num(
                &mut text,
                "stroke_ratio",
                0.0,
                "caption stroke ratio",
                0.015,
                0.22,
            )?;
        }
        if text.contains_key("balance_lines") {
            ensure!(
                text["balance_lines"].is_boolean(),
                "Caption balance_lines must be true or false"
            );
        }
        if let Some(color) = text.get("stroke_color") {
            ensure!(
                color.as_str().is_some_and(helpers::is_color),
                "Caption stroke color must be #RRGGBB"
            );
        }
        for key in ["fade_in", "fade_out"] {
            put_num(&mut text, key, 0.0, key, 0.0, length)?;
        }
        if text.get("reveal").is_some_and(|value| !value.is_null()) {
            let reveal = object(&text["reveal"], "reveal")?;
            ensure!(
                !unknown_fields(&reveal, &["duration", "from"]),
                "Text reveal supports duration and from"
            );
            let seconds = number(
                field(&reveal, "duration", &Value::Null),
                "text reveal duration",
                0.01,
                length,
            )?;
            let start = num(&reveal, "from", 0.0, "starting reveal width", 0.0, 1.0)?;
            text.insert("reveal".into(), json!({"duration":seconds,"from":start}));
        }
        helpers::normalize_motion_pair(
            &mut text,
            length,
            fps,
            "Text entrance and exit durations overlap",
        )?;
        *value = Value::Object(text);
    }
    Ok(json!(texts))
}

fn normalize_music(raw: &Value, files: &mut ProjectFiles<'_>, total: f64) -> Result<Value> {
    let mut music = object(raw, "music")?;
    let source = files.resolve(field(&music, "path", &Value::Null))?;
    music.insert("path".into(), json!(source));
    for (key, default, low, high, name) in [
        ("start", 0.0, 0.0, 864000.0, "music start"),
        ("volume", 0.65, 0.0, 4.0, "music volume"),
        ("fade_in", 0.15, 0.0, total, "music fade in"),
        ("fade_out", 0.5, 0.0, total, "music fade out"),
    ] {
        put_num(&mut music, key, default, name, low, high)?;
    }
    ensure!(
        music.get("duck").is_none_or(Value::is_boolean),
        "music.duck must be true or false"
    );
    Ok(Value::Object(music))
}

fn normalize_audio_tracks(raw: &Value, files: &mut ProjectFiles<'_>, total: f64) -> Result<Value> {
    let mut tracks = array(raw, "audio_tracks", 64)?;
    for value in &mut tracks {
        let mut track = object(value, "Audio track")?;
        let source = files.resolve(field(&track, "path", &Value::Null))?;
        track.insert("path".into(), json!(source));
        let start = put_num(&mut track, "start", 0.0, "audio timeline start", 0.0, total)?;
        put_num(
            &mut track,
            "source_start",
            0.0,
            "audio source start",
            0.0,
            864000.0,
        )?;
        let length = put_num(
            &mut track,
            "duration",
            total - start,
            "audio duration",
            0.01,
            total - start,
        )?;
        put_num(&mut track, "volume", 1.0, "audio volume", 0.0, 4.0)?;
        string_choice(
            &track,
            "role",
            "sfx",
            &["voice", "sfx"],
            "Audio role must be voice or sfx",
        )?;
        track.entry("role").or_insert(json!("sfx"));
        let audio = audio_settings(field(&track, "audio", &Value::Null), length)?;
        track.insert("audio".into(), audio);
        *value = Value::Object(track);
    }
    Ok(json!(tracks))
}

fn timing(start: i64, end: i64, fps: f64) -> Map<String, Value> {
    json!({"start":round_seconds(start as f64/fps),"end":round_seconds(end as f64/fps),"duration":round_seconds((end-start) as f64/fps),"start_frame":start,"end_frame":end,"frames":end-start}).as_object().unwrap().clone()
}

fn collect_accents(
    result: &mut Vec<Value>,
    effects: &Value,
    clip: Option<usize>,
    origin: i64,
    fps: f64,
) {
    for accent in effects["accents"].as_array().into_iter().flatten() {
        let first = origin + round_frames(accent["start"].as_f64().unwrap() * fps);
        let last = first + round_frames(accent["duration"].as_f64().unwrap() * fps);
        let mut entry = timing(first, last, fps);
        entry.extend(json!({"index":result.len()+1,"scope":if clip.is_some(){"clip"}else{"movie"},"clip":clip,"type":accent["type"],"strength":accent["strength"],"local_start":accent["start"]}).as_object().unwrap().clone());
        for key in ["x", "y", "angle"] {
            if let Some(value) = accent.get(key) {
                entry.insert(key.into(), value.clone());
            }
        }
        result.push(Value::Object(entry));
    }
}

pub fn inspect(raw: &Value, base: &Path, at: Option<f64>) -> Result<Value> {
    let project = validate(raw, base)?;
    let fps = project["canvas"]["fps"].as_f64().unwrap();
    let mut cursor = 0;
    let mut clips = Vec::new();
    let mut transitions = Vec::new();
    let mut accents = Vec::new();
    collect_accents(&mut accents, &project["effects"], None, 0, fps);
    for (index, clip) in project["clips"].as_array().unwrap().iter().enumerate() {
        let frames = round_frames(clip["duration"].as_f64().unwrap() * fps);
        let overlap = round_frames(clip["transition"]["duration"].as_f64().unwrap() * fps);
        let image = is_image(clip["path"].as_str().unwrap());
        let frozen = clip.get("freeze_at").is_some_and(|value| !value.is_null());
        let mut entry = timing(cursor, cursor + frames, fps);
        entry.extend(json!({"index":index+1,"path":clip["path"],"speed":clip["speed"],"effects":clip["effects"],"freeze_at":clip.get("freeze_at").unwrap_or(&Value::Null),"keyframes":clip["keyframes"],"kind":if image{"image"}else if frozen{"freeze"}else{"video"}}).as_object().unwrap().clone());
        let sample = if frozen {
            clip["freeze_at"].as_f64().unwrap()
        } else if image {
            0.0
        } else {
            clip["start"].as_f64().unwrap()
        };
        let end = if image || frozen {
            sample
        } else {
            round_seconds(
                clip["start"].as_f64().unwrap()
                    + clip["duration"].as_f64().unwrap() * clip["speed"].as_f64().unwrap(),
            )
        };
        entry.insert(
            "source".into(),
            json!({"start":sample,"end":end,"held":image||frozen}),
        );
        if let Some(key) = clip.get("key") {
            entry.insert("key".into(), key.clone());
        }
        clips.push(Value::Object(entry));
        collect_accents(&mut accents, &clip["effects"], Some(index + 1), cursor, fps);
        if overlap > 0 {
            let mut transition = timing(cursor + frames - overlap, cursor + frames, fps);
            transition.extend(json!({"from_clip":index+1,"to_clip":index+2,"type":clip["transition"]["type"],"ease":clip["transition"]["ease"]}).as_object().unwrap().clone());
            transitions.push(Value::Object(transition));
        }
        cursor += frames - overlap;
    }
    let total = cursor as f64 / fps;
    let mut result = json!({"status":"inspected","duration":round_seconds(total),"frames":cursor,"fps":fps,"canvas":project["canvas"],"clips":clips,"transitions":transitions,"effect_accents":accents,"music":project.get("music").unwrap_or(&Value::Null),"time_convention":"Seconds on the output timeline; end is exclusive. Frames begin at zero. No source probing or rendering."});
    for key in ["texts", "annotations", "overlays", "audio_tracks"] {
        let mut items = Vec::new();
        for (index, item) in project[key].as_array().unwrap().iter().enumerate() {
            let start = item["start"].as_f64().unwrap();
            let end = if key == "audio_tracks" {
                start + item["duration"].as_f64().unwrap()
            } else {
                item["end"].as_f64().unwrap()
            };
            let mut entry = json!({"index":index+1}).as_object().unwrap().clone();
            entry.extend(item.as_object().unwrap().clone());
            entry.extend(timing(
                frame_at_or_after(start, fps),
                frame_at_or_after(end, fps),
                fps,
            ));
            entry.insert("requested_start".into(), json!(start));
            entry.insert("requested_end".into(), json!(end));
            items.push(Value::Object(entry));
        }
        result[key] = json!(items);
    }
    let markers: Vec<_> = project["markers"]
        .as_array()
        .unwrap()
        .iter()
        .enumerate()
        .map(|(index, marker)| {
            let mut entry = marker.as_object().unwrap().clone();
            entry.insert("index".into(), json!(index + 1));
            entry.insert(
                "frame".into(),
                json!(frame_at(marker["time"].as_f64().unwrap(), fps)),
            );
            Value::Object(entry)
        })
        .collect();
    result["markers"] = json!(markers);
    if let Some(at) = at {
        number(&json!(at), "inspect time", 0.0, total)?;
        let frame = cursor.min(frame_at(at, fps));
        let mut now = json!({"requested_time":at,"frame":frame,"frame_time":round_seconds(frame as f64/fps),"outside":frame>=cursor,"music_active":project.get("music").is_some_and(truthy)&&frame<cursor});
        for key in [
            "clips",
            "texts",
            "annotations",
            "overlays",
            "audio_tracks",
            "effect_accents",
        ] {
            now[key] = json!(
                result[key]
                    .as_array()
                    .unwrap()
                    .iter()
                    .filter(|item| item["start_frame"].as_i64().unwrap() <= frame
                        && frame < item["end_frame"].as_i64().unwrap())
                    .map(|item| item["index"].clone())
                    .collect::<Vec<_>>()
            );
        }
        now["transitions"] = json!(
            result["transitions"]
                .as_array()
                .unwrap()
                .iter()
                .filter(|item| item["start_frame"].as_i64().unwrap() <= frame
                    && frame < item["end_frame"].as_i64().unwrap())
                .cloned()
                .collect::<Vec<_>>()
        );
        result["at"] = now;
    }
    Ok(result)
}
