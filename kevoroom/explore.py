"""Private Explore gallery — mini-apps/templates, remix, share safety.

Claude Explore lesson (Anthropic Help Center, verified Dec 15 2026):
Everyone / Your-org tabs, featured + labels, "Make your own" private
copy with "Based on" attribution, remix by prompt, share scopes
(invited / org / link), owner "Show on Explore" toggle, and copy
rules — files yes, saved data org-only, comments/uploads/docs no.

KevoRoom adaptation is private-team only: no public Everyone tab, no
public links leaving the room. Pure state machine, stdlib only.
Rules encoded here:

- Items start private; nothing shows in the gallery until the owner
  both shares (invited/team/link) and turns on show_on_explore.
  Only the owner toggles show_on_explore; featured needs owner/admin
  and a team/link share, and never overrides show_on_explore off.
- Remix ("make your own") = private copy of files, attribution kept
  ("based_on" + original author), prompt recorded for the builder
  lane. Saved data copies only for team-scope originals; comments,
  uploads and docs never copy. Original is never mutated.
- Pre-share / pre-remix safety check names who made it, what it asks
  for (declared inputs/permissions), where info goes (declared
  destinations), and scans files+saved data for secrets/PII. A failed
  scan blocks sharing wider than private — no tap-past.
"""

from __future__ import annotations

import copy
import re

from .core import SECRET_RE

SCOPES = ("private", "invited", "team", "link")
_KINDS = ("mini_app", "template", "dashboard", "tracker", "doc")
_NO_COPY_KINDS = frozenset({"doc"})  # docs/sheets/etc. from others
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+\d{1,3}[\s-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\d)")


def _scan_texts(texts):
    """Return finding kinds only — never echo the secret/PII itself."""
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
                 files=None, saved_data=None, comments=None,
                 uploads=None, labels=None, asks=None,
                 destinations=None, based_on=None):
        if kind not in _KINDS:
            raise ValueError(f"bad kind: {kind}")
        self.id, self.title, self.author, self.kind = item_id, title, author, kind
        self.files = dict(files or {})
        self.saved_data = copy.deepcopy(saved_data)
        self.comments = list(comments or [])
        self.uploads = list(uploads or [])
        self.labels = list(labels or [])
        self.asks = list(asks or [])              # inputs/permissions it requests
        self.destinations = list(destinations or [])  # where info goes
        self.based_on = based_on                  # {id, author} attribution
        self.scope = "private"
        self.invited = []
        self.show_on_explore = False
        self.featured = False
        self.remix_prompt = ""

    def to_dict(self):
        return {"id": self.id, "title": self.title, "author": self.author,
                "kind": self.kind, "labels": list(self.labels),
                "scope": self.scope, "invited": list(self.invited),
                "show_on_explore": self.show_on_explore,
                "featured": self.featured, "based_on": self.based_on,
                "asks": list(self.asks),
                "destinations": list(self.destinations)}


class ExploreGallery:
    """Private team gallery. ``admins`` may feature/remove, never
    override an owner's show_on_explore=off."""

    def __init__(self, admins=()):
        self._items = {}
        self.admins = set(admins)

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

    def safety_check(self, item_id):
        """Who made it, what it asks, where info goes, secret/PII scan."""
        item = self._get(item_id)
        texts = [item.title, *item.files.values(),
                 str(item.saved_data or "")]
        findings = _scan_texts(texts)
        return {"item": item.id, "made_by": item.author,
                "asks": list(item.asks),
                "destinations": list(item.destinations),
                "findings": findings, "ok": not findings}

    def share(self, item_id, actor, scope, invited=()):
        item = self._get(item_id)
        if actor != item.author:
            raise ValueError("only the owner shares")
        if scope not in SCOPES:
            raise ValueError(f"bad scope: {scope}")
        if scope != "private":
            check = self.safety_check(item_id)
            if not check["ok"]:
                raise ValueError(
                    f"safety check failed ({', '.join(check['findings'])}); "
                    "remove secrets/PII before sharing")
        item.scope = scope
        item.invited = list(invited) if scope == "invited" else []
        if scope in ("private", "invited"):
            item.featured = False
        return item.to_dict()

    def set_show_on_explore(self, item_id, actor, show):
        item = self._get(item_id)
        if actor != item.author:
            raise ValueError("only the owner toggles Show on Explore")
        if show and item.scope in ("private", "invited"):
            raise ValueError("share with team/link before showing on Explore")
        if show and not self.safety_check(item_id)["ok"]:
            raise ValueError("safety check failed; not shown on Explore")
        item.show_on_explore = bool(show)
        if not show:
            item.featured = False
        return item.to_dict()

    def set_featured(self, item_id, actor, featured):
        item = self._get(item_id)
        if actor != item.author and actor not in self.admins:
            raise ValueError("only owner/admin features")
        if featured and not item.show_on_explore:
            raise ValueError("cannot feature: Show on Explore is off")
        item.featured = bool(featured)
        return item.to_dict()

    def gallery(self, viewer, label=None):
        """Team tab: featured first, then the rest; labels filter.
        Invited/private items never appear here."""
        visible = [i for i in self._items.values()
                   if i.show_on_explore and i.scope in ("team", "link")]
        if label:
            visible = [i for i in visible if label in i.labels]
        visible.sort(key=lambda i: (not i.featured, i.title.lower()))
        return [i.to_dict() for i in visible]

    def remix(self, item_id, actor, new_id, prompt=""):
        """Make your own: private copy, attribution, copy rules."""
        src = self._get(item_id)
        if src.scope == "private" and actor != src.author:
            raise ValueError("private item cannot be remixed by others")
        if src.scope == "invited" and actor not in src.invited \
                and actor != src.author:
            raise ValueError("not invited to this item")
        if src.kind in _NO_COPY_KINDS and actor != src.author:
            raise ValueError(f"{src.kind} items cannot be copied")
        if new_id in self._items:
            raise ValueError(f"duplicate item: {new_id}")
        check = self.safety_check(item_id)
        item = ExploreItem(
            new_id, src.title, actor, kind=src.kind,
            files=copy.deepcopy(src.files),
            # Saved data: team-scope originals only, never link/invited.
            saved_data=copy.deepcopy(src.saved_data)
            if src.scope == "team" else None,
            comments=[], uploads=[],  # never copied
            labels=list(src.labels), asks=list(src.asks),
            destinations=list(src.destinations),
            based_on={"id": src.id, "author": src.author})
        item.remix_prompt = prompt
        self._items[new_id] = item
        result = item.to_dict()
        result["remix_prompt"] = prompt
        result["safety"] = check
        return result
