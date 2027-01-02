"""Agent run timeline replay: entity paths, two timelines, state lanes.

Original AnFRoom slice (Dec 23, 2026), pattern-inspired by timeline
replay tools in general; no third-party code, text or dependencies.

A recording is an append-only, LOCAL-ONLY event log of one agent run.
Events sit on entity paths (agent/<id>, task/<id>, tool/<name>,
approval/<id>, deeper segments allowed) and carry two clocks: a
monotonic event sequence (order truth) and wall-clock milliseconds
(when it happened). Replay answers, on either timeline: the state
lanes per entity, the events in a range, and the latest-at snapshot
(each entity's most recent state at or before a cursor). A reviewer
layer adds append-only notes/verdicts pinned to a sequence number
without ever mutating events.

E2EE boundary: recordings never leave this host -- there is no export
path for event content, secret-like text is refused at record time,
and capture() reads only non-public room state. What IS shareable is
a blueprint: lane structure (entity kinds/depths, states, timeline
choice, preset) with no ids, labels or payloads. Importing a
blueprint that smuggles content fields is refused. The incident
preset is a blueprint that focuses approval/tool lanes around the
first blocked/failed/rejected event or reviewer flag.
"""
from functools import wraps
import re
import time
import uuid

KINDS = ("agent", "task", "tool", "approval")
STATES = ("idle", "queued", "working", "waiting", "blocked",
          "approved", "rejected", "done", "failed")
VERDICTS = ("note", "pass", "flag")
TIMELINES = ("seq", "wall")
MAX_EVENTS = 5000
_PATH = re.compile(
    r"^(agent|task|tool|approval)(/[A-Za-z0-9][A-Za-z0-9._-]{0,63}){1,4}$")
_SECRETISH = re.compile(
    r"(ghp_|gho_|github_pat_|sk[-_][A-Za-z0-9_-]{16,}|Bearer\s+\S{12,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|(?:password|passwd|api[_-]?key|secret|token)\s*(?:[:=]|is)\s*\S{8,})",
    re.I)
_BLUEPRINT_KEYS = {"kind", "version", "timeline", "lanes", "states",
                   "preset", "window"}
INCIDENT_PRESET = {"name": "incident", "kinds": ["approval", "tool", "task"],
                   "states": ["blocked", "failed", "rejected", "waiting"],
                   "window": 5}


def _serialized(operation):
    """Keep schema, access checks, reads and commits under the room RLock."""
    @wraps(operation)
    def locked(room, *args, **kwargs):
        with room.lock:
            return operation(room, *args, **kwargs)
    return locked


def _ensure(room):
    room.db.executescript("""
    CREATE TABLE IF NOT EXISTS replay_recordings(
      id TEXT PRIMARY KEY, title TEXT, created_by TEXT, created INTEGER,
      sealed INTEGER DEFAULT 0, local_only INTEGER DEFAULT 1);
    CREATE TABLE IF NOT EXISTS replay_events(
      recording_id TEXT, seq INTEGER, wall_ms INTEGER, entity_path TEXT,
      state TEXT, label TEXT, detail TEXT,
      PRIMARY KEY(recording_id, seq));
    CREATE TABLE IF NOT EXISTS replay_notes(
      id TEXT PRIMARY KEY, recording_id TEXT, seq INTEGER, author TEXT,
      verdict TEXT, text TEXT, created INTEGER);
    """)
    room.db.commit()


def _text(v, name, limit, required=True):
    if not isinstance(v, str) or len(v) > limit or (required and not v.strip()):
        raise ValueError(f"{name} must be text up to {limit} chars")
    v = v.strip()
    if _SECRETISH.search(v):
        raise ValueError(f"{name} looks secret-like; recordings stay clean")
    return v


def _recording(room, actor, recording_id):
    _ensure(room)
    row = room.db.execute(
        "SELECT * FROM replay_recordings WHERE id=?", (recording_id,)).fetchone()
    if row is None:
        raise ValueError("unknown recording")
    if actor["role"] != "owner" and row["created_by"] != actor["id"]:
        raise PermissionError("recording belongs to another partner")
    return row


