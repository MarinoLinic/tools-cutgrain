# Working on Video Tools

Treat this repository as public source. Keep real projects, manifests, client or personal media, exports, recordings, credentials, local history bundles, private notes and logs out of Git. Use the ignored `projects/` and `.local/` directories. Publish only tested source and generated or licensed fixtures with clear provenance.

- Start with [README.md](README.md), [HANDOFF.md](HANDOFF.md), and [AI_USAGE.md](AI_USAGE.md). Keep project paths and personal notes out of shared documentation.
- Keep the CLI and desktop on one validator and renderer. The Windows host owns the render process. Permit only registered media and token-authenticated requests on loopback. Preserve Host and Origin checks.
- Preserve the caller's working directory in `bin/vt.cmd`. Write structured summaries to stdout and progress to stderr. Keep explicit output checks, backups, owned-process cancellation, and atomic publication.
- Resolve relative media paths against their manifest. Source consumption is timeline duration multiplied by playback speed. An outgoing transition subtracts its overlap. Use the same frame and sample clocks for full export, range preview and inspection.
- Keep editable JSON authoritative and preserve loaded fields through GUI edits and portable saves. Apply guarded plans to a copy, validate, and publish one backed-up revision through the shared manifest lock.
- Changes to the tracked editor require engine and desktop adapter tests, JavaScript syntax checks, and native workflow verification. Use synthetic media for shared evidence. Confirm real playhead, transition frames, mixed audio and source preservation through the saved project.
- Keep references to AI production outside delivered footage, including titles and narration. Check asset reuse terms and include required attribution in the associated credits.
