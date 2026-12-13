"""Public rooms with moderation.

Public-read showcase rooms and moderated public-join rooms. Public rooms
are a publishing/discussion surface only: they never grant decision,
merge, release, or spending authority, tasks/decisions cannot be created
in them, and no private memory or secrets may be posted (secret scanner
plus personal-data blocks). AI authors are labelled on every message.

Owner controls: only the owner creates/configures public rooms, promotes
moderators, and holds the public kill switch (plus the existing room and
global emergency stops). Moderators approve joins and pending posts,
action reports, remove/restore content (takedown records), mute/ban, and
review appeals. Every action is recorded and auditable.

No anonymous signup and no public marketplace: participants are
owner-invited registered agents/humans, exactly like the rest of the room.
"""
import hashlib, json, re
from .core import _id, _now, _scan

REPORT_CATEGORIES = {"spam", "abuse", "harassment", "privacy", "copyright",
                     "impersonation", "other"}
POST_POLICIES = {"moderated", "members"}
MEMBER_ROLES = {"member", "trusted", "moderator"}
DEFAULT_RULES = ("Be respectful. No spam, harassment, impersonation, "
                 "personal data, or secrets. AI posts are labelled. "
                 "Moderators may remove content; appeals are reviewed.")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE_RE = re.compile(r"(?:\+\d[\d\s().-]{7,}\d|\b\d{3}[-. ]\d{3}[-. ]\d{4}\b)")
LINK_RE = re.compile(
    r"https?://|www\.|\b(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/\S*)?|"
    r"\b\d{1,3}(?:\.\d{1,3}){3}(?:/\S*)?", re.I)
MAX_PUBLIC_BODY = 2000

SCHEMA = """
CREATE TABLE IF NOT EXISTS public_room_settings(room_id TEXT PRIMARY KEY,
 rules TEXT, post_policy TEXT DEFAULT 'moderated',
 rate_limit_per_hour INTEGER DEFAULT 10, slowmode_seconds INTEGER DEFAULT 30,
 links_allowed INTEGER DEFAULT 0, created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS public_join_requests(id TEXT PRIMARY KEY,
 room_id TEXT, agent_id TEXT, reason TEXT, status TEXT DEFAULT 'pending',
 reviewed_by TEXT, review_note TEXT, created INTEGER, reviewed INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS idx_join_pending
 ON public_join_requests(room_id, agent_id) WHERE status='pending';
CREATE TABLE IF NOT EXISTS moderation_reports(id TEXT PRIMARY KEY,
 room_id TEXT, message_id TEXT, reporter_id TEXT, category TEXT, details TEXT,
 status TEXT DEFAULT 'open', resolution TEXT, resolved_by TEXT,
 created INTEGER, resolved INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS idx_report_once
 ON moderation_reports(message_id, reporter_id);
CREATE TABLE IF NOT EXISTS moderation_actions(id TEXT PRIMARY KEY,
 room_id TEXT, message_id TEXT, target_agent_id TEXT, action TEXT,
 category TEXT, reason TEXT, actor_id TEXT, created INTEGER);
CREATE TABLE IF NOT EXISTS moderation_appeals(id TEXT PRIMARY KEY,
 action_id TEXT, appellant_id TEXT, reason TEXT, status TEXT DEFAULT 'pending',
 reviewed_by TEXT, review_note TEXT, created INTEGER, reviewed INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS idx_appeal_once
 ON moderation_appeals(action_id);
"""

def _ensure(room):
    room.db.executescript(SCHEMA)
    # Legacy public rooms get safe defaults; existing history is hidden
    # until a moderator approves it (never silently published).
    for r in room.db.execute(
            "SELECT id FROM rooms WHERE visibility LIKE 'public%'"):
        # Settings only: never auto-promote the creator. Only the owner
        # promotes moderators, and demotion must stick.
        room.db.execute(
            "INSERT OR IGNORE INTO public_room_settings VALUES(?,?,'moderated',10,30,0,?,?)",
            (r[0], DEFAULT_RULES, _now(), _now()))
    room.db.commit()

def is_public(rm):
    return str(rm.get("visibility", "")).startswith("public")

def public_paused(room):
    row = room.db.execute(
        "SELECT value FROM settings WHERE key='public_paused'").fetchone()
    return bool(row and row[0] == "1")

def _settings(room, room_id):
    _ensure(room)
    row = room.db.execute(
        "SELECT * FROM public_room_settings WHERE room_id=?", (room_id,)).fetchone()
    if not row:
        room.db.execute(
            "INSERT INTO public_room_settings VALUES(?,?,'moderated',10,30,0,?,?)",
            (room_id, DEFAULT_RULES, _now(), _now())); room.db.commit()
        row = room.db.execute(
            "SELECT * FROM public_room_settings WHERE room_id=?", (room_id,)).fetchone()
    return dict(row)

def membership(room, room_id, agent_id):
    row = room.db.execute(
        "SELECT * FROM members WHERE room_id=? AND agent_id=?",
        (room_id, agent_id)).fetchone()
    return dict(row) if row else None

def _fresh(room, actor):
    agent = room._agent(actor["id"])
    if agent["revoked"]:
        raise PermissionError("agent revoked")
    return agent

def _owner(room, actor):
    agent = _fresh(room, actor)
    if agent["role"] != "owner":
        raise PermissionError("owner only")
    return agent

def effective_status(m):
    if m and m["status"] == "muted" and (m["muted_until"] or 0) <= _now():
        return "active"  # expired mute: privileges and posting agree again
    return m["status"] if m else None

def is_moderator(room, actor, rm):
    agent = room._agent(actor["id"])
    if agent["role"] == "owner":
        return True
    m = membership(room, rm["id"], actor["id"])
    return bool(m and m["role"] == "moderator" and effective_status(m) == "active")

def _require_moderator(room, actor, rm):
    agent = _fresh(room, actor)
    if not is_public(rm):
        raise ValueError("not a public room")
    if not is_moderator(room, agent, rm):
        raise PermissionError("moderator or owner only")
    if agent["role"] != "owner" and room._paused(agent, room._room(rm["id"])):
        raise PermissionError("paused by emergency stop")
    return agent

def _bool(value, field):
    if not isinstance(value, bool):
        raise ValueError(f"{field} must be true or false")
    return value

def _text(value, field, limit, required=True):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{field} required")
    if len(value) > limit:
        raise ValueError(f"{field} too long (max {limit})")
    _scan(value)
    if EMAIL_RE.search(value) or PHONE_RE.search(value):
        raise ValueError(f"personal data (email/phone) is not allowed in {field}")
    return value

def _int(value, lo, hi, field):
    if isinstance(value, bool):
        raise ValueError(f"{field} must be an integer")
    try:
        value = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be an integer")
    if not lo <= value <= hi:
        raise ValueError(f"{field} must be {lo}..{hi}")
    return value