@_serialized
def start_recording(room, actor, title):
    _ensure(room)
    rid = uuid.uuid4().hex[:16]
    room.db.execute(
        "INSERT INTO replay_recordings VALUES (?,?,?,?,0,1)",
        (rid, _text(title, "title", 120), actor["id"], int(time.time())))
    room.db.commit()
    return {"recording_id": rid, "local_only": True, "sealed": False}


@_serialized
def record_event(room, actor, recording_id, entity_path, state,
                 label="", detail="", wall_ms=None):
    row = _recording(room, actor, recording_id)
    if row["sealed"]:
        raise ValueError("recording is sealed; reviewer notes still allowed")
    if not isinstance(entity_path, str) or not _PATH.match(entity_path):
        raise ValueError(
            "entity_path must be agent|task|tool|approval/<id>[/...]")
    if state not in STATES:
        raise ValueError(f"state must be one of {', '.join(STATES)}")
    if wall_ms is None:
        wall_ms = int(time.time() * 1000)
    if isinstance(wall_ms, bool) or not isinstance(wall_ms, int) or wall_ms < 0:
        raise ValueError("wall_ms must be a non-negative integer")
    with room.lock:
        n, last = room.db.execute(
            "SELECT COUNT(*), COALESCE(MAX(seq),0) FROM replay_events "
            "WHERE recording_id=?", (recording_id,)).fetchone()
        if n >= MAX_EVENTS:
            raise ValueError(f"recording cap reached ({MAX_EVENTS} events)")
        seq = last + 1
        room.db.execute(
            "INSERT INTO replay_events VALUES (?,?,?,?,?,?,?)",
            (recording_id, seq, wall_ms, entity_path, state,
             _text(label, "label", 200, required=False),
             _text(detail, "detail", 500, required=False)))
        room.db.commit()
    return {"recording_id": recording_id, "seq": seq, "wall_ms": wall_ms,
            "entity_path": entity_path, "state": state}


@_serialized
def seal_recording(room, actor, recording_id):
    _recording(room, actor, recording_id)
    room.db.execute("UPDATE replay_recordings SET sealed=1 WHERE id=?",
                    (recording_id,))
    room.db.commit()
    return {"recording_id": recording_id, "sealed": True}


@_serialized
def list_recordings(room, actor):
    _ensure(room)
    where, params = ("", ()) if actor["role"] == "owner" else (
        "WHERE created_by=?", (actor["id"],))
    return [{"recording_id": r["id"], "title": r["title"],
             "created": r["created"], "sealed": bool(r["sealed"]),
             "local_only": True, "events": r["n"]}
            for r in room.db.execute(
                "SELECT rec.*, (SELECT COUNT(*) FROM replay_events e "
                "WHERE e.recording_id=rec.id) AS n FROM replay_recordings rec "
                + where + " ORDER BY rec.created DESC LIMIT 100", params)]


def _events(room, recording_id):
    return [dict(r) for r in room.db.execute(
        "SELECT seq, wall_ms, entity_path, state, label, detail "
        "FROM replay_events WHERE recording_id=? ORDER BY seq",
        (recording_id,))]


def _notes(room, recording_id):
    return [{"seq": r["seq"], "author": r["author"], "verdict": r["verdict"],
             "text": r["text"], "created": r["created"]}
            for r in room.db.execute(
                "SELECT * FROM replay_notes WHERE recording_id=? "
                "ORDER BY seq, created", (recording_id,))]


@_serialized
def add_note(room, actor, recording_id, seq, verdict, text):
    """Reviewer layer: append-only, pinned to a seq, never edits events."""
    _recording(room, actor, recording_id)
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {', '.join(VERDICTS)}")
    if isinstance(seq, bool) or not isinstance(seq, int) or not room.db.execute(
            "SELECT 1 FROM replay_events WHERE recording_id=? AND seq=?",
            (recording_id, seq)).fetchone():
        raise ValueError("note must pin to an existing event seq")
    nid = uuid.uuid4().hex[:16]
    room.db.execute(
        "INSERT INTO replay_notes VALUES (?,?,?,?,?,?,?)",
        (nid, recording_id, seq, actor["name"], verdict,
         _text(text, "text", 500), int(time.time())))
    room.db.commit()
    return {"note_id": nid, "seq": seq, "verdict": verdict}


