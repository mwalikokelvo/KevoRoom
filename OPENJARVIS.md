# OpenJarvis harvest (Dec 15, 2026)

Verified live; no install, no spending, no keys, no code copied.
Full study: workspace openjarvis-study/REPORT.md. Registry 88 -> 96.

open-jarvis/OpenJarvis, Apache-2.0, 21,991 stars, 5,441 forks, created
2026-02-15, pushed 2026-12-15, desktop 1.0.5 Nov 11. Stanford Hazy /
Scaling Intelligence, Intelligence Per Watt. Python+Rust+TS, Tauri
desktop Win/mac/Linux, ~5 GB disk, Python 3.11-3.13. Installer uv+venv+
Ollama+qwen3.5:2b starter ~1.5 GB; `jarvis init` hardware detect ->
engine/model, `jarvis doctor` health. Agents: morning_digest spoken
briefing (cloud TTS default, kokoro local; 9b guide/4b minimal),
deep_research citations, monitor_operative memory/compression,
orchestrator, native_react, operative, native_openhands CodeAct, simple.
Scheduler SQLite once/interval/cron, 60s daemon poll, optional not
default-wired, pause/resume/logs. Connectors read-only: one Google OAuth
Gmail/Calendar/Tasks/Contacts/Drive, Oura/Strava/Spotify/Slack/iMessage
(SendBlue+ngrok)/weather/GitHub/RSS. Per-call tokens/latency/GPU energy +
cloud-equivalent $ dashboard, opt-in Supabase leaderboard. PostHog opt-in
(Enter/Y, dark-ish), no chat content, UUID, 365d. Guardrails secret/PII/
file-policy warn/redact/block, default-deny shared/server, loopback
default. Skills agentskills.io, Hermes/OpenClaw 13.7k import = supply
chain risk.

Against AnF Kevo: 8.3 GB laptop, 4B pinned residency, instant 44/44,
deterministic wake, second-brain, pruning cache 99.5%, generation paging
bottleneck. Python+Ollama+9b presets fit RAM no better; duplicates much.

## Queued gated (original mechanisms)

1. Morning digest preset sections+spoken+cache/history+good-morning
   trigger, local TTS only (AnF).
2. Cost/energy/latency per-call dashboard local-only, no leaderboard.
3. Doctor/data-boundary scan UI (AnF+KevoRoom).
4. Scheduler SQLite pause/resume/logs for monitors (shared).
5. Hardware-tier init presets (AnF, extends first-run gate).
6. Guardrails secret/PII scan pre/post (shared).
7. Trace energy/latency benchmarks into existing .learn promotion.

## Rejected

curl|bash / irm|iex install, cloud TTS default, leaderboard/giveaway,
PostHog, bulk skill import, SendBlue/ngrok channel, CodeAct shell
default, replacing llama.cpp with Ollama without benchmark (same-model
test already queued).

## Addendum: corrections-mining video (Dec 15, 2026)

"There was never a Jarvis": Jev = TypeSafe decision model, typed
Choice/Score/Noul probabilities, no prose, ~130 ms, $0.042/M input
tokens free output, key required, history to cloud API (privacy cost),
32k state limit, claimed no fine-tuning on customer data. Workflow:
export history, cheap classifier flags wrong chats (too verbose / wrong
/ made user repeat), expensive model reads only flagged, patterns in 3+
chats with quotes/counts, latent-space instructions <1500 chars, silent
pre-answer check. Ours (memory + nightly alignment synthesis + .learn
gate evidence/PR/CI/review + second-brain compile/lint/provenance) is
stronger on promotion/privacy, weaker on systematic counts/quotes mining.

QUEUED gated: 1) corrections-mining loop local classifier/instant
heuristics first, 3+ threshold counts+quotes, quotes private/local never
bundled/committed; 2) instruction compiler <1500 chars draft for user
approval; 3) silent pre-answer checklist, no extra model call on 8 GB.
REJECTED: sending private history to Jev by default (optional only with
explicit consent + redaction). Registry 96 -> 100.
