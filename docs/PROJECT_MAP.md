# Project map — roadmap audit (Dec 17, 2026)

Kevo Room audited against a generic vibe-coding roadmap, steps 1-9 and
11. Step 10 was not supplied, so it is not assessed and not counted.
This is a map, not a second copy of the docs: each item points at the
real evidence, says N/A where the item does not fit a private,
localhost-only, no-spending coordination room, or names the gap with a
severity and a gate. Nothing here authorizes a cloud migration, a
public launch, spending, or a workflow change.

Status key: **Present** (evidence in repo) · **Partial** (real, with a
named limit) · **Gap-gated** (absent; build only through the Prompt
Pyramid gate) · **N/A** (does not fit this app by design).

Baseline audited: `main` after #93 (design gate #89, motion #90,
security ledger #91, privacy defense #93), registry 170 capabilities, 700 tests
(1 skipped) green locally with `requirements-e2ee.txt` installed,
175 MCP tools listed, ~187 dispatch methods, 46 SQLite tables.

## Shape in one paragraph

Stdlib-only Python server (`kevoroom/server.py`, `ThreadingHTTPServer`,
loopback bind enforced) over SQLite (`kevoroom/core.py` plus per-domain
modules that create their own tables), one vanilla HTML/CSS/JS PWA
(`kevoroom/static/`), optional `cryptography` for client-side E2EE and
marketplace signatures only. No build step, no framework, no cloud
database, no outbound LLM/email calls from the server. That shape is
the reason several roadmap items are honestly N/A rather than missing.

## 1. Planning docs

