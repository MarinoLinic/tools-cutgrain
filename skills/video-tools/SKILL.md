---
name: video-tools
description: Cutgrain is the local video editor and converter formerly called Video Tools. Use its Windows GUI and vt CLI to cut timelines, compose effects, edit captions and sound, render videos and animated maps, convert media, or verify and recover recordings.
---

# Cutgrain

Keep references to AI production outside the video itself, including on-screen text and narration.

Before custom raster composition, check the photographs' embedded ICC profiles. Use Photo Tools' existing sRGB conversion for tagged Adobe RGB or ProPhoto sources, preserving originals and matte registration. Changing RGB mode alone does not transform the color profile.

Fill the delivery canvas with the actual picture. Avoid decorative borders, inset cards, and dark padding. Prefer original, public-domain, CC0, or other no-attribution assets. Keep required credits in the accompanying description or credits file where the license permits it. Check the exact source terms and identity; Wikipedia hosting is not a license.

Find Cutgrain in the `tools-cutgrain` repository under My Programs. The Windows launcher is `Open Cutgrain.cmd`. The terminal command remains `vt`.

Open the Windows editor with `vt gui`. Import from **Project media**, choose a range in **Source**, and add it to **Picture**. Scrub the timeline ruler, split at the playhead, drag a clip edge to trim, and use **Inspector** for speed and transitions. Use **Roll cut** to move a boundary while holding the movie length. Playback rates are constant per clip.

Use **+ Layer** to place video, photo or audio at the playhead. Move or trim layers by dragging on their own rows. **Snap** aligns edits with cuts, markers, and other layers. Right-click a picture layer to change its stack order or add its audio. For the CLI, write picture layers back to front in `overlays` and timed sound in `audio_tracks`. Use `vt inspect`, `vt apply` with keyed `set_timing`, and `vt preview` or `vt render` on the same JSON project.

Use **Inspector → Effects** for manual clip and movie controls. **Advanced recipes** loads starting points and previews a draft before applying it. Agents can use `vt apply` with `roll_cut` or `set_effects` and list templates with `vt effects --print-json`. Live Program shows picture layers and plays clip audio. **Render preview** checks the composed effects and full audio mix.
Use its `bin/vt.cmd` wrapper by absolute path if `vt` is missing from the current PATH. It preserves the caller's working folder. Read `AI_USAGE.md` for the project schema, and use `vt COMMAND --help` for current options. CLI and GUI share the same renderer.

```powershell
vt doctor --print-json
vt effects --print-json
vt transitions --print-json
vt convert input.mov --height 480 --effect retro -o output.mp4 --print-json
vt project a.jpg b.jpg --size square-480 --seconds 3 --folder "C:\Videos\My Movie" --print-json
vt validate "C:\Videos\My Movie\project.json" --print-json
vt render "C:\Videos\My Movie\project.json" --print-json
vt pack existing.json -o "C:\Videos\Portable Movie" --print-json
vt gui
```

For editing work, prefer one folder per project: `project.json`, `PROJECT.md`, `assets/`, `exports/`. `project --folder` and `pack` copy media without removing originals; repeat saves require explicit overwrite and retain the previous manifest as a backup. The GUI's Save project uses the same structure. A managed project's default render destination is its own `exports/` and its saved filename, quality and codec; loose conversions still default to the caller's folder. Give explicit paths for AI jobs.

Use `vt verify recording.mp4 --require-audio --print-json` for complete strict decoding of all video and audio tracks. `vt recover interrupted.mp4 -o NEW.mp4 --require-audio --print-json` preserves the original and recovers only complete units from the supported fragmented-MP4 layout. It verifies the prefix, remuxes, verifies the final output, then publishes without overwrite. Stop recording first. Metadata or listed tracks alone do not prove a readable tail. Recovery has no guarantee before the first complete fragment and does not reconstruct a missing conventional MP4 movie index. Failed work and logs remain under the returned or reported work folder. Read AI_USAGE.md for phases, result fields, and limits.

JSON is the authoritative, readable recipe. Relative media paths resolve against its folder. `clips` are ordered; `start` is seconds in the source, `duration` is seconds on the output timeline, and speed consumes `duration * speed` source seconds. Outgoing transitions overlap clips: movie duration is the sum of clip durations minus overlaps. Last clip has no outgoing overlap. Durations snap to output frames. For exact requested lengths, calculate overlaps first and check `validate` and ffprobe.

