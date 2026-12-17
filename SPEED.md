# Speed — 25-fix audit (Dec 17, 2026, measured)

Private loopback room (127.0.0.1:8765, SQLite, stdlib) with a phone
PWA reaching it through a tunnel, so page weight is real and CDN/SSR
are not. Seeded bench: 30 agents, 20 rooms, 40k messages, 10k tasks,
3k decisions, 50k audit rows; best-of interleaved rounds on a loaded
shared VM, so treat ratios as the signal, not absolutes.

**8 OK · 11 violations · 6 N/A.** Backend violations fixed here;
frontend ones are named, not hidden (a bot/automation UI lane is in
flight in `app.js`, so this round deliberately stayed backend).

## Fixed

- **DB indexes (was: 4 indexes total, none for any list).** Every hot
  list was `SCAN` + temp b-tree. Added 9 core + 6 work indexes
  (messages room/created, tasks room/status/owner, members agent,
  decisions outcome/approver, devices, audit, conv messages, runs,
  notifications, participants, conversations, routines), additive on
  start. `list_messages(50)` 7.99 → 0.29 ms; digest 23.9 → 15.9 ms;
  plans now `SEARCH ... USING INDEX`.
  Trap caught by measuring: inbox mentions (`%substring%` LIKE)
  regressed 19 → 296 ms because the planner looped the new room index;
  that one query is pinned `NOT INDEXED` with the reason in code.
  Mentions still scan all messages — FTS is the real later fix.
- **N+1 presence.** 1–2 queries per agent, on every 15s dashboard
  poll → 3 queries total. Claim visibility (owner/self/member only)
  test-pinned. Residual: `work._summary` still does ~6 lookups per
  conversation (≤200), now all PK/index lookups; batching it is a
  bigger, riskier rewrite than its measured cost today.
- **Pagination.** Messages/dashboard/conversations were already capped
  (50–200). Inbox decisions + queued tasks were unbounded and
  unordered → oldest first, LIMIT 200. `list_tasks` gains opt-in
  `limit`/`offset`; the default stays the full list on purpose, so no
  partner silently loses claimable tasks to a page size. The inbox
  reports a per-section `truncated` flag (cap+1 fetch), so a capped
  inbox never looks complete. Activity enrichment read every run
  ever on every poll → runs only for conversations on the board
  (≤200 task rows). Residual, honestly: it still reads every
  unarchived conversation to build the task map, and every run of a
  board conversation, not just the latest per conversation.
- **Caching / browser cache / gzip.** Everything was `no-store`,
  uncompressed, re-read from disk per request, and the service worker
  is network-first — so every load re-sent the whole 132,043-byte
  shell. Shell files now: in-memory cache keyed by mtime/size, gzip
  (132,043 → 35,681 bytes), `no-cache` + ETag so unchanged loads are
  a 304 while shell security fixes still land immediately. API JSON
  stays `no-store` and uncompressed — tokens never ride a cache or a
  compression oracle.
- **Timeouts / connections.** Outbound calls already had timeouts
  (runner 30s, git 20s, gate 300s). The server itself had none and
  spoke HTTP/1.0 (fresh connection per asset and per poll) → HTTP/1.1
  keep-alive (all responses carry Content-Length) + 30s socket
  timeout. Rejects that never read the body (policy 403, chunked,
  bad/oversized Content-Length, 405) close the connection, so an
  unread body can never be parsed as the next keep-alive request.
  Residual: frontend `fetch` has no AbortController timeout.
- **Budget test** (`tests/test_speed.py`, inside the existing suite,
  no extra CI job): index/plan guards, shell ≤180k raw / ≤55k gzipped,
  gzip+ETag+304, API no-store, pagination, presence visibility.

## Violations left, named (frontend / payload lane)

- No skeleton (a "Loading…" status line), no optimistic UI.
- `load()` awaits dashboard, then recipes, optimizer, desk, pill and
  catalogue **sequentially** every 15s — these five can run in
  parallel; do it in the UI lane that owns `app.js` this week.
- `SELECT *` ×104. Mostly the row *is* the API payload, but dashboard
  task rows ship `prompt_gate` JSON the cards never render (up to
  4×50 rows per poll). Stripping it changes the API payload, so it
  needs a deliberate call, not a speed-round side effect.
- Mentions substring scan (above); `_summary` batching (above).

## OK already

Lazy/defer (deferred scripts, no page media) · debounce (no
per-keystroke network; local DOM filter, submit-driven Ask) · dedupe
(load guard, outbox idempotency keys, message nonce index) · unused
deps (stdlib; `cryptography` is client E2EE only) · third parties
(none; CSP `self`) · fonts (system stacks, zero webfonts) · job queue
(outbox + scheduler + routines) · cheap phone (35.7k gzipped shell,
lists capped — real-device feel UNVERIFIED).

## N/A, with reasons

WebP/AVIF (only PWA install icons; SVG in-page, PNG is what install
prompts want) · streaming AI (the room runs no inference) ·
virtualized lists (rendered lists capped at 50–100) · CDN (private
loopback; a CDN would be a leak, not a speed-up) · SSR (authenticated
PWA over a static shell) · code splitting (app.js is 17.9k gzipped;
splitting adds requests to save almost nothing).

UNVERIFIED: phone/tunnel feel, laptop install, dashboard end-to-end
timing under the user's real data (bench data is synthetic and far
larger than the live room).
