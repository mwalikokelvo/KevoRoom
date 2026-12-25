"""Store-and-forward offline relay: queue, presence tiers, receipts,
key-backup checklist. Original implementation, stdlib only.

Behaviour patterns studied from Meshtastic (GPL; learn-only, no code,
text, or assets copied): hold a message for a partner who is offline
instead of failing the send, bound how long/how far it may travel,
show last-heard presence honestly instead of a binary online flag,
and make key backup a guided checklist. The mechanics here -- states,
receipt hash chain, backoff, checklist rules -- are written for
Kevo Room from scratch.

Honesty rules baked in:
- A sender attempt never claims delivery. Only the recipient
  collecting marks an entry delivered, and only the recipient's
  acknowledgement marks it acknowledged.
- Presence is a last-heard tier, never "online" past the fresh window.
- A key-backup card stores a public fingerprint and checklist state
  only. The key itself is never accepted, stored, or shown.
"""
import functools, hashlib, re

from .core import _id, _now, _scan

PRIORITIES = ("urgent", "normal")
STATES = ("held", "ready", "delivered", "acknowledged",
          "expired", "dropped")
MAX_BODY = 2000
MAX_TTL_HOURS = 168          # one week, then the entry expires loudly
MAX_HOPS = 7                 # relay attempts before an entry is dropped
FRESH_SECONDS = 300          # heard within 5m
RECENT_SECONDS = 3600        # heard within the hour
STALE_SECONDS = 86400        # heard within a day
BACKUP_STEPS = ("written", "separate", "verified")


def ensure(room):
    room.db.executescript("""
    CREATE TABLE IF NOT EXISTS offline_outbox(
        id TEXT PRIMARY KEY, sender_id TEXT, recipient_id TEXT,
        body TEXT, priority TEXT DEFAULT 'normal', state TEXT,
        client_id TEXT DEFAULT '', attempts INTEGER DEFAULT 0,
        hops_left INTEGER DEFAULT 3, next_attempt INTEGER DEFAULT 0,
        created INTEGER, expires INTEGER, delivered INTEGER DEFAULT 0,
        acknowledged INTEGER DEFAULT 0);
    CREATE UNIQUE INDEX IF NOT EXISTS idx_offline_dedupe
        ON offline_outbox(sender_id, client_id) WHERE client_id <> '';
    CREATE INDEX IF NOT EXISTS idx_offline_recipient
        ON offline_outbox(recipient_id, state, created);
    CREATE INDEX IF NOT EXISTS idx_offline_sender
        ON offline_outbox(sender_id, state, created);
    CREATE TABLE IF NOT EXISTS offline_receipts(
        id INTEGER PRIMARY KEY AUTOINCREMENT, entry_id TEXT,
        event TEXT, actor_id TEXT, detail TEXT, at INTEGER,
        prev_hash TEXT, hash TEXT);
    CREATE TABLE IF NOT EXISTS key_backup_cards(
        id TEXT PRIMARY KEY, owner_id TEXT, label TEXT,
        fingerprint TEXT, written INTEGER DEFAULT 0,
        separate INTEGER DEFAULT 0, verified INTEGER DEFAULT 0,
        created INTEGER, updated INTEGER);
    """)
    room.db.commit()


def _locked(fn):
    """Serialize every relay read/transition with the room lock (the
    same RLock core pause/revoke/message paths hold), so a sender
    flush can never overwrite a collection/acknowledgement that
    landed between its read and its write on the threaded server."""
    @functools.wraps(fn)
    def wrapper(room, *args, **kwargs):
        with room.lock:
            return fn(room, *args, **kwargs)
    return wrapper


def _require_not_paused(room, actor):
    """Emergency-stop parity with core message reads/inbox: a paused
    non-owner (agent pause or global stop) gets no offline bodies,
    collection, acknowledgement, or receipts. The owner keeps the
    same read access core grants while stopped."""
    fresh = room._agent(actor["id"])
    if fresh["revoked"]:
        raise PermissionError("agent revoked")
    if fresh["role"] != "owner" and room._paused(fresh):
        raise PermissionError("paused by emergency stop")
    return fresh


# -- presence tiers ----------------------------------------------------

def presence_tier(last_heard, now=None):
    """(tier, honest label) from a last-heartbeat epoch. A future
    timestamp is clock skew, not presence."""
    now = _now() if now is None else now
    if not last_heard or last_heard > now:
        return "unseen", "never heard from"
    age = now - last_heard
    if age < FRESH_SECONDS:
        return "fresh", "heard just now"
    if age < RECENT_SECONDS:
        return "recent", f"last heard {max(1, age // 60)}m ago"
    if age < STALE_SECONDS:
        return "stale", f"last heard {max(1, age // 3600)}h ago"
    return "long-silent", f"last heard {max(1, age // 86400)}d ago"


