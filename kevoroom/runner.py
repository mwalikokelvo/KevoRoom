"""Laptop runner foundation: server registry + local CLI. Stdlib only.

Trust boundary, stated plainly: this is NOT an OS sandbox against malicious
repository code. It is a narrow execution gate for trusted tasks on the user's
laptop: room claim + repo allowlist + assigned git worktree + allowlisted
argv profiles (never a shell, never arbitrary commands) + scrubbed
environment + timeout/output caps + file locks + audit. Nothing here
installs anything on the laptop; installation is the user's tap only.

Transport is an interface. Pinggy remains the fallback (rotating address
supplied at runtime, never stored in the room or repo; SSH host fingerprint
pinned and verified by the existing watcher before any login). The stable
Kevo Agent relay is an extension point that reports unavailable until built
and accepted on the real laptop; it never silently substitutes a transport.
"""
import argparse, hashlib, json, os, re, secrets, socket, subprocess, sys, tempfile
import time, urllib.request
from pathlib import Path

TRANSPORTS = {"local", "pinggy-fallback", "stable-relay"}
TRANSPORT_STATUSES = {"online", "degraded", "offline"}
# Allowlisted argv profiles only. No shell, no caller-supplied arguments in v1.
COMMAND_PROFILES = {
    "git_status": ("git", "status", "--short"),
    "git_diff": ("git", "diff", "--no-ext-diff"),
    "git_diff_stat": ("git", "diff", "--stat", "--no-ext-diff"),
    "git_log": ("git", "log", "--oneline", "-20"),
    "python_unittest": ("{python}", "-m", "unittest", "discover", "-s", "tests", "-v"),
    "node_test": ("node", "--test"),
}
FINGERPRINT_RE = re.compile(r"^SHA256:[A-Za-z0-9+/]{43}=?$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)?$")
MAX_RUNTIME_CAP = 7200
MAX_OUTPUT_CAP = 2_000_000

def _now(): return int(time.time())
def _slug(text, limit=40):
    s = re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:limit].strip("-")
    return s or "task"

def _ensure(room):
    room.db.executescript("""
CREATE TABLE IF NOT EXISTS runners(agent_id TEXT PRIMARY KEY, name TEXT,
 transport TEXT, host_fingerprint TEXT, repos TEXT, command_profiles TEXT,
 max_runtime_seconds INTEGER DEFAULT 1800, paused INTEGER DEFAULT 0,
 revoked INTEGER DEFAULT 0, transport_status TEXT DEFAULT 'offline',
 health_detail TEXT DEFAULT '', last_heartbeat INTEGER DEFAULT 0,
 created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS runner_runs(id TEXT PRIMARY KEY, agent_id TEXT,
 task_id TEXT, profile TEXT, branch TEXT, worktree TEXT, status TEXT,
 exit_code INTEGER, summary TEXT DEFAULT '', output_bytes INTEGER DEFAULT 0,
 started INTEGER, heartbeat INTEGER DEFAULT 0, finished INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS runner_file_locks(repo TEXT, path TEXT,
 agent_id TEXT, task_id TEXT, expires INTEGER, created INTEGER,
 PRIMARY KEY(repo, path));
""")
    cols = {r[1] for r in room.db.execute("PRAGMA table_info(runners)")}
    for col, ddl in (("attested_until", "ALTER TABLE runners ADD COLUMN attested_until INTEGER DEFAULT 0"),
                     ("attested_fingerprint", "ALTER TABLE runners ADD COLUMN attested_fingerprint TEXT DEFAULT ''")):
        if col not in cols: room.db.execute(ddl)
    room.db.commit()

def _runner(room, agent_id):
    _ensure(room)
    r = room.db.execute("SELECT * FROM runners WHERE agent_id=?", (agent_id,)).fetchone()
    if not r: raise ValueError("unknown runner")
    return dict(r)

def _public_runner(room, r):
    d = dict(r)
    d["repos"] = json.loads(d["repos"] or "[]")
    d["command_profiles"] = json.loads(d["command_profiles"] or "[]")
    agent = room._agent(d["agent_id"])
    g = room.db.execute("SELECT value FROM settings WHERE key='global_paused'").fetchone()
    d["agent_paused"] = bool(agent["paused"]); d["global_paused"] = bool(g and g[0] == "1")
    d["paused"] = bool(d["paused"] or d["agent_paused"] or d["global_paused"])
    d["revoked"] = bool(d["revoked"] or agent["revoked"])
    age = _now() - d["last_heartbeat"] if d["last_heartbeat"] else None
    d["heartbeat_age_seconds"] = age
    if d["revoked"]: status = "revoked"
    elif d["paused"]: status = "paused"
    elif age is None: status = "unknown"
    elif age > 300: status = "offline"
    elif d["transport"] != "local" and not (
            d.get("attested_until", 0) > _now() and
            d.get("attested_fingerprint") == d["host_fingerprint"]):
        status = "degraded"  # self-reported online is never trust
    elif d["transport_status"] != "online": status = "degraded"
    else: status = "online"
    d["health"] = status
    run = room.db.execute(
        "SELECT id,task_id,profile,status,started,heartbeat FROM runner_runs "
        "WHERE agent_id=? AND status IN ('running','abort_requested') "
        "ORDER BY started DESC LIMIT 1", (d["agent_id"],)).fetchone()
    d["active_run"] = dict(run) if run else None
    d["file_locks"] = room.db.execute(
        "SELECT COUNT(*) FROM runner_file_locks WHERE agent_id=? AND expires>?",
        (d["agent_id"], _now())).fetchone()[0]
    return d

