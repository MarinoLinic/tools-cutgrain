# Verification

The shared engine suite passed 115 checks on Windows, including real encodes for every transition, recovery of fragmented recordings, and composed frame and audio comparisons. The desktop adapter passed 17 tests and its authenticated job API executed all 31 non-GUI CLI commands.

A native edit saved and reopened custom rates of 1.23x and 0.83x, a directional shutter smear, and an RGB tear transition. The desktop preview and CLI render matched across all decoded video frames and audio samples at the same render settings. In the local compatibility audit, 55 valid existing projects round-tripped identically without changing any source manifests. Two already-invalid recipes were identified by the baseline validator.

A fresh source checkout passed the JavaScript and desktop adapter tests, made a synthetic project from the terminal, and decoded the complete output. The Windows setup built Cutgrain and the Rust core from their lockfiles and packaged the matching WebView2 loader. The built Rust CLI inspected the synthetic cut.

The freshly built Windows app passed the native live-overlay test with the configured regular Python runtime. A 29-minute run of the installed editor completed 132 project-load and edit cycles and 12 composed previews. Each cycle exercised live picture layers. The app closed normally, and all sampled processes in its tree exited.

## Native editing workspace

The installed desktop was exercised with separate Source and Program playback, source marks, insertion by dragging from Project media, frame scrubbing, split, trim, reorder and undo. The same fixture checked effect drafts and an export decoded to 255 video frames with AAC. Tagged footage, captions, timed effects, outlines, mixed sound, and original source bytes were checked after portable save. At narrow window sizes, monitor tabs and Inspector preserve access without moving the timeline below the viewport.

The normal Windows launcher opened the redesigned editor and loaded the installed Rust library. The native workbench test also reopened a private unplaced source and its marks in a new process. Native parity opened and normalized 68 existing projects without modifying their manifests. Two additional projects failed baseline validation. The complete native effects registry exercised all 43 transitions, all 13 timed effects in clip and movie scopes, and 19 motion recipes. The audio and shell tests covered rhythm review, source and rendered playback, conversion, native file dialogs and cancellation.

On a 72-clip edit from one repeated source, opening requested media 73 times in the base editor and twice in the desktop workspace. The median selection handler time dropped from 183.9 ms to 5.9 ms over three alternating trials per layout, with 24 selections each. The desktop reused its timeline and bin rows across those selections.

The layered edit used two overlapping picture layers and two independent audio tracks. The 219-frame desktop export confirmed the expected overlay order and both audio tones. Two additional 120-frame CLI exports verified alpha blending, picture order, precise overlay boundaries, and sound before and after a keyed timing plan. The original manifests and sources remained byte-identical.

The desktop export and a CLI render of the same portable project matched across all 219 decoded frames and the complete audio stream when both used regular Python. On this Windows machine, the older Store Python CLI used basic caption shaping. The picture differences traced to that caption layout, and decoded audio was identical.

The Windows app also exercised Snap and its Alt bypass, moving and trimming independent rows, restacking, undo and redo, Source keyboard isolation, manual Effects and its search, and the New-project confirmation. The native audio-layer file picker accepted a video and placed its sound at the playhead. Across 4,600 generated move and trim attempts at nine frame rates, both validators accepted all 1,412 proposed edits. The other attempts hit an edit guard.

Run the structural and live preview checks with `node --test desktop/tests/timeline-edits.test.cjs desktop/tests/layer-edits.cjs desktop/tests/live-layers.cjs`. The native layout, sound, effect, shell, performance and soak scripts under `desktop/tests` cover the existing features in this workspace.

## Cutgrain timeline and recipes

The installed Windows editor moved a cut from frame 42 to frames 41 and 43 at 30 fps. It retained the 78-frame project length, crossfade duration and incoming effect position with the next clip at 1.5x speed. Cut review rendered 18 video frames with AAC. A custom effect draft rendered and played without changing the editable recipe. Visual effect controls and JSON updated each other. Imported movie effects and clip recipe edits survived portable save and reopen. A roll with insufficient source footage was rejected without mutating the project.

The installed CLI used the same roll and effect operations, including named and custom recipes. Dry-run produced no output manifest. The revised render decoded all 78 video frames and its audio stream, and the original manifest remained byte-identical. Tests exercise timed effects, guarded publication, source handling, and reuse through both entry points.

