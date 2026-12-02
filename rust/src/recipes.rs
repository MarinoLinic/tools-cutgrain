//! Named motion recipes expand into the same validated numeric editing schema.

use anyhow::{Result, anyhow, ensure};
use serde_json::{Value, json};

use crate::effects::number;

pub fn catalog() -> Value {
    let mut recipes = json!({
        "label-enter-left":{"targets":["texts","overlays"],"anchor":"in","duration":0.2},
        "label-exit-right":{"targets":["texts","overlays"],"anchor":"out","duration":8.0/30.0},
        "picture-slide-left":{"targets":["overlays"],"anchor":"in-and-out","duration":0.48},
        "camera-zoom-in":{"targets":["clips"],"anchor":"stretch","zoom":1.25},
        "zoom-into-cut":{"targets":["clips"],"anchor":"out","zoom":1.18,"duration":0.20},
        "beat-punch-in":{"targets":["clips"],"anchor":"in","zoom":1.20,"attack":0.10,"release":0.16},
        "beat-punch-out":{"targets":["clips"],"anchor":"in","zoom":1.20,"attack":0.10,"release":0.16},
        "impulse-scale-125":{"targets":["clips"],"anchor":"stretch","zoom":1.25,"ease":"linear"},
        "impulse-scale-150":{"targets":["clips"],"anchor":"stretch","zoom":1.50,"ease":"linear"},
        "impulse-below-fade-appear":{"targets":["texts","overlays"],"anchor":"in","direction":"bottom",
            "duration":7.0/30.0,"travel":0.0307291666666667,"fade":true},
        "impulse-outro-type":{"targets":["texts"],"anchor":"in","duration":0.698,"reveal_from":0.14}
    });
    for (direction, incoming, outgoing) in [
        ("left", 0.424737, 0.476383),
        ("right", 0.424737, 0.477044),
        ("top", 0.433767, 0.453699),
        ("bottom", 0.433767, 0.533096),
    ] {
        for (anchor, duration) in [("in", incoming), ("out", outgoing)] {
            recipes[format!("impulse-{direction}-{anchor}")] = json!({"targets":["texts","overlays"],"anchor":anchor,
                    "duration":duration,"direction":direction});
        }
    }
    recipes
}

