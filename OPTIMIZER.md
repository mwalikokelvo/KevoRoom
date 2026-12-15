# Agent-review optimizer

Overnight, an optimization agent reviews partner-agent instructions and
finds stale entries: superseded values (old pricing, changed guideline),
duplicate lines, expired dates. It prepares exact diffs for every find.

- **Safe class** (wording, duplicates, expired notes, non-sensitive
  values): auto-corrected, each with an audit-log entry.
- **Approval class** (pricing, permissions, releases, spending,
  secrets, deletions): exact diff prepared, held for user approval,
  never auto-applied.

Reuses the .learn promotion gate: evidence + exact diff + audit log;
standing rules change only on the user's word. Corrections-mining feeds
it: patterns in 3+ chats become canonical values to check against.

Thin core: `kevoroom/optimizer.py` (`review`, `apply_safe`, `classify`),
tests in `tests/test_optimizer.py`. Queued remainder: scheduled
overnight run over live bot instruction files, KevoRoom UI for held
proposals, canonical-values source from registry/corrections.