Use project-wide or per-clip `effects` objects: preset `none`, `vivid`, `warm`, `cool`, `mono`, `sepia`, `retro`, `vhs`, `dream`, `haunted`, `moonlight`, `faded`; adjustments brightness (-1..1), contrast (.1..3), saturation (0..3), hue (-180..180), grain (0..40), vignette (0..1). Clip effects apply before joining; movie effects apply before picture overlays and captions. No raw FFmpeg filter strings are accepted.

`overlays` accepts local images, transparent PNGs and silent looping videos, with `start`, `end`, `source_start`, `opacity`, `width`, `x`, `y`, `fit`. Width is a fraction of the canvas width. x/y run 0..1 across the available space (left/top to right/bottom). `contain` keeps source proportions; `cover` crops to that width and the canvas height. Captions use `texts`; music has its own start, volume, loop and fades. Retain exact user wording. The still preview is approximate; Render preview shows actual effects, transitions and sound.

Inspect the single `--print-json` stdout object (`exit_code`, `results`, status, files, error); progress is on stderr. Exit 0 means success, 1 failure, 2 invalid arguments/setup, 130 cancellation. Verify finished dimensions, duration, audio and frame count using `vt probe`; inspect extracted frames before delivery. Existing outputs fail by default. `--overwrite` preserves a backup; never replace source media. Cancellation kills the owned FFmpeg process tree and retains work under the user's trash folder.

Use the separate YouTube Tools skill when sources need downloading. Record online asset source URLs inside the project. User media and exports stay out of Git. Do not infer authorization to publish, push, delete files or change unrelated machine settings from a local editing request.


## Reference-style editing (1.2)

If the local checkout contains a private style guide, project documentation, or subject-specific motion and audio notes, read those before recreating an existing video. Inspect a reference export before deciding which effects it contains. Check the original source for baked highlights before using the same footage under a new overlay. Compare shot timing to the approved narration before verifying the encoded interaction.



`vt presets --print-json` lists the measured Impulse Note motion and text-reveal recipes. Set a duration per instance. For a 9-frame optical approximation at 30 fps, use `impulse-light-leak` or `impulse-wrapped-zoom` with `duration:0.3`. Apply it at the appropriate layer and review the composed frames. For a full outline that fades in, set `draw_duration:0` and `fade_in`. Use `impulse-thin-voice` for the measured narrow-band voice effect. Projector/shutter sounds are separate cues.

`vt audio-cuts reviewed.json -o voice.wav --print-json` accepts a multi-source `segments` plan with path, source_start, start, duration, optional volume/audio, and optional linear/equal-power crossfade for an incoming overlap. It preserves deliberate spaces and sample-aligns to 48 kHz. Earlier single-source keep lists remain supported. Consult `AI_USAGE.md` for schemas; compare the stem with source audio before moving the visual timeline.

Clips support normalized `crop` and numeric `keyframes` (time in output clip seconds, zoom 1?8, x/y 0?1, ease linear/smooth/hold). Overlays support crop, keyframes for width/x/y/rotation, alpha fades, a grayscale `mask` with independent `mask_start`, or solid-color `chroma`. Mask and source move together. `blur`, `sharpen`, `rgb_split` extend effects; captions support x and fades. Timed subtitles can be imported with `vt captions corrected.srt --project edit.json -o captioned.json --print-json`; no speech recognition is included.

Use `audio_tracks` for timed voice/SFX: path, source_start, start (timeline), duration, volume, role voice/sfx, audio preset/fades. Clip audio supports the same `audio` settings. Set `music.duck:true`; SFX do not drive ducking. Use sensible levels and review sound, especially transitions.

`vt pauses recording.mp4 -o pauses.json --project tightened.json --print-json` proposes editable quiet-span cuts, without modifying media. Listen for quiet words and intentional pauses. Use `vt pauses voice.wav -o voice-pauses.json` then `vt audio-cuts voice-pauses.json -o voice-edited.wav --print-json` for audio-only work. These are amplitude cuts, not semantic decisions. Apply them before timing captions/other tracks. Retain original ranges and preserve originals.

Optional `scripts/setup-matting.ps1` installs project-only ONNX Runtime/NumPy and explicitly downloads the 15 MB RVM model. Normal rendering never fetches it or uploads footage. `vt matte speaker.mp4 --start 5 --end 9 -o mask.mp4 --print-json` generates a four-second grayscale person mask; attach it to an overlay with source_start 5 and mask_start 0. It does not identify one named person; inspect hair, hands, dark clothing and baked captions. It streams frames and uses CPU, without Torch/CUDA. Keep model provenance/license and partial work. Do not promise perfect matting.

For limited disk space, prefer loose JSON manifests referencing originals in place. Portable saves copy entire source assets, even for short excerpts. Do not package large source trees unnecessarily. No cleanup/deletion is implicit. Current bounds: 128 clips, 256 captions, 32 overlays, 64 audio tracks, plus the existing resolution-times-clip memory bound.


