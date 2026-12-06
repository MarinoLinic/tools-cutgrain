# AI use


Command: `vt`. If PATH is stale, invoke the wrapper by absolute path:

```powershell
.\bin\vt.cmd --help
```

Call the Python entry point directly from the repository with its dependencies installed:

```bash
python -X utf8 vt.py doctor --print-json
```

Use the terminal API for automated jobs; the GUI is for human editing. Always quote local paths containing spaces. Use explicit outputs for AI jobs. Honor the user's destination; loose operations default to the caller's current working directory; managed renders default to their project's exports folder. Source files are preserved. No browser authentication or network download is part of the core converter.

On Windows, `vt gui` opens the desktop editor. In a project, set `clips[].speed` to any number from 0.25 to 4, or use `vt apply` with a `set_timing` operation. The same field drives the desktop Speed control, composed previews, and exports. The Converter uses the same range as `vt convert --speed`. Use consecutive segments for changes of rate within one source shot.

## Operations

```powershell
vt doctor --print-json
vt probe "SOURCE" --print-json
vt convert "SOURCE" -o "OUTPUT.mp4" --height 480 --print-json
vt convert "A.mov" "B.mkv" --format webm -o "OUTPUT_FOLDER" --print-json
vt convert "SOURCE" --start 00:02 --end 00:08 --speed 2 -o "OUTPUT.mp4" --print-json
vt convert "SOURCE" -o "OUTPUT.gif" --width 480 --print-json
vt audio "SOURCE" -o "OUTPUT.mp3" --print-json
vt thumbnail "SOURCE" --at 5 -o "FRAME.png" --print-json
vt validate "PROJECT.json" --print-json
vt render "PROJECT.json" -o "OUTPUT.mp4" --print-json
vt transitions --print-json
```

For portrait films, fill the canvas with the actual scene or footage. Avoid decorative dark beds and inset cards. Prefer original, public-domain, CC0, or other no-attribution sources. Keep required credits in an accompanying description or credits file when the license permits it. Check the exact asset terms and identity.

### Verify and recover a recording

```powershell
vt verify "recording.mp4" --require-audio --print-json
vt recover "interrupted.mp4" -o "recovered.mp4" --require-audio --print-json
```

`verify` reads and decodes every ordinary video and audio track through the end with FFmpeg's strict error handling. It returns `verified` with the decoded video-frame count and audio-sample count for each track. Decoded pixels and samples are counted as a stream, keeping memory bounded. `--require-audio` makes a missing audio track fail. Verification establishes decodability for this decoder; picture correctness, synchronization and audibility still need their own checks. `probe` remains the inexpensive metadata inspection.

`recover` accepts a stopped fragmented MP4 with one `ftyp`, one initialization `moov`, and adjacent `moof`/`mdat` units. It copies through the last complete pair to retained work, strictly decodes that prefix, copy-remuxes it to an ordinary MP4, then strictly decodes all resulting video and audio tracks before atomic publication. It rejects a corrupt complete unit, absent video, absent requested audio, and files without a complete fragment. Metadata or an available stream duration alone is insufficient to pass recovery. A broken final unit can be omitted from this conservative prefix; later units after a damaged interior are outside this command's scope.

Use an explicit new `.mp4` output. Recovery has no overwrite flag and refuses its own source path or an existing destination, including a destination created while recovery runs. It checks that the source identity and size stay unchanged. Stop the recorder before invoking it. Neither the interrupted original nor unpublished work is deleted. Ctrl+C cancels the owned FFmpeg job and retains the work. Success returns `saved`, `recovery.complete_fragments`, retained and discarded byte counts, the final `verification`, and `work_directory`; the same work folder has `recovery.json` after success. The phases identify fragment inspection, prefix copying, full track decoding, finalization, and publication.

This command supports a known fragmented-MP4 layout. A conventional MP4 missing its final movie index needs a different recovery tool. A zero-byte file or an interruption before the first complete fragment has no complete unit for this command to publish.

A failed verify or recover command includes `work_directory` in its JSON result. If the diagnostic `recovery.json` write fails after the verified media was published, the result stays `saved` and includes `receipt_error` so the final file and the diagnostic failure remain clear.

### Verify a narrated export

`vt review-delivery PLAN.json --encoded MOVIE.mp4 -o NEW_REPORT.json --print-json` checks the complete decoded frame count and audio stream, frame rate, optional dimensions, and selected reference-audio windows. It returns exit code 1 for measured violations. Existing reports are preserved. Paths in the plan resolve against the plan folder. The aligned narration stem must use the final timeline clock, including intentional silence.

```json
{
  "version": 1,
  "fps": 24,
  "total_frames": 240,
  "width": 720,
  "height": 1280,
  "voice": "assets/narration.wav",
  "windows": [
    {"label":"opening", "kind":"voice", "start":0.3, "end":1.3},
    {"label":"sound example", "kind":"listen", "start":4.0, "end":5.0}
  ]
}
```

Voice windows use normalized waveform correlation against the voice stem. A window may specify a different `reference` and `reference_start` to check a recording stem, including inside a listening gap. Default minimum correlation is .95. The bounded search is 80 ms and the maximum accepted offset is 12 ms; the plan can set `min_correlation`, `search_ms`, and `max_offset_ms`. The search must exceed the accepted offset.

Listening windows require voice RMS at most .003 and mixed RMS at least .01. Override those with per-window `voice_rms_max` and `encoded_rms_min` when justified by the actual source. A minimum level alone does not identify a sound. Supply `reference` for that comparison. Use 1–64 windows lasting .2–10 seconds within a film of at most 20 minutes. Pick voiced windows with actual speech, since a silent reference cannot establish alignment. This is technical evidence. Review wording, anatomy, movement, mix clarity, and the complete encoded story separately.

`vt COMMAND --help` is the current option reference. Output extension determines format for an explicit filename. Format/codec combinations must be compatible: WebM uses VP9; AVI uses MPEG-4; MP4/MOV/MKV support H.264 or H.265. `--start` and `--end` refer to source time; end is absolute, not duration. Time values accept seconds, MM:SS or HH:MM:SS. Conversion frame dimensions must be even. Quality accepts CRF 0–40. Speed accepts 0.25–4. Volume accepts 0–4. `--dry-run` is available for convert and render and emits `planned`; it does not encode or create a final media file.

Batch conversion continues after individual failures, returns all item results, and exits 1 if any failed. Duplicate output basenames are rejected before starting. Existing outputs fail unless `--overwrite` is explicitly authorized; overwrite retains a backup rather than deleting the old output. Never use an input path as output.

## Animated map clips

