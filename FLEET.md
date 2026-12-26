# Fleet routing

Outcome: every job lands on a machine that is awake, capable, and allowed —
or queues with a stated reason. Never on a sleeping laptop, never on
hardware that cannot do the work, never with silent access to the
controller's data.

## The three layers (pattern, original implementation)

1. **Network** — one private network so machines reach each other from
   anywhere, each with a stable private address. Transport choice stays
   with the runner layer; this module does not open connections.
2. **Orchestration** — `kevoroom/fleet.py`: declare machines (role, real/
   virtual, OS/arch, always-on, awake, capabilities, load), declare jobs,
   get a placement with human reasons plus a rejection reason per machine
   that was passed over.
3. **Workers** — distinct jobs per machine: CI and Windows/Linux VMs on
   the always-on Linux box; iOS/macOS builds and macOS VMs only on
   Apple-silicon hardware; overflow compute to whichever worker is freer.

## Rules encoded

- Sleeping machines get **zero jobs**, however capable.
- Workers beat the controller for placement: work survives the lid closing.
- Apple-platform kinds (`ios-build`, `macos-build`, `macos-vm`) require
  Apple-silicon hardware even if another machine claims the capability —
  arm64 macOS cannot be virtualised on Intel/Linux hosts.
- Access is asymmetric: controller → workers **full**; worker →
  controller **read-only + approval per read**; worker → worker **none**
  by default. A job that needs controller data is flagged
  `approval_required` at routing time, before anything runs.
- No eligible machine ⇒ **queued** with reasons, never misplaced.
- Batch routing counts placements toward load, so overflow spreads;
  routing is deterministic (same fleet + jobs ⇒ same placements).

## Check

`python -m unittest tests.test_fleet -v` — sleeping-controller, VM/CI
placement, Apple-silicon gate, approval flag, queue-instead-of-misplace,
load balancing + determinism, access matrix, summary counts, validation,
escaped board rendering.

`render_board(machines, decisions)` returns a self-contained HTML fleet
board (machines, states, placements, access rule) for screenshot proof.

## Not in this slice

Live machine discovery/heartbeat, actually dispatching to the chosen
machine (runner layer), idle-compute borrowing, and any account/subscription
pooling — the last is out permanently: subscriptions are per-account and
are never pooled or shared through a proxy.