## Fast moves and held explanations (1.3)

Start AI edits with `vt inspect project.json --at 3.4 --print-json`. It reports read-only clip/source/frame spans, overlap windows and active text, outlines, overlays and sounds. Read `HANDOFF.md` for architecture/current state and `docs/FILMCRAFT_REVIEW.md` only when extending its small AI-first backlog. Do not recreate a full Premiere-style UI.

Use per-overlay or per-text `entrance`/`exit` objects (direction, duration, ease) for independent off-screen movement over a continuing background. Shorter duration means faster motion; moves anchor to layer start/end. Use pushleft/pushright/pushup/pushdown for whole-frame pushes. Canvas offset_x/offset_y keyframes can move even a full-width overlay. See AI_USAGE.md for curve choices and the measured reference label timing; .48 seconds snaps to 14 frames at 30 fps.

For a held explanation, split source footage into before/held/resumed clips. The held clip uses freeze_at in source seconds and a separate output duration, speed 1 and silent source audio. Use timed annotations with normalized point paths, trace duration, color/stroke/fill, and separate labels; they stay fixed on the canvas and do not track a moving object. Keep narration independent.


## Guarded AI revisions and composed review (1.4)

For pacing work, label key narration beats in the manifest's `markers` list with `time` in absolute output seconds and a short `label`. Use `vt inspect` to find the chronological index, then `vt preview project.json --marker 7 --width 360 -o beat.mp4 --print-json`. The GUI's **Timeline → Markers and range preview** edits the same markers and previews the same window. See `examples/education/README.md` for the measured carp-pond study and local rebuild.


Check animation in the composed render. Review motion during transitions and inspect the interaction between actors, tools, and surroundings.

For narrated exports, use `vt review-delivery PLAN.json --encoded MOVIE.mp4 -o NEW_REPORT.json --print-json` to decode both complete streams, count the actual frames, correlate selected reference-audio windows, and check listening gaps. See AI_USAGE.md for the plan schema. Its technical pass does not replace picture, wording, motion, or audibility review.


For encoded footage, use `vt review-media current.mp4 --against earlier.mp4 --cut-frame 276 --range 79 85.75 --guide-y .45 -o review --print-json`. It writes frame sheets, optionally guided region measurements, and a paired clip with the current audio. Use `--interval 1` for full-length contact-sheet coverage and `--at` for comparisons on different frame clocks. See the production lessons for details.

Before encoding an animation, export frame-indexed landmark tracks from the scene and use `vt motion-check landmarks.json -o findings.json --print-json` to catch jumps, abrupt opacity, missed contacts or drifting grips. Use `min-opacity` with alpha sampled from the actual actor composite or matte to catch missing limb/handle pixels that contact coordinates cannot detect. Register the landmarks on the real artwork, include the intervening sections, and restrict visibility checks to intended visible intervals. The Storybook example exports its real scoop and sediment trajectory. In Blender, `verify_actors.py` can sample between frames with `steps_per_frame`, check closed-shell `containment`, and require contact at `every_frame`. Inspect the decoded result as well.

For readable portrait narration, use `vt captions speech.srt --project edit.json --style storybook-reading -o captioned.json --print-json` for the larger Cambria Bold treatment. During GUI import choose Storybook large, Storybook, Short video, or Pixel. Check the composed phone-width view over both bright and dark scenes. Keep spoken captions in the lower reading area and put brief object notes beside their targets. Keep separate headings outside the picture on dense captioned shots. Preserve the transcript's wording and timing.

Use `vt focus-plate plate.png --matte foreground.png --radius 7 -o focused.png` to soften a registered far layer around a complete object instead of a circular spot. White keeps the foreground sharp. Use `--softness` with a black-to-white map for graded focus across a continuous surface.


Use `vt frame project.json --at 3.4 -o review.png --print-json` or `vt preview project.json --start 2.8 --end 4.2 -o review.mp4 --print-json` to inspect actual composition and mixed sound. Default review width is 640. The first pass prepares the timeline prefix through the requested end, including transition handles, and skips later clips. Late-time reviews still process earlier material and retain intermediates. Prefer small explicit outputs with loose manifests referencing originals.

`vt presets --print-json` lists four motion recipes. Edge moves keep their duration when a hold grows. Camera recipes expand into numeric keyframes across the current clip, with later stretching explicit. Read AI_USAGE.md for options and the five typed plan operations.

