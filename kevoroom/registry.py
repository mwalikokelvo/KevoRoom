"""Capability registry + harvest loop.

One index of everything learned/queued/built/proven/failed/rejected across
the user's apps, so a study never stays stranded in an old report. Smart
allocation: shared core built once, each app ships only its slice; when a
capability found earlier gains a good use elsewhere, harvest re-checks all
four apps. Evidence is mandatory for proven/failed/rejected; anything not
verified on a real device stays marked in the evidence text as UNVERIFIED.
Ideas only from competitors; no third-party code, art or text is stored.
"""
import json, re, time, uuid

STATUSES = {"learned", "queued", "built", "proven", "failed", "rejected"}
APPS = {"AnF", "AnFBooks", "AnFSpanish", "KevoRoom", "shared"}
_EVIDENCE_REQUIRED = {"proven", "failed", "rejected"}


def _ensure(room):
    room.db.execute(
        "CREATE TABLE IF NOT EXISTS capabilities("
        "id TEXT PRIMARY KEY, capability TEXT UNIQUE, source TEXT, status TEXT,"
        " evidence TEXT, allocation TEXT, reuse_candidates TEXT,"
        " next_action TEXT, owner TEXT, created INTEGER, updated INTEGER)")
    room.db.execute(
        "CREATE TABLE IF NOT EXISTS correction_rules("
        "id TEXT PRIMARY KEY, rule TEXT UNIQUE, source TEXT,"
        " created INTEGER, updated INTEGER)")
    cols = {r[1] for r in room.db.execute("PRAGMA table_info(capabilities)")}
    if "prompt_gate" not in cols:
        room.db.execute(
            "ALTER TABLE capabilities ADD COLUMN prompt_gate TEXT DEFAULT ''")
    room.db.commit()


def _scan(*texts):
    from .core import _scan as scan
    scan(*texts)


def _norm(name):
    return re.sub(r"[^a-z0-9]+", " ", str(name).lower()).strip()


def _str_list(value, field):
    if value is None:
        return []
    if not isinstance(value, (list, tuple)) or not all(
            isinstance(x, str) for x in value):
        raise ValueError(f"{field} must be a list of strings")
    return list(dict.fromkeys(value))


def _validate(status, allocation, evidence):
    if status not in STATUSES:
        raise ValueError(f"status must be one of {sorted(STATUSES)}")
    alloc = _str_list(allocation, "allocation")
    bad = [a for a in alloc if a not in APPS]
    if bad:
        raise ValueError(f"unknown allocation {bad}; use {sorted(APPS)}")
    if status in _EVIDENCE_REQUIRED and not str(evidence or "").strip():
        raise ValueError(f"status {status} requires evidence (or UNVERIFIED note)")
    return alloc


def _str(value, field, required=False):
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    return value


def _find(room, capability):
    key = _norm(capability)
    for r in room.db.execute("SELECT * FROM capabilities"):
        if _norm(r["capability"]) == key:
            return r
    return None


def _row(r):
    d = dict(r)
    d["allocation"] = json.loads(d["allocation"] or "[]")
    d["reuse_candidates"] = json.loads(d["reuse_candidates"] or "[]")
    try:
        d["prompt_gate"] = json.loads(d["prompt_gate"]) \
            if (d.get("prompt_gate") or "").strip() else None
    except (TypeError, ValueError):
        d["prompt_gate"] = None
    return d


# Prompt Pyramid forever gate: queued/built means building, so the gate
# spec must be validated and stored. learned is intake (interview may
# still be owed); proven/failed/rejected keep the evidence rule.
_GATE_REQUIRED = {"queued", "built"}


def _gate_for(status, gate, stored=None, title=""):
    """Return gate JSON to store, or raise if building without a gate."""
    if gate is not None:
        from .prompting import validate_gate
        normalized = json.dumps(validate_gate(gate, title))
        _scan(normalized)
        return normalized
    if status in _GATE_REQUIRED and not (stored or "").strip():
        raise ValueError(
            f"status {status} is building: Prompt Pyramid gate required "
            "(outcome + pass/fail check + research evidence + interview "
            "+ real examples; PROMPTING.md) — keep it learned until "
            "the interview is done")
    return stored or ""


