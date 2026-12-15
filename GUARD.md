# Guard pilot (KevoRoom first)

Shadow-first guardrails shared by local hooks and CI. Smallest full
pilot: one manifest, one stdlib checker, reversible installer, PR
metrics. No release; nothing here publishes anything.

## Ladder

`shadow` (counted in metrics only) -> `warn` (printed, never blocks)
-> `block` (fails). Promotion needs a week of clean metrics plus user
approval, one rule at a time. In the pilot only the catastrophic six
block: G01 secrets, G02 personal name, G03 unsafe models (committed
weights or unpinned model downloads), G04 wildcard bind, G05 scripted
release, G06 direct main. The other 19 rules warn or shadow; see
`guard/rules.json` for all 25 with reasons.

Personal-name tokens are never stored in the repo: set
`GUARD_NAME_TOKENS` (comma-separated) in your shell/CI secret and G02
enforces them; unset, G02 is inert and the scrub stays a review duty.

## Use

```sh
python guard/guard.py --check-manifest   # 25 rules, parity gate
python guard/guard.py --staged           # what pre-commit runs
python guard/guard.py --all              # what CI runs (mirror)
python guard/guard.py --changed origin/main --summary
python guard/guard.py --staged --fix     # G22-G24 whitespace only
python guard/install.py --dry-run        # preview hook install
python guard/install.py                  # set core.hooksPath
python guard/install.py --uninstall      # restore previous value
```

Auto-fix is safe-deterministic only: trailing whitespace, final
newline, CRLF -> LF. It never touches a catastrophic finding.

Fake test fixtures that must look secret-shaped carry a narrow,
reviewable per-line exemption: a trailing `guard:allow G01` comment
skips only that rule on only that line. Anything broader needs review.

## CI mirror + PR metrics

CI runs the identical `guard.py --all --check-manifest` and appends
`--summary` metrics (files, block/warn/shadow counts, per-rule counts,
manifest SHA-256 prefix) to the job summary, uploading the JSON as an
artifact. Local and CI verdicts match because script + manifest are
the same files; the manifest hash in metrics proves which rules ran.

## CONTEXT hierarchy

Four files: `CONTEXT.md` (root) > `kevoroom/CONTEXT.md`,
`tests/CONTEXT.md`, `guard/CONTEXT.md`. Deeper narrows, never loosens
root. G25 shadows if any of the four goes missing.

## Rollout queue (after this pilot proves out)

1. KevoRoom pilot (this PR).
2. AnFSpanish: same manifest, app-specific rules swapped in.
3. AnFBooks: same, plus voice-pack/model rules first-class.
4. AnF: split into audit / dedup / prune / context / hooks / metrics
   PRs; never one giant guard PR.

Each step: shadow first, catastrophic-only blocking, metrics before
any promotion, user approval before a rule starts blocking.
