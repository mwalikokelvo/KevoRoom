"""Needs-you attention queue: one ranked, typed list of what is
waiting on a human (or on an independent verifier), derived from
existing state. No new table, no mutation, no message bodies.

Why: decisions, Needs-User tasks, blocked tasks/runs, in-review work
and expired claims each lived in a different list, so an item with no
conversation attached could wait invisibly. This merges them into
typed items {kind, action, waiting_on, age, tier} oldest-first per
rank, so the owner answers one queue instead of scanning five.

Original implementation; patterns only from public studies
(approval inbox, ack/timeout fallback, typed handoffs).
"""
from .core import _now

# rank: lower = sooner. action: the one verb that clears the item.
KINDS = {
    "decision": (0, "decide"),
    "needs_user": (0, "answer"),
    "blocked_task": (1, "unblock"),
    "blocked_run": (1, "unblock"),
    "stale_claim": (1, "reclaim"),
    "in_review": (2, "verify"),
    "waiting_run": (2, "answer"),
    "review_request": (1, "ack_review"),
    "review_escalated": (0, "ack_review"),
    "steer_pending": (1, "ack_steer"),
}
CAP = 100


def _tier(age):
    if age >= 86400:
        return "escalated"   # >= 1 day waiting: fallback ladder top
    if age >= 14400:
        return "stale"       # >= 4h
    if age >= 3600:
        return "aging"       # >= 1h
    return "fresh"


def _item(kind, ref, title, room, room_id, since, now, waiting_on,
          actionable, detail="", conversation_id=None, tier=None,
          action=None):
    rank = KINDS[kind][0]
    age = max(0, now - int(since or now))
    return {"kind": kind, "rank": rank, "action": action or KINDS[kind][1], "ref": ref,
            "title": str(title or "")[:300], "room": room,
            "room_id": room_id, "waiting_on": waiting_on,
            "actionable": bool(actionable), "detail": str(detail or "")[:300],
            "conversation_id": conversation_id,
            "since": int(since or now), "age_seconds": age,
            "tier": tier or _tier(age)}


