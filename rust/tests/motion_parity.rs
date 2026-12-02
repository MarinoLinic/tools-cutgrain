use serde_json::Value;
use vt_core::recipes;

#[test]
fn motion_recipes_preserve_the_existing_expansion_contract() {
    let fixture: Value = serde_json::from_str(include_str!("fixtures/motion-parity.json")).unwrap();
    assert_eq!(recipes::catalog(), fixture["catalog"]);
    for (index, case) in fixture["cases"].as_array().unwrap().iter().enumerate() {
        let before = case["item"].clone();
        let result = recipes::apply_recipe(
            &case["item"],
            case["collection"].as_str().unwrap(),
            case["name"].as_str().unwrap(),
            &case["options"],
        );
        assert_eq!(before, case["item"], "mutated input in case {index}");
        if case["valid"] == false {
            assert!(
                result.is_err(),
                "invalid recipe accepted in case {index}: {case}"
            );
        } else {
            assert_eq!(
                result.unwrap(),
                case["result"],
                "expansion in case {index}: {case}"
            );
        }
    }
}
