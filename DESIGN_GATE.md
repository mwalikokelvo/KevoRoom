# Design gate — UI/UX study, Dec 17, 2026

Source studied: a public UI/UX designer's Instagram (@uidesignmahsa,
~19K followers), 32 posts Nov 3–Dec 15, 2026 via public search
summaries (no linked account; captions/audio not directly readable —
UNVERIFIED beyond summaries), plus 2 more from web search (a
before/after habits post; a lantern-cursor parallax piece). 34 items.
Principles paraphrased only; no design, art or text copied. Concepts
are unsolicited mockups, not shipped products — claims vs hype noted.

## Prompt Pyramid
Outcome: no app UI ships pretty-but-unusable or unseen again.
Check: `kevoroom/design_gate.py` tests green; screenshot proof rule.
Research: 34 items below + UI.md (our Dec 13 root cause agrees).
Interview: taste questions already open in UI.md; no stall.
Examples: our own common-table identity; calm real apps, not mockups.

## Recurring principles (consistent across posts)
1. Problem before pixels: ask why/what problem before opening a tool;
   present problem → user → solution → result. Pretty ≠ good.
2. One clear hierarchy: remove, make main action stand out, user knows
   next step without thinking. Everything shouting = confusing.
3. Consolidate scattered facts into one card/row; fold long text into
   expandable sections; pin the primary action (thumb reach, running
   total) on long pages; confirm context/compatibility at top.
4. Flow layout + reusable components, never hand-placement; name
   layers; ≤2 fonts; tokens/component library built once.
5. States are design: empty guides with a CTA, error explains in one
   sentence, success can celebrate briefly.
6. Real apps over inspiration boards; study by using; test with users;
   "I don't know yet, let's test" beats pretending.
7. Ship/show early: unseen drafts don't improve; feedback in weeks.
   Rest is process; more hours ≠ better; taste ahead of skill is normal.
8. Motion with intent: brief staggered ease-out, primary action last;
   parallax layers at different speeds — always reduced-motion safe.
9. Honest trade-offs (her own comments): full-screen heroes cut
   information density; clean mockups break in German/long strings;
   glass/floating bars can hurt accessibility, older phones, platform
   language; separating promotions ignores business constraints. We
   take the lesson, not the mockup: density, localisation, contrast
   and performance are gate items, not afterthoughts.

## Every item → lesson → allocation
| # | Item | Lesson (paraphrased) | Where |
|---|---|---|---|
|1|Auto Layout vs manual|Resize/long text must self-adjust; components+flow|gate code: flex/grid, absolutes justified|
|2|Started with nothing|Free tools, study real apps, daily practice, then original|process; no-spending fits us|
|3|A real designer day|Feedback loops, dev collaboration, re-question yesterday|KevoRoom review lanes (exists)|
|4|IKEA concept|Name+price first, hero interactive, one swipe row, selectors not prose, delivery cards, named accessories+quick add, expandable description, floating CTA, compatibility+filters+running total|Books book page, Spanish lesson page: queued|
|5|Pinterest canvas|Explore beyond one column; press-hold detail; zoom = cluster↔detail|AnF media/KevoRoom graph: queued gated (perf/a11y)|
|6|AI redesign (Stitch)|AI draft from screenshots+spec, human refines in real tool|process only; no third-party screenshots shipped|
|7|Free UI kits|Design systems exist (Material 3 etc.); don't reinvent|tokens, not copied kits; original identity|
|8|12-hour days|More work ≠ better; simple, clear for developers, break|process/rest; clear handoffs|
|9|Etsy concept|Photo chips, price on image, counter+similar, grouped facts box, pinned buy, score+one real review first|Books covers/Spanish: queued|
|10|"Confusing" feedback|Hierarchy, remove, main action obvious|gate: 1 primary|
|11|Presenting design|Problem/user/solution/result order|gate brief fields|
|12|Figma Motion tutorial|Staggered 0.25s ease-out, hero first, CTA last|gate motion limits|
|13|Facebook concept|Consolidate identity, badges not blocks, real avatars, pinned tabs, one composer, breathing room; comment: German won't fit|KevoRoom profile/table; gate long-text|
|14|Calculator style shuffle|Same function, many skins; play within structure|AnF themes queued (original skins only, no OS copies)|
|15|Plugins (tokens/icons/code)|Automate tokens, open icons, design→code|gate tokens; icon licence check queued|
|16|"Just make it pretty"|Worst advice; problem question first or it's decorating|gate core|
|17|Notes to junior self|Why first, first idea rarely best, name layers, rest, taste>skill|gate: alternatives, names|
|18|Fear of showing|Post it; feedback beats drafts|ship_check + screenshots|
|19|Netflix concept|Thumb-zone actions, swipe for depth; critique: density/accessibility/old phones|Books player queued with density guard|
|20|DoorDash concept|One toggle, persistent status bar, dedupe banners, fewer filters, score first, ranked list, short descriptions|all: dedupe/status patterns queued|
|21|Better without designing|Empty states guide, one-sentence errors, small delights, discovery layout|gate states|
|22|Five tools|Flow arrows, real-app refs, clearer error copy, personal component library, briefs in one place|KevoRoom briefs/registry (exists+gate)|
|23|Gmail concept|Separate noise with count, time groups, sender context icons, thumbnails/date badges; critique: load, older users|KevoRoom inbox/AnF mail queued|
|24|Zara concept|Consistent grid rhythm, price/tag on card, stock status no dead ends, expandable text, photo is product|Books grid queued|
|25|Strava concept|Live context pill, one big metrics row, connected gear, thumb controls|AnF now-playing/status queued|
|26|Seniors say I don't know|Test with users; trust via honesty|gate unknown+test plan|
|27|Calendar concept|Coming-up first, chips not dropdowns, colour meaning, controls near thumb, big type form|AnF calendar/briefing queued|
|28|Open icon libraries|One consistent licensed set|queued licence audit, one set/app|
|29|Real mobile refs|Searchable real flows over pretty boards|study method|
|30|Starter pack meme|Humour/community; no product lesson|rejected: content marketing|
|31|Kids brick app|Audience-fit: colour, build-your-own, snap metaphors|rejected brands; lesson: design for actual user|
|32|Swipe food app|Time-aware header, one photo+3 tags, stacked cards signal more, list fallback always|Spanish cards/Books pick queued; list fallback required|
|33|Before/after habits (web)|40 fonts→2, pretty→goal, boards→user interviews, perfect→shipped|gate fonts/ship|
|34|Lantern cursor (web)|Parallax layers, different speeds, light follows intent|AnF/KevoRoom ambient queued, reduced-motion+perf gate|

