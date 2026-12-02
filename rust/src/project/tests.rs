use super::*;

fn fixture() -> (tempfile::TempDir, Value) {
    let folder = tempfile::tempdir().unwrap();
    std::fs::write(folder.path().join("movie.mp4"), b"metadata test fixture").unwrap();
    std::fs::write(folder.path().join("image.png"), b"metadata test fixture").unwrap();
    let raw = json!({"version":1,"canvas":{"width":160,"height":90,"fps":30},"clips":[{"path":"movie.mp4","duration":2.0,"transition":{"type":"fade","duration":0.2}},{"path":"movie.mp4","duration":2.0,"freeze_at":0.6}],"texts":[{"key":"label","text":"Readable text","start":0.0,"end":3.8}]});
    (folder, raw)
}

#[test]
fn normalization_preserves_recipe_fields_and_uses_manifest_base() {
    let (folder, mut raw) = fixture();
    raw["custom_metadata"] = json!({"review":"preserve this"});
    raw["clips"][0]["key"] = json!("opening");
    raw["clips"][0]["custom"] = json!([1, 2, 3]);
    let normalized = validate(&raw, folder.path()).unwrap();
    assert_eq!(normalized["custom_metadata"], raw["custom_metadata"]);
    assert_eq!(normalized["clips"][0]["custom"], raw["clips"][0]["custom"]);
    assert_eq!(normalized["clips"][0]["key"], "opening");
    assert!(Path::new(normalized["clips"][0]["path"].as_str().unwrap()).is_absolute());
    assert_eq!(raw["clips"][0]["path"], "movie.mp4");
}

#[test]
fn timeline_has_one_outgoing_overlap_and_half_open_active_spans() {
    let (folder, raw) = fixture();
    let timeline = inspect(&raw, folder.path(), Some(1.9)).unwrap();
    assert_eq!(timeline["frames"], 114);
    assert_eq!(timeline["transitions"][0]["start_frame"], 54);
    assert_eq!(timeline["transitions"][0]["end_frame"], 60);
    assert_eq!(timeline["at"]["clips"], json!([1, 2]));
    assert_eq!(
        timeline["clips"][1]["source"],
        json!({"start":0.6,"end":0.6,"held":true})
    );
    let ending = inspect(&raw, folder.path(), Some(3.8)).unwrap();
    assert_eq!(ending["at"]["frame"], 114);
    assert_eq!(ending["at"]["outside"], true);
    assert_eq!(ending["at"]["clips"], json!([]));
}

#[test]
fn output_clocks_match_ties_to_even_and_epsilon_boundaries() {
    assert_eq!(round_frames(2.5), 2);
    assert_eq!(round_frames(3.5), 4);
    assert_eq!(round_frames(-2.5), -2);
    assert_eq!(frame_at_or_after(3.0 / 30.0, 30.0), 3);
    assert_eq!(frame_at(3.0 / 30.0, 30.0), 3);
    assert_eq!(round_seconds(1.2345675), 1.234568);
}

#[test]
fn keyframes_inherit_properties_and_insert_the_initial_position() {
    let points = keyframes(
        &json!([{"time":0.5,"zoom":2},{"time":1.0,"x":0.1}]),
        &[
            ("zoom", 1.0, 1.0, 8.0),
            ("x", 0.5, 0.0, 1.0),
            ("y", 0.5, 0.0, 1.0),
        ],
        2.0,
    )
    .unwrap();
    assert_eq!(
        points[0],
        json!({"time":0,"ease":"linear","zoom":1.0,"x":0.5,"y":0.5})
    );
    assert_eq!(points[2]["zoom"], 2.0);
    assert_eq!(points[2]["x"], 0.1);
    assert!(
        keyframes(
            &json!([{"time":1.0},{"time":1.0}]),
            &[("zoom", 1.0, 1.0, 8.0)],
            2.0
        )
        .is_err()
    );
}

