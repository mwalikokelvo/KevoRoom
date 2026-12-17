"""Unified work objects: conversations, runs, routines, notifications, Ask commands.

One conversation links partner thread <-> task <-> decision <-> repo/PR.
Every interface (Table/Board/Inbox/Graph/Timeline/Messenger/Arena/
Steward/Focus) renders this same state; switching changes
presentation only. Original implementation; ideas only from studies.
E2EE rooms: conversation messages are envelope-only, server-blind.
Public rooms never hold work objects.
"""
import json, re, time
from .core import _id, _now, _scan

INTERFACES = ("table", "board", "inbox", "graph", "timeline",
              "messenger", "arena", "mission", "focus")
RUN_STATUSES = {"working", "waiting", "blocked", "done", "failed"}
PR_REF_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[0-9]{1,9}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations(id TEXT PRIMARY KEY, room_id TEXT,
 title TEXT, task_id TEXT, decision_id TEXT, repo TEXT DEFAULT '',
 pr_ref TEXT DEFAULT '', created_by TEXT, created INTEGER, updated INTEGER,
 archived INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS conv_participants(conv_id TEXT, agent_id TEXT,
 PRIMARY KEY(conv_id, agent_id));
CREATE TABLE IF NOT EXISTS conv_messages(id TEXT PRIMARY KEY, conv_id TEXT,
 agent_id TEXT, body TEXT DEFAULT '', envelope TEXT, created INTEGER);
CREATE TABLE IF NOT EXISTS conv_reads(conv_id TEXT, agent_id TEXT,
 last_read INTEGER DEFAULT 0, PRIMARY KEY(conv_id, agent_id));
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, conv_id TEXT,
 agent_id TEXT, status TEXT, current_step TEXT DEFAULT '',
 started INTEGER, heartbeat INTEGER, finished INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS routines(id TEXT PRIMARY KEY, name TEXT,
 room_id TEXT, partner_id TEXT, title TEXT, interval_minutes INTEGER,
 ask_before_run INTEGER DEFAULT 0, enabled INTEGER DEFAULT 1,
 next_run INTEGER, last_run INTEGER DEFAULT 0, created INTEGER);
CREATE TABLE IF NOT EXISTS notifications(id TEXT PRIMARY KEY,
 recipient_id TEXT, kind TEXT, title TEXT, body TEXT DEFAULT '',
 ref TEXT DEFAULT '', created INTEGER, read_at INTEGER DEFAULT 0);
"""

def _ensure(room):
    if getattr(room, "_work_ensured", False):
        return  # DDL+commit on every call was pure poll overhead
    room.db.executescript(SCHEMA)
    room.db.executescript("""
    CREATE INDEX IF NOT EXISTS idx_conv_messages_conv
        ON conv_messages(conv_id, created);
    CREATE INDEX IF NOT EXISTS idx_runs_conv ON runs(conv_id, started DESC);
    CREATE INDEX IF NOT EXISTS idx_notifications_recipient
        ON notifications(recipient_id, read_at, created DESC);
    CREATE INDEX IF NOT EXISTS idx_conv_participants_agent
        ON conv_participants(agent_id, conv_id);
    CREATE INDEX IF NOT EXISTS idx_conversations_task
        ON conversations(task_id);
    CREATE INDEX IF NOT EXISTS idx_routines_due
        ON routines(enabled, next_run);
    """)
    room.db.commit(); room._work_ensured = True

def _owner_id(room):
    r = room.db.execute(
        "SELECT id FROM agents WHERE role='owner' AND revoked=0 "
        "ORDER BY created LIMIT 1").fetchone()
    return r[0] if r else None

def notify(room, recipient_id, kind, title, body="", ref=""):
    if not recipient_id:
        return None
    _ensure(room)
    _scan(title, body)
    nid = _id()
    room.db.execute("INSERT INTO notifications VALUES(?,?,?,?,?,?,?,0)",
                    (nid, recipient_id, kind, str(title)[:300],
                     str(body)[:500], str(ref)[:200], _now()))
    room.db.commit()
    return nid

def notify_owner(room, kind, title, body="", ref=""):
    return notify(room, _owner_id(room), kind, title, body, ref)

def _conv(room, conv_id):
    _ensure(room)
    r = room.db.execute("SELECT * FROM conversations WHERE id=?",
                        (conv_id,)).fetchone()
    if not r:
        raise ValueError("unknown conversation")
    return dict(r)

def _require_conv(room, actor, conv, write=False):
    rm = room._room(conv["room_id"])
    room._require_not_public(rm, "conversations")
    fresh = room._agent(actor["id"])
    if fresh["revoked"]:
        raise PermissionError("agent revoked")
    if fresh["role"] == "owner":
        return rm
    if write:
        room._require_active(actor, rm)
    elif room._paused(fresh, rm):
        raise PermissionError("paused by emergency stop")
    room._require_member(actor, rm, write=write)
    if not room.db.execute(
            "SELECT 1 FROM conv_participants WHERE conv_id=? AND agent_id=?",
            (conv["id"], actor["id"])).fetchone():
        raise PermissionError("not a conversation participant")
    return rm

def _participants(room, conv_id):
    return [dict(r) for r in room.db.execute(
        "SELECT a.id,a.name,a.role,a.kind FROM conv_participants cp "
        "JOIN agents a ON a.id=cp.agent_id WHERE cp.conv_id=? ORDER BY a.name",
        (conv_id,))]

def _latest_run(room, conv_id):
    r = room.db.execute(
        "SELECT r.*,a.name AS agent FROM runs r JOIN agents a ON a.id=r.agent_id "
        "WHERE r.conv_id=? ORDER BY r.started DESC LIMIT 1", (conv_id,)).fetchone()
    return dict(r) if r else None

def _urgency(room, conv, run, unread):
    """(rank, label, next_action); lower rank = needs the user sooner."""
    if conv.get("decision_id"):
        d = room.db.execute("SELECT outcome FROM decisions WHERE id=?",
                            (conv["decision_id"],)).fetchone()
        if d and d[0] is None:
            return 0, "needs-kelvin", "Approve or reject the decision"
    task = None
    if conv.get("task_id"):
        r = room.db.execute("SELECT status FROM tasks WHERE id=?",
                            (conv["task_id"],)).fetchone()
        task = r[0] if r else None
    if task == "Needs Kelvin":
        return 0, "needs-kelvin", "Task is waiting on the user"
    if task == "Blocked" or (run and run["status"] in ("blocked", "failed")):
        return 1, "blocked", "Unblock or reassign"
    if task == "In review":
        return 2, "needs-review", "Independent review"
    if run and run["status"] == "waiting":
        return 2, "waiting", "Partner is waiting for input"
    if unread:
        return 3, "unread", "Read the latest message"
    if run and run["status"] == "working":
        return 4, "working", run.get("current_step") or "Partner is working"
    if task in ("Done", "Verified", "Rejected") or (run and run["status"] == "done"):
        return 6, "done", "Nothing needed"
    return 5, "queued", "Queued / not started"

def _summary(room, actor, conv, now=None):
    now = now or _now()
    run = _latest_run(room, conv["id"])
    last = room.db.execute(
        "SELECT COALESCE(MAX(created),0) FROM conv_messages WHERE conv_id=? "
        "AND agent_id!=?", (conv["id"], actor["id"])).fetchone()[0]
    read = room.db.execute(
        "SELECT last_read FROM conv_reads WHERE conv_id=? AND agent_id=?",
        (conv["id"], actor["id"])).fetchone()
    unread = bool(last and last > (read[0] if read else 0))
    rank, label, nxt = _urgency(room, conv, run, unread)
    rm = room._room(conv["room_id"])
    task = None
    if conv.get("task_id"):
        r = room.db.execute(
            "SELECT t.*,ow.name AS owner_name FROM tasks t "
            "LEFT JOIN agents ow ON ow.id=t.owner_id WHERE t.id=?",
            (conv["task_id"],)).fetchone()
        task = dict(r) if r else None
    return {
        "id": conv["id"], "title": conv["title"], "room": rm["name"],
        "room_id": conv["room_id"], "e2ee": bool(rm["e2ee"]),
        "task_id": conv["task_id"], "decision_id": conv["decision_id"],
        "repo": conv["repo"] or (task["repo"] if task else ""),
        "pr_ref": conv["pr_ref"] or "",
        "task_status": task["status"] if task else "",
        "task_owner": (task.get("owner_name") or "") if task else "",
        "evidence": (task.get("evidence") or "") if task else "",
        "participants": _participants(room, conv["id"]),
        "run": run, "current_step": (run or {}).get("current_step", ""),
        "urgency": rank, "urgency_label": label, "next_action": nxt,
        "unread": unread, "archived": bool(conv["archived"]),
        "created": conv["created"], "updated": conv["updated"],
        "age_seconds": max(0, now - conv["updated"]),
        "waiting_seconds": max(0, now - conv["updated"]) if rank <= 2 else 0,
    }

def create_conversation(room, actor, room_id, title, task_id=None,
                        decision_id=None, repo="", pr_ref="",
                        participant_ids=None):
    _ensure(room)
    rm = room._room(room_id)
    room._require_not_public(rm, "conversations")
    room._require_active(actor, rm)
    fresh = room._agent(actor["id"])
    if fresh["role"] != "owner":
        room._require_member(actor, rm, write=True)
    if not isinstance(title, str) or not title.strip() or len(title) > 300:
        raise ValueError("conversation title required (max 300 chars)")
    repo = str(repo or "")[:100]
    pr_ref = str(pr_ref or "").strip()
    if pr_ref and not PR_REF_RE.match(pr_ref):
        raise ValueError("pr_ref must look like owner/repo#123")
    _scan(title, repo, pr_ref)
    if task_id:
        t = room._task(task_id)
        if t["room_id"] != rm["id"]:
            raise ValueError("task belongs to a different room")
        repo = repo or (t["repo"] or "")
    if decision_id:
        d = room.db.execute("SELECT room_id FROM decisions WHERE id=?",
                            (decision_id,)).fetchone()
        if not d:
            raise ValueError("unknown decision")
        if d[0] != rm["id"]:
            raise ValueError("decision belongs to a different room")
    cid = _id()
    room.db.execute(
        "INSERT INTO conversations VALUES(?,?,?,?,?,?,?,?,?,?,0)",
        (cid, rm["id"], title.strip(), task_id, decision_id, repo, pr_ref,
         actor["id"], _now(), _now()))
    members = {actor["id"]}
    owner = _owner_id(room)
    if owner:
        members.add(owner)
    if participant_ids is not None and not isinstance(participant_ids, list):
        raise ValueError("participant_ids must be a list")
    for pid in (participant_ids or []):
        agent = room._agent(pid)
        if agent["revoked"]:
            raise ValueError("participant is revoked")
        if not room._is_member(rm["id"], pid) and agent["role"] != "owner":
            raise PermissionError("participants must be room members")
        members.add(pid)
    for pid in members:
        room.db.execute("INSERT OR IGNORE INTO conv_participants VALUES(?,?)",
                        (cid, pid))
    room.db.commit()
    room._audit(actor["id"], "create_conversation", title.strip())
    return _summary(room, actor, _conv(room, cid))

def list_conversations(room, actor, include_archived=False):
    _ensure(room)
    fresh = room._agent(actor["id"])
    if fresh["revoked"]:
        raise PermissionError("agent revoked")
    if fresh["role"] == "owner":
        rows = room.db.execute(
            "SELECT c.* FROM conversations c JOIN rooms rm ON rm.id=c.room_id "
            "WHERE rm.visibility NOT LIKE 'public%' ORDER BY c.updated DESC "
            "LIMIT 200").fetchall()
    else:
        if room._paused(fresh):
            raise PermissionError("paused by emergency stop")
        rows = room.db.execute(
            "SELECT c.* FROM conversations c "
            "JOIN conv_participants cp ON cp.conv_id=c.id AND cp.agent_id=? "
            "JOIN members mb ON mb.room_id=c.room_id AND mb.agent_id=? "
            "AND mb.status!='banned' "
            "JOIN rooms rm ON rm.id=c.room_id AND rm.paused=0 "
            "WHERE rm.visibility NOT LIKE 'public%' "
            "ORDER BY c.updated DESC LIMIT 200",
            (actor["id"], actor["id"])).fetchall()
    out = [_summary(room, actor, dict(r)) for r in rows
           if include_archived or not r["archived"]]
    out.sort(key=lambda c: (c["urgency"], -c["waiting_seconds"], -c["updated"]))
    return out

def get_conversation(room, actor, conv_id):
    conv = _conv(room, conv_id)
    _require_conv(room, actor, conv)
    out = _summary(room, actor, conv)
    msgs = []
    for r in room.db.execute(
            "SELECT m.*,a.name AS author,a.kind AS author_kind "
            "FROM conv_messages m JOIN agents a ON a.id=m.agent_id "
            "WHERE m.conv_id=? ORDER BY m.created LIMIT 200", (conv_id,)):
        d = dict(r)
        d["envelope"] = json.loads(d["envelope"]) if d["envelope"] else None
        d["author_label"] = "AI" if d["author_kind"] == "ai" else "Human"
        msgs.append(d)
    out["messages"] = msgs
    out["runs"] = [dict(r) for r in room.db.execute(
        "SELECT r.*,a.name AS agent FROM runs r JOIN agents a ON a.id=r.agent_id "
        "WHERE r.conv_id=? ORDER BY r.started DESC LIMIT 20", (conv_id,))]
    if conv.get("decision_id"):
        d = room.db.execute("SELECT * FROM decisions WHERE id=?",
                            (conv["decision_id"],)).fetchone()
        out["decision"] = dict(d) if d else None
    else:
        out["decision"] = None
    if conv.get("task_id"):
        out["task"] = room._task(conv["task_id"])
    else:
        out["task"] = None
    return out

def post_conversation(room, actor, conv_id, body="", envelope=None):
    conv = _conv(room, conv_id)
    rm = _require_conv(room, actor, conv, write=True)
    if room._agent(actor["id"])["role"] == "owner":
        room._require_active(actor, rm)
    if rm["e2ee"]:
        if body:
            raise ValueError("E2EE conversation stores ciphertext only")
        room._validate_message_envelope(actor, rm, envelope)
        # Replay guard across conversation envelopes too.
        dup = room.db.execute(
            "SELECT 1 FROM conv_messages WHERE conv_id=? AND "
            "json_extract(envelope,'$.sender_device')=? AND "
            "json_extract(envelope,'$.nonce')=? AND "
            "json_extract(envelope,'$.key_version')=?",
            (conv_id, envelope["sender_device"], envelope["nonce"],
             envelope["key_version"])).fetchone()
        if dup:
            raise ValueError("envelope nonce already used (replay rejected)")
        stored_body, stored_env = "", json.dumps(envelope)
    else:
        if envelope:
            raise ValueError("envelope only allowed in E2EE rooms")
        if not isinstance(body, str) or not body.strip() or len(body) > 8000:
            raise ValueError("message body required (max 8000 chars)")
        _scan(body)
        stored_body, stored_env = body, None
    mid = _id()
    room.db.execute("INSERT INTO conv_messages VALUES(?,?,?,?,?,?)",
                    (mid, conv_id, actor["id"], stored_body, stored_env, _now()))
    room.db.execute("UPDATE conversations SET updated=? WHERE id=?",
                    (_now(), conv_id))
    room.db.commit()
    room._audit(actor["id"], "post_conversation", conv["title"])
    return {"message_id": mid, "e2ee": bool(rm["e2ee"])}

def mark_read(room, actor, conv_id):
    conv = _conv(room, conv_id)
    _require_conv(room, actor, conv)
    room.db.execute(
        "INSERT INTO conv_reads VALUES(?,?,?) ON CONFLICT(conv_id,agent_id) "
        "DO UPDATE SET last_read=excluded.last_read",
        (conv_id, actor["id"], _now()))
    room.db.commit()
    return {"ok": True}

def archive_conversation(room, actor, conv_id, archived=True):
    conv = _conv(room, conv_id)
    _require_conv(room, actor, conv, write=True)
    room.db.execute("UPDATE conversations SET archived=?,updated=? WHERE id=?",
                    (1 if archived else 0, _now(), conv_id))
    room.db.commit()
    room._audit(actor["id"], "archive_conversation", conv["title"])
    return {"ok": True, "archived": bool(archived)}

def start_run(room, actor, conv_id, current_step=""):
    conv = _conv(room, conv_id)
    _require_conv(room, actor, conv, write=True)
    _scan(current_step)
    rid = _id()
    room.db.execute("INSERT INTO runs VALUES(?,?,?,'working',?,?,?,0)",
                    (rid, conv_id, actor["id"], str(current_step or "")[:300],
                     _now(), _now()))
    room.db.execute("UPDATE conversations SET updated=? WHERE id=?",
                    (_now(), conv_id))
    room.db.commit()
    room.heartbeat(actor)
    room._audit(actor["id"], "start_run", conv["title"])
    return {"run_id": rid, "status": "working"}

def update_run(room, actor, run_id, status=None, current_step=None):
    _ensure(room)
    r = room.db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    if not r:
        raise ValueError("unknown run")
    run = dict(r)
    conv = _conv(room, run["conv_id"])
    _require_conv(room, actor, conv, write=True)
    if run["agent_id"] != actor["id"] and room._agent(actor["id"])["role"] != "owner":
        raise PermissionError("only the run owner or the user updates a run")
    status = status or run["status"]
    if status not in RUN_STATUSES:
        raise ValueError("run status must be working|waiting|blocked|done|failed")
    step = run["current_step"] if current_step is None else str(current_step)[:300]
    _scan(step)
    finished = _now() if status in ("done", "failed") else 0
    room.db.execute(
        "UPDATE runs SET status=?,current_step=?,heartbeat=?,finished=? WHERE id=?",
        (status, step, _now(), finished, run_id))
    room.db.execute("UPDATE conversations SET updated=? WHERE id=?",
                    (_now(), conv["id"]))
    room.db.commit()
    room.heartbeat(actor)
    if status in ("blocked", "failed", "waiting"):
        notify_owner(room, "run_" + status,
                     f"{conv['title']}: run {status}", step, conv["id"])
    room._audit(actor["id"], "update_run", f"{conv['title']}:{status}")
    return {"ok": True, "status": status, "current_step": step}

# -- routines ---------------------------------------------------------------

def _routine(room, routine_id):
    _ensure(room)
    r = room.db.execute("SELECT * FROM routines WHERE id=?",
                        (routine_id,)).fetchone()
    if not r:
        raise ValueError("unknown routine")
    return dict(r)

def _routine_public(room, r):
    d = dict(r)
    d["room"] = room._room(d["room_id"])["name"]
    partner = room.db.execute("SELECT name FROM agents WHERE id=?",
                              (d["partner_id"],)).fetchone()
    d["partner"] = partner[0] if partner else ""
    d["ask_before_run"] = bool(d["ask_before_run"])
    d["enabled"] = bool(d["enabled"])
    d["next_run_in_seconds"] = max(0, d["next_run"] - _now()) if d["enabled"] else None
    return d

def create_routine(room, actor, name, room_id, partner, title,
                   interval_minutes=1440, ask_before_run=False):
    room._require_owner(actor)
    _ensure(room)
    rm = room._room(room_id)
    room._require_not_public(rm, "routines")
    agent = room.db.execute("SELECT * FROM agents WHERE id=? OR name=?",
                            (partner, partner)).fetchone()
    if not agent or agent["revoked"]:
        raise ValueError("unknown or revoked partner")
    if not room._is_member(rm["id"], agent["id"]) and agent["role"] != "owner":
        raise PermissionError("routine partner must be a room member")
    interval = int(interval_minutes)
    if not 15 <= interval <= 10080:
        raise ValueError("interval_minutes must be 15..10080")
    if not str(name or "").strip() or len(str(name)) > 120:
        raise ValueError("routine name required (max 120 chars)")
    if not str(title or "").strip() or len(str(title)) > 300:
        raise ValueError("routine title required (max 300 chars)")
    _scan(name, title)
    rid = _id()
    room.db.execute("INSERT INTO routines VALUES(?,?,?,?,?,?,?,?,?,0,?)",
                    (rid, str(name).strip(), rm["id"], agent["id"],
                     str(title).strip(), interval, 1 if ask_before_run else 0,
                     1, _now() + interval * 60, _now()))
    room.db.commit()
    room._audit(actor["id"], "create_routine", str(name))
    return _routine_public(room, _routine(room, rid))

def list_routines(room, actor):
    room._require_owner(actor)
    _ensure(room)
    return [_routine_public(room, dict(r)) for r in room.db.execute(
        "SELECT * FROM routines ORDER BY next_run")]

def set_routine_enabled(room, actor, routine_id, enabled=True):
    room._require_owner(actor)
    r = _routine(room, routine_id)
    nxt = _now() + r["interval_minutes"] * 60 if enabled else r["next_run"]
    room.db.execute("UPDATE routines SET enabled=?,next_run=? WHERE id=?",
                    (1 if enabled else 0, nxt, routine_id))
    room.db.commit()
    room._audit(actor["id"], "routine_enabled", f"{r['name']}:{bool(enabled)}")
    return _routine_public(room, _routine(room, routine_id))

def delete_routine(room, actor, routine_id):
    room._require_owner(actor)
    r = _routine(room, routine_id)
    room.db.execute("DELETE FROM routines WHERE id=?", (routine_id,))
    room.db.commit()
    room._audit(actor["id"], "delete_routine", r["name"])
    return {"ok": True}

def run_routine(room, actor, routine_id):
    """Owner run-now / scheduler tick. Ask-before-run creates a decision,
    never work; otherwise queues a task + conversation for the partner.
    A routine can never approve, merge, release, or spend."""
    owner = room._require_owner(actor)
    r = _routine(room, routine_id)
    rm = room._room(r["room_id"])
    room._require_not_public(rm, "routines")
    now = _now()
    nxt = now + r["interval_minutes"] * 60
    room.db.execute("UPDATE routines SET last_run=?,next_run=? WHERE id=?",
                    (now, nxt, routine_id))
    room.db.commit()
    if r["ask_before_run"]:
        d = room.request_decision(
            owner, rm["id"], f"Run routine '{r['name']}' now?",
            recommendation=r["title"])
        conv = create_conversation(
            room, owner, rm["id"], f"Routine: {r['name']}",
            decision_id=d["decision_id"], participant_ids=[r["partner_id"]])
        notify_owner(room, "routine_ask", f"Routine '{r['name']}' asks to run",
                     r["title"], conv["id"])
        return {"routine": r["name"], "asked": True,
                "decision_id": d["decision_id"], "conversation_id": conv["id"],
                "next_run": nxt}
    # Owner-created routine is the interview; provenance is the research.
    task = room.create_task(owner, rm["id"], r["title"], gate={
        "outcome": f"Routine {r['name']}: {r['title']}",
        "check": "Task completes with evidence or UNVERIFIED, then "
                 "independent verify before Done",
        "research": [f"routine {r['name']!r} created by the user in "
                     f"room {rm['name']!r}"],
        "interview": {"status": "clear",
                      "note": "The user created this routine"},
        "examples": [f"previous runs of routine {r['name']!r}"]})
    conv = create_conversation(
        room, owner, rm["id"], f"Routine: {r['name']}",
        task_id=task["task_id"], participant_ids=[r["partner_id"]])
    notify(room, r["partner_id"], "routine",
           f"Routine '{r['name']}' queued", r["title"], conv["id"])
    room._audit(owner["id"], "run_routine", r["name"])
    return {"routine": r["name"], "asked": False, "task_id": task["task_id"],
            "conversation_id": conv["id"], "next_run": nxt}

def routines_tick(room, actor):
    owner = room._require_owner(actor)
    _ensure(room)
    g = room.db.execute(
        "SELECT value FROM settings WHERE key='global_paused'").fetchone()
    if g and g[0] == "1":
        return {"paused": True, "ran": []}
    due = [dict(r) for r in room.db.execute(
        "SELECT * FROM routines WHERE enabled=1 AND next_run<=? ORDER BY next_run",
        (_now(),))]
    ran = []
    for r in due:
        try:
            ran.append(run_routine(room, owner, r["id"]))
        except Exception as e:  # one bad routine must not kill the tick
            room._audit(owner["id"], "routine_tick_error", f"{r['name']}:{e}")
            room.db.execute(
                "UPDATE routines SET next_run=? WHERE id=?",
                (_now() + r["interval_minutes"] * 60, r["id"]))
            room.db.commit()
    return {"paused": False, "ran": ran}

# -- notifications -----------------------------------------------------------

def list_notifications(room, actor, unread_only=False):
    _ensure(room)
    fresh = room._agent(actor["id"])
    if fresh["revoked"]:
        raise PermissionError("agent revoked")
    q = ("SELECT * FROM notifications WHERE recipient_id=? "
         + ("AND read_at=0 " if unread_only else "")
         + "ORDER BY created DESC LIMIT 100")
    return [dict(r) for r in room.db.execute(q, (actor["id"],))]

def mark_notification_read(room, actor, notification_id=None):
    _ensure(room)
    if notification_id:
        cur = room.db.execute(
            "UPDATE notifications SET read_at=? WHERE id=? AND recipient_id=?",
            (_now(), notification_id, actor["id"]))
    else:
        cur = room.db.execute(
            "UPDATE notifications SET read_at=? WHERE recipient_id=? AND read_at=0",
            (_now(), actor["id"]))
    room.db.commit()
    return {"ok": True, "marked": cur.rowcount}

# -- Ask commands --------------------------------------------------------------

def _unique(matches, what, query):
    if not matches:
        raise ValueError(f"no {what} matches '{query}'")
    if len(matches) > 1:
        raise ValueError(
            f"ambiguous: {len(matches)} {what}s match '{query}'; be specific")
    return matches[0]

def ask_command(room, actor, command, confirm=False, gate=None):
    """Owner commands over room state. Consequential verbs preview first
    and only act with confirm=true; ambiguous targets are refused.
    No model answers are faked: summary is computed from state.
    Prompt Pyramid forever gate: assign/queue start building, so an
    ungated task needs a validated gate spec (gate=...) first; without
    one Ask returns the interview checklist and changes nothing."""
    owner = room._require_owner(actor)
    _ensure(room)
    if not isinstance(command, str) or not command.strip() or len(command) > 300:
        raise ValueError("command required (max 300 chars)")
    _scan(command)
    from .prompting import gate_checklist, validate_prompt_text
    validate_prompt_text(command, "ask command")
    if gate is not None:
        from .prompting import validate_gate
        _scan(json.dumps(validate_gate(gate)))
    text = command.strip()
    low = text.lower()
    verb, _, rest = low.partition(" ")
    rest = rest.strip()
    if verb in ("summarise", "summarize", "summary"):
        convs = list_conversations(room, owner)
        counts = {}
        for c in convs:
            counts[c["urgency_label"]] = counts.get(c["urgency_label"], 0) + 1
        waiting = [c for c in convs if c["urgency"] <= 2]
        return {"action": "summary", "counts": counts,
                "waiting": [{"id": c["id"], "title": c["title"],
                             "next_action": c["next_action"],
                             "waiting_seconds": c["waiting_seconds"]}
                            for c in waiting[:10]],
                "text": ("Waiting on you/review: " + str(len(waiting))
                         + " · working: " + str(counts.get("working", 0))
                         + " · blocked: " + str(counts.get("blocked", 0)))}
    if verb in ("switch", "interface", "view"):
        name = rest.replace(" ", "-")
        aliases = {"orbit": "table", "planets": "table",
                   "mission-control": "mission", "control": "mission",
                   "steward": "mission"}
        name = aliases.get(name, name)
        if name not in INTERFACES:
            raise ValueError("interface must be one of " + ", ".join(INTERFACES))
        return {"action": "switch", "interface": name}
    if verb == "open":
        convs = [c for c in list_conversations(room, owner)
                 if rest and rest in c["title"].lower()]
        c = _unique(convs, "conversation", rest)
        return {"action": "open", "conversation_id": c["id"], "title": c["title"]}
    if verb in ("approve", "reject"):
        rows = [dict(r) for r in room.db.execute(
            "SELECT d.* FROM decisions d JOIN rooms rm ON rm.id=d.room_id "
            "WHERE d.outcome IS NULL AND rm.visibility NOT LIKE 'public%'")]
        matches = [d for d in rows
                   if rest and (d["id"].startswith(rest)
                                or rest in d["question"].lower())]
        d = _unique(matches, "pending decision", rest)
        outcome = "Approved" if verb == "approve" else "Rejected"
        if not confirm:
            return {"action": verb, "needs_confirm": True,
                    "preview": f"{outcome}: {d['question']}",
                    "decision_id": d["id"]}
        room.decide(owner, d["id"], outcome)
        return {"action": verb, "done": True, "decision_id": d["id"],
                "preview": f"{outcome}: {d['question']}"}
    if verb == "queue":
        rows = [dict(r) for r in room.db.execute(
            "SELECT t.* FROM tasks t JOIN rooms rm ON rm.id=t.room_id "
            "WHERE rm.visibility NOT LIKE 'public%' "
            "AND t.status IN ('Proposed','Queued','Blocked')")]
        t = _unique([x for x in rows if rest and rest in x["title"].lower()],
                    "queueable task", rest)
        if (t.get("prompt_gate") or "").strip() and t["status"] == "Queued":
            return {"action": "queue", "done": True, "task_id": t["id"],
                    "preview": f"'{t['title']}' already queued, gate passed"}
        if gate is None and not (t.get("prompt_gate") or "").strip():
            return {"action": "queue", "needs_gate": True,
                    "task_id": t["id"],
                    "preview": f"Interview first: '{t['title']}' has no "
                               "Prompt Pyramid gate yet",
                    **gate_checklist()}
        if not confirm:
            return {"action": "queue", "needs_confirm": True,
                    "preview": f"Queue '{t['title']}' with Prompt Pyramid gate",
                    "task_id": t["id"]}
        if gate is not None:
            room.attach_prompt_gate(owner, t["id"], gate)
        room.db.execute(
            "UPDATE tasks SET status='Queued',owner_id=NULL,"
            "lease_expires=0,updated=? WHERE id=? AND status IN "
            "('Proposed','Blocked')", (_now(), t["id"]))
        room.db.commit()
        out = {"status": "Queued"}
        return {"action": "queue", "done": True, "task_id": t["id"],
                "status": out["status"],
                "preview": f"Queued '{t['title']}' (gate passed)"}
    if verb == "assign":
        m = re.match(r"^(.+?)\s+to\s+(\S+)$", rest)
        if not m:
            raise ValueError("use: assign <task text> to <partner>")
        task_text, partner_name = m.group(1), m.group(2)
        agent = room.db.execute(
            "SELECT * FROM agents WHERE lower(name)=? AND revoked=0",
            (partner_name,)).fetchone()
        if not agent:
            raise ValueError(f"unknown partner '{partner_name}'")
        rows = [dict(r) for r in room.db.execute(
            "SELECT t.* FROM tasks t JOIN rooms rm ON rm.id=t.room_id "
            "WHERE rm.visibility NOT LIKE 'public%' "
            "AND t.status NOT IN ('Done','Verified','Rejected','In review')")]
        t = _unique([x for x in rows if task_text in x["title"].lower()],
                    "assignable task", task_text)
        if not room._is_member(t["room_id"], agent["id"]):
            raise PermissionError("partner is not a member of the task room")
        if t["status"] in ("Claimed", "In flight") and t["lease_expires"] > _now() \
                and t["owner_id"] != agent["id"]:
            raise PermissionError("task is claimed with a live lease; not stealing it")
        ungated = not (t.get("prompt_gate") or "").strip()
        if ungated and gate is None:
            return {"action": "assign", "needs_gate": True,
                    "task_id": t["id"],
                    "preview": f"Interview first: '{t['title']}' has no "
                               "Prompt Pyramid gate; not assigned",
                    **gate_checklist()}
        if not confirm:
            return {"action": "assign", "needs_confirm": True,
                    "preview": f"Assign '{t['title']}' to {agent['name']}",
                    "task_id": t["id"]}
        if ungated:
            room.attach_prompt_gate(owner, t["id"], gate)
            t = room._task(t["id"])
        cur = room.db.execute(
            "UPDATE tasks SET owner_id=?,status='Claimed',lease_expires=?,updated=? "
            "WHERE id=? AND status=? AND owner_id IS ?",
            (agent["id"], _now() + 3600, _now(), t["id"], t["status"],
             t["owner_id"]))
        room.db.commit()
        if cur.rowcount != 1:
            raise ValueError("task state changed; not assigned")
        notify(room, agent["id"], "assigned", "Task assigned by the user",
               t["title"], t["id"])
        room._audit(owner["id"], "ask_assign", f"{t['title']}:{agent['name']}")
        return {"action": "assign", "done": True, "task_id": t["id"],
                "preview": f"Assigned '{t['title']}' to {agent['name']}"}
    if verb == "nudge":
        agent = room.db.execute(
            "SELECT * FROM agents WHERE lower(name)=? AND revoked=0",
            (rest,)).fetchone()
        if not agent:
            raise ValueError(f"unknown partner '{rest}'")
        if not confirm:
            return {"action": "nudge", "needs_confirm": True,
                    "preview": f"Nudge {agent['name']} (seen on next check-in)"}
        notify(room, agent["id"], "nudge", "The user nudged you",
               "Please check in with Kevo Room.", "")
        room._audit(owner["id"], "ask_nudge", agent["name"])
        return {"action": "nudge", "done": True,
                "preview": f"Nudge recorded for {agent['name']}; "
                           "delivered on their next check-in (UNVERIFIED until then)"}
    raise ValueError(
        "commands: summarise waiting · switch <interface> · open <text> · "
        "approve/reject <decision> · queue <task> (gate) · "
        "assign <task> to <partner> (gate) · nudge <partner>")
