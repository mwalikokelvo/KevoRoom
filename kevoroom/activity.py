"""Live agent-activity views: the mission-control pattern behind the PWA.

Pattern identified from Kelvin's screenshot cues (Ask, New view,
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
    "Needs Kelvin": ("waiting", "waiting on Kelvin"),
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
            "state": "waiting", "reason": "decision waiting on Kelvin",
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
    # Waiting longest first (the human's queue), then working, blocked, done.
    order = {"waiting": 0, "blocked": 1, "working": 2, "done": 3}
    items.sort(key=lambda x: (order[x["state"]], -x["age_seconds"]))
    return items


def parse_ask(query):
    """Ask syntax: activity:waiting repo:AnF room:ops agent:codex free text."""
    if query is None:
        query = ""
    if not isinstance(query, str) or len(query) > 300:
        raise ValueError("ask query must be text (max 300 chars)")
    filters = {"state": "", "repo": "", "room": "", "agent": "", "text": ""}
    words = []
    for token in re.findall(r'\S+:"[^"]*"|\S+', query):
        m = re.match(r'^(activity|state|repo|room|agent):"?([^"]+)"?$', token, re.I)
        if m:
            key = "state" if m.group(1).lower() in ("activity", "state") else m.group(1).lower()
            filters[key] = m.group(2).strip().lower()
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
        "SELECT id,name,query,created,updated FROM saved_views "
        "WHERE owner_id=? ORDER BY name", (owner["id"],))]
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