def backoff_seconds(attempt):
    """Deterministic retry delay: 30s doubling, capped at an hour.
    No randomness, so a receipt can state the exact next try."""
    attempt = max(0, min(int(attempt), 20))
    return min(3600, 30 * (2 ** attempt))


# -- receipts ----------------------------------------------------------

def _receipt(room, entry_id, event, actor_id, detail, at):
    prev = room.db.execute(
        "SELECT hash FROM offline_receipts WHERE entry_id=? "
        "ORDER BY id DESC LIMIT 1", (entry_id,)).fetchone()
    prev_hash = prev[0] if prev else hashlib.sha256(
        ("genesis:" + entry_id).encode()).hexdigest()
    digest = hashlib.sha256(
        "|".join([prev_hash, entry_id, event, str(at), actor_id,
                  detail]).encode()).hexdigest()
    room.db.execute(
        "INSERT INTO offline_receipts(entry_id,event,actor_id,detail,"
        "at,prev_hash,hash) VALUES(?,?,?,?,?,?,?)",
        (entry_id, event, actor_id, detail[:300], at, prev_hash, digest))
    return digest


def verify_receipts(rows, entry_id):
    """Recompute the chain; any edited or reordered row breaks it."""
    prev_hash = hashlib.sha256(
        ("genesis:" + entry_id).encode()).hexdigest()
    for r in rows:
        if r["prev_hash"] != prev_hash:
            return False
        digest = hashlib.sha256(
            "|".join([prev_hash, entry_id, r["event"], str(r["at"]),
                      r["actor_id"], r["detail"]]).encode()).hexdigest()
        if digest != r["hash"]:
            return False
        prev_hash = digest
    return True


# -- outbox ------------------------------------------------------------

def _entry_view(room, row, now):
    d = dict(row)
    names = {r[0]: r[1] for r in room.db.execute(
        "SELECT id,name FROM agents WHERE id IN (?,?)",
        (d["sender_id"], d["recipient_id"]))}
    d["sender"] = names.get(d["sender_id"], "unknown")
    d["recipient"] = names.get(d["recipient_id"], "unknown")
    d["next_try_in"] = (max(0, d["next_attempt"] - now)
                        if d["state"] in ("held", "ready") else None)
    return d


def _sweep_expired(room, now):
    """Expiry is a visible state with a receipt, never a silent delete."""
    rows = room.db.execute(
        "SELECT id,sender_id FROM offline_outbox "
        "WHERE state IN ('held','ready') AND expires<=?", (now,)).fetchall()
    for r in rows:
        room.db.execute(
            "UPDATE offline_outbox SET state='expired' WHERE id=?",
            (r["id"],))
        _receipt(room, r["id"], "expired", r["sender_id"],
                 "not collected before its expiry", now)
    if rows:
        room.db.commit()
    return len(rows)


