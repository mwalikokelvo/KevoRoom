"""The Gate: merge queue + gated git actions + partner assists.

The user's rules are law here, in code:
- main locked: merges happen only as PR merges through the Gate queue;
  no direct main writes, no force-push anywhere, ever.
- Merge requires green checks + independent review (reviewer != author)
  with evidence links, then User approval, then serialised execution
  (one merge at a time) via a runner allowlist manifest.
- Rebase/cherry-pick create NEW branches (never rewrite a pushed/shared
  branch); stash/partial-stash and conflict patches run only in a
  runner worktree after User approval.
- AI assists are partner proposals (commit/PR text, explain, review,
  conflict proposal). Accepting one never applies it; a human/partner
  applies it as a normal branch + PR.
Original implementation; feature ideas only from studies.
"""
import json, os, re, subprocess
from pathlib import Path
from .core import _id, _now, _scan
from .gitread import _valid_ref, _valid_relpath, _repo as _git_repo
from .work import PR_REF_RE, notify_owner

KINDS = {"merge", "rebase", "cherry_pick", "stash", "partial_stash",
         "conflict_resolve"}
ASSIST_KINDS = {"commit_message", "pr_text", "explain_diff", "review",
                "conflict_proposal", "changelog"}
MAIN_BRANCHES = {"main", "master"}
# Runner allowlist profile names for Gate execution. The runner validates
# the manifest parameters and constructs argv locally; no shell, no
# caller-supplied argv, no force flags exist in any profile.
GATE_PROFILES = {
    "merge": "gate_merge_pr",
    "rebase": "gate_rebase_new_branch",
    "cherry_pick": "gate_cherry_pick_new_branch",
    "stash": "gate_stash",
    "partial_stash": "gate_partial_stash",
    "conflict_resolve": "gate_conflict_patch",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS git_proposals(id TEXT PRIMARY KEY, kind TEXT,
 repo TEXT, branch TEXT, target_branch TEXT, pr_ref TEXT DEFAULT '',
 payload TEXT DEFAULT '{}', status TEXT DEFAULT 'proposed',
 created_by TEXT, approved_by TEXT, checks_state TEXT DEFAULT 'unknown',
 review_state TEXT DEFAULT 'unknown', reviewer TEXT DEFAULT '',
 author TEXT DEFAULT '', evidence_url TEXT DEFAULT '',
 result TEXT DEFAULT '', created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS assist_requests(id TEXT PRIMARY KEY, kind TEXT,
 repo TEXT DEFAULT '', context TEXT, status TEXT DEFAULT 'open',
 created_by TEXT, answered_by TEXT, response TEXT DEFAULT '',
 created INTEGER, updated INTEGER);
"""

def _ensure(room):
    room.db.executescript(SCHEMA)
    room.db.commit()

def _proposal(room, proposal_id):
    _ensure(room)
    r = room.db.execute("SELECT * FROM git_proposals WHERE id=?",
                        (proposal_id,)).fetchone()
    if not r:
        raise ValueError("unknown git proposal")
    d = dict(r)
    d["payload"] = json.loads(d["payload"] or "{}")
    d["profile"] = GATE_PROFILES[d["kind"]]
    return d

def _never_merge(room, repo_name):
    r = room.db.execute("SELECT never_merge FROM git_repos WHERE name=?",
                        (repo_name,)).fetchone()
    return set(json.loads(r[0] or "[]")) if r else set()

def create_proposal(room, actor, kind, repo, branch, target_branch="main",
                    pr_ref="", payload=None, author=""):
    _ensure(room)
    room._require_active(actor)
    if kind not in KINDS:
        raise ValueError("kind must be " + "|".join(sorted(KINDS)))
    # Repo must be registered (owner-registered read-only side).
    room.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                    "AND name='git_repos'").fetchone()
    from .gitread import _ensure as _ensure_git
    _ensure_git(room)
    if not room.db.execute("SELECT 1 FROM git_repos WHERE name=?",
                           (repo,)).fetchone():
        raise ValueError("repo is not registered in Lanes")
    branch = _valid_ref(branch)
    target_branch = _valid_ref(target_branch)
    if branch in MAIN_BRANCHES:
        raise ValueError("proposals never operate on main directly")
    if kind == "merge":
        if target_branch not in MAIN_BRANCHES:
            raise ValueError("Gate merges target main via PR only")
        if branch in _never_merge(room, repo):
            raise PermissionError(f"branch {branch} is marked NEVER MERGE")
        if not PR_REF_RE.match(str(pr_ref or "")):
            raise ValueError("merge proposals need pr_ref owner/repo#123")
    elif target_branch in MAIN_BRANCHES and kind in ("rebase", "cherry_pick"):
        # Rebasing/cherry-picking ONTO main as a base is fine; the result
        # is a new branch. Writing to main is what is forbidden.
        pass
    payload = payload or {}
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    _scan(json.dumps(payload), str(author or ""))
    if kind == "cherry_pick":
        commits = payload.get("commits") or []
        if not isinstance(commits, list) or not commits or len(commits) > 50:
            raise ValueError("cherry_pick needs payload.commits (1-50 SHAs)")
        for c in commits:
            if not re.match(r"^[0-9a-fA-F]{4,64}$", str(c)):
                raise ValueError("cherry_pick commits must be SHAs")
    if kind == "partial_stash":
        files = payload.get("files") or []
        if not isinstance(files, list) or not files or len(files) > 100:
            raise ValueError("partial_stash needs payload.files (1-100 paths)")
        payload["files"] = [_valid_relpath(f) for f in files]
    if kind == "conflict_resolve":
        patch = str(payload.get("patch") or "")
        if not patch or len(patch) > 60000:
            raise ValueError("conflict_resolve needs payload.patch (max 60k)")
        _scan(patch)
    if kind == "stash":
        payload["message"] = str(payload.get("message") or "kevo-room stash")[:200]
        _scan(payload["message"])
    pid = _id()
    room.db.execute(
        "INSERT INTO git_proposals(id,kind,repo,branch,target_branch,pr_ref,"
        "payload,status,created_by,author,created,updated) "
        "VALUES(?,?,?,?,?,?,?,'proposed',?,?,?,?)",
        (pid, kind, repo, branch, target_branch, str(pr_ref or ""),
         json.dumps(payload), actor["id"], str(author or "")[:100],
         _now(), _now()))
    room.db.commit()
    room._audit(actor["id"], "git_proposal", f"{kind}:{repo}:{branch}")
    notify_owner(room, "git_proposal",
                 f"Gate proposal: {kind} {branch}",
                 f"{repo} -> {target_branch}. Needs User approval.", pid)
    return _proposal(room, pid)

def record_evidence(room, actor, proposal_id, checks_state=None,
                    review_state=None, reviewer=None, evidence_url=None):
    """Partner/sync records CI + review evidence. Assertions without an
    evidence link are refused; self-review never counts."""
    room._require_active(actor)
    p = _proposal(room, proposal_id)
    if p["status"] not in ("proposed", "approved", "queued"):
        raise ValueError("evidence can only be recorded before execution")
    checks = checks_state or p["checks_state"]
    review = review_state or p["review_state"]
    if checks not in ("green", "red", "pending", "unknown"):
        raise ValueError("checks_state must be green|red|pending|unknown")
    if review not in ("approved", "changes_requested", "pending", "unknown"):
        raise ValueError("review_state must be approved|changes_requested|pending|unknown")
    reviewer = str(reviewer if reviewer is not None else p["reviewer"])[:100]
    url = str(evidence_url if evidence_url is not None
              else p["evidence_url"])[:500]
    if (checks == "green" or review == "approved") and not url.startswith(
            "https://github.com/"):
        raise ValueError("green/approved evidence needs a github.com evidence link")
    if review == "approved":
        if not reviewer:
            raise ValueError("approved review needs a reviewer name")
        if p["author"] and reviewer.lower() == p["author"].lower():
            raise PermissionError("reviewer cannot be the author (independent review)")
    _scan(reviewer, url)
    room.db.execute(
        "UPDATE git_proposals SET checks_state=?,review_state=?,reviewer=?,"
        "evidence_url=?,updated=? WHERE id=?",
        (checks, review, reviewer, url, _now(), proposal_id))
    room.db.commit()
    room._audit(actor["id"], "gate_evidence",
                f"{proposal_id}:checks={checks},review={review}")
    return _proposal(room, proposal_id)

def approve_proposal(room, actor, proposal_id, approve=True):
    owner = room._require_owner(actor)
    p = _proposal(room, proposal_id)
    if p["status"] != "proposed":
        raise ValueError("only a proposed Gate item can be decided")
    if not approve:
        room.db.execute(
            "UPDATE git_proposals SET status='rejected',approved_by=?,updated=? "
            "WHERE id=? AND status='proposed'",
            (owner["id"], _now(), proposal_id))
        room.db.commit()
        room._audit(owner["id"], "gate_reject", proposal_id)
        return _proposal(room, proposal_id)
    if p["kind"] == "merge":
        if p["branch"] in _never_merge(room, p["repo"]):
            raise PermissionError("branch is marked NEVER MERGE")
        if p["checks_state"] != "green":
            raise PermissionError(
                f"Gate blocked: checks are {p['checks_state']}, not green")
        if p["review_state"] != "approved":
            raise PermissionError(
                f"Gate blocked: review is {p['review_state']}, not approved")
        if p["author"] and p["reviewer"].lower() == p["author"].lower():
            raise PermissionError("Gate blocked: reviewer is the author")
        if not p["evidence_url"].startswith("https://github.com/"):
            raise PermissionError("Gate blocked: no evidence link")
        status = "queued"  # merge queue serialises execution
    else:
        status = "approved"
    cur = room.db.execute(
        "UPDATE git_proposals SET status=?,approved_by=?,updated=? "
        "WHERE id=? AND status='proposed'",
        (status, owner["id"], _now(), proposal_id))
    room.db.commit()
    if cur.rowcount != 1:
        raise ValueError("proposal state changed; not approved")
    room._audit(owner["id"], "gate_approve", f"{proposal_id}:{status}")
    return _proposal(room, proposal_id)

def list_proposals(room, actor, status=None):
    room._require_owner(actor)
    _ensure(room)
    rows = room.db.execute(
        "SELECT * FROM git_proposals ORDER BY created").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["payload"] = json.loads(d["payload"] or "{}")
        d["profile"] = GATE_PROFILES[d["kind"]]
        if status is None or d["status"] == status:
            out.append(d)
    return out

def gate_queue(room, actor):
    room._require_owner(actor)
    proposals = list_proposals(room, actor)
    return {
        "queued": [p for p in proposals if p["status"] == "queued"],
        "executing": [p for p in proposals if p["status"] == "executing"],
        "approved": [p for p in proposals if p["status"] == "approved"],
        "proposed": [p for p in proposals if p["status"] == "proposed"],
        "one_merge_at_a_time": True, "force_push": False,
        "checked_at": _now()}

def claim_next(room, actor):
    """Runner claims the head of the merge queue (or an approved git
    action). Serialised: while anything is executing, nothing else
    claims. Returns an execution manifest for the runner allowlist."""
    room._require_active(actor)
    _ensure(room)
    with room.lock:
        executing = room.db.execute(
            "SELECT id FROM git_proposals WHERE status='executing'").fetchone()
        if executing:
            return {"claimed": None,
                    "reason": "another Gate action is executing; "
                              "one at a time"}
        row = room.db.execute(
            "SELECT * FROM git_proposals WHERE status IN ('queued','approved') "
            "ORDER BY CASE status WHEN 'queued' THEN 0 ELSE 1 END, created "
            "LIMIT 1").fetchone()
        if not row:
            return {"claimed": None, "reason": "Gate queue is empty"}
        cur = room.db.execute(
            "UPDATE git_proposals SET status='executing',updated=? "
            "WHERE id=? AND status=?", (_now(), row["id"], row["status"]))
        room.db.commit()
        if cur.rowcount != 1:
            return {"claimed": None, "reason": "queue race; try again"}
    p = _proposal(room, row["id"])
    room._audit(actor["id"], "gate_claim", p["id"])
    return {"claimed": p["id"], "kind": p["kind"], "repo": p["repo"],
            "branch": p["branch"], "target_branch": p["target_branch"],
            "pr_ref": p["pr_ref"], "payload": p["payload"],
            "profile": p["profile"], "force_push": False,
            "direct_main_write": False,
            "note": "Execute only via runner allowlist profile; "
                    "report finish with evidence."}

def finish_proposal(room, actor, proposal_id, ok=True, result=""):
    room._require_active(actor)
    p = _proposal(room, proposal_id)
    if p["status"] != "executing":
        raise ValueError("only an executing Gate item can finish")
    _scan(result)
    status = "done" if ok else "failed"
    cur = room.db.execute(
        "UPDATE git_proposals SET status=?,result=?,updated=? "
        "WHERE id=? AND status='executing'",
        (status, str(result or "")[:1000], _now(), proposal_id))
    room.db.commit()
    if cur.rowcount != 1:
        raise ValueError("proposal state changed")
    room._audit(actor["id"], "gate_finish", f"{proposal_id}:{status}")
    notify_owner(room, "gate_" + status,
                 f"Gate {p['kind']} {status}: {p['branch']}",
                 str(result or "")[:300], proposal_id)
    return _proposal(room, proposal_id)

# -- local runner-side execution (allowlist argv construction) ---------------

def _run_argv(argv, cwd, timeout=300):
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    # Identity: host config wins; otherwise a clearly-labelled Gate
    # identity so rebase/cherry-pick never fail (or impersonate the user).
    env.setdefault("GIT_AUTHOR_NAME", "Kevo Room Gate")
    env.setdefault("GIT_AUTHOR_EMAIL", "gate@localhost")
    env.setdefault("GIT_COMMITTER_NAME", "Kevo Room Gate")
    env.setdefault("GIT_COMMITTER_EMAIL", "gate@localhost")
    proc = subprocess.run(argv, cwd=str(cwd), shell=False, env=env,
                          capture_output=True, text=True, timeout=timeout)
    out = ((proc.stdout or "") + (proc.stderr or ""))[:20000]
    if proc.returncode != 0:
        raise ValueError(f"{' '.join(argv[:3])} failed: {out[:500]}")
    return out

def execute_local(manifest, repo_path, push=True, run_argv=None):
    """Runner-side executor for an approved Gate manifest.

    Constructs allowlisted argv locally from validated manifest fields.
    No shell, no force flags, no direct main writes: rebase/cherry-pick
    land on a NEW branch; merge goes through the PR; conflict patches
    are applied uncommitted for author review.
    """
    run = run_argv or _run_argv
    kind = manifest["kind"]
    branch = _valid_ref(manifest["branch"])
    target = _valid_ref(manifest["target_branch"])
    if branch in MAIN_BRANCHES:
        raise PermissionError("Gate never operates on main directly")
    payload = manifest.get("payload") or {}
    path = Path(repo_path)
    if not path.is_dir():
        raise ValueError("repo path does not exist on runner host")
    if kind == "merge":
        pr_ref = str(manifest.get("pr_ref") or "")
        if not PR_REF_RE.match(pr_ref):
            raise ValueError("merge needs pr_ref owner/repo#123")
        number = pr_ref.rsplit("#", 1)[1]
        # PR merge only: no --admin, no force, branch deletion left to GitHub.
        out = run(["gh", "pr", "merge", number, "--merge"], path)
        return {"ok": True, "result": f"PR #{number} merged via Gate. {out[:300]}"}
    if kind in ("rebase", "cherry_pick"):
        new_branch = f"kevo/gate-{kind.replace('_', '-')}-{manifest['claimed'][:8]}"
        # Rebase: new branch from the source branch, replay onto target.
        # Cherry-pick: new branch from the target, pick commits onto it.
        base = branch if kind == "rebase" else target
        run(["git", "checkout", "-b", new_branch, base], path)
        try:
            if kind == "rebase":
                run(["git", "rebase", target], path)
            else:
                commits = payload.get("commits") or []
                for c in commits:
                    if not re.match(r"^[0-9a-fA-F]{4,64}$", str(c)):
                        raise ValueError("bad cherry-pick SHA")
                run(["git", "cherry-pick", *[str(c) for c in commits]], path)
        except Exception:
            # Leave the worktree clean and the original branch untouched.
            try:
                run(["git", "rebase", "--abort"], path)
            except Exception:
                pass
            try:
                run(["git", "cherry-pick", "--abort"], path)
            except Exception:
                pass
            run(["git", "checkout", branch], path)
            run(["git", "branch", "-D", new_branch], path)
            raise
        result = f"New branch {new_branch} ready for PR into {target}."
        if push:
            # New ref only; a non-force push cannot rewrite history.
            run(["git", "push", "-u", "origin", new_branch], path)
            result += " Pushed (new branch, no force)."
        return {"ok": True, "result": result, "new_branch": new_branch}
    if kind in ("stash", "partial_stash"):
        current = run(["git", "branch", "--show-current"], path).strip()
        if current in MAIN_BRANCHES:
            raise PermissionError("Gate stash refuses to run on main")
        if current != branch:
            raise PermissionError(
                f"worktree is on {current}, proposal branch is {branch}")
        argv = ["git", "stash", "push", "-m",
                str(payload.get("message") or "kevo-room stash")[:200]]
        if kind == "partial_stash":
            files = [_valid_relpath(f) for f in (payload.get("files") or [])]
            if not files:
                raise ValueError("partial_stash needs files")
            argv += ["--", *files]
        out = run(argv, path)
        return {"ok": True, "result": "Stashed. " + out[:300]}
    if kind == "conflict_resolve":
        current = run(["git", "branch", "--show-current"], path).strip()
        if current in MAIN_BRANCHES:
            raise PermissionError("conflict patch refuses to run on main")
        patch = str(payload.get("patch") or "")
        if not patch or len(patch) > 60000:
            raise ValueError("conflict patch missing/too large")
        patch_file = path / ".kevo-gate-conflict.patch"
        try:
            # O_EXCL: a pre-planted symlink (dangling or not) or stale
            # file at this fixed name is refused, never written through.
            fd = os.open(patch_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                         0o600)
        except FileExistsError as exc:
            raise ValueError(
                ".kevo-gate-conflict.patch already exists in the "
                "worktree; remove it and retry") from exc
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(patch)
        try:
            run(["git", "apply", "--check", str(patch_file.name)], path)
            run(["git", "apply", str(patch_file.name)], path)
        finally:
            patch_file.unlink(missing_ok=True)
        return {"ok": True,
                "result": "Conflict patch applied UNCOMMITTED for author "
                          "review; nothing committed or pushed."}
    raise ValueError(f"unknown Gate kind {kind}")

# -- partner assists (proposals only, never blind-applied) -------------------

def create_assist(room, actor, kind, context, repo=""):
    room._require_active(actor)
    _ensure(room)
    if kind not in ASSIST_KINDS:
        raise ValueError("assist kind must be " + "|".join(sorted(ASSIST_KINDS)))
    context = str(context or "")
    if not context.strip() or len(context) > 20000:
        raise ValueError("assist context required (max 20000 chars)")
    _scan(context, str(repo or ""))
    aid = _id()
    room.db.execute(
        "INSERT INTO assist_requests(id,kind,repo,context,created_by,created,"
        "updated) VALUES(?,?,?,?,?,?,?)",
        (aid, kind, str(repo or "")[:100], context, actor["id"],
         _now(), _now()))
    room.db.commit()
    room._audit(actor["id"], "assist_request", kind)
    return {"id": aid, "kind": kind, "status": "open",
            "note": "A partner answers; accepting never applies anything."}

def list_assists(room, actor):
    _ensure(room)
    fresh = room._agent(actor["id"])
    if fresh["role"] != "owner":
        room._require_active(actor)  # owner dashboard works while paused
    rows = room.db.execute(
        "SELECT * FROM assist_requests ORDER BY created DESC LIMIT 100")
    out = []
    for r in rows:
        d = dict(r)
        if fresh["role"] != "owner" and d["created_by"] != actor["id"] \
                and d["status"] != "open":
            continue
        out.append(d)
    return out

def answer_assist(room, actor, assist_id, response):
    room._require_active(actor)
    _ensure(room)
    r = room.db.execute("SELECT * FROM assist_requests WHERE id=?",
                        (assist_id,)).fetchone()
    if not r:
        raise ValueError("unknown assist request")
    if r["status"] != "open":
        raise ValueError("assist already answered/decided")
    if r["created_by"] == actor["id"] and room._agent(actor["id"])["role"] != "owner":
        raise PermissionError("requester cannot answer their own assist")
    response = str(response or "")
    if not response.strip() or len(response) > 20000:
        raise ValueError("assist response required (max 20000 chars)")
    _scan(response)
    cur = room.db.execute(
        "UPDATE assist_requests SET status='answered',answered_by=?,"
        "response=?,updated=? WHERE id=? AND status='open'",
        (actor["id"], response, _now(), assist_id))
    room.db.commit()
    if cur.rowcount != 1:
        raise ValueError("assist state changed")
    room._audit(actor["id"], "assist_answer", r["kind"])
    return {"id": assist_id, "status": "answered",
            "note": "Proposal only. Nothing was applied."}

def decide_assist(room, actor, assist_id, accept=True):
    owner = room._require_owner(actor)
    _ensure(room)
    r = room.db.execute("SELECT * FROM assist_requests WHERE id=?",
                        (assist_id,)).fetchone()
    if not r:
        raise ValueError("unknown assist request")
    if r["status"] != "answered":
        raise ValueError("only an answered assist can be decided")
    status = "accepted" if accept else "rejected"
    cur = room.db.execute(
        "UPDATE assist_requests SET status=?,updated=? WHERE id=? "
        "AND status='answered'", (status, _now(), assist_id))
    room.db.commit()
    if cur.rowcount != 1:
        raise ValueError("assist state changed")
    room._audit(owner["id"], "assist_decide", f"{assist_id}:{status}")
    return {"id": assist_id, "status": status, "applied": False,
            "next_step": "Apply manually as a normal branch + PR; "
                         "the Gate never blind-applies assist output."}
