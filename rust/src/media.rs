use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use std::ffi::{OsStr, OsString};
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{self, RecvTimeoutError};
use std::thread;
use std::time::{Duration, Instant};
use tempfile::{Builder, NamedTempFile};

pub const FORMATS: [&str; 6] = ["mp4", "mkv", "mov", "webm", "avi", "gif"];
pub const AUDIO_FORMATS: [&str; 5] = ["mp3", "m4a", "wav", "flac", "opus"];

#[derive(Debug)]
pub struct Cancelled;

impl std::fmt::Display for Cancelled {
    fn fmt(&self, formatter: &mut std::fmt::Formatter) -> std::fmt::Result {
        formatter.write_str("Cancelled; work files retained")
    }
}

impl std::error::Error for Cancelled {}

pub fn home_path(path: &Path) -> PathBuf {
    if let Ok(rest) = path.strip_prefix("~") {
        if let Some(home) = std::env::var_os(if cfg!(windows) { "USERPROFILE" } else { "HOME" }) {
            return PathBuf::from(home).join(rest);
        }
    }
    path.to_owned()
}

pub fn absolute(path: &Path) -> Result<PathBuf> {
    let path = std::path::absolute(home_path(path))?;
    if path.exists() {
        return Ok(dunce::canonicalize(path)?);
    }
    let mut existing = path.as_path();
    while !existing.exists() {
        existing = existing.parent().context("Path has no existing parent")?;
    }
    let tail = path.strip_prefix(existing)?;
    let mut result = dunce::canonicalize(existing)?;
    for segment in tail.components() {
        use std::path::Component;
        match segment {
            Component::ParentDir => {
                result.pop();
            }
            Component::Normal(name) => result.push(name),
            _ => {}
        }
    }
    Ok(result)
}

pub fn ext(path: &Path) -> String {
    path.extension()
        .and_then(OsStr::to_str)
        .unwrap_or_default()
        .to_ascii_lowercase()
}

pub fn executable(name: &str) -> Result<PathBuf> {
    let variable = format!("VT_{}", name.to_uppercase());
    let binary = OsString::from(std::env::var_os(&variable).unwrap_or_else(|| name.into()));
    let file = Path::new(&binary);
    let resolve = |candidate: PathBuf| -> Option<PathBuf> {
        if candidate.is_file() {
            return dunce::canonicalize(candidate).ok();
        }
        if cfg!(windows) && candidate.extension().is_none() {
            let exe = candidate.with_extension("exe");
            if exe.is_file() {
                return dunce::canonicalize(exe).ok();
            }
        }
        None
    };
    if file.is_absolute() || file.components().count() > 1 {
        if let Some(path) = resolve(file.to_owned()) {
            return Ok(path);
        }
    } else if let Some(paths) = std::env::var_os("PATH") {
        for directory in std::env::split_paths(&paths) {
            if let Some(path) = resolve(directory.join(&binary)) {
                return Ok(path);
            }
        }
    }
    bail!("{name} is missing. Install FFmpeg and add its bin folder to PATH, or set {variable}.")
}

pub fn command(program: impl AsRef<OsStr>) -> Command {
    let mut cmd = Command::new(program);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd
}