def _lanes(events):
    lanes = {}
    for e in events:
        lanes.setdefault(e["entity_path"], []).append(e)
    out = []
    for path in sorted(lanes, key=lambda p: (KINDS.index(p.split("/")[0]), p)):
        evs = lanes[path]
        segments = []
        for i, e in enumerate(evs):
            nxt = evs[i + 1] if i + 1 < len(evs) else None
            segments.append({
                "state": e["state"], "label": e["label"],
                "from_seq": e["seq"], "to_seq": nxt["seq"] if nxt else None,
                "from_wall": e["wall_ms"],
                "to_wall": nxt["wall_ms"] if nxt else None})
        out.append({"entity_path": path, "kind": path.split("/")[0],
                    "depth": path.count("/"), "segments": segments,
                    "current_state": evs[-1]["state"]})
    return out


@_serialized
def view(room, actor, recording_id, timeline="seq", start=None, end=None,
         at=None, prefix=None, kinds=None, states=None, depths=None):
    """Replay view: lanes + range events + latest-at snapshot + notes.

    Range (start/end) and cursor (at) are read on the chosen timeline:
    'seq' for event-sequence order, 'wall' for wall-clock ms.
    """
    row = _recording(room, actor, recording_id)
    if timeline not in TIMELINES:
        raise ValueError("timeline must be 'seq' or 'wall'")
    for name, v in (("start", start), ("end", end), ("at", at)):
        if v is not None and (isinstance(v, bool) or not isinstance(v, int)):
            raise ValueError(f"{name} must be an integer on the {timeline} timeline")
    if kinds is not None and (not isinstance(kinds, list)
                              or any(k not in KINDS for k in kinds)):
        raise ValueError(f"kinds must be a subset of {list(KINDS)}")
    if prefix is not None and (not isinstance(prefix, str)
                               or (prefix not in KINDS
                                   and not _PATH.match(prefix))):
        raise ValueError("prefix must be an entity kind or entity path")
    if states is not None and (not isinstance(states, list)
                               or any(st not in STATES for st in states)):
        raise ValueError(f"states must be a subset of {list(STATES)}")
    if depths is not None and (not isinstance(depths, dict) or any(
            k not in KINDS or isinstance(v, bool)
            or not isinstance(v, int) or not 1 <= v <= 4
            for k, v in depths.items())):
        raise ValueError("depths must map entity kinds to depths 1-4")
    events = _events(room, recording_id)
    key = "seq" if timeline == "seq" else "wall_ms"
    scoped = [e for e in events
              if (not kinds or e["entity_path"].split("/")[0] in kinds)
              and (not states or e["state"] in states)
              and (not depths or e["entity_path"].count("/")
                   <= depths.get(e["entity_path"].split("/")[0], 4))
              and (not prefix or e["entity_path"] == prefix
                   or e["entity_path"].startswith(prefix + "/"))]
    in_range = [e for e in scoped
                if (start is None or e[key] >= start)
                and (end is None or e[key] <= end)]
    cursor = at if at is not None else (end if end is not None else None)
    latest = {}
    for e in scoped:  # seq order: later events win the snapshot
        if cursor is None or e[key] <= cursor:
            latest[e["entity_path"]] = {
                "state": e["state"], "seq": e["seq"],
                "wall_ms": e["wall_ms"], "label": e["label"]}
    return {
        "recording_id": recording_id, "title": row["title"],
        "sealed": bool(row["sealed"]), "local_only": True,
        "timeline": timeline,
        "bounds": {"seq": [events[0]["seq"], events[-1]["seq"]] if events else [],
                   "wall": [min(e["wall_ms"] for e in events),
                            max(e["wall_ms"] for e in events)] if events else []},
        "lanes": _lanes(in_range), "events": in_range,
        "latest_at": {"cursor": cursor, "timeline": timeline,
                      "entities": latest},
        "notes": _notes(room, recording_id)}


