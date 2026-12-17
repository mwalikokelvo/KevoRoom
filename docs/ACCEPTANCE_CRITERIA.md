# Acceptance criteria

Pass/fail checks for calling work here done. These restate rules
already enforced in code, tests, or `AGENTS.md` as checks; where a
check cannot run yet, the honest word is UNVERIFIED, never pass.

## Every change

- [ ] Prompt Pyramid gate filled: outcome, pass/fail check, research
      cited, interview where unclear, real examples.
- [ ] Branch + PR; CI green on ubuntu and windows; independent review;
      merged one at a time. Red checks fixed, not explained away.
- [ ] `python -m unittest discover -s tests` green locally with
      `requirements-e2ee.txt` installed; guard clean.
- [ ] No secrets, no personal name, no personal memory in code, docs,
      tests, seed, or PR text. Every install still starts empty.
- [ ] Evidence on completion, or UNVERIFIED named plainly. Nobody
      verifies their own work.

## New API method or table

- [ ] Access test first: non-member, paused, revoked, and non-owner
      callers are refused where they should be. There is no database
      RLS — the application check is the only wall.
- [ ] Inputs bounded/allowlists; secret-like strings blocked; queries
      parameterized; errors generic at the HTTP boundary.
- [ ] Rate-limit category considered; audit entry for state changes
      that matter; export updated if the table is owner data.
- [ ] Public rooms gain no decision/merge/release/spending authority.

## UI change

- [ ] Screenshot proof, desktop + mobile, before/after (`UI.md`).
- [ ] One primary thing per screen; tokens, not new sizes; empty and
      loading states; focus, contrast, larger text, reduced motion.
- [ ] Renders user/partner text with `textContent` only; CSP unchanged
      or tightened; API responses and tokens never cached by `sw.js`.
- [ ] Real-device judgement stays UNVERIFIED until the user sees it.

## Security-sensitive change

- [ ] Fail closed: unconfigured webhook, unknown capability, stale
      actor, banned member, pending key rotation all refuse.
- [ ] Tokens hashed at rest, secrets environment-only, never in argv,
      logs, export, or PR text.
- [ ] Loopback bind still enforced; no wildcard/LAN, no plain HTTP on
      a network, no cloud dependency or spending introduced.

## Release / deployment

- [ ] User's tap. Backup taken and verified before swapping anything;
      restore path tested to a temp file.
- [ ] `/health` ok after restart; scheduler, webhook idempotency, and
      emergency stop checked; soak boxes dated, not assumed.
- [ ] Rollback named before deploying: previous commit + backup file.

## Done means

The journey in `docs/USER_FLOWS.md` works end to end for its actor,
including the refusal paths — not only that units pass. Live partners,
phone PWA, E2EE between real devices, and the seven-day soak remain
UNVERIFIED until they actually happen.
