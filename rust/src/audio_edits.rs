//! Reviewable amplitude-based pause suggestions and sample-aligned audio edits.

use anyhow::{Context, Result, ensure};
use regex::Regex;
use serde_json::{Value, json};
use std::collections::HashMap;
use std::ffi::OsString;
use std::fs::{self, File};
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::sync::LazyLock;
use std::sync::atomic::AtomicBool;

use crate::effects::float_text;
use crate::media::{
    Runner, absolute, add, check_cancel, duration, ext, probe, publish, streams, target,
};
use crate::project::{audio_settings, local_file, number};

pub struct PauseOptions {
    pub threshold: f64,
    pub minimum: f64,
    pub padding: f64,
    pub start: f64,
    pub end: Option<f64>,
}

impl Default for PauseOptions {
    fn default() -> Self {
        Self {
            threshold: -38.,
            minimum: 0.45,
            padding: 0.12,
            start: 0.,
            end: None,
        }
    }
}

fn pause_ranges(
    length: f64,
    silences: &[[f64; 2]],
    padding: f64,
    minimum_keep: f64,
) -> Vec<[f64; 2]> {
    let mut cuts: Vec<_> = silences
        .iter()
        .map(|[a, b]| [(a + padding).max(0.), (b - padding).min(length)])
        .filter(|[a, b]| b > a)
        .collect();
    cuts.sort_by(|a, b| a[0].total_cmp(&b[0]).then(a[1].total_cmp(&b[1])));
    let mut keep = Vec::new();
    let mut cursor = 0_f64;
    for [a, b] in cuts {
        if a > cursor {
            keep.push([cursor, a]);
        }
        cursor = cursor.max(b);
    }
    if cursor < length {
        keep.push([cursor, length]);
    }
    let mut merged: Vec<[f64; 2]> = Vec::new();
    for [a, b] in keep {
        if b - a < minimum_keep && !merged.is_empty() {
            merged.last_mut().unwrap()[1] = b;
        } else {
            merged.push([a, b]);
        }
    }
    merged
}

pub fn pauses(source: &Path, options: &PauseOptions, cancel: &AtomicBool) -> Result<Value> {
    check_cancel(cancel)?;
    let threshold = number(
        &json!(options.threshold),
        "silence threshold dB",
        -80.,
        -10.,
    )?;
    let minimum = number(&json!(options.minimum), "minimum silence", 0.1, 10.)?;
    let padding = number(&json!(options.padding), "speech padding", 0., 1.)?;
    let source = absolute(source)?;
    let info = probe(&source)?;
    ensure!(
        streams(&info).iter().any(|s| s["codec_type"] == "audio"),
        "Pause detection needs an audio stream"
    );
    let source_duration = duration(&info);
    let start = number(&json!(options.start), "analysis start", 0., source_duration)?;
    let end = number(
        &json!(options.end.unwrap_or(source_duration)),
        "analysis end",
        start + 0.01,
        source_duration,
    )?;
    let length = end - start;
    let mut runner = Runner::new(cancel)?;
    let mut args = Vec::new();
    add(
        &mut args,
        &["-loglevel", "info", "-ss", &float_text(start), "-i"],
    );
    args.push(source.as_os_str().into());
    add(
        &mut args,
        &[
            "-t",
            &float_text(length),
            "-vn",
            "-af",
            &format!(
                "silencedetect=noise={}dB:d={}",
                float_text(threshold),
                float_text(minimum)
            ),
            "-f",
            "null",
            "-",
        ],
    );
    runner.run(&args, "Finding pauses", None)?;
    static SILENCE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"silence_(start|end):\s*(-?[\d.]+)").expect("silencedetect log pattern")
    });
    let mut silences = Vec::new();
    let mut opened = None;
    // Stream potentially long analysis logs instead of retaining the log in memory.
    for line in BufReader::new(File::open(runner.last_log())?).lines() {
        runner.check()?;
        let line = line?;
        for event in SILENCE.captures_iter(&line) {
            let value = event[2].parse::<f64>()?.clamp(0., length);
            if &event[1] == "start" {
                opened = Some(value);
            } else if let Some(first) = opened.take() {
                silences.push([first, value]);
            }
        }
    }
    if let Some(first) = opened {
        silences.push([first, length]);
    }
    let keep: Vec<_> = pause_ranges(length, &silences, padding, 0.18)
        .into_iter()
        .map(|[a, b]| [a + start, b + start])
        .collect();
    let kept: f64 = keep.iter().map(|[a, b]| b - a).sum();
    let silences: Vec<_> = silences
        .into_iter()
        .map(|[a, b]| [a + start, b + start])
        .collect();
    Ok(
        json!({"status":"inspected","source":source,"source_duration":source_duration,
        "selection":[start,end],"threshold_db":threshold,"minimum_silence":minimum,"padding":padding,
        "silences":silences,"keep":keep,"duration":kept,"removed_seconds":length-kept,
        "warning":"Amplitude-based suggestions. Listen for quiet words and intentional pauses before using the cuts.",
        "work_directory":runner.work}),
    )
}

