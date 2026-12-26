//! Grouped edits and atomic, guarded manifest publication.
//!
//! The persistent sidecar lock interoperates with the Python manifest writer:
//! byte zero on Windows and flock on Unix. Original manifest bytes are retained
//! in a new backup before replacement; an output path never replaces media.

use super::{
    duration, inspect, number, object, round_frames, transition_default, truthy, validate,
};
use crate::recovery::{Identity, identity};
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::fs::{self, File, OpenOptions};
use std::hash::{BuildHasher, RandomState};
use std::io::{Seek, SeekFrom, Write};
use std::path::{Component, Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

const COLLECTIONS: &[&str] = &["clips", "texts", "overlays", "annotations", "audio_tracks"];

pub fn digest(data: &[u8]) -> String {
    format!("{:x}", Sha256::digest(data))
}

fn token() -> String {
    static NEXT: AtomicU64 = AtomicU64::new(0);
    let input = (
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos(),
        std::process::id(),
        NEXT.fetch_add(1, Ordering::Relaxed),
    );
    let random = RandomState::new();
    format!(
        "{:016x}{:016x}",
        random.hash_one(input),
        random.hash_one((input, 1))
    )
}

fn path_key(path: &Path) -> String {
    let value = path.to_string_lossy().into_owned();
    if cfg!(windows) {
        value.to_lowercase()
    } else {
        value
    }
}

struct WriterLock {
    stream: File,
}

impl WriterLock {
    fn acquire(path: &Path) -> Result<Self> {
        let parent = path.parent().context("Manifest has no parent directory")?;
        fs::create_dir_all(parent)?;
        let filename = path
            .file_name()
            .context("Manifest has no filename")?
            .to_string_lossy();
        let lock_path = parent.join(format!(".{filename}.vt-lock"));
        let mut stream = OpenOptions::new()
            .create(true)
            .read(true)
            .write(true)
            .truncate(false)
            .open(lock_path)?;
        if stream.metadata()?.len() == 0 {
            stream.write_all(b"0")?;
            stream.flush()?;
        }
        stream.seek(SeekFrom::Start(0))?;
        platform_lock::lock(&stream)
            .with_context(|| format!("Another project writer is active: {}", path.display()))?;
        Ok(Self { stream })
    }
}

impl Drop for WriterLock {
    fn drop(&mut self) {
        platform_lock::unlock(&self.stream);
    }
}

#[cfg(windows)]
mod platform_lock {
    use std::{ffi::c_void, fs::File, io, os::windows::io::AsRawHandle};
    #[repr(C)]
    struct Overlapped {
        internal: usize,
        internal_high: usize,
        offset: u32,
        offset_high: u32,
        event: *mut c_void,
    }
    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn LockFileEx(
            file: *mut c_void,
            flags: u32,
            reserved: u32,
            low: u32,
            high: u32,
            overlapped: *mut Overlapped,
        ) -> i32;
        fn UnlockFileEx(
            file: *mut c_void,
            reserved: u32,
            low: u32,
            high: u32,
            overlapped: *mut Overlapped,
        ) -> i32;
    }
    pub fn lock(file: &File) -> io::Result<()> {
        let mut overlapped: Overlapped = unsafe { std::mem::zeroed() };
        // LOCKFILE_EXCLUSIVE_LOCK | LOCKFILE_FAIL_IMMEDIATELY, one byte at zero.
        if unsafe { LockFileEx(file.as_raw_handle(), 3, 0, 1, 0, &mut overlapped) } == 0 {
            Err(io::Error::last_os_error())
        } else {
            Ok(())
        }
    }
    pub fn unlock(file: &File) {
        let mut overlapped: Overlapped = unsafe { std::mem::zeroed() };
        unsafe {
            UnlockFileEx(file.as_raw_handle(), 0, 1, 0, &mut overlapped);
        }
    }
}

#[cfg(unix)]
mod platform_lock {
    use std::{fs::File, io, os::fd::AsRawFd};
    unsafe extern "C" {
        fn flock(fd: i32, operation: i32) -> i32;
    }
    pub fn lock(file: &File) -> io::Result<()> {
        if unsafe { flock(file.as_raw_fd(), 2 | 4) } == 0 {
            Ok(())
        } else {
            Err(io::Error::last_os_error())
        }
    }
    pub fn unlock(file: &File) {
        unsafe {
            flock(file.as_raw_fd(), 8);
        }
    }
}

fn lock_manifests(paths: &[&Path]) -> Result<Vec<WriterLock>> {
    let mut sorted = BTreeMap::new();
    for path in paths {
        let path = crate::media::absolute(path)?;
        sorted.insert(path_key(&path), path);
    }
    sorted
        .values()
        .map(|path| WriterLock::acquire(path))
        .collect()
}

/// Validate without rewriting caller data, then atomically save that data.
pub fn write_manifest(raw: &Value, target: &Path, base: &Path, overwrite: bool) -> Result<Value> {
    let target = crate::media::absolute(target)?;
    let (encoded, duration) = prepare_manifest(raw, &target, base)?;
    let _locks = lock_manifests(&[&target])?;
    write_prepared(&encoded, &target, duration, overwrite)
}

fn write_locked(raw: &Value, target: &Path, base: &Path, overwrite: bool) -> Result<Value> {
    let (encoded, duration) = prepare_manifest(raw, target, base)?;
    write_prepared(&encoded, target, duration, overwrite)
}

