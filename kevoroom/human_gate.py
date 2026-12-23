"""Human gate: decision asks and SHA-bound review escalation.

Three original rules, patterns only from public studies of loop
boards / command centers (no code or text copied):

1. Human-only transitions. Some state moves are the user's alone:
   answering a decision ask, and clearing a review escalation.
   An AI agent may ask, withdraw its own ask, and record reviews;
   it may never perform those two transitions, however it is
   labelled in a request body -- the registered agent kind decides.
2. One pending decision ask per workstream. A second ask while one
   is pending is refused (naming the pending one), so the user
   answers one question per stream, not a pile. The asker (or a
   human) may withdraw a pending ask, freeing the slot. Answering
   records the answer only: answer != action. Nothing is executed,
   merged, released or mutated by an answer; acting on it is a
   separate, visible step by whoever owns that action.
3. Review is bound to the exact head SHA reviewed. A PASS counts
   only for that SHA; a moved head makes it stale, never carried
   over. Three distinct heads reviewed in one epoch without a
   PASS on the third escalates the workstream to the user: no
   further reviews are recorded until a human clears the
   escalation (which starts a fresh epoch). Re-reviewing the same
   head does not inflate the count.
"""
import json
import re
import sqlite3

from .core import _id, _now, _scan

MAX_HEADS = 3
_SHA = re.compile(r"^[0-9a-f]{7,64}$")
# (entity, from_state, to_state) moves only a human may perform.
HUMAN_ONLY = {
    ("decision_ask", "pending", "answered"),
    ("review_stream", "escalated", "open"),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS decision_asks(
 id TEXT PRIMARY KEY, room_id TEXT, workstream TEXT, question TEXT,
 recommendation TEXT, options TEXT, asker_id TEXT, state TEXT,
 answer TEXT, answered_by TEXT, created INTEGER, updated INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS idx_one_pending_ask
 ON decision_asks(room_id, workstream) WHERE state='pending';
CREATE TABLE IF NOT EXISTS review_streams(
 room_id TEXT, workstream TEXT, epoch INTEGER DEFAULT 1,
 state TEXT DEFAULT 'open', ask_id TEXT, updated INTEGER,
 PRIMARY KEY(room_id, workstream));
CREATE TABLE IF NOT EXISTS review_heads(
 id TEXT PRIMARY KEY, room_id TEXT, workstream TEXT, epoch INTEGER,
 head_sha TEXT, verdict TEXT, reviewer_id TEXT, created INTEGER);
"""


def _ensure(room):
    room.db.executescript(SCHEMA)


def _is_human(room, actor):
    fresh = room._agent(actor["id"])
    return fresh, (fresh.get("kind") == "human"
                   or fresh["role"] in ("owner", "human"))


def guard_transition(room, actor, entity, from_state, to_state):
    """Refuse a human-only transition attempted by an AI agent."""
    if (entity, from_state, to_state) in HUMAN_ONLY:
        _, human = _is_human(room, actor)
        if not human:
            raise PermissionError(
                f"{entity} {from_state}->{to_state} is human-only; "
                "an agent may ask or record, never decide this")


def _context(room, actor, room_id, write=False):
    rm = room._room(room_id)
    room._require_not_public(rm, "decision asks")
    fresh, human = _is_human(room, actor)
    if fresh["revoked"]:
        raise PermissionError("agent revoked")
    # Emergency stop stops agents, not the user answering.
    if not human:
        room._require_active(actor, rm)
    room._require_member(actor, rm, write=write)
    return rm, fresh, human


def _workstream(value):
    ws = str(value or "").strip()
    if not ws or len(ws) > 120:
        raise ValueError("workstream required (max 120 chars)")
    _scan(ws)
    return ws


def _ask_row(room, ask_id):
    r = room.db.execute("SELECT * FROM decision_asks WHERE id=?",
                        (ask_id,)).fetchone()
    if not r:
        raise ValueError("unknown decision ask")
    return dict(r)


def _public_ask(row):
    return {**row, "options": json.loads(row["options"] or "[]"),
            "action_executed": False}


def ask(room, actor, room_id, workstream, question,
        recommendation="", options=None):
    """Open the one pending ask for a workstream."""
    with room.lock:
        _ensure(room)
        rm, _, _ = _context(room, actor, room_id, write=True)
        ws = _workstream(workstream)
        question = str(question or "").strip()
        if not question or len(question) > 500:
            raise ValueError("question required (max 500 chars)")
        recommendation = str(recommendation or "").strip()
        if len(recommendation) > 500:
            raise ValueError("recommendation max 500 chars")
        opts = [str(o).strip() for o in (options or [])]
        if len(opts) > 8 or any(not o or len(o) > 120 for o in opts) \
                or len(set(opts)) != len(opts):
            raise ValueError("options: up to 8 distinct short choices")
        _scan(question, recommendation, json.dumps(opts))
        from .prompting import validate_prompt_text
        validate_prompt_text(question, "decision question")
        aid = _id()
        try:
            room.db.execute(
                "INSERT INTO decision_asks VALUES(?,?,?,?,?,?,?,"
                "'pending',NULL,NULL,?,?)",
                (aid, rm["id"], ws, question, recommendation,
                 json.dumps(opts), actor["id"], _now(), _now()))
            room.db.commit()
        except sqlite3.IntegrityError:
            room.db.rollback()
            pending = room.db.execute(
                "SELECT id,question FROM decision_asks WHERE room_id=? "
                "AND workstream=? AND state='pending'",
                (rm["id"], ws)).fetchone()
            raise ValueError(
                "one pending ask per workstream; answer or withdraw "
                f"{pending[0]} first: {pending[1]}")
        room._audit(actor["id"], "decision_ask", f"{ws}:{question}")
        return _public_ask(_ask_row(room, aid))


def answer(room, actor, ask_id, answer_text):
    """Human-only. Records the answer; executes nothing."""
    with room.lock:
        _ensure(room)
        row = _ask_row(room, ask_id)
        rm, _, _ = _context(room, actor, row["room_id"])
        guard_transition(room, actor, "decision_ask",
                         row["state"], "answered")
        if row["state"] != "pending":
            raise ValueError(f"ask is {row['state']}; answers are "
                             "immutable, ask again instead")
        text = str(answer_text or "").strip()
        if not text or len(text) > 500:
            raise ValueError("answer required (max 500 chars)")
        opts = json.loads(row["options"] or "[]")
        if opts and text not in opts:
            raise ValueError(f"answer must be one of {opts}")
        _scan(text)
        cur = room.db.execute(
            "UPDATE decision_asks SET state='answered',answer=?,"
            "answered_by=?,updated=? WHERE id=? AND state='pending'",
            (text, actor["id"], _now(), ask_id))
        room.db.commit()
        if cur.rowcount != 1:
            raise ValueError("ask state changed; not answered")
        room._audit(actor["id"], "decision_answer",
                    f"{row['workstream']}:{text}")
        out = _public_ask(_ask_row(room, ask_id))
        out["next"] = ("answer recorded only; acting on it is a "
                       "separate step, nothing was executed")
        return out


def withdraw(room, actor, ask_id):
    """Asker or a human may withdraw a pending ask, freeing the
    workstream slot. Answered asks are history, never withdrawn."""
    with room.lock:
        _ensure(room)
        row = _ask_row(room, ask_id)
        _context(room, actor, row["room_id"])
        _, human = _is_human(room, actor)
        if actor["id"] != row["asker_id"] and not human:
            raise PermissionError("only the asker or a human withdraws")
        if row["state"] != "pending":
            raise ValueError(f"ask is {row['state']}; only pending "
                             "asks withdraw")
        _ensure(room)
        if not human and room.db.execute(
                "SELECT 1 FROM review_streams WHERE ask_id=? AND "
                "state='escalated'", (ask_id,)).fetchone():
            raise PermissionError(
                "escalation ask stays until a human answers it or "
                "clears the escalation; agents cannot hide it")
        cur = room.db.execute(
            "UPDATE decision_asks SET state='withdrawn',updated=? "
            "WHERE id=? AND state='pending'", (_now(), ask_id))
        room.db.commit()
        if cur.rowcount != 1:
            raise ValueError("ask state changed; not withdrawn")
        room._audit(actor["id"], "decision_withdraw", row["workstream"])
        return _public_ask(_ask_row(room, ask_id))


def list_asks(room, actor, room_id, state=None):
    with room.lock:
        _ensure(room)
        rm, _, _ = _context(room, actor, room_id)
        if state is not None and state not in (
                "pending", "answered", "withdrawn"):
            raise ValueError("state: pending, answered or withdrawn")
        rows = room.db.execute(
            "SELECT * FROM decision_asks WHERE room_id=? "
            "AND (? IS NULL OR state=?) ORDER BY created",
            (rm["id"], state, state))
        return [_public_ask(dict(r)) for r in rows]


def _stream(room, room_id, ws):
    room.db.execute(
        "INSERT OR IGNORE INTO review_streams(room_id,workstream,"
        "epoch,state,ask_id,updated) VALUES(?,?,1,'open',NULL,?)",
        (room_id, ws, _now()))
    room.db.commit()
    return dict(room.db.execute(
        "SELECT * FROM review_streams WHERE room_id=? AND workstream=?",
        (room_id, ws)).fetchone())


def _heads(room, room_id, ws, epoch):
    return [dict(r) for r in room.db.execute(
        "SELECT * FROM review_heads WHERE room_id=? AND workstream=? "
        "AND epoch=? ORDER BY created", (room_id, ws, epoch))]


def record_review(room, actor, room_id, workstream, head_sha, verdict):
    """Record a verdict bound to the exact head reviewed. The third
    distinct head without a PASS escalates to the user."""
    with room.lock:
        _ensure(room)
        rm, _, _ = _context(room, actor, room_id, write=True)
        room._require_capability(actor, "verify")
        ws = _workstream(workstream)
        sha = str(head_sha or "").strip().lower()
        if not _SHA.match(sha):
            raise ValueError("head_sha must be a commit SHA (7-64 hex)")
        if verdict not in ("pass", "changes"):
            raise ValueError("verdict is pass or changes")
        stream = _stream(room, rm["id"], ws)
        if stream["state"] == "escalated":
            raise ValueError(
                f"{MAX_HEADS} heads reviewed without a pass; "
                "escalated to the user, a human clears it before "
                "more review rounds")
        room.db.execute(
            "INSERT INTO review_heads VALUES(?,?,?,?,?,?,?,?)",
            (_id(), rm["id"], ws, stream["epoch"], sha, verdict,
             actor["id"], _now()))
        room.db.commit()
        heads = _heads(room, rm["id"], ws, stream["epoch"])
        distinct = sorted({h["head_sha"] for h in heads})
        escalated = verdict == "changes" and len(distinct) >= MAX_HEADS
        ask_id = None
        if escalated:
            # Surface it as the workstream's one pending ask; if a
            # question is already pending, that ask stands and the
            # escalation points at it instead of piling on.
            pending = room.db.execute(
                "SELECT id FROM decision_asks WHERE room_id=? AND "
                "workstream=? AND state='pending'",
                (rm["id"], ws)).fetchone()
            if pending:
                ask_id = pending[0]
            else:
                ask_id = ask(
                    room, actor, rm["id"], ws,
                    f"Three heads reviewed on {ws} without a pass; "
                    "continue, change approach, or stop?",
                    "Change approach unless the findings are nearly "
                    "closed; a human clears the escalation either way.",
                    ["continue", "change approach", "stop"])["id"]
            room.db.execute(
                "UPDATE review_streams SET state='escalated',ask_id=?,"
                "updated=? WHERE room_id=? AND workstream=?",
                (ask_id, _now(), rm["id"], ws))
            room.db.commit()
        room._audit(actor["id"], "review_record",
                    f"{ws}:{sha}:{verdict}"
                    + (":escalated" if escalated else ""))
        return {"workstream": ws, "head_sha": sha, "verdict": verdict,
                "epoch": stream["epoch"],
                "distinct_heads": len(distinct), "heads": distinct,
                "escalated": escalated, "ask_id": ask_id,
                "state": "escalated" if escalated else "open"}


def review_status(room, actor, room_id, workstream, current_head_sha):
    """A PASS counts only for the exact SHA it reviewed."""
    with room.lock:
        _ensure(room)
        rm, _, _ = _context(room, actor, room_id)
        ws = _workstream(workstream)
        sha = str(current_head_sha or "").strip().lower()
        if not _SHA.match(sha):
            raise ValueError("current_head_sha must be a commit SHA")
        stream = _stream(room, rm["id"], ws)
        heads = _heads(room, rm["id"], ws, stream["epoch"])
        bound = [h for h in heads if h["head_sha"] == sha]
        passed = any(h["verdict"] == "pass" for h in bound)
        stale_pass = [h["head_sha"] for h in heads
                      if h["verdict"] == "pass" and h["head_sha"] != sha]
        return {"workstream": ws, "current_head_sha": sha,
                "epoch": stream["epoch"], "state": stream["state"],
                "ask_id": stream["ask_id"],
                "distinct_heads": len({h["head_sha"] for h in heads}),
                "reviewed_current_head": bool(bound),
                "pass_bound_to_current_head": passed,
                "stale_pass_heads": sorted(set(stale_pass)),
                "counts_as_approved": passed
                and stream["state"] != "escalated"}


def resolve_escalation(room, actor, room_id, workstream, note=""):
    """Human-only: clear an escalation, starting a fresh epoch.
    Clearing is not approval of any head and executes nothing."""
    with room.lock:
        _ensure(room)
        rm, _, _ = _context(room, actor, room_id)
        ws = _workstream(workstream)
        stream = _stream(room, rm["id"], ws)
        guard_transition(room, actor, "review_stream",
                         stream["state"], "open")
        if stream["state"] != "escalated":
            raise ValueError("workstream is not escalated")
        note = str(note or "").strip()
        if len(note) > 500:
            raise ValueError("note max 500 chars")
        _scan(note)
        cur = room.db.execute(
            "UPDATE review_streams SET state='open',epoch=epoch+1,"
            "ask_id=NULL,updated=? WHERE room_id=? AND workstream=? "
            "AND state='escalated'", (_now(), rm["id"], ws))
        room.db.commit()
        if cur.rowcount != 1:
            raise ValueError("stream state changed; not cleared")
        room._audit(actor["id"], "review_escalation_cleared",
                    f"{ws}:{note}")
        out = _stream(room, rm["id"], ws)
        return {"workstream": ws, "state": out["state"],
                "epoch": out["epoch"], "action_executed": False,
                "next": "fresh epoch; the next head needs its own "
                        "SHA-bound review"}