A synthetic two-clip native test exercised timed highlights across a cut with two different source trims and speeds. The selected-clip preview showed a highlight in frames 12 through 35 and cleared it during out-of-trim source scrubs. The 48-frame composed preview contained the outline only during its authored interval, with the separate SVG hidden throughout playback. A new outline was drawn and committed in the same WebView2 session. The broader effects test preserved the timed highlight through portable save and reopen. That run stopped at the machine's memory threshold before its remaining playback checks.

## Rust core migration

The native CLI runs 20 media and project commands. The Windows editor used the same Rust project validator, presets, and effect builders during the effects and audio acceptance runs. All 31 command forms completed through the desktop job API, including cancellation, restore, map rendering, and recording recovery. Read-only native opening matched the original normalized recipes for all 55 valid saved projects. Two baseline-invalid recipes stayed outside that comparison.

The Rust tests exercise exact effect and transition expressions, existing project normalization, frame clocks, guarded plans, and the same OS writer locks as Python. On Windows, all 39 standard checks and the separate opt-in check for cancelling an active audio render passed. The differential tools compare decoded output, preserve source manifests, and test the native and compatibility routes. Batch conversion rejects any destination that resolves to a batch input before jobs start.

To reproduce the Windows migration checks, build the release core, run the Rust tests, then run the differential benchmark in a fresh scratch directory.

```powershell
powershell -NoProfile -File scripts/setup-rust-core.ps1
cargo test --locked --manifest-path rust/Cargo.toml
.\.venv\Scripts\python.exe rust/tests/compare_runtime.py .local/rust-comparison --rust .local/rust/vt.exe
```

The render benchmark uses 12 clip segments from one source and an earlier checkout as the comparison. It checks FFprobe call counts and compares decoded picture and audio before reporting timings. Runtime measurements describe the specific Windows fixtures.

### Measured on Windows

- Fresh-process validation on the synthetic two-clip project took 221 ms in Python and 24 ms in Rust, the median of 15 alternating runs per implementation.
- Warm validation on a read-only 100-clip edit with 25 custom speed clips took 45.5 ms in Python and 26.1 ms through the desktop Rust adapter. All returned project data matched.
- A 12-segment velocity export used one source probe per render, down from 12. The median of three alternating runs fell from 3.00 s to 2.08 s. The decoded picture and audio matched in every run.
- In the existing native player, the representative edit's median seek took 47 ms within a clip and 204 ms across clips. Synchronous clip selection took 9.3 ms. Source startup and decoding accounted for most of the delay on that fixture.

## Repeat the checks

From the repository folder, use a configured Python environment with FFmpeg on PATH. The optional person-matting check requires the installed model and its local dependencies.

```powershell
$python = '.\.venv\Scripts\python.exe'
$env:VT_TEST_DIR = (New-Item -ItemType Directory -Force .local/test-fixtures).FullName
$env:VT_WORK_DIR = (New-Item -ItemType Directory -Force .local/test-work).FullName
$env:VT_RUNTIME_TEST_WORK = (New-Item -ItemType Directory -Force .local/runtime-tests).FullName
$env:PYTHONPATH = "$PWD;$PWD/desktop"
& $python -B -m unittest discover -s tests -v
& $python -B -m unittest discover -s desktop/tests -p 'test_*.py' -v
node --check web/app.js
git diff --check
```

With a built Windows desktop app and Playwright installed, run the native checks using isolated review profiles. Set `VT_PLAYWRIGHT` to an installed Playwright module if it is outside Node's module path.

```powershell
$exe = '.\.local\desktop\cutgrain.exe'
node desktop/tests/native-workbench.cjs $exe .local/workbench-check
node desktop/tests/native-layer-preview.cjs $exe .local/layer-preview-check
node desktop/tests/native-layout.cjs $exe .local/layout-check
node desktop/tests/native-effects.cjs .local/effects-check $exe
node desktop/tests/native-shell.cjs $exe .local/shell-check
```

`desktop/tests/verify-command-api.py desktop PATH` exercises the desktop job API using a synthetic fixture. Provide an empty scratch directory and the optional matting model for full coverage. `desktop/tests/native-projects.cjs` compares read-only project round-trips with a baseline produced by `desktop/tests/prepare-project-parity.py`. Keep actual project paths and receipts outside Git.

An editable JSON project round-trip proves preservation of the saved settings. Composed playback and decoded frame/audio review establish what reaches the output. Source preview approximates the eventual export.
