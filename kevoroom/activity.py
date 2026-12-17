"""Live agent-activity views: the mission-control pattern behind the PWA.

Pattern identified from the user's screenshot cues (Ask, New view,
activity:waiting, repos, elapsed timers): an agent activity console where
every partner session/task is a row in a live view, filterable by state
(waiting / working / blocked / done), repo, room and agent, with saved
views and an Ask command bar. Original implementation over Kevo Room
state; no third-party code or assets.
"""
import re, time

STATES = ("waiting", "working", "blocked", "done")
_TASK_STATE = {
    "Proposed": ("waiting", "proposed, not queued yet"),
    "Queued": ("waiting", "queued, unclaimed"),
    "Needs Kelvin": ("waiting", "waiting on the user"),
    "In review": ("waiting", "waiting for review"),
    "Claimed": ("working", "claimed"),
    "In flight": ("working", "in flight"),
    "Blocked": ("blocked", "blocked"),
    "Verified": ("done", "verified"),
    "Done": ("done", "done"),
    "Rejected": ("done", "rejected"),
}


def _ensure(room):
    room.db.execute(
        "CREATE TABLE IF NOT EXISTS saved_views("
        "id TEXT PRIMARY KEY, owner_id TEXT, name TEXT, query TEXT, "
        "created INTEGER, updated INTEGER, UNIQUE(owner_id, name))")
    cols = {r[1] for r in room.db.execute("PRAGMA table_info(saved_views)")}
    for col in ("pinned", "is_default"):
        if col not in cols:
            room.db.execute(
                f"ALTER TABLE saved_views ADD COLUMN {col} INTEGER DEFAULT 0")
    room.db.commit()


def _age(now, epoch):
    return max(0, now - int(epoch or now))


