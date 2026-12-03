use anyhow::{Context, Result, ensure};
use clap::{Args, Parser, Subcommand};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::ffi::OsString;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use vt_core::{
    audio_edits,
    conversion::{self, Convert, Trim},
    effects, layers, media, motion_check, project, project_builder, recipes, recovery,
};

const VERSION: &str = env!("CARGO_PKG_VERSION");
const NATIVE: &[&str] = &[
    "probe",
    "effects",
    "transitions",
    "validate",
    "inspect",
    "convert",
    "audio",
    "thumbnail",
    "project",
    "pack",
    "apply",
    "restore",
    "presets",
    "graphic",
    "captions",
    "verify",
    "recover",
    "motion-check",
    "pauses",
    "audio-cuts",
];

#[derive(Parser)]
#[command(name = "vt", version = VERSION, about = "Local video conversion and editable JSON timelines", args_override_self = true)]
struct Cli {
    #[command(subcommand)]
    operation: Operation,
}

#[derive(Subcommand)]
enum Operation {
    /// Inspect local media with FFprobe.
    Probe {
        input: PathBuf,
        #[arg(long)]
        print_json: bool,
    },
    /// Decode every audio and video track in a finished file.
    Verify {
        input: PathBuf,
        #[arg(long)]
        require_audio: bool,
        #[arg(long)]
        print_json: bool,
    },
    /// Recover complete fragments of a stopped or interrupted MP4.
    Recover {
        input: PathBuf,
        #[arg(short, long)]
        output: PathBuf,
        #[arg(long)]
        require_audio: bool,
        #[arg(long)]
        print_json: bool,
    },
    /// Inspect authored motion and contact tracks.
    MotionCheck {
        plan: PathBuf,
        #[arg(short, long)]
        output: Option<PathBuf>,
        #[arg(long)]
        print_json: bool,
    },
    /// List video effects, timed effects, and adjustment ranges.
    Effects {
        #[arg(long)]
        print_json: bool,
    },
    /// List transition names and their default durations.
    Transitions {
        #[arg(long)]
        print_json: bool,
    },
    /// Validate a project without rendering.
    Validate {
        project: PathBuf,
        #[arg(long)]
        print_json: bool,
    },
    /// Inspect timeline ranges and active layers.
    Inspect {
        project: PathBuf,
        #[arg(long, value_parser = seconds)]
        at: Option<f64>,
        #[arg(long)]
        print_json: bool,
    },
    /// List named camera motion and reveal presets.
    Presets {
        #[arg(long)]
        print_json: bool,
    },
    /// Expand a stock graphic into editable layers.
    Graphic {
        #[arg(value_parser = named_graphic)]
        preset: String,
        #[arg(long, value_parser = seconds)]
        duration: f64,
        #[arg(long, value_parser = seconds)]
        at: Option<f64>,
        #[arg(long, default_value_t = 30., value_parser = |s: &str| bounded(s, 1., 60.))]
        fps: f64,
        #[arg(long)]
        print_json: bool,
    },
    /// Add editable SRT or WebVTT subtitles to a project.
    Captions {
        subtitles: PathBuf,
        #[arg(long)]
        project: PathBuf,
        #[arg(long, value_parser = layers::CAPTION_STYLES)]
        style: Option<String>,
        #[command(flatten)]
        output: Output,
    },
    /// Create an editable slideshow or cut list.
    Project {
        #[arg(required = true, num_args = 1..)]
        inputs: Vec<PathBuf>,
        #[command(flatten)]
        output: Output,
        #[arg(long, default_value_t = 3., value_parser = |s: &str| bounded(s, 0.1, 86400.))]
        seconds: f64,
        #[arg(long, default_value = "fade", value_parser = named_transition)]
        transition: String,
        #[arg(long, value_parser = |s: &str| bounded(s, 0., 10.))]
        overlap: Option<f64>,
        #[arg(long, default_value = "landscape-480", value_parser = named_size)]
        size: String,
        #[arg(long, default_value_t = 30., value_parser = |s: &str| bounded(s, 1., 60.))]
        fps: f64,
        #[arg(long, default_value = "")]
        text: String,
        #[arg(long)]
        music: Option<PathBuf>,
        #[arg(long)]
        folder: Option<PathBuf>,
    },
    /// Copy the timeline and its assets into a portable project directory.
    Pack {
        project: PathBuf,
        #[command(flatten)]
        output: Output,
    },
    /// Apply a revision-checked edit plan.
    Apply {
        project: PathBuf,
        plan: PathBuf,
        #[command(flatten)]
        output: Output,
        #[arg(long)]
        in_place: bool,
        #[arg(long)]
        dry_run: bool,
    },
    /// Restore a previous project revision.
    Restore {
        project: PathBuf,
        #[arg(long)]
        backup: PathBuf,
        #[arg(long)]
        expected_sha256: String,
        #[arg(long)]
        dry_run: bool,
        #[arg(long)]
        print_json: bool,
    },
    /// Convert or batch-convert local video.
    Convert(Box<ConvertArgs>),
    /// Extract or convert audio.
    Audio {
        input: PathBuf,
        #[command(flatten)]
        output: Output,
        #[command(flatten)]
        trim: TrimArgs,
        #[arg(long, default_value = "mp3", value_parser = media::AUDIO_FORMATS)]
        format: String,
        #[arg(long, default_value_t = 1., value_parser = volume)]
        volume: f64,
    },
    /// Analyze quiet spans and save a reviewable cut plan.
    Pauses {
        input: PathBuf,
        #[command(flatten)]
        output: Output,
        #[command(flatten)]
        trim: TrimArgs,
        #[arg(long, default_value_t = -38., allow_negative_numbers = true, value_parser = |s: &str| bounded(s, -80., -10.))]
        threshold: f64,
        #[arg(long, default_value_t = 0.45, value_parser = |s: &str| bounded(s, 0.1, 10.))]
        minimum: f64,
        #[arg(long, default_value_t = 0.12, value_parser = |s: &str| bounded(s, 0., 1.))]
        padding: f64,
        #[arg(long)]
        project: Option<PathBuf>,
    },
    /// Render a reviewed audio edit plan.
    AudioCuts {
        plan: PathBuf,
        #[command(flatten)]
        output: Output,
    },
    /// Export a still frame.
    Thumbnail {
        input: PathBuf,
        #[command(flatten)]
        output: Output,
        #[arg(long, default_value_t = 0., value_parser = seconds)]
        at: f64,
        #[arg(long, default_value_t = 640, value_parser = uint::<64, 3840>)]
        width: u32,
    },
}