@_serialized
def blueprint(room, actor, recording_id=None, timeline="seq", preset=None):
    """Shareable layout only: kinds/depths/states, never ids or labels."""
    if timeline not in TIMELINES:
        raise ValueError("timeline must be 'seq' or 'wall'")
    lanes, states = [], []
    if recording_id is not None:
        _recording(room, actor, recording_id)
        seen = {}
        for e in _events(room, recording_id):
            kind = e["entity_path"].split("/")[0]
            seen[kind] = max(seen.get(kind, 0), e["entity_path"].count("/"))
            if e["state"] not in states:
                states.append(e["state"])
        lanes = [{"kind": k, "depth": seen[k]} for k in KINDS if k in seen]
    out = {"kind": "anfroom-replay-blueprint", "version": 1,
           "timeline": timeline, "lanes": lanes, "states": states,
           "preset": None, "window": None}
    if preset == "incident":
        out.update(preset="incident", window=INCIDENT_PRESET["window"],
                   lanes=[{"kind": k, "depth": 1}
                          for k in INCIDENT_PRESET["kinds"]],
                   states=list(INCIDENT_PRESET["states"]))
    elif preset is not None:
        raise ValueError("unknown preset")
    return out


def validate_blueprint(bp):
    """Import gate: structure only -- content fields refuse the import."""
    if not isinstance(bp, dict) or bp.get("kind") != "anfroom-replay-blueprint" \
            or bp.get("version") != 1:
        raise ValueError("not a anfroom-replay-blueprint v1")
    extra = set(bp) - _BLUEPRINT_KEYS
    if extra:
        raise ValueError(
            f"blueprint carries non-shareable fields: {sorted(extra)}")
    if bp.get("timeline") not in TIMELINES:
        raise ValueError("blueprint timeline must be 'seq' or 'wall'")
    lanes = bp.get("lanes") or []
    if not isinstance(lanes, list):
        raise ValueError("blueprint lanes must be a list")
    for lane in lanes:
        if not isinstance(lane, dict) or set(lane) != {"kind", "depth"} \
                or lane["kind"] not in KINDS \
                or isinstance(lane["depth"], bool) \
                or not isinstance(lane["depth"], int) \
                or not 1 <= lane["depth"] <= 4:
            raise ValueError("blueprint lanes are {kind, depth} only")
    if not isinstance(bp.get("states") or [], list) or \
            any(s not in STATES for s in bp.get("states") or []):
        raise ValueError("blueprint states must be known states")
    if bp.get("window") is not None and (
            isinstance(bp["window"], bool)
            or not isinstance(bp["window"], int)
            or not 0 <= bp["window"] <= 100):
        raise ValueError("blueprint window must be an integer 0-100")
    if bp.get("preset") not in (None, "incident"):
        raise ValueError("unknown blueprint preset")
    return bp


@_serialized
def apply_blueprint(room, actor, recording_id, bp):
    """Apply means apply: kinds, lane depths and states all filter.

    (Window/preset only choose where an incident view centres; they
    are not filters, and incident_view is where they act.)
    """
    validate_blueprint(bp)
    lanes = bp.get("lanes") or []
    kinds = [lane["kind"] for lane in lanes] or None
    depths = {lane["kind"]: lane["depth"] for lane in lanes} or None
    return view(room, actor, recording_id, timeline=bp["timeline"],
                kinds=kinds, states=bp.get("states") or None,
                depths=depths)


@_serialized
def incident_view(room, actor, recording_id):
    """Incident preset: window around the first trouble event or flag."""
    _recording(room, actor, recording_id)
    events = _events(room, recording_id)
    trouble = [e["seq"] for e in events
               if e["state"] in ("blocked", "failed", "rejected")]
    trouble += [n["seq"] for n in _notes(room, recording_id)
                if n["verdict"] == "flag"]
    bp = blueprint(room, actor, preset="incident")
    if not trouble:
        return {"incident_seq": None, "blueprint": bp,
                "view": apply_blueprint(room, actor, recording_id, bp)}
    center = min(trouble)
    out = view(room, actor, recording_id, timeline="seq",
               start=max(1, center - bp["window"]),
               end=center + bp["window"], at=center,
               kinds=[lane["kind"] for lane in bp["lanes"]])
    return {"incident_seq": center, "blueprint": bp, "view": out}