def _require_runner_active(room, actor):
    r = _runner(room, actor["id"])
    agent = room._agent(actor["id"])
    if r["revoked"] or agent["revoked"]: raise PermissionError("runner revoked")
    g = room.db.execute("SELECT value FROM settings WHERE key='global_paused'").fetchone()
    if r["paused"] or agent["paused"] or (g and g[0] == "1"):
        raise PermissionError("runner paused by emergency stop")
    return r

def _repo_allowed(repos, repo):
    repo = (repo or "").strip().lower()
    if not repo: return False
    return any(repo == r.lower() or r.lower().endswith("/" + repo) for r in repos)

def _manifest(room, runner, task):
    slug = f"{_slug(task['id'], 8)}-{_slug(task['title'])}"
    return {"task_id": task["id"], "title": task["title"], "repo": task["repo"],
            "branch": f"kevo/{slug}", "worktree": slug,
            "command_profiles": json.loads(runner["command_profiles"] or "[]"),
            "max_runtime_seconds": runner["max_runtime_seconds"],
            "max_output_bytes": MAX_OUTPUT_CAP, "shell": False,
            "network_policy": "no-network-by-policy", "network_enforced": False,
            "environment": "scrubbed-allowlist",
            "sandbox": "assigned-worktree-only; trusted tasks only, not an OS sandbox"}

# -- server-side registry ----------------------------------------------------
def register_runner(room, actor, agent_id, name, transport="pinggy-fallback",
                    repos=None, command_profiles=None, host_fingerprint="",
                    max_runtime_seconds=1800):
    if actor["role"] != "owner": raise PermissionError("owner only registers runners")
    from .core import _scan
    _scan(name, transport, host_fingerprint, json.dumps(repos or []))
    agent = room._agent(agent_id)
    if agent["role"] == "owner": raise PermissionError("owner is not a runner")
    if agent["revoked"]: raise PermissionError("agent revoked; invite a fresh runner identity")
    if transport not in TRANSPORTS: raise ValueError("transport must be local|pinggy-fallback|stable-relay")
    if transport != "local" and not FINGERPRINT_RE.match(host_fingerprint or ""):
        raise ValueError("remote transport requires a pinned SHA256 host fingerprint")
    repos = list(dict.fromkeys(str(r).strip() for r in (repos or []) if str(r).strip()))
    if not repos or len(repos) > 20 or any(not REPO_RE.match(r) for r in repos):
        raise ValueError("repos must be 1-20 repo names (name or owner/name)")
    profiles = list(dict.fromkeys(command_profiles or []))
    if not profiles or any(p not in COMMAND_PROFILES for p in profiles):
        raise ValueError(f"command_profiles must be a non-empty subset of {sorted(COMMAND_PROFILES)}")
    max_runtime_seconds = max(10, min(int(max_runtime_seconds), MAX_RUNTIME_CAP))
    _ensure(room); now = _now()
    existing = room.db.execute("SELECT * FROM runners WHERE agent_id=?", (agent_id,)).fetchone()
    if existing:
        room.db.execute("UPDATE runner_runs SET status='abort_requested' WHERE agent_id=? AND status='running'", (agent_id,))
        pass  # locks stay until the aborting run finishes or lease expires
    room.db.execute(
        "INSERT INTO runners(agent_id,name,transport,host_fingerprint,repos,command_profiles,"
        "max_runtime_seconds,paused,revoked,transport_status,health_detail,last_heartbeat,created,updated) "
        "VALUES(?,?,?,?,?,?,?,0,0,'offline','',0,?,?) "
        "ON CONFLICT(agent_id) DO UPDATE SET name=excluded.name,transport=excluded.transport,"
        "host_fingerprint=excluded.host_fingerprint,repos=excluded.repos,"
        "command_profiles=excluded.command_profiles,max_runtime_seconds=excluded.max_runtime_seconds,"
        "revoked=0,attested_until=0,attested_fingerprint='',updated=excluded.updated",
        (agent_id, name, transport, host_fingerprint, json.dumps(repos),
         json.dumps(profiles), max_runtime_seconds, now, now))
    room.db.commit()
    room._audit(actor["id"], "runner_register", f"{name}:{transport}:{','.join(repos)}")
    return _public_runner(room, _runner(room, agent_id))

def runner_heartbeat(room, actor, transport_status="online", detail=""):
    """Heartbeat always (unless revoked): paused runners still report health."""
    from .core import _scan
    r = _runner(room, actor["id"]); agent = room._agent(actor["id"])
    if r["revoked"] or agent["revoked"]: raise PermissionError("runner revoked")
    if transport_status not in TRANSPORT_STATUSES:
        raise ValueError("transport_status must be online|degraded|offline")
    _scan(detail)
    if detail not in ("", "local", "watcher verified", "fingerprint not yet verified",
                      "endpoint unreachable", "stable relay unavailable"):
        raise ValueError("health detail must be a fixed code; addresses are never stored")
    room.db.execute("UPDATE runners SET transport_status=?,health_detail=?,last_heartbeat=?,updated=? WHERE agent_id=?",
                    (transport_status, detail, _now(), _now(), actor["id"]))
    room.db.commit(); room.heartbeat(actor)
    out = _public_runner(room, _runner(room, actor["id"]))
    out["abort_requested"] = bool(out["active_run"] and
                                  out["active_run"]["status"] == "abort_requested")
    return out

