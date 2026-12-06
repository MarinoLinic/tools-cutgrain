# Cutgrain

Edit and convert local media in the Windows desktop app or from the terminal. The Rust host opens a native WebView2 window. The desktop and the `vt` CLI share a Rust project validator, effect builders, and the same JSON project format. FFmpeg processes media. A Python compatibility runtime provides the remaining workflows.

- Assemble cuts, overlays, captions, audio and effects. Render a frame or range to check the composed picture and mix.
- Match cuts to soundtrack beats, harmonic attacks, or percussion. Add short impact transitions, timed effects, camera motion, and per-clip playback rates.
- Convert, trim, resize, or extract audio. Verify recordings by decoding their streams, and recover supported interrupted fragmented MP4s.
- Inspect timelines and apply revision-checked edit plans through the CLI. Keep portable projects with relative media paths and versioned manifests.

## Install on Windows

Install **regular CPython 3.12**, FFmpeg with FFprobe, Rust 1.95 or later with a working Windows linker, and the Microsoft Edge WebView2 Runtime. In the repository folder, run:

```powershell
.\Setup.cmd -NoPath
& '.\Setup Desktop.cmd'
& '.\Open Cutgrain.cmd'
```

With a preexisting Windows Store Python environment, keep the CLI environment and pass a regular Python environment with the project dependencies to `Setup Desktop.cmd -PythonPath PATH`. For a new environment, use `Setup.cmd -PythonPath PATH` before the desktop setup. Omit `-NoPath` to add the CLI wrapper directory to your user PATH. Desktop setup builds the native host and the Rust editing core. You can also build the Rust CLI and library with `powershell -File scripts/setup-rust-core.ps1`. Opening the editor does not build anything.

Run `vt gui --project project.json` or `& '.\Open Cutgrain.cmd' --project project.json` to open a saved edit. Use `python vt.py --help` for direct CLI access on a machine with the dependencies installed. The native host is Windows-only.

## Edit a video

1. **Import media** adds videos and stills to Project media. Open one in **Source**, then play it or enter its in and out times in seconds. Use **Mark in** and **Mark out** at the position you want.
2. **Add to timeline** places the marked range at the end. Drag a source onto the timeline to insert its range at a cut. New clips start with hard cuts.
3. Scrub the ruler in **Timeline** and watch **Program**. Use **Split** at the playhead, drag a clip edge to trim, or drag the middle to reorder. The **Trim** menu gives you the same options without dragging. Press **S** or **Ctrl+K** to split. **Undo** and **Redo** cover these timeline edits, and **Shortcuts** lists the keyboard controls.
4. Select a clip to set its speed, framing, sound, and transition in **Inspector**. Click the band over a transition to open its settings. Use **Roll cut** for a one-frame adjustment that keeps the movie the same length.
5. **Render preview** checks the full picture and audio mix. Then **Save project** and open **Export** to select a format and destination.

Use **Effects**, **Layers**, **Audio**, and **Review** in Inspector to work with recipes, overlays, captions, sound, and markers while keeping Program and Timeline available. Review opens wider for the rhythm waveform and timing controls. Select **Widen** to give any Inspector panel more room.

Effects can be edited directly for a clip or the whole movie. Load Silver print, Warm bloom, or Chromatic hit in **Effect recipes**, adjust the controls or JSON, and preview the draft before applying it. Export and import recipe JSON to reuse the settings. **Tools** exposes CLI command forms and **Recipe** shows the JSON project.

![Cutgrain's Source and Program monitors over the editing timeline](docs/screenshots/desktop-editor.png)

![Cutgrain's effect recipe inspector alongside the rendered Program](docs/screenshots/desktop-effects.png)

## Terminal examples

```powershell
vt doctor --print-json
vt effects --print-json
vt transitions --print-json
vt project opening.mp4 close.mp4 --folder "My edit" --print-json
vt validate "My edit/project.json" --print-json
vt render "My edit/project.json" --print-json
vt verify recording.mp4 --require-audio --print-json
vt recover interrupted.mp4 -o recovered.mp4 --require-audio --print-json
```

[CLI and project schema](AI_USAGE.md) covers speed, timed effects, project revisions, and machine-readable output. [Animated maps](docs/MAPS.md) covers offline globe shots. Local person matting is optional. Its setup downloads a model and inference dependencies and its processing runs on the machine. [Matting setup](AI_USAGE.md#local-person-matting)

## Project storage

Real project manifests, asset folders and exports stay local. The normal defaults are `projects/` and each project's `exports/` folder. Portable saves copy referenced media and preserve existing sources. Existing terminal destinations fail unless a command explicitly supports and receives overwrite. Exports are staged and verified before publication.

The desktop editor uses a token-authenticated loopback connection to its render engine. Editing and rendering use local media. Intermediate FFmpeg files and diagnostic logs can be large. Set `VT_WORK_DIR` for CLI jobs or `VT_DESKTOP_WORK_DIR` for the desktop host to choose a work folder.

[Development handoff](HANDOFF.md) · [Verification](VERIFICATION.md) · [License](LICENSE)
