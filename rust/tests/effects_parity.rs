use serde_json::Value;
use vt_core::effects;

#[test]
fn effects_match_the_existing_python_contract() {
    let cases: Value = serde_json::from_str(include_str!("fixtures/effects-parity.json")).unwrap();
    for case in cases["filters"].as_array().unwrap() {
        let label = case["label"].as_str().unwrap();
        let fps = case["fps"].as_f64();
        let length = case["length"].as_f64();
        let normalized = effects::normalize_effects(&case["raw"], fps.unwrap_or(24.), length);
        if case["valid"] == false {
            assert!(
                normalized.is_err(),
                "invalid normalized input accepted: {label}"
            );
            continue;
        }
        assert_eq!(
            normalized.unwrap(),
            case["normalized"],
            "normalization: {label}"
        );
        let filters = effects::effect_filters(&case["raw"], fps).unwrap();
        assert_eq!(
            serde_json::json!(filters),
            case["filters"],
            "filter expression: {label}"
        );
    }
    for case in cases["impacts"].as_array().unwrap() {
        let kind = case["kind"].as_str().unwrap();
        let frames = case["frames"].as_i64().unwrap();
        assert_eq!(
            effects::impact_expression(kind, frames).unwrap(),
            case["expression"].as_str().unwrap(),
            "{kind} with {frames} frames"
        );
    }
    for case in cases["peaks"].as_array().unwrap() {
        let kind = case["kind"].as_str().unwrap();
        let frames = case["frames"].as_i64().unwrap();
        assert_eq!(
            serde_json::json!(effects::peak_frame_offset(kind, frames).unwrap()),
            case["peak"],
            "peak: {kind} {frames}"
        );
    }
    assert_eq!(effects::effect_catalog(), cases["catalogs"]["presets"]);
    assert_eq!(effects::timed_effect_catalog(), cases["catalogs"]["timed"]);
    assert_eq!(effects::impact_catalog(), cases["catalogs"]["impacts"]);
    assert_eq!(
        effects::impact_defaults(),
        cases["catalogs"]["impact_defaults"]
    );
    assert_eq!(
        effects::transition_catalog(),
        cases["catalogs"]["transitions"]
    );
}