Missed count: 0 of 34 items unallocated (2 rejected with reasons:
#30 meme, #31 brand mashup; lesson kept). Limits: summaries only,
no captions/audio/comments in full, older posts beyond Nov 2026 not
covered — missed-count is for the 34 obtained, not her whole feed.

## Built now (shared core, KevoRoom)
`design_gate.py`: brief gate (problem/user/goal/why/result, ≥2
alternatives, 1 primary, ≤2 fonts, spacing/type scales, flow layout,
semantic names, empty/loading/error/success/focus/disabled, WCAG AA contrast, 44px
targets, long-text tested, motion ≤600ms/stagger ≤300ms/reduced-
motion, desktop+mobile screenshots, unknowns need test plans),
`scan_css` audit of real CSS, `ship_check` that still returns visual
UNVERIFIED until the user's real-device judgement.

## Queued gated (not forced into risky UI rewrites)
- AnF: coming-up briefing, thumb controls/status pill, original
  themes, ambient parallax (8GB RAM perf + reduced-motion proof).
- AnFBooks: book page consolidation (cover/title/progress first,
  pinned play, expandable description), grid rhythm, swipe pick with
  list fallback — needs device screenshots; voice verdict first.
- AnFSpanish: lesson page hierarchy, cards with list fallback,
  long-Spanish-string test — after current round, screenshot proof.
- KevoRoom: inbox noise separation/time groups, canvas explore,
  icon licence audit, design-gate wiring (server tool / PR check) and
  token cleanup so our own CSS passes the gate below. Each: Prompt Pyramid gate + before/after
  desktop/mobile screenshots + user taste verdict. No release here.

Registry (repo seed `seed/registry.json`, not the workspace copy):
157 -> 159. Built: the design gate core. Queued gated: the per-app
slices above plus wiring the gate into the room server / PR checks —
today it is a library, so it only stops work whose builder or
reviewer actually runs it; "no UI ships unseen" is not yet enforced
by the machine, and this doc does not claim otherwise.

Own-CSS audit, corrected in independent review (Dec 17, KevoRoom
static): the first pass said "structure passes" because the scanner
could not see var() fonts, `font:` shorthand, or rem spacing — a
vacuous pass, exactly the failure this gate exists to catch. Real
numbers: 3 font families (Georgia via --serif, system-ui, ui-monospace
for lane dots) over the 2 ceiling; 22 off-scale spacing values in
margin/padding/gap once rem is counted at 16px (0.8-20px equivalents,
e.g. .8rem/.65rem/.45rem; 176/240 sit on the 16px rhythm); 7 em/calc
spacing declarations unaudited; 33 flow layouts vs 2 absolutes
(unjustified in any brief yet); no live transition/animation,
reduced-motion and focus present. So our own CSS FAILS the gate today.
Token cleanup is part of the queued KevoRoom slice, with before/after
screenshots — not a silent rewrite here, and the mono utility font is
a taste call for the user, not an exception smuggled into the code.
Look still UNVERIFIED on a real device.
