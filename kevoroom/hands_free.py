"""Hands-free command intake — deterministic, no model in the path.

Slice 1 of HANDS_FREE_KEVO.md. AnF Kevo (local ears/voice) turns speech
into text on-device and runs this parser locally first — wake parts
execute and are stripped, secret-like text is refused before anything
is sent; the room re-runs it server-side as defense-in-depth.
This module only *classifies* the utterance into a safe intent:

- ``queue_task``      -> intake for a partner. Always ``proposed`` /
  ``needs_gate``: a spoken sentence is never a claimable task until the
  Prompt Pyramid gate (outcome, check, research, interview, examples)
  is attached by the receiving partner or the owner.
- ``local_action``    -> stays on the user's device (wake/alarm). The room
  never stores or fires alarms; AnF owns that core.
- ``decision_intent`` -> approve/reject spoken aloud. ``applied`` is always
  False here: voice alone never approves a release, spending, or flagged
  work. The device must add owner confirmation (unlock / owner token /
  one tap) before any decision is recorded.
- ``status_query``    -> read-only; answer from room state, spoken back.
- ``refused``         -> secret-looking text is never posted to the room.
- ``intake_note``     -> anything else lands as Proposed intake, unclaimable.

Pure functions, stdlib only, no I/O. Wiring (AnF -> room API -> partner
check-in -> spoken status) is queued in HANDS_FREE_KEVO.md.
"""

from __future__ import annotations

import re

from .core import SECRET_RE as _ROOM_SECRET_RE

# Broader spoken-label words on top of the room's shared scanner — one
# scanner, never a weaker second copy.
_LABEL_RE = re.compile(
    r"\b(api[_ -]?key|access[_ -]?token|password|passwd|secret|token"
    r"|private[_ -]?key)\b",
    re.IGNORECASE,
)
_WAKE_RE = re.compile(
    r"\bwake me (?:up )?at (\d{1,2})(?::(\d{2}))?\s*(am|pm)?(?![\d:.a-z]|\s+\d)",
    re.IGNORECASE,
)
_WAKE_PHRASE_RE = re.compile(r"\bwake me (?:up )?at\b", re.IGNORECASE)
_TELL_RE = re.compile(
    r"^(?:tell|ask) (muse|codex|dot|grok|claude|kevo room|the room) to (.+)$",
    re.IGNORECASE,
)
_DECISION_RE = re.compile(
    r"^(approve|reject|yes to|no to)\b\s*(?:the\s+)?(.*)$", re.IGNORECASE
)
_STATUS_RE = re.compile(
    r"^(what'?s (?:happening|the status)|status|any (?:news|updates?|results?)"
    r"|how is (?:it|the build) going)\b",
    re.IGNORECASE,
)


def _clean(text: str) -> str:
    text = " ".join((text or "").strip().split())
    text = re.sub(r"^kevo[,.]?\s+", "", text, flags=re.IGNORECASE)
    return text.rstrip(".!")


def _wake_action(match: re.Match) -> dict | None:
    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    meridiem = (match.group(3) or "").lower()
    if minute > 59 or hour > 23 or (meridiem and not 1 <= hour <= 12):
        return None
    if meridiem == "pm" and hour < 12:
        hour += 12
    if meridiem == "am" and hour == 12:
        hour = 0
    return {"action": "set_wake", "hour": hour, "minute": minute,
            "owner": "anf_local"}


def parse_spoken_command(text: str) -> dict:
    """Classify one spoken utterance into a safe intent. Never applies
    anything: callers route by ``kind`` and enforce their own gates."""
    cleaned = _clean(text)
    if not cleaned:
        return {"kind": "refused", "reason": "empty", "applied": False}
    if _LABEL_RE.search(cleaned) or _ROOM_SECRET_RE.search(cleaned):
        return {"kind": "refused", "reason": "secret_like_text",
                "do_not_post": True, "applied": False}

    local_actions = []
    if len(_WAKE_PHRASE_RE.findall(cleaned)) > 1:
        return {"kind": "refused", "reason": "multiple_wake_times",
                "clarify": "One wake time at a time. Which one?",
                "applied": False}
    wake = _WAKE_RE.search(cleaned)
    if _WAKE_PHRASE_RE.search(cleaned) and not wake:
        return {"kind": "refused", "reason": "invalid_wake_time",
                "clarify": "That wake time does not exist. Say it again?",
                "applied": False}
    if wake:
        action = _wake_action(wake)
        if action is None:
            return {"kind": "refused", "reason": "invalid_wake_time",
                    "clarify": "That wake time does not exist. Say it again?",
                    "applied": False}
        local_actions.append(action)
        cleaned = _WAKE_RE.sub("", cleaned)
        cleaned = re.sub(r"\s+and\s*$", "", cleaned.strip(" ,"))
        cleaned = cleaned.strip(" ,")

    if not cleaned:
        return {"kind": "local_action", "local_actions": local_actions,
                "room": None, "applied": False}

    tell = _TELL_RE.match(cleaned)
    if tell:
        target = tell.group(1).lower().replace(" ", "_")
        return {
            "kind": "queue_task",
            "target": target,
            "title": tell.group(2).strip(),
            "gate_status": "proposed",
            "needs_gate": True,
            "claimable": False,
            "local_actions": local_actions,
            "applied": False,
        }

    decision = _DECISION_RE.match(cleaned)
    if decision:
        verb = decision.group(1).lower()
        return {
            "kind": "decision_intent",
            "decision": "approve" if verb in ("approve", "yes to") else "reject",
            "subject": decision.group(2).strip() or None,
            "needs_decision_binding": True,
            "requires_owner_confirmation": True,
            "applied": False,
            "local_actions": local_actions,
        }

    if _STATUS_RE.match(cleaned):
        return {"kind": "status_query", "read_only": True,
                "local_actions": local_actions, "applied": False}

    return {"kind": "intake_note", "title": cleaned,
            "gate_status": "proposed", "needs_gate": True,
            "claimable": False, "local_actions": local_actions,
            "applied": False}


def spoken_summary(item: dict) -> str:
    """One short deterministic sentence AnF Kevo can read aloud.
    Built from room state only — no model phrasing, no invented progress."""
    kind = item.get("kind") or item.get("status") or "update"
    title = (item.get("title") or "the task").strip()
    if kind in ("proposed", "needs_gate"):
        return (f"{title}: queued as intake. It needs its outcome and "
                f"check attached before anyone can claim it.")
    if kind in ("working", "in_flight"):
        step = item.get("current_step")
        return f"{title}: being built now" + (f", {step}." if step else ".")
    if kind in ("waiting", "blocked"):
        reason = item.get("reason") or "waiting on a decision"
        return f"{title}: {reason}. Say approve or reject when ready."
    if kind in ("done", "merged"):
        evidence = item.get("evidence")
        return f"{title}: done" + (f", {evidence}." if evidence else ".")
    if kind == "failed":
        return f"{title}: failed. Details are in the room, nothing merged."
    return f"{title}: {kind}."
