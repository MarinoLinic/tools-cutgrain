//! Bounded strict decoding and complete-fragment recovery. Originals are never modified.
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use std::ffi::OsString;
use std::fs::{self, File, OpenOptions};
use std::io::{ErrorKind, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::SystemTime;

use crate::media::{Runner, absolute, add, duration, probe, publish_file, streams, target};

const COPY_BYTES: usize = 1024 * 1024;
const MAX_BOXES: usize = 1_000_000;

/// A failure retains the runner directory without changing the user-facing error.
/// CLI/bridge callers can downcast this error to include `work_directory` in a receipt.
#[derive(Debug)]
pub struct RecoveryFailure {
    pub work_directory: PathBuf,
    inner: anyhow::Error,
}

impl std::fmt::Display for RecoveryFailure {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        std::fmt::Display::fmt(&self.inner, f)
    }
}
impl std::error::Error for RecoveryFailure {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        Some(self.inner.as_ref())
    }
}

fn retained<T>(result: Result<T>, runner: &Runner<'_>) -> Result<T> {
    result.map_err(|inner| {
        RecoveryFailure {
            work_directory: runner.work.clone(),
            inner,
        }
        .into()
    })
}

fn cancelled(cancel: &AtomicBool) -> Result<()> {
    ensure!(
        !cancel.load(Ordering::Relaxed),
        "Cancelled; recovery source and work files retained"
    );
    Ok(())
}

#[derive(Debug, PartialEq, Eq)]
pub(crate) struct Identity {
    device: u64,
    file: u64,
    size: u64,
    modified: SystemTime,
}

pub(crate) fn identity(path: &Path) -> Result<Identity> {
    let file = File::open(path)?;
    let metadata = file.metadata()?;
    #[cfg(windows)]
    let (device, index) = {
        use std::os::windows::io::AsRawHandle;
        #[repr(C)]
        #[derive(Default)]
        struct FileTime {
            low: u32,
            high: u32,
        }
        #[repr(C)]
        #[derive(Default)]
        struct Information {
            attributes: u32,
            creation: FileTime,
            access: FileTime,
            write: FileTime,
            volume: u32,
            size_high: u32,
            size_low: u32,
            links: u32,
            index_high: u32,
            index_low: u32,
        }
        #[link(name = "kernel32")]
        unsafe extern "system" {
            fn GetFileInformationByHandle(
                handle: *mut std::ffi::c_void,
                info: *mut Information,
            ) -> i32;
        }
        let mut info = Information::default();
        // The handle remains alive for the call and the C layout matches BY_HANDLE_FILE_INFORMATION.
        ensure!(
            unsafe { GetFileInformationByHandle(file.as_raw_handle(), &mut info) } != 0,
            "Cannot inspect recording identity: {}",
            std::io::Error::last_os_error()
        );
        (
            u64::from(info.volume),
            (u64::from(info.index_high) << 32) | u64::from(info.index_low),
        )
    };
    #[cfg(unix)]
    let (device, index) = {
        use std::os::unix::fs::MetadataExt;
        (metadata.dev(), metadata.ino())
    };
    #[cfg(not(any(windows, unix)))]
    let (device, index) = (0, 0);
    Ok(Identity {
        device,
        file: index,
        size: metadata.len(),
        modified: metadata.modified()?,
    })
}

fn check_source(path: &Path, before: &Identity) -> Result<()> {
    ensure!(
        identity(path)? == *before,
        "The source changed during inspection. Stop recording before recovering it."
    );
    Ok(())
}

fn phase(message: &str) {
    eprintln!("{message}");
}