pub fn pause_project(report: &Value, width: u32, height: u32, fps: f64) -> Result<Value> {
    let source = report["source"]
        .as_str()
        .context("Pause report needs a source")?;
    let info = probe(Path::new(source))?;
    ensure!(
        streams(&info).iter().any(|s| s["codec_type"] == "video"),
        "For audio-only recordings use audio-cuts with the saved pause plan"
    );
    ensure!(
        fps.is_finite() && fps > 0.,
        "Output frame rate must be positive"
    );
    let mut clips = Vec::new();
    for range in report["keep"]
        .as_array()
        .context("Pause report needs a keep list")?
    {
        let a = range[0].as_f64().context("Keep start must be a number")?;
        let b = range[1].as_f64().context("Keep end must be a number")?;
        let length = ((b - a) * fps + 0.00001).trunc() / fps;
        if length >= 0.1 {
            clips.push(json!({"path":source,"start":a,"duration":length,
            "transition":{"type":"cut"},"audio":{"fade_in":0.005,"fade_out":0.005}}));
        }
    }
    ensure!(
        !clips.is_empty(),
        "No usable segments found; adjust the threshold or padding"
    );
    Ok(json!({"version":1,"canvas":{"width":width,"height":height,"fps":fps},"clips":clips}))
}

struct CutPlan {
    args: Vec<OsString>,
    filters: Vec<String>,
    total: f64,
    sources: Vec<PathBuf>,
}

fn audio_filters(settings: &Value, length: f64) -> String {
    let mut filters: Vec<String> = match settings["preset"].as_str() {
        Some("voice") => [
            "highpass=f=80",
            "lowpass=f=12000",
            "afftdn=nf=-25",
            "acompressor=threshold=.125:ratio=3:attack=10:release=150:makeup=1.5",
        ]
        .into_iter()
        .map(str::to_owned)
        .collect(),
        Some("impulse-thin-voice") => ["highpass=f=600:p=1", "highpass=f=600:p=2:t=q:w=1"]
            .into_iter()
            .map(str::to_owned)
            .collect(),
        _ => Vec::new(),
    };
    let fade_in = settings["fade_in"].as_f64().unwrap_or(0.);
    let fade_out = settings["fade_out"].as_f64().unwrap_or(0.);
    if fade_in != 0. {
        filters.push(format!("afade=t=in:st=0:d={}", float_text(fade_in)));
    }
    if fade_out != 0. {
        filters.push(format!(
            "afade=t=out:st={}:d={}",
            float_text(length - fade_out),
            float_text(fade_out)
        ));
    }
    filters.join(",")
}

fn add_gap(plan: &mut CutPlan, labels: &mut Vec<String>, samples: i64, name: &str) {
    if samples > 0 {
        plan.filters.push(format!(
            "anullsrc=r=48000:cl=stereo,atrim=end_sample={samples},aformat=sample_fmts=fltp[{name}]"
        ));
        labels.push(format!("[{name}]"));
    }
}

