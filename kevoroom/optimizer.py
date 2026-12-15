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

# -- remainder: overnight runner, canonical source, held proposals, audit --
import hashlib, json, time, uuid
from datetime import datetime

_SECRET = [
    (re.compile(r"(?i)\b(bearer)\s+\S+"), r"\1 [redacted]"),
    (re.compile(r"(?i)([\w-]*(?:api[_-]?key|token|secret|password|passwd|private[_-]?key|cookie|session|auth|credential)[\w-]*)\s*(?:[:=]|\bis\b)\s*\S+"),
     r"\1=[redacted]"),
    (re.compile(r"(?i)https?://\S*(?:webhook|token|secret|key)\S*"), "[redacted-url]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"), "[redacted]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[redacted]"),
    (re.compile(r"\b(ghp|gho|github_pat|sk|xox[baprs])[-_][A-Za-z0-9_\-]{8,}"),
     "[redacted]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[redacted-email]"),
    (re.compile(r"(?i)\b[0-9a-f]{32,}\b"), "[redacted]"),
]

def redact(text):
    out = str(text or "")
    for pat, repl in _SECRET:
        out = pat.sub(repl, out)
    return out

def _ensure(room):
    room.db.execute(
        "CREATE TABLE IF NOT EXISTS optimizer_runs("
        "id TEXT PRIMARY KEY, started INTEGER, sources INTEGER,"
        " proposals INTEGER, held INTEGER, ready_safe INTEGER, note TEXT)")
    room.db.execute(
        "CREATE TABLE IF NOT EXISTS optimizer_proposals("
        "id TEXT PRIMARY KEY, fingerprint TEXT UNIQUE, run_id TEXT,"
        " file TEXT, line INTEGER, old TEXT, new TEXT, kind TEXT,"
        " cls TEXT, reason TEXT, diff TEXT, status TEXT,"
        " created INTEGER, decided INTEGER, decided_by TEXT)")
    room.db.execute(
        "CREATE TABLE IF NOT EXISTS optimizer_audit("
        "id TEXT PRIMARY KEY, at INTEGER, actor TEXT, action TEXT,"
        " proposal_id TEXT, detail TEXT)")
    room.db.commit()

def _audit(room, actor_id, action, proposal_id, detail):
    room.db.execute("INSERT INTO optimizer_audit VALUES(?,?,?,?,?,?)",
                    (uuid.uuid4().hex[:16], int(time.time()), actor_id,
                     action, proposal_id or "", redact(detail)[:500]))

def canonical_from_corrections(corrections, min_count=3):
    """Corrections-mining patterns (3+ chats) -> canonical {key: value}.
    Accepts {key,value,count} dicts or 'key: value' rule strings."""
    if corrections is not None and not isinstance(corrections, (list, tuple)):
        raise ValueError("corrections must be a list")
    out = {}
    for c in corrections or []:
        if isinstance(c, dict):
            if int(c.get("count", min_count)) >= min_count and c.get("key"):
                out[str(c["key"]).strip()] = str(c.get("value", "")).strip()
        elif isinstance(c, str) and min_count <= 1:
            m = re.match(r"\s*([\w][\w -]{0,60}?)\s*[:=]\s*(.+)$", c)
            if m:
                out[m.group(1).strip()] = m.group(2).strip()
    return {k: v for k, v in out.items() if k and v and "\n" not in k+v and "\r" not in k+v}

def canonical_from_registry(room, actor):
    """Canonical values from correction rules in the registry store."""
    room._require_active(actor)
    from .registry import _ensure as _reg_ensure, list_rules
    _reg_ensure(room)
    rules = [r["rule"] for r in list_rules(room, actor)["rules"]]
    return canonical_from_corrections(rules, min_count=1)