def _owner_standing(room, rm, restrictive, lenient, message_id=None, target=None):
    """True when an owner restrictive action stands since the last owner
    lenient action. Intervening moderator actions never clear it, so a
    moderator cannot launder an owner sanction by inserting their own."""
    actions = tuple(restrictive) + tuple(lenient)
    q = ",".join("?" * len(actions))
    sql = (f"SELECT ac.action FROM moderation_actions ac "
           f"JOIN agents a ON a.id=ac.actor_id WHERE ac.room_id=? "
           f"AND a.role='owner' AND ac.action IN ({q})")
    params = [rm["id"], *actions]
    if message_id is not None:
        sql += " AND ac.message_id=?"; params.append(message_id)
    if target is not None:
        sql += " AND ac.target_agent_id=?"; params.append(target)
    # Upheld appeals / conversion tombstones only stand for their original
    # sanction type, recorded in category (ban->banned, mute->muted).
    for special, cats in (("appeal_upheld", [a for a in restrictive
                                             if a not in ("appeal_upheld",
                                                          "sanction_tombstone")]),
                          ("sanction_tombstone",
                           [{"ban": "banned", "mute": "muted"}.get(a, a)
                            for a in restrictive
                            if a not in ("appeal_upheld", "sanction_tombstone")])):
        if special in restrictive and cats:
            sql += (f" AND (ac.action<>'{special}' OR ac.category IN (%s))"
                    % ",".join("?" * len(cats)))
            params += cats
    row = room.db.execute(sql + " ORDER BY ac.rowid DESC LIMIT 1", params).fetchone()
    return bool(row and row[0] in restrictive)

def owner_join_rejected(room, rm, agent_id):
    return _owner_standing(room, rm, ("join_rejected",), ("join_approved",),
                           target=agent_id)

def _owner_ban_standing(room, rm, agent_id):
    return _owner_standing(room, rm, ("ban", "appeal_upheld", "sanction_tombstone"),
                           ("unban",), target=agent_id)

def _owner_mute_until(room, rm, agent_id):
    """Latest expiry among standing owner mutes, or None. Max since the
    last owner unmute, so a short upheld mute never masks a longer one.
    An upheld appeal inherits the original mute's expiry; a tombstone
    carries it."""
    rows = room.db.execute(
        "SELECT ac.rowid,ac.action,ac.category,ac.reason "
        "FROM moderation_actions ac "
        "JOIN agents a ON a.id=ac.actor_id WHERE ac.room_id=? "
        "AND ac.target_agent_id=? AND a.role='owner' AND ac.action IN "
        "('mute','unmute','appeal_upheld','sanction_tombstone') "
        "ORDER BY ac.rowid DESC", (rm["id"], agent_id))
    best = None
    for rowid, action, category, reason in rows:
        if action == "unmute":
            break
        if action == "appeal_upheld":
            if category != "mute":
                continue
            until = None
            if reason and "|" in reason:
                try:
                    until = int(reason.split("|", 1)[0])
                except ValueError:
                    until = None
            if until is None:  # legacy: original mute preceding the appeal
                orig = room.db.execute(
                    "SELECT category FROM moderation_actions WHERE room_id=? "
                    "AND target_agent_id=? AND action='mute' AND rowid<? "
                    "ORDER BY rowid DESC LIMIT 1",
                    (rm["id"], agent_id, rowid)).fetchone()
                try:
                    until = int(orig[0]) if orig else _now() + 1
                except (TypeError, ValueError):
                    until = _now() + 1
        elif action == "sanction_tombstone":
            if category != "muted":
                continue
            try:
                until = int(reason)
            except (TypeError, ValueError):
                until = _now() + 1
        else:  # mute
            try:
                until = int(category)
            except (TypeError, ValueError):
                until = _now() + 1  # legacy mute without expiry
        best = until if best is None else max(best, until)
    return best

def owner_sanction_block(room, rm, agent_id):
    """Standing owner ban / unexpired owner mute, surviving visibility
    conversion (which deletes member rows). Returns reason or None."""
    if _owner_ban_standing(room, rm, agent_id):
        return "the owner banned this member; only the owner can re-admit them"
    until = _owner_mute_until(room, rm, agent_id)
    if until and until > _now():
        return "the owner muted this member; only the owner can re-admit them"
    return None

def standing_sanction(room, rm, agent_id):
    """Any standing ban / unexpired mute / join rejection, whoever set it.
    Plain creators must not launder moderator sanctions via a private
    interlude; moderators re-admitting in public is by design.
    Category-filtered per sanction type so an uphold/tombstone of one
    type never masks another."""
    def latest(where):
        return room.db.execute(
            "SELECT action,category,reason FROM moderation_actions "
            "WHERE room_id=? AND target_agent_id=? AND message_id IS NULL "
            f"AND ({where}) ORDER BY rowid DESC LIMIT 1",
            (rm["id"], agent_id)).fetchone()
    row = latest("action IN ('ban','unban') OR "
                 "(action='appeal_upheld' AND category='ban') OR "
                 "(action='sanction_tombstone' AND category='banned')")
    if row and row[0] != "unban":
        return "member is banned; re-admission is a moderator/owner decision"
    # Max mute expiry since the last unmute: a later short-expiry row
    # must not mask an earlier longer mute never lifted.
    best = None
    for action, category, reason in room.db.execute(
            "SELECT action,category,reason FROM moderation_actions "
            "WHERE room_id=? AND target_agent_id=? AND message_id IS NULL "
            "AND (action IN ('mute','unmute') OR "
            "(action='appeal_upheld' AND category='mute') OR "
            "(action='sanction_tombstone' AND category='muted')) "
            "ORDER BY rowid DESC", (rm["id"], agent_id)):
        if action == "unmute":
            break
        until = reason.split("|", 1)[0] if action == "appeal_upheld" else \
            reason if action == "sanction_tombstone" else category
        try:
            until = int(until)
        except (TypeError, ValueError):
            until = _now() + 1
        best = until if best is None else max(best, until)
    if best and best > _now():
        return "member is muted; re-admission is a moderator/owner decision"
    row = latest("action IN ('join_rejected','join_approved')")
    if row and row[0] == "join_rejected":
        return "applicant was rejected; re-admission is a moderator/owner decision"
    return None

def _record(room, rm, actor_id, action, message_id=None, target=None,
            category=None, reason=""):
    aid = _id()
    room.db.execute(
        "INSERT INTO moderation_actions VALUES(?,?,?,?,?,?,?,?,?)",
        (aid, rm["id"], message_id, target, action, category,
         str(reason)[:500], actor_id, _now()))
    room.db.commit()
    room._audit(actor_id, f"moderation_{action}", f"{rm['name']}:{message_id or target or ''}")
    return aid