fn verify_with_runner(
    source: &Path,
    require_audio: bool,
    cancel: &AtomicBool,
    runner: &mut Runner<'_>,
) -> Result<Value> {
    cancelled(cancel)?;
    let before = identity(source)?;
    let info = probe(source)?;
    let tracks: Vec<_> = streams(&info)
        .iter()
        .filter(|s| {
            matches!(s["codec_type"].as_str(), Some("video" | "audio"))
                && !s["disposition"]["attached_pic"]
                    .as_i64()
                    .is_some_and(|n| n != 0)
                && s["disposition"]["attached_pic"] != true
        })
        .collect();
    ensure!(
        tracks.iter().any(|s| s["codec_type"] == "video"),
        "Media verification requires a video track"
    );
    ensure!(
        !require_audio || tracks.iter().any(|s| s["codec_type"] == "audio"),
        "Expected audio is missing from this recording"
    );
    let seconds = duration(&info);
    let mut decoded = Vec::new();
    for stream in tracks {
        cancelled(cancel)?;
        let index = stream["index"]
            .as_i64()
            .or_else(|| stream["index"].as_str()?.parse().ok())
            .context("Media track has no numeric index")?;
        let kind = stream["codec_type"]
            .as_str()
            .context("Media track has no type")?;
        let mut args = Vec::<OsString>::new();
        add(&mut args, &["-xerror", "-err_detect", "explode", "-i"]);
        args.push(source.as_os_str().into());
        add(&mut args, &["-map", &format!("0:{index}")]);
        if kind == "video" {
            add(
                &mut args,
                &[
                    "-an",
                    "-vf",
                    "scale=1:1,format=gray",
                    "-fps_mode",
                    "passthrough",
                    "-threads:v",
                    "1",
                    "-c:v",
                    "rawvideo",
                    "-pix_fmt",
                    "gray",
                    "-f",
                    "rawvideo",
                    "-",
                ],
            );
        } else {
            add(
                &mut args,
                &[
                    "-vn",
                    "-ac",
                    "1",
                    "-ar",
                    "48000",
                    "-c:a",
                    "pcm_s16le",
                    "-f",
                    "s16le",
                    "-",
                ],
            );
        }
        let label = format!("Decoding complete {kind} track {index}");
        phase(&label);
        let bytes = runner.run(&args, &label, None)?;
        ensure!(
            bytes != 0 && (kind != "audio" || bytes % 2 == 0),
            "Track {index} did not decode complete {kind} data"
        );
        let mut row = json!({"index":index,"type":kind,"codec":stream["codec_name"]});
        if kind == "video" {
            row["frames"] = json!(bytes);
        } else {
            row["samples"] = json!(bytes / 2);
            row["sample_rate"] = json!(48000);
            row["decoded_seconds"] = json!(bytes as f64 / 96000.);
        }
        decoded.push(row);
    }
    check_source(source, &before)?;
    Ok(
        json!({"status":"verified","source":source,"duration":seconds,
        "decoded_tracks":decoded,"work_directory":runner.work}),
    )
}

/// Strictly decode every ordinary video and audio track using bounded memory.
pub fn verify_media(source: &Path, require_audio: bool, cancel: &AtomicBool) -> Result<Value> {
    let source = absolute(source)?;
    let mut runner = Runner::new(cancel)?;
    let result = verify_with_runner(&source, require_audio, cancel, &mut runner);
    retained(result, &runner)
}

#[derive(Debug, PartialEq, Eq)]
struct Boundary {
    fragments: u64,
    retained: u64,
    total: u64,
}
impl Boundary {
    fn value(&self) -> Value {
        json!({"complete_fragments":self.fragments,"retained_bytes":self.retained,
            "source_bytes":self.total,"discarded_tail_bytes":self.total-self.retained})
    }
}

fn read_header<const N: usize>(file: &mut File) -> Result<Option<[u8; N]>> {
    let mut bytes = [0; N];
    match file.read_exact(&mut bytes) {
        Ok(()) => Ok(Some(bytes)),
        Err(e) if e.kind() == ErrorKind::UnexpectedEof => Ok(None),
        Err(e) => Err(e.into()),
    }
}

