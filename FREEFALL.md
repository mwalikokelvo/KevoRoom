# Freefall harvest (Dec 16, 2026)

Verified live from primary repo `walidboulanouar/freefall` (GitHub API +
README), no install, no code copied. Video claims checked:

- MIT licence. Created Dec 15, 2026; ~19.8k stars / ~3.6k forks /
  ~1.35k open issues within two days — star signal unreliable, not trust.
- macOS 14+ Apple silicon primary; Windows MSI (unsigned) and Linux
  AppImage are preview assets in v0.2.0 (Dec 15, 2026). Intel Mac no.
- Install routes include a curl-pipe-to-shell one-liner (SHA check claimed,
  quarantine cleared by installer) and an unsigned DMG. Rejected here:
  never pipe remote code to a shell; pin + hash + inspect instead.
- Models: any-model planner (cloud OpenAI/Anthropic/Gemini/OpenRouter,
  local Ollama/LM Studio/vLLM, ChatGPT plan via Codex CLI), fast typed
  decision model, realtime/computer-use providers. Keys in Keychain.
- Screen + mic: continuous change-gated screen stream, push-to-talk
  hold Ctrl+Space, partial transcripts, starts acting before you finish
  (streamed one-command-per-line execution). Local Whisper STT option;
  Live mode streams voice+screen to cloud model. Offline only for demo,
  local models, heuristic decider, local STT/TTS — cloud planner means
  screen/voice leave the machine. "Offline" is not the default claim.
- Four modes: Dry-run (plans, clicks nothing), Background (acts in
  target app, pointer never moves, app default), Drive (real pointer,
  user touch takes over), Guide (explains/points/draws, never acts).
  CLI stays dry-run unless live flag. Confirm countdown pill with
  Cancel/Now for send/delete/pay/password. Esc twice stops; touching
  mouse/keyboard pauses drive/dry-run.
- Six clocks per action (observation/transport/inference/dispatch/app
  response/feedback) logged locally; replay/bench tooling. Instant
  no-model commands ~1ms through same safety gate. MCP server + brain
  WebSocket so other agents act through same gate. Per-app notes sent
  only while that app is target. Exclude-app from capture; Private mode
  single-app capture, never falls back to whole display.

## Vs ours
Already had: pill states, lanes, safety-check, confirm class, kill
switch, barge-in, instant commands, tier router (private Tier A/B wall
stronger than any-model), corrections/optimizer.
Gap built this slice (`kevoroom/pill.py`, original code): action modes
dry-run (new default) / guide / background / drive (explicit enable,
idle only), acts + pointer_moves in snapshot, user takeover stops
drive/dry-run foreground only, step list with per-step timings,
30s confirm countdown whose expiry stops and never auto-approves.

## Queued gated remainder
Mode switch UI + AnF wiring with screenshot proof; six-clock timing
log + replay in AnF; per-app notes scoping; exclude-app/private
capture in AnF screen lane; MCP-through-safety-gate for partner
agents; Esc-twice stop in AnF; starts-before-finish partial-transcript intake (deterministic
first, paged local model cannot hold cloud latency on 8.3GB).
Rejected: curl|sh install, unsigned-binary trust, cloud screen/mic
streaming as default, star-count trust, copying code/look.
UNVERIFIED: real-device mode behaviour, Windows preview quality.