Use [map recipes](docs/MAPS.md) for geopolitics, country flyovers, and historical timelines. Keep geographic coordinates and dates tied to source notes. Render an exact PNG or a small video range with `vt map-render SCENE.json --at 6.5 -o frame.png --print-json` or `vt map-render SCENE.json --start 5 --end 8 --width 640 -o range.mp4 --print-json`. A full render accepts a local, scene-timed `--audio` file. Import the output MP4 as an ordinary clip when composing with other footage.

For an authored 3D scene, use the [portable Blender shot renderer](examples/blender/README.md). The saved Blender scene and JSON frame plan produce frame-aligned MP4 shots. Cutgrain assembles them with the normal clip, narration, caption, and marker workflow. The pond example includes an editable .blend and original source scripts.

For an independent series, use the [four-short workflow](examples/blender/shorts/README.md). Give each visible action a shot key, prepare narration before finalizing frame counts, and inspect the action at the actual delivery framing. The timing helper accepts exact, reviewed transcription corrections while keeping the approved WAVs unchanged.

## Result schema

`--print-json` emits exactly one JSON object on stdout. Progress goes to stderr. For example:

```json
{
  "version": "1.4.0",
  "exit_code": 0,
  "cancelled": false,
  "results": [{
    "status": "saved",
    "files": ["C:\\Videos\\movie.mp4"],
    "duration": 10.0,
    "bytes": 1684387,
    "work_directory": "work/JOB",
    "media": {"streams": [], "format": {}, "path": "C:\\Videos\\movie.mp4"}
  }]
}
```

`media` contains actual FFprobe streams and format data; the empty arrays above are abbreviated. File paths are absolute. Saved media have been probed and checked for nonempty streams and expected duration. `planned` means no final media exists. `failed` includes an `error` and no published file for that item. `cancelled` means work files may remain but the job did not finish normally. `valid`, `ready`, and `inspected` are read/validation statuses. Project creation has `saved`, files and planned timeline duration, but no encoded media.

Exit codes: 0 success, 1 job/validation failure, 2 argparse or missing-runtime diagnosis, 130 cancellation. Argparse errors happen before a JSON summary is available. Inspect both process exit code and each result. Probe and visually review an actual render before claiming its content is correct. Cutgrain does not download sources or verify publication rights.

## Project JSON

Relative media paths resolve against the manifest's directory. Do not concatenate FFmpeg commands yourself; use the project format and shared engine.

```json
{
  "version": 1,
  "canvas": {"width": 480, "height": 854, "fps": 30, "fit": "cover"},
  "clips": [
    {"path": "photos/first.jpg", "duration": 3, "motion": "zoom-in",
     "transition": {"type": "circleopen", "duration": 0.5}},
    {"path": "clips/second.mp4", "start": 2, "duration": 3, "speed": 1,
     "volume": 0.4, "fit": "contain", "transition": {"type": "cut"}}
  ],
  "texts": [{"text": "Hello 💔", "start": 0, "end": 5.5,
             "size": 34, "y": 0.5, "width": 0.88, "color": "#ffffff", "box": false}],
  "music": {"path": "song.mp3", "start": 0, "volume": 0.65,
            "fade_in": 0.15, "fade_out": 0.5, "loop": true}
}
```

This produces 5.5 seconds. Clip duration is output timeline time; source consumption is duration times speed. Transition overlap is subtracted from total. It belongs to the outgoing clip; the final clip has no transition. Incoming plus outgoing overlap must be less than that clip's duration. An image's motion choices are none, zoom-in or zoom-out. A clip's volume can be zero to mute its original audio. Text `y` is vertical center as a fraction of height. Text is auto-wrapped and reduced if needed to fit. Text times use output timeline time; omit end to last until the movie ends.

Limits are 128 clips, 256 text overlays, 32 image/video overlays, 64 timed audio tracks, even dimensions from 64 through 3840, and fps from 1 through 60. When width times height times clip count exceeds 64 million, the renderer stages lossless groups divided at straight cuts and composes the result on a shared frame and sample clock. A continuous run of overlapping transitions must fit within the same budget. Intermediate files stay available for diagnosis.

For music retrieval, use the existing `youtube_tools` program, not a new downloader. Read its `AI_USAGE.md`, download to an explicit assets folder, then reference its reported saved path in the Cutgrain manifest.

The HTTP API is internal to the GUI and uses an ephemeral loopback session. Automation should use the stable CLI and JSON format.

## Soundtrack analysis and impact transitions

Analyze the same source range used by the project's `music` object. `--start` and optional `--end` are source times. `--offset` places the analysis on the output timeline. `--duration` sets the analyzed timeline span from that offset. `--loop` requires an explicit duration. When a nonlooping selection ends early, the rest of that span is silent. The maximum span is ten minutes per analysis.

```powershell
vt rhythm soundtrack.m4a --start 17.454545 --duration 30.541667 --fps 24 -o rhythm.json --print-json
vt rhythm soundtrack.wav --duration 60 --fps 30 --bpm 150 --downbeat 26.838 --beats-per-bar 4 --print-json
vt rhythm-audit project.json --encoded exports/movie.mp4 -o cue-check.json --print-json
vt inspect project.json --print-json
vt preview project.json --start 7.8 --end 9.9 -o drop-review.mp4 --print-json
vt gui --project project.json
```

`rhythm` reports `tempo_bpm`, `confidence`, plausible `alternate_tempos_bpm`, `beats`, `onsets`, and the waveform. Each beat or onset has `time` on the output timeline, `source_time`, a suggested zero-based `frame`, its exact `snap_time`, and normalized `strength`. Compare the visual event with the measured time before deciding how many frames to lead or follow. A missing steady tempo yields `tempo_bpm:null` and an empty `beats` list. `onsets` still lists detected attacks. Sensitivity defaults to `.5` on a `0…1` scale. Source-time estimates on compressed loops can differ from the decoded clock because of codec padding.

`hierarchy` reports `pulse_bpm`, `beats_per_bar`, `phase`, and `events` with `kind` values `downbeat`, `beat`, `subbeat`, and `syncopation` (off-grid attack). Spectral recurrence can identify a faster pulse when the weighted attack tracker follows half time. The bar phase is an estimate, and `rhythm_grid` in the project can provide a known `bpm`, `downbeat` on the output clock, and `beats_per_bar`. `grid_time` preserves the estimated or anchored pulse. `attack_time` is a nearby measured attack when one was found. For a cut, choose which time matches the intended motion. An inferred pulse can occur between attacks.

`waveform.peaks` is a peak envelope with `start` and `step` in seconds. Longer analyses also return `waveform.detail` with 10 ms blocks. `band_waveforms` offers independently scaled bass, midrange, and high-frequency energy plots with up to 20 ms detail. The editor plays a separate trimmed soundtrack audition. Render a composed preview to hear the actual project mix, including fades, other tracks, and any ducking.