fn bytes_repr(bytes: &[u8]) -> String {
    let quote = if bytes.contains(&b'\'') && !bytes.contains(&b'"') {
        '"'
    } else {
        '\''
    };
    let mut output = format!("b{quote}");
    for &byte in bytes {
        match byte {
            b'\\' => output.push_str("\\\\"),
            b'\n' => output.push_str("\\n"),
            b'\r' => output.push_str("\\r"),
            b'\t' => output.push_str("\\t"),
            b if b == quote as u8 => {
                output.push('\\');
                output.push(quote);
            }
            32..=126 => output.push(char::from(byte)),
            _ => output.push_str(&format!("\\x{byte:02x}")),
        }
    }
    output.push(quote);
    output
}

fn complete_prefix(source: &Path, cancel: &AtomicBool) -> Result<Boundary> {
    let mut file = File::open(source)?;
    let total = file.metadata()?.len();
    let (mut has_type, mut has_init, mut fragment_start) = (false, false, None);
    let (mut last_end, mut fragments, mut offset) = (0, 0, 0_u64);
    let mut finished = false;
    for _ in 0..MAX_BOXES {
        cancelled(cancel)?;
        if offset == total {
            finished = true;
            break;
        }
        file.seek(SeekFrom::Start(offset))?;
        let Some(header) = read_header::<8>(&mut file)? else {
            finished = true;
            break;
        };
        let mut size = u64::from(u32::from_be_bytes(header[..4].try_into()?));
        let kind: [u8; 4] = header[4..].try_into()?;
        let mut header_size = 8;
        if size == 1 {
            let Some(extended) = read_header::<8>(&mut file)? else {
                finished = true;
                break;
            };
            size = u64::from_be_bytes(extended);
            header_size = 16;
        }
        ensure!(
            size != 0,
            "Open-ended MP4 boxes have no recoverable complete-unit boundary"
        );
        ensure!(size >= header_size, "Invalid MP4 box size at byte {offset}");
        if size > total - offset {
            ensure!(
                [*b"moof", *b"mdat"].contains(&kind),
                "Incomplete MP4 metadata at byte {offset}"
            );
            finished = true;
            break;
        }
        match &kind {
            b"ftyp" => {
                ensure!(
                    !has_type && !has_init && fragments == 0,
                    "Multiple or misplaced MP4 file headers"
                );
                has_type = true;
            }
            b"moov" => {
                ensure!(
                    has_type && !has_init && fragments == 0 && fragment_start.is_none(),
                    "Recovery requires one initialization box before the fragments"
                );
                has_init = true;
            }
            b"moof" => {
                ensure!(
                    has_init && fragment_start.is_none(),
                    "Unexpected MP4 fragment header"
                );
                fragment_start = Some(offset);
            }
            b"mdat" => {
                ensure!(
                    fragment_start.is_some(),
                    "Recovery requires fragmented MP4; this file has no fragment header"
                );
                fragments += 1;
                last_end = offset + size;
                fragment_start = None;
            }
            b"free" | b"skip" | b"styp" | b"sidx" => {
                ensure!(
                    fragment_start.is_none(),
                    "Fragment header must be followed by its media data"
                );
            }
            b"mfra" if fragments != 0 && fragment_start.is_none() => {
                finished = true;
                break;
            }
            _ => bail!("Unsupported MP4 box {} at byte {offset}", bytes_repr(&kind)),
        }
        offset += size;
    }
    ensure!(finished, "MP4 contains too many boxes for bounded recovery");
    ensure!(
        has_type && has_init && fragments != 0,
        "No complete video fragment is available to recover"
    );
    Ok(Boundary {
        fragments,
        retained: last_end,
        total,
    })
}

