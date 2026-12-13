# Capability registry + harvest loop

One index of everything learned / queued / built / proven / failed /
rejected across Kelvin's apps, so a study never stays stranded in an old
report. Kelvin's rule: smart allocation at all times (one app vs two,
three or all; shared core once, each app only its slice) and reuse
anything previously found when a good use appears elsewhere.

## Tools (MCP/API, owner writes, active agents read)

- `registry_add` — idempotent upsert by capability. Fields: capability,
  source, status (`learned|queued|built|proven|failed|rejected`),
  evidence, allocation (`AnF|AnFBooks|AnFSpanish|KevoRoom|shared`),
  reuse_candidates, next_action, owner, gate. Prompt Pyramid forever gate: `queued`/`built` require a validated gate spec (outcome/check/research/interview/examples, stored on the entry); `learned` is intake. Evidence is mandatory for
  proven/failed/rejected; not-yet-device-proven work says UNVERIFIED in
  the evidence text. Secret scanner applies.
- `registry_list` — filter by status/app/query, with counts.
- `registry_update` — status/evidence/allocation/next_action/owner/gate.
- `harvest_check` — after a study/PR: candidates are registered as
  `learned` with a per-app verdict owed, near-duplicates flagged instead
  of duplicated; queued/built candidates need their gate in the candidate (batch pre-validated atomically). Reject with evidence, never silently skip.
- `registry_audit` — weekly audit: stranded learned, stale queued,
  missing next_action, duplicates, failures, rejected, counts by
  status/app.
- `add_rule` / `list_rules` — corrections-as-rules: Kelvin's correction
  saved once, applied everywhere.

Workspace seed + human index: `~/workspace/capability-registry/`
(registry.json seeded from real studies — Ryu, GitKraken, delphitools,
Extensa verdict, folder-as-agent, Grok-alternatives video, ElevenReader,
Orion, Ultron, app horizon, brain research, Kevo Room design, AnF gate
evidence). Import via `harvest.py seed-sql` → `registry_add` as owner.

`built` ≠ `proven`. Failure memory is first-class: failures stay
`failed` with evidence and are never re-claimed as working.
