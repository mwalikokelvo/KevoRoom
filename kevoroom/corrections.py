"""Corrections-mining local loop (shared core: KevoRoom + AnF).

Local heuristics flag chats where the assistant went wrong; a pattern
only counts when it appears in 3+ distinct chats, with counts and
evidence quotes. Quotes are private/local: this module has no network,
no file writes, and nothing here is bundled or committed with real
history -- callers keep mined output on-device. Compiled instructions
are a draft under 1500 chars for user approval, never auto-applied.
The pre-answer checklist is deterministic: no extra model call.
"""
import hashlib, hmac, re

from .optimizer import redact

# category -> (user-correction phrases, compiled instruction)
PATTERNS = {
    "too_verbose": (
        [r"too (long|verbose|much)", r"make it shorter", r"be brief",
         r"stop padding", r"less preamble"],
        "Keep replies short: answer first, no preamble or padding."),
    "wrong": (
        [r"(that'?s|thats|you'?re) wrong", r"that is incorrect", r"not true",
         r"you (made|invented|fabricated)", r"you hallucinated"],
        "Verify before claiming; say UNVERIFIED or don't-know instead "
        "of guessing."),
    "made_repeat": (
        [r"i (already|just) (said|told)", r"as i said",
         r"repeat(ing)? myself", r"didn'?t i (say|tell)"],
        "Use what the user already said; never make them repeat it."),
    "ignored_instruction": (
        [r"i (said|asked) (not|no)\b", r"don'?t do that",
         r"stop (doing|asking)", r"you ignored"],
        "Follow the user's last instruction exactly; confirm scope "
        "before expanding it."),
    "asked_needlessly": (
        [r"don'?t ask me", r"just do it without asking",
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
            text = redact(str(msg.get("text") or ""))  # redact before snippet cut
            for cat, pats in _COMPILED.items():
                m = next((p.search(text) for p in pats if p.search(text)), None)
                if m and cat not in cats:
                    cats.add(cat)
                    lo, hi = max(0, m.start()-40), m.end()+40
                    quotes.append({"category": cat,
                                   "quote": text[lo:hi][:MAX_QUOTE]})
        if cats:
            flagged.append({"chat_id": str(chat.get("id") or ""),
                            "categories": sorted(cats), "quotes": quotes})
    return flagged


def mine(chats, min_chats=3):
    """Patterns in >= min_chats distinct chats, counts + quotes.
    Below-threshold patterns are suppressed entirely."""
    if min_chats < 3:
        raise ValueError("min_chats must be >= 3")
    by_cat, seen_content = {}, set()
    for f in flag_chats(chats):
        fp = hashlib.sha256(repr(sorted(
            (q["category"], q["quote"]) for q in f["quotes"])).encode()).hexdigest()
        if fp in seen_content:
            continue
        seen_content.add(fp)
        for cat in f["categories"]:
            e = by_cat.setdefault(cat, {"category": cat, "chats": set(),
                                        "quotes": []})
            e["chats"].add(f["chat_id"])
            e["quotes"] += [q["quote"] for q in f["quotes"]
                            if q["category"] == cat][:1]
    out = []
    for e in by_cat.values():
        if len(e["chats"]) >= min_chats:
            out.append({"category": e["category"],
                        "count": len(e["chats"]),
                        "instruction": PATTERNS[e["category"]][1],
                        "quotes": e["quotes"][:min_chats]})
    return sorted(out, key=lambda p: (-p["count"], p["category"]))


def compile_instructions(patterns, limit=1500, rejected=()):
    """Draft instructions, strictly under `limit` chars, each line
    traced to its pattern count. Draft only: approved=False always;
    nothing applies until approve_draft records user approval."""
    if limit <= 0:
        raise ValueError("limit must be positive")
    for p in patterns:
        if p.get("category") not in PATTERNS or int(p.get("count", 0)) < 3 \
                or p.get("instruction") != PATTERNS[p["category"]][1]:
            raise ValueError("pattern not canonical or below threshold")
    lines, used, included = [], 0, []
    for p in patterns:
        line = f"- {p['instruction']} (seen in {p['count']} chats)"
        if used + len(line) + 1 >= limit:
            continue
        lines.append(line)
        included.append(p["category"])
        used += len(line) + 1
    text = "\n".join(lines)
    if len(text) >= limit:
        raise ValueError("draft exceeds limit")
    fp = _fingerprint(text, included)
    if fp in set(rejected):
        raise ValueError("draft was rejected; not re-proposed unchanged")
    return {"text": text, "chars": len(text), "limit": limit,
            "status": "draft", "approved": False,
            "patterns": included, "fingerprint": fp}


def _fingerprint(text, patterns):
    return hashlib.sha256(
        (text + "\0" + ",".join(sorted(patterns))).encode()).hexdigest()


def reject_draft(draft):
    """Fingerprint to pass as rejected= so it is never re-proposed."""
    return draft.get("fingerprint") or _fingerprint(
        draft.get("text", ""), draft.get("patterns") or [])


def approve_draft(draft, owner_secret):
    """Record explicit owner approval, HMAC-bound with a secret only
    the owner holds (never stored in the draft)."""
    if not str(owner_secret or ""):
        raise ValueError("owner secret required")
    if not isinstance(draft, dict) or draft.get("status") != "draft" \
            or not draft.get("text") or not draft.get("patterns") \
            or draft.get("fingerprint") != _fingerprint(
                draft["text"], draft["patterns"]):
        raise ValueError("not a valid compiled draft")
    sig = hmac.new(str(owner_secret).encode(),
                   draft["fingerprint"].encode(), hashlib.sha256).hexdigest()
    return {**draft, "status": "approved", "approved": True,
            "approved_by": "owner", "approval_sig": sig}


def pre_answer_checklist(approved, reply, known_facts=(), owner_secret=""):
    """Silent deterministic check before answering. No model call.
    Only approved instructions shape the check; a draft is ignored."""
    issues = []
    text = str(reply or "")
    valid = isinstance(approved, dict) and approved.get("approved") is True \
        and approved.get("approved_by") == "owner" and bool(owner_secret) \
        and approved.get("fingerprint") == _fingerprint(
            approved.get("text", ""), approved.get("patterns") or []) \
        and hmac.compare_digest(
            str(approved.get("approval_sig") or ""),
            hmac.new(str(owner_secret).encode(),
                     str(approved.get("fingerprint")).encode(),
                     hashlib.sha256).hexdigest())
    cats = set(approved.get("patterns") or []) if valid else set()
    if "too_verbose" in cats and len(text) > 600:
        issues.append("too_verbose: reply over 600 chars")
    if "made_repeat" in cats:
        low = text.lower()
        for fact in known_facts:
            f = str(fact).strip().lower()
            if f and f in low and "?" in text:
                issues.append("made_repeat: asks about a known fact")
    if "wrong" in cats and re.search(
            r"\b(definitely|certainly|guaranteed)\b", text, re.I) \
            and "UNVERIFIED" not in text:
        issues.append("wrong: certainty claim without evidence marker")
    if "asked_needlessly" in cats and text.rstrip().endswith("?") \
            and re.search(r"\b(shall i|should i|want me to)\b", text, re.I):
        issues.append("asked_needlessly: permission question")
    unchecked = sorted(cats - {"too_verbose", "made_repeat", "wrong",
                               "asked_needlessly"})
    return {"ok": not issues and not unchecked, "issues": issues,
            "checklist": sorted(cats), "unchecked": unchecked,
            "model_calls": 0}