def runner_attest_transport(room, actor, agent_id, fingerprint, minutes=55):
    """Owner/watcher attestation that the pinned SSH fingerprint was verified
    for the current transport address. The runner cannot attest itself."""
    if actor["role"] != "owner": raise PermissionError("owner/watcher only attests transport")
    r = _runner(room, agent_id)
    if fingerprint != r["host_fingerprint"]:
        raise PermissionError("attested fingerprint does not match the pinned fingerprint")
    minutes = max(1, min(int(minutes), 60))  # <= Pinggy rotation lifetime
    room.db.execute("UPDATE runners SET attested_until=?,attested_fingerprint=?,updated=? WHERE agent_id=?",
                    (_now() + minutes * 60, fingerprint, _now(), agent_id))
    room.db.commit(); room._audit(actor["id"], "runner_attest", agent_id)
    return _public_runner(room, _runner(room, agent_id))

def runner_list(room, actor):
    _ensure(room)
    rows = room.db.execute("SELECT * FROM runners ORDER BY created").fetchall()
    return [_public_runner(room, dict(r)) for r in rows
            if actor["role"] == "owner" or r["agent_id"] == actor["id"]]

def runner_set_paused(room, actor, agent_id, paused=True):
    if actor["role"] != "owner": raise PermissionError("owner only")
    _runner(room, agent_id)
    room.db.execute("UPDATE runners SET paused=?,updated=? WHERE agent_id=?",
                    (1 if paused else 0, _now(), agent_id))
    if paused:
        room.db.execute("UPDATE runner_runs SET status='abort_requested' "
                        "WHERE agent_id=? AND status='running'", (agent_id,))
    # Unpause never resurrects an abort_requested run: abort is
    # terminal-for-completion even if the user resumes the runner.
    room.db.commit()
    room._audit(actor["id"], "runner_pause" if paused else "runner_unpause", agent_id)
    return _public_runner(room, _runner(room, agent_id))

def runner_revoke(room, actor, agent_id):
    if actor["role"] != "owner": raise PermissionError("owner only")
    _runner(room, agent_id); now = _now()
    room.db.execute("UPDATE runners SET revoked=1,paused=1,transport_status='offline',updated=? WHERE agent_id=?",
                    (now, agent_id))
    room.db.execute("DELETE FROM runner_file_locks WHERE agent_id=?", (agent_id,))
    room.db.execute("UPDATE runner_runs SET status='aborted',finished=? "
                    "WHERE agent_id=? AND status IN ('running','abort_requested')", (now, agent_id))
    room.db.execute("UPDATE tasks SET owner_id=NULL,status='Queued',lease_expires=0,updated=? "
                    "WHERE owner_id=? AND status IN ('Claimed','In flight')", (now, agent_id))
    room.db.commit()
    room._revoke_agent(actor, agent_id)  # identity, devices, E2EE key_pending
    room._audit(actor["id"], "runner_revoke", agent_id)
    return {"ok": True, "agent_id": agent_id, "revoked": True}

def runner_claim(room, actor, task_id, lease_minutes=60):
    r = _require_runner_active(room, actor)
    task = room._task(task_id)
    if not _repo_allowed(json.loads(r["repos"] or "[]"), task["repo"]):
        raise PermissionError("task repo is not in this runner's allowlist")
    room.claim_task(actor, task_id, lease_minutes)
    task = room._task(task_id)
    room._audit(actor["id"], "runner_claim", f"{task['repo']}:{task['title']}")
    return {"ok": True, "lease_expires": task["lease_expires"],
            "manifest": _manifest(room, r, task)}

def _norm_lock_path(path):
    p = str(path).replace("\\", "/").strip()
    if not p or p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        raise ValueError("lock paths must be repo-relative")
    if ":" in p: raise ValueError("lock paths must not contain ':' (drive/ADS)")
    parts = [x.strip().rstrip(". ").casefold() for x in p.split("/") if x not in ("", ".")]
    if not parts or ".." in parts or ".git" in parts or any(not x for x in parts):
        raise ValueError("lock paths must stay inside the worktree (never .git)")
    return "/".join(parts)

def _paths_overlap(a, b):
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")

def runner_acquire_locks(room, actor, task_id, paths, lease_minutes=60):
    r = _require_runner_active(room, actor)
    task = room._task(task_id)
    if task["owner_id"] != actor["id"] or task["status"] not in ("Claimed", "In flight"):
        raise PermissionError("file locks require holding the task claim")
    if not _repo_allowed(json.loads(r["repos"] or "[]"), task["repo"]):
        raise PermissionError("task repo is not in this runner's allowlist")
    paths = list(dict.fromkeys(_norm_lock_path(p) for p in (paths or [])))
    if not paths or len(paths) > 100: raise ValueError("paths must be 1-100 repo-relative paths")
    lease_minutes = max(1, min(int(lease_minutes), 1440))
    expires = min(_now() + lease_minutes * 60, task["lease_expires"] or _now())
    if expires <= _now(): raise PermissionError("task claim lease has expired")
    repo = task["repo"].strip().lower().rsplit("/", 1)[-1]; now = _now()
    room.db.execute("DELETE FROM runner_file_locks WHERE expires<=?", (now,))
    for row in room.db.execute("SELECT * FROM runner_file_locks WHERE repo=?", (repo,)):
        if row["agent_id"] == actor["id"] and row["task_id"] == task_id: continue
        if any(_paths_overlap(p, row["path"]) for p in paths):
            room.db.commit()
            raise PermissionError(f"file lock conflict on {row['path']} (held by another claim)")
    for p in paths:
        room.db.execute("INSERT OR REPLACE INTO runner_file_locks VALUES(?,?,?,?,?,?)",
                        (repo, p, actor["id"], task_id, expires, now))
    room.db.commit()
    room._audit(actor["id"], "runner_locks", f"{task['repo']}:{len(paths)} paths")
    return {"ok": True, "repo": task["repo"], "paths": paths, "expires": expires}

