"""Cross-agent review requests + typed session steering.

Original implementation; patterns only from public studies of
multi-session agent tools (request a review from another agent,
steer a named session). No code or look copied.

Review: requester asks a *different* agent to review a subject
reference (task/PR/branch id). Lifecycle is
requested -> acknowledged -> done|declined. A request still
unacknowledged past its ack deadline derives an escalated item in
the needs-you attention queue (attention.py); nothing is mutated
by that derivation.

Steering: the owner sends a typed message to a named session of a
named agent. Mode is queue (after the current step), steer
(adjust current work) or interrupt (stop the current step first).
It is a stored record for that session to pick up -- never a shell
or arbitrary command, and nothing here executes it. Live delivery
to a running session stays UNVERIFIED.

E2EE rooms are body-blind: free-text title/note/body is refused
there, only metadata (subject/session ref, mode, who) is stored.
That metadata is a plaintext channel: subject_ref/session_ref are
stored server-side in clear even in E2EE rooms, so a ref must be
an opaque id (task/PR/branch/session), never content or a secret.
Public rooms grant neither, checked again at ack/close time, so
converting a room public freezes its pending reviews/steers.

Membership is rechecked fresh on every list/ack/close, not only
at creation: a banned member, or one whose member row is gone
(removed, including by public->private conversion), immediately
loses title/body access and ack/close authority. Deliberate
exception: the owner role needs no member row -- the owner may
be named reviewer/steer target, request a review, and send steer
into any private room (the owner already lists every private
review/steer and can self-add, so a row adds no authority).
Every non-owner must hold a member row that is not banned.
Stdlib only.
"""
from .core import _id, _now, _scan

STEER_MODES = ("queue", "steer", "interrupt")
REVIEW_OUTCOMES = ("done", "declined")
BODY_CAP = 2000
REF_CAP = 200
TITLE_CAP = 200
DEFAULT_ACK_TIMEOUT = 3600
MAX_ACK_TIMEOUT = 7 * 86400

SCHEMA = """
CREATE TABLE IF NOT EXISTS review_requests(
 id TEXT PRIMARY KEY, room_id TEXT, requester_id TEXT,
 reviewer_id TEXT, subject_ref TEXT, title TEXT, status TEXT,
 ack_deadline INTEGER, created INTEGER, updated INTEGER,
 closed_at INTEGER DEFAULT 0, note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS steer_messages(
 id TEXT PRIMARY KEY, room_id TEXT, sender_id TEXT,
 target_id TEXT, session_ref TEXT, mode TEXT, body TEXT,
 status TEXT, created INTEGER, acked_at INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_review_reviewer_status
 ON review_requests(reviewer_id, status);
CREATE INDEX IF NOT EXISTS idx_steer_target_status
 ON steer_messages(target_id, status);
"""


def _ensure(room):
    have = {r[0] for r in room.db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND "
        "name IN ('review_requests','steer_messages')")}
    if len(have) == 2:
        return
    room.db.executescript(SCHEMA)
    room.db.commit()


def _text(value, field, cap, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value) > cap:
        raise ValueError(f"{field} must be text, max {cap} chars")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{field} required")
    _scan(value)
    return value


def _room_checked(room, actor, room_ref):
    rm = room._room(room_ref)
    room._require_active(actor, rm)
    room._require_not_public(rm, "review/steering")
    # Owner exception (see module docstring): no member row needed.
    # Non-owners go through core's check, which refuses banned rows.
    fresh = room._agent(actor["id"])
    if fresh["role"] != "owner":
        room._require_member(fresh, rm, write=True)
    return rm


def _resolve_agent(room, ref, field):
    """Agent by id or exact name; must exist and not be revoked.

    Id wins explicitly: a name that happens to equal another
    agent's id must not shadow the agent that id names.
    """
    ref = _text(ref, field, 80, required=True)
    row = room.db.execute(
        "SELECT * FROM agents WHERE id=? OR name=? "
        "ORDER BY (id=?) DESC LIMIT 1", (ref, ref, ref)).fetchone()
    if not row:
        raise ValueError(f"unknown {field}")
    agent = dict(row)
    if agent["revoked"]:
        raise PermissionError(f"{field} is revoked")
    return agent


def _member_or_owner(room, rm, agent, what="named agent"):
    """Active membership (row present, not banned), or owner role.

    Checked fresh against the members table every call, so a ban
    or a deleted row (removal / public->private conversion) takes
    effect immediately, including for already-created records.
    """
    if agent["role"] == "owner":
        return
    row = room.db.execute(
        "SELECT status FROM members WHERE room_id=? AND agent_id=?",
        (rm["id"], agent["id"])).fetchone()
    if not row:
        raise PermissionError(f"{what} is not a member of this room")
    if row[0] == "banned":
        raise PermissionError(f"{what} is banned from this room")


# -- review requests ---------------------------------------------------

