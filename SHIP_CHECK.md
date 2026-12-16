# Ship check — 22 things before ship (Dec 16, 2026)

Outcome: no app ships with a known broken/holey item from the list,
and every claim carries evidence. Check: `kevoroom/ship_check.py`
evaluates S01–S22 per app kind (web/native/local); missing evidence
is UNVERIFIED, never pass; any fail blocks. Research: video list
mined frame by frame; all four repos audited read-only Dec 16.
Example of good: the report names gaps, e.g. "rate limit: still
open" — a starting list, not a promise.

## The 22

S01 keys server-side · S02 own data only · S03 never trust client
price · S04 debug off · S05 server validation · S06 .env hidden ·
S07 passwords hashed · S08 HTTPS/loopback · S09 rate-limit auth ·
S10 CORS locked · S11 external timeouts · S12 never log tokens ·
S13 skeleton loading · S14 modern images · S15 paginate ·
S16 slow work off request · S17 lazy images · S18 strip test
accounts/debug flags · S19 hide stack traces · S20 cap uploads ·
S21 directory listing off · S22 test the checks, send a report.

Guard coverage added: G26 cors-wildcard, G27 debug-on,
G28 directory-listing (warn), G29 log-secret +
G30 stack-trace-return (shadow, false positives first). Ladder unchanged: only the
catastrophic six block; promotion needs clean metrics + user word.

## Audit Dec 16 (evidence in PR/queue, summary here)

- KevoRoom (local): 15 pass, 3 n/a-pass, conditional HTTPS/tunnel
  and bootstrap-owner race, partial .env.* ignore (fixed here),
  limit-without-cursor pagination, no skeleton. No ship-blocker
  for private loopback use.
- AnF (native): 11 pass, 3 n/a, 8 fail/partial. Fixed in its PR:
  root .gitignore secrets, OCR wildcard CORS. Queued: Android
  cleartext, n8n URL validation, log redactor, native upload type
  allowlist, skeleton/lazy/WebP, secret-scanning settings (user).
- AnFBooks (native): 14 pass, 7 fail, 1 n/a. Fixed in its PR:
  local server traversal + directory listing. Queued: skeleton,
  WebP covers, unlock backoff, strip smoke hooks from release.
  BYOK client key is documented design, not a bundled secret.
- AnFSpanish (web+native): no backend; BYOK keys in localStorage
  make CSP the big gap (queued, provider allowlist needed first).
  Fixed in its PR: .gitignore .env.*, fetch timeouts. Queued:
  CSP + vercel.json, verify suite gated in main CI, skeleton,
  dict-shard worker, confirm Vercel root is app/.

## Queue (gated, smallest first)

1. Guard rollout: AnFSpanish -> AnFBooks -> AnF (manifest + hooks
   + CI mirror), one repo at a time, metrics before promotion.
2. Spanish staging #71 slicing: tools first, then content slices
   with dedupe; never its service worker wholesale; insert-*.py
   dropped. Each slice own PR, green, independent review.
3. Per-app queued gaps above, each with evidence + pass/fail check.
4. Always fix red checks; old intermediate-push reds are not new
   breakage — report both counts plainly.
