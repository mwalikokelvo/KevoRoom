"""Agent-review optimizer: overnight review of partner-agent instructions.

Finds stale instructions (superseded values, duplicate lines, expired
dates), prepares exact diffs, auto-corrects only an allowlisted safe
class, and holds everything else for user approval. Reuses the .learn
promotion gate shape: evidence + exact diff + audit log; standing-rule
changes never auto-apply. A denylist cannot prove safety, so safe is
allowlist-only: duplicate removal, expired-note removal, and canonical
keys the caller explicitly marks safe.
"""
import difflib, re

_DATE = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
SAFE_KINDS = {"duplicate", "expired", "canonical_safe"}


def classify(kind):
    return "safe" if kind in SAFE_KINDS else "approval"


def review(name, text, canonical=None, safe_keys=(), today=""):
    """canonical: {key: current_value}; lines 'key: old' that disagree
    are stale. Only safe_keys canonical rewrites are safe class; all
    other rewrites (pricing, permissions, releases, spending, guideline
    changes, synonyms included) are approval class."""
    canonical = canonical or {}
    safe_keys = set(safe_keys)
    lines = text.splitlines()
    proposals, seen = [], {}
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped and stripped in seen:
            proposals.append(_prop(name, i, line, "", "duplicate",
                                   "duplicate of line %d" % (seen[stripped] + 1)))
        elif stripped:
            seen[stripped] = i
        for key, value in canonical.items():
            m = re.match(rf"(\s*{re.escape(key)}\s*[:=]\s*)(.+)$", line)
            if m and m.group(2).strip() != str(value):
                kind = "canonical_safe" if key in safe_keys else "canonical"
                proposals.append(_prop(
                    name, i, line, m.group(1) + str(value), kind,
                    f"stale {key}: {m.group(2).strip()} -> {value}"))
        m = _DATE.search(line)
        if m and today and m.group(0) < today and "until" in line.lower():
            proposals.append(_prop(name, i, line, "", "expired",
                                   f"expired {m.group(0)}"))
    return proposals


def _prop(name, idx, old, new, kind, reason):
    diff = "\n".join(difflib.unified_diff(
        [old], [new] if new else [], lineterm="",
        fromfile=name, tofile=name))
    return {"file": name, "line": idx + 1, "old": old, "new": new,
            "kind": kind, "reason": reason, "class": classify(kind),
            "diff": diff}


def apply_safe(text, proposals):
    """Apply allowlisted safe proposals only. The supplied class label
    is never trusted: kind is re-classified here, so a forged or
    mislabeled proposal cannot auto-apply. Returns (new_text, audit)."""
    lines = text.splitlines()
    audit = []
    for p in sorted(proposals, key=lambda p: -p.get("line", 0)):
        if classify(p.get("kind", "")) != "safe":
            audit.append({**p, "action": "held_for_approval"})
            continue
        i = p["line"] - 1
        if 0 <= i < len(lines) and lines[i] == p["old"]:
            if p["new"]:
                lines[i] = p["new"]
            else:
                del lines[i]
            audit.append({**p, "action": "auto_corrected"})
        else:
            audit.append({**p, "action": "skipped_changed"})
    return "\n".join(lines) + ("\n" if text.endswith("\n") else ""), audit