def overnight_run(room, actor, sources, canonical=None, safe_keys=(),
                  today="", corrections=None):
    """Scheduled overnight review. Sources are read-only inputs
    ({name, text}); this writes proposals + audit only, never source
    files, and never applies anything -- approval class held, safe
    class ready for one-tap approval. Deduplicated by fingerprint."""
    room._require_owner(actor); _ensure(room)
    if not isinstance(sources, list) or not sources:
        raise ValueError("sources must be a non-empty list")
    if len(sources) > 100:
        raise ValueError("too many sources (max 100)")
    canon = dict(canonical_from_corrections(corrections))
    canon.update(canonical_from_registry(room, actor))  # owner rule wins
    if canonical:
        if not isinstance(canonical, dict):
            raise ValueError("canonical must be an object")
        for k, v in canonical.items():
            k, v = str(k).strip(), str(v).strip()
            if not k or not v or "\n" in k + v or "\r" in k + v:
                raise ValueError("canonical keys/values must be single-line, non-empty")
            canon[k] = v
    today = today or datetime.now().strftime("%Y-%m-%d")
    for src in sources:  # validate all before any insert (no partial run)
        if not isinstance(src, dict) or not isinstance(src.get("text"), str):
            raise ValueError("each source needs name and text")
        if len(src["text"]) > 500_000:
            raise ValueError("source too large")
    run_id = uuid.uuid4().hex[:16]
    created = held = ready = 0
    for src in sources:
        name = str(src.get("name") or "source")[:200]
        text = src["text"]
        for p in review(name, text, canonical=canon, safe_keys=safe_keys,
                        today=today):
            cls = classify(p["kind"])  # re-derived, never trusted
            fp = hashlib.sha256(
                f"{name}\0{p['line']}\0{p['old']}\0{p['new']}".encode()
            ).hexdigest()
            if room.db.execute(
                    "SELECT 1 FROM optimizer_proposals WHERE fingerprint=?",
                    (fp,)).fetchone():
                continue
            pid = uuid.uuid4().hex[:16]
            status = "held" if cls == "approval" else "ready_safe"
            room.db.execute(
                "INSERT INTO optimizer_proposals VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, fp, run_id, redact(name), p["line"], redact(p["old"]),
                 redact(p["new"]), p["kind"], cls, redact(p["reason"]),
                 redact(p["diff"]), status, int(time.time()), 0, ""))
            _audit(room, actor["id"], "proposal_" + status, pid,
                   f"{name}:{p['line']} {p['reason']}")
            created += 1
            held += status == "held"; ready += status == "ready_safe"
    room.db.execute("INSERT INTO optimizer_runs VALUES(?,?,?,?,?,?,?)",
                    (run_id, int(time.time()), len(sources), created,
                     held, ready, "proposals only; sources untouched"))
    _audit(room, actor["id"], "overnight_run", "",
           f"sources={len(sources)} proposals={created} held={held} ready_safe={ready}")
    room.db.commit()
    room._audit(actor["id"], "optimizer_run", f"{created} proposals, {held} held")
    return {"run_id": run_id, "sources": len(sources), "proposals": created,
            "held": held, "ready_safe": ready, "applied": 0,
            "canonical_keys": sorted(canon)}

def list_proposals(room, actor, status=None):
    room._require_owner(actor); _ensure(room)
    rows = room.db.execute(
        "SELECT * FROM optimizer_proposals ORDER BY created DESC, line")
    out = [dict(r) for r in rows
           if status is None or r["status"] == status]
    return {"proposals": out, "held": sum(p["status"] == "held" for p in out)}

def decide_proposal(room, actor, proposal_id, approve=True):
    """Owner decision on a held/ready proposal. Approving records the
    decision and returns the exact patch to apply in the source repo;
    KevoRoom never edits bot instruction files itself."""
    room._require_owner(actor); _ensure(room)
    if not isinstance(approve, bool):
        raise ValueError("approve must be a boolean")
    row = room.db.execute("SELECT * FROM optimizer_proposals WHERE id=?",
                          (proposal_id,)).fetchone()
    if not row:
        raise ValueError("unknown proposal")
    if row["status"] not in ("held", "ready_safe"):
        raise ValueError(f"proposal already {row['status']}")
    status = "approved" if approve else "rejected"
    room.db.execute(
        "UPDATE optimizer_proposals SET status=?,decided=?,decided_by=? WHERE id=?",
        (status, int(time.time()), actor["id"], proposal_id))
    _audit(room, actor["id"], "proposal_" + status, proposal_id,
           f"{row['file']}:{row['line']} {row['reason']}")
    room.db.commit()
    room._audit(actor["id"], "optimizer_decide", f"{proposal_id}:{status}")
    return {"id": proposal_id, "status": status, "applied": False,
            "patch": row["diff"] if approve else "",
            "note": "apply in source repo via branch + PR; redacted lines are not exact"}

def list_audit(room, actor, limit=100):
    room._require_owner(actor); _ensure(room)
    limit = max(1, min(int(limit), 500))
    return {"audit": [dict(r) for r in room.db.execute(
        "SELECT * FROM optimizer_audit ORDER BY at DESC LIMIT ?", (limit,))]}

def should_run(last_started, now=None, hour=2):
    """Due once per day at/after `hour` local, if not already run today."""
    now = now or datetime.now()
    if now.hour < hour:
        return False
    if not last_started:
        return True
    last = datetime.fromtimestamp(last_started)
    return last.date() < now.date()

def optimizer_tick(room, actor, sources, **kw):
    """Scheduler entry: runs overnight_run only when due."""
    room._require_owner(actor); _ensure(room)
    row = room.db.execute(
        "SELECT MAX(started) FROM optimizer_runs").fetchone()
    if not should_run(row[0] if row else None):
        return {"ran": False, "reason": "not due"}
    return {"ran": True, **overnight_run(room, actor, sources, **kw)}