# -- owner configuration / kill switch --------------------------------------
def configure(room, actor, room_id, rules=None, post_policy=None,
              rate_limit_per_hour=None, slowmode_seconds=None,
              links_allowed=None):
    _owner(room, actor)
    rm = room._room(room_id)
    if not is_public(rm):
        raise ValueError("not a public room")
    cur = _settings(room, rm["id"])
    rules = cur["rules"] if rules is None else _text(rules, "rules", 2000)
    post_policy = cur["post_policy"] if post_policy is None else post_policy
    if post_policy not in POST_POLICIES:
        raise ValueError(f"post_policy must be one of {sorted(POST_POLICIES)}")
    rate = cur["rate_limit_per_hour"] if rate_limit_per_hour is None else \
        _int(rate_limit_per_hour, 1, 60, "rate_limit_per_hour")
    slow = cur["slowmode_seconds"] if slowmode_seconds is None else \
        _int(slowmode_seconds, 0, 3600, "slowmode_seconds")
    links = cur["links_allowed"] if links_allowed is None else \
        (1 if _bool(links_allowed, "links_allowed") else 0)
    room.db.execute(
        "UPDATE public_room_settings SET rules=?,post_policy=?,"
        "rate_limit_per_hour=?,slowmode_seconds=?,links_allowed=?,updated=? "
        "WHERE room_id=?", (rules, post_policy, rate, slow, links, _now(), rm["id"]))
    room.db.commit()
    room._audit(actor["id"], "public_configure", rm["name"])
    return public_room_info(room, actor, rm["id"])

def set_public_paused(room, actor, paused=True):
    """Owner kill switch: hides/pauses every public room at once.
    Moderators and the owner can still work the queue."""
    _owner(room, actor); _ensure(room); _bool(paused, "paused")
    room.db.execute("INSERT OR REPLACE INTO settings VALUES('public_paused',?)",
                    ("1" if paused else "0",))
    room.db.commit()
    room._audit(actor["id"], "public_kill_switch", "paused" if paused else "resumed")
    return {"ok": True, "public_paused": bool(paused)}

def set_visibility(room, actor, room_id, visibility):
    """Owner-only visibility change. Going public never publishes existing
    history: prior messages become pending until moderated, and a room
    with tasks/decisions (private ops) cannot go public at all."""
    _owner(room, actor); _ensure(room)
    from .core import VISIBILITIES
    if visibility not in VISIBILITIES:
        raise ValueError("bad visibility")
    rm = room._room(room_id)
    if rm["e2ee"] and visibility.startswith("public"):
        raise ValueError("E2EE rooms are private/invite-only, never public")
    if visibility.startswith("public") and not is_public(rm):
        from .automation import _ensure as _ensure_auto; _ensure_auto(room)
        from .github_sync import _ensure as _ensure_gh; _ensure_gh(room)
        ops = room.db.execute(
            "SELECT (SELECT COUNT(*) FROM tasks WHERE room_id=?) + "
            "(SELECT COUNT(*) FROM decisions WHERE room_id=?) + "
            "(SELECT COUNT(*) FROM automation_recipes WHERE room_id=?) + "
            "(SELECT COUNT(*) FROM writeback_proposals WHERE room_id=?) + "
            "(SELECT COUNT(*) FROM sync_items WHERE room_id=?)",
            (rm["id"],) * 5).fetchone()[0]
        if ops:
            raise PermissionError(
                "room has tasks/decisions/automation/GitHub sync (private ops); "
                "create a fresh public room instead")
        room.db.execute(
            "UPDATE messages SET moderation_status='pending' WHERE room_id=? "
            "AND moderation_status='visible'", (rm["id"],))
    was_public = is_public(rm)
    room.db.execute("UPDATE rooms SET visibility=? WHERE id=?", (visibility, rm["id"]))
    if was_public and not visibility.startswith("public"):
        # Public membership never becomes private-ops membership: only the
        # owner carries over. Pending/removed bodies stay hidden (core
        # list_messages enforces moderation_status in every room).
        # Standing owner sanctions are tombstoned first so deleting the
        # member rows cannot launder a ban/mute on a later round-trip.
        sanctioned = [r[0] for r in room.db.execute(
            "SELECT m.agent_id FROM members m "
            "JOIN agents a ON a.id=m.agent_id WHERE m.room_id=? "
            "AND a.role<>'owner' AND m.status IN ('banned','muted')",
            (rm["id"],))]
        room.db.execute(
            "DELETE FROM members WHERE room_id=? AND agent_id NOT IN "
            "(SELECT id FROM agents WHERE role='owner')", (rm["id"],))
        room.db.commit()
        for agent_id in sanctioned:
            if _owner_ban_standing(room, rm, agent_id):
                _record(room, rm, actor["id"], "sanction_tombstone",
                        target=agent_id, category="banned", reason="0")
            until = _owner_mute_until(room, rm, agent_id)
            if until and until > _now():
                _record(room, rm, actor["id"], "sanction_tombstone",
                        target=agent_id, category="muted", reason=str(until))
    room.db.commit()
    if visibility.startswith("public") and not was_public:
        # Fail closed: members inserted during a private interlude do not
        # carry into public past a standing owner sanction/rejection.
        for (agent_id,) in room.db.execute(
                "SELECT m.agent_id FROM members m JOIN agents a ON a.id=m.agent_id "
                "WHERE m.room_id=? AND a.role<>'owner'", (rm["id"],)).fetchall():
            if owner_sanction_block(room, rm, agent_id) or \
                    owner_join_rejected(room, rm, agent_id):
                room.db.execute(
                    "DELETE FROM members WHERE room_id=? AND agent_id=?",
                    (rm["id"], agent_id))
        room.db.execute(
            "UPDATE public_join_requests SET status='approved',reviewed_by=? "
            "WHERE room_id=? AND status='pending' AND agent_id IN "
            "(SELECT agent_id FROM members WHERE room_id=?)",
            (actor["id"], rm["id"], rm["id"]))
        room.db.commit()
    if visibility.startswith("public"):
        _settings(room, rm["id"])
        room.db.execute(
            "INSERT OR IGNORE INTO members(room_id,agent_id,role,status) VALUES(?,?,'moderator','active')",
            (rm["id"], actor["id"]))
        room.db.execute(
            "UPDATE members SET role='moderator' WHERE room_id=? AND agent_id=?",
            (rm["id"], actor["id"]))
        room.db.commit()
    room._audit(actor["id"], "set_visibility", f"{rm['name']}:{visibility}")
    return {"ok": True, "room": rm["name"], "visibility": visibility}

# -- discovery / reading ------------------------------------------------------
def public_room_info(room, actor, room_id):
    agent = _fresh(room, actor)
    rm = room._room(room_id)
    if not is_public(rm):
        raise ValueError("not a public room")
    m = membership(room, rm["id"], agent["id"])
    if m and m["status"] == "banned" and agent["role"] != "owner":
        raise PermissionError("banned from this room")
    if public_paused(room) and not is_moderator(room, agent, rm):
        raise PermissionError("public rooms are paused by the owner")
    if agent["role"] != "owner" and room._paused(agent, rm):
        raise PermissionError("paused by emergency stop")
    s = _settings(room, rm["id"])
    return {"room_id": rm["id"], "name": rm["name"], "visibility": rm["visibility"],
            "rules": s["rules"], "post_policy": s["post_policy"],
            "rate_limit_per_hour": s["rate_limit_per_hour"],
            "slowmode_seconds": s["slowmode_seconds"],
            "links_allowed": bool(s["links_allowed"]),
            "paused": bool(rm["paused"]), "public_paused": public_paused(room),
            "your_role": m["role"] if m else None,
            "your_status": effective_status(m) if m else None,
            "members": room.db.execute(
                "SELECT COUNT(*) FROM members WHERE room_id=? AND status!='banned'",
                (rm["id"],)).fetchone()[0],
            "authority": "none: public rooms never grant decision/merge/release/spending authority"}

