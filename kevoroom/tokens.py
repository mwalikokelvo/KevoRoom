"""Agent token lifecycle: issue, rotate, revoke. Stdlib only.

Before this module an agent had exactly one token for life
(``agents.token_hash``): no rotation, no expiry, and the only way to
kill a leaked partner token was revoking the whole agent. Tokens now
live in ``agent_tokens`` -- several per agent, each identified by a
non-secret id, stored only as a SHA-256 hash, compared in constant
time, with expiry, last-used and a redacted audit trail.

New tokens look like ``kr1.<token-id>.<secret>`` so a holder (and the
audit log) can name a token without revealing it. Legacy bare tokens
keep working: on first open each ``agents.token_hash`` is backfilled
as a ``legacy-...`` row with no expiry, so no live install breaks;
the owner rotates it when ready. Revoking or rotating a token also
clears a matching legacy ``agents.token_hash``, so a downgrade to
pre-rotation code cannot resurrect a killed token.

Safe defaults: rotation grace is **0** (the old token dies at once;
an overlap window happens only when the owner explicitly asks, and
never beyond 24 hours) and new tokens expire in 180 days unless the
owner picks another bound (``expires_days=0`` is the explicit
never-expires choice, 730 days is the cap).

The GitHub webhook HMAC secret is environment-only and never stored
here; its overlap window lives in ``server.handle_github_webhook``
(``KEVOROOM_GITHUB_WEBHOOK_SECRET_PREVIOUS`` + ``_UNTIL``). The CLI
below covers both: rotate an agent token in one command, or mint a
fresh webhook secret to paste into the host store and GitHub.

    python3 -m kevoroom.tokens --db kevoroom.db list
    python3 -m kevoroom.tokens --db kevoroom.db rotate --agent <name>
    python3 -m kevoroom.tokens --db kevoroom.db revoke-all --agent <name>
    python3 -m kevoroom.tokens webhook-secret

Direct database access is already total control of the room, so the
CLI acts as the owner without asking for a token -- that is also what
makes it the recovery path when the owner's own token is the leaked
one. The API path is owner-only, re-checked against the database.
"""
import hashlib, hmac, secrets, time, uuid

KINDS = {"partner", "session", "webhook", "runner"}
MAX_GRACE_SECONDS = 24 * 3600
DEFAULT_EXPIRES_DAYS = 180
MAX_EXPIRES_DAYS = 730
PREFIX = "kr1"

SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_tokens(
 id TEXT PRIMARY KEY, agent_id TEXT, kind TEXT, label TEXT,
 token_hash TEXT, created INTEGER, expires INTEGER DEFAULT 0,
 grace_until INTEGER DEFAULT 0, revoked INTEGER DEFAULT 0,
 last_used INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_agent_tokens_agent
 ON agent_tokens(agent_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_tokens_hash
 ON agent_tokens(token_hash);
"""


def _now():
    return int(time.time())


def _hash(tok):
    return hashlib.sha256(tok.encode()).hexdigest()


def ensure(room):
    """Create the table and backfill legacy single tokens (idempotent)."""
    room.db.executescript(SCHEMA)
    for a in room.db.execute(
            "SELECT id, token_hash, revoked, created FROM agents "
            "WHERE token_hash IS NOT NULL AND token_hash <> ''"):
        if room.db.execute("SELECT 1 FROM agent_tokens WHERE token_hash=?",
                           (a["token_hash"],)).fetchone():
            continue
        room.db.execute(
            "INSERT OR IGNORE INTO agent_tokens(id,agent_id,kind,label,"
            "token_hash,created,expires,grace_until,revoked,last_used) "
            "VALUES(?,?,?,?,?,?,0,0,?,0)",
            (f"legacy-{a['id']}", a["id"], "partner",  # no hash in ids
             "legacy (pre-rotation, no expiry)", a["token_hash"],
             a["created"] or _now(), 1 if a["revoked"] else 0))
    room.db.commit()


def _valid(row, now):
    return (not row["revoked"]
            and (not row["expires"] or now < row["expires"])
            and (not row["grace_until"] or now < row["grace_until"]))


def _status(row, now):
    if row["revoked"]:
        return "revoked"
    if row["expires"] and now >= row["expires"]:
        return "expired"
    if row["grace_until"]:
        return "grace" if now < row["grace_until"] else "superseded"
    return "active"


def auth_token(room, token):
    """Resolve a presented token to its agent row, or fail closed.

    Lookup is by the non-secret token id (new tokens) or by hash
    (legacy); the secret itself is only ever compared with
    ``hmac.compare_digest`` over hashes, including a dummy compare
    when nothing matched. One error message for every failure mode:
    unknown, revoked, expired and past-grace look identical outside.
    """
    if not isinstance(token, str) or not token or len(token) > 256:
        raise PermissionError("bad or revoked token")
    digest = _hash(token)
    row = None
    parts = token.split(".", 2)
    if len(parts) == 3 and parts[0] == PREFIX and parts[1] and parts[2]:
        row = room.db.execute("SELECT * FROM agent_tokens WHERE id=?",
                              (parts[1],)).fetchone()
    else:
        row = room.db.execute(
            "SELECT * FROM agent_tokens WHERE token_hash=?",
            (digest,)).fetchone()
    stored = row["token_hash"] if row else "0" * 64
    if not hmac.compare_digest(stored, digest) or row is None:
        raise PermissionError("bad or revoked token")
    now = _now()
    agent = room.db.execute("SELECT * FROM agents WHERE id=?",
                            (row["agent_id"],)).fetchone()
    if agent is None or agent["revoked"] or not _valid(row, now):
        raise PermissionError("bad or revoked token")
    if now - (row["last_used"] or 0) >= 300:  # throttled: auth is hot
        try:
            with room.lock:
                room.db.execute(
                    "UPDATE agent_tokens SET last_used=? WHERE id=?",
                    (now, row["id"]))
                room.db.commit()
        except Exception:
            pass  # last-used is bookkeeping, never an auth failure
    return dict(agent)


def _expires(expires_days, now):
    if expires_days is None:
        expires_days = DEFAULT_EXPIRES_DAYS
    if isinstance(expires_days, bool) or not isinstance(expires_days, int) \
            or not 0 <= expires_days <= MAX_EXPIRES_DAYS:
        raise ValueError(
            f"expires_days must be 0 (explicit never) to {MAX_EXPIRES_DAYS}")
    return now + expires_days * 86400 if expires_days else 0


def _mint(room, agent_id, kind, label, expires_days, now):
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {sorted(KINDS)}")
    if not isinstance(label, str) or len(label) > 80:
        raise ValueError("label must be a string (max 80 chars)")
    from .core import _scan
    _scan(label)
    token_id = uuid.uuid4().hex[:16]
    tok = f"{PREFIX}.{token_id}.{secrets.token_urlsafe(32)}"
    expires = _expires(expires_days, now)
    room.db.execute(
        "INSERT INTO agent_tokens(id,agent_id,kind,label,token_hash,"
        "created,expires,grace_until,revoked,last_used) "
        "VALUES(?,?,?,?,?,?,?,0,0,0)",
        (token_id, agent_id, kind, label, _hash(tok), now, expires))
    return tok, token_id, expires


def register_token(room, agent_id, now=None):
    """First token for a freshly registered agent (core.register_agent)."""
    ensure(room)
    tok, token_id, _ = _mint(room, agent_id, "partner", "", None,
                             now or _now())
    # Keep the legacy column in step for downgrade compatibility;
    # rotate/revoke clear it again so a killed token stays killed.
    room.db.execute("UPDATE agents SET token_hash=? WHERE id=?",
                    (_hash(tok), agent_id))
    room.db.commit()
    return tok, token_id


def _kill(room, row, grace_seconds, now):
    """Revoke now, or bound the token to a grace window. A grace window
    never extends a token that was already on its way out."""
    if grace_seconds and _valid(row, now):
        until = now + grace_seconds
        if row["grace_until"]:
            until = min(until, row["grace_until"])
        if row["expires"]:
            until = min(until, row["expires"])
        room.db.execute("UPDATE agent_tokens SET grace_until=? WHERE id=?",
                        (until, row["id"]))
    else:
        room.db.execute("UPDATE agent_tokens SET revoked=1 WHERE id=?",
                        (row["id"],))
    room.db.execute(
        "UPDATE agents SET token_hash='' WHERE id=? AND token_hash=?",
        (row["agent_id"], row["token_hash"]))


def _agent(room, agent_id):
    agent = room._agent(agent_id)  # ValueError on unknown
    return agent


def _valid_rows(room, agent_id, now):
    return [r for r in room.db.execute(
        "SELECT * FROM agent_tokens WHERE agent_id=?", (agent_id,))
        if _valid(r, now)]


def issue_token(room, actor, agent_id, kind="partner", label="",
                expires_days=None):
    with room.lock:
        ensure(room)
        owner = room._require_owner(actor)
        agent = _agent(room, agent_id)
        if agent["revoked"]:
            raise PermissionError("agent revoked; no new tokens")
        now = _now()
        tok, token_id, expires = _mint(room, agent_id, kind, label or "",
                                       expires_days, now)
        room.db.commit()
        room._audit(owner["id"], "token_issue",
                    f"{agent_id}:{token_id}:{kind}")
        return {"agent_id": agent_id, "token_id": token_id, "kind": kind,
                "label": label or "", "expires": expires, "token": tok,
                "note": "shown once; only its hash is stored"}


def rotate_token(room, actor, agent_id, token_id=None, grace_seconds=0,
                 kind=None, label=None, expires_days=None):
    """Issue a replacement and kill the old token(s).

    Without ``token_id`` every currently valid token of the agent is
    superseded -- the exposed-key flow, where you may not know which
    copy leaked. ``grace_seconds`` defaults to 0 (immediate) and is
    capped at 24 hours.
    """
    if isinstance(grace_seconds, bool) or not isinstance(grace_seconds, int) \
            or not 0 <= grace_seconds <= MAX_GRACE_SECONDS:
        raise ValueError(
            f"grace_seconds must be 0 to {MAX_GRACE_SECONDS} (24h cap)")
    with room.lock:
        ensure(room)
        owner = room._require_owner(actor)
        agent = _agent(room, agent_id)
        if agent["revoked"]:
            raise PermissionError("agent revoked; no new tokens")
        now = _now()
        if token_id:
            row = room.db.execute(
                "SELECT * FROM agent_tokens WHERE id=? AND agent_id=?",
                (token_id, agent_id)).fetchone()
            if row is None:
                raise ValueError("unknown token for this agent")
            if not _valid(row, now):
                raise ValueError("token is not valid; issue a new one")
            old = [row]
            kind = kind or row["kind"]
            if label is None:  # a legacy label describes the old token
                label = "" if row["id"].startswith("legacy-") else row["label"]
        else:
            # Every non-revoked row, not just valid ones: an expired or
            # past-grace token must not resurrect if the clock moves.
            old = [r for r in room.db.execute(
                "SELECT * FROM agent_tokens WHERE agent_id=? "
                "AND revoked=0", (agent_id,))]
            kind = kind or "partner"
            label = label or ""
        tok, new_id, expires = _mint(room, agent_id, kind, label,
                                     expires_days, now)
        for row in old:
            _kill(room, row, grace_seconds, now)
        room.db.commit()
        room._audit(owner["id"], "token_rotate",
                    f"{agent_id}:new {new_id}:old "
                    f"{','.join(r['id'] for r in old) or 'none'}"
                    f":grace {grace_seconds}s")
        return {"agent_id": agent_id, "token_id": new_id, "kind": kind,
                "label": label, "expires": expires, "token": tok,
                "superseded": [r["id"] for r in old],
                "grace_seconds": grace_seconds,
                "note": "shown once; only its hash is stored"}


def revoke_token(room, actor, token_id):
    with room.lock:
        ensure(room)
        owner = room._require_owner(actor)
        row = room.db.execute("SELECT * FROM agent_tokens WHERE id=?",
                              (token_id,)).fetchone()
        if row is None:
            raise ValueError("unknown token")
        now = _now()
        agent = _agent(room, row["agent_id"])
        if agent["role"] == "owner" and _valid(row, now) and not any(
                not r["grace_until"]
                for r in _valid_rows(room, row["agent_id"], now)
                if r["id"] != row["id"]):
            # Last token, or only grace-window tokens would remain
            # (a lockout on a timer). Rotate instead.
            raise PermissionError(
                "that is the owner's last valid token; rotate instead")
        _kill(room, row, 0, now)
        room.db.commit()
        room._audit(owner["id"], "token_revoke",
                    f"{row['agent_id']}:{token_id}")
        return {"ok": True, "token_id": token_id}


def revoke_all_tokens(room, actor, agent_id):
    with room.lock:
        ensure(room)
        owner = room._require_owner(actor)
        agent = _agent(room, agent_id)
        if agent["role"] == "owner":
            raise PermissionError(
                "owner revoke-all would lock the room; rotate instead "
                "(rotation kills every old owner token)")
        now = _now()
        rows = list(room.db.execute(  # expired too: no clock rollback
            "SELECT * FROM agent_tokens WHERE agent_id=? AND revoked=0",
            (agent_id,)))
        for row in rows:
            _kill(room, row, 0, now)
        room.db.commit()
        room._audit(owner["id"], "token_revoke_all",
                    f"{agent_id}:{len(rows)} tokens")
        return {"ok": True, "agent_id": agent_id, "revoked": len(rows)}


def list_tokens(room, actor, agent_id=None):
    with room.lock:
        ensure(room)
        room._require_owner(actor)
        now = _now()
        q = ("SELECT t.*, a.name AS agent_name FROM agent_tokens t "
             "JOIN agents a ON a.id=t.agent_id")
        args = ()
        if agent_id:
            q += " WHERE t.agent_id=?"
            args = (agent_id,)
        out = []
        for r in room.db.execute(q + " ORDER BY a.name, t.created", args):
            out.append({  # id/prefix only: no hash, never the secret
                "token_id": r["id"],
                "prefix": r["id"] if r["id"].startswith("legacy-")
                else f"{PREFIX}.{r['id']}",
                "agent_id": r["agent_id"], "agent_name": r["agent_name"],
                "kind": r["kind"], "label": r["label"],
                "status": _status(r, now), "created": r["created"],
                "expires": r["expires"], "grace_until": r["grace_until"],
                "last_used": r["last_used"]})
        return out


def main(argv=None):
    import argparse, json, os, sys
    p = argparse.ArgumentParser(
        prog="python -m kevoroom.tokens",
        description="Owner token lifecycle (direct DB access = owner)")
    p.add_argument("--db", default=os.environ.get("KEVOROOM_DB",
                                                   "kevoroom.db"))
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("webhook-secret")
    for name in ("rotate", "revoke-all", "issue"):
        s = sub.add_parser(name)
        s.add_argument("--agent", required=True,
                       help="agent name or id")
        if name == "rotate":
            s.add_argument("--grace-seconds", type=int, default=0,
                           help="overlap window; default 0 = old token "
                                "dies at once (24h cap)")
            s.add_argument("--token-id", default=None)
        if name in ("rotate", "issue"):
            s.add_argument("--kind", default=None)
            s.add_argument("--label", default=None)
            s.add_argument("--expires-days", type=int, default=None)
    a = p.parse_args(argv)
    if a.cmd == "webhook-secret":
        print(json.dumps({
            "webhook_secret": secrets.token_urlsafe(32),
            "next": "set it as KEVOROOM_GITHUB_WEBHOOK_SECRET in the "
                    "host store and in the GitHub webhook, then restart; "
                    "the old secret stops working at restart unless you "
                    "also set _PREVIOUS + _PREVIOUS_UNTIL (<=24h)"},
            indent=2))
        return 0
    from .core import Room
    room = Room(a.db)
    ensure(room)
    row = room.db.execute(
        "SELECT id FROM agents WHERE role='owner' AND revoked=0 "
        "ORDER BY created LIMIT 1").fetchone()
    if not row:
        print("no owner in this database yet", file=sys.stderr)
        return 1
    owner = room._agent(row[0])
    if a.cmd == "list":
        print(json.dumps(list_tokens(room, owner), indent=2))
        room.db.close()
        return 0
    agent = room.db.execute(
        "SELECT id FROM agents WHERE id=? OR name=?",
        (a.agent, a.agent)).fetchone()
    if not agent:
        print(f"unknown agent {a.agent!r}", file=sys.stderr)
        return 1
    if a.cmd == "rotate":
        result = rotate_token(room, owner, agent[0], a.token_id,
                              a.grace_seconds, a.kind, a.label,
                              a.expires_days)
    elif a.cmd == "issue":
        result = issue_token(room, owner, agent[0], a.kind or "partner",
                             a.label or "", a.expires_days)
    else:
        result = revoke_all_tokens(room, owner, agent[0])
    print(json.dumps(result, indent=2))
    room.db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
