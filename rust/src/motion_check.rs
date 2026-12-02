//! Frame-indexed landmark checks for authored animation and contact tracks.

use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use std::collections::{BTreeMap, HashMap};
use std::io::Write;
use std::path::Path;

use crate::project::{round_seconds, truthy};

struct Sample {
    point: Vec<f64>,
    opacity: f64,
    explicit_opacity: bool,
}

type Tracks = HashMap<String, BTreeMap<u64, Sample>>;

fn amount(raw: &Value, label: &str, minimum: f64) -> Result<f64> {
    let value = raw
        .as_f64()
        .filter(|value| value.is_finite() && *value >= minimum);
    value.with_context(|| format!("Invalid {label}: {raw}"))
}

fn frame_number(raw: &Value) -> Result<u64> {
    raw.as_u64()
        .filter(|frame| *frame > 0)
        .context("Motion samples use one-based integer frames")
}

fn read_tracks(raw: &Value) -> Result<Tracks> {
    let raw = raw
        .as_object()
        .filter(|tracks| !tracks.is_empty())
        .context("Provide named motion tracks")?;
    let mut tracks = Tracks::new();
    for (name, raw_track) in raw {
        let track = raw_track
            .as_array()
            .filter(|track| !track.is_empty())
            .with_context(|| format!("Track {name:?} has no samples"))?;
        let mut clock = BTreeMap::new();
        for item in track {
            ensure!(item.is_object(), "Motion samples must be objects");
            let frame = frame_number(&item["frame"])?;
            let raw_point = item["point"]
                .as_array()
                .context("Each motion sample needs two or three coordinates")?;
            ensure!(
                !clock.contains_key(&frame) && [2, 3].contains(&raw_point.len()),
                "Invalid or repeated sample for {name:?} at frame {frame}"
            );
            let point = raw_point
                .iter()
                .map(|value| amount(value, "coordinate", f64::NEG_INFINITY))
                .collect::<Result<Vec<_>>>()?;
            let opacity = amount(item.get("opacity").unwrap_or(&json!(1.)), "opacity", 0.)?;
            ensure!(opacity <= 1., "Motion sample opacity cannot exceed one");
            clock.insert(
                frame,
                Sample {
                    point,
                    opacity,
                    explicit_opacity: item.get("opacity").is_some(),
                },
            );
        }
        tracks.insert(name.clone(), clock);
    }
    Ok(tracks)
}

fn samples<'a>(tracks: &'a Tracks, name: &str, first: u64, last: u64) -> Result<Vec<&'a Sample>> {
    let track = tracks
        .get(name)
        .with_context(|| format!("Unknown motion track {name:?}"))?;
    (first..=last)
        .map(|frame| {
            track
                .get(&frame)
                .with_context(|| format!("Track {name:?} is missing frame {frame}"))
        })
        .collect()
}

fn distance(a: &[f64], b: &[f64]) -> Result<f64> {
    ensure!(
        a.len() == b.len(),
        "Motion samples must have the same number of coordinates"
    );
    let result = a
        .iter()
        .zip(b)
        .fold(0_f64, |distance, (a, b)| distance.hypot(a - b));
    ensure!(
        result.is_finite(),
        "Motion displacement exceeds the finite numeric range"
    );
    Ok(result)
}