def list_public_rooms(room, actor):
    agent = _fresh(room, actor); _ensure(room)
    if agent["role"] != "owner" and room._paused(agent):
        raise PermissionError("paused by emergency stop")
    if public_paused(room) and agent["role"] != "owner":
        # Moderators of a specific room can still reach its queue directly.
        rows = room.db.execute(
            "SELECT r.id FROM rooms r JOIN members m ON m.room_id=r.id "
            "WHERE r.visibility LIKE 'public%' AND m.agent_id=? "
            "AND m.role='moderator' AND (m.status='active' OR "
            "(m.status='muted' AND COALESCE(m.muted_until,0)<=?))",
            (agent["id"], _now()))
    else:
        rows = room.db.execute(
            "SELECT id FROM rooms WHERE visibility LIKE 'public%' ORDER BY created")
    out = []
    for (rid,) in rows:
        try:
            out.append(public_room_info(room, agent, rid))
        except PermissionError:
            continue  # banned rooms are not listed to the banned agent
    return out

def guard_read(room, actor, rm):
    """Called by core list_messages for public rooms."""
    agent = _fresh(room, actor); _ensure(room)
    m = membership(room, rm["id"], agent["id"])
    if m and m["status"] == "banned" and agent["role"] != "owner":
        raise PermissionError("banned from this room")
    if public_paused(room) and not is_moderator(room, agent, rm):
        raise PermissionError("public rooms are paused by the owner")
    if agent["role"] != "owner" and room._paused(agent, room._room(rm["id"])):
        raise PermissionError("paused by emergency stop")
    return agent

def visible_messages(room, actor, rm, limit):
    agent = guard_read(room, actor, rm)
    mod = is_moderator(room, agent, rm)
    visible_sql = "" if mod else (
        " AND (COALESCE(m.moderation_status,'visible')!='pending' "
        "OR m.agent_id=?)")
    params = (rm["id"],) if mod else (rm["id"], agent["id"])
    rows = room.db.execute(
        "SELECT m.*,a.name AS author,a.kind AS author_kind_current "
        "FROM messages m JOIN agents a ON a.id=m.agent_id "
        f"WHERE m.room_id=?{visible_sql} ORDER BY m.created DESC, m.rowid DESC LIMIT ?",
        (*params, limit))
    out = []
    for r in rows:
        d = dict(r)
        status = d.get("moderation_status") or "visible"
        if status == "pending" and not mod and d["agent_id"] != agent["id"]:
            continue
        if status == "removed" and not mod:
            d["body"] = "[removed by moderation]"
        d["moderation_status"] = status
        d["ai_generated"] = bool(d.get("ai_generated"))
        d["author_label"] = "AI" if d["ai_generated"] else "Human"
        out.append(d)
    return out[::-1]

# -- posting guard --------------------------------------------------------------
def guard_post(room, actor, rm, body, kind):
    """Returns moderation_status for the new message. Raises on abuse."""
    agent = _fresh(room, actor); _ensure(room)
    if public_paused(room):
        raise PermissionError("public rooms are paused by the owner")
    if kind not in ("note", "status", "result", "digest"):
        raise ValueError("public message kind must be note/status/result/digest")
    body = body or ""
    if not isinstance(body, str) or not body.strip():
        raise ValueError("public message body required")
    if len(body) > MAX_PUBLIC_BODY:
        raise ValueError(f"public message too long (max {MAX_PUBLIC_BODY})")
    _scan(body)
    if EMAIL_RE.search(body) or PHONE_RE.search(body):
        raise ValueError("personal data (email/phone) is not allowed in public rooms")
    m = membership(room, rm["id"], agent["id"])
    if agent["role"] != "owner":
        if not m:
            raise PermissionError(
                "join first: public-read rooms post by members only; "
                "public-join needs an approved join request")
        if m["status"] == "banned":
            raise PermissionError("banned from this room")
        if effective_status(m) == "muted":
            raise PermissionError("muted in this room")
    s = _settings(room, rm["id"])
    role = "moderator" if agent["role"] == "owner" else (m["role"] if m else "member")
    if agent["role"] != "owner":
        if len(LINK_RE.findall(body)) > 5:
            raise ValueError("too many links (spam control)")
        digest = hashlib.sha256(re.sub(r"[^a-z0-9]+", " ", body.strip().lower()).encode()).hexdigest()
        for (old,) in room.db.execute(
                "SELECT body FROM messages WHERE agent_id=? AND created>? AND room_id IN "
                "(SELECT id FROM rooms WHERE visibility LIKE 'public%')",
                (agent["id"], _now() - 86400)):
            if hashlib.sha256(re.sub(r"[^a-z0-9]+", " ", (old or "").strip().lower()).encode()).hexdigest() == digest:
                raise ValueError("duplicate post blocked (spam control)")
    if role == "moderator" and agent["role"] != "owner":
        recent = room.db.execute(
            "SELECT COUNT(*) FROM messages WHERE room_id=? AND agent_id=? AND created>?",
            (rm["id"], agent["id"], _now() - 3600)).fetchone()[0]
        if recent >= 120:
            raise PermissionError("rate limit reached for this room; try later")
    if role in ("member", "trusted"):
        if role == "member" and not s["links_allowed"] and LINK_RE.search(body):
            raise ValueError("links are not allowed for new members in this room")
        if len(LINK_RE.findall(body)) > 2:
            raise ValueError("too many links (spam control)")
        now = _now()
        cap = s["rate_limit_per_hour"] if role == "member" else min(120, s["rate_limit_per_hour"] * 5)
        recent = room.db.execute(
            "SELECT COUNT(*) FROM messages WHERE room_id=? AND agent_id=? AND created>?",
            (rm["id"], agent["id"], now - 3600)).fetchone()[0]
        if recent >= cap:
            raise PermissionError("rate limit reached for this room; try later")
        last = room.db.execute(
            "SELECT MAX(created) FROM messages WHERE room_id=? AND agent_id=?",
            (rm["id"], agent["id"])).fetchone()[0]
        slow = s["slowmode_seconds"] if role == "member" else min(s["slowmode_seconds"], 5)
        if last and slow and now - last < slow:
            raise PermissionError("slowmode: wait before posting again")
    if s["post_policy"] == "moderated" and role == "member":
        return "pending"
    return "visible"