def registry_add(room, actor, capability, source="", status="learned",
                 evidence="", allocation=None, reuse_candidates=None,
                 next_action="", owner="", gate=None):
    """Owner writes; idempotent upsert by capability name."""
    room._require_owner(actor); _ensure(room)
    capability = _str(capability, "capability", required=True).strip()
    if not capability or not _norm(capability):
        raise ValueError("capability required with searchable text")
    source = _str(source, "source"); evidence = _str(evidence, "evidence")
    next_action = _str(next_action, "next_action"); owner = _str(owner, "owner")
    reuse = _str_list(reuse_candidates, "reuse_candidates")
    _scan(capability, source, evidence, next_action, owner, *reuse)
    now = int(time.time())
    existing = _find(room, capability)
    if existing:
        cur = _row(existing)
        source = source or cur["source"]; evidence = evidence or cur["evidence"]
        next_action = next_action or cur["next_action"]; owner = owner or cur["owner"]
        # Validate against merged evidence/allocation so re-running a seed
        # import on proven/failed/rejected entries does not demand evidence
        # that is already stored.
        alloc = _validate(status, allocation, evidence) or cur["allocation"]
        reuse = reuse or cur["reuse_candidates"]
        prompt_gate = _gate_for(status, gate, existing["prompt_gate"],
                                capability)
        room.db.execute(
            "UPDATE capabilities SET source=?,status=?,evidence=?,allocation=?,"
            "reuse_candidates=?,next_action=?,owner=?,updated=?,prompt_gate=? "
            "WHERE id=?",
            (source, status, evidence, json.dumps(alloc), json.dumps(reuse),
             next_action, owner, now, prompt_gate, existing["id"]))
        cid = existing["id"]
    else:
        alloc = _validate(status, allocation, evidence)
        prompt_gate = _gate_for(status, gate, "", capability)
        cid = uuid.uuid4().hex[:16]
        room.db.execute(
            "INSERT INTO capabilities(id,capability,source,status,evidence,"
            "allocation,reuse_candidates,next_action,owner,created,updated,"
            "prompt_gate) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (cid, capability, source, status, evidence, json.dumps(alloc),
             json.dumps(reuse), next_action, owner, now, now, prompt_gate))
    room.db.commit()
    room._audit(actor["id"], "registry_add", capability[:200])
    return _row(room.db.execute(
        "SELECT * FROM capabilities WHERE id=?", (cid,)).fetchone())


def registry_list(room, actor, status=None, app=None, query=""):
    room._require_active(actor); _ensure(room)
    if status is not None and status not in STATUSES:
        raise ValueError(f"status must be one of {sorted(STATUSES)}")
    if app is not None and app not in APPS:
        raise ValueError(f"app must be one of {sorted(APPS)}")
    if query and not _norm(query):
        raise ValueError("query has no searchable text")
    rows = [_row(r) for r in room.db.execute(
        "SELECT * FROM capabilities ORDER BY updated DESC")]
    if status:
        rows = [r for r in rows if r["status"] == status]
    if app:
        rows = [r for r in rows if app in r["allocation"]]
    if query:
        q = _norm(query)
        rows = [r for r in rows if q in _norm(
            r["capability"] + " " + (r["source"] or "") + " " + (r["evidence"] or ""))]
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"capabilities": rows, "counts": counts, "total": len(rows)}


def registry_update(room, actor, capability, status=None, evidence=None,
                    allocation=None, next_action=None, owner=None, gate=None):
    room._require_owner(actor); _ensure(room)
    capability = _str(capability, "capability", required=True)
    if evidence is not None:
        evidence = _str(evidence, "evidence")
    if next_action is not None:
        next_action = _str(next_action, "next_action")
    if owner is not None:
        owner = _str(owner, "owner")
    r = _find(room, capability)
    if not r:
        raise ValueError("unknown capability")
    cur = _row(r)
    status = status or cur["status"]
    evidence = cur["evidence"] if evidence is None else evidence
    alloc = _validate(status, cur["allocation"] if allocation is None else allocation,
                      evidence)
    _scan(evidence, next_action or "", owner or "")
    prompt_gate = _gate_for(status, gate, r["prompt_gate"], capability)
    room.db.execute(
        "UPDATE capabilities SET status=?,evidence=?,allocation=?,next_action=?,"
        "owner=?,updated=?,prompt_gate=? WHERE id=?",
        (status, evidence, json.dumps(alloc),
         cur["next_action"] if next_action is None else next_action,
         cur["owner"] if owner is None else owner, int(time.time()),
         prompt_gate, cur["id"]))
    room.db.commit()
    room._audit(actor["id"], "registry_update", f"{capability[:150]} -> {status}")
    return _row(room.db.execute(
        "SELECT * FROM capabilities WHERE id=?", (cur["id"],)).fetchone())


