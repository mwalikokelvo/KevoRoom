"""Kevo Room thin core. Stdlib only, SQLite storage, free/self-hosted.

Extension points (schema/interfaces only in MVP): E2EE message envelopes,
public-room visibility levels, marketplace manifest validation, automation
recipe validation. No secrets or personal memory are bundled; every install
starts empty.
"""
import hashlib, json, re, secrets, sqlite3, threading, time, uuid

VISIBILITIES = {"private", "invite-only", "public-read", "public-join"}
TASK_STATUSES = {"Proposed","Queued","Claimed","In flight","Blocked","Needs Kelvin",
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
"""

class Room:
    def __init__(self, db_path="kevoroom.db"):
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row; self.lock = threading.RLock()
        self.db.executescript(SCHEMA); self.db.commit()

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
    def _require_member(self, agent, room, write=False):
        if self._is_member(room["id"], agent["id"]): return
        if room["visibility"] == "public-read" and not write: return
        if room["visibility"] == "public-join" and write:
            self.db.execute("INSERT OR IGNORE INTO members VALUES(?,?)", (room["id"], agent["id"]))
            self.db.commit(); return
        raise PermissionError("not a room member")

    # -- identity / presence ---------------------------------------------
    def register_agent(self, name, role="agent", capabilities=None):
        _scan(name, role, json.dumps(capabilities or []))
        tok = secrets.token_urlsafe(32); aid = _id()
        self.db.execute("INSERT INTO agents VALUES(?,?,?,?,?,0,0,0,?)",
                        (aid, name, role, json.dumps(capabilities or []), _hash(tok), _now()))
        self.db.commit(); self._audit(aid, "register", name)
        return {"agent_id": aid, "name": name, "role": role, "token": tok}
    def auth(self, token):
        r = self.db.execute("SELECT * FROM agents WHERE token_hash=?", (_hash(token or ""),)).fetchone()
        if not r or r["revoked"]: raise PermissionError("bad or revoked token")
        return dict(r)
    def heartbeat(self, agent):
        self.db.execute("UPDATE agents SET last_heartbeat=? WHERE id=?", (_now(), agent["id"]))
        self.db.commit(); return {"ok": True, "at": _now()}
    def presence(self, actor=None):
        out = []
        for r in self.db.execute("SELECT id,name,role,paused,revoked,last_heartbeat FROM agents"):
            d = dict(r); d["online"] = _now() - d["last_heartbeat"] < 300
            t = self.db.execute("SELECT t.title,t.room_id FROM tasks t WHERE t.owner_id=? AND t.status IN ('Claimed','In flight')",
                                (d["id"],)).fetchone()
            visible = t and actor and (actor["role"] == "owner" or actor["id"] == d["id"] or self._is_member(t[1], actor["id"]))
            d["current_claim"] = t[0] if visible else None; out.append(d)
        return out
    def revoke_agent(self, actor, agent_id):
        if actor["role"] != "owner": raise PermissionError("owner only")
        if agent_id == actor["id"]: raise PermissionError("owner cannot revoke themselves")
        self._agent(agent_id)
        self.db.execute("UPDATE agents SET revoked=1 WHERE id=?", (agent_id,)); self.db.commit()
        self._audit(actor["id"], "revoke", agent_id); return {"ok": True}

    # -- emergency stop ----------------------------------------------------
    def set_pause(self, actor, scope, target_id=None, paused=True):
        if actor["role"] != "owner": raise PermissionError("owner only")
        v = 1 if paused else 0
        if scope == "global":
            self.db.execute("INSERT OR REPLACE INTO settings VALUES('global_paused',?)", (str(v),))
        elif scope == "agent":
            self.db.execute("UPDATE agents SET paused=? WHERE id=?", (v, target_id))
        elif scope == "room":
            self.db.execute("UPDATE rooms SET paused=? WHERE id=?", (v, self._room(target_id)["id"]))
        else: raise ValueError("scope must be global|agent|room")
        self.db.commit(); self._audit(actor["id"], "pause" if paused else "unpause", f"{scope}:{target_id}")
        return {"ok": True, "scope": scope, "paused": paused}

    # -- rooms / messages --------------------------------------------------
    def create_room(self, actor, name, visibility="private", e2ee=False):
        self._require_active(actor); _scan(name)
        if visibility not in VISIBILITIES: raise ValueError("bad visibility")
        rid = _id()
        self.db.execute("INSERT INTO rooms VALUES(?,?,?,?,0,?,?)",
                        (rid, name, visibility, 1 if e2ee else 0, actor["id"], _now()))
        self.db.execute("INSERT INTO members VALUES(?,?)", (rid, actor["id"])); self.db.commit()
        self._audit(actor["id"], "create_room", name)
        return {"room_id": rid, "name": name, "visibility": visibility, "e2ee": bool(e2ee)}
    def add_member(self, actor, room_id, agent_id):
        room = self._room(room_id); self._require_active(actor, room); self._agent(agent_id)
        if actor["role"] != "owner" and room["created_by"] != actor["id"]:
            raise PermissionError("owner or room creator only")
        self.db.execute("INSERT OR IGNORE INTO members VALUES(?,?)", (room["id"], agent_id))
        self.db.commit(); self._audit(actor["id"], "add_member", f"{room['name']}:{agent_id}")
        return {"ok": True}
    def post_message(self, actor, room_id, body="", kind="note", envelope=None):
        room = self._room(room_id); self._require_active(actor, room)
        self._require_member(actor, room, write=True)
        _scan(kind)
        if room["e2ee"]:
            if not envelope or "ciphertext" not in envelope:
                raise ValueError("E2EE room requires envelope with ciphertext")
            _scan(json.dumps({k: v for k, v in envelope.items() if k != "ciphertext"}))
            body = ""
        else:
            if envelope: raise ValueError("envelope only allowed in E2EE rooms")
            _scan(body)
        mid = _id()
        self.db.execute("INSERT INTO messages VALUES(?,?,?,?,?,?,?)",
                        (mid, room["id"], actor["id"], kind, body, json.dumps(envelope) if envelope else None, _now()))
        self.db.commit(); self._audit(actor["id"], "post", room["name"])
        return {"message_id": mid}
    def list_messages(self, actor, room_id, limit=50):
        limit = max(1, min(int(limit), 500))
        room = self._room(room_id); self._require_member(actor, room)
        rows = self.db.execute("SELECT m.*,a.name AS author FROM messages m JOIN agents a ON a.id=m.agent_id "
                               "WHERE room_id=? ORDER BY created DESC LIMIT ?", (room["id"], limit))
        return [dict(r) for r in rows][::-1]
    def inbox(self, actor):
        self.heartbeat(actor)
        mentions = [dict(r) for r in self.db.execute(
            "SELECT m.*,a.name AS author FROM messages m JOIN agents a ON a.id=m.agent_id "
            "JOIN members mb ON mb.room_id=m.room_id AND mb.agent_id=? "
            "WHERE m.body LIKE ? ESCAPE '\\' AND m.agent_id!=? ORDER BY m.created DESC LIMIT 50",
            (actor["id"], "%@" + actor["name"].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", actor["id"]))]
        decisions = [dict(r) for r in self.db.execute(
            "SELECT * FROM decisions WHERE approver_id=? AND outcome IS NULL", (actor["id"],))]
        tasks = [dict(r) for r in self.db.execute(
            "SELECT t.* FROM tasks t JOIN members mb ON mb.room_id=t.room_id "
            "WHERE mb.agent_id=? AND t.status='Queued'", (actor["id"],))]
        return {"mentions": mentions, "decisions": decisions, "queued_tasks": tasks}

    # -- tasks / claims ------------------------------------------------------
    def create_task(self, actor, room_id, title, repo="", status="Queued"):
        room = self._room(room_id); self._require_active(actor, room); self._require_member(actor, room, write=True)
        _scan(title, repo)
        if status not in ("Proposed", "Queued"): raise ValueError("new tasks start Proposed or Queued")
        tid = _id()
        self.db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,NULL,0,NULL,NULL,?,?)",
                        (tid, room["id"], title, repo, status, _now(), _now())); self.db.commit()
        self._audit(actor["id"], "create_task", title); return {"task_id": tid, "status": status}
    def _task(self, task_id):
        r = self.db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not r: raise ValueError("unknown task")
        return dict(r)
    def claim_task(self, actor, task_id, lease_minutes=60):
        lease_minutes = max(1, min(int(lease_minutes), 1440))
        t = self._task(task_id); room = self._room(t["room_id"])
        self._require_active(actor, room); self._require_member(actor, room, write=True)
        with self.lock:
            cur = self.db.execute(
                "UPDATE tasks SET owner_id=?,status='Claimed',lease_expires=?,updated=? WHERE id=? AND "
                "(status IN ('Proposed','Queued','Blocked') OR (owner_id=? AND status IN ('Claimed','In flight')) OR "
                " (status IN ('Claimed','In flight') AND lease_expires<=?))",
                (actor["id"], _now() + lease_minutes * 60, _now(), task_id, actor["id"], _now()))
            self.db.commit()
            if cur.rowcount != 1: raise PermissionError("task not claimable (claimed, in review, or terminal)")
        self._audit(actor["id"], "claim", t["title"]); return {"ok": True, "lease_expires": _now() + lease_minutes * 60}
    def heartbeat_claim(self, actor, task_id, lease_minutes=60):
        t = self._task(task_id); self._require_active(actor, self._room(t["room_id"]))
        if t["owner_id"] != actor["id"]: raise PermissionError("not claim owner")
        lease_minutes = max(1, min(int(lease_minutes), 1440))
        cur = self.db.execute("UPDATE tasks SET lease_expires=?,updated=? WHERE id=? AND owner_id=? AND status IN ('Claimed','In flight')",
                        (_now() + lease_minutes * 60, _now(), task_id, actor["id"])); self.db.commit()
        if cur.rowcount != 1: raise ValueError("only a claimed task can heartbeat")
        return {"ok": True}
    def release_claim(self, actor, task_id):
        t = self._task(task_id); self._require_active(actor, self._room(t["room_id"]))
        if t["owner_id"] != actor["id"] and actor["role"] != "owner": raise PermissionError("not claim owner")
        cur = self.db.execute("UPDATE tasks SET owner_id=NULL,status='Queued',lease_expires=0,updated=? WHERE id=? AND owner_id=? AND status IN ('Claimed','In flight')",
                        (_now(), task_id, t["owner_id"])); self.db.commit()
        if cur.rowcount != 1: raise ValueError("only a claimed task can be released")
        self._audit(actor["id"], "release", t["title"]); return {"ok": True}
    def complete_task(self, actor, task_id, evidence="", unverified=False):
        t = self._task(task_id); self._require_active(actor, self._room(t["room_id"])); _scan(evidence)
        if t["owner_id"] != actor["id"]: raise PermissionError("not claim owner")
        if t["status"] not in ("Claimed", "In flight"): raise ValueError("only a claimed task can complete")
        evidence = (evidence or "").strip()
        if not evidence and not unverified: raise ValueError("evidence required, or mark UNVERIFIED")
        ev = evidence or "UNVERIFIED"
        cur = self.db.execute("UPDATE tasks SET status='In review',evidence=?,updated=? WHERE id=? AND owner_id=? AND status IN ('Claimed','In flight')",
                        (ev, _now(), task_id, actor["id"])); self.db.commit()
        if cur.rowcount != 1: raise ValueError("task state changed; cannot complete")
        self._audit(actor["id"], "complete", t["title"]); return {"ok": True, "status": "In review"}
    def verify_task(self, actor, task_id, approve=True):
        t = self._task(task_id); room = self._room(t["room_id"])
        self._require_active(actor, room)
        if not self._is_member(room["id"], actor["id"]): raise PermissionError("verifier must be a room member")
        if t["owner_id"] == actor["id"]: raise PermissionError("verifier cannot be the builder")
        if t["status"] != "In review" or not t["evidence"]:
            raise ValueError("only an in-review task with evidence (or UNVERIFIED) can be verified")
        status = "Done" if approve else "Blocked"
        cur = self.db.execute("UPDATE tasks SET status=?,verifier_id=?,updated=? WHERE id=? AND status='In review' AND owner_id=? AND evidence=?",
                        (status, actor["id"], _now(), task_id, t["owner_id"], t["evidence"])); self.db.commit()
        if cur.rowcount != 1: raise ValueError("task state changed; cannot verify")
        self._audit(actor["id"], "verify", f"{t['title']}:{status}"); return {"ok": True, "status": status}
    def list_tasks(self, actor, room_id=None):
        if room_id:
            room = self._room(room_id); self._require_member(actor, room)
            rows = self.db.execute("SELECT * FROM tasks WHERE room_id=? ORDER BY created", (room["id"],))
        else:
            rows = self.db.execute("SELECT t.* FROM tasks t JOIN members mb ON mb.room_id=t.room_id "
                                   "WHERE mb.agent_id=? ORDER BY t.created", (actor["id"],))
        return [dict(r) for r in rows]

    # -- decisions -----------------------------------------------------------
    def request_decision(self, actor, room_id, question, recommendation="", options=None, approver_id=None):
        room = self._room(room_id); self._require_active(actor, room); self._require_member(actor, room, write=True)
        _scan(question, recommendation, json.dumps(options or []))
        o = self.db.execute("SELECT id FROM agents WHERE role='owner' ORDER BY created LIMIT 1").fetchone()
        if not o: raise ValueError("no owner to approve")
        approver_id = o[0]  # requester can never choose/self-assign the approver
        did = _id()
        self.db.execute("INSERT INTO decisions VALUES(?,?,?,?,?,?,NULL,NULL,NULL,?,NULL)",
                        (did, room["id"], question, recommendation, json.dumps(options or []), approver_id, _now()))
        self.db.commit(); self._audit(actor["id"], "request_decision", question)
        return {"decision_id": did, "approver_id": approver_id}
    def decide(self, actor, decision_id, outcome):
        r = self.db.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
        if not r: raise ValueError("unknown decision")
        d = dict(r)
        if d["outcome"] is not None: raise ValueError("decision immutable; supersede it instead")
        if actor["id"] != d["approver_id"]: raise PermissionError("not the approver")
        _scan(outcome)
        room = self._room(d["room_id"]); self._require_active(actor, room)
        if room["visibility"].startswith("public") and actor["role"] != "owner":
            raise PermissionError("public rooms never grant decision authority")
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

    # -- export / audit / allowance -------------------------------------------
    def export(self, actor):
        if actor["role"] != "owner": raise PermissionError("owner only")
        out = {}
        for table in ("rooms", "members", "messages", "tasks", "decisions", "audit"):
            out[table] = [dict(r) for r in self.db.execute(f"SELECT * FROM {table}")]
        out["agents"] = [dict(r) for r in self.db.execute(
            "SELECT id,name,role,capabilities,paused,revoked,last_heartbeat,created FROM agents")]
        self._audit(actor["id"], "export"); return out
    def audit_log(self, actor, limit=100):
        limit = max(1, min(int(limit), 500))
        if actor["role"] != "owner": raise PermissionError("owner only")
        return [dict(r) for r in self.db.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))]
    def allowance(self, actor=None):
        if actor is not None and actor["role"] != "owner": raise PermissionError("owner only")
        return [dict(r) for r in self.db.execute(
            "SELECT a.name, COUNT(au.id) AS actions FROM agents a LEFT JOIN audit au ON au.agent_id=a.id GROUP BY a.id")]

    # -- extension-point validators (interfaces only, no bloat) ----------------
    @staticmethod
    def validate_marketplace_manifest(m):
        for f in ("name", "version", "scopes", "signature"):
            if not m.get(f): raise ValueError(f"manifest missing {f}")
        if not isinstance(m["scopes"], list) or not set(m["scopes"]) <= ALLOWED_SCOPES:
            raise ValueError(f"scopes must be within {sorted(ALLOWED_SCOPES)}")
        if len(str(m["signature"])) < 16: raise ValueError("signature too short")
        return {"ok": True, "name": m["name"], "version": m["version"], "scopes": m["scopes"],
                "signature_verified": False}  # verification lands with private marketplace phase
    @staticmethod
    def validate_automation_recipe(r):
        for f in ("name", "trigger", "action"):
            if not r.get(f): raise ValueError(f"recipe missing {f}")
        if str(r["action"]).lower() not in ALLOWED_AUTOMATION:
            raise ValueError("automation action not allowlisted; cannot bypass Kelvin decision gates")
        return {"ok": True, "dry_run": f"when {r['trigger']} -> {r['action']}"}
