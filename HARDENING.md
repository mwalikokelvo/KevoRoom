# Hardening

Private, free/self-hosted, ad-free. No secrets or personal memory bundled;
every install starts empty. Nothing here installs on the user's laptop.

## Backup / restore drill

```sh
python3 -m kevoroom.hardening backup kevoroom.db backups/kevoroom-YYYYMMDD.db
python3 -m kevoroom.hardening verify backups/kevoroom-YYYYMMDD.db
python3 -m kevoroom.hardening restore backups/kevoroom-YYYYMMDD.db restored.db
```

- Consistent SQLite online backup, `integrity_check`, SHA-256 manifest
  (`<backup>.manifest.json`) with per-table counts.
- Backup and restore refuse to overwrite existing files; restore verifies
  checksum + integrity + counts before and after copying, and only ever
  writes a new path. Stop the server and swap files manually to go live.
- Backup files contain token hashes and room content: keep them private
  (0600 where the OS supports it), never commit them. E2EE bodies stay
  ciphertext; recovery keys are not in the database.
- Drill cadence: weekly backup + monthly restore-to-temp verification.
  The drill is covered by `tests/test_hardening.py`; a real off-machine
  copy location is the user's choice (UNVERIFIED until he picks one).

## Rate limits

In-memory fixed-window limiter at the HTTP/dispatch boundary
(`kevoroom/hardening.py`): 120 requests/minute per client by
default (never keyed on the unauthenticated token, so token rotation
cannot mint fresh buckets; bucket memory is hard-capped), 10/minute for `register_agent`, 60/minute for `github_event`
and the webhook endpoint. Excess returns HTTP 429. Per-process only —
a multi-process deployment needs a shared limiter (UNVERIFIED, no host
chosen yet). Public-room slowmode/rate limits and automation per-recipe
limits are separate, stricter layers.

## Capability enforcement

`claim_task` requires the owner-granted `claim` capability and
`verify_task` requires `verify` (owner bypasses). Adapter negotiation
can never self-grant: granted = requested ∩ partner template ∩
owner-granted agent capabilities. Unknown capabilities are rejected at
registration. Existing agents without the capability fail closed — the
owner re-invites/re-grants with the template capabilities.

## Emergency-stop gating

Paused (global/agent/room) non-owner agents get heartbeat only:
inbox returns empty (including room-paused queued tasks/decisions),
presence shows only themselves with no claim, and private/E2EE message,
device, room-key-wrap, and E2EE-status reads are refused. User
(owner) keeps dashboard/decide/presence so he can resume.

## E2EE read locking

Dispatch takes the room lock for E2EE read paths (`messages`, `inbox`,
`list_devices`, `room_key_wraps`, `e2ee_status`, `export`, `presence`)
and bootstrap registration, so revoke/rotation/pause cannot interleave
with a read. Core read methods lock too for direct callers.

## GitHub webhook signatures

`POST /webhooks/github` verifies `X-Hub-Signature-256` (HMAC-SHA256
over the raw body, constant-time compare) before parsing JSON.
Environment-only configuration, secret never stored:

```sh
KEVOROOM_GITHUB_WEBHOOK_SECRET=<set in host secret store, never commit>
KEVOROOM_GITHUB_WEBHOOK_ROOM=ops
KEVOROOM_GITHUB_WEBHOOK_AGENT_ID=<room-member sync agent id>
KEVOROOM_GITHUB_WEBHOOK_REPO=owner/name   # optional repo binding
```

Unconfigured or badly signed deliveries fail closed (403). Delivery IDs
remain idempotent. Emergency stop also stops webhook ingestion (403);
GitHub redelivery after resume is manual once retries exhaust. Live GitHub delivery is UNVERIFIED until a deployed
room receives a real webhook.

## Scheduler tick wiring

```sh
KEVOROOM_AUTOMATION_TICK_SECONDS=900 python3 -m kevoroom
```

Starts a daemon thread calling `automation_tick` as the owner every
interval (>= 60s). Emergency stop inside the tick still wins; failures
are audited by automation and never kill the server. Equivalent
external wiring (cron/systemd timer calling the API) is fine. A real
host running this for days is UNVERIFIED until deployment + soak.

## Security review fixes in this phase

- Bootstrap registration is atomic under the dispatch lock (no double-owner race).
- Capability allowlist + name/role bounds at registration; token length cap.
- Owner-only export/audit/allowance re-check the actor against the DB
  (stale/forged actor dicts cannot claim owner).
- HTTP: chunked bodies rejected, body/params must be objects, generic
  500s (no internal error leakage), `X-Frame-Options: DENY`,
  `Permissions-Policy`, existing CSP/nosniff/no-store kept.
- Serve only on localhost or behind HTTPS; never plain HTTP on a network.

## Token rotation / revoke (Dec 17, 2026)

Several tokens per agent (`kevoroom/tokens.py`, table `agent_tokens`),
each named by a non-secret id (`kr1.<token-id>.<secret>`), stored only
as a SHA-256 hash, compared with `hmac.compare_digest`, with kind
(partner/session/webhook/runner), label, expiry, last-used and a
redacted audit trail (ids only — never a secret or hash in lists, logs
or exports). Legacy single tokens are backfilled on open with no
expiry, so live installs keep working until the owner rotates them;
killing a token also clears the legacy column, so a downgrade cannot
resurrect it.

