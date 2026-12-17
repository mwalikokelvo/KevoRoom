# Swarm budget guard + local endpoint

Source: Hermes Agent + Unsloth swarm video, Dec 17, 2026. Mechanisms
only, original code, nothing installed, no code or text copied.

## What the video showed

- A local inference endpoint on 127.0.0.1 whose token is scoped to
  inference only — the token can run the model, not administer the
  machine.
- Custom endpoints that auto-detect their API mode, discover the
  models actually served, and offer a test button before you commit.
- Wake word, routines, inbox, market, effort levels, read-aloud.
- The cautionary centre: a swarm that burned about $8,215 of tokens.
  Many agents, no hard budget, nobody watching the meter. The lesson
  is not "swarms are bad"; it is that a swarm without a mandatory cap
  is an open tap.
- The showcased model at 24.47 GiB cannot run on an 8 GB laptop.
  Size honesty belongs in the picker, before download, not in a
  crash after it.

## Built (`kevoroom/swarm.py`)

- `LocalEndpoint`: loopback literal only (127.0.0.1 / ::1;
  `localhost` refused because a resolver can point it elsewhere),
  no credentials/query/fragment in the URL, inference-only token
  (admin/settings/training/files refused in code, token never in a
  snapshot or repr), API-mode auto-detect (OpenAI-compatible
  `/v1/models`, then Ollama `/api/tags`; unknown is named, never
  guessed), model discovery with RAM-fit verdict (weights above 70%
  of RAM page rather than run, and cannot be selected), test button
  that burns zero tokens. Transport injected; tests touch no network.
- `SwarmBudget`: positive token, cost (integer micro-dollars), step
  and agent caps required before the first call — there is no
  unlimited setting to forget. Reserve before a call (reservations
  count, so parallel agents cannot each spend the same headroom),
  settle after; unknown usage charges the full reservation. Crossing
  a cap is a hard stop that halts the swarm and stops its running
  lanes with the reason named. Per-lane token cap optional. Effort
  levels bound a single call's estimate. Alerts at 50/80/100%.
  Raising a cap takes the owner plus a reason and leaves an audit
  entry. Local inference prices at $0 and is still bounded by
  tokens, steps and agents, because paging an 8 GB laptop is its own
  bill.
- Lane status reuses `lanes.LaneBoard`: every swarm agent is a visible
  background lane in the pill, never hidden work.

## Already ours / allocated elsewhere

- Wake word: push-to-talk default, always-listen only with consent
  (pill, #56). A wake word is a consent state, not a default.
- Routines: automation + scheduler cores exist; swarm routines must
  carry a budget object or they do not start.
- Inbox / market: room inbox and private marketplace exist; no
  second copy.
- Read-aloud: AnFBooks narration and AnF voice own this; KevoRoom
  ships no speech engine.

## Queued gated

- Wire `SwarmBudget` into partner dispatch so every multi-agent run
  in the room reserves against a named budget, with the meter in the
  UI (screenshot proof).
- AnF local-endpoint settings using `LocalEndpoint` against the real
  laptop server; device proof, real model list, UNVERIFIED until then.
- Overnight swarm preset: local-only, token/step caps from the
  machine, morning report of used vs cap.

## Rejected

- Unlimited or warning-only budgets; cloud swarm defaults; LAN/remote
  "local" endpoints; tokens that can administer; selecting a model
  the machine cannot hold; typing model names from memory instead of
  discovering them.

UNVERIFIED: real endpoint on the laptop, live swarm run, UI meter.

Threat model, plainly: this is a guard inside a trusted orchestrator,
not a security boundary against in-process code. Budgets are in-memory;
persistence is part of the dispatch-wiring slice. The injected
transport must not follow redirects. `guarded_inference` is the only
sanctioned swarm-to-model path: reserve first, provider max_tokens
bound to the reservation, mandatory cost estimate (explicit 0 = local).