In **Timeline → Soundtrack rhythm**, choose an event type, select the outgoing clip boundary, and choose the start, midpoint, or end of its overlap. **Find nearest** moves the playhead, and **Use measured attack** can move from the pulse to its nearby transient. **Align to playhead** rolls the boundary. The two adjacent durations move in opposite directions. The trim preserves runtime, later cuts, the incoming source end, and the incoming shot's movie-time effects. A roll that would remove part of a timed effect asks for a different cut position. The edit requires source handles and stretches adjacent camera keyframes to the adjusted clip lengths. **Preview cut** renders the shared composition.

**Mark a cue** records what the editor wants at a musical moment. An ordinary marker contains `time` and `label`. Add a `rhythm` object to request a `cut`, `accent`, or `hold`. `offset_frames` sets a deliberate lead (negative) or lag (positive). `tolerance_frames` defaults to one. An accent can check its `start` or the `peak` of an effect pulse. The light sweep's peak is its center crossing. A hold checks that its full tolerance interval is free of cuts and overlaps. Example marker for a picture change one frame before a measured accent:

```json
{"time": 9.069, "label": "Reveal on the pickup", "rhythm": {"action": "cut", "offset_frames": -1, "tolerance_frames": 0}}
```

**Check timing** and `vt rhythm-audit` compare the same frame-aligned edit with marked cues. A cut with an overlap is evaluated at its earlier midpoint. Unmarked subbeats are optional. Click a cue and use **Preview cue** to inspect its surrounding picture and sound. **Check the rendered picture** or `--encoded` decodes the entire export and compares local grayscale changes. It flags nearby or subtle changes for visual review. Open the checked file at the playhead and step by one frame to compare either side. Check an earlier export and then a newer file with the same frame count and rate to switch between them at the same frame. The editor and audit use zero-based frames. `vt review-media --cut-frame` uses one-based frame numbers. Audio mix fidelity needs its own check.

`lanes.harmonic` and `lanes.percussive` carry measured events and attack envelopes alongside the grid. Their separate spectral estimates follow sustained pitches and short broadband transients from the same stereo mix. Strength is normalized within the lane and passage. The pitched lane can pick up strings, voices, and other harmonic sources. Select the appropriate event view before using **Find nearest**, then mark the attack for the specific action. `rhythm-audit` gives each cut a measured event, signed milliseconds and signed frames for each available lane. Its exact-frame and within-one-frame counts describe proximity. Check marked intentions and the decoded picture separately.

Turn on **Focal guides** in the paused range player to see the picture center and the current edit's active positioned effects. The guides stay in place while switching between checked exports at the same frame. The readout gives coordinates as percentages from the left and top of the output picture.

**Shot pacing** appears after **Check timing**. It reports the median shot length and ranks the spans between cut and transition anchors from longest to shortest. A span containing a met hold cue is marked **Planned hold**. Select any row to move to that frame. The JSON report has the same spans under `pacing.shots`.

These outgoing `transition.type` presets include a default overlap. For an impact with a discrete picture change, an odd-length overlap uses its earlier middle frame.

| Transition | Default at 24 fps | Visible action |
| --- | --- | --- |
| `flash-cut` | 4 frames | Near-white impact frame with a short zoom-smear rise and release |
| `glow-cut` | 4 frames | Warm bloom centered in the picture, with readable surrounding detail |
| `aperture-cut` | 6 frames | A curved band opens onto the incoming picture on the impact, then clears the edges |
| `negative-flash` | 1 frame | One inverted incoming frame at the impact |
| `radial-whip` | 8 frames | Zoom trails on both sides of the picture change |
| `negative-whip` | 8 frames | One desaturated negative anticipation frame followed by a zoom whip |
| `whip-left`, `whip-right` | 5 frames | Horizontal blur and reflected edges during the move |
| `rgb-tear` | 16 frames | Clean approach followed by eight visible incoming frames of displaced strips and color separation |
| `black-stutter` | 6 frames | Brief black frames on the approach and release around the picture change |
| `layered-dissolve` | 6 frames | The new interior appears first while the outgoing edges and foreground linger |

Omit `transition.duration` to use the preset timing at the project's frame rate. Set it in output seconds to change the overlap. Eight frames at 24 fps take `0.3333333333333333` seconds. One-frame overlaps are available. Keep room for each clip's incoming and outgoing transitions. To cycle color, set `effects.hue_speed` in degrees per output second (`-720…720`). A value of `-480` completes a rotation in three quarters of a second. `effects.hue` sets its starting angle. Converter calls can use `--hue-speed`.

**Picture & video overlays → Stock graphic** inserts editable layers using preset timing, the selected clip start, or the paused soundtrack playhead. Letterbox opening starts with both bars visible and opens from the selected placement. Its bars cover one-sixth of the height each on a 16:9 canvas. **Exposure scan line** adds both a warm veil and the line with its measured height changes. **White exposure frame**, **Amber flare**, and **Starburst** place short accents on the output frame clock. **Prismatic ring** places an animated alpha layer over the continuing picture for eleven frames at 24 fps. Use the overlay controls to adjust its opacity, size, or position. `vt graphic` returns objects for `overlays`. Portable saves copy the graphics as normal assets.

Overlay intervals include `start` and stop before `end`. To show a graphic for one frame at 24 fps, use `start: 563/24` and `end: 564/24` as numbers in your recipe builder. The same frames appear in `vt inspect`, composed reviews, and exports.

```powershell
vt graphic scan-line --at 23.333333 --duration 30.541667 --fps 24 --print-json
vt graphic white-tick --at 22.625 --duration 30.541667 --fps 24 --print-json
vt graphic prismatic-ring --at 13.083333 --duration 30.541667 --fps 24 --print-json
vt transitions --print-json
```

[The ring source script](scripts/make-prismatic-ring.py) regenerates the animated asset. Run `.venv/Scripts/python.exe scripts/make-prismatic-ring.py OUTPUT.mov` with a new output path.

### Timed video effects inside a shot

Use `effects.accents` on a clip or at the project root. Clip values use output seconds from that clip's first frame, including its incoming transition handle. Movie values use absolute output seconds. Each group holds up to 32 effects. Start and duration snap to frames, and the entire effect must fit its owning clip or movie. Duration can reach eight seconds. Strength is `0…1`. Effects stack in list order.

