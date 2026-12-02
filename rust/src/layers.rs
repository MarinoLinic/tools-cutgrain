use anyhow::{Context, Result, bail, ensure};
use regex::Regex;
use serde_json::{Value, json};
use std::path::Path;
use std::sync::LazyLock;

pub const CAPTION_STYLES: [&str; 4] = ["storybook", "storybook-reading", "short-bold", "pixel"];
const GRAPHICS: [(&str, &str); 6] = [
    ("letterbox-open", "Letterbox opening"),
    ("scan-line", "Exposure scan line"),
    ("amber-flare", "Amber flare"),
    ("starburst", "Starburst"),
    ("white-tick", "White exposure frame"),
    ("prismatic-ring", "Prismatic ring"),
];

pub fn graphic_name(value: &str) -> Option<&'static str> {
    GRAPHICS
        .iter()
        .find(|(kind, _)| *kind == value)
        .map(|(_, label)| *label)
}

pub fn caption_defaults(name: &str, width: f64, duration: f64) -> Result<Value> {
    let (face, size, color, stroke, ratio, y, width_ratio) = match name {
        "storybook" => (
            "story-serif",
            0.069,
            "#fff4dc",
            "#282013",
            0.062,
            0.848,
            0.80,
        ),
        "storybook-reading" => (
            "reading-serif",
            44. / 540.,
            "#fff4e3",
            "#2b2118",
            0.070,
            0.845,
            0.82,
        ),
        "short-bold" => (
            "caption-sans",
            0.067,
            "#fffdf5",
            "#202223",
            0.075,
            0.848,
            0.80,
        ),
        "pixel" => (
            "pixel-mono",
            0.064,
            "#fff2cb",
            "#282439",
            0.072,
            0.848,
            0.82,
        ),
        _ => bail!("Unknown caption style {name:?}"),
    };
    Ok(
        json!({"font_face":face,"size":(width*size).round_ties_even().max(8.),"color":color,
        "stroke_color":stroke,"stroke_ratio":ratio,"y":y,"width":width_ratio,
        "fade_in":0.088_f64.min(duration*0.23),"balance_lines":true,
        "entrance":{"type":"bottom","duration":0.135_f64.min(duration*0.32),"ease":"smooth","travel":0.012}}),
    )
}

fn stamp(value: &str) -> Result<f64> {
    let mut stamp = 0.;
    let mut factor = 1.;
    for segment in value.replace(',', ".").rsplit(':') {
        stamp += segment.parse::<f64>()? * factor;
        factor *= 60.;
    }
    Ok(stamp)
}

pub fn captions(text: &str, width: f64, style: Option<&str>) -> Result<Vec<Value>> {
    static BLOCKS: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"\n\s*\n").expect("caption block regex"));
    static TIMING: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"^\s*([\d:.,]+)\s+-->\s+([\d:.,]+)(?:\s+.*)?$")
            .expect("caption timestamp regex")
    });
    static TAGS: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"<[^>]+>").expect("caption tag regex"));

    let text = text.replace('\r', "");
    let mut cues = Vec::new();
    for block in BLOCKS.split(text.trim()) {
        let mut lines = block.lines();
        let Some(timing) = lines.find(|line| line.contains("-->")) else {
            continue;
        };
        let matching = TIMING
            .captures(timing)
            .context("Malformed caption timestamp")?;
        let (start, end) = (stamp(&matching[1])?, stamp(&matching[2])?);
        ensure!(
            start >= 0. && start < end,
            "Caption end must follow its start"
        );
        let body = lines.collect::<Vec<_>>().join("\n");
        let words = TAGS.replace_all(&body, "");
        if words.trim().is_empty() {
            continue;
        }
        let mut cue = json!({"text": words.trim(),"start":start,"end":end,"size":width/14.,"y":0.82,"width":0.88});
        if let Some(style) = style {
            ensure!(
                (64.0..=7680.).contains(&width),
                "Styled captions need a valid canvas width"
            );
            let defaults = caption_defaults(style, width, end - start)?;
            cue.as_object_mut()
                .expect("caption object")
                .extend(defaults.as_object().expect("style object").clone());
        }
        cues.push(cue);
        ensure!(
            cues.len() <= 256,
            "Expected 1 to 256 timed SRT/WebVTT captions"
        );
    }
    ensure!(
        !cues.is_empty(),
        "Expected 1 to 256 timed SRT/WebVTT captions"
    );
    Ok(cues)
}