def harvest_check(room, actor, source, candidates):
    """After a study/PR: check every candidate against all four apps.

    New candidates land as `learned` with an explicit per-app verdict still
    owed (next_action); exact normalized duplicates are flagged instead of
    duplicated. Returns the checklist so nothing is silently skipped.
    The whole batch is pre-validated before anything is written.
    """
    room._require_owner(actor); _ensure(room)
    source = _str(source, "source")
    _scan(source)
    if not isinstance(candidates, (list, tuple)) or not candidates:
        raise ValueError("candidates must be a non-empty list of strings or objects")
    prepared = []
    for cand in candidates:
        if isinstance(cand, str):
            cand = {"capability": cand}
        if not isinstance(cand, dict):
            raise ValueError("each candidate must be a string or object")
        name = _str(cand.get("capability", ""), "capability", required=True).strip()
        if not name or not _norm(name):
            raise ValueError("candidate missing capability; never silently skip")
        for field in ("source", "evidence", "next_action", "owner"):
            if field in cand:
                _str(cand[field], field)
        status = cand.get("status", "learned")
        dup = _find(room, name)
        _validate(status, cand.get("allocation"),
                  cand.get("evidence", "") or (dup["evidence"] if dup else ""))
        # Forever gate, pre-validated with the batch: a candidate headed
        # for queued/built needs its gate spec in the candidate itself
        # (or already stored); learned intake stays interview-owed.
        _gate_for(status, cand.get("gate"),
                  dup["prompt_gate"] if dup else "", name)
        reuse = _str_list(cand.get("reuse_candidates"), "reuse_candidates")
        _scan(name, cand.get("source", ""), cand.get("evidence", ""),
              cand.get("next_action", ""), cand.get("owner", ""), *reuse)
        prepared.append((name, cand, status))
    existing = [_row(r) for r in room.db.execute("SELECT * FROM capabilities")]
    by_norm = {_norm(r["capability"]): r for r in existing}
    results = []
    for name, cand, status in prepared:
        dup = by_norm.get(_norm(name))
        if dup:
            result = {"capability": name, "action": "already-registered",
                      "existing_status": dup["status"],
                      "allocation": dup["allocation"],
                      "check_apps": sorted(APPS - {"shared"})}
            if cand.get("gate") is not None:
                entry = registry_update(
                    room, actor, dup["capability"], status=status,
                    evidence=cand.get("evidence") or None,
                    gate=cand["gate"])
                by_norm[_norm(name)] = entry
                result["existing_status"] = entry["status"]
                result["prompt_gate"] = "passed"
            results.append(result)
            continue
        entry = registry_add(
            room, actor, name, source=source or cand.get("source", ""),
            status=status,
            evidence=cand.get("evidence", ""),
            allocation=cand.get("allocation"),
            reuse_candidates=cand.get("reuse_candidates"),
            next_action=cand.get("next_action",
                                 "harvest verdict per app: AnF/AnFBooks/AnFSpanish/KevoRoom/shared or reject with reason"),
            owner=cand.get("owner", ""), gate=cand.get("gate"))
        by_norm[_norm(name)] = entry
        results.append({"capability": name, "action": f"registered-{status}",
                        "allocation": entry["allocation"],
                        "check_apps": sorted(APPS - {"shared"})})
    room._audit(actor["id"], "harvest_check", f"{source[:120]}: {len(results)}")
    return {"source": source, "results": results,
            "rule": "smart allocation: shared core once, each app only its slice; "
                    "reject with evidence, never silently skip"}


def registry_audit(room, actor, stale_days=7):
    """Weekly audit: stranded, stale, duplicates, failures, counts."""
    room._require_active(actor); _ensure(room)
    if int(stale_days) < 0:
        raise ValueError("stale_days must be >= 0")
    now = int(time.time()); stale_before = now - int(stale_days) * 86400
    rows = [_row(r) for r in room.db.execute(
        "SELECT * FROM capabilities ORDER BY updated ASC")]
    stranded = [r["capability"] for r in rows
                if r["status"] == "learned" and r["updated"] < stale_before]
    stale_queued = [r["capability"] for r in rows
                    if r["status"] == "queued" and r["updated"] < stale_before]
    no_next = [r["capability"] for r in rows
               if r["status"] in ("learned", "queued") and not (r["next_action"] or "").strip()]
    seen, duplicates = {}, []
    for r in rows:
        key = _norm(r["capability"])
        if key in seen:
            duplicates.append(r["capability"])
        seen[key] = r["capability"]
    counts, by_app = {}, {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
        for a in r["allocation"]:
            by_app[a] = by_app.get(a, 0) + 1
    return {"total": len(rows), "counts": counts, "by_app": by_app,
            "stranded_learned": stranded, "stale_queued": stale_queued,
            "missing_next_action": no_next, "duplicates": duplicates,
            "failures": [r["capability"] for r in rows if r["status"] == "failed"],
            "rejected": [r["capability"] for r in rows if r["status"] == "rejected"],
            "stale_days": int(stale_days)}


def add_rule(room, actor, rule, source=""):
    """Corrections-as-rules: the user's correction saved once, applied everywhere."""
    room._require_owner(actor); _ensure(room)
    rule = _str(rule, "rule", required=True).strip()
    source = _str(source, "source")
    if not rule or not _norm(rule):
        raise ValueError("rule required with searchable text")
    _scan(rule, source)
    now = int(time.time())
    existing = None
    for r in room.db.execute("SELECT * FROM correction_rules"):
        if _norm(r["rule"]) == _norm(rule):
            existing = r; break
    if existing:
        room.db.execute("UPDATE correction_rules SET source=?,updated=? WHERE id=?",
                        (source or existing["source"], now, existing["id"]))
        rid = existing["id"]
    else:
        rid = uuid.uuid4().hex[:16]
        room.db.execute("INSERT INTO correction_rules VALUES(?,?,?,?,?)",
                        (rid, rule, source, now, now))
    room.db.commit()
    room._audit(actor["id"], "add_rule", rule[:200])
    return dict(room.db.execute(
        "SELECT * FROM correction_rules WHERE id=?", (rid,)).fetchone())


def list_rules(room, actor):
    room._require_active(actor); _ensure(room)
    return {"rules": [dict(r) for r in room.db.execute(
        "SELECT * FROM correction_rules ORDER BY updated DESC")]}
