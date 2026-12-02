# Video Tools handoff

The supported desktop entry points are `Open Video Tools.cmd`, the installed `.local/desktop/video-tools.exe`, and `vt gui`. `vt gui --no-open` and explicit loopback port settings remain available for headless and development callers. `bin/vt.cmd` retains its existing interpreter and caller-relative CLI outputs. Build Windows desktop with `Setup Desktop.cmd` after installing the CLI requirements.

## Architecture

- `desktop/src/desktop.rs` creates the native Windows window and a Job for the renderer. Preserve the suspended start, PID check and handshake so closing or terminating the host releases the process tree.
- `desktop/desktop_runtime/bootstrap.py` starts the same engine used by `vt.py`. It extends the existing local server and serializes desktop Tools commands with editor jobs. Forms come from the CLI parser. The host never ships a private project snapshot or a frozen copy of the renderer.
- `web/` contains the shared editor. `desktop/desktop_web/` adds the Effects shelf, command forms, Recipe panel, source-row retention, and frame-based scrubbing. Maintain stable selectors, retained imported fields, and one frame clock for the preview and timeline.
- `video_tools/` owns validation, timing, media registration and rendering. The `project.json` schema remains authoritative. Clip duration is timeline duration. Source consumption equals duration multiplied by speed. An outgoing overlap reduces composed length. Clip and movie timed effects use their respective clocks.

## Continue safely

Keep real workspaces, exports, runtime state, optional model downloads and private research in ignored storage. The existing installation can retain local production notes, materials, and pre-release history in `.local/private/`. The Git release contains source, generated stock assets, a licensed map example, and synthetic screenshots. Scan history as well as the staged tree before publishing future changes.

Run the shared Python suite and the desktop adapter tests. For editor changes, use the actual native WebView and verify save/reopen, composed preview, and owned-process cleanup. [Verification commands](VERIFICATION.md)

Desktop preview and input format playback depend on WebView2 media support. The complete composed preview uses FFmpeg. Use the GUI or the CLI for scalar speed per segment, timed accents, motion and transitions. Continuous source-time remapping is outside the current project schema.