fn prepare_manifest(raw: &Value, target: &Path, base: &Path) -> Result<(Vec<u8>, f64)> {
    ensure!(
        target
            .extension()
            .is_some_and(|ext| ext.eq_ignore_ascii_case("json")),
        "Project output must end in .json"
    );
    let validated = validate(raw, base)?;
    let target_key = path_key(target);
    let mut inputs = Vec::new();
    for collection in ["clips", "overlays", "audio_tracks"] {
        for item in validated[collection].as_array().unwrap() {
            inputs.push(item["path"].as_str().unwrap());
            if collection == "overlays" && item.get("mask").is_some_and(truthy) {
                inputs.push(item["mask"].as_str().unwrap());
            }
        }
    }
    if validated.get("music").is_some_and(truthy) {
        inputs.push(validated["music"]["path"].as_str().unwrap());
    }
    ensure!(
        !inputs
            .iter()
            .any(|path| path_key(Path::new(path)) == target_key),
        "Project output must not replace a media asset"
    );
    let mut encoded = serde_json::to_vec_pretty(raw)?;
    encoded.push(b'\n');
    Ok((encoded, duration(&validated)))
}

fn write_prepared(encoded: &[u8], target: &Path, duration: f64, overwrite: bool) -> Result<Value> {
    let backup = publish_json_bytes(encoded, target, overwrite)?;
    Ok(
        json!({"status":"saved","files":[target],"duration":duration,"manifest_sha256":digest(encoded),"backup":backup}),
    )
}

fn publish_json_bytes(encoded: &[u8], target: &Path, overwrite: bool) -> Result<Option<PathBuf>> {
    ensure!(
        overwrite || !target.exists(),
        "Output already exists: {}. Choose another name or use --overwrite.",
        target.display()
    );
    let parent = target
        .parent()
        .context("Manifest has no parent directory")?;
    fs::create_dir_all(parent)?;
    let filename = target.file_name().unwrap().to_string_lossy();
    let mut pending = tempfile::Builder::new()
        .prefix(&format!(".{filename}.pending-"))
        .tempfile_in(parent)?;
    pending.write_all(encoded)?;
    pending.flush()?;
    pending.as_file().sync_all()?;
    let backup = if target.exists() {
        let stem = target.file_stem().unwrap().to_string_lossy();
        let backup = parent.join(format!("{stem}.backup-{}.json", &token()[..12]));
        let mut destination = OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&backup)?;
        let mut source = File::open(target)?;
        std::io::copy(&mut source, &mut destination)?;
        destination.flush()?;
        destination.sync_all()?;
        Some(backup)
    } else {
        None
    };
    publish_tempfile(pending, target, overwrite).with_context(|| {
        format!(
            "Cannot publish {}. The existing project and any completed backup remain in place.",
            target.display()
        )
    })?;
    Ok(backup)
}

pub(crate) fn publish_tempfile(
    mut pending: tempfile::NamedTempFile,
    target: &Path,
    overwrite: bool,
) -> Result<()> {
    // On Windows a newly written file can be briefly opened without delete
    // sharing by an indexer or scanner. Retry the same atomic rename, preserving
    // both no-clobber semantics and the original target throughout the wait.
    for attempt in 0..=5 {
        let publication = if overwrite {
            pending.persist(target)
        } else {
            pending.persist_noclobber(target)
        };
        match publication {
            Ok(_) => return Ok(()),
            Err(error) => {
                let transient =
                    cfg!(windows) && matches!(error.error.raw_os_error(), Some(5 | 32 | 33));
                if transient && attempt < 5 {
                    pending = error.file;
                    std::thread::sleep(std::time::Duration::from_millis(20 << attempt));
                } else {
                    return Err(error.error.into());
                }
            }
        }
    }
    unreachable!()
}

fn relative_path(path: &Path, base: &Path) -> Option<PathBuf> {
    let path: Vec<_> = path.components().collect();
    let base: Vec<_> = base.components().collect();
    let same = |a: Component<'_>, b: Component<'_>| {
        path_key(Path::new(a.as_os_str())) == path_key(Path::new(b.as_os_str()))
    };
    if path
        .first()
        .zip(base.first())
        .is_none_or(|(&a, &b)| !same(a, b))
    {
        return None;
    }
    let common = path
        .iter()
        .zip(&base)
        .take_while(|(a, b)| same(**a, **b))
        .count();
    let mut result = PathBuf::new();
    for _ in common..base.len() {
        result.push("..");
    }
    for component in &path[common..] {
        result.push(component.as_os_str());
    }
    if result.as_os_str().is_empty() {
        result.push(".");
    }
    Some(result)
}

pub fn relative_media(project: &mut Value, folder: &Path) -> Result<()> {
    let folder = crate::media::absolute(folder)?;
    for collection in ["clips", "overlays", "audio_tracks"] {
        for item in project[collection]
            .as_array_mut()
            .context("Normalized collection must be an array")?
        {
            for key in if collection == "overlays" {
                &["path", "mask"][..]
            } else {
                &["path"][..]
            } {
                if let Some(path) = item
                    .get(*key)
                    .and_then(Value::as_str)
                    .filter(|path| !path.is_empty())
                {
                    if let Some(relative) = relative_path(Path::new(path), &folder) {
                        item[*key] = json!(relative.to_string_lossy().replace('\\', "/"));
                    }
                }
            }
        }
    }
    if project.get("music").is_some_and(truthy) {
        if let Some(path) = project["music"]["path"].as_str() {
            if let Some(relative) = relative_path(Path::new(path), &folder) {
                project["music"]["path"] = json!(relative.to_string_lossy().replace('\\', "/"));
            }
        }
    }
    Ok(())
}