```json
{
  "effects": {
    "accents": [
      {"type": "rgb-pulse", "start": 0.5, "duration": 0.375, "strength": 0.78},
      {"type": "locator-pulse", "start": 1.0, "duration": 0.25, "strength": 0.85, "x": 0.5952, "y": 0.515}
    ]
  }
}
```

`radial-pulse` zooms and blurs the continuing picture with a quick attack and softer release. `rgb-pulse` displaces horizontal strips and separates colors, strongest in the upper and middle image. `exposure-pulse` lifts highlights through a short swell while keeping shadows defined. `hue-cycle` rotates color through one negative turn at full strength and restores the input hue at its last frame. Use **Timed video effects** in **Clip effects & color** or **Movie effects** to place and edit them. `vt effects` lists the default settings. `vt inspect` lists absolute output frames in `effect_accents` and identifies active effects in a selected frame.

`film-burn` casts a warm, uneven light across the frame. `edge-glow` colors the picture's strongest edges. `signal-lock` briefly offsets interlaced bands and color channels. `ghost-trail` mixes the preceding three frames with the current one inside its scheduled span. `spectral-scan` moves a narrow band of split-color light over midtones and highlights. `locator-pulse` draws expanding rings and `diffraction-flare` adds six long and two short rays. Both accept `x` and `y` from `0` to `1`, defaulting to `.5` at the picture center. The editor displays their positions in percent. These are output coordinates after framing and crop.

`shutter-smear` uses the same position fields to concentrate a short blur around a moving subject. Set `angle` from `-180` to `180` clockwise from rightward travel. The samples trail opposite that direction. The editor shows the angle with the active focal guide. Use a separately rendered transparent layer when the subject and its background need different subframe exposures.

Set `export.audio_bitrate` to a whole number from `96` to `320` kbps for AAC in MP4, MOV, or MKV. The default is `192`. This setting round-trips through the editor and portable saves. The timed-effect options operate on picture independently of audio.

## Portable projects and effects (1.1)

`vt project INPUTS --folder FOLDER` creates `project.json`, `PROJECT.md`, `assets/`, `exports/`. `vt pack SOURCE.json -o FOLDER` packages an existing project. Copies are content-addressed and deduplicated; originals are preserved. Repeat saves fail without `--overwrite`, which keeps a manifest backup. Relative paths remain portable when moving the whole folder. The GUI Save project uses the same operation.

Set `managed: true` for default exports beside the manifest, under `exports/`. `export` saves `filename` (a filename, no directories), `quality` (integer CRF 0–40), and `codec` (h264, h265, vp9). `render --format`, `--quality`, `--codec`, and `-o` override those defaults. For WebM choose vp9; use h264 for MP4 compatibility.

Project-wide and per-clip `effects` have the same schema:

```json
{"preset":"retro","brightness":0,"contrast":1,"saturation":1,"hue":0,"grain":0,"vignette":0}
```

The `screen-print` look screens luminance into tinted ink dots. `phosphor` grades the image into a green monitor with fine scan modulation. `halation` scatters warm light from the brightest source pixels into nearby detail. Adjustments apply after the preset. `vt effects --print-json` lists the complete presets and adjustment ranges. Converter accepts `--effect`, `--brightness`, `--contrast`, `--saturation`, `--hue`, `--grain`, `--vignette`. Raw FFmpeg expressions are not accepted.

Clip effects run before joining; project effects after joining; asset overlays before captions. Up to 32 `overlays` can reference local images, transparent PNGs or videos:

```json
{"path":"assets/border.png","start":0,"end":15,"source_start":0,"opacity":0.5,"width":1,"x":0,"y":0,"fit":"contain"}
```

Overlay times refer to the output timeline; omit end to last to movie end. Videos loop silently from source_start. Opacity, width and x/y are fractions: opacity 0..1, width .02..1 of canvas width, positions 0..1 across available space (left/top to right/bottom). `contain` keeps proportions; `cover` crops to the selected width and full canvas height. Overlay audio is ignored. Retain exact user captions. Readable source names may be saved as `name` on media records.

For several simultaneous picture layers, put entries in the `overlays` array from back to front. Give every layer independent output times in seconds. A following layer can overlap an earlier one.

```json
{"overlays":[
  {"key":"cutaway","path":"assets/cutaway.mp4","start":1,"end":5,"source_start":0.5,"width":0.45,"x":1,"y":0},
  {"key":"border","path":"assets/border.png","start":2.5,"end":5,"width":1,"opacity":0.8}
]}
```

In the desktop timeline, these entries appear in separate rows with the front layer higher. Use `vt inspect PROJECT.json --at 3 --print-json` to see which layers are active, then `vt preview` or `vt render` to check the composition. Use `vt apply` with `set_timing` and the layer’s key to retime it in a guarded revision.

## Narrated edits, animation and masks (1.2)


Clips accept a normalized source `crop` (`x`, `y`, `width`, `height`, all fractions; rectangle must stay inside the source), applied before fitting, and `keyframes`:

```json
{"keyframes":[
  {"time":0,"zoom":1,"x":0.5,"y":0.5,"ease":"smooth"},
  {"time":2,"zoom":1.4,"x":0.7,"y":0.4},
  {"time":3,"zoom":1.2,"x":0.5,"y":0.5}
]}
```

Times are seconds in that clip's **output** timeline, independent of source trim/speed. Zoom is 1–8. x/y are 0–1 over the available cropped area, rather than raw pixel coordinates. Points must be strictly increasing and lie within clip duration. A point's `ease` controls movement until the next point: `linear`, `smooth` (smoothstep), or `hold`. Missing values inherit from the previous point; omitted initial values use centered/no-zoom defaults. At most 64 points per clip/overlay. Clip keyframes override the old still-picture motion preset. They apply to videos as well as pictures.

Overlays accept the same source `crop`, static `rotation` in degrees (-360–360), `fade_in`/`fade_out` in seconds, and keyframes for `width`, `x`, `y`, `rotation`. Keyframe times start at **overlay start**, not movie start. Width remains .02–1 of canvas width. Rotation uses a transparent bounding square, so x/y refer to that square when rotation is enabled. Texts accept `x` (horizontal center, default .5), `fade_in`, `fade_out`; text is clamped to remain in the canvas. Captions are composed into one VFR PNG stream to avoid holding hundreds of full-canvas inputs open.

Masks: `overlay.mask` is a local grayscale image or video, white foreground and black transparent. `mask_start` defaults to `source_start`; set it to zero for a mask generated from a trimmed source range. The mask must cover the selected overlay duration. Its size is matched to the source before crop/scale/rotation. Mask, picture and movement travel together. Existing image/video alpha is supported when no separate mask is attached. Simple keying accepts `chroma: {"color":"#00ff00","similarity":0.12,"blend":0.05}`. This is a solid-color key, not person recognition.

