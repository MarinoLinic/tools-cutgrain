# Cutgrain handoff

The supported desktop entry points are `Open Cutgrain.cmd`, the installed `.local/desktop/cutgrain.exe`, and `vt gui`. `vt gui --no-open` and explicit loopback port settings remain available for headless and development callers. `bin/vt.cmd` retains its existing interpreter and caller-relative CLI outputs. Build Windows desktop with `Setup Desktop.cmd` after installing the CLI requirements.

## Rust editing core

The Rust crate lives in rust/. Run `scripts/setup-rust-core.ps1` on Windows after installing the CLI requirements. It installs `vt.exe` and `vt_core.dll` in the ignored `.local/rust/` folder. This is a staged migration that shares the editing core with the current desktop renderer and CLI. `vt.exe --native-commands` prints the commands implemented in Rust. Remaining commands run through the compatible Python entry point, with the shared project validator and effect builders loaded from the DLL when present.

- `rust/src/project.rs` owns normalization, frame clocks, timeline inspection, and guarded edits. Keep existing editable JSON and path rebasing semantics. The manifest writer coordinates with the Python writer using the same sidecar locks.
- `rust/src/effects.rs`, `recipes.rs`, `layers.rs`, and `xfade.rs` expand validated options into duration-aware presets, overlays, captions, and FFmpeg instructions. Keep user input confined to the typed vocabulary. FFmpeg still runs the pixel and audio work.
- `rust/src/bin/vt.rs` routes normal command arguments. The Rust executable and desktop adapter use the same project and effect implementations. The Python bridge loads the DLL only from the checkout or the explicit local override. Its request and returned buffer are bounded by the in-process ABI contract.
- `VT_RUST_CORE_DISABLE=1` uses the Python reference paths for differential testing and rollback. Validate feature parity before extending the install path.
- Each validation resolves repeated media names against one project folder. Grouped roll cuts reuse a video duration only within that plan while file identity, size and modification time match. Each extension still checks the requested source end. Use `vt apply PROJECT PLAN --in-place --dry-run --print-json` to check the accepted spans before saving.

Run `cargo test --locked --manifest-path rust/Cargo.toml`, then run `rust/tests/compare_runtime.py` with a fresh scratch directory and the release `vt.exe`. Python remains a test oracle for formats and command behavior. Run the existing media suite with the candidate DLL enabled and use the desktop job API fixture to cover commands across both runtimes. Source switching and decoder setup dominated our representative timeline seek measurements. The WebView interface is in use pending a targeted preview optimization.

## Timeline and effect recipes

FilmCraft's typed trim commands and EffectCraft's editable presets informed the Cutgrain features. [FilmCraft trim engine](https://github.com/storytold/filmcraft/blob/23989089a960357861c916288e56ab96a2f21e93/crates/engine/src/trim.rs) and [EffectCraft draft preview](https://github.com/storytold/effectcraft/blob/d4b2392f40ff6a2f254d04b41ed9b50eb31bed3d/crates/ui-egui/src/panels/live_preview.rs) Both Cutgrain routes call `rust/src/project/plans.rs` for `roll_cut` and `set_effects`. The shared web editor submits an authenticated draft to `/api/edit-draft`, applies the accepted scope in memory, and saves through the existing portable manifest writer. The CLI continues to inspect, validate and publish with hash guards. Built-in recipes come from `video_tools/effect_templates.json`. Existing clip controls remain the direct way to set look, speed, transitions and timed accents.

## Desktop editing workspace

FilmCraft informed the distinct Source and Program monitors, persistent picture lane and ruler, and direct trim interactions. Cutgrain's layout is a desktop UI over the same project format. [Archived FilmCraft editing reference](https://github.com/storytold/filmcraft/blob/23989089a960357861c916288e56ab96a2f21e93/README.md#edit)

- `workbench.js` composes the desktop panels, runs the Program transport, and commits validated timeline edits. Keep the existing controls and IDs so review, effects, and project loads retain their behavior.
- `source-monitor.js` manages Project media, the source clock and the marked range. On Save, the desktop remembers unplaced sources and their marks in ignored `.local/desktop/data/project-media`. These entries reference the original files on this machine. Confirmed New or Open resets this state. A portable project contains the footage used in its editable recipe.
- `timeline-workbench.js` lays out one primary Picture sequence and separate picture and audio layer rows on the output-frame ruler. Keep the display order aligned with the compositor. The top video or photo layer renders in front. Snap aligns drags to the playhead, cuts, markers and layer edges. Picture and the ruler stay visible while layers scroll.
- `timeline-edits.js` prepares clip split, edge trim and reorder drafts. `layer-edits.js` prepares independent overlay and audio edits, preserving their source clock and metadata. Accept the shared validator’s result before committing changes. Direct trims reject protected motion or fade edits with an explanation. Roll cuts use the shared Rust edit operation.
- `live-layers.js` keeps active picture overlays synchronized with the Program clock during approximate playback and scrubbing, with video muted. Use a rendered preview to check the composed transitions, effects and audio mix. A seek outside a rendered review range returns to the editable timeline. Timeline edits share Undo and Redo. A later Inspector edit starts a new timeline history.

## Architecture

- `desktop/src/desktop.rs` creates the native Windows window and a Job for the renderer. Preserve the suspended start, PID check and handshake so closing or terminating the host releases the process tree.
- `desktop/desktop_runtime/bootstrap.py` starts the same engine used by `vt.py`. It extends the existing local server and serializes desktop Tools commands with editor jobs. Forms come from the CLI parser. The host never ships a private project snapshot or a frozen copy of the renderer.
- `web/` contains the shared editor. `desktop/desktop_web/` adds the docked editing workspace, Effects shelf, command forms, Recipe panel, and frame-based scrubbing. The base loopback page remains available to development callers. Maintain stable selectors, retained imported fields, and one output-frame clock for Program and Timeline.
- `video_tools/` owns validation, timing, media registration and rendering. The `project.json` schema remains authoritative. Clip duration is timeline duration. Source consumption equals duration multiplied by speed. An outgoing overlap reduces composed length. Clip and movie timed effects use their respective clocks.

## Continue safely

Keep real workspaces, exports, runtime state, optional model downloads and private research in ignored storage. The existing installation can retain local production notes, materials, and pre-release history in `.local/private/`. The Git release contains source, generated stock assets, a licensed map example, and synthetic screenshots. Scan history as well as the staged tree before publishing future changes.

Run the shared Python suite and the desktop adapter tests. For editor changes, use the actual native WebView and verify save/reopen, composed preview, and owned-process cleanup. [Verification commands](VERIFICATION.md)

For decoded cut checks, widen grayscale bytes before subtraction and keep the stream frame count exact. Foreground matte normalization uses a byte lookup with ties-to-even rounding and retains the original channel below weight 12. Run `python -B -m unittest discover -s tests -p "test_rhythm*.py"` and repeat with `test_motion_and_caption_styles.py` for the matte and caption checks.

Desktop preview and input format playback depend on WebView2 media support. The complete composed preview uses FFmpeg. Use the GUI or the CLI for scalar speed per segment, timed accents, motion and transitions. Continuous source-time remapping is outside the current project schema.

Selected-clip highlights use the same timeline frame as the approximate text and image layers, accounting for the clip's source trim and speed. Scrubbing outside the authored clip clears those layers. The composed preview draws highlights into the video and hides the editor's SVG drawing surface.
