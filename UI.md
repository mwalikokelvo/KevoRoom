# UI quality — why our builds looked bad, and the gate

Kelvin, Dec 13, 2026: "The UI is very much not nice. I wonder what
might be the problem with getting a good UI whenever we build."

## Root cause (honest)

1. Function-first, screen-last. Features landed as new sections/forms
   appended to one endless page; nobody owned the whole screen.
2. No design system. Each round invented sizes, glow, spacing; type
   too big, everything shouting, nothing calm.
3. Feature cramming. ~20 panels expanded at once (routines, gate
   forms, catalogue, moderation…) — a control panel, not a product.
   Ryu/GitKraken show one work state a few calm ways, rest on demand.
4. No visual QA. Tests passed, CI green, "Done" — without anyone
   looking at a screenshot. Kelvin was the first visual reviewer.

## UI quality gate (forever)

No UI work is Done without screenshot proof: desktop + mobile,
before/after, judged against a real example (Ryu/GitKraken class).
Checklist: one primary thing per screen; type/spacing hierarchy from
tokens; decluttered front door; consistent components; empty/loading
states; accessibility (focus, contrast, larger text) and
prefers-reduced-motion. Interview Kelvin on taste when unclear —
write the questions, do not stall obvious polish.

## Dec 13 overhaul

Outcome: polished, calm cosmic product. Pass/fail: screenshots.
- Design tokens (spacing/type/radius/surface), smaller calmer type.
- App shell: Overview / Work / Partners / Code & Gate / More — one
  group at a time; front door = hero + views + activity + needs.
- Compact hero/orbit, quieter stars/glow, consistent buttons/inputs.
- Same DOM/API/features; nothing removed, only organised.
Interview questions for Kelvin (taste, when he next looks):
calmer or more cosmic? Overview first screen right? Mobile nav ok?

## Original identity (Kelvin, Dec 13: "Be original please")
Outcome: unmistakably ours, not a Ryu/GitKraken lookalike. Research:
Kelvin's own Always&Forever brand (Ko-fi: gold fleur-de-lis on deep
green). Direction: the common table — cream parchment, deep green,
gold, serif display, arched doorway crest, partners as named seats
at one table. Removed: stars, orb, orbit rings, planets/moons,
"Mission Control". Interfaces renamed Table / Steward; stored
"planets" preference migrates to Table. Same features/API.
Pass/fail: desktop + mobile screenshots; originality check (no
cosmic/orb/planet language or shapes); accessibility (contrast,
focus, larger text, reduced motion) unchanged.
Interview questions for Kelvin: table/arch feel right? Cream light
theme vs deep green everywhere? Fleur size in hero?