fn resolve_target(project: &Value, raw: &Value) -> Result<(String, usize)> {
    let target = object(raw, "Target")?;
    ensure!(
        !super::unknown_fields(&target, &["collection", "index", "key"]),
        "Target needs a collection and one index or key"
    );
    let collection = target
        .get("collection")
        .and_then(Value::as_str)
        .filter(|value| COLLECTIONS.contains(value))
        .context("Unknown target collection")?;
    ensure!(
        target.contains_key("index") != target.contains_key("key"),
        "Choose exactly one target index or key"
    );
    let items = project[collection].as_array().unwrap();
    let index = if let Some(key) = target.get("key") {
        let name = key
            .as_str()
            .filter(|key| !key.trim().is_empty())
            .context("Target key must be a nonempty string")?;
        let matches: Vec<_> = items
            .iter()
            .enumerate()
            .filter(|(_, item)| item.get("key") == Some(key))
            .map(|(index, _)| index)
            .collect();
        ensure!(
            matches.len() == 1,
            "Target key must identify exactly one {collection} item: {name}"
        );
        matches[0]
    } else {
        let value = number(
            &target["index"],
            "target index",
            1.,
            items.len().max(1) as f64,
        )?;
        ensure!(
            value.fract() == 0. && value <= items.len() as f64,
            "Target index is outside {collection}"
        );
        value as usize - 1
    };
    Ok((collection.to_owned(), index))
}

fn change_timing(item: &mut Value, collection: &str, operation: &Value, fps: f64) -> Result<()> {
    let values = object(&operation["values"], "Timing values")?;
    let allowed: &[&str] = match collection {
        "clips" => &["start", "duration", "speed"],
        "texts" => &["start", "end"],
        "overlays" => &["start", "end", "source_start", "mask_start"],
        "annotations" => &["start", "end", "draw_duration", "fade_in", "fade_out"],
        "audio_tracks" => &["start", "duration", "source_start"],
        _ => unreachable!(),
    };
    ensure!(
        !values.is_empty() && !super::unknown_fields(&values, allowed),
        "Invalid timing fields for {collection}"
    );
    let mode = operation.get("motion").unwrap_or(&Value::Null);
    let mode = if mode.is_null() && operation.get("motion").is_none() {
        "preserve"
    } else {
        mode.as_str()
            .context("Timing motion must be preserve or stretch")?
    };
    ensure!(
        ["preserve", "stretch"].contains(&mode),
        "Timing motion must be preserve or stretch"
    );
    let old_length = if ["clips", "audio_tracks"].contains(&collection) {
        item["duration"].as_f64().unwrap()
    } else {
        item["end"].as_f64().unwrap() - item["start"].as_f64().unwrap()
    };
    for (key, value) in &values {
        item[key] = json!(number(value, key, 0., 864000.)?);
    }
    if collection == "clips" && values.contains_key("duration") {
        item["duration"] = json!(
            round_frames(number(&item["duration"], "clip duration", 0.1, 86400.)? * fps) as f64
                / fps
        );
    }
    if mode == "stretch" {
        ensure!(
            ["clips", "overlays"].contains(&collection),
            "Motion stretching applies to clips or overlays"
        );
        let length = if collection == "clips" {
            item["duration"].as_f64().unwrap()
        } else {
            item["end"].as_f64().unwrap() - item["start"].as_f64().unwrap()
        };
        let length = number(&json!(length), "new movement span", 0.01, 86400.)?;
        for point in item["keyframes"].as_array_mut().unwrap() {
            point["time"] = json!(point["time"].as_f64().unwrap() * (length / old_length));
        }
    }
    Ok(())
}

// A grouped plan can extend many clips from the same recording. Keep only
// the measured video duration, and only while the file identity is stable.
#[derive(Default)]
struct VideoLengths(BTreeMap<String, (Identity, f64)>);

impl VideoLengths {
    fn get(&mut self, path: &str) -> Result<f64> {
        let source = Path::new(path);
        let before = identity(source).ok();
        if let Some((cached, length)) = self.0.get(path)
            && before.as_ref() == Some(cached)
        {
            return Ok(*length);
        }
        let media = crate::media::probe(source)?;
        let video = crate::media::streams(&media)
            .iter()
            .find(|stream| {
                stream["codec_type"] == "video" && stream["disposition"]["attached_pic"] != 1
            })
            .context("The outgoing source needs a video track")?;
        let length = [&video["duration"], &media["format"]["duration"]]
            .into_iter()
            .filter_map(|value| value.as_f64().or_else(|| value.as_str()?.parse().ok()))
            .find(|length| length.is_finite() && *length > 0.)
            .context("Cannot establish the outgoing video source duration")?;
        if let Some(before) = before
            && identity(source).ok().as_ref() == Some(&before)
        {
            self.0.insert(path.to_owned(), (before, length));
        }
        Ok(length)
    }
}

