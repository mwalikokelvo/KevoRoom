# Automation recipes + visual builder

Owner-only. Recipes are evaluated by scanning room state on
`automation_tick` (PWA button, API, MCP tool, or the built-in scheduler
thread via `KEVOROOM_AUTOMATION_TICK_SECONDS>=60`). `pr_merged` keys off
structured GitHub-sync provenance (the merged flag set from a validated
payload), never evidence free text. Signed webhooks are verified at
`POST /webhooks/github` (see HARDENING.md); live delivery and a real
host running the scheduler are UNVERIFIED until deployment + soak. Enabling a recipe fires on matching historical
events (rate-limit permitting) — dry-run first to see exactly what would
fire.

## Recipe format
```json
{"name": "verify merged", "room": "ops", "trigger": "pr_merged",
 "trigger_config": {"repo": "mwalikokelvo/KevoRoom"},
 "action": "queue_task", "action_config": {"title": "Verify {task}"},
 "rate_limit_per_hour": 12, "enabled": false}
```
Triggers: `pr_merged` (merged evidence from GitHub sync), `blocker_stale`
(`stale_hours`), `decision_approved`, `schedule` (`interval_minutes` >= 15).
Actions, allowlisted: `queue_task`, `post_digest`, `notify_needs_kelvin`.
Automation can never approve, merge, release, or spend; forbidden actions are
rejected at validation. Title placeholders: `{repo} {task} {decision}
{recipe} {room}`.

## Guardrails
- Private/invite-only rooms only; never public, never E2EE (no plaintext).
- Dry-run records what would fire and writes no task/message; it does not
  consume the event.
- Idempotent: a done event never fires twice for the same recipe.
- Rate limit per recipe per hour (1-60, default 12); excess is recorded
  `rate_limited`, not executed.
- Emergency stop wins: global/owner pause skips the whole tick, room pause
  skips that recipe; skips are audited.
- Every run (done/failed/rate_limited/dry_run) is in `automation_runs` and
  the audit log. Failures are recorded, never swallowed.
- Versioned: update creates a new version; rollback restores a prior
  snapshot as a new version after re-validation.
- Visual builder in the PWA: list, create (disabled by default), dry-run,
  enable/disable, run-now. Owner token only, same as the dashboard.
