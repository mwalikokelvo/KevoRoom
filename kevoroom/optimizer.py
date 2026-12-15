"""Agent-review optimizer: overnight review of partner-agent instructions.

Finds stale instructions (superseded values, duplicate lines, expired
dates), prepares exact diffs, auto-corrects only the safe class, and
holds pricing/permissions/releases/spending changes for user approval.
Reuses the .learn promotion gate shape: evidence + exact diff + audit
log; standing-rule changes never auto-apply.
"""
import difflib, re

APPROVAL_WORDS = ("price", "pricing", "$", "permission", "approve",
                  "release", "spend", "pay", "merge", "delete", "token",
                  "secret", "credential")
_DATE = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")


def classify(old, new):
    text = (old + " " + new).lower()
    if any(w in text for w in APPROVAL_WORDS):
        return "approval"
    return "safe"


def review(name, text, canonical=None, today=""):
    """canonical: {key: current_value}; lines 'key: old' that disagree
    are stale. Returns proposals with exact diffs, nothing applied."""
    canonical = canonical or {}
    lines = text.splitlines()
    proposals, seen = [], {}
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped and stripped in seen:
            proposals.append(_prop(name, i, line, "",
                                   "duplicate of line %d" % (seen[stripped] + 1)))
        elif stripped:
            seen[stripped] = i
        for key, value in canonical.items():
            m = re.match(rf"(\s*{re.escape(key)}\s*[:=]\s*)(.+)$", line)
            if m and m.group(2).strip() != str(value):
                proposals.append(_prop(
                    name, i, line, m.group(1) + str(value),
                    f"stale {key}: {m.group(2).strip()} -> {value}"))
        m = _DATE.search(line)
        if m and today and m.group(0) < today and "until" in line.lower():
            proposals.append(_prop(name, i, line, "",
                                   f"expired {m.group(0)}"))
    return proposals


def _prop(name, idx, old, new, reason):
    diff = "\n".join(difflib.unified_diff(
        [old], [new] if new else [], lineterm="",
        fromfile=name, tofile=name))
    return {"file": name, "line": idx + 1, "old": old, "new": new,
            "reason": reason, "class": classify(old, new), "diff": diff}


def apply_safe(text, proposals):
    """Apply safe-class proposals only; approval class untouched.
    Returns (new_text, audit_log)."""
    lines = text.splitlines()
    audit = []
    for p in sorted(proposals, key=lambda p: -p["line"]):
        if p["class"] != "safe":
            audit.append({**p, "action": "held_for_approval"})
            continue
        i = p["line"] - 1
        if i < len(lines) and lines[i] == p["old"]:
            if p["new"]:
                lines[i] = p["new"]
            else:
                del lines[i]
            audit.append({**p, "action": "auto_corrected"})
        else:
            audit.append({**p, "action": "skipped_changed"})
    return "\n".join(lines) + ("\n" if text.endswith("\n") else ""), audit
