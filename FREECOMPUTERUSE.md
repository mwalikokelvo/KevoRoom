# FreeComputerUse harvest (Dec 17, 2026)

Primary source verified live via GitHub API only:
OthmaneBlial/FreeComputerUse README, docs (TEACH, ARCHITECTURE,
BENCHMARKS, LOCAL_DATA, THREAT_MODEL), SECURITY, ROADMAP, CHANGELOG,
releases, tags, issues/PRs, full tree, license, package metadata.
No install, no clone, no code or text copied. Mechanisms only,
original code. Their install commands were not followed.

## Verified facts

- Small and solo: created Sep 18, 2026; 68 stars, 3 forks, 1
  subscriber at check; one contributor (359 commits); MIT;
  TypeScript on Playwright plus Zod, Commander and an MCP server
  package; Node 22.13+. Main last committed Oct 25, 2026 (the
  Dec 11 push is a Dependabot PR). Issues/PRs to date are four
  Dependabot bumps only — no user issue history to learn from.
  No GitHub Actions CI by stated policy; validation is a local gate
  the author runs (221/221 tests claimed Oct 25 on macOS/Chrome).
  Self-reported, on one machine: attention, not trust.
- The headline feature is unreleased: procedures, teach mode and
  smart replay are on main, not in npm/GitHub release 0.2.23
  (Sep 27, 2026, a redaction security patch; 14 tarball downloads
  at check). Anyone quoting the demo is quoting main.
- Core idea, and it is the right one for us: pay the model once,
  then replay locally. A procedure is a saved step list with typed
  parameters (text/file/secret), a start page, preconditions, a
  completion check, up to ten earlier versions and run history, in
  local SQLite. Four ways in: demonstrate it in the browser, write
  the steps (English/French, `|` alternatives per element), keep a
  run the model completed, or demonstrate one step when a run gets
  stuck. Recorded targets are semantic (role, name, label, stable
  id) — no screenshots, no coordinates. A long pause before a step
  lengthens that step's replay wait.
- Replay: recorded target first, then saved alternatives, with no
  model. A step that still fails gets a one-step model repair (or a
  human demonstration); after two repairs the rest of the task is
  re-planned from the current page in one request, and the success
  check must still pass. A successful repair becomes a new version
  keeping the old target as fallback, so a procedure that survived
  a language switch then runs in both languages with no model call.
  Requests find procedures by scoring name/description/keywords/
  steps with English/French synonyms, reading parameter values out
  of the request and asking only for the missing ones.
- Approvals: publishing, paying, deleting, sending, sharing and
  access changes confirm on every run; a demonstration is never a
  standing approval. Normal mode also approves each new site origin
  before its first request and blocks private/reserved addresses
  through a loopback vetting proxy (redirect hops, WebSockets,
  DNS-rebinding fixtures described). Sign-in and security challenges
  pause for the human; no CAPTCHA or 2-step solving. The model gets
  a fixed typed action API — no shell, no arbitrary JavaScript.
  Selector ambiguity is refused for mutations. Exports carry steps,
  parameter names and checks, never values, paths, history or keys.
- Measured, honestly scoped by the author: one simulated app-store
  release run nine times (explore, new values, UI change, French,
  back). Unchanged replays 0 calls against 17–20k tokens first run;
  a minor UI change cost 3–4 calls (37–51% of first-run tokens); a
  first French run 6–8 calls, later switches 0. DeepSeek 27/27 over
  three trials, one trial each for two subscription CLIs. Limits
  stated plainly: one task, one simulator, small sample; on the real
  console only the signed-out start was checked. Bugs the trials
  found (success-text language, version merging, a hung CLI call)
  are listed with fixes — good evidence hygiene, worth copying as
  a habit, not as numbers.
- Providers: bring-your-own API keys (several contract-tested only,
  no live key yet), OpenAI-compatible endpoints, or signed-in
  provider CLIs for consumer plans; keys to OS keychain or a private
  file; retries, fallback and escalation. Vision is opt-in and
  last-resort, form fields masked, point targets never saved. MCP
  is local stdio, four bounded tools, approvals still human.
- Data: browser profiles, history and downloads stay local, but
  local data is unencrypted and never expires automatically. Task
  and selected page context go to the chosen provider.

## Built here (original, `kevoroom/procedure.py`)