@_locked
def enqueue(room, actor, recipient, body, client_id="", priority="normal",
            ttl_hours=72, hop_limit=3, now=None):
    """Hold a message for a partner instead of failing when they are
    offline. Re-sending with the same client_id returns the original
    entry (dedupe), so a flaky connection cannot double-post."""
    ensure(room)
    room._require_active(actor)
    now = _now() if now is None else now
    if not isinstance(body, str) or not body.strip():
        raise ValueError("message body required")
    if len(body) > MAX_BODY:
        raise ValueError(f"message too long (max {MAX_BODY} chars)")
    _scan(body, str(recipient), str(client_id))
    if priority not in PRIORITIES:
        raise ValueError("priority must be urgent or normal")
    if not isinstance(ttl_hours, (int, float)) or not 1 <= ttl_hours <= MAX_TTL_HOURS:
        raise ValueError(f"ttl_hours must be 1-{MAX_TTL_HOURS}")
    if not isinstance(hop_limit, int) or not 1 <= hop_limit <= MAX_HOPS:
        raise ValueError(f"hop_limit must be 1-{MAX_HOPS}")
    client_id = str(client_id or "")[:80]
    if client_id:
        hit = room.db.execute(
            "SELECT * FROM offline_outbox WHERE sender_id=? AND client_id=?",
            (actor["id"], client_id)).fetchone()
        if hit:
            out = _entry_view(room, hit, now)
            out["deduped"] = True
            return out
    target = room.db.execute(
        "SELECT * FROM agents WHERE id=? OR name=?",
        (recipient, recipient)).fetchone()
    if not target:
        raise ValueError("unknown recipient partner")
    if target["id"] == actor["id"]:
        raise ValueError("recipient must be another partner")
    if target["revoked"]:
        raise ValueError("recipient is revoked; nothing is queued for them")
    tier, label = presence_tier(target["last_heartbeat"], now)
    state = "ready" if tier == "fresh" else "held"
    entry_id = _id()
    room.db.execute(
        "INSERT INTO offline_outbox(id,sender_id,recipient_id,body,"
        "priority,state,client_id,attempts,hops_left,next_attempt,"
        "created,expires) VALUES(?,?,?,?,?,?,?,0,?,?,?,?)",
        (entry_id, actor["id"], target["id"], body.strip(), priority,
         state, client_id, hop_limit, now, now,
         now + int(ttl_hours * 3600)))
    _receipt(room, entry_id, "queued" if state == "ready" else "held",
             actor["id"],
             f"for {target['name']} ({label}); expires in "
             f"{int(ttl_hours)}h; {hop_limit} relay attempts", now)
    room.db.commit()
    room._audit(actor["id"], "offline_enqueue",
                f"{entry_id} -> {target['name']} ({state})")
    out = _entry_view(room, room.db.execute(
        "SELECT * FROM offline_outbox WHERE id=?", (entry_id,)).fetchone(), now)
    out["deduped"] = False
    out["recipient_presence"] = {"tier": tier, "label": label}
    return out


@_locked
def queue(room, actor, now=None, limit=100, offset=0):
    """The actor's outgoing entries, entries waiting for the actor,
    and every partner's last-heard tier. Urgent first, then oldest.
    Paginated (limit/offset) so >100 entries stay reachable; counts
    are true totals, not page sizes."""
    ensure(room)
    _require_not_paused(room, actor)
    now = _now() if now is None else now
    try:
        limit = max(1, min(int(limit), 500))
        offset = max(0, int(offset))
    except (TypeError, ValueError):
        raise ValueError("limit/offset must be integers")
    _sweep_expired(room, now)
    order = ("ORDER BY CASE state WHEN 'held' THEN 0 WHEN 'ready' THEN 0 "
             "WHEN 'delivered' THEN 1 ELSE 2 END, "
             "CASE priority WHEN 'urgent' THEN 0 ELSE 1 END, created ASC")
    outgoing = [_entry_view(room, r, now) for r in room.db.execute(
        f"SELECT * FROM offline_outbox WHERE sender_id=? {order} "
        "LIMIT ? OFFSET ?", (actor["id"], limit, offset))]
    incoming = [_entry_view(room, r, now) for r in room.db.execute(
        f"SELECT * FROM offline_outbox WHERE recipient_id=? {order} "
        "LIMIT ? OFFSET ?", (actor["id"], limit, offset))]
    def _count(where, *params):
        return room.db.execute(
            f"SELECT COUNT(*) FROM offline_outbox WHERE {where}",
            params).fetchone()[0]
    outgoing_total = _count("sender_id=?", actor["id"])
    incoming_total = _count("recipient_id=?", actor["id"])
    presence = []
    for p in room.presence(actor):
        tier, label = presence_tier(p["last_heartbeat"], now)
        presence.append({"name": p["name"], "role": p["role"],
                         "tier": tier, "label": label,
                         "paused": bool(p["paused"]),
                         "revoked": bool(p["revoked"])})
    return {"outgoing": outgoing, "incoming": incoming,
            "presence": presence,
            "pagination": {"limit": limit, "offset": offset,
                           "outgoing_total": outgoing_total,
                           "incoming_total": incoming_total,
                           "has_more": (offset + limit < outgoing_total
                                        or offset + limit < incoming_total)},
            "counts": {
                "waiting": _count(
                    "sender_id=? AND state IN ('held','ready')",
                    actor["id"]),
                "for_you": _count(
                    "recipient_id=? AND state IN ('held','ready')",
                    actor["id"]),
                "acknowledged": _count(
                    "sender_id=? AND state='acknowledged'",
                    actor["id"])}}