fn recover_with_runner(
    source: &Path,
    output: &Path,
    require_audio: bool,
    cancel: &AtomicBool,
    runner: &mut Runner<'_>,
) -> Result<Value> {
    cancelled(cancel)?;
    let before = identity(source)?;
    phase("Inspecting complete recording fragments");
    let boundary = complete_prefix(source, cancel)?;
    check_source(source, &before)?;
    let prefix = runner.work.join("complete-prefix.mp4");
    let mut remaining = boundary.retained;
    phase("Copying complete recording fragments");
    {
        let mut original = File::open(source)?;
        let mut copy = OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&prefix)?;
        let mut buffer = vec![0_u8; COPY_BYTES];
        while remaining != 0 {
            cancelled(cancel)?;
            let take = remaining.min(COPY_BYTES as u64) as usize;
            let count = original.read(&mut buffer[..take])?;
            ensure!(
                count != 0,
                "Recording ended before its complete fragment boundary"
            );
            copy.write_all(&buffer[..count])?;
            remaining -= count as u64;
        }
        copy.flush()?;
    }
    check_source(source, &before)?;
    let _prefix_verification = verify_with_runner(&prefix, require_audio, cancel, runner)?;
    let staged = runner.work.join("recovered.mp4");
    phase("Finalizing recovered media");
    let mut args = Vec::new();
    add(&mut args, &["-xerror", "-err_detect", "explode", "-i"]);
    args.push(prefix.as_os_str().into());
    add(
        &mut args,
        &[
            "-map",
            "0:V",
            "-map",
            "0:a?",
            "-map_metadata",
            "0",
            "-c",
            "copy",
            "-movflags",
            "+faststart",
        ],
    );
    args.push(staged.as_os_str().into());
    runner.run(&args, "Finalizing recovered media", None)?;
    let verification = verify_with_runner(&staged, require_audio, cancel, runner)?;
    check_source(source, &before)?;
    phase("Publishing verified recovered media");
    cancelled(cancel)?;
    let mut media = probe(&staged)?;
    let bytes = fs::metadata(&staged)?.len();
    ensure!(
        bytes >= 64 && !streams(&media).is_empty(),
        "Render is empty; output was not published"
    );
    ensure!(
        streams(&media).iter().any(|s| s["codec_type"] == "video"),
        "Render has no video; output was not published"
    );
    let actual = duration(&media);
    publish_file(&staged, output, false, cancel)?;
    media["path"] = json!(output);
    media["format"]["filename"] = json!(output);
    let mut result = json!({"status":"saved","files":[output],"duration":actual,"bytes":bytes,"media":media,
        "source":source,"recovery":boundary.value(),"verification":verification,"work_directory":runner.work});
    // Publication is already committed. A diagnostic-write failure must not hide that success.
    let receipt = serde_json::to_string_pretty(&result)? + "\n";
    if let Err(error) = fs::write(runner.work.join("recovery.json"), receipt) {
        result["receipt_error"] = json!(error.to_string());
    }
    Ok(result)
}

