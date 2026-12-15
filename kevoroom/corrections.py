"""Local corrections-mining, guardrails scan, originality proof.

Dec 15 completeness-audit slices. Deterministic, no model call, no
network, nothing stored: callers own persistence and approval.
Secret/PII findings report kind+line only, never the matched text,
reusing the optimizer redaction patterns as the single source.
"""
import difflib, re
from .optimizer import redact

_MARKERS = [
    (re.compile(r"(?i)\b(?:no|actually|correction)[:,]?\s+(.{4,120})"), "correction"),
    (re.compile(r"(?i)\b(?:don'?t|do not|never)\s+(.{4,120})"), "never"),
    (re.compile(r"(?i)\b(?:always|please always)\s+(.{4,120})"), "always"),
    (re.compile(r"(?i)\b(too (?:long|short|verbose|slow|formal|casual))\b"), "style"),
]
_STOP = re.compile(r"[.!?\n].*$")

def _norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", "", s.lower())).strip()

def mine_corrections(texts, min_count=3):
    """Count correction patterns across distinct texts (local heuristics).

    Returns [{pattern, kind, count}] for patterns in >= min_count texts,
    redacted, sorted by count desc. A pattern repeated inside one text
    counts once, so one rant cannot mint a rule."""
    if not isinstance(texts, (list, tuple)) or min_count < 1:
        raise ValueError("texts must be a list and min_count >= 1")
    counts, kinds = {}, {}
    for text in texts:
        seen = set()
        for pat, kind in _MARKERS:
            for m in pat.finditer(str(text or "")):
                phrase = _STOP.sub("", redact(m.group(1))).strip()
                key = _norm(phrase)
                if len(key) >= 4 and "redacted" not in key and key not in seen:
                    seen.add(key)
                    counts[key] = counts.get(key, 0) + 1
                    kinds[key] = kind
    return [{"pattern": redact(k), "kind": kinds[k], "count": n}
            for k, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
            if n >= min_count]

_KINDS = [
    ("bearer_token", re.compile(r"(?i)\bbearer\s+\S+")),
    ("secret_assignment", re.compile(
        r"(?i)[\w-]*(?:api[_-]?key|token|secret|password|passwd|"
        r"private[_-]?key|cookie|session|credential)[\w-]*\s*(?:[:=]|\bis\b)\s*\S+")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+")),
    ("cloud_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("known_token_prefix", re.compile(r"\b(?:ghp|gho|github_pat|sk|xox[baprs])[-_][A-Za-z0-9_\-]{8,}")),
    ("email", re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")),
    ("long_hex", re.compile(r"(?i)\b[0-9a-f]{32,}\b")),
    ("phone", re.compile(r"(?<!\d)(?:\+\d{1,3}[\s-]?)?(?:\(\d{3}\)|\d{3})[\s-]\d{3}[\s-]\d{4}(?!\d)")),
]

def scan_guardrails(text):
    """Pre/post secret+PII scan. Findings are kind+line only (never echo);
    verdict block on any secret kind, warn on PII-only, else pass.
    Regex scanning is not proof of cleanliness (encoded/split secrets)."""
    findings = []
    for i, line in enumerate(str(text or "").splitlines(), 1):
        for kind, pat in _KINDS:
            if pat.search(line):
                findings.append({"kind": kind, "line": i})
    secret = any(f["kind"] not in ("email", "phone") for f in findings)
    return {"verdict": "block" if secret else "warn" if findings else "pass",
            "findings": findings, "redacted": _KINDS[7][1].sub("[redacted-phone]", redact(text))}

def check_against_original(original, candidate, threshold=0.85):
    """Clean-room proof: candidate must not be a near-copy of an original.
    Returns similarity scores only; neither text is stored or echoed."""
    a, b = _norm(str(original or "")), _norm(str(candidate or ""))
    if not a or not b:
        raise ValueError("original and candidate must be non-empty")
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    ta, tb = set(a.split()), set(b.split())
    overlap = len(ta & tb) / max(1, min(len(ta), len(tb)))
    score = round(max(ratio, overlap), 4)
    return {"similarity": score, "threshold": threshold,
            "verdict": "too_close" if score >= threshold else "pass"}