@_locked
def flush(room, actor, now=None):
    """Two honest halves in one call:
    1. Collect: entries addressed to the actor are delivered now --
       the recipient showing up is the delivery event.
    2. Attempt: the actor's due outgoing entries get one relay
       attempt each. An attempt only records trying; it never marks
       delivery. Running out of attempts drops the entry, with a
       receipt saying so."""
    ensure(room)
    _require_not_paused(room, actor)
    now = _now() if now is None else now
    _sweep_expired(room, now)
    collected = []
    for r in room.db.execute(
            "SELECT * FROM offline_outbox WHERE recipient_id=? "
            "AND state IN ('held','ready') ORDER BY created",
            (actor["id"],)).fetchall():
        cur = room.db.execute(
            "UPDATE offline_outbox SET state='delivered', delivered=? "
            "WHERE id=? AND state IN ('held','ready')", (now, r["id"]))
        if not cur.rowcount:
            continue
        _receipt(room, r["id"], "delivered", actor["id"],
                 "collected by the recipient", now)
        collected.append(r["id"])
    attempted, dropped, still_held = [], [], 0
    fresh = room._agent(actor["id"])
    if not fresh["revoked"] and not room._paused(fresh):
        for r in room.db.execute(
                "SELECT * FROM offline_outbox WHERE sender_id=? "
                "AND state IN ('held','ready') AND next_attempt<=? "
                "ORDER BY CASE priority WHEN 'urgent' THEN 0 ELSE 1 END,"
                " created", (actor["id"], now)).fetchall():
            target = room._agent(r["recipient_id"])
            tier, label = presence_tier(target["last_heartbeat"], now)
            attempts = r["attempts"] + 1
            hops_left = r["hops_left"] - 1
            if hops_left <= 0:
                room.db.execute(
                    "UPDATE offline_outbox SET state='dropped', "
                    "attempts=?, hops_left=0 WHERE id=?",
                    (attempts, r["id"]))
                _receipt(room, r["id"], "dropped", actor["id"],
                         f"relay attempts used up; recipient {label}",
                         now)
                dropped.append(r["id"])
                continue
            state = "ready" if tier == "fresh" else "held"
            delay = backoff_seconds(attempts)
            room.db.execute(
                "UPDATE offline_outbox SET state=?, attempts=?, "
                "hops_left=?, next_attempt=? WHERE id=?",
                (state, attempts, max(hops_left, 0), now + delay, r["id"]))
            _receipt(room, r["id"], "attempted", actor["id"],
                     f"attempt {attempts}; recipient {label}; "
                     f"next try in {delay}s; awaiting collection", now)
            attempted.append(r["id"])
            if state == "held":
                still_held += 1
    room.db.commit()
    if collected or attempted or dropped:
        room._audit(actor["id"], "offline_flush",
                    f"collected={len(collected)} attempted={len(attempted)} "
                    f"dropped={len(dropped)}")
    return {"collected": collected, "attempted": attempted,
            "dropped": dropped, "still_held": still_held,
            "note": "attempts never claim delivery; only collection "
                    "and acknowledgement do"}


@_locked
def ack(room, actor, entry_id, now=None):
    """Only the recipient can acknowledge, only after delivery.
    Acknowledging twice is a no-op, not an error."""
    ensure(room)
    _require_not_paused(room, actor)
    now = _now() if now is None else now
    row = room.db.execute(
        "SELECT * FROM offline_outbox WHERE id=?", (entry_id,)).fetchone()
    if not row:
        raise ValueError("unknown entry")
    if row["recipient_id"] != actor["id"]:
        raise PermissionError("only the recipient can acknowledge")
    if row["state"] == "acknowledged":
        return {"ok": True, "state": "acknowledged", "already": True}
    if row["state"] != "delivered":
        raise ValueError("only a delivered entry can be acknowledged "
                         f"(this one is {row['state']})")
    cur = room.db.execute(
        "UPDATE offline_outbox SET state='acknowledged', "
        "acknowledged=? WHERE id=? AND state='delivered'",
        (now, entry_id))
    if not cur.rowcount:
        raise ValueError("only a delivered entry can be acknowledged")
    _receipt(room, entry_id, "acknowledged", actor["id"],
             "recipient confirmed receipt", now)
    room.db.commit()
    return {"ok": True, "state": "acknowledged", "already": False}


@_locked
def receipts(room, actor, entry_id):
    ensure(room)
    _require_not_paused(room, actor)
    row = room.db.execute(
        "SELECT * FROM offline_outbox WHERE id=?", (entry_id,)).fetchone()
    if not row:
        raise ValueError("unknown entry")
    if actor["id"] not in (row["sender_id"], row["recipient_id"]) \
            and actor["role"] != "owner":
        raise PermissionError("receipts belong to sender and recipient")
    rows = [dict(r) for r in room.db.execute(
        "SELECT event,actor_id,detail,at,prev_hash,hash "
        "FROM offline_receipts WHERE entry_id=? ORDER BY id", (entry_id,))]
    names = {r[0]: r[1] for r in room.db.execute(
        "SELECT id,name FROM agents")}
    for r in rows:
        r["actor"] = names.get(r["actor_id"], "unknown")
    return {"entry_id": entry_id, "state": row["state"],
            "chain_valid": verify_receipts(rows, entry_id),
            "receipts": rows}