fn roll_cut(
    project: &mut Value,
    index: usize,
    delta: &Value,
    fps: f64,
    lengths: &mut VideoLengths,
) -> Result<()> {
    let delta = delta
        .as_i64()
        .filter(|value| *value != 0 && value.unsigned_abs() <= 10_000_000)
        .context("Roll cut needs a nonzero integer delta_frames")?;
    let clips = project["clips"].as_array_mut().unwrap();
    ensure!(
        index + 1 < clips.len(),
        "Choose a clip followed by another clip"
    );
    let (left, right) = clips.split_at_mut(index + 1);
    let outgoing = &mut left[index];
    let incoming = &mut right[0];
    let (first, second) = (
        round_frames(outgoing["duration"].as_f64().unwrap() * fps) + delta,
        round_frames(incoming["duration"].as_f64().unwrap() * fps) - delta,
    );
    let minimum = round_frames(0.1 * fps).max(1);
    ensure!(
        first >= minimum && second >= minimum,
        "Roll cut must leave at least {minimum} frames in each clip"
    );

    let mut incoming_start = incoming["start"].as_f64().unwrap();
    let incoming_path = incoming["path"].as_str().unwrap();
    if !super::is_image(incoming_path) && incoming["freeze_at"].is_null() {
        incoming_start += delta as f64 / fps * incoming["speed"].as_f64().unwrap();
        ensure!(
            incoming_start >= -1e-8,
            "The incoming clip needs more source footage before its current start"
        );
    }

    let outgoing_path = outgoing["path"].as_str().unwrap();
    if delta > 0 && !super::is_image(outgoing_path) && outgoing["freeze_at"].is_null() {
        let length = lengths.get(outgoing_path)?;
        let end = outgoing["start"].as_f64().unwrap()
            + first as f64 / fps * outgoing["speed"].as_f64().unwrap();
        ensure!(
            end <= length + 1e-8,
            "The outgoing clip needs more source footage after its current end"
        );
    }

    for (clip, frames, shift, side) in [
        (outgoing, first, 0, "outgoing"),
        (incoming, second, delta, "incoming"),
    ] {
        if let Some(accents) = clip["effects"]
            .get_mut("accents")
            .and_then(Value::as_array_mut)
        {
            for accent in accents {
                let start = round_frames(accent["start"].as_f64().unwrap() * fps) - shift;
                let length = round_frames(accent["duration"].as_f64().unwrap() * fps);
                ensure!(
                    start >= 0 && start + length <= frames,
                    "This roll would trim a timed effect on the {side} clip"
                );
                accent["start"] = json!(start as f64 / fps);
            }
        }
        let length = frames as f64 / fps;
        let old_length = clip["duration"].as_f64().unwrap();
        for point in clip["keyframes"].as_array_mut().unwrap() {
            point["time"] = json!(point["time"].as_f64().unwrap() / old_length * length);
        }
        clip["duration"] = json!(length);
        if side == "incoming" {
            clip["start"] = json!(incoming_start.max(0.));
        }
    }
    Ok(())
}

fn set_effects(item: &mut Value, operation: &Value) -> Result<()> {
    let template = operation.get("template");
    let custom = operation.get("effects");
    let patch = match (template, custom) {
        (Some(template), None) => {
            let name = template
                .as_str()
                .context("Choose an effect template by name")?;
            crate::effects::effect_templates()
                .get(name)
                .with_context(|| format!("Unknown effect template: {name}"))?["effects"]
                .clone()
        }
        (None, Some(custom)) => custom.clone(),
        _ => bail!("Choose either an effect template or an effects object"),
    };
    let patch = object(&patch, "Effect settings")?;
    ensure!(!patch.is_empty(), "Specify at least one effect setting");
    let effects = item["effects"].as_object_mut().unwrap();
    effects.extend(patch);
    Ok(())
}