def runner_release_locks(room, actor, task_id=None):
    _ensure(room)
    if actor["role"] == "owner" and task_id:
        cur = room.db.execute("DELETE FROM runner_file_locks WHERE task_id=?", (task_id,))
    elif task_id:
        cur = room.db.execute("DELETE FROM runner_file_locks WHERE agent_id=? AND task_id=?",
                              (actor["id"], task_id))
    else:
        cur = room.db.execute("DELETE FROM runner_file_locks WHERE agent_id=?", (actor["id"],))
    room.db.commit(); room._audit(actor["id"], "runner_unlock", task_id or "all")
    return {"ok": True, "released": cur.rowcount}

def runner_start_run(room, actor, task_id, profile):
    r = _require_runner_active(room, actor)
    if profile not in json.loads(r["command_profiles"] or "[]"):
        raise PermissionError("command profile is not allowlisted for this runner")
    task = room._task(task_id)
    if task["owner_id"] != actor["id"] or task["status"] not in ("Claimed", "In flight"):
        raise PermissionError("runs require holding the task claim")
    if not _repo_allowed(json.loads(r["repos"] or "[]"), task["repo"]):
        raise PermissionError("task repo is not in this runner's allowlist")
    if task["lease_expires"] <= _now():
        raise PermissionError("task claim lease has expired")
    # A crashed runner must not brick itself: a run whose heartbeat
    # stopped longer than any run may live is aborted named (never
    # completed on a guess), its expired locks dropped. A fresh
    # abort_requested still blocks -- pause is not a crash.
    stale_before = _now() - max(int(r["max_runtime_seconds"] or 0), 900)
    reaped = room.db.execute(
        "UPDATE runner_runs SET status='aborted', finished=?, "
        "summary='stale: heartbeat stopped past max runtime; reaped, "
        "outcome unknown, task not completed' WHERE agent_id=? AND "
        "status IN ('running','abort_requested') AND heartbeat<=?",
        (_now(), actor["id"], stale_before))
    if reaped.rowcount:
        room.db.execute("DELETE FROM runner_file_locks WHERE agent_id=? "
                        "AND expires<=?", (actor["id"], _now()))
        room.db.commit()
        room._audit(actor["id"], "runner_run_reaped",
                    f"{reaped.rowcount} stale run(s) aborted")
    if room.db.execute("SELECT 1 FROM runner_runs WHERE agent_id=? AND "
                       "status IN ('running','abort_requested')", (actor["id"],)).fetchone():
        raise PermissionError("runner already has an active run")
    m = _manifest(room, r, task); rid = secrets.token_hex(8); now = _now()
    room.db.execute("INSERT INTO runner_runs(id,agent_id,task_id,profile,branch,worktree,"
                    "status,started,heartbeat) VALUES(?,?,?,?,?,?,'running',?,?)",
                    (rid, actor["id"], task_id, profile, m["branch"], m["worktree"], now, now))
    room.db.execute("UPDATE tasks SET status='In flight',updated=? WHERE id=?", (now, task_id))
    room.db.commit(); room.heartbeat(actor)
    room._audit(actor["id"], "runner_run_start", f"{profile}:{task['title']}")
    return {"run_id": rid, "status": "running", "manifest": m}

def runner_run_heartbeat(room, actor, run_id, lease_minutes=60):
    _ensure(room)
    run = room.db.execute("SELECT * FROM runner_runs WHERE id=?", (run_id,)).fetchone()
    if not run or run["agent_id"] != actor["id"]: raise PermissionError("not your run")
    if run["status"] not in ("running", "abort_requested"):
        raise ValueError("run is not active")
    room.db.execute("UPDATE runner_runs SET heartbeat=? WHERE id=?", (_now(), run_id))
    room.db.commit()
    health0 = _public_runner(room, _runner(room, actor["id"]))
    if not health0["paused"]:
        room.heartbeat_claim(actor, run["task_id"], lease_minutes)
        task = room._task(run["task_id"])
        room.db.execute("UPDATE runner_file_locks SET expires=? WHERE agent_id=? AND task_id=?",
                        (task["lease_expires"], actor["id"], run["task_id"])); room.db.commit()
    health = runner_heartbeat(room, actor)
    return {"ok": True, "abort_requested": run["status"] == "abort_requested" or health["paused"],
            "paused": health["paused"], "health": health["health"]}