# -- joins ----------------------------------------------------------------------
def request_join(room, actor, room_id, reason=""):
    agent = _fresh(room, actor); _ensure(room)
    room._require_active(agent)
    rm = room._room(room_id)
    if rm["visibility"] != "public-join":
        raise ValueError("only public-join rooms take join requests; public-read is readable without joining")
    if public_paused(room):
        raise PermissionError("public rooms are paused by the owner")
    if rm["paused"]:
        raise PermissionError("paused by emergency stop")
    reason = _text(reason or "I would like to join.", "reason", 500)
    m = membership(room, rm["id"], agent["id"])
    if m and m["status"] == "banned":
        raise PermissionError("banned from this room")
    if m and effective_status(m) in ("active", "muted"):
        return {"ok": True, "status": "already_member", "room": rm["name"]}
    recent = room.db.execute(
        "SELECT COUNT(*) FROM public_join_requests WHERE agent_id=? AND created>?",
        (agent["id"], _now() - 86400)).fetchone()[0]
    if recent >= 3:
        raise PermissionError("join request rate limit reached; try tomorrow")
    pending = room.db.execute(
        "SELECT id FROM public_join_requests WHERE room_id=? AND agent_id=? AND status='pending'",
        (rm["id"], agent["id"])).fetchone()
    if pending:
        return {"ok": True, "status": "pending", "request_id": pending[0], "room": rm["name"]}
    rid = _id()
    room.db.execute(
        "INSERT INTO public_join_requests VALUES(?,?,?,?,'pending',NULL,NULL,?,NULL)",
        (rid, rm["id"], agent["id"], reason, _now())); room.db.commit()
    room._audit(agent["id"], "public_join_request", rm["name"])
    return {"ok": True, "status": "pending", "request_id": rid, "room": rm["name"]}

def review_join(room, actor, request_id, approve=True, note=""):
    _ensure(room); _bool(approve, "approve")
    row = room.db.execute(
        "SELECT * FROM public_join_requests WHERE id=?", (request_id,)).fetchone()
    if not row:
        raise ValueError("unknown join request")
    req = dict(row); rm = room._room(req["room_id"])
    _require_moderator(room, actor, rm)
    if req["status"] != "pending":
        raise ValueError("join request already reviewed")
    if not approve:
        current = membership(room, rm["id"], req["agent_id"])
        if current and effective_status(current) in ("active", "muted"):
            raise ValueError(
                "applicant is already a member; moderate the member instead")
    if approve:
        if actor["role"] != "owner" and owner_join_rejected(room, rm, req["agent_id"]):
            raise PermissionError(
                "the owner rejected this applicant; only the owner can approve them")
        if actor["role"] != "owner":
            block = owner_sanction_block(room, rm, req["agent_id"])
            if block:
                raise PermissionError(block)
        if rm["visibility"] != "public-join":
            raise ValueError("room is no longer public-join; join approval refused")
        current = membership(room, rm["id"], req["agent_id"])
        if current and current["status"] == "banned":
            raise PermissionError("applicant is banned; unban through moderation first")
        if current and effective_status(current) == "muted":
            raise PermissionError("applicant is muted; join approval refused")
        if current and effective_status(current) in ("active", "muted"):
            raise ValueError("applicant is already a member")
    note = _text(note or "", "note", 500, required=False)
    status = "approved" if approve else "rejected"
    cur = room.db.execute(
        "UPDATE public_join_requests SET status=?,reviewed_by=?,review_note=?,reviewed=? "
        "WHERE id=? AND status='pending'", (status, actor["id"], note, _now(), request_id))
    if cur.rowcount != 1:
        room.db.rollback(); raise ValueError("join request already reviewed")
    if approve:
        room.db.execute(
            "INSERT INTO members(room_id,agent_id,role,status,muted_until) "
            "VALUES(?,?,'member','active',0)",
            (rm["id"], req["agent_id"]))
    room.db.commit()
    _record(room, rm, actor["id"], f"join_{status}", target=req["agent_id"], reason=note)
    if approve and actor["role"] == "owner" and \
            owner_sanction_block(room, rm, req["agent_id"]):
        _record(room, rm, actor["id"], "unban", target=req["agent_id"],
                reason="owner re-admission")
        _record(room, rm, actor["id"], "unmute", target=req["agent_id"],
                reason="owner re-admission")
    return {"ok": True, "status": status, "room": rm["name"]}

# -- reports / takedown / appeals ------------------------------------------------
def _message(room, message_id):
    row = room.db.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone()
    if not row:
        raise ValueError("unknown message")
    return dict(row)

def report_message(room, actor, message_id, category="other", details=""):
    agent = _fresh(room, actor); _ensure(room)
    room._require_active(agent)
    msg = _message(room, message_id); rm = room._room(msg["room_id"])
    if not is_public(rm):
        raise ValueError("reports are for public rooms; private rooms go to the owner directly")
    guard_read(room, agent, rm)
    if (msg.get("moderation_status") or "visible") != "visible":
        raise ValueError("only visible public messages can be reported")
    if msg["agent_id"] == agent["id"]:
        raise ValueError("cannot report your own message")
    if category not in REPORT_CATEGORIES:
        raise ValueError(f"category must be one of {sorted(REPORT_CATEGORIES)}")
    details = _text(details or "", "details", 1000, required=False)
    recent = room.db.execute(
        "SELECT COUNT(*) FROM moderation_reports WHERE reporter_id=? AND created>?",
        (agent["id"], _now() - 86400)).fetchone()[0]
    if recent >= 10:
        raise PermissionError("report rate limit reached; try tomorrow")
    rid = _id()
    try:
        room.db.execute(
            "INSERT INTO moderation_reports VALUES(?,?,?,?,?,?,'open',NULL,NULL,?,NULL)",
            (rid, rm["id"], message_id, agent["id"], category, details, _now()))
        room.db.commit()
    except Exception:
        room.db.rollback()
        raise ValueError("you already reported this message")
    room._audit(agent["id"], "moderation_report", f"{rm['name']}:{category}")
    return {"ok": True, "report_id": rid, "status": "open"}

def resolve_report(room, actor, report_id, action="dismiss", note=""):
    """action: dismiss | remove (takedown). Records the outcome."""
    _ensure(room)
    row = room.db.execute(
        "SELECT * FROM moderation_reports WHERE id=?", (report_id,)).fetchone()
    if not row:
        raise ValueError("unknown report")
    rep = dict(row); rm = room._room(rep["room_id"])
    _require_moderator(room, actor, rm)
    if rep["status"] != "open":
        raise ValueError("report already resolved")
    if action not in ("dismiss", "remove"):
        raise ValueError("action must be dismiss or remove")
    if actor["role"] != "owner":
        target_msg = _message(room, rep["message_id"])
        if room._agent(target_msg["agent_id"])["role"] == "owner":
            raise PermissionError("only the owner moderates owner posts")
        if target_msg["agent_id"] == actor["id"]:
            raise PermissionError("moderators cannot resolve reports on their own posts")
        author_m = membership(room, rm["id"], target_msg["agent_id"])
        if author_m and author_m["role"] == "moderator":
            raise PermissionError("only the owner moderates moderators' posts")
    note = _text(note or "", "note", 500, required=False)
    status = "dismissed" if action == "dismiss" else "actioned"
    cur = room.db.execute(
        "UPDATE moderation_reports SET status=?,resolution=?,resolved_by=?,resolved=? "
        "WHERE id=? AND status='open'", (status, note or action, actor["id"], _now(), report_id))
    if cur.rowcount != 1:
        room.db.rollback(); raise ValueError("report already resolved")
    action_id = None
    if action == "remove":
        msg = _message(room, rep["message_id"])
        cur2 = room.db.execute(
            "UPDATE messages SET moderation_status='removed' WHERE id=? "
            "AND COALESCE(moderation_status,'visible')='visible'", (msg["id"],))
        if cur2.rowcount != 1:
            room.db.rollback()
            raise ValueError("message is no longer visible; report cannot mint a second takedown")
        room.db.commit()
        action_id = _record(room, rm, actor["id"], "remove", message_id=msg["id"],
                            target=msg["agent_id"], category=rep["category"],
                            reason=note or f"report {report_id}")
    else:
        room.db.commit()
        action_id = _record(room, rm, actor["id"], "report_dismissed",
                            message_id=rep["message_id"], category=rep["category"],
                            reason=note)
    return {"ok": True, "status": status, "action_id": action_id}