/// Apply grouped operations to a clone; only the complete candidate is validated.
pub fn edit_project(raw: &Value, plan: &Value, base: &Path) -> Result<(Value, Value)> {
    let plan_object = object(plan, "Edit plan")?;
    ensure!(
        !super::unknown_fields(
            &plan_object,
            &["version", "expected_sha256", "label", "operations"]
        ),
        "Edit plan contains unknown fields"
    );
    if let Some(version) = plan.get("version") {
        ensure!(
            version == &json!(1) || version == &json!(1.) || version == &json!(true),
            "Unsupported edit plan version"
        );
    }
    let label = plan
        .get("label")
        .map_or(Some("AI edit"), Value::as_str)
        .context("Edit label needs 1 to 200 characters")?;
    ensure!(
        !label.trim().is_empty() && label.chars().count() <= 200,
        "Edit label needs 1 to 200 characters"
    );
    let operations = plan["operations"]
        .as_array()
        .filter(|ops| (1..=64).contains(&ops.len()))
        .context("An edit plan needs 1 to 64 operations")?;
    let mut project = validate(raw, base)?;
    let fps = project["canvas"]["fps"].as_f64().unwrap();
    let mut targets = Vec::new();
    let mut lengths = VideoLengths::default();
    for (step, operation) in operations.iter().enumerate() {
        let op = object(operation, "Operation")?;
        let kind = operation["op"]
            .as_str()
            .with_context(|| format!("Operation {} has an unknown op", step + 1))?;
        let allowed: &[&str] = match kind {
            "set_transition" => &["op", "target", "value"],
            "apply_preset" => &["op", "target", "preset", "options"],
            "set_hold" => &["op", "target", "freeze_at", "duration"],
            "set_timing" => &["op", "target", "values", "motion"],
            "add_annotation" => &["op", "value"],
            "roll_cut" => &["op", "target", "delta_frames"],
            "set_effects" => &["op", "target", "template", "effects"],
            _ => bail!("Operation {} has an unknown op", step + 1),
        };
        ensure!(
            !super::unknown_fields(&op, allowed),
            "Operation {} has unknown fields",
            step + 1
        );
        if kind == "add_annotation" {
            ensure!(
                operation["value"].is_object(),
                "add_annotation needs a value object"
            );
            let items = project["annotations"].as_array_mut().unwrap();
            items.push(operation["value"].clone());
            targets.push((kind.to_owned(), "annotations".to_owned(), items.len() - 1));
            continue;
        }
        if kind == "set_effects" && operation["target"] == json!({"collection":"movie"}) {
            set_effects(&mut project, operation)?;
            targets.push((kind.to_owned(), "movie".to_owned(), 0));
            continue;
        }
        let (collection, index) = resolve_target(&project, &operation["target"])?;
        if kind == "roll_cut" {
            ensure!(
                collection == "clips",
                "Roll cut needs an outgoing clip target"
            );
            project = validate(&project, base).context("Before rolling this cut")?;
            roll_cut(
                &mut project,
                index,
                &operation["delta_frames"],
                fps,
                &mut lengths,
            )?;
            targets.push((kind.to_owned(), collection, index));
            continue;
        }
        let item = &mut project[&collection][index];
        match kind {
            "set_transition" => {
                let mut value = object(&operation["value"], "set_transition value")?;
                ensure!(
                    collection == "clips"
                        && !super::unknown_fields(&value, &["type", "duration", "ease"]),
                    "set_transition needs a clip and type/duration/ease value"
                );
                if let Some(kind) = value.get("type").and_then(Value::as_str) {
                    if [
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
                    ]
                    .contains(&kind)
                        && !value.contains_key("duration")
                        && item["transition"]["type"] != kind
                    {
                        value.insert("duration".to_owned(), json!(transition_default(kind, fps)));
                    }
                }
                item["transition"].as_object_mut().unwrap().extend(value);
            }
            "apply_preset" => {
                let preset = operation["preset"]
                    .as_str()
                    .context("Unknown motion preset")?;
                *item =
                    crate::recipes::apply_recipe(item, &collection, preset, &operation["options"])?;
            }
            "set_hold" => {
                ensure!(
                    collection == "clips" && op.contains_key("freeze_at"),
                    "set_hold needs a clip and freeze_at source time or null"
                );
                item["freeze_at"] = operation["freeze_at"].clone();
                if !item["freeze_at"].is_null() {
                    item["speed"] = json!(1);
                }
                if let Some(value) = op.get("duration") {
                    item["duration"] = value.clone();
                }
            }
            "set_timing" => change_timing(item, &collection, operation, fps)?,
            "set_effects" => {
                ensure!(
                    collection == "clips",
                    "Effects need a clip or the movie target"
                );
                set_effects(item, operation)?;
            }
            _ => unreachable!(),
        }
        targets.push((kind.to_owned(), collection, index));
    }
    let project = validate(&project, base)?;
    let accepted: Vec<_> = targets.into_iter().map(|(kind, collection, index)| {
        match (kind.as_str(), collection.as_str()) {
            (_, "movie") => json!({"op":kind,"target":{"collection":"movie"},"value":project["effects"]}),
            ("roll_cut", _) => json!({"op":kind,"target":{"collection":collection,"index":index+1},
                "value":project[&collection][index],"incoming":project[&collection][index+1]}),
            _ => json!({"op":kind,"target":{"collection":collection,"index":index+1},"value":project[&collection][index]}),
        }
    }).collect();
    Ok((project, json!(accepted)))
}

pub fn check_hash(expected: &Value, actual: &str) -> Result<()> {
    let expected = expected
        .as_str()
        .filter(|value| value.len() == 64 && value.bytes().all(|byte| byte.is_ascii_hexdigit()))
        .context("expected_sha256 must be the inspected source manifest's SHA-256")?
        .to_ascii_lowercase();
    ensure!(
        expected == actual,
        "Project changed since inspection. Expected {expected}, found {actual}. Inspect again before editing."
    );
    Ok(())
}

fn parse_manifest(bytes: &[u8]) -> Result<Value> {
    Ok(serde_json::from_slice(
        bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(bytes),
    )?)
}