pub fn graphic(
    root: &Path,
    preset: &str,
    at: Option<f64>,
    duration: f64,
    fps: f64,
) -> Result<Vec<Value>> {
    let label = graphic_name(preset).context("Choose a stock graphic effect")?;
    ensure!((1.0..=60.).contains(&fps), "Invalid graphic frame rate");
    ensure!(
        (1. / fps - 1e-6..=128. * 86400.).contains(&duration),
        "Invalid graphic timeline duration"
    );
    let maximum: f64 = if preset == "letterbox-open" { 1.5 } else { 1. };
    let at = at.unwrap_or_else(|| maximum.min(duration / 3.));
    ensure!(
        (0.0..=duration + 1e-6).contains(&at),
        "Invalid graphic time"
    );
    let total = (duration * fps).round_ties_even() as i64;
    let at_frame = (total - 1).min((at.min(duration) * fps).round_ties_even() as i64);
    let secs = |frame: i64| frame as f64 / fps;
    let length = |refs: i64| ((refs as f64 * fps / 24.).round_ties_even() as i64).max(1);
    let stop = |frame| duration.min(secs(frame));
    let layer = |file: &str, name: &str, start, end| {
        json!({"path":root.join("video_tools").join("assets").join("rhythm").join(file),
        "name":name,"start":start,"end":end,"width":1,"x":0.5,"y":0.5})
    };

    Ok(match preset {
        "letterbox-open" => {
            let opening = length(13).min(total - at_frame);
            [("top", 0), ("bottom", 1)]
                .into_iter()
                .map(|(side, y)| {
                    let mut row = layer(
                        "letterbox-120.png",
                        &format!("Letterbox {side} bar"),
                        0.,
                        stop(at_frame + opening),
                    );
                    row["y"] = json!(y);
                    row["exit"] = json!({"type":side,"duration":secs(opening),"ease":"ease-in"});
                    row
                })
                .collect()
        }
        "scan-line" => {
            let (start, end) = (secs(at_frame), stop(at_frame + length(11)));
            let span = end - start;
            let edge = if total - at_frame == 1 {
                0.
            } else {
                secs(length(2)).min(span / 2.)
            };
            let points: Vec<_> = [434,434,527,453,490,564,379,360,434,397,398].iter().enumerate()
                .map(|(step, row)| json!({"time":(span*step as f64/11.-1e-6).max(0.),"y":f64::from(row-15)/690.,"ease":"hold"}))
                .collect();
            let mut warm = layer("amber-ignition.png", "Warm exposure veil", start, end);
            let mut scan = layer(
                "exposure-strip.png",
                "Moving exposure scan line",
                start,
                end,
            );
            warm["opacity"] = json!(0.26);
            scan["opacity"] = json!(0.73);
            for row in [&mut warm, &mut scan] {
                row["fade_in"] = json!(edge);
                row["fade_out"] = json!(edge);
            }
            scan["y"] = points[0]["y"].clone();
            scan["keyframes"] = json!(points);
            vec![warm, scan]
        }
        "white-tick" => {
            let mut row = layer("white-frame.png", label, secs(at_frame), stop(at_frame + 1));
            row["fit"] = json!("cover");
            vec![row]
        }
        "prismatic-ring" => {
            let mut row = layer(
                "prismatic-ring.mov",
                label,
                secs(at_frame),
                stop(at_frame + length(11)),
            );
            row["opacity"] = json!(0.76);
            vec![row]
        }
        _ => {
            let amber = preset == "amber-flare";
            let first = (at_frame - length(1)).max(0);
            let end = stop(at_frame + length(if amber { 9 } else { 6 }));
            let tail = end - secs(at_frame);
            let hold = if amber {
                (tail - 1. / fps).max(0.).min(1. / fps)
            } else {
                0.
            };
            let mut row = layer(
                if amber {
                    "amber-ignition.png"
                } else {
                    "crossfire-rays.png"
                },
                label,
                secs(first),
                end,
            );
            row["opacity"] = json!(if amber { 0.85 } else { 0.91 });
            row["fade_in"] = json!(secs(at_frame - first));
            row["fade_out"] = json!(tail - hold);
            vec![row]
        }
    })
}