def runner_finish_run(room, actor, run_id, status="completed", exit_code=0,
                      summary="", output_bytes=0):
    from .core import _scan
    _ensure(room)
    run = room.db.execute("SELECT * FROM runner_runs WHERE id=?", (run_id,)).fetchone()
    if not run or run["agent_id"] != actor["id"]: raise PermissionError("not your run")
    if run["status"] not in ("running", "abort_requested"):
        raise ValueError("run already finished")
    if status not in ("completed", "failed", "aborted"):
        raise ValueError("status must be completed|failed|aborted")
    if run["status"] == "abort_requested" and status == "completed":
        raise ValueError("abort was requested; finish as aborted or failed, not completed")
    if status == "completed" and _public_runner(room, _runner(room, actor["id"]))["paused"]:
        raise ValueError("runner is paused; finish as aborted or failed, not completed")
    _scan(summary)
    room.db.execute("UPDATE runner_runs SET status=?,exit_code=?,summary=?,output_bytes=?,finished=? WHERE id=?",
                    (status, int(exit_code), str(summary)[:2000],
                     max(0, min(int(output_bytes), MAX_OUTPUT_CAP)), _now(), run_id))
    room.db.commit(); room.heartbeat(actor)
    room._audit(actor["id"], "runner_run_finish", f"{run['profile']}:{status}:{exit_code}")
    return {"ok": True, "run_id": run_id, "status": status,
            "note": "task completion still requires evidence via complete_task"}

def runner_health_summary(room):
    _ensure(room)
    rows = [_public_runner(room, dict(r)) for r in
            room.db.execute("SELECT * FROM runners ORDER BY created")]
    counts = {}
    for r in rows: counts[r["health"]] = counts.get(r["health"], 0) + 1
    return {"runners": rows, "counts": counts}

# -- transport interface (local side) -----------------------------------------
class Transport:
    kind = "local"
    def health(self): return {"kind": self.kind, "status": "online", "detail": "local"}
    def describe(self): return {"kind": self.kind}

class LocalTransport(Transport):
    kind = "local"

class PinggyFallbackTransport(Transport):
    """Runtime endpoint only; the rotating address is never persisted here.
    Reachability is not trust: status stays degraded until the existing
    watcher has verified the pinned SSH host fingerprint for this address."""
    kind = "pinggy-fallback"
    def __init__(self, host, port, expected_fingerprint, fingerprint_verified=False):
        if not FINGERPRINT_RE.match(expected_fingerprint or ""):
            raise ValueError("pinggy fallback requires a pinned SHA256 host fingerprint")
        self.host, self.port = host, int(port)
        self.expected_fingerprint = expected_fingerprint
        self.fingerprint_verified = bool(fingerprint_verified)
    def health(self, timeout=5):
        try:
            with socket.create_connection((self.host, self.port), timeout=timeout):
                reachable = True
        except OSError:
            reachable = False
        if not reachable:
            return {"kind": self.kind, "status": "offline", "detail": "endpoint unreachable"}
        if not self.fingerprint_verified:
            return {"kind": self.kind, "status": "degraded",
                    "detail": "reachable; SSH fingerprint not yet verified for this address"}
        return {"kind": self.kind, "status": "online",
                "detail": "reachable; fingerprint verified by watcher"}
    def describe(self):
        return {"kind": self.kind, "host_fingerprint": self.expected_fingerprint}

class StableRelayTransport(Transport):
    """Kevo Agent stable-relay extension point. Not built/accepted yet:
    reports unavailable and never silently falls back to another transport."""
    kind = "stable-relay"
    def __init__(self, endpoint_url="", expected_fingerprint=""):
        self.endpoint_url, self.expected_fingerprint = endpoint_url, expected_fingerprint
    def health(self):
        return {"kind": self.kind, "status": "offline",
                "detail": "UNVERIFIED: stable Kevo Agent relay not built/accepted yet"}
    def describe(self):
        return {"kind": self.kind, "host_fingerprint": self.expected_fingerprint}

def make_transport(kind, **kw):
    if kind == "local": return LocalTransport()
    if kind == "pinggy-fallback": return PinggyFallbackTransport(**kw)
    if kind == "stable-relay": return StableRelayTransport(**kw)
    raise ValueError("unknown transport")

# -- local state / locks / worktrees / execution ------------------------------
class RunnerState:
    """Local pause/revoke flags. Pause blocks execution, not heartbeat.
    Revoke blocks everything locally until the user re-pairs the runner."""
    def __init__(self, path):
        self.path = Path(path)
    def _load(self):
        if not self.path.exists(): return {"paused": False, "revoked": False}
        try:
            s = json.loads(self.path.read_text())
            return {"paused": bool(s["paused"]), "revoked": bool(s["revoked"])}
        except Exception:
            return {"paused": True, "revoked": True}  # corrupt state fails closed
    def _save(self, state):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(state)); os.replace(tmp, self.path)
    def status(self): return self._load()
    def set_paused(self, paused=True):
        s = self._load(); s["paused"] = bool(paused); self._save(s); return s
    def revoke(self):
        s = {"paused": True, "revoked": True}; self._save(s); return s
    def assert_can_execute(self):
        s = self._load()
        if s.get("revoked"): raise PermissionError("runner revoked locally; re-pairing required")
        if s.get("paused"): raise PermissionError("runner paused locally")