pub fn apply_plan(
    source: &Path,
    plan: &Value,
    output: Option<&Path>,
    in_place: bool,
    overwrite: bool,
    dry_run: bool,
) -> Result<Value> {
    let source = crate::media::absolute(source)?;
    ensure!(
        output.is_none() || !in_place,
        "Choose an output file or --in-place"
    );
    let target = if in_place {
        source.clone()
    } else {
        crate::media::absolute(&output.map(Path::to_owned).unwrap_or_else(|| {
            PathBuf::from(format!(
                "{}-edited.json",
                source.file_stem().unwrap_or_default().to_string_lossy()
            ))
        }))?
    };
    ensure!(
        path_key(&target) != path_key(&source) || in_place,
        "Use --in-place explicitly to revise the source project"
    );
    ensure!(plan.is_object(), "Edit plan must be a JSON object");
    let _locks = if dry_run {
        Vec::new()
    } else {
        lock_manifests(&[&source, &target])?
    };
    let original = fs::read(&source)?;
    let before_hash = digest(&original);
    check_hash(&plan["expected_sha256"], &before_hash)?;
    let raw = parse_manifest(&original)?;
    let (mut project, mut accepted) = edit_project(&raw, plan, source.parent().unwrap())?;
    let before = inspect(&raw, source.parent().unwrap(), None)?;
    let after = inspect(&project, source.parent().unwrap(), None)?;
    for operation in accepted.as_array_mut().unwrap() {
        let collection = operation["target"]["collection"]
            .as_str()
            .unwrap()
            .to_owned();
        if collection == "movie" {
            continue;
        }
        let index = operation["target"]["index"].as_u64().unwrap() as usize - 1;
        for (name, timeline) in [("before_span", &before), ("after_span", &after)] {
            operation[name]=timeline[&collection].as_array().unwrap().get(index).map_or(Value::Null,|item|json!({"start":item["start"],"end":item["end"],"start_frame":item["start_frame"],"end_frame":item["end_frame"]}));
        }
    }
    relative_media(&mut project, target.parent().unwrap())?;
    project["_revision"] = json!({"id":token(),"label":plan.get("label").unwrap_or(&json!("AI edit")),"before_sha256":before_hash,"operations":accepted.as_array().unwrap().len()});
    let mut result = if dry_run {
        json!({"status":"planned","files":[target],"project":project})
    } else {
        check_hash(&json!(before_hash), &digest(&fs::read(&source)?))?;
        write_locked(
            &project,
            &target,
            target.parent().unwrap(),
            overwrite || in_place,
        )?
    };
    result.as_object_mut().unwrap().extend(json!({"accepted":accepted,"before_duration":before["duration"],"duration":after["duration"],"before_frames":before["frames"],"frames":after["frames"],"before_sha256":before_hash,"revision":project["_revision"]}).as_object().unwrap().clone());
    Ok(result)
}

