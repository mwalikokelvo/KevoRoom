"""Private Explore gallery — mini-apps/templates, remix, share safety.

Claude Explore lessons (Anthropic Help Center, verified Dec 15 2026),
private-team adaptation: no public Everyone tab, no public links
leaving the room. Pure state machine, stdlib only. Wiring layer must
bind ``actor``/``viewer`` to authenticated identities and supply the
real team ``members`` set; this core enforces rules given those.

- Private by default; owner-only share + Show-on-Explore toggle;
  featuring (owner/admin) never overrides toggle-off or a downgrade.
- Remix = fork: private copy, attribution chain preserved, prompt-as
  -spec stored with the artifact, starter prompts carried. Live-shared
  mode instead shares saved data by reference, named as such.
- Copy rules by data class: files yes; saved data only team-scope and
  data_class public/team (private/secret never copy); comments,
  uploads, doc-kind never copy.
- Safety check before share/remix scans every broadcast field (names,
  labels, asks, destinations, author, invited, lineage, prompts,
  comments, uploads) for secrets/PII, findings by kind only, and
  blocks on failure. Declared asks/destinations are labelled
  declared-unverified (no cross-check against file contents).
- Discovery: featured first, then aggregate ranking (remixes, hearts,
  views) — counts only, no per-viewer analytics stored.
- Versioning: owner bumps version; forks record base version and get
  a divergence notice when the source moves ahead. Moderation:
  report + admin remove-from-gallery, curation audit trail.
"""

from __future__ import annotations

import copy
import re

from .core import SECRET_RE

SCOPES = ("private", "invited", "team", "link")
_KINDS = ("mini_app", "template", "dashboard", "tracker", "doc")
_DATA_CLASSES = ("public", "team", "private", "secret")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+\d{7,15}|(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4})(?!\d)")


def _str_list(name, value):
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)) \
            or not all(isinstance(v, str) for v in value):
        raise ValueError(f"{name} must be a list of strings")
    return list(value)


def _scan(texts):
    findings = []
    for text in texts:
        text = str(text)
        if SECRET_RE.search(text):
            findings.append("secret")
        if _EMAIL_RE.search(text):
            findings.append("email")
        if _PHONE_RE.search(text):
            findings.append("phone")
    return sorted(set(findings))


class ExploreItem:
    def __init__(self, item_id, title, author, kind="mini_app",
                 files=None, saved_data=None, comments=None, uploads=None,
                 labels=None, asks=None, destinations=None, lineage=None,
                 spec_prompt="", starter_prompts=None,
                 data_class="team", data_mode="fork", version=1,
                 base_version=None):
        if not isinstance(title, str) or not isinstance(author, str):
            raise ValueError("title/author must be strings")
        if kind not in _KINDS:
            raise ValueError(f"bad kind: {kind}")
        if data_class not in _DATA_CLASSES:
            raise ValueError(f"bad data_class: {data_class}")
        if data_mode not in ("fork", "live"):
            raise ValueError(f"bad data_mode: {data_mode}")
        self.id, self.title, self.author, self.kind = item_id, title, author, kind
        self.files = copy.deepcopy(dict(files or {}))
        self.saved_data = saved_data if data_mode == "live" \
            else copy.deepcopy(saved_data)
        self.comments = copy.deepcopy(list(comments or []))
        self.uploads = copy.deepcopy(list(uploads or []))
        self.labels = _str_list("labels", labels)
        self.asks = _str_list("asks", asks)
        self.destinations = _str_list("destinations", destinations)
        self.lineage = copy.deepcopy(list(lineage or []))  # [{id,author}...]
        self.spec_prompt = spec_prompt
        self.starter_prompts = _str_list("starter_prompts", starter_prompts)
        self.data_class, self.data_mode = data_class, data_mode
        self.version, self.base_version = version, base_version
        self.scope, self.invited, self.link_token = "private", [], ""
        self.show_on_explore = self.featured = False
        self.views = self.hearts = self.remixes = 0  # aggregate only
        self.reports = []

    @property
    def based_on(self):
        return self.lineage[-1] if self.lineage else None

    def to_dict(self):
        return copy.deepcopy({
            "id": self.id, "title": self.title, "author": self.author,
            "kind": self.kind, "labels": self.labels, "scope": self.scope,
            "invited": self.invited, "show_on_explore": self.show_on_explore,
            "featured": self.featured, "based_on": self.based_on,
            "lineage": self.lineage, "asks": self.asks,
            "destinations": self.destinations,
            "spec_prompt": self.spec_prompt,
            "starter_prompts": self.starter_prompts,
            "data_class": self.data_class, "data_mode": self.data_mode,
            "version": self.version, "base_version": self.base_version,
            "views": self.views, "hearts": self.hearts,
            "remixes": self.remixes})


