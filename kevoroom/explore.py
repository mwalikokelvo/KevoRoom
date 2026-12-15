"""Private Explore gallery — mini-apps/templates, remix, share safety.

Claude Explore lessons (Anthropic Help Center, verified Dec 15 2026),
private-team adaptation: no public Everyone tab, no public links
leaving the room. Pure state machine, stdlib only. Wiring layer must
bind ``actor``/``viewer`` to authenticated identities and supply the
real team ``members`` set; this core enforces rules given those.

- Private by default; owner-only share + Show-on-Explore toggle;
  featuring (owner/admin) never overrides toggle-off or a downgrade.
  Only team-scope items can be shown/featured/listed: a link or
  invited item is never broadcast to the whole team gallery.
  Admins moderate (feature/remove/clear) but cannot open, inspect or
  remix another member's private/invited/link item.
- Authorship/lineage/version cannot be forged at ``add`` time: the
  author must be a team member and lineage/base-version are set only
  by ``remix``. Invited identities are team members only and are
  never echoed in broadcast dicts. Link tokens need >=16 chars, are
  stored hashed, and cannot be reused across items.
- Remix = fork: private copy, attribution chain preserved, prompt-as
  -spec stored with the artifact, starter prompts carried. A remix
  taken from a non-team scope (invited/link) is restricted: it can
  never be re-shared to team/link, so a narrow audience cannot be
  widened by copying. Live-shared mode instead shares saved data by
  reference, named as such; downgrading the source out of team scope
  (or admin moderation) severs live forks to a frozen snapshot.
- Copy rules by data class: files yes; saved data only team-scope and
  data_class public/team (private/secret never copy); comments,
  uploads, doc-kind never copy.
- Safety check before share/remix scans every broadcast field (ids,
  names, labels, asks, destinations, author, invited, lineage,
  prompts, comments, uploads) for secrets/PII, findings by kind only,
  and blocks on failure; a failing check echoes no declared fields.
  Declared asks/destinations are labelled declared-unverified (no
  cross-check against file contents). Gallery/feature re-scan, so
  post-share mutation (e.g. live data) cannot keep a failing item
  listed. Remix scans the fields it actually copies.
- Discovery: featured first, then aggregate ranking (remixes, hearts,
  views) — counts only in every returned dict; self/repeat signals
  and self/repeat remixes do not inflate ranking (dedup keys are
  stored only as hashes, never returned).
- Versioning: owner bumps version; forks record base version and get
  a divergence notice when the source moves ahead (only while the
  source is still openable by the caller). Lineage/divergence need
  an actor who can open the item; private children are not listed.
  Moderation: report (openable items only, one per reporter, reason
  scanned), 3 distinct reports auto-hide, admin remove-from-gallery
  sticks until an admin clears it, curation audit trail.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import re
import unicodedata

from .core import SECRET_RE

SCOPES = ("private", "invited", "team", "link")
_KINDS = ("mini_app", "template", "dashboard", "tracker", "doc")
_DATA_CLASSES = ("public", "team", "private", "secret")
_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\Z")
_EMAIL_RE = re.compile(r"[\w.+-]+\s*@\s*[\w-]+\s*\.\s*[\w.]+")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}(?:[\s.-]\d{2,4}){2,4}|\+\d{7,15}"
    r"|0\d{3}[\s.-]\d{3}[\s.-]\d{3,4}"
    r"|(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4})(?!\d)")
_SSN_RE = re.compile(r"(?<!\d)(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}(?!\d)")
_CARD_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad"), None)
_MAX_LIST, _MAX_STR, _MAX_FILES, _MAX_FILE_CHARS = 50, 2000, 100, 200_000


def _str_list(name, value):
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)) \
            or not all(isinstance(v, str) for v in value):
        raise ValueError(f"{name} must be a list of strings")
    if len(value) > _MAX_LIST or any(len(v) > _MAX_STR for v in value):
        raise ValueError(f"{name} too large")
    return list(value)


def _people(name, value):
    if isinstance(value, str) or not isinstance(value, (list, tuple, set, frozenset)) \
            or not all(isinstance(v, str) and v for v in value):
        raise ValueError(f"{name} must be a collection of identity strings")
    return set(value)


def _norm(text):
    return unicodedata.normalize("NFKC", str(text)).translate(_ZERO_WIDTH)


def _luhn(digits):
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total, alt = total + d, not alt
    return total % 10 == 0


def _scan(texts):
    findings = []
    for text in texts:
        text = _norm(text)
        if SECRET_RE.search(text):
            findings.append("secret")
        if _EMAIL_RE.search(text):
            findings.append("email")
        if _PHONE_RE.search(text):
            findings.append("phone")
        if _SSN_RE.search(text):
            findings.append("ssn")
        if any(_luhn(re.sub(r"\D", "", m)) for m in _CARD_RE.findall(text)):
            findings.append("card")
    return sorted(set(findings))


def _hash(value):
    return hashlib.sha256(str(value).encode()).hexdigest()


class ExploreItem:
    def __init__(self, item_id, title, author, kind="mini_app",
                 files=None, saved_data=None, comments=None, uploads=None,
                 labels=None, asks=None, destinations=None, lineage=None,
                 spec_prompt="", starter_prompts=None,
                 data_class="team", data_mode="fork", version=1,
                 base_version=None, restricted=False):
        if not isinstance(item_id, str) or not _ID_RE.match(item_id):
            raise ValueError("item id must be a plain slug")
        if not isinstance(title, str) or not title or len(title) > 200 \
                or not isinstance(author, str) or not author:
            raise ValueError("title/author must be non-empty strings")
        if not isinstance(spec_prompt, str) or len(spec_prompt) > _MAX_STR:
            raise ValueError("spec_prompt must be a string")
        if kind not in _KINDS:
            raise ValueError(f"bad kind: {kind}")
        if data_class not in _DATA_CLASSES:
            raise ValueError(f"bad data_class: {data_class}")
        if data_mode not in ("fork", "live"):
            raise ValueError(f"bad data_mode: {data_mode}")
        if not isinstance(version, int) or isinstance(version, bool) \
                or version < 1 or (base_version is not None and (
                    not isinstance(base_version, int)
                    or isinstance(base_version, bool) or base_version < 1)):
            raise ValueError("version/base_version must be positive ints")
        files = dict(files or {})
        if len(files) > _MAX_FILES or not all(
                isinstance(k, str) and isinstance(v, str)
                for k, v in files.items()) \
                or sum(len(v) for v in files.values()) > _MAX_FILE_CHARS:
            raise ValueError("files must be a small str->str mapping")
        lineage = copy.deepcopy(list(lineage or []))
        if not all(isinstance(e, dict) and isinstance(e.get("id"), str)
                   and isinstance(e.get("author"), str) for e in lineage):
            raise ValueError("lineage entries need id/author strings")
        self.id, self.title, self.author, self.kind = item_id, title, author, kind
        self.files = files
        # Always copy on construction: a caller keeping a reference to
        # live saved_data must not mutate it past the safety scan.
        # Live sharing is created only by remix, between two items.
        self.saved_data = copy.deepcopy(saved_data)
        self.comments = _str_list("comments", comments)
        self.uploads = _str_list("uploads", uploads)
        self.labels = _str_list("labels", labels)
        self.asks = _str_list("asks", asks)
        self.destinations = _str_list("destinations", destinations)
        self.lineage = [{"id": e["id"], "author": e["author"]} for e in lineage]
        self.spec_prompt = spec_prompt
        self.starter_prompts = _str_list("starter_prompts", starter_prompts)
        self.data_class, self.data_mode = data_class, data_mode
        self.version, self.base_version = version, base_version
        self.restricted = bool(restricted)
        self.moderated = False
        self.scope, self.invited, self.link_token_hash = "private", [], ""
        self.show_on_explore = self.featured = False
        self.views = self.hearts = self.remixes = 0  # aggregate only
        self.reports = []
        self._recorded = set()   # hashed (signal, actor) dedup keys
        self._remixed_by = set()  # hashed actor dedup keys

    @property
    def based_on(self):
        return self.lineage[-1] if self.lineage else None

    def to_dict(self):
        # Broadcast-safe: invited identities and report details stay out.
        return copy.deepcopy({
            "id": self.id, "title": self.title, "author": self.author,
            "kind": self.kind, "labels": self.labels, "scope": self.scope,
            "show_on_explore": self.show_on_explore,
            "featured": self.featured, "based_on": self.based_on,
            "lineage": self.lineage, "asks": self.asks,
            "destinations": self.destinations,
            "spec_prompt": self.spec_prompt,
            "starter_prompts": self.starter_prompts,
            "data_class": self.data_class, "data_mode": self.data_mode,
            "version": self.version, "base_version": self.base_version,
            "restricted": self.restricted, "moderated": self.moderated,
            "views": self.views, "hearts": self.hearts,
            "remixes": self.remixes})


class ExploreGallery:
    def __init__(self, admins=(), members=()):
        self._items = {}
        self.admins = _people("admins", admins)
        self.members = _people("members", members)
        self.audit = []

    def add(self, item_id, title, author, **kw):
        if item_id in self._items:
            raise ValueError(f"duplicate item: {item_id}")
        if author not in self.members and author not in self.admins:
            raise ValueError("author must be a team member")
        forged = {"lineage", "base_version", "version", "restricted",
                  "moderated"} & kw.keys()
        if forged:
            raise ValueError(f"not settable at add: {sorted(forged)}")
        item = ExploreItem(item_id, title, author, **kw)
        self._items[item_id] = item
        return item.to_dict()

    def _get(self, item_id):
        return self._items.get(item_id) if isinstance(item_id, str) else None

    def _can_open(self, item, actor, link_token=""):
        # No blanket admin access: admins moderate, they do not read
        # or copy private/invited/link items they were not given.
        return actor == item.author or (
            item.scope == "team" and actor in self.members) or (
            item.scope == "invited" and actor in item.invited) or (
            item.scope == "link" and link_token
            and item.link_token_hash
            and hmac.compare_digest(_hash(link_token), item.link_token_hash))

    def _openable(self, item_id, actor, link_token=""):
        """Uniform denial: unknown and inaccessible look the same."""
        item = self._get(item_id)
        if item is None or not self._can_open(item, actor, link_token):
            raise ValueError("not allowed")
        return item

    def _owned(self, item_id, actor):
        item = self._get(item_id)
        if item is None or actor != item.author:
            raise ValueError("not allowed")
        return item

    def _findings(self, item):
        return _scan([item.id, item.title, item.author, *item.files.keys(),
                      *item.files.values(), str(item.saved_data or ""),
                      *item.labels, *item.asks, *item.destinations,
                      *item.invited, str(item.lineage), item.spec_prompt,
                      *item.starter_prompts, *item.comments, *item.uploads])

    def safety_check(self, item_id, actor, link_token=""):
        item = self._openable(item_id, actor, link_token)
        findings = self._findings(item)
        ok = not findings
        return {"item": item.id, "made_by": item.author if ok else "",
                "asks_declared_unverified": list(item.asks) if ok else [],
                "destinations_declared_unverified":
                    list(item.destinations) if ok else [],
                "data_class": item.data_class, "findings": findings,
                "ok": ok}

    def _sever_live(self, item):
        """Freeze live forks to a snapshot when access is withdrawn."""
        if item.saved_data is None:
            return
        for other in self._items.values():
            if other is not item and other.data_mode == "live" \
                    and other.saved_data is item.saved_data:
                other.saved_data = copy.deepcopy(item.saved_data)
                other.data_mode = "fork"

    def share(self, item_id, actor, scope, invited=(), link_token=""):
        item = self._owned(item_id, actor)
        if actor not in self.members and actor not in self.admins:
            raise ValueError("author is no longer a team member")
        if scope not in SCOPES:
            raise ValueError(f"bad scope: {scope}")
        if item.restricted and scope in ("team", "link"):
            raise ValueError("restricted remix cannot widen its audience")
        invited = list(dict.fromkeys(_str_list("invited", invited)))
        if scope == "invited" and not set(invited) <= (self.members | self.admins):
            raise ValueError("invited must be team members")
        if scope != "private" and self._findings(item):
            raise ValueError("safety check failed; remove secrets/PII first")
        if scope == "link":
            if not isinstance(link_token, str) or len(link_token) < 16:
                raise ValueError("link scope needs a >=16 char link token")
            if any(o is not item and o.link_token_hash == _hash(link_token)
                   for o in self._items.values()):
                raise ValueError("link token already in use")
        if item.scope == "team" and scope != "team":
            self._sever_live(item)
        item.scope = scope
        item.invited = invited if scope == "invited" else []
        item.link_token_hash = _hash(link_token) if scope == "link" else ""
        if scope != "team":  # downgrade/sideways: no resurrection
            item.show_on_explore = item.featured = False
        self.audit.append({"action": "share", "item": item_id,
                           "actor": actor, "scope": scope})
        return item.to_dict()

    def set_show_on_explore(self, item_id, actor, show):
        item = self._owned(item_id, actor)
        if show and item.moderated:
            raise ValueError("moderated: an admin must clear it first")
        if show and item.scope != "team":
            raise ValueError("share with the team before showing")
        if show and self._findings(item):
            raise ValueError("safety check failed; not shown")
        item.show_on_explore = bool(show)
        if not show:
            item.featured = False
        self.audit.append({"action": "show" if show else "unshow",
                           "item": item_id, "actor": actor})
        return item.to_dict()

    def set_featured(self, item_id, actor, featured):
        item = self._get(item_id)
        if item is None or (actor != item.author and actor not in self.admins):
            raise ValueError("not allowed")
        if featured and (item.moderated or not item.show_on_explore
                         or item.scope != "team"):
            raise ValueError("cannot feature: not shown on Explore")
        if featured and self._findings(item):
            raise ValueError("safety check failed; not featured")
        item.featured = bool(featured)
        self.audit.append({"action": "feature" if featured else "unfeature",
                           "item": item_id, "actor": actor})
        return item.to_dict()

    def gallery(self, viewer, label=None):
        if viewer not in self.members and viewer not in self.admins:
            raise ValueError("gallery is team-only")
        if label is not None and not isinstance(label, str):
            raise ValueError("label must be a string")
        visible = [i for i in self._items.values()
                   if i.show_on_explore and i.scope == "team"
                   and not i.moderated and not self._findings(i)]
        if label:
            visible = [i for i in visible if label in i.labels]
        # Ranking signals: featured, remixes, hearts, views (aggregate).
        visible.sort(key=lambda i: (not i.featured, -i.remixes,
                                    -i.hearts, -i.views, i.title.lower()))
        return [i.to_dict() for i in visible]

    def record(self, item_id, actor, signal):
        """Aggregate usage only; who viewed is never returned."""
        if signal not in ("view", "heart"):
            raise ValueError(f"bad signal: {signal}")
        item = self._openable(item_id, actor)
        if actor == item.author or not item.show_on_explore \
                or item.scope != "team" or item.moderated:
            raise ValueError("not allowed")
        key = _hash(f"{signal}:{actor}")
        if key not in item._recorded:
            item._recorded.add(key)
            setattr(item, signal + "s", getattr(item, signal + "s") + 1)
        return item.to_dict()

    def bump_version(self, item_id, actor):
        item = self._owned(item_id, actor)
        if item.scope != "private" and self._findings(item):
            raise ValueError("safety check failed; not versioned")
        item.version += 1
        self.audit.append({"action": "bump_version", "item": item_id,
                           "actor": actor})
        return item.to_dict()

    def divergence(self, item_id, actor, link_token=""):
        item = self._openable(item_id, actor, link_token)
        src = self._items.get(item.based_on["id"]) if item.based_on else None
        # A source withdrawn from the caller leaks no version activity.
        visible = src is not None and self._can_open(src, actor, link_token)
        behind = bool(visible and item.base_version is not None
                      and src.version > item.base_version)
        return {"item": item_id, "behind_source": behind,
                "base_version": item.base_version,
                "source_version": src.version if visible else None}

    def lineage_graph(self, item_id, actor, link_token=""):
        item = self._openable(item_id, actor, link_token)
        children = [i.id for i in self._items.values()
                    if i.based_on and i.based_on["id"] == item_id
                    and self._can_open(i, actor, link_token)]
        return {"item": item_id, "ancestors": copy.deepcopy(item.lineage),
                "children": children}

    def report(self, item_id, actor, reason):
        item = self._openable(item_id, actor)
        if not isinstance(reason, str) or _scan([reason]):
            raise ValueError("report reason contains secret/PII")
        if any(r["by"] == actor for r in item.reports):
            raise ValueError("already reported")
        item.reports.append({"by": actor, "reason": reason[:200]})
        self.audit.append({"action": "report", "item": item_id, "actor": actor})
        if len(item.reports) >= 3 and not item.moderated:
            item.moderated = True
            item.show_on_explore = item.featured = False
            self._sever_live(item)
            self.audit.append({"action": "auto_hide", "item": item_id,
                               "actor": actor})
        return {"item": item_id, "reports": len(item.reports)}

    def remove_from_gallery(self, item_id, actor):
        item = self._get(item_id)
        if item is None or (actor not in self.admins and actor != item.author):
            raise ValueError("not allowed")
        item.show_on_explore = item.featured = False
        if actor in self.admins and actor != item.author:
            # Admin removal sticks: the owner cannot simply re-show.
            item.moderated = True
            self._sever_live(item)
        self.audit.append({"action": "remove", "item": item_id, "actor": actor})
        return item.to_dict()

    def clear_moderation(self, item_id, actor):
        item = self._get(item_id)
        if item is None or actor not in self.admins:
            raise ValueError("not allowed")
        item.moderated = False
        item.reports = []
        self.audit.append({"action": "clear_moderation", "item": item_id,
                           "actor": actor})
        return item.to_dict()

    def remix(self, item_id, actor, new_id, prompt="", link_token=""):
        src = self._openable(item_id, actor, link_token)
        if src.moderated and actor != src.author:
            raise ValueError("not allowed")
        if src.kind == "doc" and actor != src.author:
            raise ValueError("doc items cannot be copied")
        if new_id in self._items:
            raise ValueError(f"duplicate item: {new_id}")
        if not isinstance(prompt, str) or len(prompt) > _MAX_STR:
            raise ValueError("prompt must be a string")
        copy_data = src.scope == "team" and src.data_class in ("public", "team")
        # Scan exactly what the copy carries (comments/uploads and
        # non-copied saved data never travel, so they cannot block).
        copied = [new_id, actor, src.title, src.author, *src.files.keys(),
                  *src.files.values(), *src.labels, *src.asks,
                  *src.destinations, str(src.lineage),
                  prompt or src.spec_prompt, *src.starter_prompts]
        if copy_data:
            copied.append(str(src.saved_data or ""))
        if _scan(copied):
            raise ValueError("safety check failed; remix blocked")
        item = ExploreItem(
            new_id, src.title, actor, kind=src.kind,
            files=src.files,
            saved_data=src.saved_data if copy_data else None,
            labels=src.labels, asks=src.asks, destinations=src.destinations,
            lineage=[*src.lineage, {"id": src.id, "author": src.author}],
            spec_prompt=prompt or src.spec_prompt,
            starter_prompts=src.starter_prompts,
            data_class=src.data_class, data_mode=src.data_mode,
            base_version=src.version,
            restricted=src.restricted or (
                actor != src.author and src.scope != "team"))
        if src.data_mode == "live" and copy_data:
            item.saved_data = src.saved_data  # live-shared, by reference
        self._items[new_id] = item
        if actor != src.author:
            key = _hash(actor)
            if key not in src._remixed_by:
                src._remixed_by.add(key)
                src.remixes += 1
        self.audit.append({"action": "remix", "item": item_id,
                           "actor": actor, "copy": new_id})
        result = item.to_dict()
        result["onboarding"] = {
            "starter_prompts": list(src.starter_prompts),
            "checklist": ["review safety check", "remove copied data "
                          "you do not need", "share only after scan passes"]}
        return result
