//! Opt-in cancellation check using a synthetic source and a private work root.
use serde_json::json;
use std::collections::HashSet;
use std::fs;
use std::path::PathBuf;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread;
use std::time::{Duration, Instant};
use vt_core::{audio_edits, media};

#[test]
#[ignore = "set VT_AUDIO_EDITS_TEST_SOURCE and an owned VT_WORK_DIR"]
fn cancels_an_active_audio_render_without_publishing() {
    let source = PathBuf::from(
        std::env::var_os("VT_AUDIO_EDITS_TEST_SOURCE").expect("synthetic test source"),
    );
    let work_root = PathBuf::from(std::env::var_os("VT_WORK_DIR").expect("owned work root"));
    fs::create_dir_all(&work_root).unwrap();
    let prior: HashSet<_> = fs::read_dir(&work_root)
        .unwrap()
        .map(|item| item.unwrap().path())
        .collect();
    let directory = tempfile::Builder::new()
        .prefix("cancel-assert-")
        .tempdir_in(&work_root)
        .unwrap();
    let output = directory.path().join("cancelled.opus");
    let cancelled = Arc::new(AtomicBool::new(false));
    let signal = Arc::clone(&cancelled);
    let watcher = thread::spawn(move || {
        let deadline = Instant::now() + Duration::from_secs(10);
        while Instant::now() < deadline {
            for entry in fs::read_dir(&work_root).unwrap() {
                let path = entry.unwrap().path();
                if prior.contains(&path) || !path.is_dir() {
                    continue;
                }
                let staged = path.join("cancelled.opus");
                if staged.metadata().is_ok_and(|value| value.len() > 0) {
                    signal.store(true, Ordering::Relaxed);
                    return true;
                }
            }
            thread::sleep(Duration::from_millis(5));
        }
        signal.store(true, Ordering::Relaxed);
        false
    });
    let plan = json!({"segments":[{"path":source,"start":0,"duration":0.2}],"duration":5000});
    let result =
        audio_edits::audio_cuts(&plan, source.parent().unwrap(), &output, false, &cancelled);
    assert!(
        watcher.join().unwrap(),
        "The test must cancel after staged output begins"
    );
    assert!(result.unwrap_err().is::<media::Cancelled>());
    assert!(!output.exists(), "Cancelled audio must not be published");
}
