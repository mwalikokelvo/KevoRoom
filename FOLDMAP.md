# FOLDMAP — foldable codebase map + dry-run simulation

Mined lesson (WeaveMind/Weft study, Dec 17, 2026; no signup, no install,
no code copied): an assistant works better when it can see a system's
outer shape in few tokens, unfold one group at a time, have bad wiring
refused before anything runs, park human decisions instead of guessing,
and rehearse a piece on made-up data. We do not need a new language for
that — `kevoroom/foldmap.py` is the Ponytail version in stdlib Python.

Claims checked against primary sources: the public repo exists
(WeaveMindAI/weft, Rust, active) and the language does fold node groups
into typed interfaces; but "20x" in the marketing is speed, from the
vendor's own shifting benchmarks, not a measured safety multiple, and
the licence is O'Saasy (source-available, anti-competing-SaaS), not an
OSI open-source licence. Early, breaking changes possible, by its own
README. Full evidence in the study report, not repeated here.

## What it does
- `fold_map(files, token_budget)` — AST-parses caller-supplied Python
  text (never imports/executes), drops bodies/defaults, and redacts
  secret-like text in every rendered field (path, imports, names,
  signatures, methods, docs): assignments like token/auth/credential,
  known key prefixes, URL and query secrets, DSNs, JWTs, long
  token-like strings, zero-width normalised. **Secret-like text
  redacted, not a guarantee** — patterns cannot prove a map holds no
  secret (and long innocent words may be redacted too), so never feed
  it credentials. Folds level 0 interface+docs → 1 public signatures →
  2 names → 3 modules only, counts omitted modules if the budget is
  tiny, and `losses` names what each level threw away. The budget binds
  a conservative estimate (~3 chars/token) only, not a real tokenizer.
  A map says its level; it is never passed off as the source.
- `unfold(files, path, token_budget)` — one module at level 0 inside
  the same estimated budget, truncation named; unknown path errors.
- `PRIMITIVES` — node catalogue to shop from (trigger/transform/model/
  human/database/service/queue_task/digest), each with an approval
  class that is a **floor**: a caller may raise it, never lower it to
  `none` (queue_task is a write and parks). Metadata only; listing
  grants nothing.
- `simulate(nodes, edges, test_data)` — dry-run journal
  done/parked/skipped/error. Cycles, unknown wires, multiple inputs
  (an explicit merge is a real decision, refused rather than guessed)
  and credential-shaped input refused up front — recursively through
  bytes/sets/tuples, node ids, actions, configs and edges, with one
  structural exception: a transform's top-level `{"key": "title"}`
  naming a plain field. Transforms are a 5-op allowlist; any
  non-`none` approval class parks, and so does any non-empty action
  not on a small safe allowlist (`SAFE_ACTIONS`, normalised), so a new
  consequential verb is safe by default. Downstream skips.
  `executed_for_real` is always False.
- `runner_config()` — dry-run, no credentials, no network, bounded; a
  caller config is never trusted as-is, its bounds always re-run
  through `runner_config()`. All input is capped (files, characters,
  path, symbols, edges, data size/depth, template output), paths are
  relative POSIX only (no backslash, drive letter, control character,
  leading `/`/`~`, empty or `..` segment), and malformed types raise
  `ValueError`, never crash.

## Not built / queued / rejected
- Queued: canvas rendering of the journal (needs screenshot proof and
  the user's device verdict), wiring fold_map into partner task briefs,
  freezing a passing simulation case and re-running it after changes,
  non-Python maps (JS/Rust) for the other apps.
- Rejected: adopting a new language or runtime, real execution with
  credentials, self-provisioning infrastructure, token counts claimed
  as exact (estimate is labelled an estimate).

## UNVERIFIED
Real-repo integration, CI, UI, device, and whether folded briefs
actually cut partner mistakes — measure before claiming.