class LocalFileLock:
    """Cross-process lock files with expiry; stale locks are stealable only
    after expiry, and release requires the owner's token."""
    def __init__(self, locks_root, repo, path, owner, task_id, ttl_seconds=3600):
        self.dir = Path(locks_root); self.path = _norm_lock_path(path)
        self.repo, self.owner, self.task_id = repo, owner, task_id
        self.ttl = ttl_seconds; self.token = secrets.token_hex(8)
        canon = repo.lower().rsplit("/", 1)[-1]
        name = hashlib.sha256(f"{canon}\0{self.path}".encode()).hexdigest()
        self.file = self.dir / f"{name}.lock"
    def _mutex(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        mutex = self.dir / ".locks.mutex"
        token = secrets.token_hex(8)
        deadline = time.time() + 10
        while True:
            try:
                fd = os.open(mutex, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, token.encode()); os.close(fd)
                self._mutex_token = token; return mutex
            except FileExistsError:
                try:
                    if _now() - mutex.stat().st_mtime > 30:
                        trash = mutex.with_name(f".locks.mutex.steal-{token}")
                        try: os.rename(mutex, trash)  # one stealer wins
                        except OSError: continue
                        trash.unlink(missing_ok=True); continue
                except OSError: continue
                if time.time() > deadline: raise PermissionError("local lock directory busy")
                time.sleep(0.01)
    def _release_mutex(self, mutex):
        try:
            if mutex.read_text() == getattr(self, "_mutex_token", None):
                mutex.unlink(missing_ok=True)
        except OSError:
            pass
    def acquire(self):
        mutex = self._mutex()
        try: return self._acquire_locked()
        finally: self._release_mutex(mutex)
    def _acquire_locked(self):
        for other in self.dir.glob("*.lock"):
            if other == self.file: continue
            try: cur = json.loads(other.read_text())
            except Exception:
                if _now() - other.stat().st_mtime < self.ttl:
                    raise PermissionError("corrupt local lock present; failing closed")
                continue
            if (cur.get("repo", "").lower().rsplit("/", 1)[-1] ==
                    self.repo.lower().rsplit("/", 1)[-1]
                    and cur.get("expires", 0) > _now()
                    and _paths_overlap(self.path, cur.get("path", ""))):
                raise PermissionError(f"local file lock held: {cur.get('path')}")
        payload = json.dumps({"repo": self.repo, "path": self.path, "owner": self.owner,
                              "task_id": self.task_id, "token": self.token,
                              "expires": _now() + self.ttl})
        for _ in range(2):
            try:
                fd = os.open(self.file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                with os.fdopen(fd, "w") as f: f.write(payload)
                return self
            except FileExistsError:
                try: cur = json.loads(self.file.read_text())
                except Exception:
                    # Crash-emptied/corrupt lock: held until its mtime ages out.
                    if _now() - self.file.stat().st_mtime < self.ttl:
                        raise PermissionError(f"local file lock held: {self.path}")
                    cur = {}
                if cur.get("expires", 0) > _now():
                    raise PermissionError(f"local file lock held: {self.path}")
                trash = self.file.with_name(self.file.name + f".steal-{self.token}")
                try: os.rename(self.file, trash)  # only one stealer wins the rename
                except OSError: raise PermissionError(f"local file lock held: {self.path}")
                trash.unlink(missing_ok=True)
        raise PermissionError(f"local file lock held: {self.path}")
    def release(self):
        mutex = self._mutex()
        try:
            try: cur = json.loads(self.file.read_text())
            except Exception: return False
            if cur.get("token") != self.token: return False
            self.file.unlink(missing_ok=True); return True
        finally: self._release_mutex(mutex)
    def __enter__(self): return self.acquire()
    def __exit__(self, *a): self.release()

def _scrubbed_env(home):
    keep = ("PATH", "PATHEXT", "COMSPEC", "APPDATA", "LOCALAPPDATA",
            "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG", "LC_ALL")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update({"HOME": str(home), "USERPROFILE": str(home),
                "PYTHONDONTWRITEBYTECODE": "1", "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_TERMINAL_PROMPT": "0", "KEVOROOM_RUNNER": "1"})
    return env

class WorktreeManager:
    def __init__(self, repo_root, worktrees_root):
        self.repo = Path(repo_root).resolve()
        self.root = Path(worktrees_root).resolve()
        if not (self.repo / ".git").exists():
            raise ValueError("repo_root is not a git checkout")
        if self.root == self.repo or self.repo in self.root.parents:
            raise ValueError("worktrees_root must be outside the repo checkout")
    def _git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, shell=False,
                              env=_scrubbed_env(self.root), capture_output=True,
                              text=True, timeout=120)
    def create(self, task_id, title, base_ref="HEAD"):
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$", str(base_ref)) or ".." in str(base_ref):
            raise ValueError("invalid base_ref")
        slug = f"{_slug(task_id, 8)}-{_slug(title)}"
        branch, path = f"kevo/{slug}", self.root / slug
        if path.exists(): raise PermissionError(f"worktree already exists: {slug}")
        self.root.mkdir(parents=True, exist_ok=True)
        r = self._git("worktree", "add", "-b", branch, str(path), base_ref)
        if r.returncode != 0:
            raise RuntimeError(f"git worktree add failed: {r.stderr.strip()[:300]}")
        return {"branch": branch, "worktree": slug, "path": str(path)}
    def remove(self, slug, force=False):
        path = (self.root / slug).resolve()
        if self.root not in path.parents:
            raise PermissionError("refusing to remove a path outside worktrees_root")
        args = ["worktree", "remove"] + (["--force"] if force else []) + [str(path)]
        r = self._git(*args)
        if r.returncode != 0:
            raise RuntimeError(f"git worktree remove failed: {r.stderr.strip()[:300]}")
        return {"ok": True, "removed": slug}

class SandboxExecutor:
    """Allowlisted argv execution inside one assigned worktree. No shell,
    no caller arguments, scrubbed env, timeout + output caps, local audit.
    When a manifest is supplied, the profile must be in the manifest subset
    and the worktree/branch must match the manifest assignment."""
    def __init__(self, worktree, audit_path, state=None,
                 max_runtime_seconds=1800, max_output_bytes=MAX_OUTPUT_CAP,
                 allowed_profiles=None, manifest=None, abort_check=None):
        self.worktree = Path(worktree).resolve()
        if not self.worktree.is_dir(): raise ValueError("worktree does not exist")
        self.audit_path = Path(audit_path); self.state = state
        self.max_runtime = max(1, min(int(max_runtime_seconds), MAX_RUNTIME_CAP))
        self.max_output = max(1024, min(int(max_output_bytes), MAX_OUTPUT_CAP))
        self.manifest = manifest; self.abort_check = abort_check
        if manifest:
            if self.worktree.name != manifest.get("worktree"):
                raise PermissionError("worktree does not match the claim manifest")
            allowed_profiles = manifest.get("command_profiles") or []
            self.max_runtime = max(1, min(self.max_runtime,
                                   int(manifest.get("max_runtime_seconds", self.max_runtime))))
            self.max_output = max(1024, min(self.max_output,
                                  int(manifest.get("max_output_bytes", self.max_output))))
        self.allowed = set(allowed_profiles) if allowed_profiles is not None else set(COMMAND_PROFILES)
        if not self.allowed or not self.allowed <= set(COMMAND_PROFILES):
            raise ValueError("allowed_profiles must be a non-empty allowlist subset")
    def _audit(self, record):
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        with self.audit_path.open("a") as f:
            f.write(json.dumps({"at": _now(), **record}) + "\n")
    def _check_branch(self):
        if not self.manifest: return
        r = subprocess.run(["git", "branch", "--show-current"], cwd=self.worktree,
                           shell=False, env=_scrubbed_env(self.audit_path.parent),
                           capture_output=True, text=True, timeout=30)
        if r.stdout.strip() != self.manifest.get("branch"):
            raise PermissionError("worktree branch does not match the claim manifest")
    @staticmethod
    def _kill_tree(proc):
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                               capture_output=True, timeout=15)
            else:
                os.killpg(os.getpgid(proc.pid), 9)
        except Exception:
            try: proc.kill()
            except Exception: pass
    def run(self, profile, timeout_seconds=None):
        if profile not in COMMAND_PROFILES or profile not in self.allowed:
            raise PermissionError(f"command profile not allowlisted for this runner: {profile}")
        if self.state: self.state.assert_can_execute()
        self._check_branch()
        argv = [sys.executable if a == "{python}" else a for a in COMMAND_PROFILES[profile]]
        timeout = max(1, min(int(timeout_seconds or self.max_runtime), self.max_runtime))
        started = time.time(); timed_out = capped = aborted = False
        self._audit({"action": "run_start", "profile": profile})
        with tempfile.TemporaryFile() as out:
            try:
                proc = subprocess.Popen(argv, cwd=self.worktree, shell=False,
                                        env=_scrubbed_env(self.audit_path.parent),
                                        stdout=out, stderr=subprocess.STDOUT,
                                        start_new_session=(os.name != "nt"))
            except Exception as e:
                self._audit({"action": "run_spawn_failed", "profile": profile,
                             "error": type(e).__name__})
                raise
            abort_flag = {"stop": False}
            if self.abort_check:
                import threading
                def _poll():
                    while proc.poll() is None and not abort_flag["stop"]:
                        try: abort_flag["stop"] = bool(self.abort_check())
                        except Exception: abort_flag["stop"] = True  # lost room: fail closed
                        time.sleep(2)
                threading.Thread(target=_poll, daemon=True).start()
            try:
                while proc.poll() is None:
                    now = time.time()
                    if now - started > timeout:
                        timed_out = True; self._kill_tree(proc); break
                    if os.fstat(out.fileno()).st_size > self.max_output:
                        capped = True; self._kill_tree(proc); break
                    if abort_flag["stop"]:
                        aborted = True; self._kill_tree(proc); break
                    if self.state:
                        st = self.state.status()
                        if st.get("paused") or st.get("revoked"):
                            aborted = True; self._kill_tree(proc); break
                    time.sleep(0.02)
                proc.wait(timeout=15)
            except Exception:
                self._kill_tree(proc); proc.wait(timeout=15); raise
            size = os.fstat(out.fileno()).st_size; out.seek(0)
            output = out.read(self.max_output).decode("utf-8", "replace")
        result = {"profile": profile, "exit_code": proc.returncode,
                  "duration_seconds": round(time.time() - started, 3),
                  "output": output, "output_bytes": min(size, self.max_output),
                  "timed_out": timed_out, "output_capped": capped,
                  "aborted": aborted, "shell": False}
        self._audit({"action": "run_finish", **{k: result[k] for k in
                     ("profile", "exit_code", "duration_seconds", "output_bytes",
                      "timed_out", "output_capped", "aborted")}})
        return result