Effects add `blur` (0–10), `sharpen` (0–2) and `rgb_split` (0–20 pixels). CLI converter flags are `--blur`, `--sharpen`, `--rgb-split`. `hblur`, `smoothright`, `smoothup`, `smoothdown`, `squeezeh`, `squeezev` extend the transition registry. Adobe VR leaks and Mobius Zoom are not reproduced exactly.

### Audio

When a voice-generation API is available, use it by default for generated narration. The established [OpenAI Realtime workflow](docs/MAPS.md#rebuild-the-narrated-mongol-empire-film) uses the configured credential runner and saves separate WAV takes and transcript receipts. Check the spoken wording and use the rendered audio clock to place captions and visual cues. Offline projects can use approved WAV recordings or local speech synthesis. The [pond remake](examples/education/README.md) shows the full narration, word timing, and render workflow.

For a literal reading, retain repetitions and fillers in the approved script. `scripts/make-map-voice.mjs` identifies the script as quoted narration so rhetorical questions are read aloud. Match the receipt to the script, then transcribe the actual WAV. Recheck ambiguous words in a short excerpt before accepting a take. The [original-wording Blender editions](examples/blender/shorts/README.md#compare-the-original-narration-editions) retain the published narration and separate the original scripts from the recording and edit.

Clip audio accepts `audio: {"preset":"voice","fade_in":0.01,"fade_out":0.02}`. Preset `none` preserves the original; `voice` applies high/low-pass filtering, mild FFT noise reduction and compression. It is not source separation or a guarantee of restored speech. Fades are in output clip time after speed adjustment.

Use up to 64 `audio_tracks` for independently placed narration and effects. Their timing can overlap:

```json
{"audio_tracks":[
  {"path":"voice.wav","source_start":2,"start":0,"duration":10,"volume":1,
   "role":"voice","audio":{"preset":"voice","fade_in":0.01,"fade_out":0.02}},
  {"path":"shutter.mp3","source_start":0,"start":3.9,"duration":0.3,"volume":0.5,"role":"sfx"}
]}
```

`start` is output timeline time; `source_start` is the trim into the audio file. Duration is explicit and must fit the source and remaining timeline. Tracks are trimmed, faded, delayed and mixed at 48 kHz. Overlay videos remain silent: add their audio separately as a voice track when needed. Set `music.duck: true` to reduce music in response to source-clip audio plus voice tracks. SFX are mixed afterward and do not drive ducking. Continuous noise or music already baked into source audio can also trigger ducking. The final mix has a limiter; loud competing tracks still need deliberate gain adjustment.

### Pause plans and subtitles

```powershell
vt pauses recording.mp4 --threshold -38 --minimum 0.45 --padding 0.12 -o pauses.json --project tightened.json --print-json
vt render tightened.json -o preview.mp4 --quality 26 --print-json
vt pauses voice.wav -o voice-pauses.json --print-json
vt audio-cuts voice-pauses.json -o voice-edited.wav --print-json
vt captions corrected.srt --project edit.json -o captioned.json --print-json
```

Pause analysis uses FFmpeg amplitude-based silence detection. It saves original source-time `silences` and editable `keep` ranges; it does not modify media. `--start`/`--end` restrict analysis. Padding retains speech-edge space. Inspect/listen before rendering: quiet speech, breaths and intentional pauses are not reliably distinguishable by amplitude. Video projects use the same source ranges for video and audio and frame-aligned output durations, with 5 ms audio fades at cuts. Audio-only sources use `audio-cuts`, not `--project`. Audio plans resolve a relative source path against the plan folder. GUI pause application is restricted to one recording before adding captions, overlays, music or timed sounds, avoiding silent retiming of existing edits. More than 128 proposed video segments need batching or manual consolidation.

`captions` imports timed SRT or basic WebVTT, preserving cue text apart from stripping markup, into a new project. It does not recognize speech, proofread captions, import VTT positioning/styles or create karaoke highlighting. The GUI accepts pasted SRT/VTT. Up to 256 captions; timing must fit the project. Correct automatic YouTube captions before using them publicly.

Use `vt captions lesson.srt --project lesson.json --style storybook-reading -o lesson-captioned.json --print-json` to import editable portrait captions. The choices are `storybook`, `storybook-reading`, `short-bold`, and `pixel`. The editor calls the Cambria Bold preset **Storybook large**. Each cue keeps its text and timing. Adjust `size`, `color`, `x`, `y`, `width`, `fade_in`, and `entrance` as needed. Preset fields include `font_face` (`story-serif`, `reading-serif`, `caption-sans`, `pixel-mono`), `stroke_color` (`#RRGGBB`), `stroke_ratio` (relative to the text size), and `balance_lines` (boolean). The renderer uses the installed Windows faces where available. Verify with the composed preview at the delivered aspect ratio.

### Check authored motion before encoding

`vt motion-check landmarks.json -o findings.json --print-json` reads named tracks with one sample per output frame. A sample is `{"frame":82,"point":[375,655],"opacity":1}`. Tracks can use 2D or 3D coordinates with consistent units. Checks use `track`, inclusive `first` and `last` frame ordinals, and a numeric `limit`.

| Kind | What it checks |
| --- | --- |
| `step` | Maximum consecutive displacement. Useful for a jump across a cut. |
| `contact` | Separation from a named `reference` track. Use `every_frame:true` for a continuous grip. The default checks the closest approach. |
| `fall` | Per-frame upward reversal in screen or artwork coordinates, where Y increases downward. Set `minimum_drop` to verify total descent. |
| `fade` | Sudden opacity increases during a fade. Optionally set `end_opacity`. |
| `opacity-step` | Maximum opacity change per frame in either direction. |
| `min-opacity` | Minimum measured opacity throughout the inclusive span. Requires explicit `opacity` values and a `limit` from 0 to 1. Use actual composited actor/matte alpha at registered limb, cable, or handle landmarks. |

The report identifies offending frames and the command returns exit code 1 for violations. Export landmarks from the actual scene evaluation and then use `review-media` on the named frame windows. The [Storybook track exporter](examples/blender/pond/integrated/storybook_motion.py) checks the hand, mud release and landing, sediment across a cue boundary, and moving annotation leaders.

A contact point can stay planted while the cutout omits the leg above it. Use `min-opacity` alongside contact checks to measure the actual drawn part. Record where opacity was sampled, such as the composited actor before foreground occlusion or the final camera matte. Do not substitute a declared constant 1 for measured alpha. Restrict checks to intervals where that part should exist or remain visible, then inspect the encoded joint and complete attachment.

For a painted scene, use `vt focus-plate canopy.png --matte leaf-and-branch.png --radius 7 -o canopy-focus.png --print-json`. The matte should have the same pixel geometry as the original. Its white areas keep the complete foreground object sharp and black marks the far plane. To apply measured softness across a continuous surface, use `--softness depth-softness.png`, where black remains sharp and white receives the full radius. Compose the actors after the focus pass. Keep the original plate and maps with the project.

### Optional local person matting

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup-matting.ps1
vt matte speaker.mp4 --start 5 --end 9 --height 480 --fps 30 -o speaker-mask.mp4 --print-json
```

Setup installs NumPy/ONNX Runtime **only in this project's venv** and explicitly downloads the approximately 15 MB RVM MobileNetV3 FP32 model to ignored `.local/models`. The optional environment snapshot is `requirements-matting.lock.txt`; the ordinary core setup still uses only Pillow. Setup contacts package/model hosts; normal rendering and matting run locally without uploads or model downloads. It uses verified HTTPS (Windows curl uses the OS certificate store), leaves partial files for diagnosis, records the model source/hash/license beside it, and refuses unexpected downloads over 25 MB. RVM's upstream model is GPL-3.0; see its saved provenance before redistributing models.

`matte` streams frames sequentially through recurrent RVM inference on CPU and writes a compact grayscale H.264 mask. It does not save a PNG per frame or require Torch/CUDA. Source pixels remain in the original video. For the command above use `source_start:5`, `mask_start:0`, and a four-second overlay. Use the same mask/output fps for predictable edges. No named-person identification is provided; multiple people may remain. Dark clothing/backgrounds, occlusion, motion blur and baked captions can produce imperfect edges. Inspect the actual composite; higher source quality matters more than upscaling a low-resolution YouTube copy. Cancellation terminates the owned decode/encode processes and retains partial work.

For low disk usage, keep loose manifests referencing originals and small explicit outputs under trash during review. `pack`/GUI Save project copy entire referenced assets, including audio and masks; a short excerpt of a large source still copies the whole source. The renderer retains intermediates and never removes them automatically. Do not package the 2.84 GB supplied source tree unnecessarily.

## Frame inspection, fast movement and held highlights (1.3)

Start AI edits with `vt inspect PROJECT.json --at 3.4 --print-json`. This read-only query validates the recipe and reports clip source/output spans, exact output-frame indexes/counts, transition windows, layers and sounds. `at` lists active objects by 1-based index; frame indexes begin at zero. It selects the displayed frame at or before the requested time. End boundaries are exclusive; asking at movie end returns `outside:true`. Held clips report one source time instead of source consumption. `manifest_sha256` identifies the exact inspected file for future revision guards. Inspection does not probe source streams, encode, modify a manifest or copy assets. `validate` remains the normalized schema view. See `docs/FILMCRAFT_REVIEW.md` for the source inspiration and future scope.

`pushleft`, `pushright`, `pushup`, `pushdown` move whole frames. Their outgoing transition accepts an `ease` value, default `fast`; its `duration` still controls overlap and audio crossfade. Shorter duration means faster movement, independent of clip playback speed. Native transitions keep their existing FFmpeg curves; the new `ease` field controls the Push family. GUI time presets are conveniences, not fixed speeds. All durations snap to output frames.

An overlay or text can move independently of the background:

```json
{"path":"picture.png","start":0,"end":3,"width":0.4,"x":0.5,"y":0.2,
 "entrance":{"type":"left","duration":0.2,"ease":"ease-out"},
 "exit":{"type":"right","duration":0.48,"ease":"ease-in"}}
```

`entrance.type` means enter **from** that edge; `exit.type` means leave **toward** that edge. Types: none, left, right, top, bottom. The moves last at least one output frame, must fit the layer duration, and may not overlap. They anchor to layer start/end, so lengthening a hold preserves movement speed. Easing choices: `linear`, `smooth`, `fast` (cubic fast middle), `ease-in`, `ease-out`, `reference-in`, `reference-out`. Reference curves reproduce measured samples of the original ELYTRON/COLEOPTERA label change, not all Adobe easing. Use about .20 seconds for that entry and .267 seconds for that exit at 30 fps. Saved Premiere transform examples also span approximately .16–1.03 seconds; choose the move that fits the actual shot. No motion blur is automatically added.

Overlay `offset_x`/`offset_y`, also accepted in numeric keyframes, translate by canvas widths/heights (-4–4). This is separate from alignment x/y and works even for a full-width overlay. Fixed entrance/exit motion also works at full width. Text movement travels with its rasterized glyphs and backing; its x/y defaults retain the old positioning semantics.

### Hold a frame, highlight parts, resume

```json
{"clips":[
  {"path":"beetle.mp4","start":0,"duration":2,"transition":{"type":"cut"}},
  {"path":"beetle.mp4","freeze_at":2,"duration":3,"transition":{"type":"cut"}},
  {"path":"beetle.mp4","start":2,"duration":1,"transition":{"type":"cut"}}
],"annotations":[
  {"name":"wing cover","points":[[0.42,0.36],[0.54,0.52],[0.52,0.54],[0.43,0.40]],
   "start":2.1,"end":4.9,"draw_duration":0.3,"fade_out":0.1,
   "color":"#ffffff","stroke":0.003,"closed":true,"opacity":1,"fill_opacity":0.08}
]}
```

This example shows the new fields; add a canvas and any desired separate voice track. `freeze_at` is absolute source seconds. The held clip's `duration` is output time, speed must be 1, and its source audio is silent. Use a separate `audio_tracks` narration track to keep the explanation continuous. A held clip can still have camera zoom/pan. For still images no freeze field is needed. Resuming from the same source time is continuous only when that source is clean; the supplied `Elytra.mp4` already contains annotations, so the local reconstruction deliberately skips its baked section.

`annotations` allows 64 outlines of 2–512 normalized canvas `[x,y]` points. `start`/`end` use output time; `draw_duration` controls progressive tracing, with zero showing the complete line immediately. Stroke is a fraction of canvas width (.0005–.05), color is #RRGGBB, opacity/fill_opacity are 0–1, and `closed` defaults true. The translucent fill appears after the trace completes. Layer order is picture, asset overlays, outlines, then captions. Paths stay fixed on the output canvas and are intended for held footage; there is no automatic tracking. The GUI captures a freehand mouse/touch path on the preview and retains it through save/reopen. Retiming an already assembled edit remains deliberate.

Native frame-level checks uncovered that MKV's millisecond timestamps can repeat or skip fast caption frames. The engine now restores a common output-frame clock before composition. Preserve that normalization when changing the renderer; duration-only tests do not catch this failure.

For a 15-second, 30-fps, ten-picture slideshow: ten 1.8-second clips minus nine 10-frame (1/3 second) overlaps equals 15 seconds and 450 frames. `square-480` is exactly 480 × 480; do not substitute portrait or conventional widescreen 480p. Validate, render, probe, fully decode, and inspect representative frames before delivery.


## Guarded AI edits and composed review (1.4)

Use optional `"markers": [{"time": 53.5, "label": "The dawn oxygen dip"}]` to name points on the output timeline. A project can hold up to 128 markers. Labels are trimmed to 1–120 characters, and times run from zero to before the movie end. `vt inspect` reports chronological one-based indexes and the output frame at or before each time. Markers use absolute timeline seconds. If you shorten the edit past a marker, move or remove it before saving.

```powershell
vt preview PROJECT.json --marker 7 --width 360 -o beat.mp4 --print-json
```

Marker preview begins 1.5 seconds before the marker and ends 3.5 seconds after it, clamped to the movie and aligned to frames. Read `selection` for exact output times and `review.marker` for the selected marker. For a custom range use `--start` and `--end`. The GUI uses the same composed range renderer under **Timeline → Markers and range preview**. Its range player shows the absolute timeline time and supports frame steps with the scrubber's arrow keys.

Use the shared renderer to review the actual composition, including transitions, holds, outlines, captions, overlays, narration and music.

```powershell
vt frame edit.json --at 3.4 --width 640 -o review.png --print-json
vt preview edit.json --start 2.8 --end 4.2 --width 640 -o review.mp4 --print-json
vt presets --print-json
```

`frame` writes one PNG at the output frame at or before `--at`. `preview` writes an H.264/AAC MP4. Start rounds down to the displayed frame and end rounds to the nearest frame, exclusive. The result reports the accepted frame window. Outputs default to `<project>-frame.png` or `<project>-preview.mp4` in the caller's folder. Use even widths from 64 through 3840. The default is 640 pixels wide, capped at the original canvas size, with even dimensions and a 64-pixel minimum. Text scales with the review canvas. Existing outputs require explicit overwrite and retain a backup. Both commands accept `--dry-run`.

The recipe and sources stay unchanged. This first implementation prepares the timeline prefix through the requested end, plus incoming transition handles, then trims the composed result. It skips later clips and future layers. A late frame still processes preceding clips and retains intermediates under trash. This preserves the original motion, fade and audio clocks, but a late review can take time and disk space. Start with a short early range or small width when possible. Full-episode rendering continues through `vt render`.

### Named movement recipes

| Preset | Target | Expanded movement |
|---|---|---|
| `label-enter-left` | Text or overlay | Enter from the left in .20 seconds with the measured entry curve |
| `label-exit-right` | Text or overlay | Exit toward the right in 8/30 seconds with the measured exit curve |
| `picture-slide-left` | Overlay | Enter from the right and exit left, .48 seconds each |
| `camera-zoom-in` | Clip | Smooth centered zoom from 1 to 1.25 across the current clip |
| `beat-punch-in`, `beat-punch-out` | Clip | Attack in .10 seconds, settle over .16 seconds, clamp both to short clips |
| `zoom-into-cut` | Clip | Hold at 1, then accelerate to 1.18 over the final .20 seconds, reaching full scale on the last displayed frame |

For `apply_preset`, edge moves accept `duration`, and `camera-zoom-in` accepts `zoom`. Punch recipes accept `zoom`, `attack`, `release`, `x`, and `y`. `zoom-into-cut` accepts `zoom`, `duration`, `fps` (30 by default), `x`, and `y`. Pass the project's frame rate. Camera presets replace previous camera motion and expand into editable numeric keyframes. Later duration changes retain keyframe times with `motion:"preserve"` or rescale them with `motion:"stretch"`. Reapply `zoom-into-cut` after retiming if it needs to reach the new clip edge. Entry and exit animations keep their own movement durations when the layer is extended.

### One validated plan per instruction

Inspect the current manifest and copy its `manifest_sha256` into the plan. Targets use a collection plus exactly one 1-based `index` or a unique explicit `key` stored on the recipe object. Missing or ambiguous keys fail. Clip keys survive GUI save/reopen.

```json
{
  "version": 1,
  "expected_sha256": "REPLACE_WITH_64_HEX_CHARACTERS_FROM_INSPECT",
  "label": "Extend the wing-cover explanation and speed up its label",
  "operations": [
    {"op":"set_hold","target":{"collection":"clips","index":2},
     "freeze_at":2,"duration":4},
    {"op":"apply_preset","target":{"collection":"texts","key":"wing-label"},
     "preset":"label-exit-right","options":{"duration":0.2}},
    {"op":"set_timing","target":{"collection":"texts","key":"wing-label"},
     "values":{"end":6}},
    {"op":"add_annotation","value":{"name":"wing cover",
     "points":[[0.42,0.36],[0.54,0.52],[0.52,0.54]],
     "start":2,"end":6,"draw_duration":0.4}}
  ]
}
```

This example expects a second clip and a text object whose `key` is `wing-label`. Choose the source sample, geometry and times by inspecting the actual project. Save the plan as a separate JSON file.

```powershell
vt inspect edit.json --at 3.4 --print-json
vt apply edit.json plan.json -o revised.json --dry-run --print-json
vt apply edit.json plan.json -o revised.json --print-json
vt frame revised.json --at 3.4 -o revised-review.png --print-json
```

| Operation | Accepted fields and behavior |
|---|---|
| `set_transition` | Clip target and `value` containing type, duration and/or ease. Merges with the existing transition. A newly selected impact type uses its stock overlap when duration is omitted. |
| `apply_preset` | Compatible target, preset name and optional options object. |
| `set_hold` | Existing clip target, required `freeze_at` source seconds or null, optional duration. An active hold uses speed 1 and silent source audio. Split or insert clips directly in the recipe when constructing a new before/held/resumed sequence. |
| `set_timing` | Target and values object. Clips accept start/duration/speed. Texts accept start/end. Overlays accept start/end/source_start/mask_start. Annotations accept start/end/draw_duration/fade_in/fade_out. Audio tracks accept start/duration/source_start. Optional motion preserve/stretch applies explicit keyframe scaling to clips/overlays. |
| `roll_cut` | Outgoing clip target and signed integer `delta_frames`. The two durations change by equal and opposite frame counts. |
| `set_effects` | Clip target or `{"collection":"movie"}`. Supply one `template` name or one `effects` object. |
| `add_annotation` | A value object using the existing normalized annotation schema. |

A plan contains 1 through 64 operations. Unknown operation fields fail. All operations run on a copy and the complete candidate goes through the shared validator before publication. Replies include accepted final object values, before/after output spans and total durations/frame counts. Validation checks the recipe and local paths. Rendering still checks source stream types and actual source lengths. A changed source hash fails before editing, so a successful plan must be inspected again before reuse.

Clip duration changes shift subsequent clip positions through normal timeline math. Captions, outlines, overlays and timed audio retain their absolute times until explicitly changed in the plan. Entry/exit durations retain their speed. Review these dependencies in the dry-run result.

### Grouped revisions and restore

A new output leaves the input manifest intact and rebases media paths against the output folder without copying assets. `--in-place` explicitly revises the source project. `-o` and `--in-place` are mutually exclusive. Replacing an existing destination needs `--overwrite`.

```powershell
vt apply edit.json plan.json --in-place --print-json
vt inspect edit.json --print-json
vt restore edit.json --backup edit.backup-EXAMPLE.json --expected-sha256 CURRENT_HASH --dry-run --print-json
vt restore edit.json --backup edit.backup-EXAMPLE.json --expected-sha256 CURRENT_HASH --print-json
```

Use the actual `backup` path returned by apply and the current hash from inspection. One plan writes one labeled `_revision` and one exact pre-edit backup when replacing a manifest, regardless of operation count. Restore validates and rebases the chosen backup, preserves the current version as another backup and publishes a fresh revision. Restoration recovers recipe content with new revision metadata.

### Roll cuts and effect recipes

The shared Rust core runs these edits in the GUI and from `vt apply`. Build it with desktop setup or `scripts/setup-rust-core.ps1`.

Inspect the input project to get `manifest_sha256`. Put that hash in `expected_sha256` and add operations like these to the plan's `operations` array.

```json
[
  {"op":"roll_cut","target":{"collection":"clips","index":1},"delta_frames":-2},
  {"op":"set_effects","target":{"collection":"clips","index":2},"template":"silver-print"},
  {"op":"set_effects","target":{"collection":"movie"},"effects":{"gamma":1.04,"accents":[{"type":"film-burn","start":1.2,"duration":0.2,"strength":0.45}]}}
]
```

Start with `vt apply project.json edit-plan.json -o revised.json --dry-run --print-json`. Inspect the result, run again without `--dry-run`, and preview the revised cut or effect using `vt preview`.

A positive roll moves the boundary later. The outgoing clip grows and the incoming clip shrinks. Moving video on the incoming clip adjusts its source start by the output delta times its speed, keeping its source out-point. Stills and freeze frames retain their source time. Transitions keep their overlap, camera keyframes scale with the new clip lengths, and incoming accents retain their position in movie time. A roll rejects unavailable source footage, overlapping transitions that would consume a clip, and a move that would trim off an accent. Group roll operations where the current recipe is valid.

Run `vt effects --print-json` for `results[0].templates`. Template values and custom settings use the existing effects schema. Only supplied fields change. Supplying `accents` replaces that scope's list, and `[]` clears it. Effect recipe files exported from the UI contain the settings object. Paste that object into a plan's `effects` field to reuse it. Previewing a GUI draft leaves the project unchanged. Applying it stages a project edit that is retained on save.

CLI edits and GUI bundle saves share manifest publication. Pending JSON is validated, serialized and flushed before atomic replacement. A failed publication keeps the live project and retained work. Persistent one-byte `.<name>.vt-lock` sidecars coordinate Cutgrain writers with OS locks that release on process exit. External editors can bypass these locks. The source digest is checked again immediately before publication. No history database or background process is required.

## Impulse Note recipes and audio stems

See the [editing playbook](docs/impulse-note/README.md) for when each effect is used and validation against the native edit. List the recipes with `vt presets --print-json`.

| Recipe or field | Use |
|---|---|
| `impulse-left-in`, `impulse-left-out` and the corresponding `right`, `top` and `bottom` pairs | Text or overlay. Edge-anchored motion with the saved preset's approximate default length. Pass `options.duration` to make one move faster or slower. Optional `travel` on a resulting entrance/exit sets displacement as a fraction of frame width or height, from .001 to 4. Without it, the layer travels to or from the nearest off-screen edge in the chosen direction. |
| `impulse-scale-125`, `impulse-scale-150` | Clip. Linear centered zoom across the current clip. Pass `options.zoom` to set a different endpoint. Explicit `motion:"stretch"` retimes existing keys when changing the clip length. |
| `impulse-below-fade-appear` | Text or overlay. Move 3.07% of the frame height from below while fading in. The default duration is seven frames at 30 fps. |
| `impulse-outro-type` | Text. Reveal by cropping the stationary line from left to right. `reveal:{"duration":0.698,"from":0.14}` sets the time from layer start and initial visible fraction of the canvas. Longer layer holds preserve the reveal duration. |
| `impulse-light-leak`, `impulse-wrapped-zoom` | Outgoing clip's transition type. A 9-frame starting value at 30 fps is `duration:0.3`. Both run through the same renderer and accept a different duration. These are whole-frame approximations based on the exports. Place text and overlays above the transition if they must stay stationary. |
| Annotation `fade_in` and `fade_out` | Durations in seconds at the layer edges. Set `draw_duration:0` to fade in the whole outline. |
| Audio `preset:"impulse-thin-voice"` | Approximately 600 Hz three-pole high-pass fitted to the Inventions aside. Apply it only to the selected passage and time accompanying sounds separately. |

To build a stem from selected phrases, write a JSON plan with ordered `segments`. Paths resolve relative to the plan. `start` is the absolute output time, `source_start` selects the take, and `duration` is the retained length. An optional outer `duration` includes trailing space. Gaps remain silent. An overlap with the immediately preceding segment requires `crossfade:"linear"` or `"equal-power"` on the incoming segment. The two start/end ranges determine the overlap length. For a solo fade use the optional `audio` settings instead. Output uses a 48 kHz stereo clock. WAV or FLAC keeps an editable stem.

```json
{
  "duration": 4.2,
  "segments": [
    {"path":"voice-take-1.wav","start":0,"source_start":12.1,"duration":2.0},
    {"path":"voice-take-2.wav","start":1.94,"source_start":6.3,"duration":2.2,"crossfade":"linear"}
  ]
}
```

```powershell
vt audio-cuts narration-plan.json -o clean-voice.wav --print-json
vt probe clean-voice.wav --print-json
./.venv/Scripts/python.exe scripts/inspect-premiere.py original.prproj --timeline -o audit.json
```

The audio plan supports 1–128 segments. Earlier `source` and `keep` lists still work. The Premiere audit retains raw ticks and object references, including source and sequence clocks. Treat it as placement and settings evidence. Use actual exports for visible appearance and source media for a new render.
