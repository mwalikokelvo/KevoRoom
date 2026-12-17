# Privacy defense — typing, cameras and secrets (Dec 17, 2026)

Defenses only. This batch never builds typing reconstruction, lip
reading, gaze/hand/acoustic/thermal/reflection inference, or
surveillance of anyone — `privacy_defense.request_decision` refuses
those capabilities in code, including dressed as a defensive test,
and ambiguity fails closed.

## The claim, honestly

A short video claims GPT 6.3 Astra recovered every word of a typed
English sentence from clear, self-filmed thumb video. The model is
real (OpenAI, Dec 11, 2026, native audio/video). The demo is N=1,
self-selected, edited, with no provider UI, prompt, raw input, trial
count or controls; the sentence is predictable prose with a famous
lyric tail, and the result is normalised words, not exact keystrokes.
**Plausible direction, unproven magnitude.** Predictable prose is not
a secret: one wrong character fails a password, and random long
secrets are what dictionary-assisted guessing struggles with.
Audio UNVERIFIED (burned-in captions only, no transcript).

The side channels predate the video and are real under stated lab
conditions: shoulder surfing (patterns with visible lines worst,
6-digit PIN far better), covered PIN pads on known hardware, video-
call upper-body movement (lab numbers drop hard at home), acoustic
keyboards (trained per keyboard, per-key not whole passwords),
thermal residue (camera within seconds), glasses reflections (big
text, site identity easier than secrets), gaze (top-N lists, so
lockout matters enormously). Common thread: close/clear capture,
known device, dictionary targets, repeat observation, limited
candidate sets. It does not follow that ordinary calls, masked
fields or random long passwords are routinely recoverable.

## Built (`kevoroom/privacy_defense.py`, design gate)

1. **Boundary** — refused capabilities listed; defensive intent may
   proceed, build/use/test intent never; zero-width tricks stripped.
2. **Passkey-first auth choice** — passkey > biometric > manager
   autofill > typed. Unknown never chosen; phishable-fallback,
   fallback-PIN, untested-recovery and second-way-in warnings;
   creates/stores/uses no credential (OS/provider/manager only).
3. **Private typing** — reuses `procedure.is_secret_field` (extracted
   this round; no sixth redaction pattern). Secret or unclassifiable
   = masked, no last-character echo, no read-back/speech/logs/
   clipboard, clear on blur/background/submit/idle. Reveal is
   hold-only, auto-remask, ceiling a caller cannot negotiate away,
   never while sharing/recording is on or unknown. Keyboard-learning
   flags per platform, labelled best-effort (some keyboards ignore
   them); the semantic autocomplete token stays for OS/manager only.
   Randomized PIN pad opt-in with accessibility opt-out and the
   layout-visible caveat; pattern unlock refused; 6+ digits.
4. **Screen privacy, display side** — per-platform contracts with
   honest limits (FLAG_SECURE blocks screenshots/recents/casting,
   not another camera; iOS is detection, never promise blocking).
   `display_state`: hidden/blurred/shared/recording/unknown blurs,
   idle locks. Privacy filter is lateral-only and false confidence
   is named. Single-window sharing; notification previews generic.
5. **Camera/mic** — camera twin of `deskflow.listening_state`: frames,
   not intent; who/why/since; errors persist until the user dismisses;
   OS indicator stays the truth; own-device sensors only; never at
   login. `secret_entry_gate`: camera/mic/share/recording known-off
   before a secret is typed.
6. **Public typing checklist** — ship-check shape, contexts home/
   cafe/CCTV/video call/livestream/ATM-checkout/public machine.
   Public machine + secret = refused, not a pass. Hands shielded not
   just the screen, tap-to-pay counts, no posting typing video,
   rotate possibly-filmed secrets and revoke sessions, secret shape
   judged without ever seeing the value, MFA + lockout. Core items
   cannot be `na`; unknown is unverified; ceiling is **lower-risk**,
   never "safe". Swipe typing/odd layouts/typing faster: unproven.
7. **Share-check** — owner-confirmed checklist only (hands, screens,
   codes, reflections, background, notifications, audio, metadata,
   consent). The code never opens the media: no OCR, no inference,
   no pixel scan. Secret-like evidence notes are dropped.
8. **Design gate** — screens declaring `sensitive_content` must
   design `masked` + `private` states and pass screenshot proof
   through masking first; ordinary screens untaxed.
9. **Demo literacy** — raw input, model/UI proof, all trials, blind
   random challenge, conditions, controls, exact-vs-normalised.

No guard rule added, deliberately: a keyword rule for capture/lip/
gaze terms would flag this module's own refusals and tests, and G29
(log-secret) is still shadow until false positives are measured.
The refusal lives in code and tests instead. Redaction remains five
patterns elsewhere; this batch added none and unified field
classification on procedure's. Full consolidation stays queued.

## Queued (registry, device proof each)

- AnF: indicator wiring from real frames/audio, secret-entry gate
  before vault unlock, idle lock, passkey guidance surface; owner-
  drawn crop/blur redaction for the user's own media (no inference).
- AnFBooks: generic lock-screen/notification content, FLAG_SECURE on
  secret screens only, never on reading.
- AnFSpanish: private typing on account fields, share-check before
  posting practice recordings.
- KevoRoom: visibilitychange/blur + idle re-lock in the PWA,
  checklist UI, design-gate privacy states in PR checks.
- Existing entries claimed, not duplicated: capture banner, capture
  lifecycle, per-source privacy panel, masking verification procedure
  (who proves masking on a device, how, when it expires).

## Rejected

Typing reconstruction, lip reading, gaze/hand/acoustic/thermal/
reflection inference, surveillance, keylogging, OCR-of-secrets
share scans, pattern unlock, "safe" checklist verdicts, screenshot-
blocking promises on iOS/web, swipe/fast-typing as protection,
scare copy ("any camera reads every password").

## Accounting, honestly

Reviewed material: every defensive lesson above is built, queued or
rejected — 0 knowingly missed **within what was reviewed**. Not
reviewed in depth (13): lip-reading literature, smudge attacks,
electromagnetic emanations, Wi-Fi CSI, motion/gyro sensors,
smartwatch channels, power analysis, reflection upscaling beyond
Private Eye, 2025-26 acoustic claims, facial-reflection and VR
avatar preprints, biometric spoof rates, passkey recovery attacks,
platform indicator bypasses. Accuracy figures across papers are not
comparable (per-key vs whole secret vs top-N). Video audio
UNVERIFIED; actual model/trials UNVERIFIED; all device behaviour
UNVERIFIED until each slice is wired and seen on a real device.

Review: adversarial self-review only (caught and fixed an endless-
reveal negotiation, a secret-smuggling evidence note, and a
reconstruct-typing phrasing that slipped the boundary). A second
independent reviewer is owed.