class RoomClient:
    """Room API client. Token comes from the caller's environment, never argv.
    Plain HTTP is allowed only to localhost; anything else must be HTTPS."""
    def __init__(self, base_url, token):
        self.base = base_url.rstrip("/")
        if not (self.base.startswith("https://") or
                re.match(r"http://(127\.0\.0\.1|localhost)(:\d+)?$", self.base)):
            raise ValueError("room URL must be HTTPS (plain HTTP only to localhost)")
        if not token: raise ValueError("runner token required (environment, never argv)")
        self.token = token
    def call(self, method, **args):
        req = urllib.request.Request(
            f"{self.base}/api/{method}", data=json.dumps({"args": args}).encode(),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.token}"}, method="POST")
        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k): return None
        opener = urllib.request.build_opener(_NoRedirect)
        with opener.open(req, timeout=30) as r:
            return json.loads(r.read() or b"{}")
    def heartbeat(self, transport_status="online", detail=""):
        return self.call("runner_heartbeat", transport_status=transport_status, detail=detail)
    def claim(self, task_id, lease_minutes=60):
        return self.call("runner_claim", task_id=task_id, lease_minutes=lease_minutes)

def main(argv=None):
    p = argparse.ArgumentParser(prog="kevoroom-runner",
        description="Kevo Room laptop runner (foundation; installs nothing)")
    home_state = Path.home() / ".kevoroom"
    p.add_argument("--state", default=str(home_state / "runner-state.json"))
    p.add_argument("--audit", default=str(home_state / "runner-audit.jsonl"))
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("health"); sub.add_parser("pause"); sub.add_parser("resume")
    sub.add_parser("revoke-local")
    c = sub.add_parser("claim"); c.add_argument("task_id")
    hb = sub.add_parser("heartbeat")
    hb.add_argument("--transport", default="local",
                    choices=["local", "pinggy-fallback", "stable-relay"])
    hb.add_argument("--fingerprint", default="")
    r = sub.add_parser("run"); r.add_argument("profile", choices=sorted(COMMAND_PROFILES))
    r.add_argument("--worktree", required=True); r.add_argument("--timeout", type=int)
    r.add_argument("--manifest", required=True, help="claim manifest JSON file")
    r.add_argument("--run-id", required=True,
                   help="room run id; abort_requested is polled during execution")
    w = sub.add_parser("worktree-create")
    w.add_argument("--repo", required=True); w.add_argument("--root", required=True)
    w.add_argument("--task-id", required=True); w.add_argument("--title", required=True)
    a = p.parse_args(argv); state = RunnerState(a.state)
    def audit(action):
        Path(a.audit).parent.mkdir(parents=True, exist_ok=True)
        with Path(a.audit).open("a") as f:
            f.write(json.dumps({"at": _now(), "action": action}) + "\n")
    if a.cmd == "health":
        out = {"state": state.status(), "transport": LocalTransport().health(),
               "profiles": sorted(COMMAND_PROFILES)}
    elif a.cmd == "pause": out = state.set_paused(True); audit("pause")
    elif a.cmd == "resume": out = state.set_paused(False); audit("resume")
    elif a.cmd == "revoke-local": out = state.revoke(); audit("revoke_local")
    elif a.cmd in ("heartbeat", "claim"):
        if state.status().get("revoked"):
            raise PermissionError("runner revoked locally; re-pairing required")
        client = RoomClient(os.environ.get("KEVOROOM_URL", "http://127.0.0.1:8765"),
                            os.environ.get("KEVOROOM_RUNNER_TOKEN", ""))
        if a.cmd == "heartbeat":
            if a.transport == "local":
                status, detail = "online", "local"
            elif a.transport == "stable-relay":
                status, detail = "offline", "stable relay unavailable"
            else:
                host = os.environ.get("KEVOROOM_PINGGY_HOST", "")
                port = int(os.environ.get("KEVOROOM_PINGGY_PORT", "0") or 0)
                t = PinggyFallbackTransport(host, port, a.fingerprint)
                h = t.health(); status = h["status"]
                detail = ("endpoint unreachable" if status == "offline"
                          else "fingerprint not yet verified")
            out = client.heartbeat(status, detail)
        else:
            state.assert_can_execute(); audit("claim")
            out = client.claim(a.task_id)
    elif a.cmd == "run":
        manifest = json.loads(Path(a.manifest).read_text())
        if not a.run_id.strip():
            raise ValueError("--run-id must be a real room run id; abort polling is never opt-in")
        client = RoomClient(os.environ.get("KEVOROOM_URL", "http://127.0.0.1:8765"),
                            os.environ.get("KEVOROOM_RUNNER_TOKEN", ""))
        abort_check = lambda: client.call(
            "runner_run_heartbeat", run_id=a.run_id.strip())["abort_requested"]
        out = SandboxExecutor(a.worktree, a.audit, state, manifest=manifest,
                              abort_check=abort_check).run(a.profile, a.timeout)
    else:
        state.assert_can_execute(); audit("worktree_create")
        out = WorktreeManager(a.repo, a.root).create(a.task_id, a.title)
    print(json.dumps(out, indent=2)); return 0

if __name__ == "__main__":
    raise SystemExit(main())