/// Evaluate raw measured samples; missing frames and malformed values are errors.
/// A valid check can report violations without being an evaluation error.
pub fn check_scene(plan: &Value) -> Result<Value> {
    ensure!(plan.is_object(), "Motion plan must be a JSON object");
    let tracks = read_tracks(&plan["tracks"])?;
    let checks = plan["checks"]
        .as_array()
        .filter(|checks| !checks.is_empty())
        .context("Provide at least one motion check")?;
    let mut results = Vec::new();
    for check in checks {
        ensure!(check.is_object(), "Each motion check must be an object");
        let kind = check["kind"]
            .as_str()
            .context("Motion check needs a kind")?;
        let first = frame_number(&check["first"])?;
        let last = frame_number(&check["last"])?;
        ensure!(
            last >= first && last - first < 20000,
            "Use an ordered range of at most 20,000 frames"
        );
        let name = check["track"]
            .as_str()
            .context("Motion check needs a track name")?;
        let points = samples(&tracks, name, first, last)?;
        let limit = amount(&check["limit"], "tolerance", 0.)?;
        let mut observed = Vec::with_capacity(points.len());
        let mut metric = match kind {
            "contact" => "separation",
            "step" => "displacement per frame",
            "fall" => "upward displacement per frame",
            "fade" => "opacity increase per frame",
            "opacity-step" => "opacity change per frame",
            "min-opacity" => "minimum opacity",
            _ => bail!("Unknown motion check {kind:?}"),
        };
        match kind {
            "contact" => {
                let reference = check["reference"]
                    .as_str()
                    .context("Contact check needs a reference track")?;
                let target = samples(&tracks, reference, first, last)?;
                for (a, b) in points.iter().zip(target) {
                    observed.push(distance(&a.point, &b.point)?);
                }
            }
            "step" => {
                observed.push(0.);
                for pair in points.windows(2) {
                    observed.push(distance(&pair[0].point, &pair[1].point)?);
                }
            }
            "fall" | "fade" => {
                observed.push(0.);
                for pair in points.windows(2) {
                    observed.push(if kind == "fall" {
                        (pair[0].point[1] - pair[1].point[1]).max(0.)
                    } else {
                        (pair[1].opacity - pair[0].opacity).max(0.)
                    });
                }
            }
            "opacity-step" => {
                observed.push(0.);
                for pair in points.windows(2) {
                    observed.push((pair[0].opacity - pair[1].opacity).abs());
                }
            }
            "min-opacity" => {
                ensure!(limit <= 1., "Minimum opacity cannot exceed one");
                ensure!(
                    points.iter().all(|sample| sample.explicit_opacity),
                    "Minimum opacity checks need explicit measured opacity samples"
                );
                observed.extend(points.iter().map(|sample| sample.opacity));
            }
            _ => unreachable!(),
        }
        let closest = kind == "min-opacity"
            || (kind == "contact" && !check.get("every_frame").is_some_and(truthy));
        let mut selected = 0;
        for index in 1..observed.len() {
            if if closest {
                observed[index] < observed[selected]
            } else {
                observed[index] > observed[selected]
            } {
                selected = index;
            }
        }
        let value = observed[selected];
        let frame = first + selected as u64;
        let mut failures = Vec::new();
        if kind == "min-opacity" {
            for (index, &value) in observed.iter().enumerate() {
                if value < limit {
                    failures.push(json!({"frame":first+index as u64,"value":round_seconds(value)}));
                }
            }
        } else if closest {
            metric = "closest separation";
            if value > limit {
                failures.push(json!({"frame":frame,"value":round_seconds(value)}));
            }
        } else {
            for (index, &value) in observed.iter().enumerate() {
                if value > limit {
                    failures.push(json!({"frame":first+index as u64,"value":round_seconds(value)}));
                }
            }
        }
        if kind == "fade" {
            if let Some(raw) = check.get("end_opacity") {
                let ending = amount(raw, "end opacity", 0.)?;
                ensure!(ending <= 1., "Ending opacity cannot exceed one");
                if points.last().unwrap().opacity > ending {
                    failures.push(json!({"frame":last,"value":round_seconds(points.last().unwrap().opacity),"reason":"opacity at end"}));
                }
            }
        }
        if kind == "fall" {
            if let Some(raw) = check.get("minimum_drop") {
                let minimum = amount(raw, "minimum drop", 0.)?;
                let actual = points.last().unwrap().point[1] - points.first().unwrap().point[1];
                if actual < minimum {
                    failures.push(json!({"frame":last,"value":round_seconds(actual),"reason":"insufficient descent"}));
                }
            }
        }
        results.push(json!({"label":check.get("label").cloned().unwrap_or_else(||json!(name)),"kind":kind,"metric":metric,"first":first,"last":last,"value":round_seconds(value),"frame":frame,"limit":check["limit"],"violations":failures}));
    }
    Ok(
        json!({"status":if results.iter().any(|row|!row["violations"].as_array().unwrap().is_empty()){"violations"}else{"passed"},"checks":results}),
    )
}

/// Read a BOM-compatible plan and optionally publish a report without clobbering.
/// Callers return exit code one for a valid report whose status is violations.
pub fn motion_check(plan_path: &Path, output: Option<&Path>) -> Result<Value> {
    let plan_path = crate::media::absolute(plan_path)?;
    let bytes = std::fs::read(&plan_path)?;
    let plan: Value =
        serde_json::from_slice(bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(&bytes))?;
    let mut report = check_scene(&plan)?;
    if let Some(output) = output {
        let target = crate::media::absolute(output)?;
        let parent = target
            .parent()
            .context("Motion report needs a parent folder")?;
        std::fs::create_dir_all(parent)?;
        let mut encoded = serde_json::to_vec_pretty(&report)?;
        encoded.push(b'\n');
        let mut pending = tempfile::Builder::new()
            .prefix(".motion-check-pending-")
            .tempfile_in(parent)?;
        pending.write_all(&encoded)?;
        pending.flush()?;
        pending.as_file().sync_all()?;
        crate::project::plans::publish_tempfile(pending, &target, false).with_context(|| {
            format!(
                "Cannot publish motion report without replacing {}",
                target.display()
            )
        })?;
        report["files"] = json!([target]);
    }
    Ok(report)
}