Safe defaults: **rotation grace is 0** — the old token dies at once.
An overlap window happens only when the owner asks
(`grace_seconds`, 24-hour cap, never extends a token already on its
way out, and an explicit revoke beats grace). New tokens expire in
180 days; `expires_days=0` is the explicit never-expires choice, 730
is the cap. Owner-only API (`token_issue`, `token_rotate`,
`token_revoke`, `token_revoke_all`, `token_list`), re-checked against
the database; the owner's last valid token cannot be revoked and
owner revoke-all is refused (rotate instead). Auth failures are
counted per client (over 20/minute answers 429, never keyed on
the presented token; the 120/minute default cap bounds attempts,
and a working token is never locked out by someone else's failures
on the shared loopback address). There are no session cookies in this app — a "session" token
is just a short-lived agent token.

Exposed-key flow, one command on the machine that holds the database
(direct DB access is already owner control, which is also why this
works when the owner's own token is the leaked one):

```sh
python3 -m kevoroom.tokens --db kevoroom.db list
python3 -m kevoroom.tokens --db kevoroom.db rotate --agent <partner-name>
```

That kills **every** valid token of that partner immediately and
prints one replacement, shown once. Put the replacement only in the
partner's own secret store / environment variable, never in a repo,
chat or room message. `revoke-all` kills without reissuing;
`--grace-seconds 3600` is the deliberate overlap variant.

The GitHub webhook HMAC secret stays environment-only.
`python3 -m kevoroom.tokens webhook-secret` mints a fresh one; set it
in the host store and in GitHub, restart, and the old secret is dead.
Deliberate overlap only: also set
`KEVOROOM_GITHUB_WEBHOOK_SECRET_PREVIOUS` and
`KEVOROOM_GITHUB_WEBHOOK_SECRET_PREVIOUS_UNTIL` (epoch, at most 24h
out — a past deadline is dead, and a far-future one is honoured
only in its final 24 hours, so acceptance is never over 24h). A key that belongs
to an outside service (a bot platform's own webhook key) must also be
rotated at that service; this repo cannot revoke what it never held.

## Host / Origin validation (Dec 17, 2026)

Loopback bind is not a browser boundary: any page can aim requests at
127.0.0.1, and a DNS-rebinding hostname resolves to loopback while
keeping the attacker's origin. Every request now passes
`hardening.WebPolicy` first:

- **Host allowlist.** `localhost`, `127.0.0.1`, `[::1]` by default,
  plus `KEVOROOM_ALLOWED_HOSTS` (comma list, `host` or `host:port`).
  Rebinding hostnames, lookalikes, numeric encodings (`2130706433`,
  `0x7f000001`, `0177.0.0.1`), userinfo, underscores, duplicate or
  missing Host all fail closed (403). **A tunnel/proxy hostname must
  be configured here or its requests are refused** — including the
  GitHub webhook's.
- **Origin/Referer on state-changing requests.** An `Origin`, when
  present, must match the allowlisted Host (same hostname and port;
  another local app on a different port is cross-origin) or be an
  exact `KEVOROOM_ALLOWED_ORIGINS` entry. `null` and cross-site
  Referer are refused. The signed GitHub webhook is Origin-exempt
  (HMAC, no browser) but not Host-exempt.
- **No-Origin partner API.** A non-browser partner sends no Origin
  and authenticates with `Authorization: Bearer` — that stays
  allowed, and is now required: a state-changing request with neither
  Origin nor Bearer header is refused (body-token-only and
  unauthenticated MCP `tools/list` included), except the very first
  `register_agent` bootstrap, which closes once an owner exists.
  Browsers cannot suppress Origin on a cross-origin POST or attach
  Authorization without a preflight this server refuses, and there
  are no cookies to ride.
- **CORS.** No wildcard ever, no credentials mode. An exactly
  configured origin is echoed (with `Vary: Origin`) and gets a bounded
  preflight; everything else gets no CORS headers.
- **Forwarded headers** are ignored unless
  `KEVOROOM_TRUST_FORWARDED=1` (only behind a proxy the owner runs);
  even then `X-Forwarded-Host` must be allowlisted and chains are
  refused. `X-Forwarded-For` is never trusted for rate limits.
- No WebSocket surface exists; `Upgrade` requests are refused rather
  than letting one appear unaudited. Bad allowlist config (wildcards,
  malformed entries) fails at startup.

UNVERIFIED: live partners, the laptop deployment, a real tunnel
hostname and a real GitHub delivery under the new policy.

## Seven-day soak plan (NOT done — checklist only)

Do not claim the soak is done until every box is checked with dates.

- [ ] Day 0: deploy on chosen host (User picks; no spending without his tap),
      HTTPS, owner bootstrap, invite partners with template capabilities.
- [ ] Day 0: backup taken + restore drill to temp verified; webhook secret
      set in host store; scheduler tick enabled; emergency stop tested.
- [ ] Days 1-7: partners check in on schedule; watch stale-agent list,
      allowance counts, audit log, rate-limit 429s, automation runs.
- [ ] Daily: one claim -> complete-with-evidence -> independent verify cycle;
      one decision request -> User decide; digest generated.
- [ ] Mid-soak: pause one agent (inbox/presence gated), resume; revoke a
      throwaway agent/device (E2EE rotation flag observed).
- [ ] Mid-soak: restart server; confirm state, scheduler, and webhook
      idempotency survive; restore latest backup to temp and verify.
- [ ] Day 7: review audit/allowance/stale/blocked; record failures honestly;
      only then mark soak complete in COORDINATION.md with evidence links.