#[derive(Args)]
struct Output {
    #[arg(short, long)]
    output: Option<PathBuf>,
    #[arg(long)]
    overwrite: bool,
    #[arg(long)]
    print_json: bool,
}

#[derive(Args)]
struct TrimArgs {
    #[arg(long, default_value_t = 0., value_parser = seconds)]
    start: f64,
    #[arg(long, value_parser = seconds)]
    end: Option<f64>,
}

impl From<TrimArgs> for Trim {
    fn from(value: TrimArgs) -> Self {
        Self {
            start: value.start,
            end: value.end,
        }
    }
}

#[derive(Args)]
struct ConvertArgs {
    #[arg(required = true, num_args = 1..)]
    inputs: Vec<PathBuf>,
    #[command(flatten)]
    output: Output,
    #[command(flatten)]
    trim: TrimArgs,
    #[arg(long, default_value = "mp4", value_parser = media::FORMATS)]
    format: String,
    #[arg(long, default_value = "h264", value_parser = ["h264", "h265", "vp9"])]
    codec: String,
    #[arg(long, default_value_t = 20, value_parser = uint::<0, 40>)]
    quality: u32,
    #[arg(long, value_parser = uint::<64, 3840>)]
    width: Option<u32>,
    #[arg(long, value_parser = uint::<64, 3840>)]
    height: Option<u32>,
    #[arg(long, value_parser = |s: &str| bounded(s, 1., 60.))]
    fps: Option<f64>,
    #[arg(long, default_value = "contain", value_parser = ["contain", "cover"])]
    fit: String,
    #[arg(long, default_value_t = 1., value_parser = |s: &str| bounded(s, 0.25, 4.))]
    speed: f64,
    #[arg(long, default_value_t = 1., value_parser = volume)]
    volume: f64,
    #[arg(long)]
    mute: bool,
    #[arg(long)]
    dry_run: bool,
    #[command(flatten)]
    effect: EffectArgs,
}

