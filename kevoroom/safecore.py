"""Dec 17 audit safe core: deterministic contracts, no acting.

Original implementation of the core-safe slice in AUDIT_DEC17.md.
Nothing here touches a screen, account, network, or model: callers
supply observations, this module decides and words the honest state.
Fail closed throughout: unknown is UNVERIFIED, never invented, and
no default, timer, or Enter key ever counts as the user's consent.
"""
import math
import re
import time

from .desk import classify_step

_SENSITIVE = re.compile(
    r"password|passwd|passcode|pin|otp|one[- ]time|card|cvv|cvc|iban|"
    r"ssn|social security|secret|token|api[- ]?key|contraseña|"
    r"mot de passe", re.I)


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required")
    return value.strip()


def _number(value, name, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value < 0 \
            or (positive and value == 0):
        raise ValueError(f"{name} must be a "
                         f"{'positive' if positive else 'non-negative'} number")
    return value


# -- sign-in / CAPTCHA: pause for the user, never push through --------------
_CHALLENGE = (
    ("captcha", re.compile(r"captcha|are you (a )?human|i'?m not a robot|"
                           r"verify you are human", re.I)),
    ("two_factor", re.compile(r"two[- ]factor|2fa|authenticator|"
                              r"one[- ]time code|verification code", re.I)),
    ("sign_in", re.compile(r"sign in|log in|login|iniciar sesión|"
                           r"se connecter|password", re.I)),
)


class ChallengePause:
    """A sign-in/CAPTCHA/2FA wall parks the task for the user. The agent
    never types credentials, never solves a challenge, and resumes only
    when the user says they are done AND the wall is actually gone."""

    def __init__(self):
        self.state, self.kind = "running", None

    def observe(self, screen_text):
        for kind, pattern in _CHALLENGE:
            if pattern.search(str(screen_text)):
                self.state, self.kind = "paused_for_user", kind
                return {"state": self.state, "kind": kind, "act": False,
                        "say": f"Paused: {kind.replace('_', ' ')} needs you. "
                               "I will not type credentials or solve it."}
        return {"state": self.state, "kind": self.kind,
                "act": self.state == "running"}

    def resume(self, user_done, screen_text):
        if self.state != "paused_for_user":
            return {"state": self.state, "act": True}
        if user_done is not True:
            return {"state": self.state, "act": False,
                    "say": "Still paused: only you can say when you are done."}
        if any(p.search(str(screen_text)) for _, p in _CHALLENGE):
            return {"state": self.state, "act": False,
                    "say": "The sign-in or challenge is still on screen."}
        self.state, self.kind = "running", None
        return {"state": "running", "act": True}


# -- screenshot masking ------------------------------------------------------
def masking_plan(elements):
    """Boxes to paint over before a screenshot leaves the machine.

    Password/secret fields always; every filled form value by default
    (labels stay readable). A sensitive field with no usable box blocks
    the screenshot outright -- an unmaskable secret is not shared."""
    if not isinstance(elements, (list, tuple)):
        raise ValueError("elements must be a list")
    masks = []
    for el in elements:
        if not isinstance(el, dict):
            raise ValueError("each element must be an object")
        kind = str(el.get("kind", "")).lower()
        label = str(el.get("label", ""))
        sensitive = kind in ("password", "secret") or bool(
            _SENSITIVE.search(label))
        filled_form = kind in ("text", "email", "tel", "number", "textarea",
                               "select") and bool(str(el.get("value", "")).strip())
        if not (sensitive or filled_form):
            continue
        box = el.get("bbox")
        if not (isinstance(box, (list, tuple)) and len(box) == 4 and all(
                isinstance(n, (int, float)) and not isinstance(n, bool)
                and math.isfinite(n) for n in box)
                and box[2] > 0 and box[3] > 0):
            if sensitive:
                return {"share": False, "masks": [],
                        "reason": "sensitive field cannot be located to mask"}
            continue
        masks.append({"bbox": list(box),
                      "why": "sensitive" if sensitive else "filled form value"})
    return {"share": True, "masks": masks,
            "note": "mask before capture leaves the machine; labels stay"}


# -- delete: trash + undo is the default, permanent is harder --------------
def delete_plan(target, permanent=False, typed_confirmation=None):
    target = _text(target, "target")
    if permanent is not True:
        return {"action": "trash", "target": target, "reversible": True,
                "undo": "restore from trash", "needs_confirmation": True,
                "say": f"Move {target} to trash? You can undo it."}
    if typed_confirmation != target:
        return {"action": None, "target": target, "reversible": False,
                "needs_confirmation": True,
                "say": "Permanent delete has no undo. Type the exact name "
                       "to confirm; a spoken yes is not enough."}
    return {"action": "delete_permanently", "target": target,
            "reversible": False, "undo": None, "needs_confirmation": False}


# -- cart: full facts, basket is terminal -----------------------------------
def cart_confirmation(items, currency="USD"):
    """Confirm-before-add summary. Every item needs name, quantity,
    price and seller; a missing price is never guessed. The basket is
    the end state here: checkout/payment are not offered at all."""
    if not isinstance(items, (list, tuple)) or not items:
        raise ValueError("a cart needs at least one item")
    lines, total = [], 0.0
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("each item must be an object")
        name = _text(item.get("item"), "item")
        seller = _text(item.get("seller"), "seller")
        qty = item.get("quantity")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
            raise ValueError("quantity must be a positive whole number")
        price = _number(item.get("price"), "price", positive=True)
        total += qty * price
        lines.append(f"{qty} x {name} from {seller} at "
                     f"{currency} {price:.2f} each")
    return {"state": "basket", "terminal": True, "checkout": False,
            "needs_confirmation": True, "total": round(total, 2),
            "currency": currency,
            "say": "; ".join(lines) + f". Basket total {currency} "
                   f"{total:.2f}. Add to basket? I stop at the basket; "
                   "checkout and payment stay yours."}


# -- read-only speech and form read-back -------------------------------------
def spoken_readonly(action, source, title):
    """Reading aloud needs no confirmation, but always names its source
    and title first. A mutating action cannot ride this path."""
    if classify_step(_text(action, "action")) is not None:
        raise ValueError("not read-only: this action needs approval")
    return {"needs_confirmation": False,
            "say": f"From {_text(source, 'source')}: {_text(title, 'title')}."}


def form_readback(fields, task="form", submitted=False):
    """Where a form task stands, read back without leaking values."""
    if not isinstance(fields, (list, tuple)):
        raise ValueError("fields must be a list")
    filled, missing = [], []
    for field in fields:
        label = _text(field.get("label"), "label")
        value = str(field.get("value", "")).strip()
        if value:
            shown = "hidden" if _SENSITIVE.search(label) or \
                str(field.get("kind", "")).lower() == "password" else value
            filled.append(f"{label}: {shown}")
        elif field.get("required"):
            missing.append(label)
    state = "submitted" if submitted else "not submitted"
    say = (f"{task}: {state}. Filled: {'; '.join(filled) or 'nothing'}. "
           f"Still needed: {', '.join(missing) or 'nothing'}.")
    return {"submitted": bool(submitted), "filled": filled,
            "missing": missing, "ready": not missing and not submitted,
            "say": say}


# -- speed, budget pause, dialog park ----------------------------------------
SPEEDS = {
    "deliberate": {"pause_ms": 900, "verify": "every_step",
                   "narrate": "every_step"},
    "balanced": {"pause_ms": 350, "verify": "mutating_steps",
                 "narrate": "changes"},
    "fast": {"pause_ms": 80, "verify": "mutating_steps",
             "narrate": "result_only"},
}


def action_speed(name="balanced", action=""):
    """Fast never skips a gate: an approval-class action drops to
    deliberate whatever the setting says."""
    key = str(name).lower()
    if key not in SPEEDS:
        raise ValueError(f"speed must be one of {sorted(SPEEDS)}")
    if action and classify_step(action) is not None:
        key = "deliberate"
    return {"speed": key, **SPEEDS[key], "approval_skipped": False}


class BudgetPause:
    """Pause once at half the cap and ask, instead of alerting while
    spending continues (swarm.py alerts; this stops). 100% is hard."""

    def __init__(self, cap, unit="tokens"):
        self.cap, self.unit, self.spent = _number(cap, "cap", True), unit, 0
        self.acked_half = False

    def spend(self, amount):
        self.spent += _number(amount, "amount")
        frac = self.spent / self.cap
        if frac >= 1:
            return {"act": False, "state": "stopped", "fraction": frac,
                    "say": f"Budget cap reached ({self.cap} {self.unit})."}
        if frac >= 0.5 and not self.acked_half:
            return {"act": False, "state": "paused_half", "fraction": frac,
                    "say": f"Half the budget used ({self.spent} of "
                           f"{self.cap} {self.unit}). Continue?"}
        return {"act": True, "state": "running", "fraction": frac}

    def acknowledge(self, user_yes):
        if user_yes is True:
            self.acked_half = True
        return {"act": self.acked_half and self.spent < self.cap,
                "state": "running" if self.acked_half else "paused_half"}


def park_dialog(task, dialog_text, step=None):
    """An unexpected dialog parks the task untouched: no button is
    pressed on a guess, and the exact wording is kept for the user."""
    return {"state": "parked", "act": False, "task": _text(task, "task"),
            "step": step, "dialog": _text(dialog_text, "dialog_text"),
            "options": ["user handles it", "user picks a button by name",
                        "abandon task"],
            "say": "Unexpected dialog. I pressed nothing; it says: "
                   + _text(dialog_text, "dialog_text")}


# -- privacy handoff, consent, scopes, badges, retention --------------------
TIERS = ("local", "A", "B")


def privacy_handoff_notice(from_tier, to_tier, data_classes, private=True):
    if from_tier not in TIERS or to_tier not in TIERS:
        raise ValueError(f"tiers must be in {TIERS}")
    data = [_text(d, "data class") for d in (data_classes or [])]
    if not data:
        raise ValueError("name what data would move")
    if to_tier == "B" and private:
        return {"allowed": False,
                "say": "Refused: private work never goes to a public-only "
                       "provider, notice or not."}
    if TIERS.index(to_tier) <= TIERS.index(from_tier):
        return {"allowed": True, "notice_needed": False,
                "say": "Stays at the same privacy level or better."}
    return {"allowed": True, "notice_needed": True,
            "needs_confirmation": True,
            "say": f"This moves {', '.join(data)} from tier {from_tier} "
                   f"to tier {to_tier}, off this machine. Go ahead?"}


def consent(answer):
    """Default is No. Enter, silence, a timer, or anything that is not
    an explicit yes is No -- in English, Spanish, or French."""
    text = str(answer or "").strip().lower().strip(".! ")
    return text in ("yes", "y", "sí", "si", "oui", "go ahead",
                    "adelante", "vas-y")


_WRITE_SCOPE = re.compile(
    r"write|send|delete|modify|create|update|admin|manage|post|publish|"
    r"upload|edit|full", re.I)


def read_only_connector_scope(name, scopes):
    """Template for a new connector: read scopes only, named one by
    one. Widening later is a fresh decision, not an edit in passing."""
    scopes = [_text(s, "scope") for s in (scopes or [])]
    if not scopes:
        raise ValueError("list the read scopes; blank means unknown")
    bad = [s for s in scopes if _WRITE_SCOPE.search(s)]
    if bad:
        raise ValueError(f"not read-only scopes: {bad}")
    return {"connector": _text(name, "name"), "scopes": scopes,
            "read_only": True, "writes": "none",
            "widening": "fresh user decision, scope by scope"}


def provider_badge(provider, mode, checked_at=None, now=None):
    """Mock is labelled mock. Live needs a dated check, and a stale
    check says so instead of still claiming live."""
    name, mode = _text(provider, "provider"), str(mode).lower()
    if mode in ("mock", "demo", "fixture", "sample"):
        return {"provider": name, "badge": "MOCK - not real data",
                "live": False}
    if mode != "live":
        raise ValueError("mode must be live or mock")
    if checked_at is None:
        return {"provider": name, "badge": "UNVERIFIED - never checked",
                "live": False}
    age = (time.time() if now is None else now) - checked_at
    if age < 0 or age > 86400:
        return {"provider": name, "live": False,
                "badge": "STALE - last checked over a day ago"}
    return {"provider": name, "badge": "LIVE", "live": True}


RETENTION_DEFAULTS = {  # days; None = until the user deletes it
    "screenshots": 7, "screen_text": 7, "transcripts": 30,
    "task_logs": 90, "rate_ledger": 90, "notes": None,
    "corrections": None, "registry": None, "credentials": 0,
}


def retention_decision(kind, age_days):
    if kind not in RETENTION_DEFAULTS:
        raise ValueError(f"unknown data kind {kind!r}; set its retention "
                         "deliberately first")
    limit = RETENTION_DEFAULTS[kind]
    age = _number(age_days, "age_days")
    if limit == 0:
        return {"keep": False, "why": "never stored at all"}
    if limit is None:
        return {"keep": True, "why": "user's own record; only they delete"}
    return {"keep": age <= limit, "limit_days": limit,
            "why": f"default {limit} days, user can change it"}


# -- local rate ledger: within-tier only, honest capacity -------------------
class RateLedger:
    """What this machine itself observed, nothing scraped or promised.
    Remaining is known only from a real limit plus real use; otherwise
    UNVERIFIED. Failover candidates never leave the tier."""

    def __init__(self):
        self.rows = {}

    def record(self, provider, tier, used, limit=None, resets_at=None,
               window_seconds=None, now=None):
        if tier not in TIERS:
            raise ValueError(f"tier must be in {TIERS}")
        now = time.time() if now is None else now
        row = self.rows.setdefault(_text(provider, "provider"),
                                   {"tier": tier, "used": 0})
        if row["tier"] != tier:
            raise ValueError("a provider does not change tier in the ledger")
        row["used"] += _number(used, "used")
        if limit is not None:
            row["limit"] = _number(limit, "limit", positive=True)
        if resets_at is not None:
            row["resets_at"] = resets_at
        elif window_seconds and "resets_at" not in row:
            row["resets_at"] = now + _number(window_seconds, "window", True)
        row["seen_at"] = now
        return self.capacity(provider, now=now)

    def capacity(self, provider, now=None):
        now = time.time() if now is None else now
        row = self.rows.get(provider)
        if not row or "limit" not in row:
            return {"provider": provider, "remaining": None,
                    "badge": "UNVERIFIED - no real limit observed"}
        if row.get("resets_at") is not None and now >= row["resets_at"]:
            return {"provider": provider, "tier": row["tier"],
                    "remaining": None, "reset_due": True,
                    "badge": "UNVERIFIED - window should have reset; "
                             "re-check before trusting a number"}
        remaining = max(0, row["limit"] - row["used"])
        return {"provider": provider, "tier": row["tier"],
                "remaining": remaining, "limit": row["limit"],
                "resets_at": row.get("resets_at"),
                "badge": "observed locally, not a provider promise"}

    def failover(self, provider, now=None):
        row = self.rows.get(provider)
        if not row:
            return []
        return [name for name, other in self.rows.items()
                if name != provider and other["tier"] == row["tier"]
                and (self.capacity(name, now=now)["remaining"] or 0) > 0]


def catalog_staleness(fetched_at, now=None, ttl_seconds=86400):
    if fetched_at is None:
        return {"stale": True, "badge": "UNVERIFIED - never fetched"}
    age = (time.time() if now is None else now) - fetched_at
    if age < 0:
        return {"stale": True, "badge": "UNVERIFIED - fetch time in future"}
    return {"stale": age > ttl_seconds, "age_seconds": age,
            "badge": "stale catalog; models may have moved"
                     if age > ttl_seconds else "catalog fresh"}


# -- launched-app identity and the license ledger ----------------------------
def launched_app_identity(expected, observed, mutating=True):
    """Act only in the app that was asked for. Identity is the real
    executable/bundle id (and hash when known), never the window title,
    which any page can fake."""
    expected_id = _text((expected or {}).get("id"), "expected id")
    observed = observed or {}
    if not observed.get("id"):
        return {"act": not mutating, "verified": False,
                "say": "UNVERIFIED: cannot tell which app opened"
                       + ("; not acting in it." if mutating else ".")}
    if observed["id"] != expected_id:
        return {"act": False, "verified": False,
                "say": f"Wrong app opened ({observed['id']}, wanted "
                       f"{expected_id}). Stopping."}
    if expected.get("sha256") and observed.get("sha256") != expected["sha256"]:
        return {"act": False, "verified": False,
                "say": "Same name, different file than expected. Stopping."}
    return {"act": True, "verified": True, "id": expected_id}


def license_entry(component, version, license_id, source, bundled,
                  notice=None, obligations=()):
    """One ledger row. Bundled code without its notice is refused here,
    at writing time, not discovered at release time."""
    entry = {"component": _text(component, "component"),
             "version": _text(version, "version"),
             "license": _text(license_id, "license (SPDX id)"),
             "source": _text(source, "source"),
             "bundled": bundled is True,
             "notice": notice,
             "obligations": [_text(o, "obligation") for o in obligations]}
    if entry["license"].lower() in ("unknown", "proprietary", "none"):
        raise ValueError("unknown/proprietary license: not bundled, ever")
    if entry["bundled"] and not (isinstance(notice, str) and notice.strip()):
        raise ValueError("bundled component needs its notice file named")
    return entry
