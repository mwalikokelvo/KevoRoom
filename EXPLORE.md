# Explore — private team gallery of mini-apps/templates

Claude Explore study (Dec 15, 2026), verified against Anthropic's
Help Center article "Use Explore to find and make your own artifacts"
(support.claude.com, updated Dec 15, 2026). Paid-community ad
segments in the source video ignored. Original implementation.

## Lessons adopted

- **Gallery**: Everyone / Your-org tabs → KevoRoom keeps only the
  private team tab. No public collection or public links.
- **Discovery ranking**: featured first, then aggregate signals
  (remixes, hearts, views), labels filter similar items. Analytics
  are counts only — who viewed is never stored.
- **Fork vs live-shared**: remix is a fork (private copy, original
  untouched); `data_mode=live` instead shares saved data by
  reference, named explicitly so nobody mistakes it for a copy.
- **Prompt-as-spec**: the creating/remix prompt is stored with the
  artifact (`spec_prompt`), starter prompts travel with copies, and
  remix returns a template-onboarding checklist (review safety,
  remove copied data you don't need, share only after scan passes).
- **Share scopes**: private → invited → team → link (token required).
  Owner-only share and Show-on-Explore toggle; featuring
  (owner/admin) never overrides toggle-off, and downgrading scope
  clears shown/featured — no resurrection on re-share.
- **Data-class copy rules**: files yes; saved data only from
  team-scope originals with data_class public/team — private/secret
  data never copies, link/invited copies start empty; comments,
  uploads and doc-kind never copy.
- **Safety check before share/remix**: who made it, declared
  asks/destinations (labelled declared-unverified — not cross-checked
  against file contents), secret/PII scan over every broadcast field
  (file names, labels, asks, destinations, author, invited, lineage,
  prompts, comments, uploads). Findings by kind only, never echoed;
  failure blocks share and remix. Regex scanning is not proof of
  cleanliness (encoded/split secrets can pass).
- **Versioning/divergence**: owner bumps version; forks record base
  version and report `behind_source` when the original moves ahead.
- **Moderation/featured curation**: report, admin remove-from-gallery,
  audit trail for share/feature/report/remove.
- **Remix lineage graph**: full ancestor chain preserved across
  remix-of-remix (attribution cannot be forged via returned dicts),
  children listed per item.

Wiring contract: the API/UI layer must bind actor/viewer to
authenticated identities and supply the real team members set; this
core enforces rules given those. Author binding happens there.

## Built

`kevoroom/explore.py` + `tests/test_explore.py` (10 tests).

## Gated remainder

- Wire gallery into KevoRoom UI/API + AnF mini-app launcher;
  desktop+mobile screenshot proof before Done.
- Remix prompt hand-off to builder lane (gated task creation).
- Persist gallery/audit in room DB; link-token expiry/rotation.
- Template onboarding UI (starter prompt chips, checklist state).

UNVERIFIED: UI wiring, live team use, real-device judgement.
