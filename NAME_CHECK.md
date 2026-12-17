# Name check + checklist gate — Dec 17, 2026

Shared core: `kevoroom/name_gate.py`. One record per name, dated sourced
checks, scope escalation by surface. **Not legal advice, not clearance.**
The gate can refuse, warn, or note an attorney record is present; it
cannot declare a name clear. Nothing was purchased, reserved, signed up
for, or created, and no such automation exists in the code.

Context: private/sideloaded apps, never public stores, no spending.
That context is exactly why the current names are recorded, not renamed
in a panic — and why any public surface changes the question.

## Prompt Pyramid

- Outcome: a name can never drift from private to public to commercial
  on the strength of a 404 or an empty search; every step up needs the
  evidence that step actually requires.
- Check: `tests/test_name_gate.py` — "clear"/"available" refused as
  statuses and as unconfirmed claims, surface beats intention, stale
  (>90 days) and missing checks refuse public, UNVERIFIED/blocked never
  pass commercial, all six current names refused for store/merch/paid/
  launch today, evasion misspellings and squatting refused.
- Research: three public lanes run Dec 17, 2026 (below). Repo neighbours
  reused in shape: `monetization_gate.py` (parked until the user
  decides), `design_gate.py`, `privacy_defense.py` (unknown never passes).
- Interview: clear from record — private/sideloaded, never public
  stores, no spending, monetization parked until a business plan and a
  platform of our own. One open question is flagged, not assumed:
  whether `anfbooks.com` is the user's.
- Examples: Kevo private = recorded with the lock-brand collision named;
  KevoRoom public repo = warning the user must explicitly acknowledge;
  AnFSpanish (cleanest) in a store = still refused without counsel.

## What was actually checked (Dec 17, 2026)

- Domains: public registry RDAP (Verisign `.com`, Google `.app`/`.dev`).
  `.io`/`.org` RDAP returned 403 blocked — **UNVERIFIED**, not retried
  around the block. `anf.*` deliberately not queried (3-letter).
- GitHub: `gh api users/<handle>` for 7 handles. Social: public web
  search only — every exact social handle is **UNVERIFIED**.
- Stores: Apple US iTunes Search API (top-25, fuzzy, US storefront
  only); Google Play via web search index only (snippets days to ~360
  days old, region/ranking dependent).
- Trademarks: Justia/USPTO mirrors, TTABVUE primary records, primary
  web. **USPTO Trademark Search/TSDR not run** (interactive JS, no live
  browser in that lane); **WIPO Global Brand Database not run**
  (interactive, and WIPO's terms specifically disallow automatic
  querying). Mirrors may lag years. No state, EU/UK, phonetic or logo
  search. International status for all names: UNVERIFIED.

Reading the evidence honestly: a 404 is "no record found" — not
claimable, purchasable, unreserved or unpremium. None found is not
clear. Dormancy is not availability. Discontinuation is not abandonment.

## The six names

| Name | Found | Private | If ever public/commercial |
|---|---|---|---|
| Kevo | Exact app in **both** stores (UniKey/Kwikset Touch-to-Open lock, since 2013). Spectrum Brands **KEVO Reg 4604831**, class 9 mobile app software, + 4604832, KEVO CONVERT; owner policed a similar class 9 mark in 2021. Lock discontinued, app support ended Nov 14, 2025 — **not abandonment**; renewal/UniKey continuation UNVERIFIED. `kevo.com/.app/.dev` taken, GitHub `kevo` taken, `kevo.in` AI builder (India, secondary) | Low practical | **Highest risk.** No public launch without counsel; rename is likely the cheap path |
| KevoRoom | No exact store/trademark/handle hits. `kevoroom.app/.dev` no RDAP record, `.com` **UNVERIFIED** (connection closed), GitHub 404. Contains KEVO whole; "Room" is arguably descriptive and home/room/access sits close to a lock brand | Low practical | **High-medium.** Clearance essential |
| AnF | **ANF Atlanta News First** / ANF First Alert Weather apps; Abercrombie & Fitch, **NYSE: ANF**, opposed an ANF filing in 2024 (TTAB 91289182). Crowded initials; class 9 ANF Reg 3302460 dead 2018; no standalone Abercrombie ANF registration confirmed (UNVERIFIED, not proof). GitHub `anf` taken. Case styling dies in speech: AnF is ANF | Low practical | **Medium.** Avoid apparel/merch/retail cues and A&F styling entirely |
| AnFBooks | None exact in stores/trademark (weak near: Anybooks), GitHub 404, `.app/.dev` no record. **But `anfbooks.com` was registered Nov 23, 2026 at Spaceship, Inc., registrant unknown** — flagged question for the user; RDAP says nothing about intent | Low practical | **Medium-low.** Books is descriptive; root ANF remains |
| AnFSpanish | Cleanest of the set: none found in stores/trademark/web, `.com/.app/.dev` no RDAP record, GitHub 404 | Low practical | **Medium-low.** Spanish is descriptive; root ANF remains; clearance still needed |
| Always&Forever | Crowded phrase: Hallmark film (2009), Netflix/Jenny Han, Heatwave/Luther Vandross song, novels, fragrance, candles. No class 9 software/41/42 mark found in this limited search (variants not exhaustive). `alwaysnforever.com` taken 2004, `alwaysandforever.com` 1997, `alwaysandforever.app` 2025; `alwaysnforever.app/.dev` no record. GitHub `alwaysnforever` 404, `alwaysandforever` org taken | Low practical | **Low-medium conflict, weak to own.** Easier to use than to protect; avoid romance-media/fragrance/wedding branding |

