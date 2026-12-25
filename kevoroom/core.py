"""Kevo Room thin core. Stdlib only, SQLite storage, free/self-hosted.

Public rooms live in public_rooms.py (moderation, reports/takedowns/
appeals, AI labelling, owner kill switch; public never grants authority).
No secrets or personal memory are bundled; every install starts empty.
"""
import hashlib, json, re, secrets, sqlite3, threading, time, uuid

VISIBILITIES = {"private", "invite-only", "public-read", "public-join"}
TASK_STATUSES = {"Proposed","Queued","Claimed","In flight","Blocked","Needs User",
                 "In review","Verified","Done","Rejected"}
SECRET_RE = re.compile(r"(ghp_|gho_|github_pat_|glpat-|xox[baprs]-|sk[-_][A-Za-z0-9_-]{16,}|whsec_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{20,}|npm_[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{20,}|AGE-SECRET-KEY-|Bearer\s+[A-Za-z0-9._-]{16,}|https?://[^/\s:@]+:[^/\s:@]+@|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}|(?:password|passwd|api[_-]?key|secret|token)\s*(?:[:=]|is)\s*\S{8,})", re.I)
ALLOWED_AUTOMATION = {"create_verify_task", "create_task", "post_digest", "request_decision", "notify", "heartbeat_check"}
ALLOWED_SCOPES = {"read", "post", "claim", "verify", "create_task"}
def _scan(*texts):
    for t in texts:
        if t and SECRET_RE.search(str(t)):
            raise ValueError("secret-like string blocked; never post secrets in the room")

def _id(): return uuid.uuid4().hex[:16]
def _now(): return int(time.time())
def _hash(tok): return hashlib.sha256(tok.encode()).hexdigest()

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents(id TEXT PRIMARY KEY, name TEXT UNIQUE, role TEXT,
 capabilities TEXT, token_hash TEXT, paused INTEGER DEFAULT 0, revoked INTEGER DEFAULT 0,
 last_heartbeat INTEGER DEFAULT 0, created INTEGER);
CREATE TABLE IF NOT EXISTS rooms(id TEXT PRIMARY KEY, name TEXT UNIQUE, visibility TEXT,
 e2ee INTEGER DEFAULT 0, paused INTEGER DEFAULT 0, created_by TEXT, created INTEGER);
CREATE TABLE IF NOT EXISTS members(room_id TEXT, agent_id TEXT, PRIMARY KEY(room_id, agent_id));
CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY, room_id TEXT, agent_id TEXT,
 kind TEXT, body TEXT, envelope TEXT, created INTEGER);
CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, room_id TEXT, title TEXT, repo TEXT,
 status TEXT, owner_id TEXT, lease_expires INTEGER DEFAULT 0, evidence TEXT,
 verifier_id TEXT, created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS decisions(id TEXT PRIMARY KEY, room_id TEXT, question TEXT,
 recommendation TEXT, options TEXT, approver_id TEXT, outcome TEXT, decided_by TEXT,
 supersedes TEXT, created INTEGER, decided INTEGER);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id TEXT,
 action TEXT, detail TEXT, created INTEGER);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS adapters(agent_id TEXT PRIMARY KEY, partner TEXT,
 adapter_version TEXT, api_versions TEXT, capabilities TEXT, schedule_minutes INTEGER,
 status TEXT, last_checkin INTEGER DEFAULT 0, updated INTEGER);
CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY, agent_id TEXT, name TEXT,
 public_key TEXT, fingerprint TEXT, revoked INTEGER DEFAULT 0,
 created INTEGER, last_seen INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS room_key_wraps(room_id TEXT, key_version INTEGER,
 kind TEXT, device_id TEXT, envelope TEXT, created INTEGER,
 PRIMARY KEY(room_id, key_version, kind, device_id));