#[derive(Args)]
struct EffectArgs {
    #[arg(long, default_value = "none", value_parser = named_preset)]
    effect: String,
    #[arg(long, default_value_t = 0., allow_negative_numbers = true, value_parser = |s: &str| bounded(s, -1., 1.))]
    brightness: f64,
    #[arg(long, default_value_t = 1., value_parser = |s: &str| bounded(s, 0.3, 3.))]
    gamma: f64,
    #[arg(long, default_value_t = 1., value_parser = |s: &str| bounded(s, 0.1, 3.))]
    contrast: f64,
    #[arg(long, default_value_t = 1., value_parser = |s: &str| bounded(s, 0., 3.))]
    saturation: f64,
    #[arg(long, default_value_t = 0., allow_negative_numbers = true, value_parser = |s: &str| bounded(s, -180., 180.))]
    hue: f64,
    #[arg(long, default_value_t = 0., allow_negative_numbers = true, value_parser = |s: &str| bounded(s, -720., 720.))]
    hue_speed: f64,
    #[arg(long, default_value_t = 0., value_parser = |s: &str| bounded(s, 0., 40.))]
    grain: f64,
    #[arg(long, default_value_t = 0., value_parser = |s: &str| bounded(s, 0., 1.))]
    vignette: f64,
    #[arg(long, default_value_t = 0., value_parser = |s: &str| bounded(s, 0., 10.))]
    blur: f64,
    #[arg(long, default_value_t = 0., value_parser = |s: &str| bounded(s, 0., 2.))]
    sharpen: f64,
    #[arg(long, default_value_t = 0., value_parser = |s: &str| bounded(s, 0., 20.))]
    rgb_split: f64,
}

impl From<EffectArgs> for Value {
    fn from(e: EffectArgs) -> Self {
        json!({"preset":e.effect,"brightness":e.brightness,"gamma":e.gamma,"contrast":e.contrast,
            "saturation":e.saturation,"hue":e.hue,"hue_speed":e.hue_speed,"grain":e.grain,
            "vignette":e.vignette,"blur":e.blur,"sharpen":e.sharpen,"rgb_split":e.rgb_split})
    }
}

fn bounded(value: &str, low: f64, high: f64) -> Result<f64, String> {
    value
        .trim()
        .parse::<f64>()
        .ok()
        .filter(|n| (*n >= low) && (*n <= high))
        .ok_or_else(|| format!("Expected number between {low} and {high}"))
}

fn volume(value: &str) -> Result<f64, String> {
    bounded(value, 0., 4.)
}

fn uint<const LOW: u32, const HIGH: u32>(value: &str) -> Result<u32, String> {
    let n = bounded(value, f64::from(LOW), f64::from(HIGH))?;
    if n.fract() == 0. {
        Ok(n as u32)
    } else {
        Err("Expected an integer".into())
    }
}

fn named_preset(value: &str) -> Result<String, String> {
    if effects::effect_catalog().get(value).is_some() {
        Ok(value.into())
    } else {
        Err(format!("Unknown look: {value}"))
    }
}

fn named_graphic(value: &str) -> Result<String, String> {
    layers::graphic_name(value)
        .map(|_| value.into())
        .ok_or_else(|| format!("Unknown stock graphic: {value}"))
}

fn resource_root() -> Result<PathBuf> {
    if let Some(root) = std::env::var_os("VT_COMPAT_ROOT") {
        return media::absolute(Path::new(&root));
    }
    let exe = std::env::current_exe()?;
    if let Some(root) = exe
        .ancestors()
        .skip(1)
        .find(|path| path.join("video_tools/assets/rhythm").is_dir())
    {
        return Ok(root.into());
    }
    let cwd = std::env::current_dir()?;
    ensure!(
        cwd.join("video_tools/assets/rhythm").is_dir(),
        "Stock graphics are missing from the Cutgrain source tree"
    );
    Ok(cwd)
}

fn named_transition(value: &str) -> Result<String, String> {
    effects::transition_catalog()
        .get(value)
        .map(|_| value.into())
        .ok_or_else(|| format!("Unknown transition: {value}"))
}

fn named_size(value: &str) -> Result<String, String> {
    project_builder::SIZES
        .iter()
        .find(|(size, _, _)| *size == value)
        .map(|_| value.into())
        .ok_or_else(|| format!("Unknown canvas size: {value}"))
}

fn seconds(value: &str) -> Result<f64, String> {
    let mut total = 0.;
    let mut count = 0;
    for segment in value.split(':') {
        count += 1;
        total = 60. * total
            + segment
                .trim()
                .parse::<f64>()
                .map_err(|_| "Use nonnegative seconds, MM:SS or HH:MM:SS")?;
    }
    if count <= 3 && f64::is_finite(total) && total >= 0. {
        Ok(total)
    } else {
        Err("Use nonnegative seconds, MM:SS or HH:MM:SS".into())
    }
}

