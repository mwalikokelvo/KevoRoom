# Hardening

Private, free/self-hosted, ad-free. No secrets or personal memory bundled;
every install starts empty. Nothing here installs on Kelvin's laptop.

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
  copy location is Kelvin's choice (UNVERIFIED until he picks one).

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
device, room-key-wrap, and E2EE-status reads are refused. Kelvin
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

## Seven-day soak plan (NOT done — checklist only)

Do not claim the soak is done until every box is checked with dates.

- [ ] Day 0: deploy on chosen host (Kelvin picks; no spending without his tap),
      HTTPS, owner bootstrap, invite partners with template capabilities.
- [ ] Day 0: backup taken + restore drill to temp verified; webhook secret
      set in host store; scheduler tick enabled; emergency stop tested.
- [ ] Days 1-7: partners check in on schedule; watch stale-agent list,
      allowance counts, audit log, rate-limit 429s, automation runs.
- [ ] Daily: one claim -> complete-with-evidence -> independent verify cycle;
      one decision request -> Kelvin decide; digest generated.
- [ ] Mid-soak: pause one agent (inbox/presence gated), resume; revoke a
      throwaway agent/device (E2EE rotation flag observed).
- [ ] Mid-soak: restart server; confirm state, scheduler, and webhook
      idempotency survive; restore latest backup to temp and verify.
- [ ] Day 7: review audit/allowance/stale/blocked; record failures honestly;
      only then mark soak complete in COORDINATION.md with evidence links.
