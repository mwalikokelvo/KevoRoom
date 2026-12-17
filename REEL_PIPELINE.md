# Reel pipeline — local-first talking-clip edits (Dec 17, 2026)

From the user's @modernaicoder carousel (Google Antigravity +
HyperFrames + Remotion + video-use). All four tools are real; the
carousel's "free, local, one command" framing is not. We built the
mechanisms ourselves, original code only, and installed none of them.
Core: `kevoroom/reel_pipeline.py`, extending `reel_studio.py` (style,
storyboard, SRT/VTT, licence checklist) — not duplicating it.

## Tool verdicts (primary sources read Dec 17, 2026)

| Tool | Claim | Verdict |
|---|---|---|
| HyperFrames (HeyGen) | Free local HTML→MP4, no key | Apache-2.0 and real, but headless-Chrome heavy; CLI telemetry **on by default** (PostHog), skills steer the agent to send vendor usage beacons unless refused, HeyGen sign-in/credits for catalog and generation. "No telemetry / fully local" is false by default. |
| video-use (Browser Use) | Removes umms/dead space, captions | MIT and real, but it is an agent skill, not an app; transcription is **mandatory paid ElevenLabs cloud audio** and it rejects local Whisper. Our user's voice does not go to a cloud by default. |
| Remotion | Free React video | Free for an individual / ≤3 people including commercial use; 4+ people is paid. Chrome Headless render is heavy for an 8 GB laptop, and a talking clip needs cuts and captions, not a React scene graph. |
| Antigravity (Google) | Free coding agent | Real; opaque quotas, telemetry/training unless switched off. Another agent surface is not the missing piece — the pipeline is. |
| `npx skills add …` | One-line install | Unpinned `npx` is code execution from a registry, and skills are shell-trusted prompts: text a third party wrote, run with our hands. That is a supply-chain and prompt-injection surface, not an install step. |

If any of these is ever tried: pinned version + hash, telemetry off
before first run (`HYPERFRAMES_NO_TELEMETRY`/`DO_NOT_TRACK` class of
switch, verified), no vendor beacons, no account sign-in, no cloud
audio, throwaway folder, and the user's explicit word first. None of
that is needed for this pipeline.

## What was built

Pure stdlib, no execution, no network in the library. Argv builders
for the caller; gates in code, not in a README.

1. **Probe** — ffprobe argv + JSON parser: duration, streams,
   rotation (phone clips stored landscape), fps, audio.
2. **Local STT contract** — whisper.cpp / faster-whisper, multilingual
   `small` default, `large-v3-turbo-q5_0` for accuracy. An
   English-only `.en` model on Spanish is refused (it invents
   English-sounding text instead of failing). Word-timestamp schema,
   editable transcript. Cloud transcription refused by default;
   it needs an explicit per-clip opt-in **and** a privacy
   acknowledgement, is scoped to that clip, and is never a fallback.
3. **Plan-first EDL** — pauses over threshold proposed with 60–80 ms
   of air kept each side; fillers **flagged only** (`pues`/`este`/
   `bueno` are often real words, low confidence); retakes found by
   repeated-phrase similarity and proposed for review, never dropped
   silently — only ears judge the better take. Every cut carries a
   reason and timestamps. Source SHA-256 recorded, outputs under
   `edit/` only, source overwrite and `..` refused.
   State machine proposed → revised → approved; revise-by-reply for
   `keep 0:12-0:20`, `drop 0:05-0:08`, `keep the part about …`, with
   honest failure instead of guessing.
4. **Audio** — timeline-exact edge fades at joins (a true overlapping
   crossfade consumes handles and drifts audio against video unless
   both move together; the spec says so plainly), two-pass loudnorm
   I=-14 / TP=-1.5 / LRA=11 at 48 kHz, and it says when linear would
   clip and the pass is dynamic instead of claiming linear.
5. **Captions** — ASS word-by-word karaoke (`\kf` centiseconds),
   PlayRes 1080×1920, text inside the safe-zone intersection
   x 65–888 / y 288–1248, captions around y 1120 (not under platform
   buttons), hook title for the first 3 seconds, lower-third handle,
   ≤4 words / ≤28 chars per cue, contrast checked via the design
   gate. `edited_words()` remaps the transcript onto the edited
   timeline first — captions from source timings drift by every cut.
   QA: overlaps, dead gaps, reading speed, missing words, Spanish
   accents preserved verbatim, check-before-post list.
6. **Export** — FFmpeg argv: 1080×1920, 30 fps, native AAC 48 kHz.
   Pad is the default; centre crop must be asked for and warns it can
   cut faces; stretching refused. Encoder choice carries its licence
   note (system FFmpeg as a subprocess; libx264 builds are GPL,
   hardware encoders are not). Preview (540×960, fast) first — the
   final argv exists only after the preview is approved. Music needs
   path + licence + source at export and is ducked under speech with
   a sidechain. Self-eval: duration, loudness, caption coverage,
   safe areas, source untouched; unmeasured is UNVERIFIED, never a
   pass; 3 revisions maximum, then ask the user.

Nothing here posts anywhere. The user posts.

## Proof

35 unit tests (`tests/test_reel_pipeline.py`). Beyond unit tests, the
generated argv was run once against a synthetic clip on this machine
(FFmpeg 8.1.2): probe → plan (1.6 s pause cut, `Pues` flagged low) →
ASS captions → loudnorm measure → preview render with ducked music
bed → re-probe: 540×960, 30 fps, AAC 48 kHz, 3.57 s for a 3.54 s plan.
That is a synthetic tone and test pattern, not a person.

UNVERIFIED: real speech, Whisper word-timestamp accuracy (especially
Spanish and names), caption look on a phone, loudness on real voice,
laptop render speed, hardware encoders, platform safe zones as they
change their UI. The user's ears and eyes on a real clip are the
verdict.

## Allocation

- **KevoRoom**: this shared core, once.
- **AnF**: execution and preview later — run ffprobe/Whisper/FFmpeg,
  show the plan and preview, approve by voice or tap. Queued gated.
- **AnFSpanish**: caption-check slice only (accents, reading speed,
  check-before-post) for learner clips. Queued gated.
- **AnFBooks**: rejected; reading/listening has no talking-clip edit.

## Queued, gated

- AnF wiring: SHA-pinned Whisper model download on the user's tap,
  real FFmpeg execution with progress and cancel, preview player,
  device proof on the laptop and phone.
- Face-aware crop only if a local detector earns it; pad stays default.
- B-roll / motion graphics: original, from the existing motion core,
  only when a real clip needs it — not a Chrome scene graph by default.
