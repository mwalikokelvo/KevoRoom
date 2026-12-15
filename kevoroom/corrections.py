"""Corrections-mining local loop (shared core: KevoRoom + AnF).

Local heuristics flag chats where the assistant went wrong; a pattern
only counts when it appears in 3+ distinct chats, with counts and
evidence quotes. Quotes are private/local: this module has no network,
no file writes, and nothing here is bundled or committed with real
history -- callers keep mined output on-device. Compiled instructions
are a draft under 1500 chars for user approval, never auto-applied.
The pre-answer checklist is deterministic: no extra model call.
"""
import re

from .optimizer import redact

# category -> (user-correction phrases, compiled instruction)
PATTERNS = {
    "too_verbose": (
        [r"too (long|verbose|much)", r"shorter", r"be brief",
         r"stop padding", r"less preamble", r"ponytail"],
        "Keep replies short: answer first, no preamble or padding."),
    "wrong": (
        [r"(that'?s|thats|you'?re) wrong", r"incorrect", r"not true",
         r"you (made|invented|fabricated)", r"hallucinat"],
        "Verify before claiming; say UNVERIFIED or don't-know instead "
        "of guessing."),
    "made_repeat": (
        [r"i (already|just) (said|told)", r"as i said",
         r"repeat(ing)? myself", r"again\?+$", r"didn'?t i (say|tell)"],
        "Use what the user already said; never make them repeat it."),
    "ignored_instruction": (
        [r"i (said|asked) (not|no)\b", r"don'?t do that",
         r"stop (doing|asking)", r"you ignored"],
        "Follow the user's last instruction exactly; confirm scope "
        "before expanding it."),
    "asked_needlessly": (
        [r"don'?t ask", r"just do it", r"you know (that|we)",
         r"why (are you )?asking"],
        "Do authorised work without asking permission again; ask only "
        "for real decisions."),
}
_COMPILED = {k: [re.compile(p, re.I) for p in v[0]]
             for k, v in PATTERNS.items()}
MAX_QUOTE = 160


def flag_chats(chats):
    """Flag chats containing user corrections. Only user messages are
    scanned. Returns [{chat_id, categories, quotes}] with quotes
    secret-redacted and truncated; unflagged chats are omitted."""
    if not isinstance(chats, list):
        raise ValueError("chats must be a list")
    flagged = []
    for chat in chats:
        if not isinstance(chat, dict):
            raise ValueError("each chat must be an object")
        cats, quotes = set(), []
        for msg in chat.get("messages") or []:
            if not isinstance(msg, dict) or msg.get("role") != "user":
                continue
            text = str(msg.get("text") or "")
            for cat, pats in _COMPILED.items():
                if any(p.search(text) for p in pats):
                    cats.add(cat)
                    quotes.append({"category": cat,
                                   "quote": redact(text)[:MAX_QUOTE]})
        if cats:
            flagged.append({"chat_id": str(chat.get("id") or ""),
                            "categories": sorted(cats), "quotes": quotes})
    return flagged


def mine(chats, min_chats=3):
    """Patterns in >= min_chats distinct chats, counts + quotes.
    Below-threshold patterns are suppressed entirely."""
    if min_chats < 1:
        raise ValueError("min_chats must be >= 1")
    by_cat = {}
    for f in flag_chats(chats):
        for cat in f["categories"]:
            e = by_cat.setdefault(cat, {"category": cat, "chats": set(),
                                        "quotes": []})
            e["chats"].add(f["chat_id"])
            e["quotes"] += [q["quote"] for q in f["quotes"]
                            if q["category"] == cat]
    out = []
    for e in by_cat.values():
        if len(e["chats"]) >= min_chats:
            out.append({"category": e["category"],
                        "count": len(e["chats"]),
                        "instruction": PATTERNS[e["category"]][1],
                        "quotes": e["quotes"][:min_chats]})
    return sorted(out, key=lambda p: (-p["count"], p["category"]))


def compile_instructions(patterns, limit=1500):
    """Draft instructions, strictly under `limit` chars, each line
    traced to its pattern count. Draft only: approved=False always;
    nothing applies until approve_draft records user approval."""
    lines, used = [], 0
    for p in patterns:
        line = f"- {p['instruction']} (seen in {p['count']} chats)"
        if used + len(line) + 1 >= limit:
            continue
        lines.append(line)
        used += len(line) + 1
    text = "\n".join(lines)
    assert len(text) < limit
    return {"text": text, "chars": len(text), "limit": limit,
            "status": "draft", "approved": False,
            "patterns": [p["category"] for p in patterns
                         if f"(seen in {p['count']} chats)" in text]}


def approve_draft(draft, approver):
    """Record explicit user approval; the only path to approved."""
    if not str(approver or "").strip():
        raise ValueError("approver required")
    return {**draft, "status": "approved", "approved": True,
            "approved_by": str(approver)}


def pre_answer_checklist(approved, reply, known_facts=()):
    """Silent deterministic check before answering. No model call.
    Only approved instructions shape the check; a draft is ignored."""
    issues = []
    text = str(reply or "")
    cats = set(approved.get("patterns") or []) \
        if approved and approved.get("approved") else set()
    if "too_verbose" in cats and len(text) > 600:
        issues.append("too_verbose: reply over 600 chars")
    if "made_repeat" in cats:
        low = text.lower()
        for fact in known_facts:
            f = str(fact).strip().lower()
            if f and f in low and "?" in text:
                issues.append(f"made_repeat: asks about known '{fact}'")
    if "wrong" in cats and re.search(
            r"\b(definitely|certainly|guaranteed)\b", text, re.I) \
            and "UNVERIFIED" not in text:
        issues.append("wrong: certainty claim without evidence marker")
    return {"ok": not issues, "issues": issues,
            "checklist": sorted(cats), "model_calls": 0}
