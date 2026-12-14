# Local dictation — queued (User video, Dec 13, 2026)

Idea only, original code/branding: a free local Mac dictation app vs a
$15–20/mo cloud dictation service that uploads recordings. Ours:
hold-to-talk, transcribe on-device, clean the fillers, put the clean
sentence where the cursor already is. No cloud, no uploads, no account.

## Prompt Pyramid gate

- Outcome: in AnF on Windows, hold a key/button, speak, release — the
  cleaned sentence is typed into the focused app; fully offline after
  the one-time model download. Same core, thin slices: AnFSpanish
  speaking practice, AnFBooks notes dictation.
- Check (pass/fail): unit tests for filler cleanup
  ("um so can we like move the meeting to Friday" →
  "Can we move the meeting to Friday?"); laptop proof under real load
  (8 GB, apps open): hold-to-talk → text in Notepad + a browser field,
  airplane-mode on, RAM delta recorded; desktop+mobile screenshot proof
  before any UI is called Done. Until then: UNVERIFIED.
- Research (done Dec 13): audit below. We already ship the hard part.
- Interview: clear enough to queue; one question for the user at build
  time — which hold key (suggest Right Ctrl or F9, remappable later)?
- Examples: the video's before/after sentence; User dictating a
  parish email; a Spanish speaking-practice answer scored locally.

## Audit — what already exists (AnF, main)

- `windows/src-tauri/src/kevo_ears.rs`: local sherpa-onnx pipeline —
  cpal 16 kHz mono capture → Silero VAD → keyword spotter ("Kevo") →
  streaming zipformer ASR (English, int8). Models pinned with SHA-256,
  first-use download, total < 100 MB (ASR encoder ~71 MB). Feature
  `kevo-ears`; commands start/stop/mute/status/install-models.
  This is whisper-class local STT already — no new engine needed.
- `companion.rs`: Windows `SendInput` exists, media keys only.
- Gaps: no hold-to-talk dictation mode, no global hotkey, no filler
  cleanup, no type-into-focused-app, no dictation UI. Android/Linux
  STT: none found in tree (UNVERIFIED beyond grep).

## Build slice (Ponytail, in order; does not block 0.1.67)

1. Pure cleanup function + tests (shared core, no model): strip
   um/uh/er, sentence-initial "so/like" fillers (keep "like" as a verb),
   collapse repeats, capitalise, terminal punctuation, spoken
   "question mark / new line" commands. Deterministic, offline,
   instant — no LLM pass on 8 GB.
2. Dictation mode on existing ears: hold-to-talk start/stop reusing
   VAD+ASR, transcript → cleanup → `SendInput` KEYEVENTF_UNICODE
   typing into the focused window (Windows first; Linux/Android
   queued behind platform proof, honest labels).
3. Small original UI: listening pill + last-dictation preview with
   undo; screenshot proof desktop+mobile.
4. Slices: AnFSpanish speaking answers through the same cleanup
   (Spanish fillers: eh, este, o sea — careful, dialect-aware);
   AnFBooks notes dictation into the note field only.

## Honest limits

- RAM: ASR int8 models ~74 MB on disk; runtime footprint on the user's
  8 GB laptop UNVERIFIED until measured under real load — measure,
  don't promise. Dictation must never page out the routine brain;
  if it competes, dictation yields (pause ears while brain answers).
- Accuracy: zipformer-en is LibriSpeech-trained; Kenyan-accented
  English + names (parish, ndugu) UNVERIFIED — the user's ears/eyes are
  the pass/fail, custom vocabulary list if needed.
- Typing into other apps can be blocked by elevated windows; fall
  back to clipboard + "press Ctrl+V" notice, never silent failure.
- Privacy: audio never leaves the device, no recordings stored by
  default, mic indicator always visible while listening.

## Rejected

- Cloud dictation / uploading recordings (the thing the video warns
  about), paid tiers, copied branding/code, Mac-only anything,
  always-listening dictation (hold-to-talk only; wake word stays
  separate and opt-in as today).

## Status

QUEUED Dec 13, 2026. Build step in AnF pending: a fresh AnF clone hit
a system execution-risk check Dec 13, so per standing rule the build
waits for the user's informed go-ahead for that specific work; audit +
queue + registry done meanwhile. No release, no spending.
