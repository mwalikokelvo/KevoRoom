# Agent-review optimizer

Overnight, an optimization agent reviews partner-agent instructions and
finds stale entries: superseded values (old pricing, changed guideline),
duplicate lines, expired dates. It prepares exact diffs for every find.

- **Safe class is an allowlist**: duplicate removal, expired-note
  removal, and canonical keys explicitly marked safe. Auto-corrected,
  each with an audit-log entry. The class label is re-derived at apply
  time, never trusted from the proposal.
- **Approval class is everything else** (pricing, permissions,
  releases, spending, secrets, guideline/standing-rule changes, other
  deletions, synonyms included): exact diff prepared, held for user
  approval, never auto-applied.

Reuses the .learn promotion gate: evidence + exact diff + audit log;
standing rules change only on the user's word. Corrections-mining feeds
it: patterns in 3+ chats become canonical values to check against.

Thin core: `kevoroom/optimizer.py` (`review`, `apply_safe`, `classify`),
tests in `tests/test_optimizer.py`. Queued remainder: scheduled
overnight run over live bot instruction files, KevoRoom UI for held
proposals, canonical-values source from registry/corrections.

## Remainder (built)

- **Overnight runner** (`overnight_run` / `optimizer_tick`): read-only
  sources, proposals only, nothing applied, fingerprint-deduped.
  Scheduler wiring: set `KEVOROOM_OPTIMIZER_SOURCES` to a directory of
  bot instruction `.md`/`.txt` files (read-only); optional
  `KEVOROOM_OPTIMIZER_SAFE_KEYS=model,tone`. Runs once daily at/after
  02:00 local via the existing scheduler. Unset = disabled.
- **Canonical-values source**: correction rules from the registry store
  (`key: value` rules) plus corrections-mining patterns with count >= 3,
  merged under any explicit canonical map.
- **Held-proposals UI/API**: `optimizer_proposals`, `optimizer_decide`,
  `optimizer_audit`, `optimizer_run`. UI section lists held/ready
  proposals with exact diffs; approving records the decision and
  returns the patch to apply in the source repo via branch + PR.
  KevoRoom never edits bot instruction files.
- **Persisted redacted audit**: `optimizer_runs`, `optimizer_proposals`,
  `optimizer_audit` tables; tokens, keys, emails and long hex are
  redacted before persistence.
- Approval class is never auto-applied, including after approval here:
  application happens in the source repo under its own review gate.
