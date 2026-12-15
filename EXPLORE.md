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
  returned are counts only; self/repeat signals and self/repeat
  remixes do not inflate ranking (dedup keys hashed, never returned).
- **Fork vs live-shared**: remix is a fork (private copy, original
  untouched); `data_mode=live` instead shares saved data by
  reference, named explicitly so nobody mistakes it for a copy.
  Downgrading the source out of team scope (or admin moderation)
  severs live forks to a frozen snapshot; a caller-held reference
  to live data is copied at creation, never aliased.
- **Prompt-as-spec**: the creating/remix prompt is stored with the
  artifact (`spec_prompt`), starter prompts travel with copies, and
  remix returns a template-onboarding checklist (review safety,
  remove copied data you don't need, share only after scan passes).
- **Share scopes**: private → invited → team → link (>=16-char token,
  stored hashed, never reused across items). Owner-only share and
  Show-on-Explore toggle; only team-scope items can be shown,
  featured or listed (link/invited items are never broadcast to the
  gallery); featuring (owner/admin) never overrides toggle-off, and
  any move out of team scope clears shown/featured — no resurrection
  on re-share. Admins moderate but cannot open/inspect/remix a
  private/invited/link item. Invited identities are team members
  only and are never echoed in broadcast dicts. Authorship, lineage
  and version cannot be forged at add time (author must be a member;
  lineage/base-version are set only by remix). A remix from a
  non-team scope is restricted and can never be re-shared to
  team/link, so a narrow audience cannot be widened by copying.
- **Data-class copy rules**: files yes; saved data only from
  team-scope originals with data_class public/team — private/secret
  data never copies, link/invited copies start empty; comments,
  uploads and doc-kind never copy.
- **Safety check before share/remix**: who made it, declared
  asks/destinations (labelled declared-unverified — not cross-checked
  against file contents), secret/PII scan over every broadcast field
  (file names, labels, asks, destinations, author, invited, lineage,
  prompts, comments, uploads). Findings by kind only, never echoed
  (a failing check returns no declared fields); failure blocks share
  and remix. Scan normalizes unicode/zero-width tricks and covers
  spaced phones/emails, card numbers (Luhn) and SSNs. Gallery and
  featuring re-scan, so post-share mutation cannot keep a failing
  item listed; remix scans exactly the fields it copies. Regex
  scanning is not proof of cleanliness (encoded/split secrets can
  pass).
- **Versioning/divergence**: owner bumps version; forks record base
  version and report `behind_source` when the original moves ahead
  (only while the source is still openable by the caller).
- **Moderation/featured curation**: report (openable items only, one
  per reporter, reason scanned), 3 distinct reports auto-hide,
  admin remove-from-gallery sticks until an admin clears it (owner
  cannot re-show; moderated items cannot be remixed by others),
  audit trail for share/show/feature/report/remove/remix/version.
- **Remix lineage graph**: full ancestor chain preserved across
  remix-of-remix (attribution cannot be forged via returned dicts);
  lineage/divergence require an actor who can open the item and
  private children are not listed. Unknown and inaccessible items
  return the same denial (no existence oracle).

Wiring contract: the API/UI layer must bind actor/viewer to
authenticated identities and supply the real team members set; this
core enforces rules given those. Author binding happens there.

## Built

`kevoroom/explore.py` + `tests/test_explore.py` (20 tests).

## Gated remainder

- Wire gallery into KevoRoom UI/API + AnF mini-app launcher;
  desktop+mobile screenshot proof before Done.
- Remix prompt hand-off to builder lane (gated task creation).
- Persist gallery/audit in room DB; link-token expiry/rotation.
- Template onboarding UI (starter prompt chips, checklist state).

UNVERIFIED: UI wiring, live team use, real-device judgement.