def moderate_message(room, actor, message_id, action, reason=""):
    """approve | reject | remove | restore | purge (owner) a public message."""
    _ensure(room)
    msg = _message(room, message_id); rm = room._room(msg["room_id"])
    _require_moderator(room, actor, rm)
    if action not in ("approve", "reject", "remove", "restore", "purge"):
        raise ValueError("action must be approve/reject/remove/restore/purge")
    if actor["role"] != "owner":
        if room._agent(msg["agent_id"])["role"] == "owner":
            raise PermissionError("only the owner moderates owner posts")
        if msg["agent_id"] == actor["id"]:
            raise PermissionError("moderators cannot moderate their own posts")
        author_m = membership(room, rm["id"], msg["agent_id"])
        if author_m and author_m["role"] == "moderator" and msg["agent_id"] != actor["id"]:
            raise PermissionError("only the owner moderates moderators' posts")
    if action == "restore" and actor["role"] != "owner" and _owner_standing(
            room, rm, ("remove", "reject", "appeal_upheld"),
            ("restore",), message_id=message_id):
        raise PermissionError("only the owner reverses an owner takedown")
    if action == "restore" and msg["body"] == "[purged]":
        raise ValueError("purged content cannot be restored")
    if action == "purge":
        if actor["role"] != "owner":
            raise PermissionError("only the owner purges removed content")
        if (msg.get("moderation_status") or "visible") != "removed":
            raise ValueError("only removed content can be purged")
        room.db.execute("UPDATE messages SET body='[purged]' WHERE id=?", (message_id,))
        room.db.commit()
        aid = _record(room, rm, actor["id"], "purge", message_id=message_id,
                      target=msg["agent_id"], reason=_text(reason or "", "reason", 500, required=False))
        return {"ok": True, "action": "purge", "moderation_status": "removed", "action_id": aid}
    reason = _text(reason or "", "reason", 500, required=False)
    status = msg.get("moderation_status") or "visible"
    want = {"approve": ("pending", "visible"), "reject": ("pending", "removed"),
            "remove": ("visible", "removed"), "restore": ("removed", "visible")}[action]
    if status != want[0]:
        raise ValueError(f"cannot {action} a message that is {status}")
    cur = room.db.execute(
        "UPDATE messages SET moderation_status=? WHERE id=? AND moderation_status=?",
        (want[1], message_id, want[0]))
    if cur.rowcount != 1:
        room.db.rollback(); raise ValueError("message state changed")
    room.db.commit()
    aid = _record(room, rm, actor["id"], action, message_id=message_id,
                  target=msg["agent_id"], reason=reason)
    return {"ok": True, "action": action, "moderation_status": want[1], "action_id": aid}

def moderate_member(room, actor, room_id, agent_id, action, minutes=60, reason=""):
    """mute | ban | unban | unmute | trust | moderator | member (demote)."""
    _ensure(room)
    rm = room._room(room_id)
    agent = _require_moderator(room, actor, rm)
    target = room._agent(agent_id)
    if target["role"] == "owner":
        raise PermissionError("the owner cannot be moderated")
    if agent_id == actor["id"]:
        raise PermissionError("cannot moderate yourself")
    m = membership(room, rm["id"], agent_id)
    if not m:
        raise ValueError("not a room member")
    if m["role"] == "moderator" and agent["role"] != "owner":
        raise PermissionError("only the owner moderates moderators")
    reason = _text(reason or "", "reason", 500, required=False)
    status = effective_status(m)
    if action == "mute" and status not in ("active", "muted"):
        raise ValueError(f"cannot mute a {status} member (ban is not lifted by mute)")
    if action == "ban" and status == "banned":
        raise ValueError("member is already banned")
    if action == "unban" and status != "banned":
        raise ValueError("only a banned member can be unbanned")
    if action == "unmute" and status != "muted":
        raise ValueError("only a muted member can be unmuted")
    if action in ("unban", "unmute") and agent["role"] != "owner" and \
            _owner_standing(room, rm,
                            ("ban", "appeal_upheld") if action == "unban"
                            else ("mute", "appeal_upheld"),
                            (action,), target=agent_id):
        raise PermissionError("only the owner reverses an owner ban/mute")
    if action == "trust" and agent["role"] != "owner" and (
            owner_join_rejected(room, rm, agent_id)
            or owner_sanction_block(room, rm, agent_id)
            or _owner_standing(
                room, rm, ("member",), ("trust", "moderator"), target=agent_id)):
        raise PermissionError(
            "only the owner reverses an owner rejection/demotion")
    if action in ("trust", "moderator", "member") and status == "banned":
        raise ValueError("cannot change the role of a banned member; unban first")
    until = None
    if action == "mute":
        minutes = _int(minutes, 1, 43200, "minutes")
        until = max(_now() + minutes * 60, m["muted_until"] or 0)
        room.db.execute(
            "UPDATE members SET status='muted',muted_until=? WHERE room_id=? AND agent_id=?",
            (until, rm["id"], agent_id))
    elif action == "ban":
        room.db.execute(
            "UPDATE members SET status='banned' WHERE room_id=? AND agent_id=?",
            (rm["id"], agent_id))
    elif action == "unban":
        # A still-standing mute survives the ban/unban round trip.
        if (m["muted_until"] or 0) > _now():
            room.db.execute(
                "UPDATE members SET status='muted' WHERE room_id=? AND agent_id=?",
                (rm["id"], agent_id))
        else:
            room.db.execute(
                "UPDATE members SET status='active',muted_until=0 WHERE room_id=? AND agent_id=?",
                (rm["id"], agent_id))
    elif action == "unmute":
        room.db.execute(
            "UPDATE members SET status='active',muted_until=0 WHERE room_id=? AND agent_id=?",
            (rm["id"], agent_id))
    elif action in ("trust", "moderator", "member"):
        if action == "moderator" and agent["role"] != "owner":
            raise PermissionError("only the owner promotes moderators")
        role = {"trust": "trusted", "moderator": "moderator", "member": "member"}[action]
        room.db.execute(
            "UPDATE members SET role=? WHERE room_id=? AND agent_id=?",
            (role, rm["id"], agent_id))
    else:
        raise ValueError("action must be mute/ban/unban/unmute/trust/moderator/member")
    room.db.commit()
    aid = _record(room, rm, actor["id"], action, target=agent_id, reason=reason,
                  category=str(until) if action == "mute" else None)
    return {"ok": True, "action": action, "action_id": aid,
            "member": membership(room, rm["id"], agent_id)}

