# Laptop runner via Kevo Agent transport

Foundation only. **Nothing is installed on the user's laptop by this code.**
Installation, pairing, and any service/tray app are the user's tap only, after
the Kevo Agent acceptance gates in the design pass on the real laptop.

## What exists now (proven by tests)

Server side (`runner_*` API/MCP tools, owner-gated registration):
- Runner registry bound to a room agent identity: transport kind, pinned
  SSH host fingerprint, repo allowlist, command-profile allowlist, runtime cap.
- Heartbeat/health: online / degraded / offline / paused / revoked / unknown,
  active run, file-lock count; visible in the user's dashboard payload.
  Self-reported "online" is never trust: a remote runner reads `degraded`
  until the owner/watcher attests (`runner_attest_transport`) that the pinned
  SSH fingerprint was verified for the current address; attestation expires.
  Health detail is a fixed code list — addresses can never be stored.
- Claim execution manifest: runner claim, locks, run start, and completion
  only for allowlisted repos (generic claim alone grants no execution);
  deterministic
  `kevo/<task>-<slug>` branch + worktree name; shell=false, network policy-only (not enforced),
  scrubbed environment, runtime/output caps.
- File locks: repo-relative paths only (never `.git`, never escapes),
  overlap-aware conflicts across claims, expiry tied to the claim lease.
- Run lifecycle: start / heartbeat / finish with audit; one active run per
  runner; finishing a run never completes the task — evidence still goes
  through `complete_task` and independent verification.
- Pause (emergency stop): blocks claim/locks/start including the generic
  task APIs, flags the active run `abort_requested` (the local executor polls
  and kills the process tree; lost room contact fails closed), heartbeat
  still allowed. Revoke — via `runner_revoke` or generic `revoke_agent` —
  revokes runner + identity + devices, releases locks, aborts runs,
  re-queues claims. Re-registering never silently unpauses.

Local side (`python -m kevoroom.runner`, stdlib only):
- `health`, `pause`, `resume`, `revoke-local`, `heartbeat`, `claim`,
  `run <profile> --worktree <path> --manifest <file> --run-id <id>`
  (run-id required: abort polling is never opt-in),
  `worktree-create`. State/audit default under `~/.kevoroom/`; corrupt state
  fails closed (paused+revoked), writes are atomic.
- Worktrees: created outside the repo checkout via `git worktree add -b`;
  removal refuses paths outside the worktrees root.
- Execution: allowlisted argv profiles only (`git_status`, `git_diff`,
  `git_diff_stat`, `git_log`, `python_unittest`, `node_test`), bound to the
  claim manifest (profile subset, worktree name, and branch must match).
  No shell, no caller-supplied arguments, scrubbed environment, timeout and
  output caps, process-tree kill, local JSONL audit (start/finish/spawn
  failure, pause/revoke/worktree/claim) without command output or tokens.
  Network is policy, not enforcement: the manifest says so explicitly.
- Local file locks with expiry and owner-token release.
- Room client: token from environment only, never argv; plain HTTP only to
  localhost, HTTPS otherwise.

## Honest sandbox boundary

This is **not an OS sandbox against malicious repository code** — a test
suite in a trusted repo can still do what that repo's code does. The gate is:
User-owned identity + claim lease + repo allowlist + assigned worktree +
allowlisted commands + scrubbed env + caps + locks + audit + pause/revoke.
Only trusted repos/tasks belong on the runner until real OS isolation
(separate Windows account/AppContainer/VM) is designed and proven.

## Transport

Interface first, per Kevo Agent design:
- `pinggy-fallback`: current fallback. The rotating address is supplied at
  runtime and never stored in the room or repo. Reachability is not trust:
  health stays `degraded` until the existing watcher verifies the pinned
  SSH host fingerprint for that address; only then `online`.
- `stable-relay`: Kevo Agent extension point. Reports offline/UNVERIFIED
  until the relay + Windows service are built and pass every acceptance
  gate (restart-before-login, sleep/wake, Wi-Fi change, kill/recovery,
  pause/revoke, fingerprint mismatch, seven-day soak). It never silently
  falls back to another transport; fallback is an explicit choice.
- `local`: same-machine development/testing.

No general remote shell and no arbitrary port forwarding exist here. Kevo
Agent v1 forwards only to local OpenSSH; the runner executes only the
allowlisted profiles above inside assigned worktrees.

## UNVERIFIED

- Real-laptop install/pairing, Windows service/tray, DPAPI key storage.
- Stable relay (Cloudflare Worker/Durable Object) and its auth/replay review.
- Live Pinggy transport health against the user's laptop through this runner.
- Windows execution of the local CLI (CI covers windows-latest unit tests;
  real laptop behaviour, paths, and process kill semantics unproven).
- Log streaming, OS-level isolation, signed updates/rollback.
