# Incoming request queue (Dec 17, 2026)

From the sent @arti.miller reel (a local request-queue prototype:
specific request = ready for review, vague "can you help me?" = needs
details, the bot should not guess, every reply the user's call) plus
that account's uploads sweep and a full audit of this repo and the
other apps' feedback surfaces before building. Original code only:
no prompt, code, look, or docs copied.

Coverage, honestly: **not exhaustive.** Instagram total unknown, 20
distinct reels at search-index summary/caption level, 0 watched in
full, 0 photos/carousels/stories found; English TikTok 199 known
(third-party snapshot), 6 topics studied; Russian TikTok/YouTube,
the Telegram channel, and the paid club essentially unstudied. The
reel shows a local prototype and a docs walkthrough; a deployed bot
is UNVERIFIED, and a local test proves flagging logic only. The
load-bearing inputs here are the honest parts (ready vs needs-details,
no guessing, no auto-reply, a specific+vague fixture pair) and our own
codebase audit: KevoRoom main through #100, full tree, alwayson/core/
prompting/honest_choice/work/gate/automation/github_sync/public_rooms/
email_norm/server read, registry checked (182 entries, no request
queue), other apps' issue templates and feedback links read.

## Dedup against this repo (checked before building)

| Candidate | Already here | Verdict |
|---|---|---|
| Idempotent intake, parked hash-exact approvals, outbox with uncertain crash window | `alwayson` (#99) | Reused, not rebuilt. Requests copy the idempotency pattern into human state (a person waiting is not a leased worker job); approvals and outbox are used as-is |
| Partner inbox, tasks, decisions | `core` | Internal work only: no sender, no verbatim original, 300-char titles. A ready request becoming work must still pass the Prompt Pyramid gate; queued, not shortcut |
| Placeholder / minimum-real-text checks | `prompting` | Placeholder idea reused. Prompt-text policing is not applied to a sender's verbatim words |
| Needs-you sorting | `honest_choice` | Pure sorter, no queue or storage |
| Moderation queue | `public_rooms` | Wrong domain, and public rooms never grant authority |
| GitHub delivery idempotency | `github_sync` | PR/check state, not issue bodies as requests. A future adapter sits beside it |
| Email normalization | `email_norm` | Reused for the sender key; the original reply-to is untouched |
| Outside request record, ready/needs-details, missing list, draft-reply flow | nothing, in any app (feedback is outbound links and templates only) | Built here once, not per app |

## Built: `kevoroom/requests.py` (+ Room facade, reserved outbox path)

Library only, the #99 precedent: no server route, UI, channel adapter,
sender, or model call. Today's real channels are GitHub issues and
the apps email; there is no Telegram/customer channel in any repo, so
no Telegram code was built on speculation.

- **Verbatim record.** The original is stored exactly as given (no
  strip, normalization, or truncation; over 20,000 chars refused by
  name) with its SHA-256, and no function updates it. Parsed fields
  are derived and disposable. One honest exception: secret-like text
  is refused with nothing stored, never silently redacted, because a
  redacted "verbatim" would be a lie. Duplicate source + external id
  is a named no-op; a changed redelivery is flagged, first copy kept.
- **Deterministic triage, no model.** App and kind are declared by the
  adapter or template, never sniffed from the body; unknown stays
  unknown and is never auto-ready. Fields come from a structured dict
  or an exact-heading parser for the repos' own templates, stripping
  comments and empty scaffolding (bare `1. 2. 3.`, unchecked boxes,
  unedited option lists). Required fields are per (app, kind), so a
  sender is never punished for a field their form never asked
  (AnFSpanish device optional; version only where AnFBooks asked).
  Missing is an ordered code list with one fixed human question per
  code, displayed to the owner, never composed or sent automatically.
  Ready means enough detail to act, never true, in scope, or will be
  built. No priority score: nothing deterministic supports one.
- **Follow-up loop.** A new immutable inbound message, valid new
  fields merged over old (a placeholder never overwrites a real
  answer), re-triaged. Closed requests refuse follow-ups; the owner
  reopens explicitly or it is a new request.
- **Owner queue.** Ready, needs-details with what is missing,
  reply-queued, parked drafts, counts; oldest first. Originals only
  in the owner-only single-request read, not the list. Reply-to is
  personal data: owner-only reads, never in audit detail, logs, or
  the outbox row. Every install starts empty.
- **Draft, never auto-reply.** Any active partner may draft; drafting
  only parks the exact text via `alwayson.park_approval` (one draft
  per request, expiry, hash, tamper refusal, allow-once, all
  inherited) and changes no status. The only path to the outbox is
  the approval executor, reachable only through the owner-only
  `approve_parked` on hash-verified stored args, and `alwayson`
  reserves the request channel/key so ordinary queueing cannot send
  to an outside person. Status becomes `reply_queued`, never
  "replied": outbox status is the truth, and `uncertain` stays
  uncertain. Inbound text is data, never instructions: nothing in it
  is executed, fetched, or treated as a command or approval.

Honest limit: the reserved path is an API-surface guarantee for
trusted in-process partners, not a sandbox against malicious code
already running in the process, the same trust model as the rest of
the room. A partner could still queue an ordinary room digest; what
it cannot do is use the request reply path without the owner's yes.
Today `server.py` exposes none of this over HTTP.

## Refused / not built

Auto-replies of any kind, including "we got your message" templates;
model classification or keyword sniffing to invent a kind; priority
or urgency scores; Telegram/email/GitHub adapters, HTTP routes, or UI
in this slice; requests stored as worker events with leases and
dead-after-retries; silent redaction of secret-like originals;
ready-to-task shortcuts around the Prompt Pyramid gate; copying the
reel's prompt, funnel, or paid dependencies.

## Named gaps and choices

- Export: `ao_*` was already missing from `core.export()`; `rq_*` is
  deliberately not added either. Personal data in an export deserves
  its own decision.
- Retention: no auto-delete; dismissed requests keep their original.
  A purge is an owner act for a later slice.
- Adapter order when wiring comes: GitHub issues first (templates
  already structured), apps email second, Telegram only if a real
  channel ever exists. The adapter resolves the reply destination
  owner-side from the request named in the outbox idempotency key,
  and decides how a secret-refused sender is told. Wiring gets its
  own auth review.
- Registry: 185 -> 188 (182 at audit time, #101 landed first) (built core, queued wiring, rejected
  auto-reply route).

## UNVERIFIED

Everything live, by design: no real issue, email, or message has
ever flowed through this; template headings were read from the repos,
but real senders edit templates in ways fixtures will not predict; no
HTTP route, UI, adapter, or sender; concurrency is guarded by
conditional updates and unique keys, not proven under parallel
adapters. Classification quality on real requests is unknown until
real requests exist. The honest claim is deterministic and
explainable, not accurate. Tests are invented fixtures and fake
clocks only.