class ExploreGallery:
    def __init__(self, admins=(), members=()):
        self._items = {}
        self.admins = set(admins)
        self.members = set(members)
        self.audit = []

    def add(self, item_id, title, author, **kw):
        if item_id in self._items:
            raise ValueError(f"duplicate item: {item_id}")
        item = ExploreItem(item_id, title, author, **kw)
        self._items[item_id] = item
        return item.to_dict()

    def _get(self, item_id):
        try:
            return self._items[item_id]
        except KeyError:
            raise ValueError(f"unknown item: {item_id}") from None

    def _can_open(self, item, actor, link_token=""):
        return actor == item.author or actor in self.admins or (
            item.scope == "team" and actor in self.members) or (
            item.scope == "invited" and actor in item.invited) or (
            item.scope == "link" and link_token
            and link_token == item.link_token)

    def safety_check(self, item_id, actor, link_token=""):
        item = self._get(item_id)
        if not self._can_open(item, actor, link_token):
            raise ValueError("not allowed to inspect this item")
        texts = [item.title, item.author, *item.files.keys(),
                 *item.files.values(), str(item.saved_data or ""),
                 *item.labels, *item.asks, *item.destinations,
                 *item.invited, str(item.lineage), item.spec_prompt,
                 *item.starter_prompts, *item.comments, *item.uploads]
        findings = _scan(texts)
        return {"item": item.id, "made_by": item.author,
                "asks_declared_unverified": list(item.asks),
                "destinations_declared_unverified": list(item.destinations),
                "data_class": item.data_class, "findings": findings,
                "ok": not findings}

    def share(self, item_id, actor, scope, invited=(), link_token=""):
        item = self._get(item_id)
        if actor != item.author:
            raise ValueError("only the owner shares")
        if scope not in SCOPES:
            raise ValueError(f"bad scope: {scope}")
        invited = _str_list("invited", invited)
        if scope != "private" and not self.safety_check(item_id, actor)["ok"]:
            raise ValueError("safety check failed; remove secrets/PII first")
        if scope == "link" and not link_token:
            raise ValueError("link scope needs a link token")
        item.scope, item.invited = scope, invited if scope == "invited" else []
        item.link_token = link_token if scope == "link" else ""
        if scope in ("private", "invited"):  # downgrade: no resurrection
            item.show_on_explore = item.featured = False
        self.audit.append({"action": "share", "item": item_id,
                           "actor": actor, "scope": scope})
        return item.to_dict()

    def set_show_on_explore(self, item_id, actor, show):
        item = self._get(item_id)
        if actor != item.author:
            raise ValueError("only the owner toggles Show on Explore")
        if show and item.scope not in ("team", "link"):
            raise ValueError("share with team/link before showing")
        if show and not self.safety_check(item_id, actor)["ok"]:
            raise ValueError("safety check failed; not shown")
        item.show_on_explore = bool(show)
        if not show:
            item.featured = False
        return item.to_dict()

    def set_featured(self, item_id, actor, featured):
        item = self._get(item_id)
        if actor != item.author and actor not in self.admins:
            raise ValueError("only owner/admin features")
        if featured and (not item.show_on_explore
                         or item.scope not in ("team", "link")):
            raise ValueError("cannot feature: not shown on Explore")
        item.featured = bool(featured)
        self.audit.append({"action": "feature" if featured else "unfeature",
                           "item": item_id, "actor": actor})
        return item.to_dict()

    def gallery(self, viewer, label=None):
        if viewer not in self.members and viewer not in self.admins:
            raise ValueError("gallery is team-only")
        visible = [i for i in self._items.values()
                   if i.show_on_explore and i.scope in ("team", "link")]
        if label:
            visible = [i for i in visible if label in i.labels]
        # Ranking signals: featured, remixes, hearts, views (aggregate).
        visible.sort(key=lambda i: (not i.featured, -i.remixes,
                                    -i.hearts, -i.views, i.title.lower()))
        return [i.to_dict() for i in visible]

    def record(self, item_id, actor, signal):
        """Aggregate usage only; who viewed is never stored."""
        item = self._get(item_id)
        if signal not in ("view", "heart"):
            raise ValueError(f"bad signal: {signal}")
        if not self._can_open(item, actor):
            raise ValueError("not allowed")
        setattr(item, signal + "s", getattr(item, signal + "s") + 1)
        return item.to_dict()

    def bump_version(self, item_id, actor):
        item = self._get(item_id)
        if actor != item.author:
            raise ValueError("only the owner versions")
        item.version += 1
        return item.to_dict()

    def divergence(self, item_id):
        item = self._get(item_id)
        src = self._items.get(item.based_on["id"]) if item.based_on else None
        behind = bool(src and item.base_version is not None
                      and src.version > item.base_version)
        return {"item": item_id, "behind_source": behind,
                "base_version": item.base_version,
                "source_version": src.version if src else None}

    def lineage_graph(self, item_id):
        item = self._get(item_id)
        children = [i.id for i in self._items.values()
                    if i.based_on and i.based_on["id"] == item_id]
        return {"item": item_id, "ancestors": copy.deepcopy(item.lineage),
                "children": children}

    def report(self, item_id, actor, reason):
        item = self._get(item_id)
        item.reports.append({"by": actor, "reason": str(reason)[:200]})
        self.audit.append({"action": "report", "item": item_id, "actor": actor})
        return {"item": item_id, "reports": len(item.reports)}

    def remove_from_gallery(self, item_id, actor):
        item = self._get(item_id)
        if actor not in self.admins and actor != item.author:
            raise ValueError("only owner/admin removes")
        item.show_on_explore = item.featured = False
        self.audit.append({"action": "remove", "item": item_id, "actor": actor})
        return item.to_dict()

    def remix(self, item_id, actor, new_id, prompt="", link_token=""):
        src = self._get(item_id)
        if not self._can_open(src, actor, link_token):
            raise ValueError("not allowed to remix this item")
        if src.kind == "doc" and actor != src.author:
            raise ValueError("doc items cannot be copied")
        if new_id in self._items:
            raise ValueError(f"duplicate item: {new_id}")
        if _scan([prompt]):
            raise ValueError("remix prompt contains secret/PII")
        if not self.safety_check(item_id, actor, link_token)["ok"]:
            raise ValueError("safety check failed; remix blocked")
        copy_data = src.scope == "team" and src.data_class in ("public", "team")
        item = ExploreItem(
            new_id, src.title, actor, kind=src.kind,
            files=src.files,
            saved_data=src.saved_data if copy_data else None,
            labels=src.labels, asks=src.asks, destinations=src.destinations,
            lineage=[*src.lineage, {"id": src.id, "author": src.author}],
            spec_prompt=prompt or src.spec_prompt,
            starter_prompts=src.starter_prompts,
            data_class=src.data_class, data_mode=src.data_mode,
            base_version=src.version)
        if src.data_mode == "live" and copy_data:
            item.saved_data = src.saved_data  # live-shared, by reference
        self._items[new_id] = item
        src.remixes += 1
        result = item.to_dict()
        result["onboarding"] = {
            "starter_prompts": list(src.starter_prompts),
            "checklist": ["review safety check", "remove copied data "
                          "you do not need", "share only after scan passes"]}
        return result