Shared core on top of desk.py workflows (#77/#79) — same owner
signing, same approval classifier, same secret scanning; AnF later
supplies the executor, page probe and repair model. Stricter than
the studied app where our rules demand it:

- Deterministic replay, zero model calls on an unchanged page —
  proven by a mock model that raises if touched, including with new
  variable values and alternative labels. Dry-run default; live
  needs executor + probe + procedure-and-variables signed by the
  owner. Precondition (`require_text`) and success `expect` checks
  with alternatives; no observation is never an empty page.
- Drift detection per element: missing / ambiguous / disabled, plus
  page-changed and expect-unmet. Only a missing element may ask the
  model, once, about that step only — template label and visible
  control names, no typed or variable values, no page text. The
  answer is a proposal: validated against the real page (unique,
  enabled, non-password), acted on only if the owner accepts, then
  saved as an alternative with the old label kept and the version
  bumped (old signature no longer authorises it). Two repairs per
  run, then stop — we do not re-plan the rest unasked (rejected,
  below).
- Approval before submit/send/pay-class steps on every run, also in
  dry-run, also after a repair (a repair proposing "Submit now"
  parks), also when a variable fills in the label, also with
  zero-width characters hiding in it, in English, Spanish and
  French verbs. `submit` itself was missing from desk.py's approval
  words — fixed there so workflow replay gains it too. The
  teach-time sensitive flag can only add caution. Typing into an
  Email/Message field does not park; the click that submits does.
  Known limit, stated in code: a button called "Continue" that
  submits is invisible to heuristics — the sensitive flag is the
  backstop.
- Variables: typed values are `{{variable}}` only, by construction;
  secret-like names, values and card numbers refused; classification
  runs after substitution. Run logs never carry typed values.
- Teach-mode recording contract: password / one-time-code / card
  fields excluded entirely (not even the field name kept) and
  replaced by one pause so the user types them at replay; typed
  values never stored (each becomes a variable); coordinates and
  screenshots dropped; opened URLs lose query and fragment, where
  tokens live; unknown events refused.
- Token savings meter: calls and tokens per run and cumulatively,
  savings claimed only against a recorded first run and only for a
  run that finished — no invented estimates. Export carries steps,
  variable names and checks, unsigned, dry-run until the owner signs.

Tests: `tests/test_procedure.py` (zero-call replay, repair-only-
changed, approval every run, teach contract, meter, fail-closed
shapes). Real browser, real page, real model: UNVERIFIED.

## Rejected, with reasons

- Ultra mode (skips origin and action approvals): never. Our
  approvals have no off switch.
- Re-planning the rest of the task in one request after two repairs:
  a page that changed that much is a new task; stop and show the
  user. (Queue may revisit as an explicitly approved re-teach.)
- Secret parameters and recorded secret-field steps: secrets are
  not variables here. Pause, user types, resume.
- Stored typed literals, coordinates, vision point targets,
  unencrypted never-expiring local history.
- The demo task itself (public app-store publishing): our apps are
  private and sideloaded, never in public stores.
- Consumer-subscription CLI routes as a new provider path: the
  three-tier router already covers local / own-key / real Claude;
  private work never fails over to training providers.
- Installing, cloning or copying anything; npm/global installs;
  their benchmark numbers as our claims.

## Queued (gated in the registry)

- AnF wiring: real executor + accessibility/DOM probe, teach-mode
  capture UI, pause/approval/repair prompts in the pill, device
  proof on the laptop (8.3 GB, integrated graphics — replay is
  cheap, which is the point).
- Find-a-procedure from a spoken request (scoring + synonyms,
  Spanish included), asking only for missing variables; written-
  steps parser (English/Spanish/French, alternatives).
- Version history store with restore and success rate per procedure;
  upload parameters (local file alias only, never a model-supplied
  path); keep-a-completed-run; demonstrate-one-step when stuck;
  long-pause-becomes-longer-wait.
- Origin approval + private-address guard for any AnF browser
  acting, and redaction of auth transaction values in traces.

## Per-app verdict

- KevoRoom: shared core built here, once.
- AnF: the slice that acts — executor, probe, teach capture, voice
  prompts. Queued gated.
- AnFBooks / AnFSpanish: no browser automation; rejected for them.
  Reuse candidate only: the savings-meter honesty rule (savings
  only against a recorded first run) wherever they cache model work.