"""

class Room:
    def __init__(self, db_path="kevoroom.db"):
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row; self.lock = threading.RLock()
        self.db.executescript(SCHEMA)
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(rooms)")}
        if "key_version" not in cols:
            self.db.execute("ALTER TABLE rooms ADD COLUMN key_version INTEGER DEFAULT 0")
        if "key_pending" not in cols:
            self.db.execute("ALTER TABLE rooms ADD COLUMN key_pending INTEGER DEFAULT 0")
        # Prompt Pyramid forever gate (PROMPTING.md): tasks carry their
        # validated gate spec as JSON; '' = gate missing, not buildable.
        task_cols = {r[1] for r in self.db.execute("PRAGMA table_info(tasks)")}
        if "prompt_gate" not in task_cols:
            self.db.execute(
                "ALTER TABLE tasks ADD COLUMN prompt_gate TEXT DEFAULT ''")
        # Legacy rooms could be public+E2EE; E2EE is never public, and a
        # room with no key version still needs client key setup.
        self.db.execute("UPDATE rooms SET visibility='private' WHERE e2ee=1 "
                        "AND visibility LIKE 'public%'")
        self.db.execute("UPDATE rooms SET key_pending=1 WHERE e2ee=1 AND key_version=0")
        # Personal-name identifier rename (Dec 17, 2026): the waiting-
        # on-the-user task status is "Needs User" now. Old installs
        # stored a personal-name form; statuses are a closed set and
        # this is the only "Needs ..." one, so migrate by shape --
        # the old string is never written in this repo again.
        self.db.execute("UPDATE tasks SET status='Needs User' "
                        "WHERE status LIKE 'Needs %' "
                        "AND status <> 'Needs User'")
        # Public-rooms columns (additive; legacy rows keep working).
        for table, col, ddl in (
                ("agents", "kind", "ALTER TABLE agents ADD COLUMN kind TEXT DEFAULT 'ai'"),
                ("agents", "email_norm",
                 "ALTER TABLE agents ADD COLUMN email_norm TEXT DEFAULT ''"),
                ("members", "role", "ALTER TABLE members ADD COLUMN role TEXT DEFAULT 'member'"),
                ("members", "status", "ALTER TABLE members ADD COLUMN status TEXT DEFAULT 'active'"),
                ("members", "muted_until", "ALTER TABLE members ADD COLUMN muted_until INTEGER DEFAULT 0"),
                ("messages", "moderation_status",
                 "ALTER TABLE messages ADD COLUMN moderation_status TEXT DEFAULT 'visible'"),
                ("messages", "ai_generated",
                 "ALTER TABLE messages ADD COLUMN ai_generated INTEGER DEFAULT 0")):
            cols = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
            if col not in cols:
                self.db.execute(ddl)
                if (table, col) == ("agents", "kind"):
                    self.db.execute(
                        "UPDATE agents SET kind='human' WHERE role IN ('owner','human')")
                if (table, col) == ("messages", "ai_generated"):
                    self.db.execute(
                        "UPDATE messages SET ai_generated=1 WHERE agent_id IN "
                        "(SELECT id FROM agents WHERE kind='ai')")
                if (table, col) == ("messages", "moderation_status"):
                    # One-time: legacy public history is never silently
                    # published; it waits for moderation approval.
                    self.db.execute(
                        "UPDATE messages SET moderation_status='pending' WHERE "
                        "room_id IN (SELECT id FROM rooms WHERE visibility LIKE 'public%')")
        self.db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_agents_email_norm "
            "ON agents(email_norm) WHERE email_norm <> ''")
        # Hot-path indexes (measured: every list below was a full SCAN
        # + temp b-tree; see SPEED.md). Additive, existing installs
        # gain them on next start.
        self.db.executescript("""
        CREATE INDEX IF NOT EXISTS idx_messages_room_created
            ON messages(room_id, created DESC);
        CREATE INDEX IF NOT EXISTS idx_tasks_room_created
            ON tasks(room_id, created);
        CREATE INDEX IF NOT EXISTS idx_tasks_status_updated
            ON tasks(status, updated DESC);
        CREATE INDEX IF NOT EXISTS idx_tasks_owner_status
            ON tasks(owner_id, status);
        CREATE INDEX IF NOT EXISTS idx_members_agent
            ON members(agent_id, room_id);
        CREATE INDEX IF NOT EXISTS idx_decisions_outcome_created
            ON decisions(outcome, created);
        CREATE INDEX IF NOT EXISTS idx_decisions_approver
            ON decisions(approver_id, outcome);
        CREATE INDEX IF NOT EXISTS idx_devices_agent ON devices(agent_id);
        CREATE INDEX IF NOT EXISTS idx_audit_agent ON audit(agent_id);
        """)
        try:
            self.db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_msg_nonce ON messages"
                "(room_id, json_extract(envelope,'$.sender_device'),"
                " json_extract(envelope,'$.nonce'),"
                " json_extract(envelope,'$.key_version')) WHERE envelope IS NOT NULL")
        except Exception:
            pass  # legacy duplicate nonces: app-level check still applies
        self.db.commit()
        # Token lifecycle (tokens.py): backfill legacy single tokens so
        # live installs keep working and gain rotate/revoke/expiry.
        from .tokens import ensure as _ensure_tokens
        _ensure_tokens(self)

    # -- helpers ---------------------------------------------------------
    def _audit(self, agent_id, action, detail=""):
        self.db.execute("INSERT INTO audit(agent_id,action,detail,created) VALUES(?,?,?,?)",
                        (agent_id, action, str(detail)[:500], _now())); self.db.commit()
    def _agent(self, agent_id):
        r = self.db.execute("SELECT * FROM agents WHERE id=?", (agent_id,)).fetchone()
        if not r: raise ValueError("unknown agent")
        return dict(r)
    def _room(self, room_id):
        r = self.db.execute("SELECT * FROM rooms WHERE id=? OR name=?", (room_id, room_id)).fetchone()
        if not r: raise ValueError("unknown room")
        return dict(r)
    def _is_member(self, room_id, agent_id):
        return bool(self.db.execute("SELECT 1 FROM members WHERE room_id=? AND agent_id=?",
                                    (room_id, agent_id)).fetchone())
    def _paused(self, agent, room=None):
        g = self.db.execute("SELECT value FROM settings WHERE key='global_paused'").fetchone()
        return bool((g and g[0] == "1") or agent["paused"] or (room and room["paused"]))
    def _require_active(self, agent, room=None):
        agent = self._agent(agent["id"])  # fresh pause/revoke state
        if room: room = self._room(room["id"])
        if agent["revoked"]: raise PermissionError("agent revoked")
        if self._paused(agent, room): raise PermissionError("paused by emergency stop")
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='runners'").fetchone():
            r = self.db.execute("SELECT paused,revoked FROM runners WHERE agent_id=?",
                                (agent["id"],)).fetchone()
            if r and r["revoked"]: raise PermissionError("runner revoked")
            if r and r["paused"]: raise PermissionError("runner paused by emergency stop")
    def _require_member(self, agent, room, write=False):
        m = self.db.execute("SELECT * FROM members WHERE room_id=? AND agent_id=?",
                            (room["id"], agent["id"])).fetchone()
        if m and m["status"] == "banned" and agent["role"] != "owner":
            raise PermissionError("banned from this room")
        if m: return
        if room["visibility"] == "public-read" and not write: return
        if room["visibility"] == "public-join" and not write: return
        raise PermissionError("not a room member")
    def _require_not_public(self, room, what="work"):
        if room["visibility"].startswith("public"):
            raise PermissionError(
                f"public rooms never grant decision/merge/release/spending "
                f"authority; {what} belongs in a private room")

    def _require_capability(self, actor, capability):
        agent = self._agent(actor["id"])
        if agent["role"] == "owner":
            return agent
        try:
            caps = json.loads(agent["capabilities"] or "[]")
        except (TypeError, ValueError):
            caps = []
        if not isinstance(caps, list) or capability not in caps:
            raise PermissionError(f"{capability} capability required (owner-granted)")
        return agent
    def _require_owner(self, actor):
        agent = self._agent(actor["id"])
        if agent["role"] != "owner" or agent["revoked"]:
            raise PermissionError("owner only")
        return agent

    # -- identity / presence ---------------------------------------------
    def register_agent(self, name, role="agent", capabilities=None, kind=None, email=None):
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            raise ValueError("agent name required (max 80 chars)")
        if not isinstance(role, str) or not role.strip() or len(role) > 40:
            raise ValueError("agent role required (max 40 chars)")
        capabilities = capabilities or []
        if not isinstance(capabilities, list) or not all(isinstance(c, str) for c in capabilities):
            raise ValueError("capabilities must be a list of strings")
        from .adapters import KNOWN_CAPABILITIES
        unknown = sorted(set(capabilities) - KNOWN_CAPABILITIES)
        if unknown:
            raise ValueError(f"unknown capabilities: {', '.join(unknown)}")
        capabilities = sorted(set(capabilities))
        _scan(name, role, json.dumps(capabilities))
        if kind is None:
            kind = "human" if role in ("owner", "human") else "ai"
        if kind not in ("human", "ai"):
            raise ValueError("kind must be human or ai (AI labelling)")
        email_norm = ""
        if email:
            from .email_norm import normalize_email
            email_norm = normalize_email(email)  # before DB check: alias-proof
            if self.db.execute("SELECT 1 FROM agents WHERE email_norm=?",
                               (email_norm,)).fetchone():
                raise ValueError("email already registered (aliases count as one)")
        aid = _id()
        self.db.execute("INSERT INTO agents(id,name,role,capabilities,token_hash,"
                        "paused,revoked,last_heartbeat,created,kind,email_norm) "
                        "VALUES(?,?,?,?,?,0,0,0,?,?,?)",
                        (aid, name, role, json.dumps(capabilities), "",
                         _now(), kind, email_norm))
        self.db.commit()
        from .tokens import register_token
        tok, token_id = register_token(self, aid)
        self._audit(aid, "register", name)
        return {"agent_id": aid, "name": name, "role": role, "kind": kind,
                "token": tok, "token_id": token_id}
    def auth(self, token):
        from .tokens import auth_token
        return auth_token(self, token)
    # -- token lifecycle (see tokens.py; owner only, redacted audit) ----
    def token_issue(self, actor, agent_id, kind="partner", label="",
                    expires_days=None):
        from .tokens import issue_token
        return issue_token(self, actor, agent_id, kind, label, expires_days)
    def token_rotate(self, actor, agent_id, token_id=None, grace_seconds=0,
                     kind=None, label=None, expires_days=None):
        from .tokens import rotate_token
        return rotate_token(self, actor, agent_id, token_id, grace_seconds,
                            kind, label, expires_days)
    def token_revoke(self, actor, token_id):
        from .tokens import revoke_token
        return revoke_token(self, actor, token_id)
    def token_revoke_all(self, actor, agent_id):
        from .tokens import revoke_all_tokens
        return revoke_all_tokens(self, actor, agent_id)
    def token_list(self, actor, agent_id=None):
        from .tokens import list_tokens
        return list_tokens(self, actor, agent_id)
    def heartbeat(self, agent):
        self.db.execute("UPDATE agents SET last_heartbeat=? WHERE id=?", (_now(), agent["id"]))
        self.db.commit(); return {"ok": True, "at": _now()}
    def presence(self, actor=None):
        with self.lock:
            return self._presence(actor)
    def _presence(self, actor=None):
        if actor is not None:
            fresh = self._agent(actor["id"])
            if fresh["revoked"]:
                raise PermissionError("agent revoked")
            if fresh["role"] != "owner" and self._paused(fresh):
                return [{"id": fresh["id"], "name": fresh["name"],
                         "role": fresh["role"], "kind": fresh.get("kind"),
                         "paused": fresh["paused"], "revoked": fresh["revoked"],
                         "last_heartbeat": fresh["last_heartbeat"],
                         "online": 0 <= _now() - fresh["last_heartbeat"] < 300,
                         "current_claim": None}]
            actor = fresh
        # One claims query for all agents (was 1-2 queries per agent,
        # and presence runs on every 15s dashboard poll).
        claims = {}
        for t in self.db.execute(
                "SELECT t.owner_id,t.title,t.room_id FROM tasks t "
                "JOIN rooms rm ON rm.id=t.room_id "
                "WHERE t.status IN ('Claimed','In flight') "
                "AND rm.visibility NOT LIKE 'public%'"):
            claims.setdefault(t[0], (t[1], t[2]))
        mine = ({r[0] for r in self.db.execute(
                    "SELECT room_id FROM members WHERE agent_id=?",
                    (actor["id"],))}
                if actor and actor["role"] != "owner" else set())
        out = []
        for r in self.db.execute("SELECT id,name,role,kind,paused,revoked,last_heartbeat FROM agents"):
            d = dict(r); d["online"] = 0 <= _now() - d["last_heartbeat"] < 300  # future heartbeat is skew, not presence
            t = claims.get(d["id"])
            visible = t and actor and (actor["role"] == "owner" or actor["id"] == d["id"] or t[1] in mine)
            d["current_claim"] = t[0] if visible else None; out.append(d)
        return out
    def revoke_agent(self, actor, agent_id):
        with self.lock:
            return self._revoke_agent(actor, agent_id)
    def _revoke_agent(self, actor, agent_id):
        if actor["role"] != "owner": raise PermissionError("owner only")
        if agent_id == actor["id"]: raise PermissionError("owner cannot revoke themselves")
        self._agent(agent_id)
        self.db.execute("UPDATE agents SET revoked=1, token_hash='' WHERE id=?", (agent_id,))
        self.db.execute("UPDATE agent_tokens SET revoked=1 WHERE agent_id=?", (agent_id,))
        self.db.execute("UPDATE devices SET revoked=1 WHERE agent_id=?", (agent_id,))
        self.db.execute("UPDATE rooms SET key_pending=1 WHERE e2ee=1 AND id IN "
                        "(SELECT room_id FROM members WHERE agent_id=?)", (agent_id,))
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='runners'").fetchone():
            now = _now()
            self.db.execute("UPDATE runners SET revoked=1,paused=1,transport_status='offline',updated=? WHERE agent_id=?", (now, agent_id))
            self.db.execute("DELETE FROM runner_file_locks WHERE agent_id=?", (agent_id,))
            self.db.execute("UPDATE runner_runs SET status='aborted',finished=? WHERE agent_id=? AND status IN ('running','abort_requested')", (now, agent_id))
            self.db.execute("UPDATE tasks SET owner_id=NULL,status='Queued',lease_expires=0,updated=? WHERE owner_id=? AND status IN ('Claimed','In flight')", (now, agent_id))
        self.db.commit()
        self._audit(actor["id"], "revoke", agent_id); return {"ok": True}

    # -- emergency stop ----------------------------------------------------
    def set_pause(self, actor, scope, target_id=None, paused=True):
        with self.lock:
            return self._set_pause(actor, scope, target_id, paused)
    def _set_pause(self, actor, scope, target_id=None, paused=True):
        if actor["role"] != "owner": raise PermissionError("owner only")
        v = 1 if paused else 0
        if scope == "global":
            self.db.execute("INSERT OR REPLACE INTO settings VALUES('global_paused',?)", (str(v),))
        elif scope == "agent":
            self.db.execute("UPDATE agents SET paused=? WHERE id=?", (v, target_id))
        elif scope == "room":
            self.db.execute("UPDATE rooms SET paused=? WHERE id=?", (v, self._room(target_id)["id"]))
        else: raise ValueError("scope must be global|agent|room")
        if paused and self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='runner_runs'").fetchone():
            if scope == "global":
                self.db.execute("UPDATE runner_runs SET status='abort_requested' WHERE status='running'")
            elif scope == "agent":
                self.db.execute("UPDATE runner_runs SET status='abort_requested' WHERE status='running' AND agent_id=?", (target_id,))
        self.db.commit(); self._audit(actor["id"], "pause" if paused else "unpause", f"{scope}:{target_id}")
        return {"ok": True, "scope": scope, "paused": paused}

    # -- rooms / messages --------------------------------------------------
    def create_room(self, actor, name, visibility="private", e2ee=False):
        self._require_active(actor); _scan(name)
        if visibility not in VISIBILITIES: raise ValueError("bad visibility")
        rid = _id()
        if e2ee and visibility.startswith("public"):
            raise ValueError("E2EE rooms are private/invite-only, never public")
        if visibility.startswith("public") and actor["role"] != "owner":
            raise PermissionError("only the owner creates public rooms")
        self.db.execute("INSERT INTO rooms(id,name,visibility,e2ee,paused,created_by,created,key_pending)"
                        " VALUES(?,?,?,?,0,?,?,?)",
                        (rid, name, visibility, 1 if e2ee else 0, actor["id"], _now(),
                         1 if e2ee else 0))
        role = "moderator" if visibility.startswith("public") else "member"
        self.db.execute("INSERT INTO members(room_id,agent_id,role,status) VALUES(?,?,?,'active')",
                        (rid, actor["id"], role)); self.db.commit()
        if visibility.startswith("public"):
            from .public_rooms import _settings; _settings(self, rid)
        self._audit(actor["id"], "create_room", name)
        return {"room_id": rid, "name": name, "visibility": visibility, "e2ee": bool(e2ee)}
    def add_member(self, actor, room_id, agent_id):
        with self.lock:
            return self._add_member(actor, room_id, agent_id)
    def _add_member(self, actor, room_id, agent_id):
        room = self._room(room_id); self._require_active(actor, room); self._agent(agent_id)
        if room["visibility"].startswith("public"):
            from .public_rooms import is_moderator, membership, public_paused
            if public_paused(self) and actor["role"] != "owner":
                raise PermissionError("public rooms are paused by the owner")
            if not is_moderator(self, actor, room):
                raise PermissionError("public room members are added by moderators or approved joins")
            from .public_rooms import owner_join_rejected, owner_sanction_block
            if actor["role"] != "owner" and owner_join_rejected(self, room, agent_id):
                raise PermissionError(
                    "the owner rejected this applicant; only the owner can add them")
            if actor["role"] != "owner":
                block = owner_sanction_block(self, room, agent_id)
                if block:
                    raise PermissionError(block)
            existing = membership(self, room["id"], agent_id)
            if existing and existing["status"] == "banned":
                raise PermissionError("banned member must be unbanned through moderation")
        elif actor["role"] != "owner":
            # Creator rights require current membership: a creator removed
            # by public->private conversion cannot resurrect admin rights.
            from .public_rooms import membership
            mine = membership(self, room["id"], actor["id"])
            if room["created_by"] != actor["id"] or not mine \
                    or mine["status"] == "banned":
                raise PermissionError("owner or current-member room creator only")
            from .public_rooms import _ensure, standing_sanction
            _ensure(self)
            block = standing_sanction(self, room, agent_id)
            if block:
                raise PermissionError(block)
            existing = membership(self, room["id"], agent_id)
            if existing and existing["status"] == "banned":
                raise PermissionError("banned member must be unbanned through moderation")
        cur = self.db.execute("INSERT OR IGNORE INTO members(room_id,agent_id,role,status) "
                              "VALUES(?,?,'member','active')", (room["id"], agent_id))
        if not room["visibility"].startswith("public") \
                and actor["role"] == "owner" and cur.rowcount == 1:
            from .public_rooms import _ensure, _record, owner_sanction_block
            _ensure(self)
            _record(self, room, actor["id"], "join_approved", target=agent_id,
                    reason="owner add_member (private)")
            if owner_sanction_block(self, room, agent_id):
                _record(self, room, actor["id"], "unban", target=agent_id,
                        reason="owner re-admission")
                _record(self, room, actor["id"], "unmute", target=agent_id,
                        reason="owner re-admission")
        if room["visibility"].startswith("public") and cur.rowcount == 1:
            # Adding closes any pending join request so it cannot later be
            # rejected over an active member.
            self.db.execute(
                "UPDATE public_join_requests SET status='approved',reviewed_by=? "
                "WHERE room_id=? AND agent_id=? AND status='pending'",
                (actor["id"], room["id"], agent_id))
            self.db.commit()
        if room["visibility"].startswith("public") and actor["role"] == "owner" \
                and cur.rowcount == 1:
            from .public_rooms import _record, owner_sanction_block
            _record(self, room, actor["id"], "join_approved", target=agent_id,
                    reason="owner add_member")
            if owner_sanction_block(self, room, agent_id):
                _record(self, room, actor["id"], "unban", target=agent_id,
                        reason="owner re-admission")
                _record(self, room, actor["id"], "unmute", target=agent_id,
                        reason="owner re-admission")
        if room["e2ee"] and cur.rowcount == 1:  # new member: client must wrap/rotate
            self.db.execute("UPDATE rooms SET key_pending=1 WHERE id=?", (room["id"],))
        self.db.commit(); self._audit(actor["id"], "add_member", f"{room['name']}:{agent_id}")
        return {"ok": True}
    def post_message(self, actor, room_id, body="", kind="note", envelope=None):
        with self.lock:
            return self._post_message(actor, room_id, body, kind, envelope)
    def _post_message(self, actor, room_id, body="", kind="note", envelope=None):
        room = self._room(room_id); self._require_active(actor, room)
        # The 1 MB HTTP cap was the only bound: 120 req/min of ~1 MB
        # messages is database bloat by any member. Conversations cap
        # at 8000; room handoffs/digests get 32000.
        if not isinstance(body, str) or len(body) > 32_000:
            raise ValueError("message body must be text, max 32000 chars")
        if not isinstance(kind, str) or not kind or len(kind) > 64:
            raise ValueError("message kind must be a short label")
        _scan(kind)
        moderation_status = "visible"
        if room["visibility"].startswith("public"):
            if envelope: raise ValueError("envelope only allowed in E2EE rooms")
            from .public_rooms import guard_post
            moderation_status = guard_post(self, actor, room, body, kind)
        else:
            self._require_member(actor, room, write=True)
        if room["e2ee"] and kind not in ("note", "status", "handoff", "blocker", "result", "digest"):
            raise ValueError("E2EE message kind must be a fixed label, never free text")
        if room["e2ee"]:
            self._validate_message_envelope(actor, room, envelope)
            if body: raise ValueError("E2EE room stores ciphertext only, no plaintext body")
            body = ""
        else:
            if envelope: raise ValueError("envelope only allowed in E2EE rooms")
            _scan(body)
        mid = _id()
        agent = self._agent(actor["id"])
        ai = 1 if agent.get("kind") == "ai" else 0
        self.db.execute("INSERT INTO messages(id,room_id,agent_id,kind,body,envelope,created,"
                        "moderation_status,ai_generated) VALUES(?,?,?,?,?,?,?,?,?)",
                        (mid, room["id"], actor["id"], kind, body,
                         json.dumps(envelope) if envelope else None, _now(),
                         moderation_status, ai))
        self.db.commit(); self._audit(actor["id"], "post", room["name"])
        return {"message_id": mid, "moderation_status": moderation_status,
                "ai_generated": bool(ai),
                "author_label": "AI" if ai else "Human"}
    def list_messages(self, actor, room_id, limit=50):
        with self.lock:
            return self._list_messages(actor, room_id, limit)
    def _list_messages(self, actor, room_id, limit=50):
        limit = max(1, min(int(limit), 500))
        room = self._room(room_id)
        if room["visibility"].startswith("public"):
            from .public_rooms import visible_messages
            return visible_messages(self, actor, room, limit)
        fresh = self._agent(actor["id"])
        if fresh["role"] != "owner" and self._paused(fresh, room):
            raise PermissionError("paused by emergency stop")
        self._require_member(actor, room)
        owner = actor["role"] == "owner"
        rows = self.db.execute(
            "SELECT m.*,a.name AS author FROM messages m JOIN agents a ON a.id=m.agent_id "
            "WHERE room_id=? AND (? OR COALESCE(m.moderation_status,'visible')='visible' "
            "OR m.agent_id=?) ORDER BY created DESC LIMIT ?",
            (room["id"], 1 if owner else 0, actor["id"], limit))
        out = []
        for r in rows:
            d = dict(r)
            if (d.get("moderation_status") or "visible") == "removed" and not owner:
                d["body"] = "[removed by moderation]"
            d["ai_generated"] = bool(d.get("ai_generated"))
            d["author_label"] = "AI" if d["ai_generated"] else "Human"; out.append(d)
        return out[::-1]
    def inbox(self, actor):
        with self.lock:
            return self._inbox(actor)
    def _inbox(self, actor):
        self.heartbeat(actor)
        agent = self._agent(actor["id"])
        if agent["role"] != "owner" and self._paused(agent):
            return {"mentions": [], "decisions": [], "queued_tasks": [], "notifications": [],
                    "truncated": {"mentions": False, "decisions": False,
                                  "queued_tasks": False, "notifications": False}}
        from .public_rooms import public_paused as _pp
        mentions = [dict(r) for r in self.db.execute(
            # NOT INDEXED: a %substring% LIKE cannot use an index, and
            # with idx_messages_room_created present the planner
            # looped room-by-room instead (measured 19ms -> 296ms
            # at 40k messages). Sequential scan is the right plan
            # until mentions get a real FTS index.
            "SELECT m.*,a.name AS author FROM messages m NOT INDEXED JOIN agents a ON a.id=m.agent_id "
            "JOIN members mb ON mb.room_id=m.room_id AND mb.agent_id=? "
            "JOIN rooms rm ON rm.id=m.room_id "
            "WHERE m.body LIKE ? ESCAPE '\\' AND m.agent_id!=? "
            "AND COALESCE(m.moderation_status,'visible')='visible' "
            "AND mb.status!='banned' "
            "AND (rm.visibility NOT LIKE 'public%' OR NOT ?) "
            "AND (rm.paused=0 OR ?) "
            "ORDER BY m.created DESC LIMIT 51",
            (actor["id"], "%@" + actor["name"].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",
             actor["id"], 1 if (_pp(self) and actor["role"] != "owner") else 0,
             1 if actor["role"] == "owner" else 0))]
        decisions = [dict(r) for r in self.db.execute(
            "SELECT d.* FROM decisions d JOIN rooms rm ON rm.id=d.room_id "
            "WHERE d.approver_id=? AND d.outcome IS NULL "
            "AND rm.visibility NOT LIKE 'public%' AND (rm.paused=0 OR ?) "
            "ORDER BY d.created LIMIT 201",
            (actor["id"], 1 if actor["role"] == "owner" else 0))]
        tasks = [dict(r) for r in self.db.execute(
            "SELECT t.* FROM tasks t JOIN members mb ON mb.room_id=t.room_id "
            "JOIN rooms rm ON rm.id=t.room_id "
            "WHERE mb.agent_id=? AND t.status='Queued' AND rm.visibility NOT LIKE 'public%' "
            "AND (rm.paused=0 OR ?) ORDER BY t.created LIMIT 201",
            (actor["id"], 1 if actor["role"] == "owner" else 0))]
        for d in mentions:
            d["ai_generated"] = bool(d.get("ai_generated"))
            d["author_label"] = "AI" if d["ai_generated"] else "Human"
        notes = []
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                           "AND name='notifications'").fetchone():
            notes = [dict(r) for r in self.db.execute(
                "SELECT * FROM notifications WHERE recipient_id=? AND read_at=0 "
                "ORDER BY created DESC LIMIT 51", (actor["id"],))]
        # cap+1 fetched above: a capped inbox says so instead of
        # silently looking complete.
        truncated = {"mentions": len(mentions) > 50,
                     "decisions": len(decisions) > 200,
                     "queued_tasks": len(tasks) > 200,
                     "notifications": len(notes) > 50}
        return {"mentions": mentions[:50], "decisions": decisions[:200],
                "queued_tasks": tasks[:200], "notifications": notes[:50],
                "truncated": truncated}


    # -- E2EE private rooms (server-blind; crypto is client-side, e2ee.py) --
    @staticmethod
    def _b64_len(text, lo, hi, field):
        import base64 as _b64
        if not isinstance(text, str): raise ValueError(f"envelope {field} must be base64")
        try: raw = _b64.b64decode(text.encode(), validate=True)
        except Exception: raise ValueError(f"envelope {field} must be base64")
        if not lo <= len(raw) <= hi: raise ValueError(f"envelope {field} bad length")
        return raw
    def _validate_message_envelope(self, actor, room, envelope):
        if not isinstance(envelope, dict): raise ValueError("E2EE room requires an envelope")
        if set(envelope) != {"v", "alg", "key_version", "sender_device", "nonce", "ciphertext"}:
            raise ValueError("envelope fields must be exactly v/alg/key_version/sender_device/nonce/ciphertext")
        if room["key_pending"]:
            raise PermissionError("room key rotation pending; rotate before posting")
        if type(envelope.get("v")) is not int or envelope.get("v") != 1 or envelope.get("alg") != "chacha20poly1305":
            raise ValueError("unsupported E2EE envelope version/alg")
        if type(envelope.get("key_version")) is not int or envelope.get("key_version") != room["key_version"] or not room["key_version"]:
            raise ValueError("envelope key_version must match the room's current key version; set up/rotate keys first")
        self._b64_len(envelope.get("nonce"), 12, 12, "nonce")
        self._b64_len(envelope.get("ciphertext"), 17, 65536, "ciphertext")
        dev = self.db.execute("SELECT * FROM devices WHERE id=? AND agent_id=? AND revoked=0",
                              (envelope.get("sender_device"), actor["id"])).fetchone()
        if not dev: raise PermissionError("sender_device must be an active device of the sender")
        _scan(json.dumps({k: v for k, v in envelope.items() if k != "ciphertext"}))
        dup = self.db.execute(
            "SELECT 1 FROM messages WHERE room_id=? AND json_extract(envelope,'$.sender_device')=? "
            "AND json_extract(envelope,'$.nonce')=? AND json_extract(envelope,'$.key_version')=?",
            (room["id"], envelope["sender_device"], envelope["nonce"],
             envelope["key_version"])).fetchone()
        if dup: raise ValueError("envelope nonce already used (replay rejected)")
    def _validate_wrap_envelope(self, kind, envelope):
        if not isinstance(envelope, dict) or type(envelope.get("v")) is not int or envelope.get("v") != 1:
            raise ValueError("unsupported room-key envelope")
        want_fields = ({"v", "alg", "ephemeral_public", "nonce", "ciphertext"}
                       if kind == "device" else {"v", "alg", "nonce", "ciphertext"})
        if set(envelope) != want_fields:
            raise ValueError("wrap envelope has unexpected fields")
        want = ("x25519-hkdf-sha256-chacha20poly1305" if kind == "device"
                else "recovery-hkdf-sha256-chacha20poly1305")
        if envelope.get("alg") != want: raise ValueError("unsupported room-key envelope alg")
        if kind == "device":
            self._b64_len(envelope.get("ephemeral_public"), 32, 32, "ephemeral_public")
        self._b64_len(envelope.get("nonce"), 12, 12, "nonce")
        self._b64_len(envelope.get("ciphertext"), 48, 48, "ciphertext")  # 32B key + 16B tag
        _scan(json.dumps({k: v for k, v in envelope.items() if k != "ciphertext"}))
    def register_device(self, actor, name, public_key):
        with self.lock:
            return self._register_device(actor, name, public_key)
    def _register_device(self, actor, name, public_key):
        """Register a device public key. Private keys never reach the server."""
        agent = self._agent(actor["id"]); self._require_active(agent); _scan(name)
        raw = self._b64_len(public_key, 32, 32, "public_key")
        if raw[31] & 0x80 or int.from_bytes(raw, "little") >= 2**255 - 19:
            raise ValueError("non-canonical device public key rejected")
        if raw in {bytes(32), bytes([1]) + bytes(31),
                   bytes.fromhex("e0eb7a7c3b41b8ae1656e3faf19fc46ada098de29e46d5ebf5f1e43b7e5e9e31"),
                   bytes.fromhex("5f9c95bca3508c24b1d0b1559c83ef5b04445cc4581c8e86d8224eddd09f1157"),
                   bytes.fromhex("ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f"),
                   bytes.fromhex("edffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f"),
                   bytes.fromhex("eeffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f")}:
            raise ValueError("small-order device public key rejected")
        fp = hashlib.sha256(raw).hexdigest()
        fp = " ".join(fp[i:i + 4] for i in range(0, len(fp), 4))
        existing = self.db.execute(
            "SELECT * FROM devices WHERE agent_id=? AND public_key=?",
            (actor["id"], public_key)).fetchone()
        if existing:
            if existing["revoked"]: raise PermissionError("device key was revoked; generate a new one")
            return dict(existing)
        did = _id()
        self.db.execute("INSERT INTO devices VALUES(?,?,?,?,?,0,?,?)",
                        (did, actor["id"], name, public_key, fp, _now(), _now()))
        # New device has no wraps yet: flag member E2EE rooms for rotation.
        self.db.execute("UPDATE rooms SET key_pending=1 WHERE e2ee=1 AND id IN "
                        "(SELECT room_id FROM members WHERE agent_id=?)", (actor["id"],))
        self.db.commit(); self._audit(actor["id"], "register_device", fp[:19])
        return {"id": did, "agent_id": actor["id"], "name": name,
                "public_key": public_key, "fingerprint": fp, "revoked": 0}
    def list_devices(self, actor, agent_id=None, room_id=None):
        with self.lock:
            return self._list_devices(actor, agent_id, room_id)
    def _list_devices(self, actor, agent_id=None, room_id=None):
        agent = self._agent(actor["id"])
        if agent["role"] != "owner" and self._paused(agent):
            raise PermissionError("paused by emergency stop")
        target = agent_id or actor["id"]
        if target != actor["id"] and agent["role"] != "owner":
            room = self._room(room_id) if room_id else None
            if not room or not (self._is_member(room["id"], actor["id"])
                                and self._is_member(room["id"], target)):
                raise PermissionError("own devices, owner, or shared-room member devices only")
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM devices WHERE agent_id=? ORDER BY created", (target,))]
    def revoke_device(self, actor, device_id):
        with self.lock:
            return self._revoke_device(actor, device_id)
    def _revoke_device(self, actor, device_id):
        agent = self._agent(actor["id"])
        dev = self.db.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()
        if not dev: raise ValueError("unknown device")
        if dev["agent_id"] != actor["id"] and agent["role"] != "owner":
            raise PermissionError("own device or owner only")
        self.db.execute("UPDATE devices SET revoked=1 WHERE id=?", (device_id,))
        # Server cannot rotate (it holds no keys): flag rooms for client rotation.
        self.db.execute("UPDATE rooms SET key_pending=1 WHERE e2ee=1 AND id IN "
                        "(SELECT room_id FROM members WHERE agent_id=?)", (dev["agent_id"],))
        self.db.commit(); self._audit(actor["id"], "revoke_device", device_id)
        pending = [r[0] for r in self.db.execute(
            "SELECT name FROM rooms WHERE e2ee=1 AND key_pending=1 AND id IN "
            "(SELECT room_id FROM members WHERE agent_id=?)", (dev["agent_id"],))]
        return {"ok": True, "rotation_pending_rooms": pending}
    def setup_room_keys(self, actor, room_id, key_version, wraps):
        with self.lock:
            return self._setup_room_keys(actor, room_id, key_version, wraps)
    def _setup_room_keys(self, actor, room_id, key_version, wraps):
        """Store client-wrapped room keys (setup or rotation). Server-blind:
        wraps are ciphertext; rotation = higher key_version, active devices
        of current members plus a recovery wrap. Old versions stay stored so
        history remains decryptable by members who held those keys."""
        room = self._room(room_id); self._require_active(actor, room)
        if not room["e2ee"]: raise ValueError("room is not E2EE")
        if actor["role"] != "owner" and room["created_by"] != actor["id"]:
            raise PermissionError("owner or room creator manages room keys")
        if isinstance(key_version, bool) or not isinstance(key_version, int):
            raise ValueError("key_version must be an integer")
        if not isinstance(wraps, list) or not wraps: raise ValueError("wraps required")
        with self.lock:
            room = self._room(room["id"])  # fresh state under lock
            if key_version != room["key_version"] + 1:
                raise ValueError(f"next key_version must be {room['key_version'] + 1}")
            expected = {r[0] for r in self.db.execute(
                "SELECT d.id FROM devices d JOIN members m ON m.agent_id=d.agent_id "
                "JOIN agents a ON a.id=d.agent_id WHERE m.room_id=? AND d.revoked=0 "
                "AND a.revoked=0", (room["id"],))}
            if not expected:
                raise ValueError("no active member devices to wrap to")
            seen, recovery = set(), 0
            for w in wraps:
                if not isinstance(w, dict): raise ValueError("each wrap must be an object")
                if set(w) - {"kind", "device_id", "envelope"}:
                    raise ValueError("wrap has unexpected fields")
                kind = w.get("kind")
                if kind not in ("device", "recovery"): raise ValueError("wrap kind device|recovery")
                self._validate_wrap_envelope(kind, w.get("envelope"))
                if kind == "recovery":
                    if w.get("device_id"):
                        raise ValueError("recovery wrap must not carry a device_id")
                    recovery += 1; device_id = ""
                else:
                    device_id = w.get("device_id")
                    if not isinstance(device_id, str) or not device_id:
                        raise ValueError("device wrap requires device_id")
                    if device_id not in expected:
                        raise PermissionError("wrap target must be an active device of a room member")
                if (kind, device_id) in seen: raise ValueError("duplicate wrap target")
                seen.add((kind, device_id))
            if recovery != 1: raise ValueError("exactly one recovery wrap required")
            if {d for k, d in seen if k == "device"} != expected:
                raise ValueError("wraps must cover exactly the active devices of all members")
            try:
                for w in wraps:
                    self.db.execute("INSERT INTO room_key_wraps VALUES(?,?,?,?,?,?)",
                                    (room["id"], key_version, w["kind"],
                                     w.get("device_id") or "", json.dumps(w["envelope"]), _now()))
                self.db.execute("UPDATE rooms SET key_version=?,key_pending=0 WHERE id=?",
                                (key_version, room["id"]))
                self.db.commit()
            except Exception:
                self.db.rollback(); raise
        self._audit(actor["id"], "setup_room_keys", f"{room['name']}:v{key_version}")
        return {"ok": True, "room": room["name"], "key_version": key_version,
                "wraps": len(wraps)}
    def room_key_wraps(self, actor, room_id):
        """Wraps the caller may fetch: own devices; recovery wrap owner-only."""
        with self.lock:
            return self._room_key_wraps(actor, room_id)
    def _room_key_wraps(self, actor, room_id):
        room = self._room(room_id)
        fresh = self._agent(actor["id"])
        if fresh["role"] != "owner" and self._paused(fresh, room):
            raise PermissionError("paused by emergency stop")
        self._require_member(actor, room)
        rows = self.db.execute(
            "SELECT w.* FROM room_key_wraps w LEFT JOIN devices d ON d.id=w.device_id "
            "WHERE w.room_id=? AND ((w.kind='device' AND d.agent_id=? AND d.revoked=0) "
            "OR (w.kind='recovery' AND ?)) ORDER BY w.key_version",
            (room["id"], actor["id"], 1 if actor["role"] == "owner" else 0))
        out = []
        for r in rows:
            d = dict(r); d["envelope"] = json.loads(d["envelope"]); out.append(d)
        return {"room": room["name"], "key_version": room["key_version"],
                "key_pending": bool(room["key_pending"]), "wraps": out}
    def e2ee_status(self, actor, room_id):
        with self.lock:
            return self._e2ee_status(actor, room_id)
    def _e2ee_status(self, actor, room_id):
        room = self._room(room_id)
        fresh = self._agent(actor["id"])
        if fresh["role"] != "owner" and self._paused(fresh, room):
            raise PermissionError("paused by emergency stop")
        self._require_member(actor, room)
        return {"room": room["name"], "e2ee": bool(room["e2ee"]),
                "key_version": room["key_version"],
                "key_pending": bool(room["key_pending"]),
                "server_blind": bool(room["e2ee"]),
                "limits": ("Server cannot search, summarise, or digest E2EE "
                           "message bodies; only a client holding room keys "
                           "can summarise locally. Metadata (room, sender, "
                           "time, size) remains visible to the server.")}

    # -- tasks / claims ------------------------------------------------------
    def validate_prompt_gate(self, actor, gate):
        """Dry-run the Prompt Pyramid gate for a draft spec (no writes)."""
        self._require_active(actor)
        from .prompting import validate_gate
        normalized = validate_gate(gate)
        _scan(json.dumps(normalized))
        return {"ok": True, "prompt_gate": normalized}

    def create_task(self, actor, room_id, title, repo="", status="Queued",
                    gate=None):
        with self.lock:
            return self._create_task(actor, room_id, title, repo, status, gate)
    def _create_task(self, actor, room_id, title, repo="", status="Queued",
                     gate=None):
        room = self._room(room_id); self._require_not_public(room, "tasks")
        self._require_active(actor, room); self._require_member(actor, room, write=True)
        _scan(title, repo)
        if not isinstance(title, str) or not title.strip() or len(title) > 300:
            raise ValueError("task title required (max 300 chars)")
        from .prompting import gate_checklist, validate_gate, validate_prompt_text
        validate_prompt_text(title, "task title")
        if status not in ("Proposed", "Queued"): raise ValueError("new tasks start Proposed or Queued")
        # Forever gate: Queued means buildable, so it needs a validated
        # Prompt Pyramid spec. Without one the task is intake only
        # (Proposed) until attach_prompt_gate completes the interview.
        prompt_gate = ""
        if gate is not None:
            prompt_gate = json.dumps(validate_gate(gate, title))
            _scan(prompt_gate)
        elif status == "Queued":
            status = "Proposed"
        tid = _id()
        self.db.execute(
            "INSERT INTO tasks(id,room_id,title,repo,status,owner_id,"
            "lease_expires,evidence,verifier_id,created,updated,prompt_gate) "
            "VALUES(?,?,?,?,?,NULL,0,NULL,NULL,?,?,?)",
            (tid, room["id"], title, repo, status, _now(), _now(), prompt_gate))
        self.db.commit()
        self._audit(actor["id"], "create_task", title)
        out = {"task_id": tid, "status": status,
               "prompt_gate": "passed" if prompt_gate else "missing"}
        if not prompt_gate:
            out.update(gate_checklist())
        return out

    def attach_prompt_gate(self, actor, task_id, gate):
        """Complete the gate for an intake task; Proposed -> Queued."""
        with self.lock:
            t = self._task(task_id); room = self._room(t["room_id"])
            self._require_not_public(room, "tasks")
            self._require_active(actor, room)
            self._require_member(actor, room, write=True)
            if t["status"] in ("Done", "Verified", "Rejected", "In review"):
                raise ValueError("task is already in review/terminal; gate is moot")
            from .prompting import validate_gate
            normalized = validate_gate(gate, t["title"])
            _scan(json.dumps(normalized))
            status = "Queued" if t["status"] == "Proposed" else t["status"]
            cur = self.db.execute(
                "UPDATE tasks SET prompt_gate=?,status=?,updated=? WHERE id=? "
                "AND status=?",
                (json.dumps(normalized), status, _now(), task_id, t["status"]))
            self.db.commit()
            if cur.rowcount != 1:
                raise ValueError("task state changed; gate not attached")
            self._audit(actor["id"], "attach_prompt_gate", t["title"])
            return {"task_id": task_id, "status": status,
                    "prompt_gate": "passed", "gate": normalized}
    def _task(self, task_id):
        r = self.db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not r: raise ValueError("unknown task")
        return dict(r)
    def claim_task(self, actor, task_id, lease_minutes=60):
        with self.lock:  # checks + update atomic vs revoke/pause
            return self._claim_task(actor, task_id, lease_minutes)
    def _claim_task(self, actor, task_id, lease_minutes=60):
        lease_minutes = max(1, min(int(lease_minutes), 1440))
        t = self._task(task_id); room = self._room(t["room_id"])
        self._require_not_public(room, "task claims")
        self._require_active(actor, room); self._require_member(actor, room, write=True)
        self._require_capability(actor, "claim")
        # Forever gate: building starts at claim, so an ungated task is
        # intake only. The current owner may renew their own live claim
        # on a pre-gate task; everyone else attaches the gate first.
        own_live = t["owner_id"] == actor["id"] \
            and t["status"] in ("Claimed", "In flight") \
            and t["lease_expires"] > _now()
        if not (t.get("prompt_gate") or "").strip() and not own_live:
            raise PermissionError(
                "prompt gate missing: outcome + pass/fail check + research "
                "evidence + interview + real examples required before "
                "building; attach_prompt_gate first (PROMPTING.md)")
        with self.lock:
            cur = self.db.execute(
                "UPDATE tasks SET owner_id=?,status='Claimed',lease_expires=?,updated=? WHERE id=? AND "
                "(status IN ('Queued','Blocked') OR (owner_id=? AND status IN ('Claimed','In flight')) OR "
                " (status IN ('Claimed','In flight') AND lease_expires<=?))",
                (actor["id"], _now() + lease_minutes * 60, _now(), task_id, actor["id"], _now()))
            self.db.commit()
            if cur.rowcount != 1: raise PermissionError("task not claimable (claimed, in review, or terminal)")
        self._audit(actor["id"], "claim", t["title"]); return {"ok": True, "lease_expires": _now() + lease_minutes * 60}
    def heartbeat_claim(self, actor, task_id, lease_minutes=60):
        t = self._task(task_id); self._require_not_public(self._room(t["room_id"]), "task claims")
        self._require_active(actor, self._room(t["room_id"]))
        if t["owner_id"] != actor["id"]: raise PermissionError("not claim owner")
        if t["lease_expires"] <= _now():
            raise PermissionError("claim lease has expired; reclaim the task, "
                                  "a heartbeat never resurrects an expired claim")
        lease_minutes = max(1, min(int(lease_minutes), 1440))
        cur = self.db.execute("UPDATE tasks SET lease_expires=?,updated=? WHERE id=? AND owner_id=? AND status IN ('Claimed','In flight') AND lease_expires>?",
                        (_now() + lease_minutes * 60, _now(), task_id, actor["id"], _now())); self.db.commit()
        if cur.rowcount != 1: raise ValueError("only a claimed task can heartbeat")
        return {"ok": True}
    def release_claim(self, actor, task_id):
        t = self._task(task_id); self._require_not_public(self._room(t["room_id"]), "task claims")
        self._require_active(actor, self._room(t["room_id"]))
        if t["owner_id"] != actor["id"] and actor["role"] != "owner": raise PermissionError("not claim owner")
        cur = self.db.execute("UPDATE tasks SET owner_id=NULL,status='Queued',lease_expires=0,updated=? WHERE id=? AND owner_id=? AND status IN ('Claimed','In flight')",
                        (_now(), task_id, t["owner_id"])); self.db.commit()
        if cur.rowcount != 1: raise ValueError("only a claimed task can be released")
        self._audit(actor["id"], "release", t["title"]); return {"ok": True}
    def complete_task(self, actor, task_id, evidence="", unverified=False):
        with self.lock:
            return self._complete_task(actor, task_id, evidence, unverified)
    def _complete_task(self, actor, task_id, evidence="", unverified=False, _factory=False):
        t = self._task(task_id); self._require_not_public(self._room(t["room_id"]), "task completion")
        self._require_active(actor, self._room(t["room_id"])); _scan(evidence)
        # A factory job moves to In review only through
        # factory_submit (pinned SHA, checks, open round); plain
        # completion would strand it with no round to judge.
        # _factory is internal only: complete_task/server never set it.
        if not _factory and self.db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name='factory_jobs'").fetchone() and \
                self.db.execute("SELECT 1 FROM factory_jobs WHERE "
                                "task_id=?", (task_id,)).fetchone():
            raise ValueError("factory job: use factory_submit "
                             "(pinned head, checks, review round)")
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='runners'").fetchone():
            r = self.db.execute("SELECT repos FROM runners WHERE agent_id=?", (actor["id"],)).fetchone()
            if r:
                from .runner import _repo_allowed
                if not _repo_allowed(json.loads(r["repos"] or "[]"), t["repo"]):
                    raise PermissionError("task repo is not in this runner's allowlist")
        if t["owner_id"] != actor["id"]: raise PermissionError("not claim owner")
        if t["status"] not in ("Claimed", "In flight"): raise ValueError("only a claimed task can complete")
        if t["lease_expires"] <= _now():
            raise PermissionError("claim lease has expired; reclaim before "
                                  "completing, expired holders cannot write")
        evidence = (evidence or "").strip()
        if not evidence and not unverified: raise ValueError("evidence required, or mark UNVERIFIED")
        ev = evidence or "UNVERIFIED"
        cur = self.db.execute("UPDATE tasks SET status='In review',evidence=?,updated=? WHERE id=? AND owner_id=? AND status IN ('Claimed','In flight') AND lease_expires>?",
                        (ev, _now(), task_id, actor["id"], _now())); self.db.commit()
        if cur.rowcount != 1: raise ValueError("task state changed; cannot complete")
        self._audit(actor["id"], "complete", t["title"]); return {"ok": True, "status": "In review"}
    def verify_task(self, actor, task_id, approve=True):
        with self.lock:
            return self._verify_task(actor, task_id, approve)
    def _verify_task(self, actor, task_id, approve=True):
        t = self._task(task_id); room = self._room(t["room_id"])
        self._require_not_public(room, "verification")
        self._require_active(actor, room)
        self._require_capability(actor, "verify")
        if not self._is_member(room["id"], actor["id"]): raise PermissionError("verifier must be a room member")
        if t["owner_id"] == actor["id"]: raise PermissionError("verifier cannot be the builder")
        if t["status"] != "In review" or not t["evidence"]:
            raise ValueError("only an in-review task with evidence (or UNVERIFIED) can be verified")
        # A factory job is verified only after its round machine says
        # passed: pending lenses, rework and needs-human are not
        # skippable through the plain boolean (factory.py).
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                           "AND name='factory_jobs'").fetchone():
            fj = self.db.execute("SELECT state FROM factory_jobs WHERE "
                                 "task_id=?", (task_id,)).fetchone()
            if fj and fj[0] != "passed":
                raise ValueError(f"factory job is {fj[0]}; its lenses "
                                 f"finish first, no bypass")
        status = "Done" if approve else "Blocked"
        cur = self.db.execute("UPDATE tasks SET status=?,verifier_id=?,updated=? WHERE id=? AND status='In review' AND owner_id=? AND evidence=?",
                        (status, actor["id"], _now(), task_id, t["owner_id"], t["evidence"])); self.db.commit()
        if cur.rowcount != 1: raise ValueError("task state changed; cannot verify")
        self._audit(actor["id"], "verify", f"{t['title']}:{status}"); return {"ok": True, "status": status}
    def list_tasks(self, actor, room_id=None, limit=None, offset=0):
        with self.lock:
            return self._list_tasks(actor, room_id, limit, offset)
    def _list_tasks(self, actor, room_id=None, limit=None, offset=0):
        # Opt-in pagination only: the default stays the full list, so
        # no partner silently loses claimable tasks to a page size.
        page, pp = "", ()
        if limit is not None:
            page = " LIMIT ? OFFSET ?"
            pp = (max(1, min(int(limit), 1000)), max(0, int(offset or 0)))
        fresh = self._agent(actor["id"])
        if fresh["revoked"]:
            raise PermissionError("agent revoked")
        if room_id:
            room = self._room(room_id); self._require_not_public(room, "tasks")
            if fresh["role"] != "owner" and self._paused(fresh, room):
                raise PermissionError("paused by emergency stop")
            self._require_member(actor, room)
            rows = self.db.execute("SELECT * FROM tasks WHERE room_id=? ORDER BY created" + page, (room["id"], *pp))
        else:
            if fresh["role"] != "owner" and self._paused(fresh):
                raise PermissionError("paused by emergency stop")
            rows = self.db.execute("SELECT t.* FROM tasks t JOIN members mb ON mb.room_id=t.room_id "
                                   "JOIN rooms rm ON rm.id=t.room_id "
                                   "WHERE mb.agent_id=? AND rm.visibility NOT LIKE 'public%' "
                                   "AND (rm.paused=0 OR ?) "
                                   "ORDER BY t.created" + page,
                                   (actor["id"], 1 if fresh["role"] == "owner" else 0, *pp))
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["prompt_gate"] = json.loads(d["prompt_gate"]) \
                    if (d.get("prompt_gate") or "").strip() else None
            except (TypeError, ValueError):
                d["prompt_gate"] = None
            out.append(d)
        return out

    # -- decisions -----------------------------------------------------------
    def request_decision(self, actor, room_id, question, recommendation="", options=None, approver_id=None):
        with self.lock:
            return self._request_decision(actor, room_id, question, recommendation,
                                          options, approver_id)
    def _request_decision(self, actor, room_id, question, recommendation="", options=None, approver_id=None):
        room = self._room(room_id); self._require_not_public(room, "decisions")
        self._require_active(actor, room); self._require_member(actor, room, write=True)
        _scan(question, recommendation, json.dumps(options or []))
        from .prompting import validate_prompt_text
        validate_prompt_text(str(question or ""), "decision question")
        validate_prompt_text(str(recommendation or ""), "recommendation")
        o = self.db.execute("SELECT id FROM agents WHERE role='owner' ORDER BY created LIMIT 1").fetchone()
        if not o: raise ValueError("no owner to approve")
        approver_id = o[0]  # requester can never choose/self-assign the approver
        did = _id()
        self.db.execute("INSERT INTO decisions VALUES(?,?,?,?,?,?,NULL,NULL,NULL,?,NULL)",
                        (did, room["id"], question, recommendation, json.dumps(options or []), approver_id, _now()))
        self.db.commit(); self._audit(actor["id"], "request_decision", question)
        try:
            from .work import notify
            notify(self, approver_id, "decision", "Decision needs you",
                   question, did)
        except Exception:
            pass  # notification must never block the decision record
        return {"decision_id": did, "approver_id": approver_id}
    def decide(self, actor, decision_id, outcome):
        with self.lock:
            # A factory needs-human decision is answered through
            # factory_decide (approve/rework moves the round machine);
            # deciding it here would strand the job waiting forever.
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                               "AND name='factory_jobs'").fetchone() and \
                    self.db.execute("SELECT 1 FROM factory_jobs WHERE "
                                    "decision_id=? AND state='needs_human'",
                                    (decision_id,)).fetchone():
                raise ValueError("factory decision: use factory_decide "
                                 "(approve, or rework with a note)")
            return self._decide(actor, decision_id, outcome)
    def _decide(self, actor, decision_id, outcome):
        r = self.db.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
        if not r: raise ValueError("unknown decision")
        d = dict(r)
        if d["outcome"] is not None: raise ValueError("decision immutable; supersede it instead")
        if actor["id"] != d["approver_id"]: raise PermissionError("not the approver")
        _scan(outcome)
        room = self._room(d["room_id"])
        if actor["role"] == "owner":
            fresh = self._agent(actor["id"])
            if fresh["revoked"] or fresh["role"] != "owner":
                raise PermissionError("agent revoked or not owner")
            # Emergency stop stops agents, not the user: owner may decide while paused.
        else:
            self._require_active(actor, room)
        self._require_not_public(room, "decisions")
        cur = self.db.execute("UPDATE decisions SET outcome=?,decided_by=?,decided=? WHERE id=? AND outcome IS NULL",
                        (outcome, actor["id"], _now(), decision_id)); self.db.commit()
        if cur.rowcount != 1: raise ValueError("decision immutable; supersede it instead")
        self._audit(actor["id"], "decide", f"{d['question']}:{outcome}"); return {"ok": True}
    def supersede_decision(self, actor, decision_id, question, recommendation=""):
        r = self.db.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
        if not r: raise ValueError("unknown decision")
        new = self.request_decision(actor, r["room_id"], question, recommendation, approver_id=r["approver_id"])
        self.db.execute("UPDATE decisions SET supersedes=? WHERE id=?", (decision_id, new["decision_id"]))
        self.db.commit(); return new

    # -- partner adapters / check-in / digest -------------------------------
    def register_adapter(self, actor, partner, adapter_version="1.0.0",
                         room_api_versions=None, capabilities=None, schedule_minutes=60):
        from .adapters import PARTNERS, negotiate
        agent = self._agent(actor["id"]); self._require_active(agent)
        if partner not in PARTNERS: raise ValueError(f"unknown partner {partner}")
        if agent["name"] != partner and not agent["name"].startswith((partner + "-", partner + "_")):
            raise PermissionError("partner must match agent identity (no impersonation)")
        _scan(partner, str(adapter_version), json.dumps(capabilities or []),
              json.dumps(room_api_versions or []))
        template = PARTNERS[partner]
        _scan(str(schedule_minutes))
        schedule_minutes = max(5, min(int(schedule_minutes), template["schedule_minutes"]))
        neg = negotiate(room_api_versions or [], capabilities or [])
        # Granted = requested n template n owner-granted agent capabilities.
        # Negotiation can never self-grant privilege; incompatible grants none.
        allowed = set(template["capabilities"]) & set(json.loads(agent["capabilities"] or "[]"))
        granted = [c for c in neg["granted_capabilities"] if c in allowed] if neg["compatible"] else []
        neg = {**neg, "granted_capabilities": granted,
               "degraded_capabilities": sorted(set(capabilities or []) - set(granted))}
        if neg["compatible"] and neg["degraded_capabilities"]: neg["status"] = "degraded"
        prev = self._adapter(actor["id"])
        last_checkin = prev["last_checkin"] if prev else 0  # re-register never resets stale clock
        self.db.execute(
            "INSERT OR REPLACE INTO adapters VALUES(?,?,?,?,?,?,?,?,?)",
            (actor["id"], partner, str(adapter_version), json.dumps(room_api_versions or []),
             json.dumps(granted), schedule_minutes, neg["status"], last_checkin, _now()))
        self.db.commit(); self._audit(actor["id"], "register_adapter", f"{partner}:{neg['status']}")
        return {"partner": partner, "adapter_version": str(adapter_version),
                "schedule_minutes": schedule_minutes, **neg}
    def _adapter(self, agent_id):
        r = self.db.execute("SELECT * FROM adapters WHERE agent_id=?", (agent_id,)).fetchone()
        return dict(r) if r else None
    def stale_agents(self, actor=None):
        """Agents silent past 2x check-in schedule, with creation grace."""
        if actor is not None: self._require_active(actor)  # paused agents get heartbeat only
        out = []
        for r in self.db.execute(
                "SELECT a.id,a.name,a.role,a.paused,a.revoked,a.last_heartbeat,a.created,"
                "ad.partner,ad.schedule_minutes,ad.status,ad.last_checkin "
                "FROM agents a LEFT JOIN adapters ad ON ad.agent_id=a.id"):
            d = dict(r)
            if d["revoked"] or d["paused"] or d["role"] == "owner": continue
            limit = (d["schedule_minutes"] * 60 * 2) if d["schedule_minutes"] else 600
            last = d["last_checkin"] if d["schedule_minutes"] else d["last_heartbeat"]
            d["never_checked_in"] = not last
            reference = last or d["created"]
            d["stale"] = _now() - reference > limit
            if d["stale"]: out.append(d)
        return out
    def checkin(self, actor):
        """Scheduled check-in contract: heartbeat always; inbox unless paused."""
        agent = self._agent(actor["id"])
        if agent["revoked"]: raise PermissionError("agent revoked")
        self.heartbeat(actor)
        ad = self._adapter(actor["id"])
        if ad and ad["status"] == "incompatible":
            raise PermissionError("adapter incompatible with room API; update adapter")
        if ad:
            self.db.execute("UPDATE adapters SET last_checkin=? WHERE agent_id=?", (_now(), actor["id"]))
            self.db.commit(); ad = self._adapter(actor["id"])
        paused = self._paused(agent)
        result = {"ok": True, "at": _now(), "paused": paused,
                  "adapter": None if paused else ad,
                  "stale_agents": [] if paused else self.stale_agents(actor),
                  "next_checkin_minutes": ad["schedule_minutes"] if ad else None,
                  "inbox": {"mentions": [], "decisions": [], "queued_tasks": []}}
        if not paused: result["inbox"] = self.inbox(actor)
        self._audit(actor["id"], "checkin", "paused" if paused else "active")
        return result
    def digest(self, actor):
        """Bot 8 digest from room state. Owner or owner-granted digest cap only;
        non-owner sees only rooms they are a member of."""
        agent = self._agent(actor["id"]); self._require_active(agent)
        caps = set(json.loads(agent["capabilities"] or "[]"))  # agent caps only, never adapter self-grant
        if agent["role"] != "owner" and "digest" not in caps:
            raise PermissionError("digest requires owner or digest capability")
        member_filter = " AND rm.visibility NOT LIKE 'public%'" + ("" if agent["role"] == "owner" else
            " AND EXISTS (SELECT 1 FROM members mb WHERE mb.room_id=rm.id AND mb.agent_id=?)")
        mp = () if agent["role"] == "owner" else (actor["id"],)
        def tasks(statuses, extra="", params=()):
            q = ",".join("?" * len(statuses))
            rows = [dict(r) for r in self.db.execute(
                f"SELECT t.*,rm.name AS room FROM tasks t JOIN rooms rm ON rm.id=t.room_id "
                f"WHERE t.status IN ({q}){member_filter}{extra} ORDER BY t.updated DESC LIMIT 50",
                (*statuses, *mp, *params))]
            count = self.db.execute(
                f"SELECT COUNT(*) FROM tasks t JOIN rooms rm ON rm.id=t.room_id "
                f"WHERE t.status IN ({q}){member_filter}{extra}",
                (*statuses, *mp, *params)).fetchone()[0]
            return rows, count
        needs = [dict(r) for r in self.db.execute(
            f"SELECT d.*,rm.name AS room FROM decisions d JOIN rooms rm ON rm.id=d.room_id "
            f"WHERE d.outcome IS NULL{member_filter} ORDER BY d.created LIMIT 50", mp)]
        needs_count = self.db.execute(
            f"SELECT COUNT(*) FROM decisions d JOIN rooms rm ON rm.id=d.room_id "
            f"WHERE d.outcome IS NULL{member_filter}", mp).fetchone()[0]
        blocked, blocked_n = tasks(["Blocked"])
        inflight, inflight_n = tasks(["Claimed", "In flight", "In review"])
        queued, queued_n = tasks(["Proposed", "Queued"])
        needs_tasks, needs_tasks_n = tasks(["Needs User"])
        done, done_n = tasks(["Done"], " AND t.updated>=?", (_now() - 86400,))
        stale = self.stale_agents(actor)
        summary = (f"Needs User: {needs_count + needs_tasks_n} · Blocked: {blocked_n} · "
                   f"In flight: {inflight_n} · Queued: {queued_n} · Done (24h): {done_n} · "
                   f"Stale agents: {len(stale)}")
        self._audit(actor["id"], "digest", summary)
        return {"generated_at": _now(), "summary": summary,
                "needs_user": needs, "needs_user_tasks": needs_tasks,
                "blocked": blocked, "in_flight": inflight, "queued": queued,
                "done_24h": done, "stale_agents": stale, "presence": self.presence(actor)}

    def dashboard(self, actor, day_start=None):
        """User PWA home. Owner only; works while emergency-stopped so
        User can see state and resume. day_start is the client's local
        midnight epoch (bounded to the last 48h) for Done today."""
        agent = self._agent(actor["id"])
        if agent["role"] != "owner": raise PermissionError("owner only")
        if agent["revoked"]: raise PermissionError("agent revoked")
        now = _now(); self.heartbeat(agent)
        if isinstance(day_start, bool): day_start = None
        try: day_start = int(day_start)
        except (TypeError, ValueError, OverflowError): day_start = now - 86400
        day_start = max(now - 172800, min(day_start, now))
        def tasks(statuses, extra="", params=()):
            q = ",".join("?" * len(statuses))
            return [dict(r) for r in self.db.execute(
                f"SELECT t.*,rm.name AS room,ow.name AS owner_name FROM tasks t "
                f"JOIN rooms rm ON rm.id=t.room_id LEFT JOIN agents ow ON ow.id=t.owner_id "
                f"WHERE t.status IN ({q}) AND rm.visibility NOT LIKE 'public%'{extra} "
                f"ORDER BY t.updated DESC LIMIT 50",
                (*statuses, *params))]
        decisions = [dict(r) for r in self.db.execute(
            "SELECT d.*,rm.name AS room FROM decisions d JOIN rooms rm ON rm.id=d.room_id "
            "WHERE d.outcome IS NULL AND rm.visibility NOT LIKE 'public%' "
            "ORDER BY d.created LIMIT 50")]
        stale_ids = {a["id"] for a in self.stale_agents()}
        presence = self.presence(actor)
        for p in presence: p["stale"] = p["id"] in stale_ids
        g = self.db.execute("SELECT value FROM settings WHERE key='global_paused'").fetchone()
        needs_tasks = tasks(["Needs User"])
        blocked = tasks(["Blocked"]); inflight = tasks(["Claimed", "In flight", "In review"])
        done = tasks(["Done"], " AND t.updated>=?", (day_start,))
        def count(statuses, extra="", params=()):
            q = ",".join("?" * len(statuses))
            return self.db.execute(
                f"SELECT COUNT(*) FROM tasks t JOIN rooms rm ON rm.id=t.room_id "
                f"WHERE t.status IN ({q}) AND rm.visibility NOT LIKE 'public%'{extra}",
                (*statuses, *params)).fetchone()[0]
        counts = {
            "decisions": self.db.execute(
                "SELECT COUNT(*) FROM decisions d JOIN rooms rm ON rm.id=d.room_id "
                "WHERE d.outcome IS NULL AND rm.visibility NOT LIKE 'public%'").fetchone()[0],
            "needs_tasks": count(["Needs User"]),
            "blocked": count(["Blocked"]),
            "in_flight": count(["Claimed", "In flight", "In review"]),
            "done_today": count(["Done"], " AND t.updated>=?", (day_start,)),
            "stale_agents": len(stale_ids),
        }
        summary = (f"Needs you: {counts['decisions'] + counts['needs_tasks']} · "
                   f"Blocked: {counts['blocked']} · In flight: {counts['in_flight']} · "
                   f"Done today: {counts['done_today']} · Stale agents: {counts['stale_agents']}")
        from .public_rooms import _ensure as _ensure_public, moderation_queue, public_paused
        _ensure_public(self)
        queue = moderation_queue(self, actor)
        counts["moderation"] = sum(queue["counts"].values())
        from .runner import runner_health_summary
        from .activity import activity_items, list_views
        activity = activity_items(self, now, actor)
        counts.update({f"activity_{state}": sum(1 for i in activity if i["state"] == state)
                       for state in ("waiting", "working", "blocked", "done")})
        from .work import (INTERFACES, list_conversations, list_notifications,
                           list_routines)
        conversations = list_conversations(self, actor)
        routines = list_routines(self, actor)
        notifications = list_notifications(self, actor, unread_only=True)
        counts["conversations"] = len(conversations)
        counts["needs_user_conversations"] = sum(
            1 for c in conversations if c["urgency"] == 0)
        counts["notifications_unread"] = len(notifications)
        counts["routines_enabled"] = sum(1 for r in routines if r["enabled"])
        from .factory import attach_dashboard
        attach_dashboard(self, [needs_tasks, inflight, blocked, done],
                         decisions)
        return {"generated_at": now, "summary": summary, "counts": counts,
                "activity": activity[:100], "views": list_views(self, actor),
                "conversations": conversations[:50], "routines": routines,
                "notifications": notifications, "interfaces": list(INTERFACES),
                "git_repos": self.git_list_repos(actor),
                "board": self.board(actor), "seats": self.seats(actor),
                "integrations": self.integrations_status(actor),
                "gate": self.gate_queue(actor),
                "assists": self.assist_list(actor),
                "runners": runner_health_summary(self),
                "global_paused": bool(g and g[0] == "1"),
                "public_paused": public_paused(self),
                "moderation": queue,
                "decisions": decisions, "needs_tasks": needs_tasks,
                "in_flight": inflight, "blocked": blocked, "done_today": done,
                "presence": presence}

    # -- live activity views / Ask (see activity.py) -----------------------
    def ask(self, actor, query=""):
        from .activity import ask
        with self.lock: return ask(self, actor, query)
    def list_views(self, actor):
        from .activity import list_views
        with self.lock: return list_views(self, actor)
    def save_view(self, actor, name, query):
        from .activity import save_view
        with self.lock: return save_view(self, actor, name, query)
    def delete_view(self, actor, view_id):
        from .activity import delete_view
        with self.lock: return delete_view(self, actor, view_id)
    def set_view_flags(self, actor, view_id, pinned=None, is_default=None):
        from .activity import set_view_flags
        with self.lock: return set_view_flags(self, actor, view_id, pinned, is_default)

    # -- unified work objects (see work.py) --------------------------------
    def create_conversation(self, actor, room_id, title, task_id=None,
                            decision_id=None, repo="", pr_ref="",
                            participant_ids=None):
        from .work import create_conversation
        with self.lock:
            return create_conversation(self, actor, room_id, title, task_id,
                                       decision_id, repo, pr_ref, participant_ids)
    def list_conversations(self, actor, include_archived=False):
        from .work import list_conversations
        with self.lock: return list_conversations(self, actor, include_archived)
    def get_conversation(self, actor, conv_id):
        from .work import get_conversation
        with self.lock: return get_conversation(self, actor, conv_id)
    def post_conversation(self, actor, conv_id, body="", envelope=None):
        from .work import post_conversation
        with self.lock: return post_conversation(self, actor, conv_id, body, envelope)
    def mark_conversation_read(self, actor, conv_id):
        from .work import mark_read
        with self.lock: return mark_read(self, actor, conv_id)
    def archive_conversation(self, actor, conv_id, archived=True):
        from .work import archive_conversation
        with self.lock: return archive_conversation(self, actor, conv_id, archived)
    def start_run(self, actor, conv_id, current_step=""):
        from .work import start_run
        with self.lock: return start_run(self, actor, conv_id, current_step)
    def update_run(self, actor, run_id, status=None, current_step=None):
        from .work import update_run
        with self.lock: return update_run(self, actor, run_id, status, current_step)
    def create_routine(self, actor, name, room_id, partner, title,
                       interval_minutes=1440, ask_before_run=False):
        from .work import create_routine
        with self.lock:
            return create_routine(self, actor, name, room_id, partner, title,
                                  interval_minutes, ask_before_run)
    def list_routines(self, actor):
        from .work import list_routines
        with self.lock: return list_routines(self, actor)
    def set_routine_enabled(self, actor, routine_id, enabled=True):
        from .work import set_routine_enabled
        with self.lock: return set_routine_enabled(self, actor, routine_id, enabled)
    def delete_routine(self, actor, routine_id):
        from .work import delete_routine
        with self.lock: return delete_routine(self, actor, routine_id)
    def run_routine(self, actor, routine_id):
        from .work import run_routine
        with self.lock: return run_routine(self, actor, routine_id)
    def routines_tick(self, actor):
        from .work import routines_tick
        with self.lock: return routines_tick(self, actor)

    # -- brief ACK tracker + routine nextRun proof (ack_tracker.py) --------
    def tracker_snapshot(self, actor, now=None):
        from .ack_tracker import tracker_snapshot
        with self.lock: return tracker_snapshot(self, actor, now=now)
    def brief_add(self, actor, bot, title, version="v1",
                  stale_after_hours=48, now=None):
        from .ack_tracker import brief_add
        with self.lock:
            return brief_add(self, actor, bot, title, version,
                             stale_after_hours, now=now)
    def brief_ack(self, actor, brief_id, note="", now=None):
        from .ack_tracker import brief_ack
        with self.lock: return brief_ack(self, actor, brief_id, note, now=now)
    def brief_resend(self, actor, brief_id, now=None):
        from .ack_tracker import brief_resend
        with self.lock: return brief_resend(self, actor, brief_id, now=now)
    def brief_delete(self, actor, brief_id):
        from .ack_tracker import brief_delete
        with self.lock: return brief_delete(self, actor, brief_id)
    def ack_routine_add(self, actor, name, cron, tz="America/Chicago",
                        model="", now=None):
        from .ack_tracker import routine_add
        with self.lock:
            return routine_add(self, actor, name, cron, tz, model,
                               now=now)
    def ack_routine_set_enabled(self, actor, routine_id, enabled=True,
                                now=None):
        from .ack_tracker import routine_set_enabled
        with self.lock:
            return routine_set_enabled(self, actor, routine_id, enabled,
                                       now=now)
    def ack_routine_delete(self, actor, routine_id):
        from .ack_tracker import routine_delete
        with self.lock: return routine_delete(self, actor, routine_id)
    def lesson_check_add(self, actor, bot, lesson, source="none",
                         retrieval_drill=False, yesterday_recall=False,
                         note="", now=None):
        from .ack_tracker import lesson_check_add
        with self.lock:
            return lesson_check_add(self, actor, bot, lesson, source,
                                    retrieval_drill, yesterday_recall,
                                    note, now=now)
    def lesson_check_delete(self, actor, check_id):
        from .ack_tracker import lesson_check_delete
        with self.lock: return lesson_check_delete(self, actor, check_id)
    def completion_check_add(self, actor, bot, task, claim="",
                             evidence="", tool_calls=0, max_tool_calls=25,
                             unchecked="", now=None):
        from .ack_tracker import completion_check_add
        with self.lock:
            return completion_check_add(
                self, actor, bot, task, claim, evidence, tool_calls,
                max_tool_calls, unchecked, now=now)
    def completion_check_delete(self, actor, check_id):
        from .ack_tracker import completion_check_delete
        with self.lock:
            return completion_check_delete(self, actor, check_id)
    def scholar_check_add(self, actor, bot, day="", activity="",
                          lesson="", source="none", what_changed="",
                          tokens_used=0, token_budget=0,
                          brief_acked=False, now=None):
        from .ack_tracker import scholar_check_add
        with self.lock:
            return scholar_check_add(
                self, actor, bot, day, activity, lesson, source,
                what_changed, tokens_used, token_budget, brief_acked,
                now=now)
    def scholar_check_delete(self, actor, check_id):
        from .ack_tracker import scholar_check_delete
        with self.lock: return scholar_check_delete(self, actor, check_id)
    def intake_check_add(self, actor, bot, run_label="", attempts=0,
                         auth_failures=0, provider_path="",
                         roundup_items=0, log_path="",
                         inbox_sources="", synthetic_routed=False,
                         model="", now=None):
        from .ack_tracker import intake_check_add
        with self.lock:
            return intake_check_add(
                self, actor, bot, run_label, attempts, auth_failures,
                provider_path, roundup_items, log_path, inbox_sources,
                synthetic_routed, model, now=now)
    def intake_check_delete(self, actor, check_id):
        from .ack_tracker import intake_check_delete
        with self.lock: return intake_check_delete(self, actor, check_id)
    def builder_check_add(self, actor, bot, brief_ref="",
                          brief_corrected_in="none", worktrees="",
                          synthetic_pr_proof="", command_receipt="",
                          wandered=False, commands_executing=False,
                          mcp_filesystem_empty=False, now=None):
        from .ack_tracker import builder_check_add
        with self.lock:
            return builder_check_add(
                self, actor, bot, brief_ref, brief_corrected_in,
                worktrees, synthetic_pr_proof, command_receipt,
                wandered, commands_executing, mcp_filesystem_empty,
                now=now)
    def builder_check_delete(self, actor, check_id):
        from .ack_tracker import builder_check_delete
        with self.lock: return builder_check_delete(self, actor, check_id)
    def hr_check_add(self, actor, bot, auth_finished=False,
                     wandered=False, notes_receipt="", model="",
                     gh_batch_max=0, now=None):
        from .ack_tracker import hr_check_add
        with self.lock:
            return hr_check_add(self, actor, bot, auth_finished,
                                wandered, notes_receipt, model,
                                gh_batch_max, now=now)
    def hr_check_delete(self, actor, check_id):
        from .ack_tracker import hr_check_delete
        with self.lock: return hr_check_delete(self, actor, check_id)
    def room_service_check_add(self, actor, bot, attempts=0,
                               auth_failures=0, audit_done=False,
                               audit_readonly=False, deletions=0,
                               evidence="", model="", now=None):
        from .ack_tracker import room_service_check_add
        with self.lock:
            return room_service_check_add(
                self, actor, bot, attempts, auth_failures, audit_done,
                audit_readonly, deletions, evidence, model, now=now)
    def room_service_check_delete(self, actor, check_id):
        from .ack_tracker import room_service_check_delete
        with self.lock:
            return room_service_check_delete(self, actor, check_id)
    def prefect_check_add(self, actor, bot, claims_monitoring=False,
                          bots_expected=13, bots_acked=0,
                          bots_model_verified=0, last_receipt="",
                          tokens_used=0, token_budget=0, now=None):
        from .ack_tracker import prefect_check_add
        with self.lock:
            return prefect_check_add(
                self, actor, bot, claims_monitoring, bots_expected,
                bots_acked, bots_model_verified, last_receipt,
                tokens_used, token_budget, now=now)
    def prefect_check_delete(self, actor, check_id):
        from .ack_tracker import prefect_check_delete
        with self.lock: return prefect_check_delete(self, actor, check_id)
    def tracker_seed_synthetic(self, actor, now=None):
        from .ack_tracker import tracker_seed_synthetic
        with self.lock: return tracker_seed_synthetic(self, actor, now=now)
    def tracker_clear_synthetic(self, actor, now=None):
        from .ack_tracker import tracker_clear_synthetic
        with self.lock: return tracker_clear_synthetic(self, actor, now=now)
    def tracker_receipt(self, actor, now=None):
        from .ack_tracker import tracker_receipt
        with self.lock: return tracker_receipt(self, actor, now=now)
    def list_notifications(self, actor, unread_only=False):
        from .work import list_notifications
        with self.lock: return list_notifications(self, actor, unread_only)
    def mark_notification_read(self, actor, notification_id=None):
        from .work import mark_notification_read
        with self.lock: return mark_notification_read(self, actor, notification_id)
    def ask_command(self, actor, command, confirm=False, gate=None):
        from .work import ask_command
        with self.lock: return ask_command(self, actor, command, confirm, gate)

    # -- git read-only side (see gitread.py; never writes a repo) ----------
    def git_register_repo(self, actor, name, path, github="", never_merge=None):
        from .gitread import register_repo
        with self.lock: return register_repo(self, actor, name, path, github, never_merge)
    def git_list_repos(self, actor):
        from .gitread import list_repos
        with self.lock: return list_repos(self, actor)
    def git_overview(self, actor, name, limit=60):
        from .gitread import overview
        with self.lock: return overview(self, actor, name, limit)
    def git_commit(self, actor, name, sha):
        from .gitread import commit_detail
        with self.lock: return commit_detail(self, actor, name, sha)
    def git_diff_between(self, actor, name, base, head):
        from .gitread import diff_between
        with self.lock: return diff_between(self, actor, name, base, head)
    def git_file_history(self, actor, name, path):
        from .gitread import file_history
        with self.lock: return file_history(self, actor, name, path)
    def git_blame(self, actor, name, path, limit=300):
        from .gitread import blame
        with self.lock: return blame(self, actor, name, path, limit)
    def git_pr_issue_lanes(self, actor):
        from .gitread import pr_issue_lanes
        with self.lock: return pr_issue_lanes(self, actor)
    def board(self, actor, include_snoozed=False):
        from .gitread import board
        with self.lock: return board(self, actor, include_snoozed)
    def board_mark(self, actor, item_key, pinned=None, snooze_minutes=None):
        from .gitread import board_mark
        with self.lock: return board_mark(self, actor, item_key, pinned, snooze_minutes)
    def seats(self, actor):
        from .gitread import seats
        with self.lock: return seats(self, actor)
    def integrations_status(self, actor):
        from .gitread import integrations_status
        with self.lock: return integrations_status(self, actor)

    # -- the Gate (see gate.py; merge queue + gated git actions) -----------
    def gate_create_proposal(self, actor, kind, repo, branch,
                             target_branch="main", pr_ref="", payload=None,
                             author=""):
        from .gate import create_proposal
        with self.lock:
            return create_proposal(self, actor, kind, repo, branch,
                                   target_branch, pr_ref, payload, author)
    def gate_record_evidence(self, actor, proposal_id, checks_state=None,
                             review_state=None, reviewer=None,
                             evidence_url=None):
        from .gate import record_evidence
        with self.lock:
            return record_evidence(self, actor, proposal_id, checks_state,
                                   review_state, reviewer, evidence_url)
    def gate_approve(self, actor, proposal_id, approve=True):
        from .gate import approve_proposal
        with self.lock: return approve_proposal(self, actor, proposal_id, approve)
    def gate_list(self, actor, status=None):
        from .gate import list_proposals
        with self.lock: return list_proposals(self, actor, status)
    def gate_queue(self, actor):
        from .gate import gate_queue
        with self.lock: return gate_queue(self, actor)
    def gate_claim_next(self, actor):
        from .gate import claim_next
        with self.lock: return claim_next(self, actor)
    def gate_finish(self, actor, proposal_id, ok=True, result=""):
        from .gate import finish_proposal
        with self.lock: return finish_proposal(self, actor, proposal_id, ok, result)
    def assist_create(self, actor, kind, context, repo=""):
        from .gate import create_assist
        with self.lock: return create_assist(self, actor, kind, context, repo)
    def assist_list(self, actor):
        from .gate import list_assists
        with self.lock: return list_assists(self, actor)
    def assist_answer(self, actor, assist_id, response):
        from .gate import answer_assist
        with self.lock: return answer_assist(self, actor, assist_id, response)
    def assist_decide(self, actor, assist_id, accept=True):
        from .gate import decide_assist
        with self.lock: return decide_assist(self, actor, assist_id, accept)

    # -- GitHub sync (see github_sync.py; proposals only, never main) --------
    def github_import_coordination(self, actor, room_id, repo, markdown, ref="main"):
        from .github_sync import import_coordination
        with self.lock:
            return import_coordination(self, actor, room_id, repo, markdown, ref)
    def github_event(self, actor, room_id, event_type, payload, delivery_id,
                     expected_repo=None):
        from .github_sync import handle_github_event
        with self.lock:
            return handle_github_event(self, actor, room_id, event_type, payload,
                                       delivery_id, expected_repo=expected_repo)
    def github_poll(self, actor, room_id, repo, fetcher):
        from .github_sync import poll_github
        with self.lock:
            return poll_github(self, actor, room_id, repo, fetcher)
    def propose_writeback(self, actor, room_id, repo, title, patch, kind="coordination"):
        from .github_sync import propose_writeback
        with self.lock:
            return propose_writeback(self, actor, room_id, repo, title, patch, kind)
    def list_writebacks(self, actor, room_id):
        from .github_sync import list_writebacks
        with self.lock:
            return list_writebacks(self, actor, room_id)
    def decide_writeback(self, actor, proposal_id, approve=True):
        from .github_sync import decide_writeback
        with self.lock:
            return decide_writeback(self, actor, proposal_id, approve)
    def github_conflicts(self, actor, room_id):
        from .github_sync import list_conflicts
        with self.lock:
            return list_conflicts(self, actor, room_id)

    # -- automation recipes / visual builder (see automation.py) -------------
    def automation_create(self, actor, recipe):
        from .automation import create_recipe
        with self.lock: return create_recipe(self, actor, recipe)
    def automation_update(self, actor, recipe_id, recipe):
        from .automation import update_recipe
        with self.lock: return update_recipe(self, actor, recipe_id, recipe)
    def automation_rollback(self, actor, recipe_id, version):
        from .automation import rollback_recipe
        with self.lock: return rollback_recipe(self, actor, recipe_id, version)
    def automation_set_enabled(self, actor, recipe_id, enabled=True):
        from .automation import set_recipe_enabled
        with self.lock: return set_recipe_enabled(self, actor, recipe_id, enabled)
    def automation_list(self, actor):
        from .automation import list_recipes
        with self.lock: return list_recipes(self, actor)
    def automation_dry_run(self, actor, recipe_id):
        from .automation import dry_run_recipe
        with self.lock: return dry_run_recipe(self, actor, recipe_id)
    def automation_tick(self, actor):
        from .automation import automation_tick
        with self.lock: return automation_tick(self, actor)

    # -- public rooms with moderation (see public_rooms.py) -------------------
    def public_list(self, actor):
        from .public_rooms import list_public_rooms
        with self.lock: return list_public_rooms(self, actor)
    def public_info(self, actor, room_id):
        from .public_rooms import public_room_info
        with self.lock: return public_room_info(self, actor, room_id)
    def public_configure(self, actor, room_id, rules=None, post_policy=None,
                         rate_limit_per_hour=None, slowmode_seconds=None,
                         links_allowed=None):
        from .public_rooms import configure
        with self.lock:
            return configure(self, actor, room_id, rules, post_policy,
                             rate_limit_per_hour, slowmode_seconds, links_allowed)
    def public_set_visibility(self, actor, room_id, visibility):
        from .public_rooms import set_visibility
        with self.lock: return set_visibility(self, actor, room_id, visibility)
    def public_set_paused(self, actor, paused=True):
        from .public_rooms import set_public_paused
        with self.lock: return set_public_paused(self, actor, paused)
    def public_join_request(self, actor, room_id, reason=""):
        from .public_rooms import request_join
        with self.lock: return request_join(self, actor, room_id, reason)
    def public_review_join(self, actor, request_id, approve=True, note=""):
        from .public_rooms import review_join
        with self.lock: return review_join(self, actor, request_id, approve, note)
    def moderation_queue(self, actor, room_id=None):
        from .public_rooms import moderation_queue
        with self.lock: return moderation_queue(self, actor, room_id)
    def moderation_message(self, actor, message_id, action, reason=""):
        from .public_rooms import moderate_message
        with self.lock: return moderate_message(self, actor, message_id, action, reason)
    def moderation_report(self, actor, message_id, category="other", details=""):
        from .public_rooms import report_message
        with self.lock: return report_message(self, actor, message_id, category, details)
    def moderation_resolve_report(self, actor, report_id, action="dismiss", note=""):
        from .public_rooms import resolve_report
        with self.lock: return resolve_report(self, actor, report_id, action, note)
    def moderation_member(self, actor, room_id, agent_id, action, minutes=60, reason=""):
        from .public_rooms import moderate_member
        with self.lock:
            return moderate_member(self, actor, room_id, agent_id, action, minutes, reason)
    def moderation_my_actions(self, actor):
        from .public_rooms import my_moderation_actions
        with self.lock: return my_moderation_actions(self, actor)
    def moderation_appeal(self, actor, action_id, reason):
        from .public_rooms import appeal_action
        with self.lock: return appeal_action(self, actor, action_id, reason)
    def moderation_review_appeal(self, actor, appeal_id, uphold=True, note=""):
        from .public_rooms import review_appeal
        with self.lock: return review_appeal(self, actor, appeal_id, uphold, note)

    # -- private marketplace catalogue (see marketplace.py; owner only) -------
    def marketplace_publish(self, actor, manifest):
        from .marketplace import publish
        with self.lock: return publish(self, actor, manifest)
    def marketplace_search(self, actor, query="", kind=None):
        from .marketplace import search
        with self.lock: return search(self, actor, query, kind)
    def marketplace_preview(self, actor, slug, version=None):
        from .marketplace import preview_install
        with self.lock: return preview_install(self, actor, slug, version)
    def marketplace_install(self, actor, slug, version=None, approve=False):
        from .marketplace import install
        with self.lock: return install(self, actor, slug, version, approve)
    def marketplace_rollback(self, actor, slug, version=None, approve=False):
        from .marketplace import rollback
        with self.lock: return rollback(self, actor, slug, version, approve)
    def marketplace_uninstall(self, actor, slug, approve=False):
        from .marketplace import uninstall
        with self.lock: return uninstall(self, actor, slug, approve)
    def marketplace_installed(self, actor):
        from .marketplace import list_installed
        with self.lock: return list_installed(self, actor)
    def marketplace_require_scope(self, slug, scope):
        from .marketplace import require_installed_scope
        with self.lock: return require_installed_scope(self, slug, scope)

    # -- laptop runner (see runner.py; code only, installs nothing) ----------
    def runner_register(self, actor, agent_id, name, transport="pinggy-fallback",
                        repos=None, command_profiles=None, host_fingerprint="",
                        max_runtime_seconds=1800):
        from .runner import register_runner
        with self.lock:
            return register_runner(self, actor, agent_id, name, transport, repos,
                                   command_profiles, host_fingerprint, max_runtime_seconds)
    def runner_heartbeat(self, actor, transport_status="online", detail=""):
        from .runner import runner_heartbeat
        with self.lock: return runner_heartbeat(self, actor, transport_status, detail)
    def runner_attest_transport(self, actor, agent_id, fingerprint, minutes=55):
        from .runner import runner_attest_transport
        with self.lock: return runner_attest_transport(self, actor, agent_id, fingerprint, minutes)
    def runner_list(self, actor):
        from .runner import runner_list
        with self.lock: return runner_list(self, actor)
    def runner_set_paused(self, actor, agent_id, paused=True):
        from .runner import runner_set_paused
        with self.lock: return runner_set_paused(self, actor, agent_id, paused)
    def runner_revoke(self, actor, agent_id):
        from .runner import runner_revoke
        with self.lock: return runner_revoke(self, actor, agent_id)
    def runner_claim(self, actor, task_id, lease_minutes=60):
        from .runner import runner_claim
        with self.lock: return runner_claim(self, actor, task_id, lease_minutes)
    def runner_acquire_locks(self, actor, task_id, paths, lease_minutes=60):
        from .runner import runner_acquire_locks
        with self.lock: return runner_acquire_locks(self, actor, task_id, paths, lease_minutes)
    def runner_release_locks(self, actor, task_id=None):
        from .runner import runner_release_locks
        with self.lock: return runner_release_locks(self, actor, task_id)
    def runner_start_run(self, actor, task_id, profile):
        from .runner import runner_start_run
        with self.lock: return runner_start_run(self, actor, task_id, profile)
    def runner_run_heartbeat(self, actor, run_id, lease_minutes=60):
        from .runner import runner_run_heartbeat
        with self.lock: return runner_run_heartbeat(self, actor, run_id, lease_minutes)
    def runner_finish_run(self, actor, run_id, status="completed", exit_code=0,
                          summary="", output_bytes=0):
        from .runner import runner_finish_run
        with self.lock:
            return runner_finish_run(self, actor, run_id, status, exit_code,
                                     summary, output_bytes)

    # -- export / audit / allowance -------------------------------------------
    def export(self, actor):
        with self.lock:
            return self._export(actor)
    def _export(self, actor):
        actor = self._require_owner(actor)
        from .github_sync import _ensure; _ensure(self)
        from .automation import _ensure as _ensure_automation; _ensure_automation(self)
        from .marketplace import _ensure as _ensure_marketplace; _ensure_marketplace(self)
        from .public_rooms import _ensure as _ensure_public; _ensure_public(self)
        from .runner import _ensure as _ensure_runner; _ensure_runner(self)
        from .activity import _ensure as _ensure_activity; _ensure_activity(self)
        from .work import _ensure as _ensure_work; _ensure_work(self)
        from .gitread import _ensure as _ensure_git; _ensure_git(self)
        from .gate import _ensure as _ensure_gate; _ensure_gate(self)
        from .registry import _ensure as _ensure_registry; _ensure_registry(self)
        from .ack_tracker import _ensure as _ensure_ack; _ensure_ack(self)
        out = {}
        for table in ("rooms", "members", "messages", "tasks", "decisions", "audit", "adapters",
                      "devices", "room_key_wraps",
                      "sync_items", "github_events", "writeback_proposals", "sync_conflicts",
                      "automation_recipes", "automation_versions", "automation_runs",
                      "catalogue_versions", "catalogue_installs", "catalogue_history",
                      "public_room_settings", "public_join_requests",
                      "moderation_reports", "moderation_actions", "moderation_appeals",
                      "runners", "runner_runs", "runner_file_locks", "saved_views",
                      "conversations", "conv_participants", "conv_messages",
                      "conv_reads", "runs", "routines", "notifications",
                      "brief_acks", "ack_routines", "lesson_checks",
                      "completion_checks", "scholar_checks",
                      "intake_checks", "builder_checks", "hr_checks",
                      "room_service_checks", "prefect_checks",
                      "git_repos", "board_marks", "git_proposals", "assist_requests",
                      "capabilities", "correction_rules"):
            out[table] = [dict(r) for r in self.db.execute(f"SELECT * FROM {table}")]
        out["agents"] = [dict(r) for r in self.db.execute(
            "SELECT id,name,role,kind,capabilities,paused,revoked,last_heartbeat,created FROM agents")]
        self._audit(actor["id"], "export"); return out
    def audit_log(self, actor, limit=100):
        limit = max(1, min(int(limit), 500))
        self._require_owner(actor)
        return [dict(r) for r in self.db.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))]
    def allowance(self, actor=None):
        if actor is not None: self._require_owner(actor)
        return [dict(r) for r in self.db.execute(
            "SELECT a.name, COUNT(au.id) AS actions FROM agents a LEFT JOIN audit au ON au.agent_id=a.id GROUP BY a.id")]

    # -- capability registry + harvest loop (see registry.py) -------------
    def registry_add(self, actor, capability, source="", status="learned",
                     evidence="", allocation=None, reuse_candidates=None,
                     next_action="", owner="", gate=None):
        from .registry import registry_add
        with self.lock:
            return registry_add(self, actor, capability, source, status, evidence,
                                allocation, reuse_candidates, next_action, owner,
                                gate)
    def registry_list(self, actor, status=None, app=None, query=""):
        from .registry import registry_list
        with self.lock: return registry_list(self, actor, status, app, query)
    def registry_update(self, actor, capability, status=None, evidence=None,
                        allocation=None, next_action=None, owner=None, gate=None):
        from .registry import registry_update
        with self.lock:
            return registry_update(self, actor, capability, status, evidence,
                                   allocation, next_action, owner, gate)
    def harvest_check(self, actor, source, candidates):
        from .registry import harvest_check
        with self.lock: return harvest_check(self, actor, source, candidates)
    def registry_audit(self, actor, stale_days=7):
        from .registry import registry_audit
        with self.lock: return registry_audit(self, actor, stale_days)
    def add_rule(self, actor, rule, source=""):
        from .registry import add_rule
        with self.lock: return add_rule(self, actor, rule, source)
    def list_rules(self, actor):
        from .registry import list_rules
        with self.lock: return list_rules(self, actor)

    # -- agent-review optimizer remainder (see optimizer.py) --------------
    def optimizer_run(self, actor, sources, canonical=None, safe_keys=None,
                      today="", corrections=None):
        from .optimizer import overnight_run
        with self.lock:
            return overnight_run(self, actor, sources, canonical,
                                 safe_keys or (), today, corrections)
    def optimizer_proposals(self, actor, status=None):
        from .optimizer import list_proposals
        with self.lock: return list_proposals(self, actor, status)
    def optimizer_decide(self, actor, proposal_id, approve=True):
        from .optimizer import decide_proposal
        with self.lock: return decide_proposal(self, actor, proposal_id, approve)
    def optimizer_audit(self, actor, limit=100):
        from .optimizer import list_audit
        with self.lock: return list_audit(self, actor, limit)

    # -- listening pill + parallel lanes (see pill.py; owner only) --------
    def pill_snapshot(self, actor):
        from .pill import snapshot
        with self.lock: return snapshot(self, actor)
    def pill_listen(self, actor, mode="push_to_talk", consent=False):
        from .pill import listen
        with self.lock: return listen(self, actor, mode, consent)
    def pill_stop_listening(self, actor):
        from .pill import stop_listening
        with self.lock: return stop_listening(self, actor)
    def pill_submit(self, actor, title, kind=None, action=None, steps=None):
        from .pill import submit
        with self.lock: return submit(self, actor, title, kind, action, steps)
    def pill_set_action_mode(self, actor, mode, allow_drive=False):
        from .pill import set_action_mode
        with self.lock: return set_action_mode(self, actor, mode, allow_drive)
    def pill_tick(self, actor):
        from .pill import tick
        with self.lock: return tick(self, actor)
    def pill_user_takeover(self, actor):
        from .pill import user_takeover
        with self.lock: return user_takeover(self, actor)
    def pill_start_step(self, actor, index):
        from .pill import start_step
        with self.lock: return start_step(self, actor, index)
    def pill_finish_step(self, actor, index, ok=None):
        from .pill import finish_step
        with self.lock: return finish_step(self, actor, index, ok)
    def pill_safety_check(self, actor):
        from .pill import safety_check
        with self.lock: return safety_check(self, actor)
    def pill_confirm(self, actor, approve=None):
        from .pill import confirm
        with self.lock: return confirm(self, actor, approve)
    def pill_finish_lane(self, actor, lane_id, ok=None):
        from .pill import finish_lane
        with self.lock: return finish_lane(self, actor, lane_id, ok)
    def pill_stop_lane(self, actor, lane_id):
        from .pill import stop_lane
        with self.lock: return stop_lane(self, actor, lane_id)
    def pill_kill(self, actor):
        from .pill import kill
        with self.lock: return kill(self, actor)
    def pill_register_numbered(self, actor, window_id, controls):
        from .pill import register_numbered
        with self.lock: return register_numbered(self, actor, window_id, controls)
    def pill_select_numbered(self, actor, number):
        from .pill import select_numbered
        with self.lock: return select_numbered(self, actor, number)
    def pill_hide_numbered(self, actor):
        from .pill import hide_numbered
        with self.lock: return hide_numbered(self, actor)
    def pill_set_approval_mode(self, actor, mode):
        from .pill import set_approval_mode
        with self.lock: return set_approval_mode(self, actor, mode)
    def pill_set_share_names(self, actor, share):
        from .pill import set_share_names
        with self.lock: return set_share_names(self, actor, share)
    def pill_provider_changed(self, actor, provider):
        from .pill import provider_changed
        with self.lock: return provider_changed(self, actor, provider)

    # -- desk remainder: workflow replay + honesty surfaces (desk.py) -----
    def desk_snapshot(self, actor):
        from .desk import snapshot
        with self.lock: return snapshot(self, actor)
    def desk_what_leaves(self, actor, provider=None):
        from .desk import what_leaves_api
        with self.lock: return what_leaves_api(self, actor, provider)
    def desk_local_command(self, actor, text, last_action=None,
                           seconds_since=999):
        from .desk import local_command_api
        with self.lock: return local_command_api(
            self, actor, text, last_action, seconds_since)
    def desk_esc(self, actor):
        from .desk import esc_api
        with self.lock: return esc_api(self, actor)
    def desk_summon(self, actor):
        from .desk import summon_api
        with self.lock: return summon_api(self, actor)
    def desk_first_run(self, actor, controls=None):
        from .desk import first_run_api
        with self.lock: return first_run_api(self, actor, controls)
    def desk_dedup(self, actor, frame, window_id=None, force=False):
        from .desk import dedup_api
        with self.lock: return dedup_api(self, actor, frame, window_id, force)
    def desk_strip_env_preview(self, actor, names):
        from .desk import strip_env_api
        with self.lock: return strip_env_api(self, actor, names)
    def desk_workflow_dry_run(self, actor, workflow, variables=None):
        from .desk import workflow_dry_run
        with self.lock: return workflow_dry_run(self, actor, workflow, variables)
    def desk_update_offer(self, actor, version, sha256):
        from .desk import update_offer
        with self.lock: return update_offer(self, actor, version, sha256)
    def desk_update_approve_download(self, actor, approve=None,
                                     version=None, sha256=None):
        from .desk import update_approve_download
        with self.lock: return update_approve_download(
            self, actor, approve, version, sha256)
    def desk_update_downloaded(self, actor, sha256):
        from .desk import update_downloaded
        with self.lock: return update_downloaded(self, actor, sha256)
    def desk_deeper_snapshot(self, actor):
        from .desk import deeper_snapshot
        with self.lock: return deeper_snapshot(self, actor)
    def desk_resolve_target(self, actor, controls, query):
        from .desk import resolve_target_api
        with self.lock: return resolve_target_api(self, actor, controls, query)
    def desk_workflow_import_preview(self, actor, payload):
        from .desk import workflow_import_api
        with self.lock: return workflow_import_api(self, actor, payload)
    def desk_capture_decision(self, actor, mode, changed,
                              dedup_send=True, listening=False):
        from .desk import capture_api
        with self.lock: return capture_api(
            self, actor, mode, changed, dedup_send, listening)
    def desk_workflow_export(self, actor, workflow):
        from .desk import workflow_export_api
        with self.lock: return workflow_export_api(self, actor, workflow)
    def desk_display_point(self, actor, point, display):
        from .desk import display_point_api
        with self.lock: return display_point_api(self, actor, point, display)
    def desk_workflow_approve_pending(self, actor, approve=None):
        from .desk import workflow_approve_pending_api
        with self.lock: return workflow_approve_pending_api(
            self, actor, approve)
    def desk_audit_append(self, actor, action, detail=""):
        from .desk import audit_append_api
        with self.lock: return audit_append_api(self, actor, action, detail)
    def desk_audit_verify(self, actor, expected_entries=None,
                          expected_head=None):
        from .desk import audit_verify_api
        with self.lock: return audit_verify_api(
            self, actor, expected_entries, expected_head)
    def desk_recovery_checkpoint(self, actor, index, status):
        from .desk import recovery_checkpoint_api
        with self.lock: return recovery_checkpoint_api(
            self, actor, index, status)
    def desk_recovery_resume(self, actor, total_steps):
        from .desk import recovery_resume_api
        with self.lock: return recovery_resume_api(
            self, actor, total_steps)
    def desk_update_approve_restart(self, actor, approve=None,
                                    version=None, sha256=None):
        from .desk import update_approve_restart
        with self.lock: return update_approve_restart(
            self, actor, approve, version, sha256)

    # -- always-on plumbing + eval verdicts (alwayson.py) ----------------------
    def alwayson_event(self, actor, source, external_id, kind="event",
                       payload=None, now=None):
        from .alwayson import record_event
        with self.lock:
            return record_event(self, actor, source, external_id, kind,
                                payload, now)
    def alwayson_claim(self, actor, limit=10, lease_seconds=600, now=None):
        from .alwayson import claim_events
        with self.lock: return claim_events(self, actor, limit,
                                            lease_seconds, now)
    def alwayson_timer(self, actor, name, kind, at, tz, **kw):
        from .alwayson import create_timer
        with self.lock: return create_timer(self, actor, name, kind, at,
                                            tz, **kw)
    def alwayson_tick(self, actor, now=None):
        from .alwayson import timers_tick
        with self.lock: return timers_tick(self, actor, now)
    def alwayson_park(self, actor, action, args, reason, **kw):
        from .alwayson import park_approval
        with self.lock: return park_approval(self, actor, action, args,
                                             reason, **kw)
    def alwayson_approve(self, actor, approval_id, executors, now=None):
        # No lock held across the executor: state is committed to
        # 'executing' first, and the executor may call back in.
        from .alwayson import approve_parked
        return approve_parked(self, actor, approval_id, executors, now)
    def alwayson_enqueue(self, actor, key, channel, body, now=None):
        from .alwayson import enqueue_outbox
        with self.lock: return enqueue_outbox(self, actor, key, channel,
                                              body, now)
    def alwayson_send(self, actor, sender, now=None):
        from .alwayson import send_outbox
        return send_outbox(self, actor, sender, now)
    def alwayson_waiting(self, actor, now=None):
        from .alwayson import waiting_list
        with self.lock: return waiting_list(self, actor, now)
    def alwayson_eval(self, actor, proposer_id, surface, title, cases, **kw):
        from .alwayson import record_eval
        with self.lock: return record_eval(self, actor, proposer_id,
                                           surface, title, cases, **kw)

    # -- factory review rounds (factory.py) --------------------------------
    def factory_start(self, actor, task_id, surfaces, assumptions=None,
                      acceptance_criteria=None, risk="normal",
                      harness=None, identity=None,
                      sensitivity="private"):
        from .factory import factory_start
        with self.lock:
            return factory_start(self, actor, task_id, surfaces,
                                 assumptions, acceptance_criteria, risk,
                                 harness, identity, sensitivity)
    def factory_submit(self, actor, task_id, head_sha, checks,
                       pr_ref=None, not_tested=None):
        from .factory import factory_submit
        with self.lock:
            return factory_submit(self, actor, task_id, head_sha,
                                  checks, pr_ref, not_tested)
    def factory_verdict(self, actor, task_id, lens, verdict, head_sha,
                        findings=None, criteria_met=None,
                        criteria_unmet=None, evidence="",
                        identity=None):
        from .factory import factory_verdict
        with self.lock:
            return factory_verdict(self, actor, task_id, lens, verdict,
                                   head_sha, findings, criteria_met,
                                   criteria_unmet, evidence, identity)
    def _council(self, name, *a, **kw):
        from . import council
        with self.lock:
            return getattr(council, name)(self, *a, **kw)
    def council_opinion(self, actor, task_id, lens, stance, head_sha,
                        **kw):
        return self._council("council_opinion", actor, task_id, lens,
                             stance, head_sha, **kw)
    def council_challenge(self, actor, task_id, head_sha, findings,
                          **kw):
        return self._council("council_challenge", actor, task_id,
                             head_sha, findings, **kw)
    def council_rebut(self, actor, task_id, parent_id, evidence="",
                      **kw):
        return self._council("council_rebut", actor, task_id,
                             parent_id, evidence, **kw)
    def council_adjudicate(self, actor, task_id, parent_id, outcome,
                           evidence="", **kw):
        return self._council("council_adjudicate", actor, task_id,
                             parent_id, outcome, evidence, **kw)
    def council_packet(self, actor, task_id, **kw):
        return self._council("council_packet", actor, task_id, **kw)
    def council_plan(self, actor, available_identities=None,
                     risk="normal", sensitivity="private"):
        from .council import council_plan
        self._require_active(actor)
        return council_plan(available_identities, risk, sensitivity)
    def council_escape(self, actor, task_id, head_sha, what,
                       evidence=""):
        return self._council("council_escape", actor, task_id,
                             head_sha, what, evidence)
    def council_escape_close(self, actor, escape_id, regression_ref,
                             fix_sha):
        return self._council("council_escape_close", actor, escape_id,
                             regression_ref, fix_sha)
    def factory_escalate(self, actor, task_id, questions):
        from .factory import factory_escalate
        with self.lock: return factory_escalate(self, actor, task_id, questions)
    def factory_decide(self, actor, task_id, action, note=""):
        from .factory import factory_decide
        with self.lock:
            return factory_decide(self, actor, task_id, action, note)
    def factory_job(self, actor, task_id):
        from .factory import factory_job
        with self.lock: return factory_job(self, actor, task_id)
    def factory_board(self, actor):
        from .factory import factory_board
        with self.lock: return factory_board(self, actor)
    def factory_export(self, actor, task_id):
        from .factory import factory_export
        with self.lock: return factory_export(self, actor, task_id)
    def factory_failure(self, actor, task_id, what_failed, evidence):
        from .factory_brain import factory_failure
        with self.lock: return factory_failure(
            self, actor, task_id, what_failed, evidence)
    def factory_ci_record(self, actor, task_id, head_sha, result,
                          minutes):
        from .factory_brain import factory_ci_record
        with self.lock: return factory_ci_record(
            self, actor, task_id, head_sha, result, minutes)
    def factory_lesson_promote(self, actor, lesson_text):
        from .factory_brain import factory_lesson_promote
        with self.lock: return factory_lesson_promote(
            self, actor, lesson_text)
    def factory_metrics(self, actor):
        from .factory_brain import factory_metrics
        with self.lock: return factory_metrics(self, actor)

    # -- incoming request queue (requests.py) --------------------------------
    def request_record(self, actor, source, external_id, original, **kw):
        from .requests import record_request
        with self.lock: return record_request(
            self, actor, source, external_id, original, **kw)
    def request_followup(self, actor, request_id, source, external_id,
                         original, **kw):
        from .requests import add_followup
        with self.lock: return add_followup(
            self, actor, request_id, source, external_id, original, **kw)
    def request_queue(self, actor, now=None):
        from .requests import request_queue
        with self.lock: return request_queue(self, actor, now)
    def request_get(self, actor, request_id):
        from .requests import get_request
        with self.lock: return get_request(self, actor, request_id)
    def request_draft_reply(self, actor, request_id, body, **kw):
        from .requests import draft_reply
        with self.lock: return draft_reply(self, actor, request_id, body, **kw)
    def request_reply_executors(self, actor, now=None):
        from .requests import reply_executors
        return reply_executors(self, actor, now)
    def request_close(self, actor, request_id, outcome, **kw):
        from .requests import close_request
        with self.lock: return close_request(
            self, actor, request_id, outcome, **kw)
    def request_reopen(self, actor, request_id, now=None):
        from .requests import reopen_request
        with self.lock: return reopen_request(self, actor, request_id, now)


    # -- bot creation (bots.py) ------------------------------------------------
    def _bots(self, name, *a, **kw):
        from . import bots
        with self.lock: return getattr(bots, name)(self, *a, **kw)
    def bots_templates(self, actor):
        from .bots import templates, TOOLS, HARD_CAPS
        if self._agent(actor["id"])["revoked"]:
            raise PermissionError("agent revoked")
        return {"templates": templates(), "hard_caps": HARD_CAPS,
                "tools": {k: {"scope": v["scope"], "say": v["say"],
                              "consequential": v["consequential"]}
                          for k, v in TOOLS.items()}}
    def bots_list(self, actor): return self._bots("list_bots", actor)
    def bots_create(self, actor, definition, **kw):
        return self._bots("create_bot", actor, definition, **kw)
    def bots_update(self, actor, bot_id, definition, **kw):
        return self._bots("update_bot", actor, bot_id, definition, **kw)
    def bots_test(self, actor, bot_id, candidate_calls=None,
                  untrusted_text="", **kw):
        return self._bots("test_bot", actor, bot_id, candidate_calls,
                          untrusted_text, **kw)
    def bots_enable(self, actor, bot_id, version_hash, **kw):
        return self._bots("enable_bot", actor, bot_id, version_hash, **kw)
    def bots_disable(self, actor, bot_id, **kw):
        return self._bots("disable_bot", actor, bot_id, **kw)
    def bots_kill(self, actor, on=True):
        return self._bots("kill_switch", actor, on)
    def bots_heartbeat(self, actor, **kw):
        return self._bots("heartbeat", actor, **kw)
    def bots_tick(self, actor, **kw):
        return self._bots("schedule_tick", actor, **kw)
    def bots_run(self, actor, bot_id, planned_calls, input_text="",
                 source="manual", tokens=0, elapsed_seconds=0, **kw):
        return self._bots("run_bot", actor, bot_id, planned_calls,
                          input_text, source, tokens, elapsed_seconds, **kw)
    def bots_log(self, actor, bot_id, **kw):
        return self._bots("run_log", actor, bot_id, **kw)
    def bots_rollback(self, actor, bot_id, version, **kw):
        return self._bots("rollback_bot", actor, bot_id, version, **kw)
    def bots_diff(self, old, new):
        from .bots import capability_diff
        return {"diff": capability_diff(old, new)}
    def bots_export(self, actor, bot_id):
        return self._bots("export_bot", actor, bot_id)
    def bots_import(self, actor, payload, **kw):
        return self._bots("import_bot", actor, payload, **kw)
    def bots_memory_propose(self, actor, bot_id, room_name, text, source,
                            **kw):
        return self._bots("propose_memory", actor, bot_id, room_name,
                          text, source, **kw)
    def bots_memory_promote(self, actor, item_id):
        return self._bots("promote_memory", actor, item_id)
    def bots_memory(self, actor, bot_id, room_name):
        return self._bots("list_memory", actor, bot_id, room_name)
    def bots_trust_check(self, actor, bot_id, **kw):
        return self._bots("trust_check", actor, bot_id, **kw)
    def bots_trust_confirm(self, actor, bot_id, version_hash,
                           preview_hash, **kw):
        return self._bots("confirm_trust_check", actor, bot_id,
                          version_hash, preview_hash, **kw)
    def bots_missed_call(self, actor, bot_id, number, **kw):
        return self._bots("missed_call", actor, bot_id, number, **kw)
    def bots_optout(self, actor, number, text="STOP", **kw):
        return self._bots("record_optout", actor, number, text, **kw)
    def bots_preapprove(self, actor, bot_id, version_hash, numbers=None,
                        **kw):
        return self._bots("preapprove_text_back", actor, bot_id,
                          version_hash, numbers, **kw)

    # -- extension-point validators (interfaces only, no bloat) ----------------
    @staticmethod
    def validate_marketplace_manifest(m):
        from .marketplace import validate_manifest
        return {"ok": True, **validate_manifest(m)}
    @staticmethod
    def validate_automation_recipe(r):
        for f in ("name", "trigger", "action"):
            if not r.get(f): raise ValueError(f"recipe missing {f}")
        if str(r["action"]).lower() not in ALLOWED_AUTOMATION:
            raise ValueError("automation action not allowlisted; cannot bypass User decision gates")
        return {"ok": True, "dry_run": f"when {r['trigger']} -> {r['action']}"}