def my_moderation_actions(room, actor):
    """Actions affecting the caller, so they can appeal without a
    moderator handing them the action ID. No removed bodies included."""
    agent = _fresh(room, actor); _ensure(room)
    rows = room.db.execute(
        "SELECT ac.id,ac.room_id,r.name AS room,ac.message_id,ac.action,"
        "ac.category,ac.reason,ac.created,ap.status AS appeal_status "
        "FROM moderation_actions ac JOIN rooms r ON r.id=ac.room_id "
        "LEFT JOIN moderation_appeals ap ON ap.action_id=ac.id "
        "WHERE ac.target_agent_id=? ORDER BY ac.created DESC, ac.rowid DESC LIMIT 100",
        (agent["id"],))
    out = []
    for r in rows:
        d = dict(r)
        d["appealable"] = d["action"] in ("remove", "reject", "mute", "ban") \
            and d["appeal_status"] is None
        out.append(d)
    return out

def appeal_action(room, actor, action_id, reason):
    agent = _fresh(room, actor); _ensure(room)
    room._require_active(agent)
    row = room.db.execute(
        "SELECT * FROM moderation_actions WHERE id=?", (action_id,)).fetchone()
    if not row:
        raise ValueError("unknown moderation action")
    act = dict(row)
    if act["target_agent_id"] != agent["id"]:
        raise PermissionError("only the affected member can appeal")
    if act["action"] not in ("remove", "reject", "mute", "ban"):
        raise ValueError("this action cannot be appealed")
    reason = _text(reason, "reason", 1000)
    aid = _id()
    try:
        room.db.execute(
            "INSERT INTO moderation_appeals VALUES(?,?,?,?,'pending',NULL,NULL,?,NULL)",
            (aid, action_id, agent["id"], reason, _now())); room.db.commit()
    except Exception:
        room.db.rollback(); raise ValueError("this action was already appealed (once per action)")
    room._audit(agent["id"], "moderation_appeal", action_id)
    return {"ok": True, "appeal_id": aid, "status": "pending"}

def review_appeal(room, actor, appeal_id, uphold=True, note=""):
    _ensure(room); _bool(uphold, "uphold")
    row = room.db.execute(
        "SELECT ap.*,ac.room_id,ac.message_id,ac.target_agent_id,ac.action "
        "FROM moderation_appeals ap JOIN moderation_actions ac ON ac.id=ap.action_id "
        "WHERE ap.id=?", (appeal_id,)).fetchone()
    if not row:
        raise ValueError("unknown appeal")
    ap = dict(row); rm = room._room(ap["room_id"])
    _require_moderator(room, actor, rm)
    if ap["status"] != "pending":
        raise ValueError("appeal already reviewed")
    original = dict(room.db.execute(
        "SELECT rowid,* FROM moderation_actions WHERE id=?", (ap["action_id"],)).fetchone())
    if actor["role"] != "owner" and room._agent(original["actor_id"])["role"] == "owner":
        raise PermissionError("only the owner reviews appeals of owner actions")
    if original["actor_id"] == actor["id"] and actor["role"] != "owner":
        raise PermissionError("the moderator who acted cannot review the appeal")
    if actor["role"] != "owner":
        appellant_m = membership(room, rm["id"], ap["appellant_id"])
        if (appellant_m and appellant_m["role"] == "moderator") or \
                original["actor_id"] == ap["target_agent_id"]:
            raise PermissionError(
                "only the owner reviews appeals involving moderator posts/actions")
    newer = room.db.execute(
        "SELECT 1 FROM moderation_actions WHERE rowid>? AND room_id=? AND "
        "action IN ('remove','reject','mute','ban') AND "
        "((message_id IS NOT NULL AND message_id=?) OR "
        " (target_agent_id IS NOT NULL AND target_agent_id=? AND message_id IS NULL))",
        (original["rowid"], rm["id"], ap["message_id"], ap["target_agent_id"])).fetchone()
    if newer and actor["role"] != "owner":
        raise ValueError("a newer moderation action supersedes this appeal; owner review only")
    if uphold and actor["role"] != "owner":
        # Uphold re-applies the sanction; it must never reverse an owner lift.
        lifted = room.db.execute(
            "SELECT 1 FROM moderation_actions ac JOIN agents a ON a.id=ac.actor_id "
            "WHERE ac.rowid>? AND ac.room_id=? AND a.role='owner' AND "
            "ac.action IN ('unmute','unban','restore','appeal_overturned','join_approved') AND "
            "((ac.message_id IS NOT NULL AND ac.message_id=?) OR "
            " (ac.target_agent_id IS NOT NULL AND ac.target_agent_id=? "
            "  AND ac.message_id IS NULL))",
            (original["rowid"], rm["id"], ap["message_id"],
             ap["target_agent_id"])).fetchone()
        if lifted:
            raise PermissionError(
                "the owner already lifted this sanction; owner review only")
    if not uphold and actor["role"] != "owner":
        if ap["action"] in ("mute", "ban") and \
                owner_sanction_block(room, rm, ap["target_agent_id"]):
            raise PermissionError(
                "a standing owner sanction covers this member; owner review only")
        if ap["action"] in ("remove", "reject") and ap["message_id"] and \
                _owner_standing(room, rm, ("remove", "reject", "appeal_upheld"),
                                ("restore",), message_id=ap["message_id"]):
            raise PermissionError(
                "a standing owner takedown covers this post; owner review only")
    if not uphold:
        if newer:
            raise ValueError("a newer moderation action supersedes this one; appeal cannot overturn it")
        if ap["action"] in ("remove", "reject") and ap["message_id"]:
            msg = _message(room, ap["message_id"])
            if msg["body"] == "[purged]":
                raise ValueError("purged content cannot be restored")
            if (msg.get("moderation_status") or "visible") != "removed":
                raise ValueError("content is no longer removed; nothing to overturn")
        if ap["action"] in ("mute", "ban"):
            current = membership(room, rm["id"], ap["target_agent_id"])
            want = "muted" if ap["action"] == "mute" else "banned"
            if not current or current["status"] != want:
                raise ValueError("member sanction changed since; nothing to overturn")
    note = _text(note or "", "note", 500, required=False)
    status = "upheld" if uphold else "overturned"
    cur = room.db.execute(
        "UPDATE moderation_appeals SET status=?,reviewed_by=?,review_note=?,reviewed=? "
        "WHERE id=? AND status='pending'", (status, actor["id"], note, _now(), appeal_id))
    if cur.rowcount != 1:
        room.db.rollback(); raise ValueError("appeal already reviewed")
    if not uphold:  # overturn: undo the original action
        if ap["action"] in ("remove", "reject") and ap["message_id"]:
            room.db.execute(
                "UPDATE messages SET moderation_status='visible' WHERE id=?",
                (ap["message_id"],))
        if ap["action"] == "mute":
            room.db.execute(
                "UPDATE members SET status='active',muted_until=0 "
                "WHERE room_id=? AND agent_id=?", (rm["id"], ap["target_agent_id"]))
        if ap["action"] == "ban":
            current = membership(room, rm["id"], ap["target_agent_id"])
            if current and (current["muted_until"] or 0) > _now():
                room.db.execute(
                    "UPDATE members SET status='muted' "
                    "WHERE room_id=? AND agent_id=?", (rm["id"], ap["target_agent_id"]))
            else:
                room.db.execute(
                    "UPDATE members SET status='active',muted_until=0 "
                    "WHERE room_id=? AND agent_id=?", (rm["id"], ap["target_agent_id"]))
    if uphold:  # re-apply if lifted/extended since the original action
        if ap["action"] == "mute":
            try:
                until = int(original.get("category"))
            except (TypeError, ValueError):
                until = 0
            current = membership(room, rm["id"], ap["target_agent_id"])
            if current and current["status"] != "banned" and until > _now():
                room.db.execute(
                    "UPDATE members SET status='muted',muted_until=MAX(muted_until,?) "
                    "WHERE room_id=? AND agent_id=?",
                    (until, rm["id"], ap["target_agent_id"]))
            note = f"{until}|{note}"
        elif ap["action"] == "ban":
            room.db.execute(
                "UPDATE members SET status='banned' WHERE room_id=? AND agent_id=?",
                (rm["id"], ap["target_agent_id"]))
        elif ap["action"] in ("remove", "reject") and ap["message_id"]:
            room.db.execute(
                "UPDATE messages SET moderation_status='removed' WHERE id=? "
                "AND body<>'[purged]'", (ap["message_id"],))
    room.db.commit()
    _record(room, rm, actor["id"], f"appeal_{status}",
            message_id=ap["message_id"], target=ap["target_agent_id"],
            category=ap["action"], reason=note)
    if not uphold:
        lenient = {"remove": "restore", "reject": "restore",
                   "mute": "unmute", "ban": "unban"}[ap["action"]]
        _record(room, rm, actor["id"], lenient,
                message_id=ap["message_id"], target=ap["target_agent_id"],
                reason="appeal overturned")
    return {"ok": True, "status": status}

