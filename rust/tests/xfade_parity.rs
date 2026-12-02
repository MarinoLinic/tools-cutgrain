use serde_json::Value;
use vt_core::xfade;

#[test]
fn custom_transitions_match_the_existing_expression_contract() {
    let fixture: Value = serde_json::from_str(include_str!("fixtures/xfade-parity.json")).unwrap();
    for row in fixture["push"].as_array().unwrap() {
        assert_eq!(
            xfade::push(row["kind"].as_str().unwrap(), row["ease"].as_str().unwrap()).unwrap(),
            row["expression"].as_str().unwrap()
        );
    }
    for row in fixture["impulse"].as_array().unwrap() {
        assert_eq!(
            xfade::impulse(row["kind"].as_str().unwrap()).unwrap(),
            row["expression"].as_str().unwrap()
        );
    }
    assert!(xfade::push("unknown", "linear").is_err());
    assert!(xfade::push("pushleft", "unknown").is_err());
    assert!(xfade::push("pushleft", "hold").is_err());
    assert!(xfade::impulse("unknown").is_err());
}