def activity_items(room, now=None, actor=None):
    """All live activity rows (owner dashboard scope: non-public rooms)."""
    now = int(now or time.time())
    items = []
    for r in room.db.execute(
            "SELECT t.*, rm.name AS room, ow.name AS owner_name FROM tasks t "
            "JOIN rooms rm ON rm.id=t.room_id "
            "LEFT JOIN agents ow ON ow.id=t.owner_id "
            "WHERE rm.visibility NOT LIKE 'public%' "
            "ORDER BY CASE WHEN t.status IN ('Verified','Done','Rejected') THEN 1 ELSE 0 END, t.updated DESC LIMIT 200"):
        state, reason = _TASK_STATE.get(r["status"], ("waiting", r["status"]))
        items.append({
            "id": r["id"], "kind": "task", "title": r["title"],
            "state": state, "reason": reason, "status": r["status"],
            "room": r["room"], "repo": r["repo"] or "",
            "agent": r["owner_name"] or "", "at": r["updated"],
            "age_seconds": _age(now, r["updated"]),
            "lease_expires": r["lease_expires"] or 0,
        })
    for r in room.db.execute(
            "SELECT d.*, rm.name AS room FROM decisions d "
            "JOIN rooms rm ON rm.id=d.room_id "
            "WHERE d.outcome IS NULL AND rm.visibility NOT LIKE 'public%' "
            "ORDER BY d.created LIMIT 100"):
        items.append({
            "id": r["id"], "kind": "decision", "title": r["question"],
            "state": "waiting", "reason": "decision waiting on the user",
            "status": "Needs Kelvin", "room": r["room"], "repo": "",
            "agent": "", "at": r["created"],
            "age_seconds": _age(now, r["created"]), "lease_expires": 0,
        })
    stale_ids = {a["id"] for a in room.stale_agents()}
    for p in room.presence(actor):
        if p["role"] == "owner":
            continue
        if p["revoked"]:
            state, reason = "done", "revoked"
        elif p["paused"]:
            state, reason = "blocked", "paused by emergency stop"
        elif p["id"] in stale_ids:
            state, reason = "waiting", "stale: no check-in in window"
        elif p.get("current_claim"):
            state, reason = "working", "working on " + str(p["current_claim"])
        elif p.get("online"):
            state, reason = "waiting", "online, idle"
        else:
            state, reason = "waiting", "offline"
        items.append({
            "id": p["id"], "kind": "agent", "title": p["name"],
            "state": state, "reason": reason, "status": p["role"],
            "room": "", "repo": "", "agent": p["name"],
            "at": p.get("last_heartbeat") or now,
            "age_seconds": _age(now, p.get("last_heartbeat") or now),
            "lease_expires": 0,
        })
    # Enrich with conversation/run truth when work objects exist.
    try:
        from .work import _ensure as _ensure_work
        _ensure_work(room)
        conv_by_task = {}
        for r in room.db.execute(
                "SELECT c.id,c.task_id,c.decision_id FROM conversations c "
                "WHERE c.archived=0"):
            if r["task_id"]:
                conv_by_task[r["task_id"]] = r["id"]
        step_by_conv = {}
        # Board conversations only (<=200 task rows): all unarchived
        # conversations could also blow SQLite's variable limit and
        # silently lose enrichment via the except below.
        wanted = sorted({conv_by_task[i["id"]] for i in items
                         if i["id"] in conv_by_task})
        if wanted:  # was: every run ever, on every dashboard poll
            marks = ",".join("?" * len(wanted))
            for r in room.db.execute(
                    "SELECT conv_id,current_step,status FROM runs "
                    f"WHERE conv_id IN ({marks}) ORDER BY started DESC",
                    wanted):
                step_by_conv.setdefault(r["conv_id"],
                                        (r["current_step"], r["status"]))
        for item in items:
            cid = conv_by_task.get(item["id"], "")
            item["conversation_id"] = cid
            step, run_status = step_by_conv.get(cid, ("", ""))
            item["current_step"] = step
            item["run_status"] = run_status
    except Exception:
        for item in items:
            item.setdefault("conversation_id", "")
            item.setdefault("current_step", "")
            item.setdefault("run_status", "")
    _NEXT = {"waiting": "Waiting — longest first", "blocked": "Unblock",
             "working": "Partner working", "done": "Nothing needed"}
    for item in items:
        item["next_action"] = item.get("current_step") or _NEXT[item["state"]]
        item["urgency"] = {"waiting": 0, "blocked": 1, "working": 2,
                           "done": 3}[item["state"]]
        if item["status"] == "Needs Kelvin":
            item["urgency"] = -1
            item["next_action"] = "Decide / answer the user's ask"
    # Waiting longest first (the human's queue), then working, blocked, done.
    order = {"waiting": 0, "blocked": 1, "working": 2, "done": 3}
    items.sort(key=lambda x: (x["urgency"], -x["age_seconds"]))
    return items


def parse_ask(query):
    """Ask syntax: activity:waiting repo:AnF room:ops agent:codex free text."""
    if query is None:
        query = ""
    if not isinstance(query, str) or len(query) > 300:
        raise ValueError("ask query must be text (max 300 chars)")
    filters = {"state": "", "repo": "", "room": "", "agent": "", "kind": "", "age_min": 0, "text": ""}
    words = []
    for token in re.findall(r'\S+:"[^"]*"|\S+', query):
        m = re.match(r'^(activity|state|repo|room|agent|kind|age):"?([^"]+)"?$', token, re.I)
        if m:
            key = "state" if m.group(1).lower() in ("activity", "state") else m.group(1).lower()
            value = m.group(2).strip().lower()
            if key == "age":
                am = re.match(r"^>(\d+)(m|h|d)$", value)
                if not am:
                    raise ValueError("age filter looks like age:>20m, age:>2h, age:>1d")
                filters["age_min"] = int(am.group(1)) * {"m": 60, "h": 3600, "d": 86400}[am.group(2)]
            else:
                filters[key] = value
        else:
            words.append(token)
    if filters["state"] and filters["state"] not in STATES:
        raise ValueError("activity state must be waiting, working, blocked, or done")
    filters["text"] = " ".join(words).lower()
    return filters


