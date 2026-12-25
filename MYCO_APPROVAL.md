# Approval inbox, watchers, morning digest

Original KevoRoom surface (`kevoroom/myco_approval.py`) for draft
follow-ups an agent prepares and the user alone releases. It extends the
open lanes instead of duplicating them: items carry the needs-you shape
(kind `approval`, action `decide`, `waiting_on: user`), approval binds
the exact text by SHA-256 like the human gate binds a head SHA, and an
edit clears approval so edited text is approved again
(approve-every-edit).

## Rules

- **Exact text bound.** A draft stores the verbatim text and its SHA-256.
  Approval records hash + version; `expected_sha256` lets a client prove
  the user approved the text they were shown. Any edit is a new version
  with no approval.
- **Never auto-send.** There is no auto-send option; passing one is
  refused. Creating, expiring, editing, approving, and digest-building
  send nothing. The only send path is `dispatch` on an approved,
  unexpired draft, through a caller-supplied adapter callback
  (`send(recipient, channel, text, idempotency_key) -> receipt dict`).
  The receipt is stored on the item; a second dispatch is refused; a
  failed attempt retries under the same idempotency key.
- **Human-only approval**, by thumbs-up, short reply (`send it`, `yes`,
  …), or voice-note transcript. Negations (`don't send`) dismiss, never
  approve; unrecognised signals leave the item pending.
- **Expiry.** Pending drafts expire at `expires_at` and can then neither
  be approved nor dispatched. Approval also lapses for dispatch after
  the deadline.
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
nothing) for tests and dry runs. Items are plain JSON dicts;
`export`/`import_` round-trip and refuse tampered text whose hash no
longer matches.

UNVERIFIED: live adapter wiring, server/UI surfacing, device judgement.