fn legacy() -> Option<(PathBuf, PathBuf)> {
    let root = PathBuf::from(std::env::var_os("VT_COMPAT_ROOT")?);
    let interpreter = std::env::var_os("VT_COMPAT_PYTHON")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            root.join(if cfg!(windows) {
                ".venv/Scripts/python.exe"
            } else {
                ".venv/bin/python"
            })
        });
    let script = root.join("vt.py");
    (interpreter.is_file() && script.is_file()).then_some((interpreter, script))
}

fn read_project(path: &Path) -> Result<(PathBuf, Vec<u8>, Value)> {
    let path = media::absolute(path)?;
    let bytes = fs::read(&path).with_context(|| format!("Read project {}", path.display()))?;
    let raw = serde_json::from_slice(bytes.strip_prefix(b"\xEF\xBB\xBF").unwrap_or(&bytes))?;
    Ok((path, bytes, raw))
}

fn stem(path: &Path) -> OsString {
    path.file_stem().unwrap_or_default().into()
}

fn alongside(stem: OsString, ending: &str) -> PathBuf {
    let mut name = stem;
    name.push(ending);
    PathBuf::from(name)
}

fn convert(args: ConvertArgs, cancelled: &AtomicBool) -> Result<(u8, Vec<Value>)> {
    let targets = match args.output.output {
        Some(output) if media::FORMATS.contains(&media::ext(&output).as_str()) => {
            ensure!(
                args.inputs.len() == 1,
                "Batch output must be a folder, not a filename"
            );
            vec![output]
        }
        directory => {
            let folder = directory.unwrap_or(std::env::current_dir()?);
            args.inputs
                .iter()
                .map(|source| {
                    folder.join(alongside(
                        stem(source),
                        &format!("-converted.{}", args.format),
                    ))
                })
                .collect()
        }
    };
    let path_key = |path: &Path| -> Result<String> {
        Ok(media::absolute(path)?.to_string_lossy().to_lowercase())
    };
    let inputs = args
        .inputs
        .iter()
        .map(|input| path_key(input))
        .collect::<Result<std::collections::HashSet<_>>>()?;
    let mut unique = std::collections::HashSet::new();
    for target in &targets {
        let path = path_key(target)?;
        ensure!(
            !inputs.contains(&path),
            "Batch output must not overwrite an input file: {}",
            target.display()
        );
        ensure!(
            unique.insert(path),
            "Inputs have duplicate output names; convert them separately with explicit filenames"
        );
    }
    let effects = args.effect.into();
    let task = Convert {
        trim: args.trim.into(),
        width: args.width,
        height: args.height,
        fps: args.fps,
        fit: &args.fit,
        speed: args.speed,
        volume: args.volume,
        mute: args.mute,
        codec: &args.codec,
        quality: args.quality,
        effects: &effects,
        overwrite: args.output.overwrite,
        dry_run: args.dry_run,
    };
    let mut results = Vec::new();
    let mut exit_code = 0;
    for (input, output) in args.inputs.iter().zip(targets) {
        if cancelled.load(Ordering::Relaxed) {
            results.push(cancelled_result());
            return Ok((130, results));
        }
        match task.run(input, &output, cancelled) {
            Ok(mut result) => {
                result["input"] = json!(media::absolute(input)?);
                results.push(result);
            }
            Err(error) if error.is::<media::Cancelled>() => {
                results.push(cancelled_result());
                return Ok((130, results));
            }
            Err(error) => {
                exit_code = 1;
                results.push(json!({"status":"failed","input":input,"files":[],"error":format!("{error:#}")}));
            }
        }
    }
    Ok((exit_code, results))
}

impl Operation {
    fn print_json(&self) -> bool {
        match self {
            Self::Probe { print_json, .. }
            | Self::Effects { print_json }
            | Self::Transitions { print_json }
            | Self::Validate { print_json, .. }
            | Self::Inspect { print_json, .. }
            | Self::Restore { print_json, .. }
            | Self::Presets { print_json }
            | Self::Graphic { print_json, .. }
            | Self::Verify { print_json, .. }
            | Self::Recover { print_json, .. }
            | Self::MotionCheck { print_json, .. } => *print_json,
            Self::Convert(args) => args.output.print_json,
            Self::Audio { output, .. }
            | Self::Thumbnail { output, .. }
            | Self::Project { output, .. }
            | Self::Pack { output, .. }
            | Self::Apply { output, .. }
            | Self::Captions { output, .. }
            | Self::Pauses { output, .. }
            | Self::AudioCuts { output, .. } => output.print_json,
        }
    }