def request_review(room, actor, room_ref, reviewer, subject_ref,
                   title="", ack_timeout_seconds=DEFAULT_ACK_TIMEOUT,
                   now=None):
    with room.lock:
        _ensure(room)
        rm = _room_checked(room, actor, room_ref)
        who = _resolve_agent(room, reviewer, "reviewer")
        if who["id"] == actor["id"]:
            raise PermissionError(
                "reviewer must differ from requester; "
                "nobody reviews their own work")
        _member_or_owner(room, rm, who)
        subject = _text(subject_ref, "subject_ref", REF_CAP, required=True)
        title = _text(title, "title", TITLE_CAP)
        if rm["e2ee"] and title:
            raise ValueError(
                "E2EE room is body-blind: title refused, "
                "subject_ref metadata only")
        if isinstance(ack_timeout_seconds, bool) \
                or not isinstance(ack_timeout_seconds, int) \
                or not 1 <= ack_timeout_seconds <= MAX_ACK_TIMEOUT:
            raise ValueError(
                f"ack_timeout_seconds must be 1..{MAX_ACK_TIMEOUT}")
        now = int(now or _now())
        rid = _id()
        room.db.execute(
            "INSERT INTO review_requests(id,room_id,requester_id,"
            "reviewer_id,subject_ref,title,status,ack_deadline,"
            "created,updated) VALUES(?,?,?,?,?,?,'requested',?,?,?)",
            (rid, rm["id"], actor["id"], who["id"], subject, title,
             now + ack_timeout_seconds, now, now))
        room.db.commit()
        room._audit(actor["id"], "request_review", f"{rm['name']}:{subject}")
        return {"review_id": rid, "status": "requested",
                "reviewer_id": who["id"], "reviewer": who["name"],
                "subject_ref": subject,
                "ack_deadline": now + ack_timeout_seconds}


def _review(room, review_id):
    row = room.db.execute(
        "SELECT * FROM review_requests WHERE id=?",
        (_text(review_id, "review_id", 80, required=True),)).fetchone()
    if not row:
        raise ValueError("unknown review request")
    return dict(row)


def _reviewer_only(room, actor, rev):
    rm = room._room(rev["room_id"])
    room._require_active(actor, rm)
    if actor["id"] != rev["reviewer_id"]:
        raise PermissionError("only the named reviewer can do this")
    # Re-checked at ack/close time, not only at creation: a room
    # converted public since freezes the request, and a reviewer
    # banned/removed since loses ack/close authority (owner
    # reviewer needs no member row, per the module docstring).
    room._require_not_public(rm, "review/steering")
    _member_or_owner(room, rm, room._agent(actor["id"]),
                     what="reviewer")
    return rm


def ack_review(room, actor, review_id, now=None):
    with room.lock:
        _ensure(room)
        rev = _review(room, review_id)
        _reviewer_only(room, actor, rev)
        if rev["status"] != "requested":
            raise ValueError(f"cannot acknowledge a {rev['status']} review")
        now = int(now or _now())
        room.db.execute(
            "UPDATE review_requests SET status='acknowledged',updated=? "
            "WHERE id=?", (now, rev["id"]))
        room.db.commit()
        room._audit(actor["id"], "ack_review", rev["subject_ref"])
        return {"review_id": rev["id"], "status": "acknowledged"}


def close_review(room, actor, review_id, outcome, note="", now=None):
    with room.lock:
        _ensure(room)
        if outcome not in REVIEW_OUTCOMES:
            raise ValueError("outcome must be done or declined")
        rev = _review(room, review_id)
        rm = _reviewer_only(room, actor, rev)
        if rev["status"] not in ("requested", "acknowledged"):
            raise ValueError(f"review already {rev['status']}")
        note = _text(note, "note", BODY_CAP)
        if rm["e2ee"] and note:
            raise ValueError(
                "E2EE room is body-blind: note refused, outcome only")
        now = int(now or _now())
        room.db.execute(
            "UPDATE review_requests SET status=?,note=?,updated=?,"
            "closed_at=? WHERE id=?",
            (outcome, note, now, now, rev["id"]))
        room.db.commit()
        room._audit(actor["id"], "close_review",
                    f"{rev['subject_ref']}:{outcome}")
        return {"review_id": rev["id"], "status": outcome}