fn anchored(report: &Value, base: &Path, cancel: &AtomicBool) -> Result<CutPlan> {
    const RATE: f64 = 48000.;
    let segments = report["segments"]
        .as_array()
        .filter(|v| {
            (1..=128).contains(&v.len()) && !report.as_object().unwrap().contains_key("keep")
        })
        .context("Choose 1 to 128 anchored segments or a keep list")?;
    let mut plan = CutPlan {
        args: Vec::new(),
        filters: Vec::new(),
        total: 0.,
        sources: Vec::new(),
    };
    let mut labels = Vec::new();
    let mut lengths = HashMap::new();
    let (mut cursor, mut earliest_overlap) = (0_i64, 0_i64);
    for (index, segment) in segments.iter().enumerate() {
        check_cancel(cancel)?;
        let fields = [
            "path",
            "start",
            "source_start",
            "duration",
            "volume",
            "audio",
            "crossfade",
        ];
        ensure!(
            segment
                .as_object()
                .is_some_and(|s| s.keys().all(|key| fields.contains(&key.as_str()))),
            "Segment supports path, start, source_start, duration, volume, audio and crossfade"
        );
        let path = local_file(&segment["path"], base)?;
        if !lengths.contains_key(&path) {
            let info = probe(Path::new(&path))?;
            ensure!(
                streams(&info).iter().any(|s| s["codec_type"] == "audio"),
                "Source has no audio: {path}"
            );
            lengths.insert(path.clone(), duration(&info));
            plan.sources.push(PathBuf::from(&path));
        }
        let source_length = lengths[&path];
        let start = number(&segment["start"], "segment start", 0., 86400.)?;
        let span = number(&segment["duration"], "segment duration", 1. / RATE, 86400.)?;
        let source_start = number(
            segment.get("source_start").unwrap_or(&json!(0)),
            "segment source start",
            0.,
            source_length,
        )?;
        ensure!(
            source_start + span <= source_length + 1. / RATE,
            "Segment {} exceeds its source duration",
            index + 1
        );
        let first = (start * RATE).round_ties_even() as i64;
        let end = ((start + span) * RATE).round_ties_even() as i64;
        ensure!(end > first, "Segment {} has no output samples", index + 1);
        let overlap = (cursor - first).max(0);
        let mode = segment.get("crossfade").filter(|v| !v.is_null());
        if overlap > 0 {
            ensure!(
                mode.and_then(Value::as_str)
                    .is_some_and(|v| ["linear", "equal-power"].contains(&v))
                    && first >= earliest_overlap
                    && end > cursor,
                "Segment {} overlaps. Specify a linear or equal-power crossfade between adjacent clips.",
                index + 1
            );
        } else {
            ensure!(
                mode.is_none(),
                "Segment {} has a crossfade without an overlap",
                index + 1
            );
        }
        add_gap(
            &mut plan,
            &mut labels,
            (first - cursor).max(0),
            &format!("gap{index}"),
        );
        let volume = number(
            segment.get("volume").unwrap_or(&json!(1)),
            "segment volume",
            0.,
            4.,
        )?;
        let settings = audio_settings(segment.get("audio").unwrap_or(&Value::Null), span)?;
        let effects = audio_filters(&settings, span);
        add(
            &mut plan.args,
            &[
                "-threads",
                "1",
                "-ss",
                &float_text(source_start),
                "-i",
                &path,
            ],
        );
        let mut chain = format!(
            "[{index}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,atrim=end_sample={},asetpts=N/SR/TB,volume={}",
            end - first,
            float_text(volume)
        );
        if !effects.is_empty() {
            chain.push(',');
            chain.push_str(&effects);
        }
        plan.filters.push(format!(
            "{chain},apad=whole_len={},atrim=end_sample={},asetpts=N/SR/TB[seg{index}]",
            end - first,
            end - first
        ));
        if overlap > 0 {
            let curve = if mode.and_then(Value::as_str) == Some("linear") {
                "tri"
            } else {
                "qsin"
            };
            let previous = labels
                .pop()
                .context("An overlap needs a previous segment")?;
            plan.filters.push(format!(
                "{previous}[seg{index}]acrossfade=ns={overlap}:c1={curve}:c2={curve}[joined{index}]"
            ));
            labels.push(format!("[joined{index}]"));
        } else {
            labels.push(format!("[seg{index}]"));
        }
        earliest_overlap = (first + 1).max(cursor);
        cursor = end;
    }
    let total = number(
        report
            .get("duration")
            .unwrap_or(&json!(cursor as f64 / RATE)),
        "stem duration",
        (cursor as f64 - 0.5) / RATE,
        86400.,
    )?;
    let end = (total * RATE).round_ties_even() as i64;
    ensure!(end >= cursor, "Stem duration ends before the final segment");
    add_gap(&mut plan, &mut labels, end - cursor, "tail");
    plan.filters.push(format!(
        "{}concat=n={}:v=0:a=1[out]",
        labels.join(""),
        labels.len()
    ));
    plan.total = end as f64 / RATE;
    Ok(plan)
}

