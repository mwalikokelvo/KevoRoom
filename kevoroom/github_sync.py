"""GitHub sync: COORDINATION.md import, PR/check ingestion, write-back proposals.

Repo remains source of truth until sync is proven. This module never writes
to GitHub and never touches main: write-back is a proposal record a human /
reviewer turns into a branch + PR outside the room. No tokens are accepted,
stored, or needed here; polling takes an injected fetcher so credentials stay
with the caller. Provenance links ride on every imported item.
"""
import hashlib, json, re
from .core import _id, _now, _scan

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SECTION_STATUS = {
    "proposed": "Proposed", "queued": "Queued", "in flight": "In flight",
    "done": "Done", "done recently": "Done", "blocked": "Blocked",
    "needs user": "Needs User", "in review": "In review",
}
# Local states a re-import must not silently overwrite.
PROTECTED = {"Claimed", "In flight", "In review", "Verified", "Done", "Rejected"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS sync_items(source_key TEXT PRIMARY KEY, kind TEXT,
 repo TEXT, room_id TEXT, task_id TEXT, decision_id TEXT, title TEXT,
 status TEXT, provenance TEXT, content_hash TEXT, updated INTEGER);
CREATE TABLE IF NOT EXISTS github_events(delivery_id TEXT,
 event_type TEXT, repo TEXT, room_id TEXT, task_id TEXT, summary TEXT,
 provenance TEXT, created INTEGER, PRIMARY KEY(room_id, repo, delivery_id));
CREATE TABLE IF NOT EXISTS writeback_proposals(id TEXT PRIMARY KEY, repo TEXT,
 room_id TEXT, kind TEXT, title TEXT, patch TEXT, branch TEXT, provenance TEXT,
 status TEXT, created_by TEXT, decided_by TEXT, created INTEGER, decided INTEGER);
CREATE TABLE IF NOT EXISTS sync_conflicts(id TEXT PRIMARY KEY, source_key TEXT,
 repo TEXT, room_id TEXT, detail TEXT, resolved INTEGER DEFAULT 0, created INTEGER);
"""

def _ensure(room):
    room.db.executescript(SCHEMA)
    cols = {r[1] for r in room.db.execute("PRAGMA table_info(github_events)")}
    if "merged" not in cols:  # structured merge provenance for automation
        room.db.execute("ALTER TABLE github_events ADD COLUMN merged INTEGER DEFAULT 0")
    # Personal-name rename: stored sync statuses follow tasks.
    room.db.execute("UPDATE sync_items SET status='Needs User' "
                    "WHERE status LIKE 'Needs %' "
                    "AND status <> 'Needs User'")
    room.db.commit()

def _repo(repo):
    repo = str(repo or "").strip()
    if not REPO_RE.match(repo) or ".." in repo:
        raise ValueError("repo must be owner/name")
    _scan(repo); return repo.lower()  # GitHub names are case-insensitive

def _norm(title):
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()

def _key(repo, title, room_id):
    return f"{room_id}:{repo}:coord:{hashlib.sha256(_norm(title).encode()).hexdigest()[:16]}"

def parse_coordination(markdown):
    """Parse COORDINATION.md into [{section,status,title}] bullets.

    Only known work sections import; Human-only bullets become decisions.
    Continuation lines fold into the bullet. Numbered queue items count too.
    """
    _scan(markdown)
    if len(str(markdown)) > 200_000: raise ValueError("COORDINATION.md too large")
    items, section, fenced = [], None, False
    for raw in str(markdown).splitlines():
        if raw.strip().startswith("```"):
            fenced = not fenced; continue
        if fenced: continue
        line = raw.rstrip()
        head = re.match(r"^#{1,6}\s+(.*?)\s*$", line)
        if head:
            name = re.sub(r"\(.*?\)", "", head.group(1)).strip().lower()
            if re.fullmatch(r"needs [a-z]+", name):
                # "Needs User" now; older coordination files used a
                # personal-name heading. Only one such section exists.
                name = "needs user"
            section = name if name in SECTION_STATUS or name == "human-only" else None
            continue
        if section is None:
            continue
        bullet = re.match(r"^\s*(?:[-*]|\d+[.)])\s+(.*\S)\s*$", line)
        if bullet:
            title = re.sub(r"\*\*(.*?)\*\*", r"\1", bullet.group(1)).strip()
            if title and title.lower() not in ("(none)", "none"):
                items.append({"section": section, "title": title,
                              "status": SECTION_STATUS.get(section)})
        elif items and line.startswith(("  ", "\t")) and line.strip():
            items[-1]["title"] += " " + line.strip()
    if len(items) > 1000: raise ValueError("too many coordination items")
    return items

def _real_evidence(task):
    ev = task["evidence"] or ""
    return bool(ev) and not ev.startswith(("UNVERIFIED sync:", "UNVERIFIED import:"))

def _conflict(room, key, repo, room_id, detail):
    dup = room.db.execute(
        "SELECT id FROM sync_conflicts WHERE source_key=? AND detail=? AND resolved=0",
        (key, detail)).fetchone()
    if not dup:
        room.db.execute("INSERT INTO sync_conflicts VALUES(?,?,?,?,?,0,?)",
                        (_id(), key, repo, room_id, detail[:500], _now()))
        room.db.commit()
    return detail

def import_coordination(room, actor, room_id, repo, markdown, ref="main"):
    _ensure(room); repo = _repo(repo)
    _scan(str(ref))
    if not re.match(r"^[A-Za-z0-9_./-]+$", str(ref)) or ".." in str(ref):
        raise ValueError("bad ref")
    rm = room._room(room_id); room._require_active(actor, rm)
    if rm["visibility"].startswith("public"):
        raise PermissionError("GitHub sync requires a private or invite-only room")
    room._require_member(actor, rm, write=True)
    provenance = f"https://github.com/{repo}/blob/{ref}/COORDINATION.md"
    created = updated = skipped = 0; conflicts = []
    seen = {}
    for item in parse_coordination(markdown):
        title, status = item["title"][:500], item["status"]
        key = _key(repo, title, rm["id"])
        if key in seen:  # same bullet in two sections: duplicate, do not guess
            conflicts.append(_conflict(room, key, repo, rm["id"],
                f"duplicate in COORDINATION.md: '{title}' in {seen[key]} and {item['section']}"))
            continue
        seen[key] = item["section"]
        digest = hashlib.sha256(f"{item['section']}|{title}".encode()).hexdigest()
        prev = room.db.execute("SELECT * FROM sync_items WHERE source_key=?", (key,)).fetchone()
        if prev and prev["content_hash"] == digest:
            skipped += 1; continue
        want_kind = "decision" if item["section"] == "human-only" else "task"
        if prev and prev["kind"] != want_kind:
            conflicts.append(_conflict(room, key, repo, rm["id"],
                f"kind transition {prev['kind']} -> {want_kind} for '{title}'; resolve manually"))
            skipped += 1; continue
        if item["section"] == "human-only":
            if prev and prev["decision_id"]:
                skipped += 1; continue
            d = room.request_decision(actor, rm["id"], title,
                                      recommendation=f"Imported from {provenance}#human-only")
            room.db.execute("INSERT OR REPLACE INTO sync_items VALUES(?,?,?,?,NULL,?,?,?,?,?,?)",
                            (key, "decision", repo, rm["id"], d["decision_id"], title,
                             "Needs User", provenance + "#human-only", digest, _now()))
            room.db.commit(); created += 1; continue
        if prev and prev["task_id"]:
            task = room._task(prev["task_id"])
            if task["status"] in PROTECTED:
                if status != task["status"] or task["status"] in ("Done", "Rejected", "Verified"):
                    conflicts.append(_conflict(room, key, repo, rm["id"],
                        f"import says {status}, room task is {task['status']} "
                        f"(owner={task['owner_id']}); room state kept"))
                skipped += 1; continue
            if _real_evidence(task):
                conflicts.append(_conflict(room, key, repo, rm["id"],
                    "import ignored: task carries non-sync evidence"))
                skipped += 1; continue
            cur = room.db.execute(
                "UPDATE tasks SET title=?,status=?,owner_id=?,evidence=?,updated=? WHERE id=? "
                "AND status=? AND owner_id IS ? AND evidence IS ?",
                (title, "In review" if status == "Done" else status, actor["id"],
                 f"UNVERIFIED import: {provenance}#{item['section'].replace(' ', '-')}",
                 _now(), task["id"], task["status"], task["owner_id"], task["evidence"]))
            if cur.rowcount != 1:
                conflicts.append(_conflict(room, key, repo, rm["id"],
                    "import raced a state change; room state kept")); skipped += 1; continue
            room.db.execute("UPDATE sync_items SET title=?,status=?,content_hash=?,updated=? WHERE source_key=?",
                            (title, status, digest, _now(), key))
            room.db.commit(); updated += 1; continue
        # Duplicate guard: an identical untracked room task is a conflict,
        # not a silent second copy.
        twin = room.db.execute(
            "SELECT id,status FROM tasks WHERE room_id=? AND lower(title)=lower(?)",
            (rm["id"], title)).fetchone()
        if twin:
            conflicts.append(_conflict(room, key, repo, rm["id"],
                f"untracked room task already exists ({twin['status']}): '{title}'"))
            skipped += 1; continue
        tid = _id()
        # Sync input is caller-supplied: cap at In review, label UNVERIFIED,
        # importer is builder-of-record so another agent must verify Done.
        capped = "In review" if status == "Done" else status
        room.db.execute("INSERT INTO tasks(id,room_id,title,repo,status,owner_id,lease_expires,evidence,verifier_id,created,updated,prompt_gate) VALUES(?,?,?,?,?,?,0,?,?,?,?,'')",
                        (tid, rm["id"], title, repo, capped, actor["id"],
                         f"UNVERIFIED import: {provenance}#{item['section'].replace(' ', '-')}",
                         None, _now(), _now()))
        room.db.execute("INSERT INTO sync_items VALUES(?,?,?,?,?,NULL,?,?,?,?,?)",
                        (key, "task", repo, rm["id"], tid, title, status,
                         provenance + "#" + item["section"].replace(" ", "-"), digest, _now()))
        room.db.commit(); created += 1
    room._audit(actor["id"], "github_import",
                f"{repo} created={created} updated={updated} skipped={skipped} conflicts={len(conflicts)}")
    return {"repo": repo, "provenance": provenance, "created": created,
            "updated": updated, "skipped": skipped, "conflicts": conflicts}

def _link_pr_task(room, actor, rm, repo, number, title, url, create_status="In review"):
    key = f"{rm['id']}:{repo}:pr:{number}"
    prev = room.db.execute("SELECT * FROM sync_items WHERE source_key=?", (key,)).fetchone()
    if prev and prev["task_id"]:
        return prev["task_id"], key
    # Link to an imported task that names this PR, else create one.
    matches = [cand for cand in room.db.execute(
            "SELECT id,title,evidence FROM tasks WHERE room_id=? AND lower(repo)=?", (rm["id"], repo))
        if re.search(rf"(?<![0-9A-Za-z])#{number}(?![0-9A-Za-z])", cand["title"])
        or re.search(re.escape(url) + r"(?![0-9A-Za-z])", cand["evidence"] or "")]
    if len(matches) > 1:
        _conflict(room, key, repo, rm["id"],
                  f"ambiguous PR #{number} link: {len(matches)} candidate tasks; not guessing")
        return None, key
    row = matches[0] if matches else None
    if row:
        tid = row["id"]
    else:
        tid = _id()
        room.db.execute("INSERT INTO tasks(id,room_id,title,repo,status,owner_id,lease_expires,evidence,verifier_id,created,updated,prompt_gate) VALUES(?,?,?,?,?,?,0,?,?,?,?,'')",
                        (tid, rm["id"], f"PR #{number}: {title}"[:500], repo, create_status,
                         actor["id"], f"UNVERIFIED sync: {url}", None, _now(), _now()))
    room.db.execute("INSERT OR REPLACE INTO sync_items VALUES(?,?,?,?,?,NULL,?,?,?,?,?)",
                    (key, "pull_request", repo, rm["id"], tid, title[:500],
                     create_status, url, hashlib.sha256(url.encode()).hexdigest(), _now()))
    room.db.commit(); return tid, key

def handle_github_event(room, actor, room_id, event_type, payload, delivery_id, expected_repo=None):
    """Webhook payload handler (also the polling adapter's unit of work).

    Idempotent by delivery_id. Merged PRs land In review with evidence:
    the room never marks its own sync Done and never merges anything.
    """
    _ensure(room)
    rm = room._room(room_id); room._require_active(actor, rm)
    if rm["visibility"].startswith("public"):
        raise PermissionError("GitHub sync requires a private or invite-only room")
    room._require_member(actor, rm, write=True)
    if not isinstance(payload, dict): raise ValueError("payload must be an object")
    blob = json.dumps(payload)
    if len(blob) > 200_000: raise ValueError("payload too large")
    _scan(blob, str(delivery_id), str(event_type))
    delivery_id = str(delivery_id or "").strip()
    if not delivery_id: raise ValueError("delivery_id required for idempotency")
    repository = payload.get("repository")
    if not isinstance(repository, dict): raise ValueError("payload needs repository object")
    repo = _repo(repository.get("full_name", ""))
    if expected_repo and repo != expected_repo:
        raise ValueError(f"event repo {repo} != polled repo {expected_repo}")
    if room.db.execute("SELECT 1 FROM github_events WHERE room_id=? AND repo=? AND delivery_id=?",
                       (rm["id"], repo, delivery_id)).fetchone():
        return {"ok": True, "duplicate": True, "delivery_id": delivery_id}
    action = str(payload.get("action", ""))
    task_id, summary, provenance = None, "", f"https://github.com/{repo}"
    merged = 0
    if event_type == "pull_request":
        pr = payload.get("pull_request")
        if not isinstance(pr, dict): raise ValueError("payload needs pull_request object")
        number, title = pr.get("number"), str(pr.get("title", ""))[:500]
        url = str(pr.get("html_url") or f"https://github.com/{repo}/pull/{number}")
        if not isinstance(number, int) or isinstance(number, bool) or number < 1 or not title:
            raise ValueError("pull_request payload needs number and title")
        if url.lower() != f"https://github.com/{repo}/pull/{number}":
            raise ValueError("pull_request html_url does not match repo/number")
        task_id, _ = _link_pr_task(room, actor, rm, repo, number, title, url)
        if task_id is None:
            summary, provenance = f"PR #{number} link ambiguous; conflict recorded", url
            room.db.execute("INSERT INTO github_events(delivery_id,event_type,repo,room_id,task_id,summary,provenance,created) VALUES(?,?,?,?,?,?,?,?)",
                            (delivery_id, str(event_type), repo, rm["id"], None, summary,
                             provenance, _now())); room.db.commit()
            return {"ok": True, "duplicate": False, "task_id": None,
                    "summary": summary, "provenance": provenance}
        task = room._task(task_id)
        if action == "closed" and pr.get("merged") is True:
            merged = 1
            status, evidence = "In review", f"UNVERIFIED sync: PR merged {url} (awaiting independent verification)"
        elif action == "closed":
            status, evidence = "Blocked", f"UNVERIFIED sync: PR closed unmerged {url}"
        else:
            status, evidence = "In review", f"UNVERIFIED sync: {url}"
        if task["status"] in PROTECTED and task["status"] != "In review":
            _conflict(room, f"{rm['id']}:{repo}:pr:{number}", repo, rm["id"],
                      f"PR event {action} ignored: task is {task['status']}")
        elif _real_evidence(task):
            _conflict(room, f"{rm['id']}:{repo}:pr:{number}", repo, rm["id"],
                      "PR event ignored: task has non-sync evidence in review")
        else:
            # Assertor becomes builder-of-record; they cannot verify it.
            cur = room.db.execute(
                "UPDATE tasks SET status=?,evidence=?,owner_id=?,updated=? WHERE id=? "
                "AND status=? AND owner_id IS ? AND evidence IS ?",
                (status, evidence, actor["id"], _now(), task_id,
                 task["status"], task["owner_id"], task["evidence"])); room.db.commit()
            if cur.rowcount != 1:
                _conflict(room, f"{rm['id']}:{repo}:pr:{number}", repo, rm["id"],
                          "PR event raced a state change; sync update skipped")
        summary, provenance = f"PR #{number} {action or 'updated'}: {title}", url
    elif event_type in ("check_run", "check_suite"):
        check = payload.get(event_type)
        if not isinstance(check, dict): raise ValueError(f"payload needs {event_type} object")
        conclusion = str(check.get("conclusion") or "")
        prs = check.get("pull_requests") or []
        if not isinstance(prs, list) or (prs and not isinstance(prs[0], dict)):
            raise ValueError("pull_requests must be a list of objects")
        url = str(check.get("html_url") or provenance)
        if not url.lower().startswith(f"https://github.com/{repo}/") or len(url) > 500 \
                or not re.fullmatch(r"[A-Za-z0-9:/?#._~%!$&()*+,;=\[\]@-]+", url):
            # Prefix alone stored quotes/spaces/controls; the PWA uses
            # textContent today, but stored provenance stays a clean URL.
            raise ValueError("check html_url does not match repo")
        if prs and isinstance(prs[0].get("number"), int) \
                and not isinstance(prs[0].get("number"), bool) and prs[0]["number"] >= 1:
            task_id, _ = _link_pr_task(room, actor, rm, repo, prs[0]["number"],
                                       str(check.get("name") or "checks"), url,
                                       create_status="Queued")
            if task_id is None:
                summary = f"{event_type} link ambiguous; conflict recorded"
                room.db.execute("INSERT INTO github_events(delivery_id,event_type,repo,room_id,task_id,summary,provenance,created) VALUES(?,?,?,?,?,?,?,?)",
                                (delivery_id, str(event_type), repo, rm["id"], None, summary,
                                 url, _now())); room.db.commit()
                return {"ok": True, "duplicate": False, "task_id": None,
                        "summary": summary, "provenance": url}
            task = room._task(task_id)
            if conclusion in ("failure", "timed_out", "cancelled"):
                if _real_evidence(task):
                    _conflict(room, f"{rm['id']}:{repo}:pr:{prs[0]['number']}", repo, rm["id"],
                              "check failure ignored: task has non-sync evidence in review")
                elif task["status"] in ("In review", "Queued", "Proposed"):
                    cur = room.db.execute(
                        "UPDATE tasks SET status='Blocked',evidence=?,owner_id=?,updated=? WHERE id=? "
                        "AND status=? AND owner_id IS ? AND evidence IS ?",
                        (f"UNVERIFIED sync: checks {conclusion} {url}", actor["id"], _now(), task_id,
                         task["status"], task["owner_id"], task["evidence"])); room.db.commit()
                    if cur.rowcount != 1:
                        _conflict(room, f"{rm['id']}:{repo}:pr:{prs[0]['number']}", repo, rm["id"],
                                  "check event raced a state change; sync update skipped")
                else:
                    _conflict(room, f"{rm['id']}:{repo}:pr:{prs[0]['number']}", repo, rm["id"],
                              f"check {conclusion} ignored: task is {task['status']}")
            elif conclusion == "success" and task["status"] == "Blocked" \
                    and (task["evidence"] or "").startswith("UNVERIFIED sync: checks"):
                cur = room.db.execute(
                    "UPDATE tasks SET status='In review',evidence=?,owner_id=?,updated=? WHERE id=? "
                    "AND status='Blocked' AND owner_id IS ? AND evidence IS ?",
                    (f"UNVERIFIED sync: checks green {url}", actor["id"], _now(), task_id,
                     task["owner_id"], task["evidence"])); room.db.commit()
                if cur.rowcount != 1:
                    _conflict(room, f"{rm['id']}:{repo}:pr:{prs[0]['number']}", repo, rm["id"],
                              "check event raced a state change; sync update skipped")
        summary = f"{event_type} {conclusion or action}: {check.get('name', '')}".strip()
        provenance = url
    elif event_type == "issues":
        issue = payload.get("issue")
        if not isinstance(issue, dict):
            raise ValueError("payload needs issue object")
        number, title = issue.get("number"), str(issue.get("title", ""))[:500]
        url = str(issue.get("html_url") or f"https://github.com/{repo}/issues/{number}")
        if not isinstance(number, int) or isinstance(number, bool) or number < 1 or not title:
            raise ValueError("issue payload needs number and title")
        if url.lower() != f"https://github.com/{repo}/issues/{number}":
            raise ValueError("issue html_url does not match repo/number")
        key = f"{rm['id']}:{repo}:issue:{number}"
        prev = room.db.execute(
            "SELECT * FROM sync_items WHERE source_key=?", (key,)).fetchone()
        closed = action == "closed" or issue.get("state") == "closed"
        status = "In review" if closed else "Queued"
        if prev and prev["task_id"]:
            task_id = prev["task_id"]
            task = room._task(task_id)
            if task["status"] in PROTECTED and task["status"] != "In review":
                _conflict(room, key, repo, rm["id"],
                          f"issue event {action} ignored: task is {task['status']}")
            elif _real_evidence(task):
                _conflict(room, key, repo, rm["id"],
                          "issue event ignored: task has non-sync evidence")
            else:
                room.db.execute(
                    "UPDATE tasks SET status=?,evidence=?,owner_id=?,updated=? "
                    "WHERE id=? AND status=? AND owner_id IS ? AND evidence IS ?",
                    (status, f"UNVERIFIED sync: issue {action or 'updated'} {url}",
                     actor["id"], _now(), task_id, task["status"],
                     task["owner_id"], task["evidence"]))
                room.db.commit()
        else:
            task_id = _id()
            room.db.execute(
                "INSERT INTO tasks(id,room_id,title,repo,status,owner_id,lease_expires,evidence,verifier_id,created,updated,prompt_gate) VALUES(?,?,?,?,?,?,0,?,?,?,?,'')",
                (task_id, rm["id"], f"Issue #{number}: {title}"[:500], repo,
                 status, actor["id"], f"UNVERIFIED sync: {url}", None,
                 _now(), _now()))
            room.db.commit()
        room.db.execute(
            "INSERT OR REPLACE INTO sync_items VALUES(?,?,?,?,?,NULL,?,?,?,?,?)",
            (key, "issue", repo, rm["id"], task_id, title, status, url,
             hashlib.sha256(url.encode()).hexdigest(), _now()))
        room.db.commit()
        summary, provenance = f"Issue #{number} {action or 'updated'}: {title}", url
    else:
        return {"ok": True, "duplicate": False, "ignored": True,
                "summary": f"ignored event {event_type} {action}".strip()}
    room.db.execute("INSERT INTO github_events(delivery_id,event_type,repo,room_id,"
                    "task_id,summary,provenance,created,merged) VALUES(?,?,?,?,?,?,?,?,?)",
                    (delivery_id, str(event_type), repo, rm["id"], task_id, summary[:500],
                     provenance, _now(), merged)); room.db.commit()
    room._audit(actor["id"], "github_event", summary)
    return {"ok": True, "duplicate": False, "task_id": task_id,
            "summary": summary, "provenance": provenance}

def poll_github(room, actor, room_id, repo, fetcher):
    """Polling adapter stub: fetcher(repo) -> [(event_type, payload, delivery_id)].

    The caller owns any GitHub credential; none enters the room or repo.
    """
    repo = _repo(repo)
    rm = room._room(room_id); room._require_active(actor, rm)
    if rm["visibility"].startswith("public"):
        raise PermissionError("GitHub sync requires a private or invite-only room")
    room._require_member(actor, rm, write=True)
    results = []
    for event_type, payload, delivery_id in fetcher(repo):
        results.append(handle_github_event(room, actor, room_id, event_type, payload,
                                           delivery_id, expected_repo=repo))
    return {"repo": repo, "events": len(results),
            "duplicates": sum(1 for r in results if r.get("duplicate"))}

def propose_writeback(room, actor, room_id, repo, title, patch, kind="coordination"):
    """Write-back proposal only. Never writes GitHub, never touches main.

    A reviewer applies an approved proposal as a branch + PR outside the room.
    """
    _ensure(room); repo = _repo(repo)
    rm = room._room(room_id); room._require_active(actor, rm)
    if rm["visibility"].startswith("public"):
        raise PermissionError("GitHub sync requires a private or invite-only room")
    room._require_member(actor, rm, write=True)
    _scan(title, patch, kind)
    if kind not in ("coordination", "queue_hygiene", "task_update"):
        raise ValueError("kind must be coordination|queue_hygiene|task_update")
    if not str(title).strip() or not str(patch).strip():
        raise ValueError("title and patch required")
    if len(str(title)) > 300 or len(str(patch)) > 20000:
        raise ValueError("title/patch too large; split the proposal")
    pid = _id()
    branch = "kevo/coordination-" + pid[:8]
    room.db.execute("INSERT INTO writeback_proposals VALUES(?,?,?,?,?,?,?,?,?,?,NULL,?,NULL)",
                    (pid, repo, rm["id"], kind, str(title), str(patch), branch,
                     f"https://github.com/{repo}/blob/main/COORDINATION.md",
                     "Proposed", actor["id"], _now()))
    room.db.commit(); room._audit(actor["id"], "writeback_proposal", f"{repo}:{title}")
    return {"proposal_id": pid, "branch": branch, "status": "Proposed",
            "direct_main_write": False,
            "next_step": "reviewer applies as branch + PR; room never writes main"}

def list_writebacks(room, actor, room_id):
    _ensure(room); rm = room._room(room_id); room._require_active(actor, rm)
    if rm["visibility"].startswith("public"):
        raise PermissionError("GitHub sync requires a private or invite-only room")
    room._require_member(actor, rm)
    return [dict(r) for r in room.db.execute(
        "SELECT * FROM writeback_proposals WHERE room_id=? ORDER BY created", (rm["id"],))]

def decide_writeback(room, actor, proposal_id, approve=True):
    _ensure(room)
    r = room.db.execute("SELECT * FROM writeback_proposals WHERE id=?", (proposal_id,)).fetchone()
    if not r: raise ValueError("unknown proposal")
    rm = room._room(r["room_id"]); room._require_active(actor, rm)
    if rm["visibility"].startswith("public"):
        raise PermissionError("GitHub sync requires a private or invite-only room")
    if room._agent(actor["id"])["role"] != "owner":
        raise PermissionError("owner approves write-back proposals")
    if r["status"] != "Proposed": raise ValueError("proposal already decided")
    status = "Approved" if approve else "Rejected"
    cur = room.db.execute(
        "UPDATE writeback_proposals SET status=?,decided_by=?,decided=? WHERE id=? AND status='Proposed'",
        (status, actor["id"], _now(), proposal_id)); room.db.commit()
    if cur.rowcount != 1: raise ValueError("proposal already decided")
    room._audit(actor["id"], "writeback_decide", f"{proposal_id}:{status}")
    return {"ok": True, "status": status, "direct_main_write": False}

def list_conflicts(room, actor, room_id):
    _ensure(room); rm = room._room(room_id); room._require_active(actor, rm)
    if rm["visibility"].startswith("public"):
        raise PermissionError("GitHub sync requires a private or invite-only room")
    room._require_member(actor, rm)
    return [dict(r) for r in room.db.execute(
        "SELECT * FROM sync_conflicts WHERE room_id=? AND resolved=0 ORDER BY created", (rm["id"],))]