/// Hold a detached clump at its first ground contact, preserving time since impact.
pub fn gravity_drop(
    origin: [f64; 2],
    velocity: [f64; 2],
    gravity: f64,
    ground: f64,
    age: f64,
) -> Result<([f64; 2], f64)> {
    let [x, y] = origin;
    let [vx, vy] = velocity;
    ensure!(
        gravity > 0. && age >= 0.,
        "A drop needs positive gravity and a nonnegative age"
    );
    if y >= ground {
        return Ok(([x, ground], age));
    }
    let impact = ((-vy + (vy * vy + 2. * gravity * (ground - y)).max(0.).sqrt()) / gravity).max(0.);
    let airborne = age.min(impact);
    Ok((
        [
            x + vx * airborne,
            y + vy * airborne + gravity * airborne.powi(2) / 2.,
        ],
        (age - impact).max(0.),
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn plan() -> Value {
        json!({"tracks":{"clump":[{"frame":1,"point":[0,0],"opacity":1.0},{"frame":2,"point":[0,1],"opacity":0.6},{"frame":3,"point":[0,2],"opacity":0.2}],"ground":[{"frame":1,"point":[0,2]},{"frame":2,"point":[0,2]},{"frame":3,"point":[0,2]}]},"checks":[{"kind":"contact","track":"clump","reference":"ground","first":1,"last":3,"limit":0.01},{"kind":"fall","track":"clump","first":1,"last":3,"limit":0,"minimum_drop":2},{"kind":"fade","track":"clump","first":1,"last":3,"limit":0,"end_opacity":0.2}]})
    }

    #[test]
    fn contact_uses_closest_sample_and_checks_the_final_fade_and_descent() {
        let report = check_scene(&plan()).unwrap();
        assert_eq!(report["status"], "passed");
        assert_eq!(report["checks"][0]["frame"], 3);
        assert_eq!(report["checks"][0]["metric"], "closest separation");
        let mut raw = plan();
        raw["checks"][0]["every_frame"] = json!(true);
        raw["checks"][1]["minimum_drop"] = json!(3);
        raw["checks"][2]["end_opacity"] = json!(0.1);
        let report = check_scene(&raw).unwrap();
        assert_eq!(report["status"], "violations");
        assert_eq!(
            report["checks"][0]["violations"].as_array().unwrap().len(),
            2
        );
        assert_eq!(
            report["checks"][1]["violations"][0]["reason"],
            "insufficient descent"
        );
        assert_eq!(
            report["checks"][2]["violations"][0]["reason"],
            "opacity at end"
        );
    }

    #[test]
    fn missing_frames_fake_opacity_and_noninteger_frames_are_errors() {
        let mut raw = plan();
        raw["tracks"]["clump"][1]["frame"] = json!(1);
        assert!(check_scene(&raw).is_err());
        let mut raw = plan();
        raw["tracks"]["clump"][1]["frame"] = json!(2.0);
        assert!(check_scene(&raw).is_err());
        let mut raw = plan();
        raw["tracks"]["clump"][1]["point"][0] = json!("0");
        assert!(check_scene(&raw).is_err());
        let mut raw = plan();
        raw["checks"] =
            json!([{"kind":"min-opacity","track":"ground","first":1,"last":3,"limit":0.9}]);
        assert!(check_scene(&raw).is_err());
        let mut raw = plan();
        raw["checks"][0]["last"] = json!(4);
        assert!(check_scene(&raw).is_err());
    }

    #[test]
    fn output_is_no_clobber_and_does_not_change_the_source() {
        let folder = tempfile::tempdir().unwrap();
        let source = folder.path().join("plan.json");
        let output = folder.path().join("report.json");
        let mut original = b"\xef\xbb\xbf".to_vec();
        original.extend(serde_json::to_vec(&plan()).unwrap());
        std::fs::write(&source, &original).unwrap();
        let report = motion_check(&source, Some(&output)).unwrap();
        assert_eq!(report["status"], "passed");
        let stored = std::fs::read(&output).unwrap();
        assert!(
            serde_json::from_slice::<Value>(&stored)
                .unwrap()
                .get("files")
                .is_none()
        );
        assert!(motion_check(&source, Some(&output)).is_err());
        assert!(motion_check(&source, Some(&source)).is_err());
        assert_eq!(std::fs::read(&output).unwrap(), stored);
        assert_eq!(std::fs::read(&source).unwrap(), original);
    }

    #[test]
    fn gravity_holds_first_contact_without_sliding_along_the_ground() {
        let (point, age) = gravity_drop([0., 0.], [1., 0.], 2., 4., 5.).unwrap();
        assert_eq!(point, [2., 4.]);
        assert_eq!(age, 3.);
        assert!(gravity_drop([0., 0.], [1., 0.], 0., 4., 1.).is_err());
    }

    #[test]
    fn python_motion_oracle_when_requested() {
        let Some(path) = std::env::var_os("VT_MOTION_ORACLE") else {
            return;
        };
        let rows: Value = serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap();
        for (index, row) in rows.as_array().unwrap().iter().enumerate() {
            let result = check_scene(&row["plan"]);
            if row.get("error").is_some() {
                assert!(result.is_err(), "oracle row {index}");
            } else {
                assert_eq!(
                    result.unwrap_or_else(|error| panic!("oracle row {index}: {error:#}")),
                    row["report"],
                    "oracle row {index}"
                );
            }
        }
    }
}