/// Preserve the original and publish only a completely decoded remuxed MP4 prefix.
pub fn recover_media(
    source: &Path,
    output: &Path,
    require_audio: bool,
    cancel: &AtomicBool,
) -> Result<Value> {
    let mut runner = Runner::new(cancel)?;
    let result = (|| {
        let source = absolute(source)?;
        // Python resolves the original strictly before inspecting the requested destination.
        fs::metadata(&source)?;
        // Preserve Python's existing-output precedence, including an output equal to the source.
        let requested = absolute(output)?;
        ensure!(
            !requested.exists(),
            "Output already exists: {}. Choose another name or use --overwrite.",
            requested.display()
        );
        let output = target(&requested, false, &[&source])?;
        ensure!(
            output
                .extension()
                .is_some_and(|ext| ext.eq_ignore_ascii_case("mp4")),
            "Recovered output must end in .mp4"
        );
        recover_with_runner(&source, &output, require_audio, cancel, &mut runner)
    })();
    retained(result, &runner)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn atom(kind: &[u8; 4], bytes: &[u8]) -> Vec<u8> {
        let mut data = ((bytes.len() + 8) as u32).to_be_bytes().to_vec();
        data.extend_from_slice(kind);
        data.extend_from_slice(bytes);
        data
    }
    fn scan(bytes: &[u8]) -> Result<Boundary> {
        let mut source = tempfile::NamedTempFile::new()?;
        source.write_all(bytes)?;
        complete_prefix(source.path(), &AtomicBool::new(false))
    }
    fn initialization() -> Vec<u8> {
        [atom(b"ftyp", b"isom"), atom(b"moov", b"init")].concat()
    }

    #[test]
    fn retains_only_complete_units_and_ignores_final_index() {
        let one = [
            initialization(),
            atom(b"moof", b"unit"),
            atom(b"mdat", b"video"),
        ]
        .concat();
        let mut interrupted = one.clone();
        interrupted.extend_from_slice(&atom(b"moof", b"next"));
        interrupted.extend_from_slice(&[0, 0, 0, 99, b'm', b'd', b'a', b't', 0]);
        assert_eq!(
            scan(&interrupted).unwrap(),
            Boundary {
                fragments: 1,
                retained: one.len() as u64,
                total: interrupted.len() as u64
            }
        );
        let indexed = [
            one.clone(),
            atom(b"mfra", b"index"),
            atom(b"uuid", b"unread"),
        ]
        .concat();
        assert_eq!(scan(&indexed).unwrap().retained, one.len() as u64);
    }

    #[test]
    fn rejects_metadata_disorder_open_lengths_and_incomplete_initialization() {
        for (bytes, expected) in [
            (
                [initialization(), atom(b"mdat", b"ordinary")].concat(),
                "no fragment header",
            ),
            (
                [initialization(), atom(b"moof", b"unit"), atom(b"free", b"")].concat(),
                "must be followed",
            ),
            (
                [initialization(), vec![0, 0, 0, 0, b'm', b'd', b'a', b't']].concat(),
                "Open-ended",
            ),
            (
                [initialization(), vec![0, 0, 0, 99, b'u', b'u', b'i', b'd']].concat(),
                "Incomplete MP4 metadata",
            ),
            (
                [
                    initialization(),
                    atom(b"moof", b"unit"),
                    atom(b"moof", b"again"),
                ]
                .concat(),
                "Unexpected MP4 fragment",
            ),
            (initialization(), "No complete video fragment"),
        ] {
            assert!(
                scan(&bytes).unwrap_err().to_string().contains(expected),
                "{expected}"
            );
        }
    }

    #[test]
    fn extended_headers_and_overflowing_claims_are_bounded() {
        let mut bytes = initialization();
        bytes.extend_from_slice(&[0, 0, 0, 1, b'm', b'o', b'o', b'f']);
        bytes.extend_from_slice(&16_u64.to_be_bytes());
        bytes.extend_from_slice(&atom(b"mdat", b"data"));
        assert_eq!(scan(&bytes).unwrap().fragments, 1);
        bytes.extend_from_slice(&[0, 0, 0, 1, b'm', b'o', b'o', b'f']);
        bytes.extend_from_slice(&u64::MAX.to_be_bytes());
        assert_eq!(scan(&bytes).unwrap().fragments, 1);
    }

    #[test]
    fn detects_changed_identity_and_cancellation() {
        let mut file = tempfile::NamedTempFile::new().unwrap();
        file.write_all(b"source").unwrap();
        let before = identity(file.path()).unwrap();
        file.write_all(b"new").unwrap();
        assert!(
            check_source(file.path(), &before)
                .unwrap_err()
                .to_string()
                .contains("source changed")
        );
        assert!(
            complete_prefix(file.path(), &AtomicBool::new(true))
                .unwrap_err()
                .to_string()
                .contains("Cancelled")
        );
    }

    #[test]
    fn detects_replaced_file_even_when_size_and_time_match() {
        let directory = tempfile::tempdir().unwrap();
        let source = directory.path().join("source.mp4");
        fs::write(&source, b"same bytes").unwrap();
        let before = identity(&source).unwrap();
        let mut replacement = tempfile::NamedTempFile::new_in(directory.path()).unwrap();
        replacement.write_all(b"same bytes").unwrap();
        replacement.as_file().set_modified(before.modified).unwrap();
        replacement.persist(&source).unwrap();
        let after = identity(&source).unwrap();
        assert_eq!(before.size, after.size);
        assert_eq!(before.modified, after.modified);
        assert_ne!(before.file, after.file);
        assert!(check_source(&source, &before).is_err());
    }
}