fn keep_ranges(report: &Value, base: &Path, cancel: &AtomicBool) -> Result<CutPlan> {
    let source = local_file(&report["source"], base)?;
    check_cancel(cancel)?;
    let info = probe(Path::new(&source))?;
    ensure!(
        streams(&info).iter().any(|s| s["codec_type"] == "audio"),
        "Source has no audio"
    );
    let ranges = report["keep"]
        .as_array()
        .filter(|v| (1..=512).contains(&v.len()))
        .context("keep needs 1 to 512 source ranges")?;
    let mut plan = CutPlan {
        args: vec!["-i".into(), source.clone().into()],
        filters: Vec::new(),
        total: 0.,
        sources: vec![source.into()],
    };
    let mut labels = Vec::new();
    let mut previous = 0.;
    for (index, range) in ranges.iter().enumerate() {
        ensure!(
            range.as_array().is_some_and(|pair| pair.len() == 2),
            "Each keep range needs [start, end]"
        );
        let a = number(&range[0], "keep start", previous, duration(&info))?;
        let b = number(&range[1], "keep end", a + 0.01, duration(&info))?;
        let span = b - a;
        previous = b;
        plan.total += span;
        plan.filters.push(format!("[0:a]atrim=start={}:end={},asetpts=PTS-STARTPTS,afade=t=in:d=0.005,afade=t=out:st={}:d=0.005[s{index}]",float_text(a),float_text(b),float_text((span-0.005).max(0.))));
        labels.push(format!("[s{index}]"));
    }
    plan.filters.push(format!(
        "{}concat=n={}:v=0:a=1[out]",
        labels.join(""),
        ranges.len()
    ));
    Ok(plan)
}

pub fn audio_cuts(
    report: &Value,
    base: &Path,
    output: &Path,
    overwrite: bool,
    cancel: &AtomicBool,
) -> Result<Value> {
    check_cancel(cancel)?;
    ensure!(report.is_object(), "Audio edit plan must be an object");
    let plan = if report.get("segments").is_some() {
        anchored(report, base, cancel)?
    } else {
        keep_ranges(report, base, cancel)?
    };
    let sources: Vec<_> = plan.sources.iter().map(PathBuf::as_path).collect();
    let output = target(output, overwrite, &sources)?;
    let encoding: &[&str] = match ext(&output).as_str() {
        "wav" => &["-c:a", "pcm_s16le"],
        "flac" => &["-c:a", "flac"],
        "mp3" => &["-c:a", "libmp3lame", "-q:a", "2"],
        "m4a" => &["-c:a", "aac", "-b:a", "192k"],
        "opus" => &["-c:a", "libopus", "-b:a", "128k"],
        _ => anyhow::bail!("Choose WAV, FLAC, MP3, M4A or Opus"),
    };
    let mut runner = Runner::new(cancel)?;
    let script = runner.work.join("audio-cuts.txt");
    fs::write(&script, plan.filters.join(";\n"))?;
    let staged = runner
        .work
        .join(output.file_name().context("Output needs a filename")?);
    let mut args = plan.args;
    args.push("-filter_complex_script".into());
    args.push(script.into_os_string());
    add(&mut args, &["-map", "[out]"]);
    add(&mut args, encoding);
    args.push(staged.as_os_str().into());
    runner.run(&args, "Editing audio", None)?;
    let mut result = publish(&staged, &output, overwrite, Some(plan.total), false, cancel)?;
    result["work_directory"] = json!(runner.work);
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pause_interiors_preserve_padding_and_short_islands() {
        assert_eq!(
            pause_ranges(5., &[[1., 2.], [3., 4.]], 0.12, 0.18),
            vec![[0., 1.12], [1.88, 3.12], [3.88, 5.]]
        );
        assert_eq!(
            pause_ranges(5., &[[1., 2.], [2.1, 3.]], 0., 0.18),
            vec![[0., 2.1], [3., 5.]]
        );
        assert_eq!(
            pause_ranges(5., &[[3., 5.], [0., 2.], [1., 3.5]], 0., 0.18),
            Vec::<[f64; 2]>::new()
        );
        assert_eq!(pause_ranges(2., &[[0., 2.]], 0.12, 0.18), vec![[0., 2.]]);
    }

    #[test]
    fn native_audio_filters_preserve_reference_order_and_fades() {
        let settings = audio_settings(
            &json!({"preset":"impulse-thin-voice","fade_in":0.1,"fade_out":0.2}),
            1.,
        )
        .unwrap();
        assert_eq!(
            audio_filters(&settings, 1.),
            "highpass=f=600:p=1,highpass=f=600:p=2:t=q:w=1,afade=t=in:st=0:d=0.1,afade=t=out:st=0.8:d=0.2"
        );
    }

    #[test]
    fn cancelled_requests_stop_before_source_access() {
        let cancelled = AtomicBool::new(true);
        let missing = Path::new("missing-audio-edit-source.wav");
        let directory = tempfile::tempdir().unwrap();
        let output = &directory.path().join("never-published-audio-edit.wav");
        assert!(
            audio_cuts(&Value::Null, Path::new("."), output, false, &cancelled)
                .unwrap_err()
                .is::<crate::media::Cancelled>()
        );
        assert!(
            pauses(missing, &PauseOptions::default(), &cancelled)
                .unwrap_err()
                .is::<crate::media::Cancelled>()
        );
        assert!(!output.exists());
    }
}