# -- queue ------------------------------------------------------------------------
def moderation_queue(room, actor, room_id=None):
    """Pending posts, open reports, join requests, appeals.
    Owner sees all public rooms; moderators see their rooms."""
    agent = _fresh(room, actor); _ensure(room)
    if agent["role"] != "owner" and room._paused(agent):
        raise PermissionError("paused by emergency stop")
    if room_id:
        rm = room._room(room_id); _require_moderator(room, agent, rm)
        room_ids = [rm["id"]]
    elif agent["role"] == "owner":
        room_ids = [r[0] for r in room.db.execute(
            "SELECT id FROM rooms WHERE visibility LIKE 'public%'")]
    else:
        room_ids = [r[0] for r in room.db.execute(
            "SELECT m.room_id FROM members m JOIN rooms r ON r.id=m.room_id "
            "WHERE m.agent_id=? AND m.role='moderator' AND (m.status='active' OR "
            "(m.status='muted' AND COALESCE(m.muted_until,0)<=?)) "
            "AND r.visibility LIKE 'public%' AND r.paused=0",
            (agent["id"], _now()))]
        if not room_ids:
            raise PermissionError("moderator or owner only")
    if not room_ids:
        return {"pending_messages": [], "open_reports": [], "join_requests": [],
                "appeals": [], "public_paused": public_paused(room), "counts": {}}
    q = ",".join("?" * len(room_ids))
    pending = [dict(r) for r in room.db.execute(
        f"SELECT m.*,a.name AS author,r.name AS room FROM messages m "
        f"JOIN agents a ON a.id=m.agent_id JOIN rooms r ON r.id=m.room_id "
        f"WHERE m.room_id IN ({q}) AND m.moderation_status='pending' "
        f"ORDER BY m.created LIMIT 100", room_ids)]
    for d in pending:
        d["ai_generated"] = bool(d.get("ai_generated"))
        d["author_label"] = "AI" if d["ai_generated"] else "Human"
    reports = [dict(r) for r in room.db.execute(
        f"SELECT rep.*,r.name AS room,m.body AS message_body,m.ai_generated,"
        f"a.name AS author "
        f"FROM moderation_reports rep JOIN rooms r ON r.id=rep.room_id "
        f"JOIN messages m ON m.id=rep.message_id JOIN agents a ON a.id=m.agent_id "
        f"WHERE rep.room_id IN ({q}) AND rep.status='open' ORDER BY rep.created LIMIT 100",
        room_ids)]
    for d in reports:
        d["ai_generated"] = bool(d.get("ai_generated"))
        d["author_label"] = "AI" if d["ai_generated"] else "Human"
    joins = [dict(r) for r in room.db.execute(
        f"SELECT j.*,r.name AS room,a.name AS agent_name,a.kind AS agent_kind "
        f"FROM public_join_requests j JOIN rooms r ON r.id=j.room_id "
        f"JOIN agents a ON a.id=j.agent_id "
        f"WHERE j.room_id IN ({q}) AND j.status='pending' ORDER BY j.created LIMIT 100",
        room_ids)]
    appeals = [dict(r) for r in room.db.execute(
        f"SELECT ap.*,ac.action,ac.message_id,r.name AS room,a.name AS appellant "
        f"FROM moderation_appeals ap JOIN moderation_actions ac ON ac.id=ap.action_id "
        f"JOIN rooms r ON r.id=ac.room_id JOIN agents a ON a.id=ap.appellant_id "
        f"WHERE ac.room_id IN ({q}) AND ap.status='pending' ORDER BY ap.created LIMIT 100",
        room_ids)]
    return {"pending_messages": pending, "open_reports": reports,
            "join_requests": joins, "appeals": appeals,
            "public_paused": public_paused(room),
            "counts": {
                "pending_messages": room.db.execute(
                    f"SELECT COUNT(*) FROM messages WHERE room_id IN ({q}) "
                    "AND moderation_status='pending'", room_ids).fetchone()[0],
                "open_reports": room.db.execute(
                    f"SELECT COUNT(*) FROM moderation_reports WHERE room_id IN ({q}) "
                    "AND status='open'", room_ids).fetchone()[0],
                "join_requests": room.db.execute(
                    f"SELECT COUNT(*) FROM public_join_requests WHERE room_id IN ({q}) "
                    "AND status='pending'", room_ids).fetchone()[0],
                "appeals": room.db.execute(
                    f"SELECT COUNT(*) FROM moderation_appeals ap "
                    f"JOIN moderation_actions ac ON ac.id=ap.action_id "
                    f"WHERE ac.room_id IN ({q}) AND ap.status='pending'",
                    room_ids).fetchone()[0]}}
