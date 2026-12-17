# DeskDive harvest (Dec 16-17, 2026)

Primary source verified live via GitHub API: lymvista/DeskDive
README, SECURITY, GOVERNANCE, CONTRIBUTING, NOTICE, docs/macos,
docs/wayland, example routing config, skill file, releases, issues,
pull requests, full tree. No install, no clone, no code or text
copied. Mechanisms only, original code. Their install instructions
were not followed.

## Verified facts

- Created Dec 15, 2026; about 1.35k stars / 148 forks / 12 open
  issues (23 issues+PRs) at check. Two days old: attention, not trust. Solo
  maintainer on Linux X11 per GOVERNANCE; open intake, strict merge
  bar; real-hardware reports count as core contributions.
- License MIT OR Apache-2.0. NOTICE credits design/protocol
  influences (freefall, open-skydive, opendyv, OPENDIVE Apache
  portions, Dexter) and states no upstream code or weights bundled;
  GPL helper explicitly excluded. Dependency licenses tracked.
- Native Rust single binary, claimed 16.3 MB stripped, no Electron.
  Optional Python GPU workers are separate; core runs without
  Python/Node/CUDA. Binary-size impact must be recorded per PR.
- Releases v0.1.0 Dec 15, v0.1.1 and v0.2.0 Dec 16, 2026, with
  SHA256SUMS and archives for Windows x64, macOS Apple Silicon and
  Intel, Linux x86_64 and ARM64 (about 5.4-6.2 MB archives).
  Windows not Authenticode-signed; macOS not notarized in v0.2.0;
  prebuilt macOS predates ScreenCaptureKit bridge on main. Linux
  X11 live-tested; native Wayland capture feature-gated, input and
  HUD not merged, so native Wayland is read-only by design.
- Install routes include pipe-to-shell scripts: rejected for us,
  never pipe remote code to a shell. Direct archive plus checksum
  is the safer shape; unsigned still means verify before run.
- Models: routing splits speech / brain / motor / verify profiles.
  Brain fast vs reason, live voice+screen, local Ollama, any
  OpenAI-compatible endpoint, Responses adapter, aggregate gateway.
  Motor direct coordinates, local grounding, optional VLA worker.
  Verify OS predicates first, visual verifier only when local
  checks are inconclusive. Keys from environment or a 600-perm env
  file, never literal secrets in config, redacted in diagnostics.
- Safety: physical mouse past deadband or any key pauses and
  releases held inputs; double-Escape or HUD Stop terminates;
  destructive actions freeze in Reviewing until a physical local
  Confirm click; MCP/model/synthetic input cannot confirm; HUD
  excluded from capture frames, capture fails explicitly rather
  than returning stale coordinates or the visible HUD; repeat-
  action loop guard; stale-coordinate envelope fences actions.
- MCP stdio server: observe (HUD-excluded screenshot + geometry),
  act (one action, envelope-fenced, destructive pauses), annotate
  (click-through circle/box/arrow/label, empty clears), status,
  resume, stop. Headless mode skips HUD. Print-config is
  non-destructive: add one entry, never touch existing providers
  or environment. Stdout is JSON-RPC only, diagnostics to stderr.
- Doctor/bench JSON: zero-key readiness first, each failed check
  carries one fix line, doctor discloses it TCP-probes configured
  model hosts. Benchmarks name hardware, condition, n, p50/p95:
  capture 5.74 ms p50 1080p X11, control loop 49 ms/step in
  Xvfb (n/p50/p95 named); stop ack 10.74 ms and GPU pointer
  about 25 ms/step on RTX 4090 have no n/p95 in their table. Self-reported on high-end hardware; our 8.3 GB laptop
  with integrated graphics is a different claim scope entirely.
- What-leaves table per mode: local nothing; cloud turn-based
  screenshots+prompts per turn; live mic PCM plus periodic
  screenshots continuously while active, warned plainly.
- Open issues are honest gaps: multi-monitor capture illegible,
  fixed 60 s model deadline, speech onset failing on laptop mics,
  WASAPI glitch ending session, launch_app opening Explorer,
  doctor GPU/platform wording, HUD notch/Retina sizing, Wayland
  compatibility. Recent merged work: eased pointer travel,
  demand-paced motor steps, screenshot pruning in chat history,
  duplex speech onset with instant local reflex, session backend
  detection remembered once with explicit override/forget.

## Vs Skydive / Freefall / OpenSky / ours

- Skydive: proprietary, macOS, cloud video, paid tiers. DeskDive
  answers with any-model, three desktops, local option, MCP.
  Interaction contract already ours (pill, lanes, confirm).
