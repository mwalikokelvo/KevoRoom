# Software factory, lit version (Dec 17, 2026)

Studied: a "Software Factory 101" one-pager reel (Christian Acuna,
ai-native-founder.com, a course funnel; its ~150 lessons / 162 shipped
are simulation counters, no own-scale data), Addy Osmani's "Software
Factories, Light and Dark" (July 20, 2026, addyosmani.com), and the
primary sources behind the examples. Mechanisms only, original code.

Coverage, honestly: NOT exhaustive. Instagram total unknown (4 reel
summaries, same diagram re-cut; photos/carousels inaccessible), TikTok
22 known / ~10 captions, YouTube 4 known / 2 summaries, course behind
signup, not accessed. Osmani and the cited company sources read at
primary level.

## What the primary sources actually say

Osmani is more cautious than the reel: verification is the constraint,
autonomy only as far as you can cheaply and reliably verify ("back
pressure"), comprehension debt grows while tests stay green, and a
~4-month dark factory ended in manual debugging. The learning loop /
company brain is the reel author's addition, not Osmani's.

The numbers are mostly real but self-reported activity, not proof of
learning, healing or cheapening: Stripe Minions >1,300 merged PRs/week,
human-reviewed, no production access; Ramp Inspect ~30% to ~75% with
shifting denominators, Glass admits $1.5M of tokens in one week;
Anthropic >80% of merged code by attribution; OpenAI Codex a greenfield
internal beta, "1/10th the time" its own estimate; Vercel AI SDK
25-35% of weekly merges, humans merge everything; Every: five products,
one or two people each, "each feature easier" a thesis with no
time/money series; Shopify River 3,536 co-authored PRs/30 days on years
of platform rebuild, human approval mandatory. NBER WP 35275 cuts the
other way: commits +240%, releases +30%, total usage flat.

Unverified everywhere: "learns/heals itself" (documented reality: an
agent drafts a fix, a person releases it) and "each feature less time
and money" (no cited source publishes that series). Rejected: dark
factory, bypass permissions, lesson/PR counts as success, pulling
browser session cookies into an agent (the creator's other caption).

## Already had, before this round

Loop + walls + human gate: factory review rounds (routed lenses,
wait-all, SHA-pinned verdicts, red refused, max 2 reworks, needs-human
card, escalation surfaces, never merges), Prompt Pyramid gate, guard,
always-on plumbing, chaos drills, request triage, bot trust check,
capability registry + harvest, corrections miner, AnF eval gate.

## Built here: the learning loop (`kevoroom/factory_brain.py`)

- Every CHANGES finding, owner note, red-check refusal and reported
  failure leaves a lesson automatically, fingerprinted (repeats raise
  the count, never copies), secret-scanned, expiring after 180 days
  unless promoted. Gate-bypassing text is quarantined, never fed
  onward and never promotable (defense in depth: lessons stay untrusted data, labelled
  past evidence; no regex makes them safe to obey). Raw lessons stay
  in their room; only owner-promoted rules travel between rooms.
- Head start: a starting job gets the most relevant live lessons for
  its repo/surfaces/title, capped at 8, with evidence and repeat
  count, labelled past evidence, not instructions. Stored on the job
  and shown in the export.
- Two tiers: raw lessons append freely; a standing rule needs the
  owner (`factory_lesson_promote`, into correction rules).
- Failures come back as work: `factory_failure` makes one Proposed
  intake task per fingerprint (gate never fabricated), bounded at 20
  open heals so a storm cannot flood the queue.
- Harness contract at start (optional for old callers, enforced once
  declared): sandbox, tools only what the job needs (release,
  spending, secrets, merge-main, delete, deploy, public-post never),
  done checks, network. A submit whose command does not run every
  declared done check is refused. Sandbox/tools/network are
  declared and consistency-checked, not runtime-enforced; the
  builder declares them, so they are a contract to review against,
  not a cage.
- Measured compounding (`factory_metrics`, owner): jobs by state,
  first-pass, average reworks, seconds to pass, earliest vs latest
  only with 4+ passed jobs, CI minutes only as recorded
  (`factory_ci_record`, never double-counted, never estimated).
- Review backpressure visible on start/board/metrics and advisory
  only: lanes are never capped for each other; a full review queue
  means add review capacity. Named deciders on every job summary.

## Allocation

KevoRoom owns it (shared coordination core). AnF/AnFBooks/AnFSpanish
get the benefit through jobs run for their repos; no copy per app.
Queued, not built: comprehension-debt audit, test-the-tests checks,
autonomy tier per loop, UI surface for metrics (screenshot proof owed
then), searchable sessions.

UNVERIFIED: live partners, real multi-week compounding, device UI.
No release. The factory never merges or releases.
