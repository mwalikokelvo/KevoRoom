# Freefall exhaustive re-study (Dec 17, 2026)

Read-only study of the public Freefall repository through the GitHub API.
Nothing cloned, installed, or run; no code or text copied. Everything
below is in our own words, mechanisms only. Runtime behaviour of that
project, and of our new core on a real device, is UNVERIFIED.

## Verified facts, and the hype around them

- About 2.3 days old at study time (created Dec 15, 2026), MIT, roughly
  20,800 stars and 3,700 forks, with **51 commits**, **1,194 open pull
  requests and 207 open issues**. One maintainer wrote most commits as
  large squashed drops; the pull-request flood is mostly unreviewed
  agent submissions (one author had 204 open in two days). Stars and
  download counts prove virality, not maturity or safety.
- **Only v0.2.0 is a published release.** Main and the README describe
  0.3.0, hundreds of files ahead, which a downloader does not get.
  Many safety fixes live on main, unreleased, with their issues still
  open. Version skew between story and download is the first lesson.
- **Unsigned everywhere that matters**: macOS ad-hoc and not notarized,
  Windows and Linux artifacts unsigned, updater keys empty. Checksums,
  an SBOM, and a careful release workflow exist, but a checksum from
  the same origin as the binary proves transit integrity, not identity.
  The one-line installer strips quarantine from an unnotarized screen
  and input agent. We reject that pattern outright.
- **Cloud is the default shape**: cloud planner, a different cloud
  safety decider, cloud speech, whole screen, change-gated frames.
  Local and offline routes exist but are not the default, and local
  speed and quality are unmeasured. Disclosure and per-recipient
  consent are genuinely good; they still authorize continuous frames.
- **Latency is simulated**: a fake app on one Mac, honestly labelled,
  raw data committed, but push-to-talk figures exclude transcription
  and there are no real-app, Windows, Linux, or local-model numbers.
  The planner fixture is tiny, and one model deleted a file unasked in
  it. Credit for disclosing; no headline number is transferable.
- Platforms are one real macOS app plus Windows and Linux previews
  their own docs say need real machines. Live mode is a preview, partly
  never run against its own backends.

## Safety holes, ranked (their main, as read)

1. A model risk score is load-bearing: below threshold with no keyword
   match, the action runs. Named targets got a floor after a deletion;
   icon-only, canvas, custom, or unnamed targets have none.
2. Decider timeout or failure falls sideways to a keyword heuristic
   that cannot see the screen. A slow network downgrades safety.
3. Pixel clicks without an element table are unknowable, and direct
   tool commands carry no task context at all.
4. Confirmations-off is one global switch, payments included.
5. Confirmation is not bound to window, geometry, focus, or frame;
   plain typing gets no focus re-check after approval.
6. The confirm pill shows one raw command line on a short countdown,
   worded as if it might auto-run. Nobody can read prose in that time.
7. Enter and typed-prose edges: exempt search boxes, invisible paste,
   an unchecked clipboard verb, one confirm for a multiline blob.
8. Shell denial is a regex arms race over typed text only. Deny is not
   a sandbox; paste, downloads, and macros walk past it.
9. Prompt-injection defence is roughly one prompt sentence. Screen,
   notes, transcripts, and tool text are all model input.
10. Local planner plus an inherited cloud key could still send
    screenshots to a cloud decider and audio to cloud speech.
11. Password masking is best-effort, self-declared untested in one
    major browser path, and fail-closed holds can brick the app.
12. Capture exclusion is opt-in and thin; no default never-touch list.
13. The audit log is plain local JSONL holding prompts and typed text.
14. Concurrency: a second task could act at once, one command id meant
    a dropped acknowledgement could repeat Send, Pay, or Delete, a cut
    reply ran its half-written last line, and lines after a rejected
    line still ran.
15. Verification is model-judged; several bugs report success while
    nothing was typed or clicked. Acknowledgement is not effect.

## Missed-count audit

Method, so the numbers can be checked rather than trusted: the unit is
one actionable lesson. Counted are the 6 mode and safety-spine items
and the 43 numbered micro-lessons from the docs lane, plus the 19
ranked safety holes from the repo lane: **68 lessons**. Facts, hype,
and install risks are not lessons and are excluded; the repo lane's
summary list restates its holes and is excluded to avoid double
counting. Each lesson gets exactly one primary disposition; partial
coverage counts where the remaining gap was, which is why this is an
honest floor for "missed", not a flattering one.

| Disposition | Count | What |
|---|---|---|
| Covered by #75 alone | 5 | dry-run, guide, background, drive modes; confirm countdown that expires to stop |
| Covered by other merged PRs | 25 | Esc handling, numbered controls, target-bound approval, control plane, procedures, doctor and bench shapes, audit chain, supply chain, instant grammar, change-gated capture, budgets, masking plan, and kin |
| Built now | 19 | the nine contracts below and the holes they close |
| Queued, with reasons | 17 | device, UI, speech, and protocol work listed below |
| Rejected | 2 | cloud Live streaming as a default shape; the shell-regex arms race |