# -- key-backup checklist ----------------------------------------------

def fingerprint_groups(value):
    """Public fingerprint as 8 groups of 4 hex chars, the shape a
    person can copy onto paper and read back. Accepts a hex
    fingerprint or any public-key text (hashed here); private-key
    material is refused outright and never stored."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("public fingerprint required")
    _scan(value)
    compact = re.sub(r"[^0-9a-fA-F]", "", value)
    if len(compact) >= 32 and len(compact) == len(value.replace(" ", "").replace("-", "").replace(":", "")):
        digest = compact.lower()[:32]
    else:
        digest = hashlib.sha256(value.strip().encode()).hexdigest()[:32]
    return " ".join(digest[i:i + 4].upper() for i in range(0, 32, 4))


def _card_view(row):
    d = dict(row)
    steps = {s: bool(d.pop(s)) for s in BACKUP_STEPS}
    d["steps"] = steps
    d["status"] = ("backed-up" if all(steps.values())
                   else "in-progress" if any(steps.values())
                   else "not-started")
    d["next_step"] = next((s for s in BACKUP_STEPS if not steps[s]), None)
    return d


@_locked
def backup_create(room, actor, label, fingerprint, now=None):
    ensure(room)
    room._require_active(actor)
    now = _now() if now is None else now
    if not isinstance(label, str) or not label.strip() or len(label) > 80:
        raise ValueError("label required (max 80 chars)")
    _scan(label)
    groups = fingerprint_groups(fingerprint)
    card_id = _id()
    room.db.execute(
        "INSERT INTO key_backup_cards(id,owner_id,label,fingerprint,"
        "created,updated) VALUES(?,?,?,?,?,?)",
        (card_id, actor["id"], label.strip(), groups, now, now))
    room.db.commit()
    room._audit(actor["id"], "key_backup_create", label.strip())
    return _card_view(room.db.execute(
        "SELECT * FROM key_backup_cards WHERE id=?", (card_id,)).fetchone())


@_locked
def backup_list(room, actor):
    ensure(room)
    _require_not_paused(room, actor)
    return {"cards": [_card_view(r) for r in room.db.execute(
        "SELECT * FROM key_backup_cards WHERE owner_id=? ORDER BY created",
        (actor["id"],))],
        "note": "cards hold a public fingerprint and checklist state "
                "only; the key itself is never stored here"}


@_locked
def backup_update(room, actor, card_id, step, done=True,
                  check_groups=None, now=None):
    """Steps in order: written down, stored separately, then verified
    by re-entering the first and last fingerprint groups from the
    paper copy. Verification is one-way; earlier steps lock once
    verified, so a finished card cannot quietly un-finish."""
    ensure(room)
    _require_not_paused(room, actor)
    now = _now() if now is None else now
    if step not in BACKUP_STEPS:
        raise ValueError(f"step must be one of {', '.join(BACKUP_STEPS)}")
    row = room.db.execute(
        "SELECT * FROM key_backup_cards WHERE id=? AND owner_id=?",
        (card_id, actor["id"])).fetchone()
    if not row:
        raise ValueError("unknown backup card")
    card = _card_view(row)
    if card["steps"]["verified"]:
        raise ValueError("card is verified and locked; "
                         "make a new card for a new key")
    if step == "verified":
        if not done:
            raise ValueError("verification cannot be undone here")
        if not (card["steps"]["written"] and card["steps"]["separate"]):
            raise ValueError("write it down and store it separately first")
        groups = card["fingerprint"].split()
        entered = re.sub(r"[^0-9A-Fa-f]", "", str(check_groups or "")).upper()
        if entered != groups[0] + groups[-1]:
            raise ValueError("check groups do not match the card; "
                             "read the first and last groups off the paper copy")
    elif step == "separate" and done and not card["steps"]["written"]:
        raise ValueError("write it down first, then store it separately")
    room.db.execute(
        f"UPDATE key_backup_cards SET {step}=?, updated=? WHERE id=?",
        (1 if done else 0, now, card_id))
    room.db.commit()
    return _card_view(room.db.execute(
        "SELECT * FROM key_backup_cards WHERE id=?", (card_id,)).fetchone())