For one instruction, inspect the manifest, copy its manifest_sha256 into a separate plan, then use `vt apply project.json plan.json -o revised.json --dry-run --print-json`. Inspect accepted values/spans, apply with the same output path, and review a composed frame/range. Targets use a collection plus one 1-based index or unique recipe key. A stale hash fails. Clip duration changes move subsequent clips while absolute caption/outline/overlay/audio times need explicit plan edits. set_hold changes an existing clip. Build new before/hold/resume sequences by splitting the recipe deliberately.

Use --in-place only for an intended source-manifest revision. One plan creates one labeled revision and retained backup. `vt restore project.json --backup BACKUP --expected-sha256 CURRENT_HASH --print-json` restores recipe content while backing up the current version. Reinspect for the current hash first. Normal output writes rebase media paths without copying sources. Cutgrain writers share OS locks and atomic manifest publication. Keep exact plan/backup paths from structured results.

## Cut to music

Use `vt rhythm soundtrack.m4a --start SOURCE_IN --duration MOVIE_SECONDS --fps OUTPUT_FPS -o rhythm.json --print-json`. Inspect `hierarchy.events` for bar starts, main beats, measured subdivisions and off-grid attacks. Preserve the measured attack time and the exact `snap_time` on the output frame clock. Use a known BPM and bar start when the suggested pulse or phase needs correction. In **Timeline → Soundtrack rhythm**, compare bass, midrange and high-frequency energy. Select a boundary and transition anchor and align it after review. A roll trim preserves later clip starts and movie length.

Identify the sound that drives each passage before choosing cut frames. Compare `lanes.harmonic` and `lanes.percussive`, or select **Harmonic attacks** and **Percussion attacks** in the editor. Pitched attacks can reflect strings, voices, or other sustained sources. Keep the selected attack times in the project cues and review them against the exact music. The audit reports lane offsets independently from the grid. Validate visible action against the actual encoded picture and soundtrack.

Mark required cuts, continuing effects and holds. Run `vt rhythm-audit project.json --encoded export.mp4 -o audit.json --print-json` or use **Check timing** and **Check the rendered picture** in the editor. Inspect the composed cue windows and step through individual frames in the checked export. Check two files at the same frame rate and length to switch between them at the same output frame. **Focal guides** show the picture center and active positioned effects from the current edit over either paused export. A strong decoded picture change is measurable evidence of timing. Review shot content, movement and sound separately. Use `vt gui --project project.json` to open the saved cut directly.

After **Check timing**, use **Shot pacing** to compare the longest spans between cuts in seconds and beats. A met hold cue marks the span as intentional. Select a row to jump to the shot.

`vt transitions --print-json` lists the shared effects. `glow-cut` uses a warm centered bloom. `aperture-cut` opens a curved band onto the incoming picture. Impact cuts use the earlier midpoint of an odd-length overlap. Use `effects.hue_speed` for a timed color rotation. See **Soundtrack analysis and impact transitions** in `AI_USAGE.md` for the schemas.

Use **Timed video effects** or `effects.accents` for effects on a continuing shot. Clip values start at the clip's first output frame, and movie values use the project clock. `locator-pulse`, `diffraction-flare`, and `shutter-smear` accept `x` and `y` as normalized output coordinates. Set shutter smear's `angle` to the direction of travel in degrees clockwise from right. **Frame echoes** blend actual preceding frames. **Spectral scan** carries a narrow band of split-color light across the picture. **Ink halftone**, **Phosphor monitor**, and **Warm halation** are clip or movie looks. In **Crop & camera movement**, **Punch in** and **Punch out** create short accents at the head of a shot. **Zoom into cut** reaches full scale on the last visible frame. Use **Stock graphic** in the overlay panel or `vt graphic` for timed graphics. Preview the encoded approach, exact cut and new shot.

## Animated maps

Use `vt map-render SCENE.json` for globe flyovers, modern country fills, and sourced historical frontiers. Read `docs/MAPS.md` and the two recipes under `examples/maps/`. Stage the offline terrain and vector cache explicitly with `.venv/Scripts/python.exe scripts/setup-maps.py --output examples/maps/assets/world`. The renderer needs NumPy in that venv. Use `--at` with a PNG output to inspect one frame, `--start` and `--end` for a video range, and `--audio` to add a local scene-timed soundtrack. Geography assets resolve from the scene file. Renders use no network and stream to FFmpeg without frame sequences. Import the MP4 as a regular clip for editing.

Set chapter `frontier` seconds for a border that advances or retreats between sourced geographic snapshots. Keep the intermediate geometry labeled approximate and show routes separately. For generated documentary narration, `docs/MAPS.md` covers the established game-word OpenAI Realtime workflow and the local WAV mix with caption output.