#[test]
fn requested_fractional_overlay_times_are_retained_separately() {
    let (folder, mut raw) = fixture();
    raw["overlays"] = json!([{"path":"image.png","start":0.011,"end":0.101,"key":"one"}]);
    let timeline = inspect(&raw, folder.path(), Some(0.0)).unwrap();
    assert_eq!(timeline["overlays"][0]["requested_start"], 0.011);
    assert_eq!(timeline["overlays"][0]["start_frame"], 1);
    assert_eq!(timeline["overlays"][0]["end_frame"], 4);
}

#[test]
fn malformed_numbers_and_mutually_consuming_transitions_fail() {
    assert!(number(&json!(true), "duration", 0.0, 10.0).is_err());
    assert!(number(&json!("NaN"), "duration", 0.0, 10.0).is_err());
    let (folder, mut raw) = fixture();
    raw["clips"][0]["transition"]["duration"] = json!(2);
    assert!(validate(&raw, folder.path()).is_err());
    raw["clips"][0]["transition"] = json!({"type":"cut"});
    raw["clips"][1]["speed"] = json!(2);
    assert!(validate(&raw, folder.path()).is_err());
}

#[test]
fn python_project_oracle_when_requested() {
    let Some(path) = std::env::var_os("VT_PROJECT_ORACLE") else {
        return;
    };
    let report: Value = serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap();
    for (index, row) in report.as_array().unwrap().iter().enumerate() {
        let base = Path::new(row["base"].as_str().unwrap());
        if let Some(plan) = row.get("plan") {
            let result = plans::edit_project(&row["raw"], plan, base);
            if let Some(expected) = row.get("error") {
                assert!(result.is_err(), "oracle row {index} expected {expected}");
                continue;
            }
            let (project, accepted) =
                result.unwrap_or_else(|error| panic!("oracle row {index}: {error:#}"));
            same_json(&project, &row["normalized"], &format!("row {index} edited"));
            same_json(
                &accepted,
                &row["accepted"],
                &format!("row {index} accepted"),
            );
            continue;
        }
        let normalized = validate(&row["raw"], base);
        if let Some(expected) = row.get("error") {
            assert!(
                normalized.is_err(),
                "oracle row {index} expected {expected}"
            );
            continue;
        }
        let normalized = normalized.unwrap_or_else(|error| panic!("oracle row {index}: {error:#}"));
        same_json(
            &normalized,
            &row["normalized"],
            &format!("row {index} normalized"),
        );
        let at = row.get("at").and_then(Value::as_f64);
        let timeline = inspect(&row["raw"], base, at).unwrap();
        same_json(
            &timeline,
            &row["timeline"],
            &format!("row {index} timeline"),
        );
    }
}

#[test]
fn numeric_strings_accept_decimal_digits_and_separators_without_loosening_validation() {
    assert_eq!(number(&json!("1_0"), "number", 0., 20.).unwrap(), 10.);
    assert_eq!(
        number(&json!("\u{661}_\u{662}.\u{665}"), "number", 0., 20.).unwrap(),
        12.5
    );
    for raw in ["1__0", "_10", "10_", "1_.0", "1._0", "0x10", "\u{2460}"] {
        assert!(number(&json!(raw), "number", 0., 20.).is_err(), "{raw}");
    }
}

fn same_json(actual: &Value, expected: &Value, location: &str) {
    match (actual, expected) {
        (Value::Number(a), Value::Number(b)) => assert_eq!(a.as_f64(), b.as_f64(), "{location}"),
        (Value::Array(a), Value::Array(b)) => {
            assert_eq!(a.len(), b.len(), "{location} length");
            for (index, (left, right)) in a.iter().zip(b).enumerate() {
                same_json(left, right, &format!("{location}[{index}]"));
            }
        }
        (Value::Object(a), Value::Object(b)) => {
            assert_eq!(
                a.keys().collect::<std::collections::BTreeSet<_>>(),
                b.keys().collect::<std::collections::BTreeSet<_>>(),
                "{location} keys"
            );
            for (key, left) in a {
                same_json(left, &b[key], &format!("{location}.{key}"));
            }
        }
        _ => assert_eq!(actual, expected, "{location}"),
    }
}