So #75 alone covered 5 of 68. That is not a failure of #75, which was
a thin modes slice with a named queue, but it is the honest answer to
"was the first study exhaustive": no. The later PRs, mostly from other
studies, quietly covered more of Freefall than #75 did. 19 lessons
were real unbuilt gaps, and they are the build below.

## Built now: `kevoroom/deskflow.py`

Standalone, stdlib only, deterministic, no I/O, no model. KevoRoom
plans, checks, and records; AnF owns capture, ears, and input.

1. **Six clocks** (heard, transcribed, planned, safety-checked, acted,
   verified) per step. A missing clock stays None and poisons only its
   own intervals; replay gives a median always beside its own n, and
   no samples means no number. Backwards clocks are refused.
2. **Per-app notes**, capped by apps, count, and size, app id validated.
   Secret-like text and notes trying to switch confirmations or safety
   off are refused; notes stay local unless the owner enables that app.
3. **Capture scope**: never-touch and excluded lists, own windows out
   by default, private one-app fail-closed with no whole-display
   fallback, secure field means no frame unless masking was verified
   on that device, and unknown secure state counts as secure.
4. **Partial-transcript intake**: deterministic completeness, trailing
   conjunction, negation, punctuation, and quote guards. A partial may
   only be dry-run planned; acting and approval need the final
   transcript; a negated request is a no-op to clarify.
5. **Streamed command lines**: one JSON command per finished line, a
   cut line never runs, a rejected line stops the turn, sequence
   numbers are idempotent and cannot be reused for another command,
   unknown and duplicate fields are rejected.
6. **Typed decider**: deterministic floor first, a risk model may only
   add a confirmation, timeout, failure, missing, or malformed score
   asks, unnamed, icon, and canvas targets ask, there is no global
   confirmations-off, waivers are per-class and time-boxed, and send,
   pay, delete, and credentials always ask.
7. **One acting slot** with effect ids and generations. A dropped
   acknowledgement is unknown, never retried, and blocks further acting
   until a deterministic post-check decides; stale generations refuse.
8. **Locality inheritance**: a local planner forces local decider and
   local speech and strips inherited cloud keys; recipients are named
   and consented one by one; project or repo config cannot redirect
   egress, drop exclusions, or weaken gates.
9. **Companion honesty**: listening is driven by arriving audio, not
   intent; a plain error persists until the owner dismisses it;
   permission reasons say why and what still works without; a copy
   report is an allowlist of check names and verdicts, no screen, text,
   or keys.

Already covered, deliberately not rebuilt: modes and countdown and
step durations (`pill.py`), Esc handling, instant grammar, first-run
pre-key test, change-gated capture, audit chain (`desk.py`), target
bound approval (`deskguard.py`), takeover, envelope fencing, doctor
and bench shapes, tool dispatch with confirm unreachable
(`controlplane.py`), masking plan, retention, consent defaults
(`safecore.py`), taught procedures (`procedure.py`), numbered controls.

## Allocation

- **KevoRoom**: this shared core, once.
- **AnF**: every device slice below; it owns ears, screen, and input.
- **AnFBooks and AnFSpanish**: no slice. Neither acts on a desktop.
  The only transfer is honesty already held there: name the recipient,
  never invent a timing, never label a substitute as the real thing.

## Queued, with reasons

- Mode-switch and structured confirm UI (who, where, what, amount, full
  text, reading time that scales), target shown while safety decides,
  history search, onboarding steps: UI needs screenshot proof and the
  user's real-device judgement, not another core.
- AnF wiring for everything above, plus speech models, voice activity
  endpointing, microphone robustness, addressed-to-me checks, language
  codes, warm start, Windows and Linux clients: device work, UNVERIFIED
  until run on the real laptop and phone.
- Typed and paste edges (clipboard provenance, exempt-field audit) and
  prompt-injection provenance tiers with an injection test suite: real,
  larger than this slice, and unsafe to fake with regexes.
- A versioned wire schema only when a second implementation exists;
  one core and thin adapters until then.

## Rejected

Cloud whole-screen and Live defaults, unsigned quarantine-stripping
installs, a README ahead of the release, star and search-engine hype,
simulated latency as a headline, a global confirmations-off switch, a
model score as a gate, sensitive plain-text logs, three implementations
kept in sync by megabytes of fixtures, and copying any code, text, or
look.

## UNVERIFIED

All Freefall runtime behaviour (no install, by design), whether its
main fixes close its issues on devices, and every device claim for our
core: no real capture, microphone, speech model, input, or timing has
run through `deskflow.py` yet. Tests prove the contracts, not the desk.
