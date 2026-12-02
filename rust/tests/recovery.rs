//! Generated recordings exercise the Rust API without a Python runtime.
use anyhow::{Context, Result, ensure};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicBool;
use vt_core::{media, recovery};

fn ffmpeg(args: &[&str], output: &Path) -> Result<()> {
    let result = media::command(media::executable("ffmpeg")?)
        .args(["-hide_banner", "-v", "error", "-nostdin", "-n"])
        .args(args)
        .arg(output)
        .output()?;
    ensure!(
        result.status.success(),
        "fixture FFmpeg: {}",
        String::from_utf8_lossy(&result.stderr)
    );
    Ok(())
}
fn hash(path: &Path) -> Result<Vec<u8>> {
    Ok(Sha256::digest(fs::read(path)?).to_vec())
}
fn frames(result: &Value) -> u64 {
    result["decoded_tracks"][0]["frames"].as_u64().unwrap()
}

#[test]
fn generated_recordings_preserve_tracks_sources_and_output_guards() -> Result<()> {
    let root = std::env::var_os("VT_TEST_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(std::env::temp_dir);
    fs::create_dir_all(&root)?;
    let fixture = tempfile::Builder::new()
        .prefix("rust-recovery-")
        .tempdir_in(root)?
        .keep();
    let full = fixture.join("fragmented.mp4");
    ffmpeg(
        &[
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=128x72:rate=12:duration=3",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=997:sample_rate=48000:duration=3",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-map",
            "1:a",
            "-c:v",
            "libx264",
            "-threads:v",
            "1",
            "-preset",
            "ultrafast",
            "-g",
            "12",
            "-keyint_min",
            "12",
            "-sc_threshold",
            "0",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "64k",
            "-movflags",
            "+empty_moov+frag_keyframe+default_base_moof",
            "-flush_packets",
            "1",
        ],
        &full,
    )?;
    let data = fs::read(&full)?;
    let mut offset = 0;
    let mut mdats = Vec::new();
    let mut first_moof = None;
    while offset + 8 <= data.len() {
        let size = u32::from_be_bytes(data[offset..offset + 4].try_into()?) as usize;
        ensure!(
            size >= 8 && offset + size <= data.len(),
            "expected simple generated boxes"
        );
        if &data[offset + 4..offset + 8] == b"moof" {
            first_moof.get_or_insert(offset);
        }
        if &data[offset + 4..offset + 8] == b"mdat" {
            mdats.push((offset, size));
        }
        offset += size;
    }
    ensure!(
        mdats.len() == 3,
        "fixture should have three complete fragments"
    );
    let (last, size) = mdats[2];
    let interrupted = fixture.join("interrupted čćž.mp4");
    fs::write(&interrupted, &data[..last + size / 2])?;
    let mut broken = fs::read(&interrupted)?;
    let (first, size) = mdats[0];
    broken[first + 8..first + size].fill(0xff);
    let corrupt = fixture.join("corrupt.mp4");
    fs::write(&corrupt, broken)?;
    let early = fixture.join("early.mp4");
    fs::write(&early, &data[..first_moof.context("fixture has moof")?])?;
    let regular = fixture.join("regular.mp4");
    ffmpeg(
        &[
            "-i",
            full.to_str().context("fixture path")?,
            "-map",
            "0:v",
            "-map",
            "0:a",
            "-c",
            "copy",
        ],
        &regular,
    )?;
    let silent = fixture.join("silent.mp4");
    ffmpeg(
        &[
            "-i",
            full.to_str().context("fixture path")?,
            "-map",
            "0:v",
            "-an",
            "-c",
            "copy",
            "-movflags",
            "+empty_moov+frag_keyframe+default_base_moof",
        ],
        &silent,
    )?;
    let cancel = AtomicBool::new(false);
    let verified = recovery::verify_media(&full, true, &cancel)?;
    assert_eq!(frames(&verified), 36);
    let tracks = verified["decoded_tracks"].as_array().unwrap();
    assert_eq!(tracks.len(), 3);
    assert!(
        tracks[1..]
            .iter()
            .all(|t| t["samples"].as_u64().unwrap() > 48000 * 2)
    );
    let before = hash(&interrupted)?;
    let recovered_path = fixture.join("recovered čćž.mp4");
    let recovered = recovery::recover_media(&interrupted, &recovered_path, true, &cancel)?;
    assert_eq!(recovered["recovery"]["complete_fragments"], 2);
    assert!(
        recovered["recovery"]["discarded_tail_bytes"]
            .as_u64()
            .unwrap()
            > 0
    );
    assert_eq!(frames(&recovered["verification"]), 24);
    assert_eq!(
        recovered["verification"]["decoded_tracks"]
            .as_array()
            .unwrap()
            .len(),
        3
    );
    assert_eq!(
        frames(&recovery::verify_media(&recovered_path, true, &cancel)?),
        24
    );
    assert_eq!(hash(&interrupted)?, before);
    let complete = recovery::recover_media(&full, &fixture.join("complete.mp4"), true, &cancel)?;
    assert_eq!(complete["recovery"]["complete_fragments"], 3);
    assert_eq!(frames(&complete["verification"]), 36);
    for (i, source) in [&early, &corrupt, &regular].iter().enumerate() {
        let output = fixture.join(format!("reject-{i}.mp4"));
        let before = hash(source)?;
        assert!(recovery::recover_media(source, &output, true, &cancel).is_err());
        assert!(!output.exists());
        assert_eq!(hash(source)?, before);
    }
    assert!(recovery::verify_media(&interrupted, true, &cancel).is_err());
    assert!(recovery::verify_media(&corrupt, true, &cancel).is_err());
    assert!(
        recovery::verify_media(&silent, true, &cancel)
            .unwrap_err()
            .to_string()
            .contains("Expected audio")
    );
    assert!(
        recovery::recover_media(&silent, &fixture.join("missing-audio.mp4"), true, &cancel)
            .is_err()
    );
    let existing = fixture.join("existing.mp4");
    fs::write(&existing, b"existing user output")?;
    assert!(recovery::recover_media(&interrupted, &existing, true, &cancel).is_err());
    assert_eq!(fs::read(&existing)?, b"existing user output");
    assert!(recovery::recover_media(&interrupted, &interrupted, true, &cancel).is_err());
    assert_eq!(hash(&interrupted)?, before);
    let cancelled = fixture.join("cancelled.mp4");
    assert!(
        recovery::recover_media(&interrupted, &cancelled, true, &AtomicBool::new(true)).is_err()
    );
    assert!(!cancelled.exists());
    eprintln!(
        "Retained generated recovery fixtures: {}",
        fixture.display()
    );
    Ok(())
}