- Freefall: MIT, macOS-primary, unsigned Windows preview, modes
  dry-run/guide/background/drive already built in pill (#75).
  DeskDive is cross-platform Rust with stronger envelope/takeover
  discipline and doctor/bench evidence shapes.
- OpenSky: MIT Electron, signed installers, numbered controls
  (#76), workflow replay (#77), bound approval (#78), remainder
  follow-up (#79). DeskDive adds brain/motor/verify separation,
  physical-takeover deadband, HUD-exclusion fail-closed, MCP
  confirm-unreachable, repeat-loop guard, ROI flicker diff.
- Ours already: pill modes/states, lanes, numbered badges,
  desk replay/audit, deskguard bound approval, three tiers with
  Tier B private refusal, instant commands. Not rebuilt here.

## Littlest lessons

- Envelope every action with revision + geometry + monitor; stale
  coordinates are refused, never best-effort clicked.
- Takeover is a deadband, not a mode: owner input pauses first,
  releases held keys/buttons, resume is explicit and owner-only.
- If a backend cannot guarantee takeover + local confirm, it is
  read-only. Observe/annotate/wait/stop only.
- Capture must prove HUD exclusion or fail; a frame containing
  our own overlay poisons model reasoning.
- Verify cheap first: OS predicates and ROI pixel diff, visual
  model only when inconclusive; flicker cells (clock/cursor) make
  a diff inconclusive, not changed.
- Doctor before keys: zero-account readiness, one fix per failed
  check, network probes disclosed. Bench with n/hardware/condition
  or it is marketing.
- Print-config, never rewrite host config; stdout purity for
  stdio protocols; diagnostics to stderr.
- Repeat identical action = loop signal: park in review, do not
  click forever. Deadline configurable but bounded; slower local
  planners need headroom, not infinite waits.
- Prune prior screenshots from chat history; raise vision detail
  only where the provider benefits. Eased pointer travel and
  demand pacing read as care, not teleporting.
- Session backend detected once, remembered with consent,
  explicit override and forget; ambiguous non-interactive choice
  logs its reasoning instead of prompting into a protocol stream.
- Size budget as a merge gate: record dependency size impact.
- Governance honesty: released vs merged vs needs-testing are
  different states; hardware reports unblock merges.

## Built this slice

kevoroom/controlplane.py + tests/test_controlplane.py (30 tests):
ControlSession states active/paused/reviewing/terminated with
revision-fenced envelope actions, HUD-exclusion fail-closed
observe, physical-takeover deadband pausing and releasing held
inputs, owner-only resume, stop releasing everything, destructive
confirm reachable only by local owner (absent from MCP surface),
repeat-action loop guard parking in reviewing, capability
degradation to read-only without input/takeover/HUD guarantees,
click-through annotation validation with TTL and clear-on-empty,
brain/motor/verify route_plan with Tier B private refusal, live
cloud private refusal, bounded deadline, visual-verify-only-if-
inconclusive, flicker-tolerant roi_diff, doctor_report fix lines
with probe disclosure, bench_report percentiles with named scope,
mcp_dispatch observe/act/annotate/status/resume/stop.

Allocation: KevoRoom shared deterministic core; AnF device side
(capture, input injection, overlay, ears) UNVERIFIED; AnFBooks
and AnFSpanish no slice.

## Queued gated remainder (with reasons)

- AnF wiring: real capture with HUD exclusion proof, physical
  takeover detection, overlay annotations, screenshot/device
  proof. Reason: device behaviour is the pass/fail check.
- Eased pointer travel + demand-paced motor steps with timing
  log. Reason: needs AnF pointer surface and device feel test.
- Screenshot-history pruning + per-provider vision detail in
  tier router. Reason: token/cost evidence on real providers.
- Duplex speech onset gate + instant local reflex while model
  thinks; mic glitch resilience. Reason: real mic/device proof,
  their own issues show laptop mics failing.
- Session backend detect/remember/forget for AnF platforms.
  Reason: per-OS backends do not exist in AnF yet.
- Doctor/bench CLI surface in AnF with zero-key first run.
  Reason: core shapes built here; CLI wiring is AnF-side.
- Multi-monitor active-display capture scoping. Reason: needs
  real multi-display hardware proof.
- Size-budget gate for AnF dependencies. Reason: measure current
  artifact sizes first, then set the budget.

## Rejected

- Pipe-to-shell install and agent auto-install skill execution:
  remote code into shell/agent without owner review.
- Unsigned binary as trusted by default; checksum verify first,
  signing still owed on their side and ours.
- Cloud live mic+screen streaming as default; private work stays
  local or Tier A, live only explicit and labelled.
- Confirm via MCP/model/synthetic input; never-ask approval.
- Benchmark claims transferred to weaker hardware; RTX 4090
  numbers say nothing about an 8.3 GB integrated-graphics laptop.
- Copying code, text, assets, or UI; mechanisms only.

Registry 133 -> 135. Device side UNVERIFIED.

Deliberate divergences, stricter than DeskDive: MCP resume cannot
resume paused/stopped sessions here (owner-only, terminated final);
point clicks with destructive labels park in confirm; no mode is
act-capable before observation. DeskDive keyword gate, point-click
bypass, MCP resume, and headless-without-confirm-surface are
rejected shapes, recorded from exhaustive review.
