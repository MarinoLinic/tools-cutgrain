use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use std::ffi::OsString;
use std::path::Path;
use std::sync::atomic::AtomicBool;

use crate::{effects, media::*};

#[derive(Default)]
pub struct Trim {
    pub start: f64,
    pub end: Option<f64>,
}

impl Trim {
    fn length(&self, info: &Value, message: &str) -> Result<f64> {
        let total = duration(info);
        let end = self.end.unwrap_or(total);
        ensure!(
            self.start.is_finite()
                && end.is_finite()
                && self.start >= 0.
                && self.start < total
                && end > self.start
                && end <= total + 0.05,
            "{message}"
        );
        Ok(end - self.start)
    }

    fn input_args(&self, input: &Path) -> Vec<OsString> {
        vec![
            "-ss".into(),
            self.start.to_string().into(),
            "-i".into(),
            input.as_os_str().into(),
        ]
    }
}

pub struct Convert<'a> {
    pub trim: Trim,
    pub width: Option<u32>,
    pub height: Option<u32>,
    pub fps: Option<f64>,
    pub fit: &'a str,
    pub speed: f64,
    pub volume: f64,
    pub mute: bool,
    pub codec: &'a str,
    pub quality: u32,
    pub effects: &'a Value,
    pub overwrite: bool,
    pub dry_run: bool,
}

impl Convert<'_> {
    pub fn run(&self, source: &Path, output: &Path, cancel: &AtomicBool) -> Result<Value> {
        let filters = effects::effect_filters(self.effects, None)?;
        ensure!((0.25..=4.).contains(&self.speed), "Speed must be 0.25 to 4");
        ensure!((0.0..=4.).contains(&self.volume), "Volume must be 0 to 4");
        ensure!(
            self.fps.is_none_or(|value| (1.0..=60.).contains(&value)),
            "FPS must be 1 to 60"
        );
        for (name, value) in [("width", self.width), ("height", self.height)] {
            if let Some(value) = value {
                ensure!(
                    (64..=3840).contains(&value) && value.is_multiple_of(2),
                    "{name} must be an even integer"
                );
            }
        }
        ensure!(
            matches!(self.fit, "contain" | "cover"),
            "fit must be cover or contain"
        );
        let source = absolute(source)?;
        let info = probe(&source)?;
        ensure!(
            has_stream(&info, "video"),
            "Input has no video stream; use a project for pictures"
        );
        let expected = self.trim.length(
            &info,
            "Trim range must lie inside the video; end is an absolute time",
        )? / self.speed;
        let output = target(output, self.overwrite, &[&source])?;
        let format = ext(&output);
        let encoding = encoding(&format, self.quality, self.codec, 192)?;
        if self.dry_run {
            return Ok(json!({"status":"planned","files":[output],"duration":expected}));
        }
        let mut runner = Runner::new(cancel)?;
        let mut args = self.trim.input_args(&source);
        let mut vf = vec![format!("setpts=(PTS-STARTPTS)/{}", self.speed)];
        vf.push(match (self.width, self.height) {
            (Some(w), Some(h)) => fit_filter(w, h, self.fit),
            (Some(w), None) => format!("scale={w}:-2"),
            (None, Some(h)) => format!("scale=-2:{h}"),
            (None, None) => "pad=ceil(iw/2)*2:ceil(ih/2)*2".into(),
        });
        if let Some(fps) = self.fps {
            vf.push(format!("fps={fps}"));
        }
        vf.extend(filters);
        if format == "gif" {
            vf.push("fps=15,split[a][b];[a]palettegen[p];[b][p]paletteuse".into());
            add(&mut args, &["-an"]);
        } else if self.mute {
            add(&mut args, &["-an"]);
        } else if has_stream(&info, "audio") {
            add(
                &mut args,
                &[
                    "-af",
                    &format!("{},volume={}", atempo(self.speed), self.volume),
                ],
            );
        }
        add(
            &mut args,
            &[
                "-vf",
                &vf.join(","),
                "-map_metadata",
                "0",
                "-t",
                &expected.to_string(),
            ],
        );
        args.extend(encoding);
        let staged = runner.work.join(format!("converted.{format}"));
        args.push(staged.clone().into());
        runner.run(&args, "Converting", None)?;
        let mut result = publish(
            &staged,
            &output,
            self.overwrite,
            Some(expected),
            true,
            cancel,
        )?;
        result["work_directory"] = json!(runner.work);
        Ok(result)
    }
}

pub fn audio(
    source: &Path,
    output: &Path,
    trim: Trim,
    volume: f64,
    overwrite: bool,
    cancel: &AtomicBool,
) -> Result<Value> {
    ensure!((0.0..=4.).contains(&volume), "Volume must be 0 to 4");
    let source = absolute(source)?;
    let info = probe(&source)?;
    ensure!(has_stream(&info, "audio"), "Input has no audio stream");
    let expected = trim.length(&info, "Trim range must lie inside the media")?;
    let output = target(output, overwrite, &[&source])?;
    let mut runner = Runner::new(cancel)?;
    let staged = runner
        .work
        .join(output.file_name().context("Output requires a filename")?);
    let mut args = trim.input_args(&source);
    add(
        &mut args,
        &[
            "-t",
            &expected.to_string(),
            "-vn",
            "-af",
            &format!("volume={volume}"),
        ],
    );
    add(
        &mut args,
        match ext(&output).as_str() {
            "mp3" => &["-c:a", "libmp3lame", "-q:a", "0"],
            "wav" => &["-c:a", "pcm_s16le"],
            "flac" => &["-c:a", "flac"],
            "m4a" => &["-c:a", "aac", "-b:a", "192k"],
            "opus" => &["-c:a", "libopus", "-b:a", "160k"],
            _ => anyhow::bail!("Audio output must be mp3, wav, flac, m4a or opus"),
        },
    );
    args.push(staged.clone().into());
    runner.run(&args, "Extracting audio", None)?;
    publish(&staged, &output, overwrite, Some(expected), false, cancel)
}

pub fn thumbnail(
    source: &Path,
    output: &Path,
    at: f64,
    width: u32,
    overwrite: bool,
    cancel: &AtomicBool,
) -> Result<Value> {
    ensure!(
        (0.0..=864000.).contains(&at) && (64..=3840).contains(&width),
        "Invalid thumbnail time or width"
    );
    let source = absolute(source)?;
    let output = target(output, overwrite, &[&source])?;
    ensure!(
        matches!(ext(&output).as_str(), "jpg" | "jpeg" | "png" | "webp"),
        "Thumbnail output must be jpg, png or webp"
    );
    let mut runner = Runner::new(cancel)?;
    let staged = runner
        .work
        .join(output.file_name().context("Output requires a filename")?);
    let mut args = Trim {
        start: at,
        end: None,
    }
    .input_args(&source);
    add(
        &mut args,
        &["-frames:v", "1", "-vf", &format!("scale={width}:-2")],
    );
    args.push(staged.clone().into());
    runner.run(&args, "Making thumbnail", None)?;
    publish(&staged, &output, overwrite, None, true, cancel)
}
