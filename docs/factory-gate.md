# Factory gate

The factory never claims a broken feature works, and the owner never
blocks the buildup. `tools/factory_gate.py` (stdlib only, same spec in
every app repo) enforces both. Claims live in `claims.json`; CI runs
`python tools/factory_gate.py --selftest` and
`python tools/factory_gate.py validate claims.json` on every PR and on
push to main.

## Router: who decides

- Owner-only kinds - spending, secrets, deletion, release, danger,
  irreversible, taste-final, account - go into one batched owner
  packet. No default is taken on the item itself, and the lane
  continues on other work while the packet waits.
- Everything else the factory decides itself, recording the rationale,
  whether it is reversible, and the timeout default (proceed with the
  reversible default; revisit on new evidence).

## Proof pack: what "working" requires

A claim may say `working` only with a fresh (30 days or less) proof
pack: core journey passed, artifact head recorded, tests green at that
exact head, independent review, desktop and mobile screenshots, a
functioning receipt (the feature did the actual work, not just showed
a panel), and a seeded-bad case that the checks caught.

Missing or stale proof fails validation and auto-downgrades the claim
to `unverified`. A failed core journey, or a seeded-bad case that
escaped, downgrades to `quarantined`: labelled honestly, never claimed
working, until a fresh full proof pack passes. Honest `unverified` and
`quarantined` labels always pass the gate - honesty is never punished.

## UNVERIFIED is the loop's job first

Every claim carries a `self_test_route` and `owner_role: first-user`.
UNVERIFIED is worked by the loop itself first - synthetic runs,
emulation, screenshot analysis, audio analysis, partner prover - so
the owner meets features as first user, never as QA. Only true
ears/eyes/taste judgement reaches the owner, and then as a first-use
verdict, not a testing chore.

## Self-heal

Bug and failure intake is attended by the loop: acknowledge,
reproduce, root-cause, fix, review, and close only with in-hand proof
(the fixed core journey shown working at the exact head). A fix that
is merged but not proven in hand stays open and labelled unverified.

## Learning loop

Every owner-pointed mistake becomes, in order:

1. a lesson, recorded where the work lives;
2. a correction-to-check: a lint rule, type, test or gate seed that
   fails loudly on the same mistake - prose alone does not count;
3. a head-start: the seeded repeat is shown caught by the check
   before the fix is claimed;
4. non-recurrence measured: later runs report whether the class
   recurred, and a recurrence reopens the lesson instead of being
   explained away.

The gate selftest seeds the generic past owner-caught class - a
show-only surface claimed working - and must catch it every run.

## Batched owner packet

Owner-only items are batched into one packet with a plain yes/no per
item and, for each no, where it finishes and what holds it. The packet
never drips one approval at a time, and nothing in it stops the lane.

- AnF
