"""Numbered control selection + provider-change safety reset.

OpenSky harvest slice (Dec 16-17, 2026; mechanisms only, original
code, see OPENSKY.md). A local accessibility lookup (owned by AnF,
UNVERIFIED here) hands this core the active window's named controls;
the user picks one by its badge number instead of the agent guessing
a click point from a screenshot.

Safety shape, deliberately stricter than the studied app:
- At most 48 badges, alive for 20 seconds, for one window only.
  Hide, stop, a window change, expiry, or a provider/connection
  change clears the list. Selecting a number consumes the list.
- Ambiguous controls never get a badge: duplicate names (all copies),
  a badge overlapping an earlier badge, editable fields, and
  password fields are skipped and reported by reason.
- Selection returns a preview only. It always requires explicit
  owner approval, even in the reduced approval mode; there is no
  never-ask mode. Acting stays with the pill confirm flow.
- Control names are the user's screen content: they stay local by
  default. ``model_view`` omits names unless the owner turned
  ``share_names`` on, and any provider/connection change turns it
  back off and resets approval to ask-sensitive. The model cannot
  change approval mode, name sharing, or trigger that reset.
"""

from __future__ import annotations

import math
import time

MAX_CONTROLS = 48
EXPIRY_S = 20
# Badges closer than this (centre to centre, px) would overlap on
# screen, so the later one is skipped rather than mislabelled.
BADGE_MIN_GAP_PX = 24
APPROVAL_MODES = ("ask-sensitive", "reduced")
_EDITABLE_ROLES = frozenset({
    "textbox", "textfield", "text-field", "searchbox", "search-field",
    "combobox", "spinbutton", "editable", "password", "password-field",
})
_EDITABLE_TYPES = frozenset({
    "password", "text", "email", "search", "tel", "url", "number",
    "date", "time", "datetime-local", "month", "week",
})
_OWNER_ACTORS = frozenset({"owner", "user"})
_SYSTEM_ACTORS = frozenset({"owner", "user", "system"})


def _require_actor(actor, allowed, what):
    if actor not in allowed:
        raise PermissionError(f"{what} is not a model decision")


class SafetySettings:
    """Approval mode + name sharing; reset on provider change."""

    def __init__(self, provider="local"):
        self.provider = self._clean_provider(provider)
        self.approval_mode = "ask-sensitive"
        self.share_names = False

    @staticmethod
    def _clean_provider(provider):
        if not isinstance(provider, str):
            raise ValueError("provider must be a string id")
        provider = provider.strip().lower()
        if not provider or len(provider) > 64 or any(
                c.isspace() for c in provider):
            raise ValueError("provider must be a short id, no spaces")
        return provider

    def set_approval_mode(self, mode, actor="owner"):
        _require_actor(actor, _OWNER_ACTORS, "approval mode")
        if mode not in APPROVAL_MODES:
            # No never-ask mode exists here, by design.
            raise ValueError(f"bad approval mode: {mode}")
        self.approval_mode = mode
        return self.snapshot()

    def set_share_names(self, share, actor="owner"):
        _require_actor(actor, _OWNER_ACTORS, "sharing control names")
        if not isinstance(share, bool):
            raise ValueError("share_names must be a boolean")
        self.share_names = share
        return self.snapshot()

    def provider_changed(self, provider, actor="system"):
        """New provider/connection: safest settings, every time.

        Consent given to one provider (reduced approval, sharing
        control names) never carries to the next one.
        """
        _require_actor(actor, _SYSTEM_ACTORS, "provider change")
        self.provider = self._clean_provider(provider)
        self.approval_mode = "ask-sensitive"
        self.share_names = False
        return self.snapshot()

    # A reconnect to the same provider is still a new connection.
    connection_changed = provider_changed

    def snapshot(self):
        return {"provider": self.provider,
                "approval_mode": self.approval_mode,
                "share_names": self.share_names}


def _clean_control(raw):
    """Return (control, skip_reason); exactly one is not None."""
    if not isinstance(raw, dict):
        return None, "malformed"
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        return None, "unnamed"
    role = raw.get("role", "button")
    if not isinstance(role, str) or not role.strip() or len(role) > 40:
        return None, "malformed"
    role = role.strip().lower()
    if raw.get("disabled") is True:
        return None, "disabled"
    if (raw.get("password") is True or raw.get("editable") is True
            or raw.get("contenteditable") is True
            or raw.get("sensitive") is True
            or str(raw.get("type", "")).strip().lower() in _EDITABLE_TYPES
            or role in _EDITABLE_ROLES):
        return None, "editable_or_password"
    center = raw.get("center")
    if (not isinstance(center, (list, tuple)) or len(center) != 2
            or any(isinstance(v, bool) or not isinstance(v, (int, float))
                   or not math.isfinite(v) for v in center)):
        return None, "malformed"
    return {"name": " ".join(name.split()), "role": role,
            "center": [round(float(center[0]), 1),
                       round(float(center[1]), 1)]}, None


