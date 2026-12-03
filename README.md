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

## Edit and review

**Roll cut** moves the boundary between the selected clip and the next one by one frame per press. The overall edit stays the same length and the next clip keeps its source out-point. **Review cut** renders the surrounding frames and sound. A move requires enough source footage and room for the existing transition and timed effects.

Open **Effects / Effect recipes** for a starter such as Silver print, Warm bloom, or Chromatic hit. Adjust the settings, preview the draft, and apply it to the selected clip or the whole movie. Import or save the settings as JSON to reuse them. The same change is available through `vt apply`, and `vt effects --print-json` lists the templates. [CLI examples and effect fields](AI_USAGE.md#roll-cuts-and-effect-recipes)

Select a clip. In the Inspector, enter a **Speed (×)** between 0.25 and 4 and choose a **Transition to next clip**. In **Effects**, search for a look, a timed effect, a transition, or **velocity** to jump to the playback rate. Pick a timed effect and click **Add effect**. Velocity-style edits use separate timeline clips with their own playback rates. Split the source into segments in the project recipe for distinct rates. Camera keyframes adjust crop and motion.

Use **Render preview** to see timed effects and transitions with mixed audio. **Tools** exposes the CLI command forms and can load the currently saved project into a form. **Recipe** shows the JSON for advanced editing and copy-save.

![Cutgrain timeline showing roll trim and a rendered crossfade preview](docs/screenshots/desktop-editor.png)

![Cutgrain effect recipes with editable controls and JSON](docs/screenshots/desktop-effects.png)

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