def needs_you(room, actor, now=None):
    """Ranked attention items visible to actor. Owner: all private
    rooms. Partner: member rooms only, never public, never paused,
    never an item only someone else can clear presented as theirs
    (actionable=False, waiting_on names who)."""
    now = int(now or _now())
    fresh = room._agent(actor["id"])
    if fresh["revoked"]:
        raise PermissionError("agent revoked")
    owner = fresh["role"] == "owner"
    if not owner and room._paused(fresh):
        return {"items": [], "counts": {}, "total": 0, "truncated": False,
                "generated_at": now, "next_action": None,
                "paused": True}
    # Visibility clause shared by every source query.
    if owner:
        vis, vp = "rm.visibility NOT LIKE 'public%'", ()
    else:
        vis = ("rm.visibility NOT LIKE 'public%' AND rm.paused=0 AND "
               "EXISTS (SELECT 1 FROM members mb WHERE mb.room_id=rm.id "
               "AND mb.agent_id=? AND mb.status!='banned')")
        vp = (actor["id"],)
    items = []

    for r in room.db.execute(
            "SELECT d.id,d.question,d.created,d.approver_id,rm.name,rm.id "
            "FROM decisions d JOIN rooms rm ON rm.id=d.room_id "
            f"WHERE d.outcome IS NULL AND {vis}", vp):
        mine = r[3] == actor["id"]
        if not owner and not mine:
            continue  # partners only see decisions they can clear
        items.append(_item("decision", r[0], r[1], r[4], r[5], r[2],
                           now, "you" if mine else "owner", mine))

    for r in room.db.execute(
            "SELECT t.id,t.title,t.status,t.owner_id,t.updated,"
            "t.lease_expires,rm.name,rm.id,ow.name FROM tasks t "
            "JOIN rooms rm ON rm.id=t.room_id "
            "LEFT JOIN agents ow ON ow.id=t.owner_id "
            f"WHERE {vis} AND (t.status IN "
            "('Needs User','Blocked','In review') OR "
            "(t.status IN ('Claimed','In flight') "
            "AND t.lease_expires>0 AND t.lease_expires<=?))",
            (*vp, now)):
        tid, title, status, holder, updated, lease, rname, rid, hname = r
        if status == "Needs User":
            items.append(_item("needs_user", tid, title, rname, rid,
                               updated, now,
                               "you" if owner else "owner", owner,
                               detail=f"held by {hname}" if hname else ""))
        elif status == "Blocked":
            items.append(_item("blocked_task", tid, title, rname, rid,
                               updated, now, "you" if owner else "owner",
                               owner,
                               detail=f"held by {hname}" if hname else ""))
        elif status == "In review":
            if holder == actor["id"]:
                continue  # builder never verifies own work
            items.append(_item("in_review", tid, title, rname, rid,
                               updated, now, "you", True,
                               detail=f"built by {hname}" if hname else ""))
        else:  # expired lease: holder went silent, work is reclaimable
            items.append(_item("stale_claim", tid, title, rname, rid,
                               lease, now, "you", True,
                               detail=f"lease expired; last holder {hname}"
                               if hname else "lease expired"))

    # Latest run per conversation only: a superseded blocked run must
    # not haunt the queue after the partner recovered.
    if room.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                       "AND name='runs'").fetchone():
        for r in room.db.execute(
                "SELECT r.id,r.status,r.current_step,r.heartbeat,"
                "c.id,c.title,rm.name,rm.id,a.name FROM runs r "
                "JOIN conversations c ON c.id=r.conv_id "
                "JOIN rooms rm ON rm.id=c.room_id "
                "JOIN agents a ON a.id=r.agent_id "
                f"WHERE {vis} AND r.status IN ('blocked','failed','waiting') "
                "AND r.id=(SELECT r2.id FROM runs r2 WHERE r2.conv_id=r.conv_id "
                "ORDER BY r2.started DESC,r2.rowid DESC LIMIT 1) "
                "AND c.archived=0", vp):
            kind = "waiting_run" if r[1] == "waiting" else "blocked_run"
            items.append(_item(kind, r[0], r[5], r[6], r[7], r[3], now,
                               "you" if owner else "owner", owner,
                               detail=r[2] or f"run {r[1]} by {r[8]}",
                               conversation_id=r[4]))

    # Cross-agent review + typed steering (review_steer.py). Metadata
    # only here: subject/session refs, never a title/note/body, so an
    # E2EE room stays body-blind in this queue too. Tables are
    # created lazily by that module; absent = nothing pending.
    tables = {r[0] for r in room.db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN "
        "('review_requests','steer_messages')")}
    if "review_requests" in tables:
        for r in room.db.execute(
                "SELECT rv.id,rv.subject_ref,rv.status,rv.created,"
                "rv.ack_deadline,rv.requester_id,rv.reviewer_id,"
                "rm.name,rm.id,req.name,rev.name FROM review_requests rv "
                "JOIN rooms rm ON rm.id=rv.room_id "
                "JOIN agents req ON req.id=rv.requester_id "
                "JOIN agents rev ON rev.id=rv.reviewer_id "
                f"WHERE {vis} AND rv.status IN "
                "('requested','acknowledged')", vp):
            (rid, subject, status, created, deadline, requester,
             reviewer, rname, room_id, req_name, rev_name) = r
            mine = reviewer == actor["id"]
            if not owner and not mine and requester != actor["id"]:
                continue  # only reviewer, requester and owner see it
            overdue = status == "requested" and now > int(deadline or now)
            items.append(_item(
                "review_escalated" if overdue else "review_request",
                rid, subject, rname, room_id, created, now,
                "you" if mine else rev_name, mine,
                detail=(f"ack overdue; requested by {req_name}"
                        if overdue else
                        f"{status}; requested by {req_name}"),
                tier="escalated" if overdue else None,
                action="close_review" if status == "acknowledged"
                else "ack_review"))
    if "steer_messages" in tables:
        for r in room.db.execute(
                "SELECT st.id,st.session_ref,st.mode,st.created,"
                "st.target_id,rm.name,rm.id,tg.name "
                "FROM steer_messages st "
                "JOIN rooms rm ON rm.id=st.room_id "
                "JOIN agents tg ON tg.id=st.target_id "
                f"WHERE {vis} AND st.status='pending'", vp):
            mine = r[4] == actor["id"]
            if not owner and not mine:
                continue  # only the named target (and owner) see it
            items.append(_item(
                "steer_pending", r[0], r[1], r[5], r[6], r[3], now,
                "you" if mine else r[7], mine,
                detail=f"{r[2]} steer for {r[7]}"))

    items.sort(key=lambda i: (i["rank"], -i["age_seconds"], i["ref"]))
    counts = {}
    for i in items:
        counts[i["kind"]] = counts.get(i["kind"], 0) + 1
    total = len(items)
    items = items[:CAP]
    return {"items": items, "counts": counts, "total": total,
            "truncated": total > CAP, "generated_at": now,
            "next_action": items[0] if items else None, "paused": False}
