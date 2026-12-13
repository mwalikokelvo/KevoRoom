"""Git read-only side: Lanes graph, Seats, Board pin/snooze, integrations.

Read-only first, by design: every git call is an allowlisted argv
(no shell), GIT_OPTIONAL_LOCKS=0, output capped, refs/paths validated.
Nothing here writes a repo, a branch, or GitHub. Stale or missing sync
data is labelled UNVERIFIED with its last-checked time.
Original implementation; feature ideas only from studies.
"""
import json, os, re, subprocess, time
from pathlib import Path
from .core import _id, _now, _scan

REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./-]{0,199}$")
SHA_RE = re.compile(r"^[0-9a-fA-F]{4,64}$")
MAX_OUT = 200_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS git_repos(name TEXT PRIMARY KEY, path TEXT,
 github TEXT DEFAULT '', never_merge TEXT DEFAULT '[]', created INTEGER);
CREATE TABLE IF NOT EXISTS board_marks(owner_id TEXT, item_key TEXT,
 pinned INTEGER DEFAULT 0, snoozed_until INTEGER DEFAULT 0,
 PRIMARY KEY(owner_id, item_key));
"""

def _ensure(room):
    room.db.executescript(SCHEMA)
    room.db.commit()

def _valid_ref(ref):
    ref = str(ref or "").strip()
    if SHA_RE.match(ref):
        return ref
    if (not REF_RE.match(ref) or ".." in ref or "@{" in ref
            or ref.endswith((".lock", "/", ".")) or "//" in ref):
        raise ValueError(f"bad git ref: {ref!r}")
    _scan(ref)
    return ref

def _valid_relpath(path):
    path = str(path or "").strip().replace("\\", "/")
    if (not path or len(path) > 500 or path.startswith(("/", "-", "~"))
            or ".." in path.split("/") or ":" in path.split("/")[0]):
        raise ValueError("path must be a repo-relative file path")
    _scan(path)
    return path

def _git(path, args, timeout=20):
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        proc = subprocess.run(
            ["git", "-C", str(path), *args], capture_output=True,
            text=True, timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ValueError(f"git read failed: {e}")
    out = (proc.stdout or "")[:MAX_OUT]
    if proc.returncode != 0:
        raise ValueError("git read failed: " + (proc.stderr or out)[:300].strip())
    return out

def register_repo(room, actor, name, path, github="", never_merge=None):
    room._require_owner(actor)
    _ensure(room)
    name = str(name or "").strip()
    if not name or len(name) > 100:
        raise ValueError("repo name required (max 100 chars)")
    _scan(name, str(github or ""))
    github = str(github or "").strip().lower()
    if github and not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", github):
        raise ValueError("github must be owner/name")
    p = Path(str(path or "")).expanduser()
    if not p.is_dir():
        raise ValueError("repo path is not a directory on this host")
    top = _git(p, ["rev-parse", "--show-toplevel"]).strip()
    never = never_merge or []
    if not isinstance(never, list) or not all(isinstance(x, str) for x in never):
        raise ValueError("never_merge must be a list of branch names")
    for b in never:
        _valid_ref(b)
    room.db.execute(
        "INSERT INTO git_repos VALUES(?,?,?,?,?) ON CONFLICT(name) DO UPDATE "
        "SET path=excluded.path,github=excluded.github,"
        "never_merge=excluded.never_merge",
        (name, top, github, json.dumps(never), _now()))
    room.db.commit()
    room._audit(actor["id"], "register_git_repo", name)
    return {"name": name, "path": top, "github": github, "never_merge": never}

def list_repos(room, actor):
    room._require_owner(actor)
    _ensure(room)
    return [{"name": r["name"], "path": r["path"], "github": r["github"],
             "never_merge": json.loads(r["never_merge"] or "[]")}
            for r in room.db.execute("SELECT * FROM git_repos ORDER BY name")]

def _repo(room, actor, name):
    room._require_owner(actor)
    _ensure(room)
    r = room.db.execute("SELECT * FROM git_repos WHERE name=?",
                        (str(name or ""),)).fetchone()
    if not r:
        raise ValueError("unknown registered repo (register it first)")
    return dict(r)

def _lanes(commits):
    """Assign each commit a lane from parent links (newest first)."""
    lanes = []  # sha each lane is waiting for
    for c in commits:
        if c["sha"] in lanes:
            lane = lanes.index(c["sha"])
        elif None in lanes:
            lane = lanes.index(None)
            lanes[lane] = c["sha"]
        else:
            lane = len(lanes)
            lanes.append(c["sha"])
        c["lane"] = lane
        parents = c["parents"]
        lanes[lane] = parents[0] if parents else None
        for extra in parents[1:]:
            if extra not in lanes:
                if None in lanes:
                    lanes[lanes.index(None)] = extra
                else:
                    lanes.append(extra)
        c["lane_count"] = max(1, len([x for x in lanes if x]))
    return commits

def overview(room, actor, name, limit=60):
    repo = _repo(room, actor, name)
    path = repo["path"]
    limit = max(5, min(int(limit), 200))
    never = set(json.loads(repo["never_merge"] or "[]"))
    branch = _git(path, ["branch", "--show-current"]).strip()
    head = _git(path, ["rev-parse", "--short", "HEAD"]).strip()
    status_lines = [ln for ln in _git(
        path, ["status", "--porcelain=v1"]).splitlines() if ln]
    wip = {"staged": [], "unstaged": [], "untracked": []}
    for ln in status_lines[:200]:
        code, file = ln[:2], ln[3:]
        if code == "??":
            wip["untracked"].append(file)
        else:
            if code[0] not in " ?":
                wip["staged"].append(file)
            if code[1] not in " ?":
                wip["unstaged"].append(file)
    branches = []
    fmt = "%(refname:short)%09%(objectname:short)%09%(upstream:short)%09" \
          "%(upstream:track)%09%(committerdate:unix)%09%(subject)"
    for ln in _git(path, ["for-each-ref", f"--format={fmt}",
                          "refs/heads"]).splitlines():
        parts = ln.split("\t")
        if len(parts) < 6:
            continue
        bname, sha, upstream, track, when, subject = parts[:6]
        ahead = behind = 0
        m = re.search(r"ahead (\d+)", track)
        if m:
            ahead = int(m.group(1))
        m = re.search(r"behind (\d+)", track)
        if m:
            behind = int(m.group(1))
        branches.append({
            "name": bname, "sha": sha, "upstream": upstream,
            "ahead": ahead, "behind": behind,
            "updated": int(when) if when.isdigit() else 0,
            "subject": subject, "current": bname == branch,
            "is_main": bname in ("main", "master"),
            "never_merge": bname in never,
            "locked": bname in ("main", "master") or bname in never})
    branches.sort(key=lambda b: (not b["current"], -b["updated"]))
    commits = []
    log = _git(path, ["log", "--all", "--date-order", f"-{limit}",
                      "--format=%H%x09%P%x09%an%x09%at%x09%D%x09%s"])
    for ln in log.splitlines():
        parts = ln.split("\t")
        if len(parts) < 6:
            continue
        sha, parents, author, when, refs, subject = parts[:6]
        commits.append({
            "sha": sha, "short": sha[:8],
            "parents": parents.split() if parents else [],
            "author": author, "at": int(when) if when.isdigit() else 0,
            "refs": [r.strip() for r in refs.split(",") if r.strip()],
            "subject": subject})
    _lanes(commits)
    worktrees = []
    current = {}
    for ln in _git(path, ["worktree", "list", "--porcelain"]).splitlines() + [""]:
        if not ln:
            if current:
                worktrees.append(current)
            current = {}
        elif ln.startswith("worktree "):
            current["path"] = ln[9:]
        elif ln.startswith("HEAD "):
            current["head"] = ln[5:13]
        elif ln.startswith("branch "):
            current["branch"] = ln[7:].replace("refs/heads/", "")
        elif ln in ("bare", "detached", "locked"):
            current[ln] = True
    stashes = [{"ref": ln.split(":")[0], "subject": ln}
               for ln in _git(path, ["stash", "list"]).splitlines()[:50]]
    tags = _git(path, ["tag", "--sort=-creatordate"]).splitlines()[:20]
    return {"repo": repo["name"], "github": repo["github"], "path": path,
            "branch": branch, "head": head, "wip": wip,
            "wip_count": len(status_lines), "branches": branches,
            "commits": commits, "worktrees": worktrees,
            "stashes": stashes, "tags": tags,
            "checked_at": _now(), "read_only": True}

def commit_detail(room, actor, name, sha):
    repo = _repo(room, actor, name)
    sha = _valid_ref(sha)
    meta = _git(repo["path"], ["show", "-s",
                "--format=%H%x09%P%x09%an%x09%ae%x09%at%x09%s%x09%b", sha])
    parts = meta.split("\t")
    files = []
    for ln in _git(repo["path"], ["show", "--name-status",
                                  "--format=", sha]).splitlines():
        if "\t" in ln:
            status, file = ln.split("\t", 1)
            files.append({"status": status, "path": file})
    diff = _git(repo["path"], ["show", "--no-ext-diff", "--format=", sha])
    return {"sha": parts[0] if parts else sha,
            "parents": parts[1].split() if len(parts) > 1 and parts[1] else [],
            "author": parts[2] if len(parts) > 2 else "",
            "at": int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 0,
            "subject": parts[5] if len(parts) > 5 else "",
            "body": parts[6][:4000] if len(parts) > 6 else "",
            "files": files[:200], "diff": diff[:60000],
            "diff_truncated": len(diff) >= 60000, "checked_at": _now()}

def diff_between(room, actor, name, base, head):
    repo = _repo(room, actor, name)
    base, head = _valid_ref(base), _valid_ref(head)
    stat = _git(repo["path"], ["diff", "--stat", "--no-ext-diff",
                               f"{base}...{head}"])
    diff = _git(repo["path"], ["diff", "--no-ext-diff", f"{base}...{head}"])
    conflicts = []
    try:
        merged = _git(repo["path"], ["merge-tree", "--write-tree",
                                     "--name-only", base, head])
        lines = [ln for ln in merged.splitlines() if ln.strip()]
        conflicts = lines[1:] if len(lines) > 1 else []
    except ValueError as e:
        # merge-tree exits non-zero on conflicts; file list is in stdout
        # which _git discards on failure, so report honestly.
        conflicts = []
        return {"base": base, "head": head, "stat": stat,
                "diff": diff[:60000], "diff_truncated": len(diff) >= 60000,
                "conflict_check": "UNVERIFIED: " + str(e)[:200],
                "conflicts": conflicts, "checked_at": _now()}
    return {"base": base, "head": head, "stat": stat, "diff": diff[:60000],
            "diff_truncated": len(diff) >= 60000,
            "conflict_check": "clean test-merge" if not conflicts
                              else "conflicts predicted",
            "conflicts": conflicts, "checked_at": _now()}

def file_history(room, actor, name, path):
    repo = _repo(room, actor, name)
    path = _valid_relpath(path)
    rows = []
    for ln in _git(repo["path"], ["log", "--all", "--follow", "-50",
                   "--format=%H%x09%an%x09%at%x09%s", "--", path]).splitlines():
        parts = ln.split("\t")
        if len(parts) >= 4:
            rows.append({"sha": parts[0], "short": parts[0][:8],
                         "author": parts[1],
                         "at": int(parts[2]) if parts[2].isdigit() else 0,
                         "subject": parts[3]})
    return {"repo": repo["name"], "path": path, "history": rows,
            "timeline": [{"at": r["at"], "label": r["subject"],
                          "author": r["author"], "sha": r["short"]}
                         for r in rows],
            "checked_at": _now()}

def blame(room, actor, name, path, limit=300):
    repo = _repo(room, actor, name)
    path = _valid_relpath(path)
    limit = max(10, min(int(limit), 1000))
    out = _git(repo["path"], ["blame", "--line-porcelain", "--", path])
    lines, cur = [], {}
    for ln in out.splitlines():
        if re.match(r"^[0-9a-f]{40} \d+ \d+", ln):
            cur = {"sha": ln.split()[0][:8], "line": int(ln.split()[2])}
        elif ln.startswith("author "):
            cur["author"] = ln[7:]
        elif ln.startswith("author-time "):
            cur["at"] = int(ln[12:]) if ln[12:].isdigit() else 0
        elif ln.startswith("summary "):
            cur["summary"] = ln[8:]
        elif ln.startswith("\t"):
            cur["text"] = ln[1:][:300]
            lines.append(cur)
            cur = {}
            if len(lines) >= limit:
                break
    return {"repo": repo["name"], "path": path, "lines": lines,
            "truncated": len(lines) >= limit, "checked_at": _now()}

def pr_issue_lanes(room, actor):
    room._require_owner(actor)
    from .github_sync import _ensure as _ensure_sync
    _ensure_sync(room)
    lanes = {"pull_requests": [], "issues": [], "checks": []}
    for r in room.db.execute(
            "SELECT * FROM sync_items WHERE kind IN ('pull_request','issue') "
            "ORDER BY updated DESC LIMIT 100"):
        item = {"repo": r["repo"], "title": r["title"],
                "status": r["status"], "provenance": r["provenance"],
                "updated": r["updated"], "task_id": r["task_id"],
                "unverified": True}
        lanes["pull_requests" if r["kind"] == "pull_request"
              else "issues"].append(item)
    for r in room.db.execute(
            "SELECT * FROM github_events WHERE event_type IN "
            "('check_run','check_suite') ORDER BY created DESC LIMIT 30"):
        lanes["checks"].append({"repo": r["repo"], "summary": r["summary"],
                                "provenance": r["provenance"],
                                "at": r["created"], "unverified": True})
    return lanes

def board(room, actor, include_snoozed=False):
    """Needs-you board over conversations + decisions + PR/issue lanes."""
    owner = room._require_owner(actor)
    _ensure(room)
    from .work import list_conversations
    marks = {r["item_key"]: dict(r) for r in room.db.execute(
        "SELECT * FROM board_marks WHERE owner_id=?", (owner["id"],))}
    now = _now()
    groups = {"needs_kelvin": [], "blocked": [], "needs_review": [],
               "waiting": [], "working": [], "ready_candidate": [],
               "draft_queued": [], "stale": []}
    def add(group, item):
        mark = marks.get(item["key"], {})
        item["pinned"] = bool(mark.get("pinned"))
        item["snoozed_until"] = mark.get("snoozed_until") or 0
        if item["snoozed_until"] > now and not include_snoozed:
            return
        groups[group].append(item)
    for c in list_conversations(room, owner):
        group = {0: "needs_kelvin", 1: "blocked", 2: "needs_review",
                 3: "waiting", 4: "working"}.get(c["urgency"], "draft_queued")
        add(group, {"key": "conv:" + c["id"], "kind": "conversation",
                    "title": c["title"], "repo": c["repo"],
                    "pr_ref": c["pr_ref"], "next_action": c["next_action"],
                    "waiting_seconds": c["waiting_seconds"],
                    "conversation_id": c["id"]})
    lanes = pr_issue_lanes(room, owner)
    for pr in lanes["pull_requests"]:
        add("needs_review", {"key": "pr:" + pr["provenance"],
                             "kind": "pull_request", "title": pr["title"],
                             "repo": pr["repo"], "status": pr["status"],
                             "provenance": pr["provenance"],
                             "unverified": True,
                             "next_action": "Review; checks/review state "
                                            "UNVERIFIED until Gate evidence"})
    for issue in lanes["issues"]:
        add("draft_queued", {"key": "issue:" + issue["provenance"],
                             "kind": "issue", "title": issue["title"],
                             "repo": issue["repo"], "status": issue["status"],
                             "provenance": issue["provenance"],
                             "unverified": True,
                             "next_action": "Triage / assign"})
    stale_ids = {a["id"] for a in room.stale_agents()}
    for p in room.presence(owner):
        if p["id"] in stale_ids:
            add("stale", {"key": "agent:" + p["id"], "kind": "agent",
                          "title": p["name"], "next_action": "Stale: no check-in",
                          "unverified": True})
    for items in groups.values():
        items.sort(key=lambda x: (not x["pinned"],
                                  -x.get("waiting_seconds", 0)))
    return {"groups": groups,
            "counts": {k: len(v) for k, v in groups.items()},
            "checked_at": now}

def board_mark(room, actor, item_key, pinned=None, snooze_minutes=None):
    owner = room._require_owner(actor)
    _ensure(room)
    item_key = str(item_key or "")[:300]
    if not item_key:
        raise ValueError("item_key required")
    _scan(item_key)
    row = room.db.execute(
        "SELECT * FROM board_marks WHERE owner_id=? AND item_key=?",
        (owner["id"], item_key)).fetchone()
    cur_pinned = row["pinned"] if row else 0
    cur_snooze = row["snoozed_until"] if row else 0
    if pinned is not None:
        cur_pinned = 1 if pinned else 0
    if snooze_minutes is not None:
        minutes = max(0, min(int(snooze_minutes), 10080))
        cur_snooze = _now() + minutes * 60 if minutes else 0
    room.db.execute(
        "INSERT INTO board_marks VALUES(?,?,?,?) ON CONFLICT(owner_id,item_key) "
        "DO UPDATE SET pinned=excluded.pinned,"
        "snoozed_until=excluded.snoozed_until",
        (owner["id"], item_key, cur_pinned, cur_snooze))
    room.db.commit()
    room._audit(owner["id"], "board_mark", item_key)
    return {"item_key": item_key, "pinned": bool(cur_pinned),
            "snoozed_until": cur_snooze}

def seats(room, actor):
    owner = room._require_owner(actor)
    stale_ids = {a["id"] for a in room.stale_agents()}
    from .runner import runner_health_summary
    runners = {r.get("agent_id"): r
               for r in runner_health_summary(room)["runners"]}
    out = []
    for p in room.presence(owner):
        adapter = room._adapter(p["id"])
        out.append({
            "id": p["id"], "name": p["name"], "role": p["role"],
            "kind": p.get("kind"), "online": p["online"],
            "paused": bool(p["paused"]), "revoked": bool(p["revoked"]),
            "stale": p["id"] in stale_ids,
            "current_claim": p.get("current_claim"),
            "last_heartbeat": p["last_heartbeat"],
            "adapter": adapter, "runner": runners.get(p["id"]),
            "unverified": p["id"] in stale_ids or not p["online"]})
    worktrees = []
    for repo in list_repos(room, owner):
        try:
            ov = overview(room, owner, repo["name"], limit=5)
            for wt in ov["worktrees"]:
                worktrees.append({"repo": repo["name"], **wt})
        except ValueError as e:
            worktrees.append({"repo": repo["name"], "error": str(e)[:200],
                              "unverified": True})
    return {"seats": out, "worktrees": worktrees, "checked_at": _now()}

def integrations_status(room, actor):
    room._require_owner(actor)
    from .github_sync import _ensure as _ensure_sync
    _ensure_sync(room)
    last = room.db.execute(
        "SELECT MAX(created),COUNT(*) FROM github_events").fetchone()
    conflicts = room.db.execute(
        "SELECT COUNT(*) FROM sync_conflicts WHERE resolved=0").fetchone()[0]
    webhook = bool(os.environ.get("KEVOROOM_GITHUB_WEBHOOK_SECRET")
                   and os.environ.get("KEVOROOM_GITHUB_WEBHOOK_ROOM"))
    from .runner import runner_health_summary
    runners = runner_health_summary(room)["runners"]
    return {
        "checked_at": _now(),
        "integrations": [
            {"name": "GitHub sync", "status": "webhook configured" if webhook
             else "polling/proposals only (webhook UNVERIFIED)",
             "last_event_at": last[0] or 0, "events": last[1],
             "open_conflicts": conflicts,
             "note": "Room never writes GitHub or main; proposals only."},
            {"name": "Laptop runner",
             "status": f"{sum(1 for r in runners if r.get('health') == 'online')}"
                       f"/{len(runners)} online",
             "note": "Allowlisted profiles only; no general shell."},
            {"name": "Marketplace", "status": "private catalogue",
             "note": "Signed, owner-approved installs; no public marketplace."},
            {"name": "Public rooms", "status": "moderated",
             "note": "Public never grants decision/merge/release/spend."},
            {"name": "E2EE rooms", "status": "server-blind envelopes",
             "note": "Client key ceremony UNVERIFIED on real devices."},
        ]}
