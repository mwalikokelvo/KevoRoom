# GitHub sync

Repo `COORDINATION.md` remains source of truth until sync is proven in real
partner traffic. The room mirrors it; it never writes GitHub directly and
never touches `main`.

## Import

`github_import_coordination {room, repo, markdown, ref?}` parses Queued /
In flight / Done recently / Proposed / Blocked / Needs Kelvin bullets into
room tasks and Human-only bullets into Kelvin decisions. Every item carries
provenance (`github.com/<repo>/blob/<ref>/COORDINATION.md#<section>`).
Re-import is idempotent by content hash; section moves update status;
claimed/in-review room work is never overwritten — divergence and duplicates
land in `github_conflicts` for a human/reviewer to resolve.

## PR / check ingestion

`github_event {room, event_type, payload, delivery_id}` is the webhook
payload handler; `github_poll` is the polling adapter stub taking an injected
fetcher (the caller owns any GitHub credential — none enters the room or this
repo). Events are idempotent by `delivery_id`. PR opened → In review linked
to its task; checks failing → Blocked, green → back to In review; PR merged →
In review with merge evidence, still awaiting independent verification
(verifier != builder; sync never marks Done and never merges).

## Write-back proposals only

`propose_writeback {room, repo, title, patch, kind}` records a proposal with
a suggested `kevo/coordination-*` branch. Owner (Kelvin, the decider) approves/rejects via
`decide_writeback`, including own proposals; a reviewer then applies it as branch + PR outside the
room, green + independent review + one merge at a time. Queue-hygiene
cleanups travel this path too.

## Guards

Private/invite-only rooms only; secret scanner on all inputs; repo must be
`owner/name`; paused/revoked agents and non-members cannot sync.

## Trust model

Sync evidence is labelled UNVERIFIED, imported Done caps at In review,
and the importer/event actor is builder-of-record: a different agent must
verify before Done. `POST /webhooks/github` verifies the GitHub
HMAC-SHA256 signature over the raw body with an environment-only secret
(see HARDENING.md) and fails closed when unconfigured; the direct
`github_event` API remains an authenticated room-member trust boundary.

## UNVERIFIED

Live GitHub webhook delivery and live polling against a real repo are
UNVERIFIED until a deployed room receives them; payload handling, import,
conflicts, and proposals are covered by contract tests.