/// Preserve all unrelated item fields; callers validate the expanded project before publication.
pub fn apply_recipe(item: &Value, collection: &str, name: &str, options: &Value) -> Result<Value> {
    let recipes = catalog();
    let spec = recipes
        .get(name)
        .ok_or_else(|| anyhow!("Unknown motion recipe: {name}"))?;
    let targets = spec["targets"].as_array().expect("recipe targets");
    ensure!(
        targets
            .iter()
            .any(|target| target.as_str() == Some(collection)),
        "{name} applies to {}",
        targets
            .iter()
            .map(|v| v.as_str().unwrap())
            .collect::<Vec<_>>()
            .join(", ")
    );
    let empty = json!({});
    let options = if options.is_null() { &empty } else { options };
    let allowed: &[&str] = if name == "zoom-into-cut" {
        &["zoom", "duration", "fps", "x", "y"]
    } else if spec.get("attack").is_some() {
        &["zoom", "attack", "release", "x", "y"]
    } else if spec.get("zoom").is_some() {
        &["zoom"]
    } else {
        &["duration"]
    };
    ensure!(
        options
            .as_object()
            .is_some_and(|o| o.keys().all(|key| allowed.contains(&key.as_str()))),
        "{name} accepts only {}",
        allowed.join(", ")
    );
    ensure!(item.is_object(), "A motion recipe needs an object");
    let mut result = item.clone();
    let option_number = |key: &str, default: &Value, label: &str, low: f64, high: f64| {
        number(options.get(key).unwrap_or(default), label, low, high)
    };
    if spec.get("zoom").is_some() {
        let zoom = option_number("zoom", &spec["zoom"], "recipe zoom", 1., 8.)?;
        result["motion"] = json!("none");
        if name == "zoom-into-cut" {
            let length = number(&result["duration"], "clip duration", 0.001, 86400.)?;
            let fps = option_number("fps", &json!(30), "output fps", 1., 60.)?;
            let last_frame = ((length * fps).round_ties_even() - 1.) / fps;
            ensure!(last_frame > 0., "Zoom into cut needs at least two frames");
            let travel = option_number("duration", &spec["duration"], "zoom travel", 0.01, 2.)?;
            let start = 0_f64.max(last_frame - (travel * fps).round_ties_even().max(1.) / fps);
            let x = option_number("x", &json!(0.5), "zoom horizontal center", 0., 1.)?;
            let y = option_number("y", &json!(0.5), "zoom vertical center", 0., 1.)?;
            let mut keys = vec![
                json!({"time":start,"zoom":1,"x":x,"y":y,"ease":"ease-in"}),
                json!({"time":last_frame,"zoom":zoom,"x":x,"y":y}),
            ];
            if start > 0. {
                keys.insert(0, json!({"time":0,"zoom":1,"x":x,"y":y,"ease":"hold"}));
            }
            result["keyframes"] = json!(keys);
            return Ok(result);
        }
        if spec.get("attack").is_some() {
            let length = number(&result["duration"], "clip duration", 0.001, 86400.)?;
            let attack = (length * 0.48).min(option_number(
                "attack",
                &spec["attack"],
                "punch attack",
                0.01,
                2.,
            )?);
            let release = length.min(
                attack + option_number("release", &spec["release"], "punch release", 0.01, 2.)?,
            );
            let x = option_number("x", &json!(0.5), "punch horizontal center", 0., 1.)?;
            let y = option_number("y", &json!(0.5), "punch vertical center", 0., 1.)?;
            let base = 1. + (zoom - 1.) * 0.09;
            let settle = 1. + (zoom - 1.) * 0.27;
            let (opening, hit) = if name == "beat-punch-in" {
                (base, zoom)
            } else {
                (zoom, base)
            };
            result["keyframes"] = json!([
                {"time":0,"zoom":opening,"x":x,"y":y,"ease":"ease-out"},
                {"time":attack,"zoom":hit,"x":x,"y":y,"ease":"smooth"},
                {"time":release,"zoom":settle,"x":x,"y":y}
            ]);
            return Ok(result);
        }
        let duration = result
            .get("duration")
            .ok_or_else(|| anyhow!("Clip duration is required"))?
            .clone();
        result["keyframes"] = json!([
            {"time":0,"zoom":1,"x":0.5,"y":0.5,"ease":spec.get("ease").unwrap_or(&json!("smooth"))},
            {"time":duration,"zoom":zoom,"x":0.5,"y":0.5}
        ]);
        return Ok(result);
    }
    let seconds = option_number(
        "duration",
        &spec["duration"],
        "recipe movement time",
        0.01,
        10.,
    )?;
    if let Some(reveal_from) = spec.get("reveal_from") {
        result["reveal"] = json!({"duration":seconds,"from":reveal_from});
    } else if let Some(direction) = spec.get("direction") {
        let key = if spec["anchor"] == "in" {
            "entrance"
        } else {
            "exit"
        };
        let mut movement = json!({"type":direction,"duration":seconds,"ease":"smooth"});
        if let Some(travel) = spec.get("travel") {
            movement["travel"] = travel.clone();
        }
        result[key] = movement;
        if spec["fade"] == true {
            result["fade_in"] = json!(seconds);
        }
    } else if name == "label-enter-left" {
        result["entrance"] = json!({"type":"left","duration":seconds,"ease":"reference-in"});
    } else if name == "label-exit-right" {
        result["exit"] = json!({"type":"right","duration":seconds,"ease":"reference-out"});
    } else {
        result["entrance"] = json!({"type":"right","duration":seconds,"ease":"ease-out"});
        result["exit"] = json!({"type":"left","duration":seconds,"ease":"ease-in"});
    }
    Ok(result)
}