@_serialized
def export_recording(room, actor, recording_id):
    """The E2EE boundary, stated as code: content never exports."""
    _recording(room, actor, recording_id)
    raise PermissionError(
        "recordings are local-only and never export; "
        "share a blueprint (layout) instead")


_TASK_STATE = {"Proposed": "queued", "Queued": "queued", "Claimed": "working",
               "In flight": "working", "Blocked": "blocked",
               "Needs User": "waiting", "In review": "waiting",
               "Verified": "done", "Done": "done", "Rejected": "rejected"}


def _safe_label(text):
    """Capture never dies on one row: a secret-like or over-long title
    is redacted/truncated in the recording, not leaked, not fatal."""
    text = str(text or "")[:200].strip()
    return "[redacted label]" if _SECRETISH.search(text) else text


@_serialized
def capture(room, actor, title="Room snapshot"):
    """Record current non-public room state as a replayable run.

    Owner-only (dashboard scope). E2EE rooms contribute nothing: their
    content is ciphertext to this host and stays out of recordings.
    Manual snapshot, honestly: room work is not auto-recorded by this
    call; partner-run events (missions, edit approvals, sessions)
    record themselves, and partners may feed replay_record directly.
    """
    if actor["role"] != "owner":
        raise PermissionError("capture is owner-only")
    _text(title, "title", 120)  # validate before anything is written
    now_ms = int(time.time() * 1000)
    rows = []
    for r in room.db.execute(
            "SELECT id, name, paused, revoked, last_heartbeat FROM agents "
            "WHERE role<>'owner' ORDER BY name LIMIT 100"):
        state = "blocked" if r["paused"] else "idle" if not r["revoked"] \
            else "done"
        slug = re.sub(r"^[^A-Za-z0-9]+", "",
                      re.sub(r"[^A-Za-z0-9._-]", "-", r["name"]))[:48] \
            or "partner"
        # Same display slug, different partners: never merge their lanes.
        rows.append((f"agent/{slug}-{str(r['id'])[:8]}", state,
                     "partner presence",
                     (r["last_heartbeat"] or 0) * 1000 or now_ms))
    for r in room.db.execute(
            "SELECT t.id, t.title, t.status, t.updated FROM tasks t "
            "JOIN rooms rm ON rm.id=t.room_id "
            "WHERE rm.visibility NOT LIKE 'public%' AND rm.e2ee=0 "
            "ORDER BY t.updated LIMIT 200"):
        rows.append((f"task/{r['id']}",
                     _TASK_STATE.get(r["status"], "queued"),
                     _safe_label(r["title"]),
                     (r["updated"] or 0) * 1000 or now_ms))
    for r in room.db.execute(
            "SELECT d.id, d.question, d.created FROM decisions d "
            "JOIN rooms rm ON rm.id=d.room_id "
            "WHERE d.outcome IS NULL AND rm.visibility NOT LIKE 'public%' "
            "AND rm.e2ee=0 ORDER BY d.created LIMIT 100"):
        rows.append((f"approval/{r['id']}", "waiting",
                     _safe_label(r["question"]),
                     (r["created"] or 0) * 1000 or now_ms))
    rec = start_recording(room, actor, title)
    rid = rec["recording_id"]
    try:
        for path, state, label, wall_ms in rows:
            record_event(room, actor, rid, path, state, label=label,
                         wall_ms=wall_ms)
        seal_recording(room, actor, rid)
    except Exception:
        # No orphan half-capture: a failed snapshot leaves nothing.
        room.db.execute(
            "DELETE FROM replay_events WHERE recording_id=?", (rid,))
        room.db.execute(
            "DELETE FROM replay_recordings WHERE id=?", (rid,))
        room.db.commit()
        raise
    return {"recording_id": rid, "local_only": True, "sealed": True,
            "events": len(rows)}
