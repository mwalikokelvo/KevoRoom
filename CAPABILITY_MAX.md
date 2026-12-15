# Capability max — underused Kevo capabilities applied to the apps and queue

Dec 15, 2026. Six capabilities Kevo already has but the app/queue work
barely uses, each harvested into the registry as `queued` with a Prompt
Pyramid gate (outcome, pass/fail check, research, interview, examples),
a smart allocation, and a next action. Registry: 120 → 126 capabilities,
12 rules unchanged. Nothing here is built yet; every entry says
UNVERIFIED until its check passes. Boundaries unchanged: private apps,
no public stores, no spending, no copied code, installs start empty,
no secrets or personal memory in any repo, merges green one at a time
after independent review, releases only on the user's tap.

| # | Capability | Allocation | First slice |
|---|---|---|---|
| 1 | Workflow sweeps for landing/audit | shared, KevoRoom, AnF, AnFBooks, AnFSpanish | One landing sweep + one audit sweep spec, dry run |
| 2 | Visual-grounding UI proof in review gate | shared, KevoRoom, AnF, AnFBooks, AnFSpanish | Checklist in review template, next UI PR |
| 3 | Transcribe + spoken driving briefs | shared, AnF, KevoRoom | Brief format from a real queue snapshot |
| 4 | Hooks: event-driven CI/queue vs polling | KevoRoom, shared | Poll inventory, one CI-complete hook pilot |
| 5 | Artifact live queue dashboard | KevoRoom, shared | Read-only v1 spec, smallest phone page |
| 6 | Device-data grounding | shared, AnF, KevoRoom | Checklist in brief/draft templates |

## 1. Workflow sweeps for repeatable landing and audit rounds

Outcome: a repeatable sweep definition in code — fan out review,
checks and harvest over a named set of pull requests or repos, collect
one evidence table, stop at the merge gate. Landing and audit rounds
recur every day in the same shape; deterministic orchestration makes
coverage complete (every open PR exactly once) instead of remembered.

Check: dry run covers every open PR in the named repo exactly once,
reports green/red with links, flags name-rule and secret issues, and
merges nothing by itself. Merges still go one at a time, green,
independently reviewed — the sweep proposes order, humans/agents merge.

Allocation: shared core once (sweep shape, evidence table); each repo
is a target, not a fork. KevoRoom owns the queue view of sweep results.

Next: write one landing sweep and one audit sweep spec; dry-run the
landing sweep on one repo and compare coverage/time vs the manual round.

## 2. Visual-grounding UI proof in the review gate

Outcome: every UI review carries grounded proof — desktop and mobile
screenshots with the primary action, navigation, and any overflow or
overlap located, boxed and counted, not eyeballed. This closes the
recurring UI-quality miss with a check a reviewer can rerun.

Check: review fails when a screenshot is missing, the primary action
cannot be located exactly once per screen, or counted elements
disagree with the claimed layout. The user's real-device judgement
still decides taste; grounding decides presence, count and position.

Allocation: shared review gate for all four apps; each app supplies
its own screenshots. Reuses the queued clear-CTA audit and the unslop
UI checklist instead of duplicating them.

Next: add the visual-proof checklist to the review template and run
it on the next UI PR in any app.

## 3. Transcribe and spoken driving briefs

Outcome: the user speaks a note and gets a gated task in the room;
the user asks while driving and hears a short brief — what landed,
what waits on the user, one decision at most. Hands-free is where
the queue currently goes silent.

Check: transcript keeps names, numbers and negations intact on a test
set; brief stays under two minutes spoken; nothing sends, merges,
releases or spends on voice alone — a confirm step is required, and
the first listening test happens parked, not driving.

Allocation: shared brief/transcript format; AnF is the in-car slice,
KevoRoom is where the gated task lands. Reuses hands-free driving
mode, the spoken morning digest preset and dictation cleanup.

Next: draft the brief format from a real queue snapshot, then a
parked-car listening test by the user before any driving use.

## 4. Hooks for event-driven CI and queue updates vs polling

Outcome: CI completion, PR and queue events wake the right lane at
once; polling remains only as a slow safety net with a stated
interval. Polling burns calls and still answers late; events answer
when the thing actually happens.

Check: pilot shows event-to-lane latency and provider call count
before/after; duplicate events change nothing twice (dedupe by event
id); a rate-limit response stops that provider lane; hooks never
merge, release or spend.

Allocation: KevoRoom owns event intake and lane wake-up; shared
dedupe/rate-limit rules. Reuses the gate merge queue, scheduler
pause/resume and urgency states.

Next: inventory current polling loops, then pilot one hook on CI
completion and measure latency and call count against polling.

## 5. Artifact live queue dashboard

Outcome: one durable dashboard the user revisits — lanes running, PRs
by state, registry counts, decisions waiting on the user — each with
a freshness time. A chat card scrolls away; the queue deserves a page.

Check: every number traces to a named source with an updated-at time;
stale data says so plainly instead of showing a confident wrong
number; read-only v1 changes nothing in any repo; no secrets or
personal memory on the page.

Allocation: KevoRoom data, shared presentation. Reuses ask bar/saved
views, parallel lanes and registry audit — the dashboard displays
them, it does not reimplement them.

Next: spec the read-only v1 data sources and stale-data label, then
build the smallest page the user can open from the phone.

## 6. Device-data grounding for names, contacts and calendar dates

Outcome: before a draft, reminder or schedule is proposed, names,
contact details and dates are grounded in cached device contacts and
calendar, with ambiguity shown instead of guessed. Wrong-name and
wrong-date drafts are the cheapest errors to prevent and the most
annoying to receive.

Check: test tasks show the grounded source for each name and date;
ambiguous matches ask the user; only fields the task needs are read;
device data never enters any app install, repo or seed — grounding
happens in the brief, not in shipped code.

Allocation: shared grounding checklist; AnF (voice calendar/email)
and KevoRoom (briefs, wake/leave-by) consume it. No app bundles
device data; installs still start empty.

Next: add the grounding checklist to brief and drafting templates;
test it on the next scheduling or drafting task and count corrections
avoided.

## Pilot order

Cheapest proof first, all lanes parallel per the user's multitasking
rule: visual-grounding checklist (next UI PR, no new code), hooks
pilot (one event, measured), workflow sweep dry run (one repo),
device-data checklist (next draft), dashboard v1 spec, spoken brief
format. Each pilot reports evidence or UNVERIFIED; a failed pilot
lands in the registry as `failed` with evidence, never re-claimed.