fn terminate(child: &mut Child) {
    if child.try_wait().ok().flatten().is_some() {
        return;
    }
    #[cfg(windows)]
    {
        let _ = command("taskkill.exe")
            .args(["/PID", &child.id().to_string(), "/T", "/F"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }
    let _ = child.kill();
    let _ = child.wait();
}

pub fn probe(path: &Path) -> Result<Value> {
    let path = absolute(path)?;
    ensure!(path.is_file(), "File not found: {}", path.display());
    let mut child = command(executable("ffprobe")?)
        .args([
            "-v",
            "error",
            "-show_format",
            "-show_streams",
            "-of",
            "json",
        ])
        .arg(&path)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()?;
    let mut stdout = child.stdout.take().context("FFprobe has no stdout")?;
    let mut stderr = child.stderr.take().context("FFprobe has no stderr")?;
    // Drain both streams while enforcing a timeout. No output-bearing process holds up caller shutdown.
    let (tx, rx) = mpsc::channel();
    let reader = thread::spawn(move || {
        let mut bytes = Vec::new();
        let data = (&mut stdout)
            .take(16 << 20)
            .read_to_end(&mut bytes)
            .map(|_| bytes);
        let _ = tx.send(data);
    });
    let log_reader = thread::spawn(move || {
        let mut bytes = Vec::new();
        let _ = (&mut stderr).take(16 << 10).read_to_end(&mut bytes);
        bytes
    });
    let started = Instant::now();
    let bytes = match rx.recv_timeout(Duration::from_secs(60)) {
        Ok(value) => value?,
        Err(_) => {
            terminate(&mut child);
            bail!("FFprobe timed out reading {}", path.display());
        }
    };
    let code = loop {
        if let Some(code) = child.try_wait()? {
            break code;
        }
        if started.elapsed() > Duration::from_secs(60) {
            terminate(&mut child);
            bail!("FFprobe timed out reading {}", path.display());
        }
        thread::sleep(Duration::from_millis(5));
    };
    let _ = reader.join();
    let log = log_reader.join().unwrap_or_default();
    ensure!(
        code.success(),
        "Cannot read {}: {}",
        path.file_name().unwrap_or_default().to_string_lossy(),
        String::from_utf8_lossy(&log).trim()
    );
    let mut info: Value =
        serde_json::from_slice(&bytes).context("FFprobe did not return valid JSON")?;
    info["path"] = json!(path);
    Ok(info)
}

pub fn streams(info: &Value) -> &[Value] {
    info["streams"]
        .as_array()
        .map(Vec::as_slice)
        .unwrap_or_default()
}

pub fn has_stream(info: &Value, kind: &str) -> bool {
    streams(info)
        .iter()
        .any(|stream| stream["codec_type"] == kind)
}

pub fn duration(info: &Value) -> f64 {
    std::iter::once(&info["format"]["duration"])
        .chain(streams(info).iter().map(|stream| &stream["duration"]))
        .filter_map(|value| value.as_f64().or_else(|| value.as_str()?.parse().ok()))
        .fold(0., f64::max)
}

pub struct Runner<'a> {
    pub work: PathBuf,
    cancelled: &'a AtomicBool,
    sequence: usize,
}

impl<'a> Runner<'a> {
    pub fn new(cancelled: &'a AtomicBool) -> Result<Self> {
        let root = std::env::var_os("VT_WORK_DIR")
            .map(PathBuf::from)
            .unwrap_or_else(|| std::env::temp_dir().join("video-tools"));
        fs::create_dir_all(&root)?;
        let work = Builder::new()
            .prefix("vt-")
            .tempdir_in(absolute(&root)?)?
            .keep();
        Ok(Self {
            work,
            cancelled,
            sequence: 0,
        })
    }

    pub fn last_log(&self) -> PathBuf {
        self.work.join(format!("ffmpeg-{:03}.log", self.sequence))
    }

    pub fn check(&self) -> Result<()> {
        check_cancel(self.cancelled)
    }

    pub fn run(&mut self, args: &[OsString], phase: &str, cwd: Option<&Path>) -> Result<u64> {
        self.check()?;
        self.sequence += 1;
        let argv = [
            "-hide_banner",
            "-nostdin",
            "-y",
            "-loglevel",
            "error",
            "-threads",
            "2",
            "-filter_threads",
            "1",
            "-filter_complex_threads",
            "1",
            "-nostats",
        ];
        let ffmpeg = executable("ffmpeg")?;
        let command_log: Vec<String> = std::iter::once(ffmpeg.to_string_lossy().into_owned())
            .chain(argv.iter().map(|arg| (*arg).to_string()))
            .chain(args.iter().map(|arg| arg.to_string_lossy().into_owned()))
            .collect();
        let name = self.sequence;
        fs::write(
            self.work.join(format!("command-{name:03}.json")),
            serde_json::to_vec_pretty(&command_log)?,
        )?;
        let log = self.last_log();
        let mut cmd = command(ffmpeg);
        cmd.args(argv)
            .args(args)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(File::create(&log)?);
        if let Some(cwd) = cwd {
            cmd.current_dir(cwd);
        }
        let mut child = cmd.spawn()?;
        let mut stdout = child.stdout.take().context("FFmpeg has no stdout")?;
        let (sender, receiver) = mpsc::channel();
        let drain = thread::spawn(move || {
            // Verification may emit raw frames or PCM. Count it without retaining pixels.
            let count = std::io::copy(&mut stdout, &mut std::io::sink());
            let _ = sender.send(());
            count
        });
        let result = loop {
            if let Err(error) = self.check() {
                terminate(&mut child);
                break Err(error);
            }
            match child.try_wait() {
                Ok(Some(status)) => break Ok(status),
                Ok(None) => {}
                Err(error) => {
                    terminate(&mut child);
                    break Err(error.into());
                }
            }
            match receiver.recv_timeout(Duration::from_millis(20)) {
                Ok(()) | Err(RecvTimeoutError::Disconnected) => {
                    thread::sleep(Duration::from_millis(2))
                }
                Err(RecvTimeoutError::Timeout) => {}
            }
        };
        let bytes = drain
            .join()
            .map_err(|_| anyhow::anyhow!("FFmpeg output reader stopped"))?;
        let code = result?;
        self.check()?;
        if !code.success() {
            let mut file = File::open(log)?;
            let length = file.metadata()?.len();
            file.seek(SeekFrom::Start(length.saturating_sub(4000)))?;
            let mut tail = Vec::new();
            file.read_to_end(&mut tail)?;
            bail!(
                "FFmpeg failed during {phase}: {}\nWork files: {}",
                String::from_utf8_lossy(&tail),
                self.work.display()
            );
        }
        Ok(bytes?)
    }
}

pub fn check_cancel(cancelled: &AtomicBool) -> Result<()> {
    if cancelled.load(Ordering::Relaxed) {
        return Err(Cancelled.into());
    }
    Ok(())
}

pub fn target(requested: &Path, overwrite: bool, inputs: &[&Path]) -> Result<PathBuf> {
    let requested = absolute(requested)?;
    for input in inputs {
        ensure!(
            absolute(input)? != requested,
            "Output must not overwrite an input file"
        );
    }
    ensure!(
        !requested.exists() || overwrite,
        "Output already exists: {}. Choose another name or use --overwrite.",
        requested.display()
    );
    fs::create_dir_all(requested.parent().context("Output requires a folder")?)?;
    Ok(requested)
}

pub fn publish(
    staged: &Path,
    target: &Path,
    overwrite: bool,
    expected: Option<f64>,
    video: bool,
    cancel: &AtomicBool,
) -> Result<Value> {
    check_cancel(cancel)?;
    let mut info = probe(staged)?;
    let bytes = staged.metadata()?.len();
    ensure!(
        bytes >= 64 && !streams(&info).is_empty(),
        "Render is empty; output was not published"
    );
    ensure!(
        !video || has_stream(&info, "video"),
        "Render has no video; output was not published"
    );
    let actual = duration(&info);
    if let Some(seconds) = expected {
        ensure!(
            seconds == 0.
                || actual == 0.
                || (actual - seconds).abs() <= 0.25_f64.max(seconds * 0.002),
            "Render duration {actual:.3}s differs from expected {seconds:.3}s; output was not published"
        );
    }
    publish_file(staged, target, overwrite, cancel)?;
    info["path"] = json!(target);
    info["format"]["filename"] = json!(target);
    Ok(json!({"status":"saved","files":[target],"duration":actual,"bytes":bytes,"media":info}))
}

fn copy_cancellable(
    source: &mut impl Read,
    output: &mut impl Write,
    cancel: &AtomicBool,
) -> Result<()> {
    let mut buffer = vec![0_u8; 1024 * 1024];
    loop {
        check_cancel(cancel)?;
        let bytes = source.read(&mut buffer)?;
        if bytes == 0 {
            return Ok(());
        }
        output.write_all(&buffer[..bytes])?;
    }
}

pub fn publish_file(
    staged: &Path,
    target: &Path,
    overwrite: bool,
    cancel: &AtomicBool,
) -> Result<Option<PathBuf>> {
    let parent = target.parent().context("Output requires a folder")?;
    let name = target
        .file_name()
        .context("Output requires a filename")?
        .to_string_lossy();
    let pending = NamedTempFile::new_in(parent)?;
    let mut source = File::open(staged)?;
    copy_cancellable(&mut source, &mut pending.as_file(), cancel)?;
    pending.as_file().sync_all()?;
    let lock = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(parent.join(format!(".{name}.vt-lock")))?;
    lock.try_lock()
        .map_err(|error| anyhow::anyhow!("Cannot lock output {}: {error}", target.display()))?;
    check_cancel(cancel)?;
    let backup = if overwrite && target.is_file() {
        let mut backup = Builder::new()
            .prefix(&format!("{name}.backup-"))
            .rand_bytes(8)
            .tempfile_in(parent)?;
        copy_cancellable(&mut File::open(target)?, &mut backup, cancel)?;
        backup.flush()?;
        backup.as_file().sync_all()?;
        Some(backup.keep()?.1)
    } else {
        None
    };
    // Persist atomically only after the staging copy and any previous-output backup are complete.
    check_cancel(cancel)?;
    if overwrite {
        pending.persist(target)?;
    } else {
        pending.persist_noclobber(target)?;
    }
    Ok(backup)
}

pub fn add(args: &mut Vec<OsString>, values: &[&str]) {
    args.extend(values.iter().map(OsString::from));
}

pub fn fit_filter(w: u32, h: u32, fit: &str) -> String {
    if fit == "contain" {
        format!(
            "scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
        )
    } else {
        format!("scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1")
    }
}

pub fn atempo(mut speed: f64) -> String {
    let mut parts = Vec::new();
    while speed > 2. {
        parts.push(String::from("atempo=2"));
        speed /= 2.;
    }
    while speed < 0.5 {
        parts.push(String::from("atempo=0.5"));
        speed *= 2.;
    }
    parts.push(format!("atempo={speed}"));
    parts.join(",")
}

pub fn encoding(
    format: &str,
    quality: u32,
    codec: &str,
    audio_bitrate: u32,
) -> Result<Vec<OsString>> {
    ensure!(FORMATS.contains(&format), "Unsupported format: {format}");
    ensure!(quality <= 40, "quality must be between 0 and 40");
    let mut args = Vec::new();
    match format {
        "gif" => add(&mut args, &["-loop", "0"]),
        "webm" => {
            ensure!(
                ["h264", "vp9"].contains(&codec),
                "WebM uses VP9; H.265 is not compatible"
            );
            add(
                &mut args,
                &[
                    "-c:v",
                    "libvpx-vp9",
                    "-crf",
                    &(quality + 10).to_string(),
                    "-b:v",
                    "0",
                    "-cpu-used",
                    "4",
                    "-row-mt",
                    "1",
                    "-c:a",
                    "libopus",
                    "-b:a",
                    "160k",
                ],
            );
        }
        "avi" => {
            ensure!(
                codec == "h264",
                "AVI uses MPEG-4 for legacy compatibility; use MP4/MKV for other codecs"
            );
            add(
                &mut args,
                &[
                    "-c:v",
                    "mpeg4",
                    "-q:v",
                    "3",
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "192k",
                ],
            );
        }
        _ => {
            ensure!(
                ["h264", "h265"].contains(&codec),
                "MP4, MOV and MKV support h264 or h265 in this program"
            );
            add(
                &mut args,
                &[
                    "-c:v",
                    if codec == "h265" {
                        "libx265"
                    } else {
                        "libx264"
                    },
                    "-crf",
                    &quality.to_string(),
                    "-preset",
                    "veryfast",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    &format!("{audio_bitrate}k"),
                    "-threads",
                    "2",
                ],
            );
            if codec == "h265" {
                add(&mut args, &["-x265-params", "pools=2:frame-threads=2"]);
                if matches!(format, "mp4" | "mov") {
                    add(&mut args, &["-tag:v", "hvc1"]);
                }
            }
            if matches!(format, "mp4" | "mov") {
                add(&mut args, &["-movflags", "+faststart"]);
            }
        }
    }
    Ok(args)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cancelled_publication_keeps_the_existing_output() -> Result<()> {
        let folder = tempfile::tempdir()?;
        let source = folder.path().join("new.mp4");
        let target = folder.path().join("recording.mp4");
        fs::write(&source, b"new data")?;
        fs::write(&target, b"original data")?;
        let cancelled = AtomicBool::new(true);

        let error = publish_file(&source, &target, true, &cancelled).unwrap_err();

        assert!(error.is::<Cancelled>());
        assert_eq!(fs::read(&target)?, b"original data");
        assert_eq!(fs::read(&source)?, b"new data");
        Ok(())
    }

    #[test]
    fn staged_copy_observes_cancellation_between_chunks() {
        struct StopAfterRead<'a>(&'a AtomicBool);
        impl Read for StopAfterRead<'_> {
            fn read(&mut self, data: &mut [u8]) -> std::io::Result<usize> {
                data[0] = b'a';
                self.0.store(true, Ordering::Relaxed);
                Ok(1)
            }
        }

        let cancelled = AtomicBool::new(false);
        let mut output = Vec::new();
        let error =
            copy_cancellable(&mut StopAfterRead(&cancelled), &mut output, &cancelled).unwrap_err();
        assert!(error.is::<Cancelled>());
        assert_eq!(output, b"a");
    }
}