class NumberedControls:
    """One window's badge list. Pure state, no I/O, no actuation."""

    def __init__(self, now=time.monotonic, settings=None):
        self._now = now
        self.settings = settings or SafetySettings()
        self._window = None
        self._controls = []
        self._deadline = None

    # -- registration --------------------------------------------------
    def register(self, window_id, controls):
        if not isinstance(window_id, str) or not window_id.strip() \
                or len(window_id) > 120:
            raise ValueError("window_id must be a short string")
        if not isinstance(controls, list):
            raise ValueError("controls must be a list")
        cleaned, skipped = [], []
        for raw in controls:
            control, reason = _clean_control(raw)
            if reason:
                skipped.append({"reason": reason})
            else:
                cleaned.append(control)
        # A name the user could mean two ways gets no badge at all.
        counts = {}
        for control in cleaned:
            key = control["name"].casefold()
            counts[key] = counts.get(key, 0) + 1
        kept = []
        for control in cleaned:
            if counts[control["name"].casefold()] > 1:
                skipped.append({"reason": "duplicate_name"})
            elif len(kept) >= MAX_CONTROLS:
                skipped.append({"reason": "over_cap"})
            elif any(math.dist(control["center"], other["center"])
                     < BADGE_MIN_GAP_PX for other in kept):
                skipped.append({"reason": "overlapping_badge"})
            else:
                kept.append(control)
        self._window = window_id.strip()
        self._controls = [dict(c, number=i + 1)
                          for i, c in enumerate(kept)]
        self._deadline = self._now() + EXPIRY_S if kept else None
        if not kept:
            self._window = None
        return {**self.snapshot(), "skipped": skipped}

    # -- views -----------------------------------------------------------
    def _expire(self):
        if self._deadline is not None and self._now() >= self._deadline:
            self._clear()
            return True
        return False

    def snapshot(self):
        """Owner status surface: counts only, never control names."""
        self._expire()
        remaining = None
        if self._deadline is not None:
            remaining = max(0, round(self._deadline - self._now(), 1))
        return {"count": len(self._controls),
                "expires_in_s": remaining,
                **self.settings.snapshot()}

    def badges(self):
        """What the user sees overlaid on their own screen."""
        self._expire()
        return [dict(c, center=list(c["center"])) for c in self._controls]

    def model_view(self):
        """What may leave the device: numbers/roles/centres, and names
        only when the owner explicitly turned sharing on."""
        self._expire()
        view = []
        for control in self._controls:
            item = {"number": control["number"], "role": control["role"],
                    "center": list(control["center"])}
            if self.settings.share_names:
                item["name"] = control["name"]
            view.append(item)
        return view

    # -- selection -------------------------------------------------------
    def select(self, number, actor="owner"):
        """Consume the list, return a preview needing approval.

        The preview is for the user (it names their own control);
        only the owner selects, so a model cannot probe names by
        trying numbers. A wrong number refuses and keeps the list
        for a retry inside the expiry window; an expired list is
        cleared and refused.
        """
        _require_actor(actor, _OWNER_ACTORS, "selecting a control")
        if self._expire() or not self._controls:
            raise ValueError("no live numbered controls; register again")
        if isinstance(number, bool) or not isinstance(number, int) \
                or not 1 <= number <= len(self._controls):
            raise ValueError(f"no control numbered {number!r}")
        control = self._controls[number - 1]
        window = self._window
        self._clear()
        return {"number": control["number"], "name": control["name"],
                "role": control["role"], "center": list(control["center"]),
                "window_id": window, "audience": "user",
                "requires_explicit_approval": True, "approved": False,
                "approval_mode": self.settings.approval_mode}

    # -- clearing ----------------------------------------------------------
    def _clear(self):
        self._window, self._controls, self._deadline = None, [], None

    def hide(self):
        self._clear()
        return self.snapshot()

    def stop(self):
        return self.hide()

    def window_changed(self, window_id):
        if window_id != self._window:
            self._clear()
        return self.snapshot()

    def provider_changed(self, provider, actor="system"):
        snap = self.settings.provider_changed(provider, actor)
        self._clear()  # badges were numbered under the old connection
        return {**self.snapshot(), **snap}

    connection_changed = provider_changed
