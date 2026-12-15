"""Deterministic voice-command + screen-guide core (original).

Parses a transcript into an intent only. It never touches the OS,
keyboard, mouse, screen, or network: execution layers in each app
decide what is allowed, and destructive actions always need spoken
confirmation first. Dictation ("type ...") is recognised but marked
queued, honouring the user's leave-dictation-queued decision.
"""
import re

DESTRUCTIVE = ("don't save", "dont save", "delete", "discard", "erase",
               "remove", "close without saving", "overwrite")
POSITIONS = ("middle", "left", "right", "top", "bottom", "first", "last")


def _clean(text):
    return re.sub(r"\s+", " ", (text or "").strip().lower()).rstrip(".!")


def parse_command(text):
    """Return dict: kind, target/query, needs_confirmation, queued, say."""
    t = _clean(text)
    if not t:
        return {"kind": "clarify", "say": "I didn't catch that. Say it again?"}

    # Guide question: "how do I click don't save?" -> point, don't act.
    m = re.match(r"(how do i|where is|show me|point to|guide me to)\s+(click\s+)?(.+)", t)
    if m:
        target = m.group(3)
        return {"kind": "guide", "target": target,
                "label": guide_label(target),
                "needs_confirmation": False,
                "say": guide_label(target)}

    # Dictation prefix: recognised, execution queued by user decision.
    m = re.match(r"(type|dictate|write)\b[:,]?\s+(.+)", t)
    if m:
        return {"kind": "dictation", "text": m.group(2), "queued": True,
                "needs_confirmation": False,
                "say": "Dictation is queued, not built yet."}

    # Search: "open google chrome and search youtube for lo-fi music"
    m = re.match(r"(?:open\s+(.+?)\s+and\s+)?search\s+(?:on\s+)?(\w+)\s+for\s+(.+)", t)
    if m:
        return {"kind": "search", "app": m.group(1), "site": m.group(2),
                "query": m.group(3), "needs_confirmation": False}

    # Click a named control, optional position word.
    m = re.match(r"click\s+(.+)", t)
    if m:
        target = m.group(1)
        position = next((p for p in POSITIONS if target.endswith(" " + p + " button")
                         or target.endswith(" " + p)), None)
        if position:
            target = re.sub(r"\s+" + position + r"(\s+button)?$", "", target)
        destructive = any(d in target for d in DESTRUCTIVE)
        return {"kind": "click", "target": target, "position": position,
                "needs_confirmation": destructive,
                "say": (f"That discards work. Say 'confirm' to click {target}."
                        if destructive else None)}

    # Open / close app or tab.
    m = re.match(r"(open|close)\s+(?:a\s+|the\s+|that\s+)?(new\s+)?(.+)", t)
    if m:
        verb, new, target = m.group(1), bool(m.group(2)), m.group(3)
        destructive = verb == "close" and target not in ("tab", "window")
        return {"kind": verb, "target": target, "new": new,
                "needs_confirmation": destructive,
                "say": (f"Closing {target} may lose unsaved work. "
                        "Say 'confirm' to close." if destructive else None)}

    return {"kind": "clarify",
            "say": "Not sure what to do with that. Try 'open ...', "
                   "'search ... for ...', or 'how do I click ...?'"}


def guide_label(target):
    """Human label for the pointing overlay, e.g. middle-button hint."""
    t = _clean(target)
    for pos in POSITIONS:
        if t.endswith(" " + pos + " button") or t.endswith(" " + pos):
            name = re.sub(r"\s+" + pos + r"(\s+button)?$", "", t)
            return f"Click {name}, {pos} button"
    return f"Click {t}"


def confirm(command, reply):
    """True only on an explicit spoken confirm for a gated command."""
    if not command.get("needs_confirmation"):
        return True
    return _clean(reply) in ("confirm", "yes confirm", "yes, confirm",
                             "do it", "yes do it")
