use anyhow::{Context, Result, bail};
use serde_json::{Value, json};
use std::ffi::{CString, c_char};
use std::path::Path;
use std::slice;

use crate::{effects, layers, project, recipes, xfade};

fn execute(request: Value) -> Result<Value> {
    let optional = |key| match request.get(key) {
        Some(value) if !value.is_null() => value
            .as_f64()
            .with_context(|| format!("{key} must be a number"))
            .map(Some),
        _ => Ok(None),
    };
    match request["op"].as_str() {
        Some("validate") => {
            let base = request["base"]
                .as_str()
                .context("Specify a project folder")?;
            project::validate(&request["project"], Path::new(base))
        }
        Some("edit_project") => {
            let base = request["base"]
                .as_str()
                .context("Specify a project folder")?;
            let (project, operations) = project::plans::edit_project(
                &request["project"],
                &request["plan"],
                Path::new(base),
            )?;
            Ok(json!({"project": project, "operations": operations}))
        }
        Some("inspect") => {
            let base = request["base"]
                .as_str()
                .context("Specify a project folder")?;
            project::inspect(&request["project"], Path::new(base), optional("at")?)
        }
        Some("apply_recipe") => {
            let collection = request["collection"]
                .as_str()
                .context("Choose a recipe target collection")?;
            let name = request["name"].as_str().context("Choose a motion recipe")?;
            recipes::apply_recipe(&request["item"], collection, name, &request["options"])
        }
        Some("caption_defaults") => {
            let style = request["style"]
                .as_str()
                .context("Choose a caption style")?;
            let width = optional("width")?.context("Specify a canvas width")?;
            let duration = optional("duration")?.context("Specify a caption duration")?;
            layers::caption_defaults(style, width, duration)
        }
        Some("graphic") => {
            let preset = request["preset"]
                .as_str()
                .context("Choose a stock graphic effect")?;
            let root = request["root"]
                .as_str()
                .context("Specify the graphics folder root")?;
            let duration = optional("duration")?.context("Specify a timeline duration")?;
            let fps = optional("fps")?.context("Specify a timeline frame rate")?;
            Ok(json!(layers::graphic(
                Path::new(root),
                preset,
                optional("at")?,
                duration,
                fps
            )?))
        }
        Some("push") => {
            let kind = request["kind"]
                .as_str()
                .context("Choose a push direction")?;
            let ease = request["ease"]
                .as_str()
                .context("Choose a push movement curve")?;
            Ok(json!(xfade::push(kind, ease)?))
        }
        Some("impulse") => {
            let kind = request["kind"]
                .as_str()
                .context("Choose an Impulse transition")?;
            Ok(json!(xfade::impulse(kind)?))
        }
        Some("effect_filters") => Ok(json!(effects::effect_filters(
            &request["effects"],
            optional("fps")?
        )?)),
        Some("impact_expression") => {
            let kind = request["kind"]
                .as_str()
                .context("Choose an impact transition")?;
            let frames = request["frames"]
                .as_i64()
                .context("Specify overlap in frames")?;
            Ok(json!(effects::impact_expression(kind, frames)?))
        }
        _ => bail!("Unknown editing core operation"),
    }
}

// Input is one UTF-8 request supplied by the in-process caller. The opaque
// result buffer is valid until vt_core_free is called on that same pointer.
#[unsafe(no_mangle)]
unsafe extern "C" fn vt_core_request(data: *const u8, len: usize) -> *mut c_char {
    let response = std::panic::catch_unwind(|| {
        if data.is_null() || len > 16 * 1024 * 1024 {
            return json!({"error":"Invalid editing core request"});
        }
        // SAFETY: the C caller owns this input buffer for the duration of the request.
        let bytes = unsafe { slice::from_raw_parts(data, len) };
        let request = serde_json::from_slice(bytes).map_err(anyhow::Error::from);
        match request.and_then(execute) {
            Ok(value) => json!({"value":value}),
            Err(error) => json!({"error":format!("{error:#}")}),
        }
    })
    .unwrap_or_else(|_| json!({"error":"The editing core stopped unexpectedly"}));
    match CString::new(response.to_string()) {
        Ok(value) => value.into_raw(),
        Err(_) => std::ptr::null_mut(),
    }
}

#[unsafe(no_mangle)]
unsafe extern "C" fn vt_core_free(buffer: *mut c_char) {
    if !buffer.is_null() {
        // SAFETY: the caller passes a live buffer returned by vt_core_request exactly once.
        unsafe {
            drop(CString::from_raw(buffer));
        }
    }
}
