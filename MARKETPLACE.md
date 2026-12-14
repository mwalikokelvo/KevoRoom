# Private marketplace catalogue

Owner-only, free, private. No paid listings, no public marketplace —
those stay human-only decisions for the user.

## What can be catalogued
Signed, versioned units of five kinds: `skill`, `bot_role`,
`room_template`, `adapter`, `automation_recipe`.

## Manifest
```json
{
  "slug": "spanish-drill", "name": "Spanish Drill", "kind": "skill",
  "version": "1.0.0", "description": "Private drill skill.",
  "scopes": ["read", "post"],
  "payload": {"instructions": "Drill phrases, original content only."},
  "signer_public_key": "<base64 Ed25519 public key>",
  "signature": "<base64 Ed25519 signature over canonical manifest>"
}
```
- Signature: Ed25519 over the canonical JSON of the manifest minus
  `signature` (vetted `cryptography` library, same optional dependency as
  E2EE: `pip install -r requirements-e2ee.txt`). The private signing key
  never reaches the server; helpers `generate_signing_key()` /
  `sign_manifest()` in `kevoroom/marketplace.py` run publisher-side.
- Versions are immutable: same slug+version with different content is
  rejected; bump the version. A slug keeps one kind forever.
- Sandbox scopes are limited to `read/post/claim/verify/create_task`.
  `approve/merge/release/spend/pay/decide/admin/public` can never be
  granted. Paid fields (`price`, `currency`, …) and public visibility
  anywhere in the manifest are rejected. Secret-like strings are blocked.

## Install flow
1. `marketplace_preview` — permissions diff: from/to version, scopes
   added/removed, signer fingerprint, signer-changed warning.
2. `marketplace_install(..., version=<previewed>, approve=true)` — owner
   only, explicit approval required, version pinned to the previewed diff
   (no latest-swap escalation), emergency stop blocks installs and the
   sandbox scope gate. Payload fields are allowlisted per kind.
3. Installed items act only inside their scopes
   (`marketplace_require_scope` sandbox gate).
4. `marketplace_rollback` (explicit previewed version) and
   `marketplace_uninstall`, both owner-approved and audited with history.

## Surface
API/MCP: `marketplace_publish`, `marketplace_search` (query + kind),
`marketplace_preview`, `marketplace_install`, `marketplace_rollback`,
`marketplace_uninstall`, `marketplace_installed`. PWA: owner-only
"Private catalogue" section with search, scope/signer display, and
preview-and-install / rollback / uninstall confirmations. Catalogue
tables are included in owner export.

## Honest limits (UNVERIFIED)
- Payloads are declarative data only; nothing executes catalogue code yet,
  so sandboxing is scope-gating, not process isolation.
- Signer trust is fingerprint display + owner approval, not a PKI;
  key rotation/revocation lists are future hardening.
- Real-device PWA catalogue use UNVERIFIED.