    fn execute(self, cancelled: &AtomicBool) -> Result<(u8, Vec<Value>)> {
        media::check_cancel(cancelled)?;
        let result = match self {
            Self::Probe { input, .. } => {
                json!({"status":"inspected","media":media::probe(&input)?})
            }
            Self::Verify {
                input,
                require_audio,
                ..
            } => {
                return Ok(recording_result(
                    recovery::verify_media(&input, require_audio, cancelled),
                    &input,
                    cancelled,
                ));
            }
            Self::Recover {
                input,
                output,
                require_audio,
                ..
            } => {
                return Ok(recording_result(
                    recovery::recover_media(&input, &output, require_audio, cancelled),
                    &input,
                    cancelled,
                ));
            }
            Self::MotionCheck { plan, output, .. } => {
                let report = motion_check::motion_check(&plan, output.as_deref())?;
                return Ok((u8::from(report["status"] == "violations"), vec![report]));
            }
            Self::Effects { .. } => {
                json!({"status":"inspected","presets":effects::effect_catalog(),"timed_effects":effects::timed_effect_catalog(),"templates":effects::effect_templates(),
                "adjustments":{"brightness":[-1,1],"gamma":[0.3,3],"contrast":[0.1,3],"saturation":[0,3],"hue":[-180,180],
                    "hue_speed":[-720,720],"grain":[0,40],"vignette":[0,1],"blur":[0,10],"sharpen":[0,2],"rgb_split":[0,20]}})
            }
            Self::Transitions { .. } => {
                json!({"status":"inspected","transitions":effects::transition_catalog(),"default_durations":effects::impact_defaults()})
            }
            Self::Validate { project, .. } => {
                let (path, _, raw) = read_project(&project)?;
                let valid =
                    project::validate(&raw, path.parent().context("Project needs a folder")?)?;
                json!({"status":"valid","duration":project::duration(&valid),"project":valid})
            }
            Self::Inspect { project, at, .. } => {
                let (path, bytes, raw) = read_project(&project)?;
                let mut result =
                    project::inspect(&raw, path.parent().context("Project needs a folder")?, at)?;
                result["project"] = json!(path);
                result["manifest_sha256"] = json!(format!("{:x}", Sha256::digest(bytes)));
                result
            }
            Self::Presets { .. } => json!({"status":"inspected","presets":recipes::catalog()}),
            Self::Graphic {
                preset,
                duration,
                at,
                fps,
                ..
            } => {
                json!({"status":"prepared","preset":preset,"overlays":layers::graphic(&resource_root()?, &preset, at, duration, fps)?})
            }
            Self::Captions {
                subtitles,
                project,
                style,
                output,
            } => {
                let (path, _, raw) = read_project(&project)?;
                let base = path.parent().context("Project needs a folder")?;
                let mut valid = project::validate(&raw, base)?;
                let source = media::absolute(&subtitles)?;
                let bytes = fs::read(&source)?;
                let target = output
                    .output
                    .unwrap_or_else(|| alongside(stem(&project), "-captioned.json"));
                let target = media::absolute(&target)?;
                ensure!(
                    target != path && target != source,
                    "Caption import needs a new output JSON"
                );
                let text =
                    std::str::from_utf8(bytes.strip_prefix(b"\xEF\xBB\xBF").unwrap_or(&bytes))?;
                let width = valid["canvas"]["width"]
                    .as_f64()
                    .context("Project requires a canvas width")?;
                valid["texts"]
                    .as_array_mut()
                    .context("Missing captions collection")?
                    .extend(layers::captions(text, width, style.as_deref())?);
                let normalized = project::validate(&valid, base)?;
                project::plans::write_manifest(&normalized, &target, base, output.overwrite)?
            }
            Self::Project {
                inputs,
                output,
                seconds,
                transition,
                overlap,
                size,
                fps,
                text,
                music,
                folder,
            } => {
                let base = std::env::current_dir()?;
                ensure!(
                    folder.is_none() || output.output.is_none(),
                    "Choose --folder or --output, not both"
                );
                let raw = project_builder::Build {
                    paths: &inputs,
                    seconds,
                    transition: &transition,
                    overlap,
                    size: &size,
                    fps,
                    text: &text,
                    music: music.as_deref(),
                }
                .recipe()?;
                if let Some(folder) = folder {
                    project_builder::save_bundle(&raw, &folder, &base, output.overwrite)?
                } else {
                    let valid = project::validate(&raw, &base)?;
                    let target = output
                        .output
                        .unwrap_or_else(|| PathBuf::from("project.json"));
                    project::plans::write_manifest(&valid, &target, &base, output.overwrite)?
                }
            }
            Self::Pack { project, output } => {
                let (path, _, raw) = read_project(&project)?;
                let folder = output.output.unwrap_or_else(|| stem(&project).into());
                project_builder::save_bundle(
                    &raw,
                    &folder,
                    path.parent().context("Project needs a folder")?,
                    output.overwrite,
                )?
            }
            Self::Apply {
                project,
                plan,
                output,
                in_place,
                dry_run,
            } => {
                let plan_path = media::absolute(&plan)?;
                let mut target = output.output;
                if !in_place && target.is_none() {
                    target = Some(alongside(stem(&project), "-edited.json"));
                }
                let candidate = if in_place {
                    project.as_path()
                } else {
                    target.as_deref().context("Choose an edit output")?
                };
                ensure!(
                    media::absolute(candidate)? != plan_path,
                    "Output must not replace the edit plan"
                );
                ensure!(
                    media::absolute(&project)? != plan_path,
                    "Project and edit plan must be different files"
                );
                let (_, _, raw) = read_project(&plan)?;
                project::plans::apply_plan(
                    &project,
                    &raw,
                    target.as_deref(),
                    in_place,
                    output.overwrite,
                    dry_run,
                )?
            }
            Self::Restore {
                project,
                backup,
                expected_sha256,
                dry_run,
                ..
            } => project::plans::restore_project(&project, &backup, &expected_sha256, dry_run)?,
            Self::Convert(args) => return convert(*args, cancelled),
            Self::Audio {
                input,
                output,
                trim,
                format,
                volume,
            } => {
                let target = output
                    .output
                    .unwrap_or_else(|| alongside(stem(&input), &format!(".{format}")));
                conversion::audio(
                    &input,
                    &target,
                    trim.into(),
                    volume,
                    output.overwrite,
                    cancelled,
                )?
            }
            Self::Pauses {
                input,
                output,
                trim,
                threshold,
                minimum,
                padding,
                project,
            } => {
                let target = output
                    .output
                    .unwrap_or_else(|| alongside(stem(&input), "-pauses.json"));
                let target = media::target(&target, output.overwrite, &[&input])?;
                ensure!(
                    media::ext(&target) == "json",
                    "Pause plan output must end in .json"
                );
                let project = project.as_deref().map(media::absolute).transpose()?;
                ensure!(
                    project.as_ref() != Some(&target),
                    "Use different filenames for the pause report and video project"
                );
                let options = audio_edits::PauseOptions {
                    threshold,
                    minimum,
                    padding,
                    start: trim.start,
                    end: trim.end,
                };
                let mut report = audio_edits::pauses(&input, &options, cancelled)?;
                let work = PathBuf::from(
                    report["work_directory"]
                        .as_str()
                        .context("Pause report requires a work directory")?,
                );
                let staged = work.join("pause-plan.json");
                let json = serde_json::to_string_pretty(&report)? + "\n";
                fs::write(&staged, json)?;
                let mut results = Vec::new();
                if let Some(path) = project {
                    media::check_cancel(cancelled)?;
                    let raw = audio_edits::pause_project(&report, 854, 480, 30.)?;
                    let base = input.parent().context("Input requires a folder")?;
                    results.push(project::plans::write_manifest(
                        &raw,
                        &path,
                        base,
                        output.overwrite,
                    )?);
                }
                if let Err(error) =
                    media::publish_file(&staged, &target, output.overwrite, cancelled)
                {
                    if error.is::<media::Cancelled>() {
                        results.push(cancelled_result());
                        return Ok((130, results));
                    }
                    results
                        .push(json!({"status":"failed","files":[],"error":format!("{error:#}")}));
                    return Ok((1, results));
                }
                report["status"] = json!("saved");
                report["files"] = json!([target]);
                results.push(report);
                return Ok((0, results));
            }
            Self::AudioCuts { plan, output } => {
                let (path, _, raw) = read_project(&plan)?;
                ensure!(raw.is_object(), "Audio edit plan must be an object");
                let name = raw["source"]
                    .as_str()
                    .map(|value| stem(Path::new(value)))
                    .unwrap_or_else(|| stem(&path));
                let target = output
                    .output
                    .unwrap_or_else(|| alongside(name, "-edited.wav"));
                ensure!(
                    media::absolute(&target)? != path,
                    "Output must not replace the edit plan"
                );
                audio_edits::audio_cuts(
                    &raw,
                    path.parent().context("Audio plan needs a folder")?,
                    &target,
                    output.overwrite,
                    cancelled,
                )?
            }
            Self::Thumbnail {
                input,
                output,
                at,
                width,
            } => {
                let target = output
                    .output
                    .unwrap_or_else(|| alongside(stem(&input), "-frame.png"));
                conversion::thumbnail(&input, &target, at, width, output.overwrite, cancelled)?
            }
        };
        Ok((0, vec![result]))
    }
}

