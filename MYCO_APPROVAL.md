# Approval inbox, watchers, morning digest

Original KevoRoom surface (`kevoroom/myco_approval.py`) for draft
follow-ups an agent prepares and the user alone releases. It extends the
open lanes instead of duplicating them: items carry the needs-you shape
(kind `approval`, action `decide`, `waiting_on: user`), approval binds
the exact action (recipient + channel + text) by SHA-256 like the human
gate binds a head SHA, and an edit clears approval so edited text is
approved again (approve-every-edit).

## Rules

- **Exact action bound.** A draft stores the verbatim text, its SHA-256,
  and an `action_sha256` over recipient + channel + text. Approval
  records both hashes + version + recipient/channel;
  `expected_sha256` / `expected_action_sha256` let a client prove the
  user approved the action they were shown, and `dispatch` re-checks
  recipient, channel, text, approver, and version before sending. Any
  edit is a new version with no approval.
- **Never auto-send.** There is no auto-send option; passing one is
  refused. Creating, expiring, editing, approving, and digest-building
  send nothing. The only send path is `dispatch` on an approved,
  unexpired draft, through a caller-supplied adapter callback
  (`send(recipient, channel, text, idempotency_key) -> receipt dict`).
  The receipt is stored on the item; a second dispatch is refused; a
  failed attempt retries under the same idempotency key, which carries
  the full `action_sha256` so a changed recipient/channel can never
  dedupe onto another action's receipt. **Adapters
  must dedupe on that key** (return the original receipt, send nothing
  again): concurrent dispatch calls and a timeout after a real send
  rely on adapter-side dedupe, and editing after an ambiguous failure
  mints a new key, so it can send different text after the first may
  have landed.
- **Human-only approval**, by thumbs-up (strict payload: `1` is not a
  thumbs-up), short reply (`send it`, `yes`, …), or voice-note
  transcript. Apostrophe spellings are normalised first (`don't`,
  `don’t`, `dont` all negate); any standalone no/skip/never, any `n't`
  contraction (`shouldn't`/`can't`/`won't`/`didn't`, dropped-apostrophe
  `shouldnt`/`cant`/`wont`), `cannot`, or refuse/decline in a transcript
  vetoes approval before any strong-phrase match (`yeah, no, let's skip
  it` dismisses), and hedges (`she said yes but I haven't decided`,
  `hold off / holdoff / pause / delay … send it`, `remember to send
  the invoice tomorrow`) and reported speech in any verb form (`she
  wants me to send it`, `he wrote send it`, `she's asking …`, `he
  keeps saying send it`, `she is texting me send it`, `she is urging
  / begging / requesting / insisting / messaging … send it`, `she
  needs / would like me to send it`) leave the item pending.
  Structurally, a voice strong phrase approves only as the whole
  transcript in leading or first-person framing (`send it`, `go
  ahead`, `please / yes / no problem, send it`, `I want / need /
  would like you to send it`, `I approve`) — never as a substring of
  reported or third-person framing, whatever verb carries it. A bare
  interior `yes` or `send` is not an approval. Unrecognised signals
  leave it pending.
- **Expiry.** Drafts expire at `expires_at` (pending, approved, and
  send-failed alike) and can then neither be approved nor dispatched.
- **Watchers are definitions**: name, cadence (15 min–7 days), source,
  instruction, enabled flag, and a delivery target limited to
  `approval_inbox` or `morning_digest`. A watcher can never send
  directly; its output becomes a draft or digest line. This module does
  not run watchers — the core watcher lane owns execution.
- **Morning digest** is a delivery item: `queued → delivered` (with a
  receipt id) `→ acknowledged` (human-only). It summarises pending
  approvals by recipient/channel/expiry and never carries sendable text.

## Boundaries

Recipient and channel are caller-supplied labels; this module reads no
mailbox or messaging account and claims no private-channel access. The
only adapter shipped is `SyntheticAdapter` (records calls, delivers
nothing) for tests and dry runs. Items are plain JSON dicts.
`import_` trusts nothing in a portable record: tampered text or a
swapped recipient/channel (action-hash mismatch) is refused, imported
approved/send-failed drafts downgrade to pending with approval cleared
(fresh human approval required), watcher target/cadence are
re-validated, delivered/acknowledged digests downgrade to queued, and
malformed or duplicate records raise `ApprovalError`. Sent drafts stay
sent so an import can never make a sent draft sendable again.

`actor="user"` is an unauthenticated label here: the server lane must
bind it to an authenticated human session, never client/agent input.
`dispatch` has no actor gate by design (any caller may send once the
user approved), so the server lane must gate dispatchers and leave a
revoke window.

UNVERIFIED: live adapter wiring, server/UI surfacing, device judgement.
