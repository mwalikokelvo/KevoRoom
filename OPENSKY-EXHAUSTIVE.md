# OpenSky exhaustive re-study (Dec 16-17, 2026)

Primary repo `saadkamal/opensky` via GitHub API: README, SECURITY,
ROADMAP, DESIGN + design/FLOWS/SCREENS/COMPONENTS, docs commands/cli/
costs/fast-voice/latency/linux/local/benchmarks, releases, open issues,
506-file tree. No install, no code/text copied; mechanisms only.
Cross-checked against #76 (numbered controls) and #77 (desk remainder,
merged green before this slice). Below is everything else found.

## Verified update
MIT, created Dec 14 2026, ~3.3k stars/481 forks/87 open issues at
recheck, v0.8.0 Dec 16 with signed/notarized Mac, Windows setup+zip,
Linux AppImage+tar, SHA256SUMS, latest-*.yml update metadata. Rapid
releases (0.3 to 0.8 in two days): attention, not trust; behaviour
changes between versions. Design system in repo is explicitly NOT yet
the shipped app look ("prototype is the design") — screens are plans.

## Missed lessons, now built (kevoroom/deskguard.py, original)
- Approval bound to preview: window id + display geometry + per-step
  target fingerprint; focus re-checked before every key/typing step
  (issue #180: keys approved for one window reaching another).
- Allow-once means one batch; mismatch cancels remainder for fresh
  approval; timer expiry is never consent.
- Uncertain native press stops, never retries (double-click risk).
- Visible-effect check is area-local with a second sample; unchanged
  skips dependent steps; changed is feedback, never proof of
  payment/save success.
- Headless/CLI approval: fresh 4-digit code on controlling terminal,
  every step incl. typed text listed, piped "yes" approves nothing,
  no terminal = approval batch rejected, code single-use so earlier
  typed keys cannot approve later. JSON action output is sensitive
  (typed passwords appear) — treat logs as secrets.
- Custom gateway hygiene: HTTPS remote / HTTP loopback only, reject
  credentials/query/fragment in stored URL, host/port/scheme/path
  change clears saved key + auto-listen, trailing slash does not,
  never borrow another provider's key, refuse plain-text key store.
- Login start never enables mic/screen even if listen-on-launch set.
- Paste workaround restores old clipboard unless user copied new.
- Follow-up context: "a little more" repeats scroll 200 within 15s;
  intervening command/Stop clears direction.
- Cost honesty: activity profiles, live sharing charges through
  silence and history reprocessing, local/built-in zero, estimates
  labelled, check provider dashboard; dedicated-key 15-min test x4.

## Missed lessons, queued gated (with reason)
- Practice coach onboarding: 3 tasks (do it / show me / ask me first),
  setup never dead-ends, suggested AI with rest one level down.
  Needs AnF UI + screenshot/device proof.
- Design rules as tests: one main button verb-named, headings <=6
  words, plain words not error codes, no exclamation/emoji/please,
  13px min, 4.5:1, meaning never color alone, tokens only with
  legacy ratchet that can only go down, screen needs picture+reason+
  flow place or test fails. Allocate shared UI gate, all apps.
- i18n depth: every string translated, 40% expansion room, dir=auto,
  60+ language guides, local phrases per language incl. numerals;
  native-speaker review of permission/stop wording. Spanish app first.
- Workflow inspect-without-replay (#229), filter numbered controls by
  name before 48 cap (#227), repeat voice check from Settings (#228),
  manual step completion recognised on replay (#149, must not click
  Next twice), false takeover on empty snapshot (#249).
- Capture lifecycle: failed capture releases stream, Stop ends
  sharing even while request opening, tray Stop when bar hidden.
- Pointer tolerance settings (sensitive 5/6px, standard 10,
  controller 16 + drift 25px/s hard stop 64) — gamepad reality;
  false-pause issues #212/#220 show tolerance is a trust feature.
- Latency method: early transcription during pause, exact commands
  skip model+screenshot, unchanged-screen note instead of resending
  frame (but settled re-send after change+wait adds an image),
  smaller screenshots, published raw timings + reproduce scripts.
- Local route depth: loopback random port + secret path Whisper,
  exits with app, no audio saved; disable cloud features/network
  sharing for true offline; model metadata checks cannot authenticate
  another local program — say so.
- Clipboard/clipboard-manager warning: screenshot replaces clipboard,
  sync/history may keep copies; recordings to local files.
- Update check discloses IP to GitHub; daily opt-in; digest from same
  release cannot stop compromised release account — say so plainly.
- Supply chain: lockfile registry/SHA-512/install-hook check before
  install, ignore-scripts, audit moderate+ fails, pin actions to full
  SHAs, never run PR code privileged/with secrets, fork workflow
  inspect, signing separate from publishing, regression test must
  exercise failure path (focus change, stop during wait, broken
  preview cancels, bar cannot approve itself).
- Governance/roadmap honesty: released vs merged vs needs-testing
  distinguished, priorities reliability before providers, proposals
  expanding access need consent model + safe stop + failure test,
  sample data in bug reports, private vuln channel, coordinated
  disclosure, never send the exposed key in a report.
- Platform truth tables: per-OS words (menu bar/tray), permission
  shapes, shortcut conflicts ("taken" screen), elevated windows and
  Smart App Control (#157) as first-class failure screens, Linux
  portal indicator/restore token, never root/disable sandbox to fix.
- Conversation: temporary thread, recent-exchange resend limits,
  custom instructions plain text (keep secrets out), follow-up
  questions about conversation, greeting optional and never turns
  mic on, wake phrase is not consent to listen.

## Rejected / not ours
Never-ask and clicks-only approval reductions; cloud live screen+mic
streaming as default; plain-text workflow store without integrity;
star-count trust; copying look/words/code; depending on a days-old
project; MCP driving surface until consent/stop/failure gates proven
(#182); private-LAN HTTP gateways (#226) without explicit risk design.

## Allocation
KevoRoom: deskguard core + registry. AnF: focus/display/fingerprint
observations, practice coach, capture lifecycle, tolerance settings.
AnFSpanish: i18n phrase depth. All apps: design-rules test gate.
UNVERIFIED: real window/focus behaviour on device (AnF side).
