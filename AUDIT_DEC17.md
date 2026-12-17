# Dec 17 audit — 49 missed items, all accounted for

Audit found 49 missed items across the studies (21 Skydive/FCU and
kin, 18 Aya/OpenJarvis/FreeLLMAPI/WeaveMind/Qwen, 10 Explore and kin)
plus registry drift. Regrouped here by what is safe to build now:
**20 built** (deterministic core, `kevoroom/safecore.py` +
`desk.py` sharing verbs, `tests/test_safecore.py`), **29 queued
gated** in `seed/registry.json`. Nothing below is silently dropped.
Built means core + tests green; every live/device surface stays
UNVERIFIED until the user's device says otherwise.

## Built now (20)

1. Sharing/access approval verbs EN/ES/FR — phrases ("anyone with
   the link", "dar acceso", "rendre public"), so "show who has
   access" stays a read. Wired into `desk.classify_step`.
2. Sign-in/CAPTCHA/2FA pause state — never types credentials, never
   solves; resumes only on the user's word plus a clear screen.
3. Screenshot masking contract — password/secret fields and filled
   form values masked, labels stay; an unlocatable secret blocks
   the screenshot.
4. Reversible delete — trash + undo by default; permanent needs the
   exact name typed, a spoken yes is not enough.
5. Cart confirmation — item/quantity/price/seller all required, no
   guessed prices; the basket is terminal, no checkout offered.
6. Read-only spoken source/title — no confirmation, source named
   first; a mutating action cannot ride this path.
7. Form task-state read-back — filled/missing/submitted, secret
   values never read out.
8. Action speed Deliberate/Balanced/Fast — Fast never skips a gate;
   approval-class actions drop to deliberate.
9. Budget 50% pause — stops and asks at half the cap (swarm only
   alerted), 100% hard.
10. Dialog park — unexpected dialog presses nothing, keeps the
    exact wording, offers the user the choices.
11. Privacy handoff notice — tier moves named with the data classes;
    private to tier B refused outright.
12. Consent default No — Enter, silence, a timer, "ok" are all No;
    only an explicit yes (EN/ES/FR) consents.
13. Read-only connector scope template — read scopes named one by
    one; widening is a fresh decision.
14. Provider honesty badge — mock labelled mock, live needs a dated
    check, stale says stale.
15. Retention defaults — screenshots 7d, transcripts 30d, logs 90d,
    the user's own notes/registry until they delete, credentials
    never stored.
16. Rate ledger + reset forecast + honest capacity + catalog
    staleness — locally observed only, within-tier failover only,
    unknown capacity is UNVERIFIED, never a made-up number.
17. Supply-chain checklist — SUPPLY_CHAIN.md.
18. Launched-app identity check — real executable/bundle id and hash
    when known, never the window title; wrong or unknown app, no act.
19. Typed ports — foldmap landed (#85) while this was in CI, so
    `check_typed_ports` is built, not queued: undeclared ports, type
    mismatches and secret ports refused before any rehearsal.
20. License ledger shape — SPDX id, source, obligations; bundled
    without a notice, or unknown/proprietary, refused at write time.

## Queued gated (29)

Each needs a device, an account, a renderer, another app's slice, or
the user's interview — none is core-safe tonight. Registry entries
group them by lane; gates live there.

1. Skydive own cursor (visible agent cursor, never the user's)
2. Inline preview before acting
3. OS keychain storage
4. Print-config / stdout hygiene pass
5. Worker isolation
6. FCU origin fixtures
7. Aya teleprompter
8. Aya shelf
9. Aya .ics calendar files
10. Aya fullscreen glance
11. Aya reorder pages
12. Aya capture banner
13. Aya pomodoro
14. Aya currency + world clock
15. Deep research with citations + RSS intake
16. Bandit routing, within tier only
17. KV-cache context verification
18. Resume/fork sessions
19. Study checkpoints
20. Devil's advocate pass
21. Reel render (studio core #68 built; rendering is the slice)
22. AnFSpanish speak-to-type
23. AnFBooks voice search + notes
24. Open Library monthly/yearly shelves (#141 trending built)
25. Guard ops + corrections inbox
26. Learned allowlists: Context7 / REA / treg (intake, verify first)
27. Bookkeeping: partial-transcript recovery
28. Bookkeeping: long-pause replay
29. Bookkeeping: auth redaction in traces

## Registry drift fixed

Absent despite being merged, now registered built (verified via the
GitHub API Dec 17): guard pilot KevoRoom #67, reel studio #68,
voice guide #64, five-repos harvest #65, Open Library trending
AnFBooks #141, graded novel AnFSpanish #77, personal book import
#78/#79. The always-fix-red-checks standing rule is now a rule.
Stale stories remainder corrected: per-story offline shipped #75,
so the remainder is recommendations + own-words games only.
