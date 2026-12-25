# Retention preview (dry run only)

Owner-only receipt of what a cleanup policy *would* remove, before any
real retention exists. Pattern studied from public documentation of a
multi-device agent control room (retention dry-run, notice window,
protected rows, bounded batches); implementation is original, no code
or text copied.

- API/MCP: `retention_preview` with `keep_days` (default 90),
  `notice_days` (default 7), optional `starts_at` floor, `batch`
  sample bound (default 100).
- Domains: messages, tasks (Done/Rejected only), decisions (decided
  only), audit. Active tasks and undecided decisions are protected
  however old they are.
- Receipt carries ids, counts, leaves-at times, and states
  (`scheduled` / `in_notice_window` / `overdue`) — never message
  bodies, task titles, or decision questions, so E2EE rooms preview
  without decrypting anything.
- `starts_at` is a floor: leaves-at is never earlier than it, so
  switching a policy on cannot make history vanish inside the notice
  window.
- Deletes nothing. There is no enforcement path in this slice; a real
  sweep needs its own decision, review, and proof.
- UI: "Retention preview — dry run only" panel on the dashboard.

UNVERIFIED: device/PWA feel; no enforcement behaviour exists to verify.