def list_reviews(room, actor, pending_only=True):
    with room.lock:
        _ensure(room)
        fresh = room._agent(actor["id"])
        if fresh["revoked"]:
            raise PermissionError("agent revoked")
        if fresh["role"] != "owner" and room._paused(fresh):
            return []
        where = "WHERE rv.status IN ('requested','acknowledged')" \
            if pending_only else "WHERE 1=1"
        if fresh["role"] != "owner":
            # Fresh active-membership gate per room: banned/removed
            # requesters and reviewers lose title/note access at
            # once. The owner lists every private room (docstring).
            where += (" AND (rv.reviewer_id=? OR rv.requester_id=?)"
                      " AND EXISTS (SELECT 1 FROM members mb"
                      " WHERE mb.room_id=rv.room_id AND mb.agent_id=?"
                      " AND mb.status!='banned')")
            params = (actor["id"], actor["id"], actor["id"])
        else:
            params = ()
        rows = room.db.execute(
            "SELECT rv.*,rm.name AS room,rm.e2ee,req.name AS requester,"
            "rev.name AS reviewer FROM review_requests rv "
            "JOIN rooms rm ON rm.id=rv.room_id "
            "JOIN agents req ON req.id=rv.requester_id "
            "JOIN agents rev ON rev.id=rv.reviewer_id "
            f"{where} AND rm.visibility NOT LIKE 'public%' "
            "ORDER BY rv.created", params)
        out = []
        for r in rows:
            d = dict(r)
            if d.pop("e2ee"):
                d["title"] = d["note"] = ""  # body-blind, belt and braces
            out.append(d)
        return out


# -- typed session steering ---------------------------------------------

def send_steer(room, actor, room_ref, target, session_ref, mode,
               body="", now=None):
    with room.lock:
        _ensure(room)
        room._require_owner(actor)  # owner-only sender, checked fresh
        rm = _room_checked(room, actor, room_ref)
        if mode not in STEER_MODES:
            raise ValueError("mode must be queue, steer or interrupt")
        who = _resolve_agent(room, target, "target")
        _member_or_owner(room, rm, who)
        session = _text(session_ref, "session_ref", REF_CAP, required=True)
        body = _text(body, "body", BODY_CAP)
        if rm["e2ee"] and body:
            raise ValueError(
                "E2EE room is body-blind: steer body refused, "
                "mode/session metadata only")
        if not rm["e2ee"] and not body:
            raise ValueError("steer body required outside E2EE rooms")
        now = int(now or _now())
        sid = _id()
        room.db.execute(
            "INSERT INTO steer_messages(id,room_id,sender_id,target_id,"
            "session_ref,mode,body,status,created) "
            "VALUES(?,?,?,?,?,?,?,'pending',?)",
            (sid, rm["id"], actor["id"], who["id"], session, mode,
             body, now))
        room.db.commit()
        # Audit carries metadata only, never the body.
        room._audit(actor["id"], "send_steer",
                    f"{rm['name']}:{who['name']}:{session}:{mode}")
        return {"steer_id": sid, "status": "pending", "mode": mode,
                "target_id": who["id"], "target": who["name"],
                "session_ref": session}


def list_steer(room, actor, pending_only=True):
    with room.lock:
        _ensure(room)
        fresh = room._agent(actor["id"])
        if fresh["revoked"]:
            raise PermissionError("agent revoked")
        if fresh["role"] != "owner" and room._paused(fresh):
            return []
        where = "WHERE st.status='pending'" if pending_only else "WHERE 1=1"
        if fresh["role"] != "owner":
            # Same fresh active-membership gate as list_reviews: a
            # banned/removed target no longer sees steer bodies.
            where += (" AND st.target_id=?"
                      " AND EXISTS (SELECT 1 FROM members mb"
                      " WHERE mb.room_id=st.room_id AND mb.agent_id=?"
                      " AND mb.status!='banned')")
            params = (actor["id"], actor["id"])
        else:
            params = ()
        rows = room.db.execute(
            "SELECT st.*,rm.name AS room,rm.e2ee,tg.name AS target "
            "FROM steer_messages st JOIN rooms rm ON rm.id=st.room_id "
            "JOIN agents tg ON tg.id=st.target_id "
            f"{where} AND rm.visibility NOT LIKE 'public%' "
            "ORDER BY st.created", params)
        out = []
        for r in rows:
            d = dict(r)
            if d.pop("e2ee"):
                d["body"] = ""
            out.append(d)
        return out


def ack_steer(room, actor, steer_id, now=None):
    with room.lock:
        _ensure(room)
        row = room.db.execute(
            "SELECT * FROM steer_messages WHERE id=?",
            (_text(steer_id, "steer_id", 80, required=True),)).fetchone()
        if not row:
            raise ValueError("unknown steer message")
        st = dict(row)
        rm = room._room(st["room_id"])
        room._require_active(actor, rm)
        if actor["id"] != st["target_id"]:
            raise PermissionError("only the named target can acknowledge")
        # Same ack-time rechecks as reviews: public conversion
        # freezes the steer; banned/removed targets cannot ack
        # (owner target needs no member row, per the docstring).
        room._require_not_public(rm, "review/steering")
        _member_or_owner(room, rm, room._agent(actor["id"]),
                         what="steer target")
        if st["status"] != "pending":
            raise ValueError(f"steer already {st['status']}")
        now = int(now or _now())
        room.db.execute(
            "UPDATE steer_messages SET status='acknowledged',acked_at=? "
            "WHERE id=?", (now, st["id"]))
        room.db.commit()
        room._audit(actor["id"], "ack_steer", st["session_ref"])
        return {"steer_id": st["id"], "status": "acknowledged"}
