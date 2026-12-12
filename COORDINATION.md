# COORDINATION — Kevo Room

Roles: Kelvin decides · Dot owns queue · Codex builds · Kevo reviews/merges
(green, independent review, one at a time) · Grok bots keep lanes · Claude
advises/builds when invited. Main locked: branch + PR. Ponytail: smallest
change that fully solves it. Ad-free, no premium upsell, never commit secrets,
no spending, private/sideloaded only unless Kelvin decides otherwise.

## Done recently
- E2EE private rooms: device X25519 keys + fingerprints, room-key envelopes
  per device + Kelvin recovery wrap, server-blind ciphertext storage,
  rotation on device/agent revocation and member add (key_pending flag),
  encrypted-envelope export, RFC 7748/5869/8439 known-answer tests.
  Client crypto via vetted `cryptography` lib; core server stdlib-only.
  Real-device key storage/fingerprint ceremony and PWA/client wiring UNVERIFIED — foundation, not yet a usable E2EE feature.
- Kelvin mobile-first PWA: Needs you / In flight / Blocked / Done today,
  decision approve/reject, emergency stop, presence/stale, digest view,
  offline shell, installable manifest, large text/high contrast. Owner
  token entered/stored only on Kelvin's device. Real-device install
  UNVERIFIED.
- MVP thin core: identity, rooms/visibility, tasks/claims/leases, decisions,
  messages/inbox, audit, emergency stop, export, presence, MCP-friendly API,
  extension validators for E2EE/public/marketplace/automation. Tests green.
- GitHub sync: COORDINATION.md import with provenance, PR/check ingestion,
  duplicate/conflict detection, write-back proposals only (never main).
  Live webhook delivery UNVERIFIED.
- Partner adapters: Kevo/Dot/Codex/Grok/Claude templates, version/capability
  negotiation, scheduled check-in contract, stale-agent detection, Bot 8
  digest from room state, contract tests. Live joins UNVERIFIED.

## Queued (full-in, phased)
1. Automation recipes, then visual builder (dry-run, audit, emergency stop).
2. Private marketplace catalogue: signed skills/roles/templates/adapters.
3. Public rooms with moderation; public marketplace only on Kelvin's decision.
4. Laptop runner via Kevo Agent transport; local CLI worktrees, file locks.
5. Hardening: backup/restore drill, rate limits, security review, 7-day soak,
   capability enforcement for claim/verify, paused-agent inbox/presence gating.

## In flight
- (none)

## Human-only
- Releases, spending, licences/prices/paywalls, public listing, paid marketplace.
