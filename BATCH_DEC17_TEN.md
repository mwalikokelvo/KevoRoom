# Ten-video batch, Dec 17 2026 — built, queued, rejected

Paraphrased mechanisms only. No code, design, text, assets or look
copied from any video or repo studied. Audio UNVERIFIED for all ten
(no transcriber available); evidence is visuals and on-screen
captions, so missed-count is **0 knowingly within that visual
evidence**, not a claim about spoken content.

Accounting from the inspections: **262 lessons — 50 already covered**
by pill / lanes / desk / procedure / controlplane / swarm / foldmap /
design_gate / guard / ship_check / hardening / honest_choice /
safecore, **180 gaps identified, 32 rejected**. The 180 gaps overlap
heavily across videos (honest labels, deadlines, consent and evidence
recur in five of them), so they were consolidated by theme rather than
built ten times: **75 shared-core contracts in 5 modules / 10 themes
built here, 18 per-app or native slices queued gated below**. That is
deliberately not "180 built": a core contract is not a device feature.

## The ten, in one line each

1. Sidebar demo claiming 0px — a measurement claim is checkable, and
   only a measurement settles it.
2. Local-AI meme — the 35B model named is rejected (even 1-bit is
   roughly 10-11 GB against an 8.3 GB machine), the GPU runtime named
   has no integrated-graphics path, and pipe-to-shell installs stay
   rejected.
3. Nine "free" repos — five of nine are not truly free; one studio has
   no licence, needs a paid key and exposes public URLs; one voice
   tool is AGPL code with non-commercial weights; local dictation was
   the real gold.
4. Release evidence — a deploy claim is not a deployed hash.
5. Eighteen security holes plus an audit-skill method — findings are
   leads, not proof; the paid audit prices seen are rejected (no
   spending).
6. Strong plan, cheap execute — routing needs receipts.
7. Real HTML/CSS canvas — editable beats flattened; vendor benchmarks
   were internally inconsistent and the cloud route is rejected.
8. Keeping up with AI — curation by source tier and timebox, not feed.
9. UI vocabulary board — name the part, give a number, state a
   constraint.
10. Delegate vs collaborate — background unless the user is needed;
    continuous cloud video of the screen is rejected.

## Built (shared core, original, tested)

| Theme | Module | What |
|---|---|---|
| 1 Involvement router | `involvement.py` | delegate/collaborate/teach intake question; cheap reads never live control and a cheap verb cannot smuggle a delete past confirm; teach overlay (circle, name, what next, user clicks); slow/fast via the existing safecore gate; hard stop four ways; recap with undo or "cannot be undone"; idle RAM/cost meter; plan-only prefetch; per-window grant |
| 2 Glossary | `glossary.py` | UI/motion/typography/Spanish say-this-not-that; name+number+constraint; 44px hit area, layout shift, tabular numbers, sidebar gap measured-or-UNVERIFIED (0px claim fails an 8px fact); vague-adjective detector to numbered parts; karaoke word-only-with-real-timings |
| 3 Evidence honesty | `evidence.py` | benchmark record (same job/model, >=4 runs, tier, cost, exclusions; vendor numbers stay CLAIM_UNVERIFIED), comparability, import fidelity editable/flattened/dropped, measurable-change checklist, demo honesty |
| 4 Intake curation | `evidence.py` | primary > practitioner > aggregator > thumbnail, dated deduped timeboxed queue with deferrals named, what-build-does-this-change required, failure cards, pre-wall budget warning |
| 5 Release evidence | `evidence.py` | manifest, claim != evidence (hash observed on target by a named verifier), restart/restore/fallback drills, rollback with data compatibility, leak playbook (rotate first), redacted logs, health on the real path. Release still the user's tap |
| 6 Security ledger | `security_ledger.py` | 18 classes + traversal, supply chain, IDOR, rate-limit abuse, localhost binding, Android permissions, webhook replay; per repo checked/how/when; confirmed/needs-validation/rejected/clean; pure synthetic validators (SSRF incl. numeric-host encodings, exact CORS, HMAC+replay, magic bytes/size/zip limits, field allowlist, client admin never trusted, CSRF origin, traversal incl. Windows reserved names). Read-only default; execution is a separate approval |
| 7 Routing record | `evidence.py` | task class, tier+effort, escalation from observed failure, plan artifact, executor, verifier deviations, time/tokens/rework, engine substitution disclosed, one resident model on 8 GB, deterministic tiny router; private Tier B refused |
| 8 Jobs + catalog | `joblife.py` | skeleton tile, deadline to honest failure, failed reason, retry/reuse restores all settings, draining undo, favourites exempt from ageing, empty starter, bulk refusals named, missing key opens setup never silent fallback, catalog-as-truth schema allowlist, true cost and licence-per-weights, consent travels with a cloned voice, offline preset validation, kernel probe not detection, capability matrix with reasons |
| 9 Dictation trio | `involvement.py` | dictation/command/translation distinct hotkeys, dictation never commands, no-cursor floating+clipboard, local dictionary, screenshot opt-in per use, semantic-to-keyword fallback labelled |
| 10 Coding lane | `joblife.py` | hash-anchored edits, post-edit diagnostics (unchecked is not clean), real-task regression evals, imported rules preview + per-item approval, blocked-by order with cycles named, waiting-on-whom/age, progress dashes, briefing delta in plain words, inline jargon gloss, admin claimed locally before network |