Low practical risk is not zero: trademark trouble mainly comes from use
in commerce that confuses buyers, but public repos, release pages, a
donation page or shared installers can start to look like public
distribution/branding even when free. That is the gate's middle level.

## The gate

1. **Record schema** — name, scope (`private`/`public`/`commercial`),
   checks each with category, source, ISO date, note, and a status from
   `exact / near / none_found / unverified / blocked`. `clear` and
   `available` are refused as statuses. A structured claim
   (`available`, `purchasable`, `claimable`, `trademark_clear`, …) needs
   a primary confirmation of the right kind: registrar checkout, the
   user's own creation attempt, or an attorney opinion respectively. A
   web search confirms none of them.
2. **Checklist before anything public** — `domains_rdap`, `app_stores`,
   `trademark_us`, `trademark_international`, `github_handles`,
   `social_handles`, `common_law_web`, `pronunciation_speech`, plus
   computed warnings: descriptive tails (Books/Spanish/Room add little),
   contained marks (KevoRoom ⊃ KEVO, AnF* ⊃ ANF), initialism speech
   confusion (AnF = ANF), `&` variants, digits.
3. **Scope escalation by surface, not intention.** Calling a store
   listing "private" does not make it private.
   - Private sideload/internal: recorded, with every collision, unknown
     and stale check named.
   - Public repo/release/donation page/website: full fresh checklist,
     and exact collisions or unknowns need the user's explicit
     acknowledgement (`is True`; a truthy string is not consent).
     Verdict: `public_branding_warning`, never clearance.
   - Store/merch/paid/ads/public launch: refused until a fresh attorney
     record covers the surface and shows the exact collisions reviewed,
     unknowns are actually resolved, and the user has decided the
     spending. Verdict even then: `attorney_record_present`.
4. **Staleness** — 90 days. Domains and handles can be taken tomorrow,
   listings and statuses move, and re-running a public check is free, so
   a quarter is already generous. Stale or missing refuses public and
   commercial; private records it with the staleness named. Adding a
   fresh "none found" beside an exact collision masks nothing: exact
   and unknown checks are read from the whole record.
5. **Refusals in code** — squatting, impersonation, trademark-evading
   misspellings (`Keevo`, `Kev0`, `Kevoo`, `Kavo` all refused;
   edit-distance + leet + doubled letters), purchase/signup/reservation/
   auto-org-creation/trademark-filing automation, and the ® symbol
   (nothing here is registered to the user; ™ is itself a legal claim —
   counsel's call).

## Free moves (informational, the user's call)

- GitHub `alwaysnforever` returned 404 — the org candidate matching the
  existing spelling, free to test, not guaranteed claimable, **no
  auto-create**. `anfbooks`/`anfspanish`/`kevoroom` also 404; one house
  org beats grabbing names.
- Domains with no RDAP record cost money, so they stay informational
  under no-spending; a 404 gives no hold and confirms no price.
- Ask the user whether `anfbooks.com` (Nov 23, 2026, Spaceship) is
  theirs.
- The free Vercel subdomain and GitHub repos remain the actual addresses.
- If protection ever matters, a coined searchable name beats initials
  and common phrases — a decision for the business-plan day, with
  counsel, not now.

## UNVERIFIED

USPTO interactive search and TSDR live status/renewals/assignments
(especially KEVO 4604831/4604832 and the ASSA ABLOY/UniKey chain),
WIPO/international everything, state registers, phonetic/logo search,
`.io`/`.org`, `kevoroom.com`, `anf.*`, every exact social handle, Play
beyond the search index, Apple beyond US top-25, the `anfbooks.com`
registrant, and whether any 404 name is actually claimable or
purchasable. Device/UI: this is a shared-core gate, not wired into a
screen yet.

Allocation: shared core once, in KevoRoom. Per-app slices are just each
app consulting its record before a public surface ships — no app copies
the gate. Review: see the PR; a second independent reviewer is owed if
none was available.