| Item | Status | Evidence / limit |
|---|---|---|
| PRD | Partial | No `PRD.md`; product intent lives in `README.md` (thin core, rules encoded) + `COORDINATION.md`. Deliberately not duplicated here |
| DESIGN | Present | `UI.md` (original identity, screenshot gate), `DESIGN_GATE.md` (#89), `MOTION_UI.md` (#90), `kevoroom/design_gate.py`, `motion_ui.py` |
| TECH_STACK | Present | README run section + shape paragraph above; `requirements-e2ee.txt` is the only dependency file (client crypto only) |
| TASKS | Present | `COORDINATION.md` queue, Prompt Pyramid gate (`PROMPTING.md`, `kevoroom/prompting.py`); ungated = Proposed, unclaimable |
| ARCHITECTURE | Partial | Distributed per domain (`E2EE.md`, `AUTOMATION.md`, `MARKETPLACE.md`, `PUBLIC_ROOMS.md`, `GATE.md`, `LAPTOP_RUNNER.md`, `CLEAN_CORE_AUDIT.md`) + this map; no single diagram |
| DATABASE_SCHEMA | Partial | Schema is code: `core.py` SCHEMA (agents, rooms, members, messages, tasks, decisions, audit, settings, adapters, devices, room_key_wraps) plus domain tables in `work/automation/marketplace/public_rooms/runner/gate/github_sync/gitread/registry/optimizer/activity.py` — 46 tables, additive `ALTER TABLE` migrations in `core.py`. No generated schema doc |
| API_DOCUMENTATION | Partial | README examples (`/health`, `/api/<method>`, `/mcp`, `/webhooks/github`), `TOOLS` list in `server.py`, per-domain docs. No per-method parameter/response reference — gap G7 |
| USER_FLOWS | Present | `docs/USER_FLOWS.md` (added in this PR) |
| ACCEPTANCE_CRITERIA | Present | `docs/ACCEPTANCE_CRITERIA.md` (added in this PR) |
| README | Present | `README.md`, including honest limits per feature |
| .env.example | Present | Added in this PR: names only, empty values, every name read by code; `.gitignore` already allowed it |

## 2. One primary tool / workflow

| Item | Status | Evidence / limit |
|---|---|---|
| One workflow, not tool soup | Present | `AGENTS.md`: user decides, Dot owns queue, Codex builds, Kevo reviews/merges; Prompt Pyramid before building |
| Branch + PR, main locked | Partial | Convention + `GATE.md` merge queue in code, but branch protection is **not server-enforced** (private repo without Pro; verified via API Dec 17). A direct push is technically possible |
| CI green before merge | Present | `.github/workflows/ci.yml`: ubuntu + windows, Python 3.12, guard mirror, full unittest suite. No workflow change in this PR |
| Independent review | Partial | Rule in `AGENTS.md`/PR template and verifier != builder in core tasks; enforcement is human/agent discipline, not a server rule, and past PRs have merged without a second reviewer |

## 3. Frontend

| Item | Status | Evidence / limit |
|---|---|---|
| Responsive | Present | `static/styles.css` (9 media queries), `motion.css`, viewport-fit, mobile-first PWA |
| Components | Partial | Vanilla JS, no component framework: shared tokens/sections in one `app.js` (~1,500 lines). Fine at this size; splitting is a taste call, not a defect |
| State | Partial | Server is source of truth; browser holds token + UI prefs in `localStorage`, polling refresh. No client store/framework |
| UI/UX quality gate | Present | `UI.md` screenshot gate (desktop + mobile, no Done without proof), design gate #89, motion #90 |
| Accessibility / PWA | Present | Reduced-motion, large text, high contrast, focus; manifest + offline shell (`sw.js` network-first, API/tokens never cached). Real-device judgement UNVERIFIED |

## 4. Backend / database — this repo really has one

| Item | Status | Evidence / limit |
|---|---|---|
| Server | Present | `server.py`: loopback-only bind (`check_bind_host` refuses wildcard/LAN), 1 MB body cap, chunked rejected, generic 500s, CSP/nosniff/no-store/frame-deny headers |
| DB schema | Present | SQLite, 46 tables (see step 1); every install starts empty |
| CRUD | Present | Rooms, messages, tasks/claims, decisions, conversations, routines, automation, catalogue, moderation, runners, registry — create/read/update plus archive/revoke/rollback where deletion would destroy audit |
| Auth | Present | Per-agent `secrets.token_urlsafe(32)` tokens, SHA-256 hash stored only (`core.py auth`), revoked = refused, bootstrap owner then owner-only invites, no second owner, capability allowlist at registration |
| Authorization | Present | Owner-only (fresh DB re-check in `_require_owner`), owner-granted capabilities (`claim`/`verify`), emergency-stop pause gating, public rooms never grant decision/merge/release/spending authority |
| RLS | Partial | No database row-level security — SQLite has none. Equivalent is application-level and real: `_require_member` (incl. banned, public-read/join read-only), conversation participant checks (`work.py`), owner-scoped export/audit, paused agents get heartbeat only. Honest limit: one missed check in a new method is a hole, so new dispatch methods need an access test (see acceptance criteria) |
| Migrations / integrity | Partial | Additive, idempotent column migrations; **no foreign keys, no WAL, no busy_timeout** — gap G5 |

## 5. APIs

| Item | Status | Evidence / limit |
|---|---|---|
| REST / JSON | Present | `POST /api/<method>`, MCP JSON-RPC `/mcp` (`tools/list`, `tools/call`), `GET /health`; JSON in/out, object bodies enforced |
| API keys | Present | Bearer agent tokens (above); webhook secret and runner token are environment-only, never stored or in argv |
| OAuth | N/A | No third-party sign-in; private room, owner invites agents. Adding OAuth would add a cloud dependency for no user benefit |
| Webhooks | Present | `POST /webhooks/github`: HMAC-SHA256 over raw body before JSON parse, constant-time compare, repo binding optional, idempotent delivery IDs, fail-closed unconfigured. Live delivery UNVERIFIED |
| AI | Partial | The room coordinates AI partners (`ADAPTERS.md`, check-in contract, digest); the server itself makes no LLM calls. Three-tier AI is a gated design (`THREE_TIER_AI.md`), keys never bundled |
| Email | N/A | No sending. `email_norm.py` only stops alias duplicate registration |
| Storage | Present | Local SQLite + backup files; `encrypted_backup.py` passphrase ciphertext before any upload, no upload automation. Cloud storage N/A by design |

## 6. Testing

700 tests, 1 skipped, 52 test files, CI on ubuntu + windows.

| Item | Status | Evidence / limit |
|---|---|---|
| Unit | Present | Per-domain suites mirroring modules (`tests/test_*.py`) |
| Integration | Partial | Dispatch-level tests are broad; true HTTP-socket coverage is thin (`tests/test_pwa.py` serves the PWA with security headers) |
| E2E (Playwright) | Gap-gated | No browser E2E. `test_ui.py`/`test_pwa.py` assert shell, groups, manifest, offline rules statically. Plan in G8 — do not add a browser dependency to CI without the gate |
| API | Present | Dispatch, MCP, webhook signature/idempotency, rate-limit token-rotation test |
| Auth / access | Present | `test_hardening.py` (capabilities, paused reads, stale actor), public-rooms moderation, E2EE read locking, marketplace owner-only |
| Edge cases | Present | Guard, security ledger validators (#91), malformed types, secret scanner, claim leases, verifier != builder |

## 7. Security

Cross-checked against `HARDENING.md`, `SHIP_CHECK.md` (S01-S22),
`guard/` and the #91 security ledger — not re-listed here.

| Item | Status | Evidence / limit |
|---|---|---|
| Input validation | Present | Bounds/allowlists at registration and domain boundaries, secret scanner blocks token-like posts, body/params must be objects |
| Auth | Present | Step 4. Limits: bootstrap race G1, no token expiry/rotation G4 |
| RLS-equivalent | Partial | Step 4: application-level membership/participant/owner checks |
| SQL injection | Present | Parameterized queries throughout; the three f-string SQL sites interpolate only hardcoded table names (`core.py` migrations/export) or `sqlite_master` names (`hardening.py`), never caller input |
| XSS | Present | Frontend renders with `textContent` (no `innerHTML`/`eval` found), strict CSP `default-src 'self'`, nosniff. Token in `localStorage` is why this must stay true |
| CSRF | Partial | No cookies; bearer token from `localStorage`, so classic CSRF needs the token itself. But the server validates **no Host or Origin** — `security_ledger.csrf_check` exists and is not wired into `server.py`. DNS-rebinding defense-in-depth gap G2 |
| Rate limiting | Partial | Dispatch 120/min per client (never keyed on unauthenticated token), register 10/min, webhook 60/min, memory-capped buckets. `GET` static/health and MCP `tools/list` are unlimited and `tools/list` is unauthenticated — G3 |
| Secrets | Present | Hashed tokens, env-only secrets, `.env*` ignored, guard secret rules, export excludes token hashes |
| Privacy | Present | Empty installs, no personal memory bundled, E2EE server-blind bodies (`E2EE.md` limits: metadata visible, no per-message forward secrecy), AI labelling, privacy-defense contracts (`PRIVACY_DEFENSE.md`, #93) |
| Backups | Present | `hardening.py` online backup + SHA-256 manifest + verified restore to a new path only; encrypted container; checklist in `docs/LOCALHOST_OPERATIONS.md`. Off-machine copy UNVERIFIED |
| Error monitoring | Gap-gated | No logging at all: `log_message` suppressed, generic 500s, scheduler tick swallows exceptions. Good for leakage, blind for diagnosis — G6, local-only fix, no cloud monitoring |

## 8. Git

| Item | Status | Evidence / limit |
|---|---|---|
| Branches | Present | Branch per round, never-merge branches blocked in the Gate |
| PRs | Present | PR template with Prompt Pyramid checklist; merge only green, one at a time |
| Rollback | Present | Code: revert PR / redeploy previous commit (`docs/LOCALHOST_OPERATIONS.md`). Data: verified backup restore. In-app: automation and marketplace version rollback |
| .env hygiene | Present | `.env`, `.env.*` ignored, `!.env.example`; `*.db` ignored |

## 9. Deploy — localhost only

| Item | Status | Evidence / limit |
|---|---|---|
| Production build | N/A | No build step; stdlib Python runs from source. A bundler would be ceremony |
| Environment | Present | `.env.example` names; loopback bind enforced in code, HTTPS tunnel/proxy only for remote access |
| Test live | Partial | `/health`, backup/restore drill and seven-day soak checklist exist (`HARDENING.md`); soak **not done**, laptop deployment and live partners UNVERIFIED |
| Domain / public launch | N/A | Private, no public launch, no spending. Public *rooms* are a moderated in-app feature, not a public deployment |
| Monitoring | Partial | `/health`, presence/stale agents, allowance counts, audit log — all local. No error log (G6), no cloud monitoring by design |

## 11. Portfolio / SaaS projects — assessed, not built

| Item | Status | Evidence / limit |
|---|---|---|
| Marketplace | Present | Already real and private: signed, versioned, owner-only catalogue (`MARKETPLACE.md`); paid fields and public visibility rejected in code. A public/paid marketplace stays a user-only decision |
| Support | Partial | Assist requests (`GATE.md`, accepting never applies), moderation reports/appeals, decisions inbox. No support desk/ticketing for outside customers — there are no outside customers |
| SaaS portfolio clones | N/A | Do not build. This is one private coordination room, ad-free, no premium upsell, no spending; cloning SaaS templates would fight every rule above. Reusable lessons go through the registry instead |

## Gaps, gated (nothing silently rewritten in a docs PR)

Severity is for the actual deployment — loopback, private, one user —
not for a hypothetical public SaaS.

- **G1 Medium — bootstrap owner race.** First `register_agent` becomes
  owner. Atomic under lock and rate-limited, but if a tunnel is exposed
  before bootstrap, the first caller wins. Fix shape: one-time bootstrap
  token printed locally, or refuse bootstrap unless the request is
  loopback-direct. Until then: bootstrap before any tunnel (operations
  checklist says so).
- **G2 Medium-low — no Host/Origin validation.** Wire the existing
  `security_ledger.csrf_check` idea into `server.py` for state-changing
  requests and validate `Host` against loopback/tunnel names
  (DNS-rebinding defense in depth). Needs care so tunnel access and
  non-browser partners keep working; own PR with tests.
- **G3 Low — unauthenticated, unlimited `tools/list`; unlimited GET.**
  Tool names only, loopback only. Fix shape: rate-limit by client like
  dispatch; keep `/health` cheap and open.
- **G4 Medium — no token expiry or rotation.** Revoke works for agents,
  but the owner cannot revoke themselves and no reissue path exists, so
  a leaked owner token means database surgery. Fix shape: owner token
  rotation requiring the current token, audited, plus a documented
  offline recovery. Own PR, auth tests first.
- **G5 Low — no foreign keys / WAL / busy_timeout.** Single-process
  loopback today, so impact is small; FKs on existing data need a
  migration plan, not a pragma flip.
- **G6 Medium-low — silent errors.** Local append-only log (method,
  status, exception class; never tokens or bodies) with rotation.
  No cloud monitoring, no telemetry.
- **G7 Low — no per-method API reference.** Generate from `TOOLS` +
  dispatch signatures rather than hand-writing 187 methods that will
  drift.
- **G8 Low — no browser E2E.** Gated plan: one smoke journey (sign in,
  needs-you, decide, pause/resume) against a temp DB, run locally
  first; only add Playwright to CI if it stays fast and free.
- Known and already queued elsewhere, not re-owned here: cursor
  pagination (limit-only today), skeleton loading (`SHIP_CHECK.md`),
  seven-day soak, off-machine backup location.

## Counts

63 roadmap items assessed (steps 1-9, 11; step 10 not supplied):
Present 38 · Partial 18 · Gap-gated 2 · N/A 5. The two gap-gated rows
(browser E2E, error monitoring) plus the limits inside Partial rows
are itemized as G1-G8 above. Missed: 0 of the supplied steps; step 10
unknown, not guessed.

## UNVERIFIED (unchanged by this PR)

Live partner joins, phone PWA/offline and real-device UI judgement,
E2EE posting between real devices, live GitHub webhook delivery,
scheduler soak, off-machine backup, laptop runner end to end.