No duplicates by design: action modes/confirm stay in `pill.py` (the
router calls its classifier), speed gates in `safecore.py`, briefs and
contrast in `design_gate.py`, the pre-ship list in `ship_check.py`,
GitHub signature checks and backups in `hardening.py`, model cost rows
in `honest_choice.py`.

## Queued gated (18 slices, with reasons)

1. AnF native dictation trio — needs device mic/hotkey proof.
2. AnF teach overlay + per-window grant UI — native window access.
3. AnF accessibility live lane — real screen-reader testing.
4. AnF idle meter in the pill — measured RAM on the laptop.
5. Own-app inspector UI (editable HTML/CSS, ours) — design gate first.
6. AnFBooks karaoke UI — only where real timings exist.
7. AnFSpanish karaoke/shadowing UI — same timing rule.
8. AnFBooks narration queue on job tiles — after the voice verdict.
9. Generation recipes/presets per app — catalog entries first.
10. Security ledger populated per repo — read-only audits, one repo at
    a time; any execution separately approved.
11. Release evidence wired into release checklists — user tap unchanged.
12. Intake queue UI in the room — core first, screenshot proof.
13. Glossary in the design gate PR check — with the queued gate wiring.
14. DAP/ACP protocol lanes — deferred, no current consumer.
15. Screen-recording bug reports — consent, redaction, local only.
16. Calendar free/busy lane — connector scopes to decide.
17. Conversation waiting-on board UI — data contract built, UI gated.
18. Briefing delta cards in AnF — real data sources, no invented numbers.

Per-app code was not written in this PR: the shared core fits all ten
themes, so one KevoRoom PR plus the queued slices above is the
Ponytail shape. Each slice carries its own gate in the registry entry.

## Rejected (32 in the inspections; the load-bearing ones)

35B-on-8GB and integrated-GPU-less runtimes; pipe-to-shell installs;
no-licence/paid-key/public-URL studio; non-commercial weights in a
shipped app; continuous cloud screen video; paid audits and any
spending; vendor benchmarks as evidence; faked word timings; silent
engine/provider fallback; dictation obeyed as commands; auto-trusted
imported rules; wildcard CORS; client-side admin; cloud canvas for
private work; thumbnail-tier claims as research; a demo as proof.

## UNVERIFIED

All spoken audio. Everything device-facing: overlay, dictation,
karaoke on a phone, RAM numbers, real release observation, ledger
contents for the other repos, and every UI (none built here). Library
contracts only — not wired into the room server in this PR, so today
they bind builders and reviewers who run them, plus CI tests.

Review honesty: no second independent reviewer was available in this
run. An adversarial self-review found and fixed three holes before the
PR (numeric/hex host SSRF bypass, a cheap verb smuggling a delete past
confirm, Windows reserved device names), each with a regression test.
That is self-review, not independent review, and is labelled as such.
