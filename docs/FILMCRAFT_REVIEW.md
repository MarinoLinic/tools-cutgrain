# Filmcraft review for an AI-first Video Tools

Reviewed 9 November 2026 at commit `5d05264820ca256e62380ad01a86008c4baf9768`. Read-only targeted source review; no clone, build, package installation or application launch. Retained source and tree inventory total about 0.9 MB, below the 5 MB limit.

The commit was independently checked through GitHub's commits endpoint: merge commit dated 2026-11-09T11:48:41Z, project version 0.17.0 in Cargo.toml. There were 1,936 paths in the complete tree inventory. Only 14 small text files were retained, plus this report and tree inventory. This is a snapshot; future sessions should inspect the new revision deliberately instead of assuming main is unchanged.

## Main finding

Filmcraft has a conventional NLE interface, but its engine is already strongly agent-oriented. Its CLI, MCP adapter and UI share command dispatch, and it supplies structured project/sequence inspection and rendered program frames. This is the useful architectural inspiration; its codec implementations, workstation UI and Rust dependency stack are unnecessary for Video Tools.

## Small adaptations, in priority order

| Addition | Concrete Filmcraft evidence | Adaptation to Video Tools | Existing coverage / gap |
| --- | --- | --- | --- |
| Read-only timeline inspection | `crates/engine/src/commands.rs::inspect_project` and `inspect_sequence` expose source in/out, timeline start/end/duration, frame counts, effects and transition windows. | Add `vt inspect project.json --at 2.3 --print-json`: compute clip spans with overlap subtraction; list active picture clips, held source frame, annotations/captions/overlays/audio and each transition interval. Include seconds and output frames. No rendering or media copying. | Implemented in 1.3 through inspect.py, with selected-time queries and exact manifest hashes. |
| Reusable motion presets with explicit timing anchors | `crates/engine/src/presets.rs` defines Scale, AnchorToIn and AnchorToOut and retimes keyframes against target duration. | A JSON motion preset should say whether it stretches across a clip or retains a fixed entrance/exit duration. A 0.27-second exit should stay 0.27 seconds when the held image is lengthened. | Implemented in 1.4 with four named numeric recipes. Edge durations stay fixed. Camera keyframes stretch only when explicitly requested by a timing edit. |
| Typed edit operations with structured results | `CommandSpec` in `crates/engine/src/commands.rs` includes id, parameter description, enabled predicate and pure-query/journal distinction; Session dispatch returns clear disabled/bad-parameter errors. | Later add a small allowlisted edit surface (set transition, set motion, insert hold, add annotation) that uses the existing model validator, rather than a second renderer. Return accepted values, affected spans and warnings. | Implemented in 1.4 with set_transition, apply_preset, set_hold, set_timing and add_annotation, explicit targets and accepted values/spans. |
| Reviewable multi-step edits and undo boundary | `apps/filmcraft-cli/src/main.rs` runs JSONL operations in order; `docs/agents.md` documents command_batch; `Session::edit_group` and History provide one undo step for grouped changes. | Use a validated edit plan: work on a copy, validate the complete result, publish a new manifest or one backed-up revision. Include an expected source-manifest digest to detect stale edits. | Implemented in 1.4 with whole-plan validation, source hashes, OS writer locks, one labeled revision and exact backup per replacement, plus guarded restore. Filmcraft's own CLI batch remains sequential with stop-on-error. |
| Composite-frame and short-range review | Filmcraft CLI `render --seconds S --out f.png`, plus read-only MCP render_frame, render the actual program composition. | Later add `vt frame PROJECT --at TIME` and bounded preview ranges to review transitions/highlights without exporting the whole episode. | Implemented in 1.4 with frame/preview through the shared engine. It prepares the prefix through the requested end plus transition handles and skips later clips. Late-time prefix processing is still an optimization opportunity. |

## First pass implemented

The first pass now covers all five small adaptations above. The implementation is independent Python/FFmpeg code using our existing schema, renderer and manifest backups. No upstream code or dependency stack was imported.

- `vt inspect PROJECT --at TIME --print-json` returns exact output/source spans, held samples, active layers and a hash of the same bytes it inspected.
- `vt frame PROJECT --at TIME -o review.png` and `vt preview PROJECT --start TIME --end TIME -o review.mp4` render the actual composition with its original timeline clock. Review defaults to a small canvas. Future clips/layers are skipped, while required incoming transition handles are retained.
- `vt presets --print-json` lists label-enter-left, label-exit-right, picture-slide-left and camera-zoom-in. Edge motion remains fixed when a hold grows. Camera keyframe retiming is explicit.
- `vt apply PROJECT PLAN --dry-run --print-json` evaluates 1 through 64 allowlisted operations on a copy and validates the complete candidate. Application checks the inspected manifest digest, resolves explicit keys/indexes and publishes one new or backed-up manifest. Replies show accepted values and before/after target spans.
- `vt restore PROJECT --backup FILE --expected-sha256 HASH --print-json` restores a validated recipe as a new revision and backs up the current version. The CLI and GUI bundle saver share flushed atomic manifest publication and OS writer locks.

See AI_USAGE.md for complete commands, the five operation schemas and an executable workflow. VERIFICATION.md records actual tests and evidence. The frame/range implementation deliberately preserves prefix timing. It does not yet render only the local graph around a late review window.

## Next-session starting points