fn recording_result(
    result: Result<Value>,
    input: &Path,
    cancelled: &AtomicBool,
) -> (u8, Vec<Value>) {
    match result {
        Ok(value) => (0, vec![value]),
        Err(_error) if cancelled.load(Ordering::Relaxed) => (130, vec![cancelled_result()]),
        Err(error) => {
            let path = media::absolute(input).unwrap_or_else(|_| input.to_owned());
            let mut failed =
                json!({"status":"failed","source":path,"files":[],"error":error.to_string()});
            if let Some(record) = error.downcast_ref::<recovery::RecoveryFailure>() {
                failed["work_directory"] = json!(record.work_directory);
            }
            (1, vec![failed])
        }
    }
}

fn cancelled_result() -> Value {
    json!({"status":"cancelled","files":[],"error":"Cancelled; work files retained"})
}

fn main() -> ExitCode {
    let args: Vec<OsString> = std::env::args_os().skip(1).collect();
    let first = args
        .first()
        .and_then(|value| value.to_str())
        .unwrap_or_default();
    if first == "--native-commands" && args.len() == 1 {
        println!("{}", json!(NATIVE));
        return ExitCode::SUCCESS;
    }
    if first == "--version" && args.len() == 1 {
        println!("Cutgrain {VERSION}");
        return ExitCode::SUCCESS;
    }
    if !NATIVE.contains(&first) {
        if let Some((python, script)) = legacy() {
            return match Command::new(python)
                .args(["-X", "utf8"])
                .arg(script)
                .args(&args)
                .status()
            {
                Ok(status) => ExitCode::from(
                    status
                        .code()
                        .and_then(|value| value.try_into().ok())
                        .unwrap_or(1),
                ),
                Err(error) => {
                    eprintln!("Start the compatibility CLI: {error}");
                    ExitCode::FAILURE
                }
            };
        }
    }
    let cli = Cli::parse();
    let print_json = cli.operation.print_json();
    let cancel = Arc::new(AtomicBool::new(false));
    let signal = Arc::clone(&cancel);
    if let Err(error) = ctrlc::set_handler(move || signal.store(true, Ordering::Relaxed)) {
        eprintln!("Set up cancellation: {error}");
        return ExitCode::from(2);
    }
    let (code, results) = match cli.operation.execute(&cancel) {
        Ok(result) => result,
        Err(error) if error.is::<media::Cancelled>() => (130, vec![cancelled_result()]),
        Err(error) => (
            1,
            vec![json!({"status":"failed","files":[],"error":format!("{error:#}")})],
        ),
    };
    if print_json {
        println!(
            "{}",
            json!({"version":VERSION,"exit_code":code,"cancelled":code == 130,"results":results})
        );
    } else {
        for row in results {
            if let Some(error) = row["error"].as_str() {
                eprintln!("{error}");
            } else if let Some(files) = row["files"].as_array().filter(|files| !files.is_empty()) {
                let files = files
                    .iter()
                    .filter_map(Value::as_str)
                    .collect::<Vec<_>>()
                    .join(", ");
                let status = row["status"].as_str().unwrap_or_default();
                if let Some(first) = status.chars().next() {
                    println!(
                        "{}{}: {files}",
                        first.to_uppercase(),
                        &status[first.len_utf8()..]
                    );
                }
            } else {
                println!("{row:#}");
            }
        }
    }
    ExitCode::from(code)
}
