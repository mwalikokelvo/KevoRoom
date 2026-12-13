# The Gate (v2 Phase C)

Original implementation; feature ideas only. Private/free.
Kelvin's gates in code, not just in prose:

- **Main locked.** Merges happen only as PR merges through the Gate
  queue. No direct main writes; no force-push anywhere (no force flag
  exists in any executor argv).
- **Merge queue.** A merge proposal needs green checks + independent
  review (reviewer ≠ author) + a github.com evidence link, recorded as
  evidence; then Kelvin approval queues it; execution claims are
  serialised — one Gate action at a time, oldest queued merge first.
  Never-merge branches are blocked at creation and again at approval.
- **Gated git actions.** Rebase lands on a NEW branch replayed onto the
  target; cherry-pick lands on a NEW branch from the target; pushes are
  new-ref only (cannot rewrite history). Stash/partial-stash refuse to
  run on main or on the wrong branch. Conflict patches apply
  UNCOMMITTED for author review. Failed rebase/cherry-pick aborts and
  cleans up, leaving the original branch untouched.
- **Runner allowlist.** Execution is a manifest (kind/repo/branch/
  target/pr_ref/payload + profile name) claimed from the queue; the
  runner-side executor (`gate.execute_local`) validates fields and
  constructs argv locally — no shell, no caller argv. Committer
  identity: host config wins, else a labelled `Kevo Room Gate
  <gate@localhost>` (never impersonates Kelvin).
- **Partner assists.** Commit message / PR text / explain diff /
  review / conflict proposal / changelog requests answered by partners.
  Accepting an assist NEVER applies it (`applied: false`); a human or
  partner applies it as a normal branch + PR. No blind apply endpoint
  exists.

Conflict view: Lanes diff-between test-merge prediction (Phase B) plus
conflict_resolve proposals here.

UNVERIFIED: real PR merge executed through the Gate on the laptop
runner (needs gh auth there + Kelvin-approved first run), live CI/review
evidence recorded from real GitHub events, real-device Gate UI.