pub fn restore_project(
    source: &Path,
    backup: &Path,
    expected_sha256: &str,
    dry_run: bool,
) -> Result<Value> {
    let source = crate::media::absolute(source)?;
    let backup = crate::media::absolute(backup)?;
    ensure!(
        path_key(&source) != path_key(&backup),
        "Choose a different backup file"
    );
    let _locks = if dry_run {
        Vec::new()
    } else {
        lock_manifests(&[&source, &backup])?
    };
    let current_hash = digest(&fs::read(&source)?);
    check_hash(&json!(expected_sha256), &current_hash)?;
    let mut project = validate(
        &parse_manifest(&fs::read(&backup)?)?,
        backup.parent().unwrap(),
    )?;
    relative_media(&mut project, source.parent().unwrap())?;
    project["_revision"] = json!({"id":token(),"label":format!("Restore {}",backup.file_name().unwrap().to_string_lossy()),"before_sha256":current_hash,"operations":1});
    if dry_run {
        return Ok(json!({"status":"planned","files":[source],"project":project}));
    }
    check_hash(&json!(current_hash), &digest(&fs::read(&source)?))?;
    write_locked(&project, &source, source.parent().unwrap(), true)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> (tempfile::TempDir, Value) {
        let folder = tempfile::tempdir().unwrap();
        fs::write(folder.path().join("movie.mp4"), b"metadata fixture").unwrap();
        let raw = json!({"version":1,"canvas":{"width":160,"height":90,"fps":30},"clips":[{"key":"one","path":"movie.mp4","duration":2,"transition":{"type":"fade","duration":0.2}},{"key":"two","path":"movie.mp4","duration":2}],"texts":[{"key":"title","text":"Test","start":0,"end":3.8}]});
        (folder, raw)
    }

    #[test]
    fn grouped_edits_validate_only_the_complete_candidate() {
        let (folder, mut raw) = fixture();
        raw["texts"][0]["end"] = json!(1.0);
        let plan = json!({"operations":[{"op":"set_timing","target":{"collection":"texts","key":"title"},"values":{"start":2.0}},{"op":"set_timing","target":{"collection":"texts","index":1},"values":{"end":3.0}},{"op":"set_hold","target":{"collection":"clips","index":2},"freeze_at":0.6}]});
        let (result, accepted) = edit_project(&raw, &plan, folder.path()).unwrap();
        assert_eq!(result["texts"][0]["start"], 2.0);
        assert_eq!(result["clips"][1]["freeze_at"], 0.6);
        assert_eq!(accepted[0]["value"], accepted[1]["value"]);
        assert_eq!(raw["texts"][0]["start"], 0);
        let broken = json!({"operations":[{"op":"set_timing","target":{"collection":"texts","index":1},"values":{"end":0}}]});
        assert!(edit_project(&raw, &broken, folder.path()).is_err());
    }

    #[test]
    fn roll_cut_preserves_frame_count_source_out_and_movie_effect_time() {
        let (folder, mut raw) = fixture();
        raw["clips"][1]["start"] = json!(0.6);
        raw["clips"][1]["speed"] = json!(1.5);
        raw["clips"][1]["effects"] = json!({"accents":[{"type":"film-burn","start":0.4}]});
        let plan = json!({"operations":[
            {"op":"roll_cut","target":{"collection":"clips","key":"one"},"delta_frames":-3}
        ]});
        let (result, accepted) = edit_project(&raw, &plan, folder.path()).unwrap();
        let incoming = &result["clips"][1];
        assert!((duration(&result) - 3.8).abs() < 1e-8);
        assert_eq!(result["clips"][0]["transition"]["duration"], 0.2);
        assert_eq!(result["clips"][0]["duration"], 1.9);
        assert_eq!(incoming["duration"], 2.1);
        assert!((incoming["start"].as_f64().unwrap() - 0.45).abs() < 1e-8);
        assert_eq!(incoming["effects"]["accents"][0]["start"], 0.5);
        assert_eq!(accepted[0]["incoming"], *incoming);
        raw["clips"][1]["start"] = json!(0);
        let error = edit_project(&raw, &plan, folder.path()).unwrap_err();
        assert!(
            error
                .to_string()
                .contains("incoming clip needs more source footage")
        );
    }

    #[test]
    fn effect_recipe_publishes_one_revision_and_keeps_unpatched_settings() {
        let (folder, mut raw) = fixture();
        raw["effects"] = json!({"saturation":0.85});
        raw["clips"][1]["effects"] = json!({"brightness":0.01});
        let source = folder.path().join("project.json");
        let bytes = serde_json::to_vec(&raw).unwrap();
        fs::write(&source, &bytes).unwrap();
        let plan = json!({"expected_sha256":digest(&bytes),"operations":[
            {"op":"set_effects","target":{"collection":"clips","index":2},"template":"chromatic-hit"},
            {"op":"set_effects","target":{"collection":"movie"},"effects":{"grain":4}}
        ]});
        let result = apply_plan(&source, &plan, None, true, false, false).unwrap();
        assert_eq!(result["accepted"][1]["value"]["saturation"], 0.85);
        let revised = parse_manifest(&fs::read(&source).unwrap()).unwrap();
        assert_eq!(revised["effects"]["grain"], 4.0);
        assert_eq!(revised["clips"][1]["effects"]["brightness"], 0.01);
        assert_eq!(
            revised["clips"][1]["effects"]["accents"][0]["type"],
            "rgb-pulse"
        );
        assert_eq!(result["revision"]["operations"], 2);
        assert_eq!(fs::read(result["backup"].as_str().unwrap()).unwrap(), bytes);
        let unsafe_effect = json!({"operations":[
            {"op":"set_effects","target":{"collection":"movie"},"effects":{"filter":"unrecognized"}}
        ]});
        assert!(edit_project(&raw, &unsafe_effect, folder.path()).is_err());
    }

    #[test]
    fn writing_preserves_raw_recipe_and_returns_actual_digest() {
        let (folder, raw) = fixture();
        let target = folder.path().join("project.json");
        let result = write_manifest(&raw, &target, folder.path(), false).unwrap();
        let encoded = fs::read(&target).unwrap();
        assert_eq!(serde_json::from_slice::<Value>(&encoded).unwrap(), raw);
        assert_eq!(result["manifest_sha256"], digest(&encoded));
        assert!(result["backup"].is_null());
        assert!(write_manifest(&raw, &target, folder.path(), false).is_err());
        assert_eq!(fs::read(&target).unwrap(), encoded);
    }

    #[test]
    fn overwrite_retains_exact_prior_bytes_in_a_new_backup() {
        let (folder, raw) = fixture();
        let target = folder.path().join("project.json");
        let original = b"\xef\xbb\xbf{\r\n  \"private\": \"retained exactly\"\r\n}\r\n";
        fs::write(&target, original).unwrap();
        let result = write_manifest(&raw, &target, folder.path(), true).unwrap();
        assert_eq!(
            fs::read(result["backup"].as_str().unwrap()).unwrap(),
            original
        );
        assert_eq!(
            serde_json::from_slice::<Value>(&fs::read(&target).unwrap()).unwrap(),
            raw
        );
    }

    #[cfg(windows)]
    #[test]
    fn atomic_publication_retries_a_brief_windows_delete_sharing_conflict() {
        use std::os::windows::fs::OpenOptionsExt;
        let (folder, raw) = fixture();
        let target = folder.path().join("project.json");
        let original = b"original bytes retained during a scanner read";
        fs::write(&target, original).unwrap();
        let blocker = OpenOptions::new()
            .read(true)
            .share_mode(1)
            .open(&target)
            .unwrap();
        let release = std::thread::spawn(move || {
            std::thread::sleep(std::time::Duration::from_millis(80));
            drop(blocker);
        });
        let result = write_manifest(&raw, &target, folder.path(), true);
        release.join().unwrap();
        let result = result.unwrap();
        assert_eq!(
            fs::read(result["backup"].as_str().unwrap()).unwrap(),
            original
        );
        assert_eq!(
            serde_json::from_slice::<Value>(&fs::read(&target).unwrap()).unwrap(),
            raw
        );
    }

    #[test]
    fn revisions_guard_original_bom_bytes_and_dry_run_has_no_writes() {
        let (folder, raw) = fixture();
        let source = folder.path().join("project.json");
        let mut original = b"\xef\xbb\xbf".to_vec();
        original.extend(serde_json::to_vec_pretty(&raw).unwrap());
        fs::write(&source, &original).unwrap();
        let target = folder.path().join("nested/output.json");
        let plan = json!({"expected_sha256":digest(&original),"operations":[{"op":"set_hold","target":{"collection":"clips","index":2},"freeze_at":0.6}]});
        let planned = apply_plan(&source, &plan, Some(&target), false, false, true).unwrap();
        assert_eq!(planned["status"], "planned");
        assert!(!target.parent().unwrap().exists());
        assert_eq!(planned["project"]["clips"][0]["path"], "../movie.mp4");
        assert_eq!(planned["before_frames"], 114);
        assert_eq!(planned["accepted"][0]["after_span"]["start_frame"], 54);
        let result = apply_plan(&source, &plan, Some(&target), false, false, false).unwrap();
        assert_eq!(result["status"], "saved");
        assert_eq!(fs::read(&source).unwrap(), original);
        assert!(apply_plan(&source, &plan, Some(&target), false, false, false).is_err());
        let stale = json!({"expected_sha256":"0".repeat(64),"operations":plan["operations"]});
        assert!(apply_plan(&source, &stale, None, true, false, false).is_err());
        assert_eq!(fs::read(&source).unwrap(), original);
    }

    #[test]
    fn restore_keeps_a_backup_of_the_replaced_revision() {
        let (folder, raw) = fixture();
        let source = folder.path().join("project.json");
        write_manifest(&raw, &source, folder.path(), false).unwrap();
        let original = fs::read(&source).unwrap();
        let plan = json!({"expected_sha256":digest(&original),"operations":[{"op":"set_hold","target":{"collection":"clips","index":2},"freeze_at":0.6}]});
        let result = apply_plan(&source, &plan, None, true, false, false).unwrap();
        assert_eq!(
            fs::read(result["backup"].as_str().unwrap()).unwrap(),
            original
        );
        let edited = fs::read(&source).unwrap();
        let restored = restore_project(
            &source,
            Path::new(result["backup"].as_str().unwrap()),
            &digest(&edited),
            false,
        )
        .unwrap();
        assert_eq!(
            fs::read(restored["backup"].as_str().unwrap()).unwrap(),
            edited
        );
        let current: Value = serde_json::from_slice(&fs::read(&source).unwrap()).unwrap();
        assert!(current["clips"][1]["freeze_at"].is_null());
        assert_eq!(current["_revision"]["before_sha256"], digest(&edited));
    }

    #[test]
    fn manifest_outputs_cannot_replace_any_media_input() {
        let (folder, mut raw) = fixture();
        let asset = folder.path().join("mask.json");
        fs::write(&asset, b"retained input").unwrap();
        raw["overlays"] = json!([{"path":"movie.mp4","mask":"mask.json","start":0,"end":1}]);
        assert!(write_manifest(&raw, &asset, folder.path(), true).is_err());
        assert_eq!(fs::read(&asset).unwrap(), b"retained input");
    }

    #[test]
    fn invalid_manifest_does_not_create_publication_files() {
        let folder = tempfile::tempdir().unwrap();
        let target = folder.path().join("absent/project.json");
        assert!(write_manifest(&json!({"clips":[]}), &target, folder.path(), false).is_err());
        assert!(!target.parent().unwrap().exists());
    }

    #[test]
    fn persistent_writer_lock_refuses_a_second_handle_and_releases() {
        let folder = tempfile::tempdir().unwrap();
        let target = folder.path().join("project.json");
        let lock = WriterLock::acquire(&target).unwrap();
        assert!(WriterLock::acquire(&target).is_err());
        drop(lock);
        assert!(WriterLock::acquire(&target).is_ok());
        assert!(folder.path().join(".project.json.vt-lock").exists());
    }

    #[cfg(windows)]
    #[test]
    fn windows_lock_interoperates_with_the_existing_python_byte_lock_when_requested() {
        use std::io::{BufRead, BufReader};
        use std::process::Stdio;
        let Some(python) = std::env::var_os("VT_TEST_PYTHON") else {
            return;
        };
        let folder = tempfile::tempdir().unwrap();
        let target = folder.path().join("project.json");
        let sidecar = folder.path().join(".project.json.vt-lock");
        let lock = WriterLock::acquire(&target).unwrap();
        let script = "import sys,msvcrt\nf=open(sys.argv[1],'a+b');f.seek(0)\ntry:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)\nexcept OSError:sys.exit(41)\n";
        let status = crate::media::command(&python)
            .args(["-c", script])
            .arg(&sidecar)
            .status()
            .unwrap();
        assert_eq!(status.code(), Some(41));
        drop(lock);
        let status = crate::media::command(&python)
            .args(["-c", script])
            .arg(&sidecar)
            .status()
            .unwrap();
        assert!(status.success());
        let script = "import sys,msvcrt\nf=open(sys.argv[1],'a+b');f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)\nprint('locked',flush=True)\nsys.stdin.readline()\n";
        let mut child = crate::media::command(&python)
            .args(["-c", script])
            .arg(&sidecar)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let mut ready = String::new();
        BufReader::new(child.stdout.take().unwrap())
            .read_line(&mut ready)
            .unwrap();
        assert_eq!(ready.trim(), "locked");
        assert!(WriterLock::acquire(&target).is_err());
        child.stdin.take().unwrap().write_all(b"release\n").unwrap();
        assert!(child.wait().unwrap().success());
        assert!(WriterLock::acquire(&target).is_ok());
    }
}