def ask(room, actor, query=""):
    room._require_owner(actor)
    from .core import _scan
    _scan(query if isinstance(query, str) else "")
    filters = parse_ask(query)
    items = activity_items(room, actor=actor)
    def keep(item):
        if filters["state"] and item["state"] != filters["state"]:
            return False
        for key in ("repo", "room", "agent"):
            if filters[key] and filters[key] not in str(item[key]).lower():
                return False
        if filters.get("kind") and item["kind"] != filters["kind"]:
            return False
        if filters.get("age_min") and item["age_seconds"] < filters["age_min"]:
            return False
        if filters["text"]:
            hay = " ".join(str(item[k]) for k in
                           ("title", "reason", "status", "room", "repo", "agent")).lower()
            if filters["text"] not in hay:
                return False
        return True
    matched = [i for i in items if keep(i)]
    counts = {s: sum(1 for i in items if i["state"] == s) for s in STATES}
    lanes = {}
    for item in matched:
        lane = item["repo"] or item["room"] or "partners"
        lanes.setdefault(lane, []).append(item)
    return {"query": query or "", "filters": filters, "counts": counts,
            "items": matched[:100], "total": len(matched),
            "repo_lanes": [{"repo": k, "items": v[:25], "total": len(v)}
                           for k, v in sorted(lanes.items())],
            "generated_at": int(time.time())}


def list_views(room, actor):
    owner = room._require_owner(actor)
    _ensure(room)
    views = [dict(r) for r in room.db.execute(
        "SELECT id,name,query,created,updated,pinned,is_default FROM saved_views "
        "WHERE owner_id=? ORDER BY pinned DESC, is_default DESC, name",
        (owner["id"],))]
    for v in views:  # corrupt/legacy rows must never break the PWA
        v["name"] = v["name"] if isinstance(v["name"], str) and v["name"] else "view"
        v["query"] = v["query"] if isinstance(v["query"], str) else ""
    return views


def save_view(room, actor, name, query):
    owner = room._require_owner(actor)
    from .core import _id, _now, _scan
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise ValueError("view name required (max 80 chars)")
    query = query or ""
    parse_ask(query)  # validate syntax before saving
    _scan(name, query)
    _ensure(room)
    now = _now()
    existing = room.db.execute(
        "SELECT id FROM saved_views WHERE owner_id=? AND name=?",
        (owner["id"], name.strip())).fetchone()
    if existing:
        room.db.execute("UPDATE saved_views SET query=?,updated=? WHERE id=?",
                        (query, now, existing["id"]))
        view_id = existing["id"]
    else:
        view_id = _id()
        room.db.execute(
            "INSERT INTO saved_views(id,owner_id,name,query,created,updated) "
            "VALUES(?,?,?,?,?,?)", (view_id, owner["id"], name.strip(), query, now, now))
    room.db.commit()
    room._audit(owner["id"], "save_view", name.strip())
    return {"id": view_id, "name": name.strip(), "query": query}


def delete_view(room, actor, view_id):
    owner = room._require_owner(actor)
    _ensure(room)
    cur = room.db.execute("DELETE FROM saved_views WHERE id=? AND owner_id=?",
                          (view_id, owner["id"]))
    room.db.commit()
    if not cur.rowcount:
        raise ValueError("unknown view")
    room._audit(owner["id"], "delete_view", str(view_id))
    return {"ok": True}


def set_view_flags(room, actor, view_id, pinned=None, is_default=None):
    owner = room._require_owner(actor)
    _ensure(room)
    row = room.db.execute(
        "SELECT * FROM saved_views WHERE id=? AND owner_id=?",
        (view_id, owner["id"])).fetchone()
    if not row:
        raise ValueError("unknown view")
    if is_default:
        room.db.execute(
            "UPDATE saved_views SET is_default=0 WHERE owner_id=?", (owner["id"],))
    room.db.execute(
        "UPDATE saved_views SET pinned=?,is_default=?,updated=? WHERE id=?",
        (row["pinned"] if pinned is None else (1 if pinned else 0),
         row["is_default"] if is_default is None else (1 if is_default else 0),
         int(time.time()), view_id))
    room.db.commit()
    room._audit(owner["id"], "set_view_flags", row["name"])
    return [v for v in list_views(room, actor) if v["id"] == view_id][0]