1. Run inspect, read the relevant recipe objects, create one hash-guarded plan, dry-run it and render a small composed review. Use the new commands on real edit requests before adding more operations.
2. When extending a held explanation, change dependent caption/outline/audio times explicitly. Absolute layer times stay where they were. Named recipes expand to ordinary numeric fields, so later camera stretching must be requested with set_timing motion stretch.
3. General before/hold/resume construction still uses direct JSON clip splitting. set_hold operates on an existing clip. A multi-clip helper should wait for an actual editing case and preserve source continuity, baked-source limits and separate narration.
4. If late-frame review proves expensive, optimize prefix preparation using a dependency-aware range graph. Preserve original motion phase, transition handles, mask offsets, music fades and sidechain history. Compare pixels and mixed audio with a full export before replacing the current path.
5. Investigate grouped picture/annotation motion when a real edit requires it. Current outlines are canvas paths. A rendered subcomposition can move them together today. General object tracking, arbitrary path animation and exact Adobe Bezier import remain future scope.
6. Refresh upstream deliberately from the pinned source links below when a missing capability needs research. Retain only targeted text under trash and record the inspected revision. The earlier 0.9 MB review is sufficient for this first pass.

## Additional concrete lessons from the source

- Filmcraft distinguishes pure queries from edits with a journal flag. Queries can be inspected without polluting undo or crash-recovery history. Keep `inspect` read-only in our program.
- Named clip/item targets can substitute for selection, while normal command preconditions still apply. An agent should not have to click a clip to make an edit command valid.
- Invalid or unavailable operations return structured errors. Missing targets are described as missing, or as belonging to a different active sequence, instead of silently acting on a different selection.
- Effect-parameter replies report the accepted parameter, value and keyframe count. A keyframe count of zero means a successful static edit, not a failed operation. Our edit replies should be equally explicit.
- Filmcraft's keyframe interpolation belongs to the outgoing segment of each keyframe, matching our current convention. Its Bezier influences and pixel-path interpolation are much larger features than the numeric easing curves currently needed here.
- Read-only frame rendering preserves playhead and selection in their agent contract. Our frame review likewise leaves the recipe unchanged.
- Its engine uses project snapshots and groups continuous drags into one history action. For us, one user instruction or edit plan is the natural undo group.
- It has both a headless engine path and a UI bridge. We already have a useful stable CLI and JSON manifest. Adding MCP or a persistent UI-control protocol is not required to become AI-first.

## Do not import in this first pass

- The Rust workspace, custom video/audio/container codecs, wgpu compositor, wasm application, native desktop UI, full multitrack tool modes or its dependency stack. Our existing FFmpeg engine, loopback GUI and source-based recipes fit the task better and have machine-specific validation already.
- Its ArtCraft/Filmcraft branding, icon, UI artwork, demo media and third-party assets. A conventional NLE panel layout is not a requirement for an AI-directed editor.
- Hundreds of commands or an MCP server merely for feature-count parity. Add one operation when a real editing request needs it.
- Claims about professional maturity, codec accuracy, GPU parity or platform behavior. These are outside the source-only review and were not tested on this PC.
- A general rewrite of frame time into Filmcraft's tick system during this feature task. Record and validate source/output frame semantics first; rational-time work can be scoped independently if measured drift appears.

## Pinned primary sources

- [Agent interfaces](https://github.com/storytold/filmcraft/blob/5d05264820ca256e62380ad01a86008c4baf9768/docs/agents.md), especially the tool table around lines 75-86 and CLI examples.
- [Command specification](https://github.com/storytold/filmcraft/blob/5d05264820ca256e62380ad01a86008c4baf9768/crates/engine/src/commands.rs#L23) and [sequence inspection](https://github.com/storytold/filmcraft/blob/5d05264820ca256e62380ad01a86008c4baf9768/crates/engine/src/commands.rs#L5268).
- [Shared command execution](https://github.com/storytold/filmcraft/blob/5d05264820ca256e62380ad01a86008c4baf9768/crates/engine/src/lib.rs#L773), [snapshot history](https://github.com/storytold/filmcraft/blob/5d05264820ca256e62380ad01a86008c4baf9768/crates/engine/src/lib.rs#L235) and [grouped edits](https://github.com/storytold/filmcraft/blob/5d05264820ca256e62380ad01a86008c4baf9768/crates/engine/src/lib.rs#L1004).
- [Preset time mapping](https://github.com/storytold/filmcraft/blob/5d05264820ca256e62380ad01a86008c4baf9768/crates/engine/src/presets.rs#L714).
- [CLI help and program-frame rendering](https://github.com/storytold/filmcraft/blob/5d05264820ca256e62380ad01a86008c4baf9768/apps/filmcraft-cli/src/main.rs#L64).

## Licensing and evidence boundary

The workspace declares MIT OR Apache-2.0 and contains both LICENSE-MIT and LICENSE-APACHE. The MIT file identifies the ArtCraft Team and Filmcraft contributors. Inspiration can be implemented independently; if substantive code is copied, retain the selected license's required notices and identify the source. Do not copy branded UI art, third-party assets, codec implementations or attribution bundles indiscriminately; those have their own provenance. No code was copied into tools-video by this review.

This was source inspection, not a build or runtime test. README feature and maturity claims were not independently verified. The maintained review is this document; source snapshots are disposable evidence. The initial review selected timeline inspection. The following authorized first pass added composed review, named motion recipes, guarded edit plans and grouped restore. Test and runtime evidence refers to Video Tools, while the upstream findings remain a source-only review.
