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
2. **Add to timeline** places the marked range at the end of **Picture**. Drag a source onto Picture to insert it at a cut. New clips start with hard cuts.
3. Scrub the ruler in **Timeline** and watch **Program**. Use **Split** at the playhead, drag a clip edge to trim, or drag the middle to reorder. The **Trim** menu trims to the playhead. Press **S** or **Ctrl+K** to split. **Undo** and **Redo** cover direct timeline edits, and **Shortcuts** lists the keyboard controls.
4. Select a clip to set its speed, framing, sound, and transition in **Inspector**. Click the band over a transition to open its settings. Use **Roll cut** for a one-frame adjustment that keeps the movie the same length.
5. **Render preview** checks the full picture and audio mix. Then **Save project** and open **Export** to select a format and destination.

### Work with layers

Put the playhead where an overlay or sound should start and click **+ Layer** in the timeline. Choose **Video or photo layer** or **Audio layer**. You can also drag a marked range from Project media into the video and photo section. Every added layer gets a row. The top picture layer appears in front, and overlapping audio layers mix with the clip audio and soundtrack.

Drag a layer by its middle to move it, or drag either edge to trim. **Snap** aligns you with the playhead, cuts, markers, and other layers. Hold **Alt** during a drag for free frame placement. Right-click a layer, or press **Shift+F10** with it focused, for exact playhead edits and picture stacking. A video layer’s **Add its audio** action brings its sound into a separate row. Use **Render preview** to hear the full mix and see the composed effects.

### Edit effects and review

Open **Inspector → Effects** to adjust the selected clip or the whole movie. Look for an effect or control using **Effects** in the top toolbar. In **Advanced recipes**, load a starting point such as Silver print, Warm bloom, or Chromatic hit, adjust its controls or JSON, and preview the draft before applying it. Import or export recipe JSON to reuse the settings.

Use **Layers**, **Audio**, and **Review** to edit overlay properties, captions, sound, and markers. Review opens wider for the rhythm waveform, and **Widen** expands any Inspector panel. **Tools** exposes CLI command forms, and **Recipe** opens the JSON project.

![Cutgrain's Source and Program monitors above overlapping picture and audio layers](docs/screenshots/desktop-editor.png)

![Cutgrain's manual effects controls beside the Program monitor](docs/screenshots/desktop-effects.png)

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
