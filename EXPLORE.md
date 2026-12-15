# Explore — private team gallery of mini-apps/templates

Claude Explore study (Dec 15, 2026), verified against Anthropic's
Help Center article "Use Explore to find and make your own artifacts"
(support.claude.com, updated Dec 15, 2026). Paid-community ad
segments in the source video ignored.

## Lessons adopted (original implementation, no copied code/UI)

- **Gallery tabs**: Everyone / Your org → KevoRoom keeps only the
  private team tab. No public collection, no public links leaving
  the room (apps stay private/sideloaded).
- **Featured first + labels**: featured items lead; labels filter to
  similar items.
- **Make your own / remix by prompt**: private copy of the files,
  original untouched, "Based on" attribution to the original author,
  remix prompt recorded for the builder lane.
- **Share scopes**: private → invited → team → link. Items start
  private; nothing is shared until the owner shares it.
- **Show on Explore owner toggle**: only the owner decides gallery
  visibility; owner/admin featuring never overrides the toggle off.
  Invited/private items never appear in the gallery.
- **Copy rules**: files yes; saved data only from team-scope
  originals (link/invited copies start empty); comments and uploads
  never copy; doc-kind items cannot be copied by others.
- **Safety check before share/remix**: names who made it, what it
  asks for (declared inputs/permissions), where info goes (declared
  destinations), and scans files + saved data for secrets/PII
  (findings named by kind, never echoed). A failed scan blocks
  sharing wider than private — no tap-past.

## Built

`kevoroom/explore.py` thin core + `tests/test_explore.py` (8 tests):
gallery ordering/labels, owner-only share/toggle, featured rules,
secret/PII share block, remix copy rules + attribution + prompt.

## Queued remainder

- Wire gallery into KevoRoom UI/API + AnF mini-app launcher slice;
  screenshot proof (desktop + mobile) before Done.
- Remix prompt hand-off to builder lane (gated task creation).
- Hearts/trending only if the team gallery grows enough to need them.

UNVERIFIED: UI wiring, live team use, real-device judgement.
