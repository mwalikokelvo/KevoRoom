"""Automation recipes + visual-builder foundation.

Owner-only. Triggers are evaluated by scanning room state (never by trusting
a caller-supplied event), actions are allowlisted to queue_task /
post_digest / notify_needs_user, and automation can never approve, merge,
release, or spend. Every run is audited; dry-run writes no task/message.
"""
import hashlib, json, re
from .core import _id, _now, _scan

TRIGGERS = {"pr_merged", "blocker_stale", "decision_approved", "schedule"}
ACTIONS = {"queue_task", "post_digest", "notify_needs_user"}
FORBIDDEN = ("approve", "merge", "release", "spend", "pay", "decide", "verify")
PLACEHOLDERS = {"repo", "task", "decision", "recipe", "room"}
# Failure drills: a failed event backs off, then dies named -- it
# never retries every tick forever or starves the events behind it.
FAILURE_BACKOFF = (300, 1800, 7200)  # after failure 1, 2, 3; 4th = dead

SCHEMA = """
CREATE TABLE IF NOT EXISTS automation_recipes(id TEXT PRIMARY KEY, name TEXT UNIQUE,
 room_id TEXT, trigger TEXT, trigger_config TEXT, action TEXT, action_config TEXT,
 enabled INTEGER DEFAULT 0, version INTEGER DEFAULT 1, rate_limit INTEGER DEFAULT 12,
 created_by TEXT, created INTEGER, updated INTEGER, last_run INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS automation_versions(recipe_id TEXT, version INTEGER,
 snapshot TEXT, created_by TEXT, created INTEGER, PRIMARY KEY(recipe_id, version));
CREATE TABLE IF NOT EXISTS automation_runs(id TEXT PRIMARY KEY, recipe_id TEXT,
 recipe_version INTEGER, trigger TEXT, event_key TEXT, dry_run INTEGER DEFAULT 0,
 status TEXT, detail TEXT, created INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS idx_automation_event
 ON automation_runs(recipe_id, event_key) WHERE dry_run=0 AND status='done';
"""

def normalise_action(action):
    """Old installs/clients used a personal-name form of the notify
    action. It is the only notify_needs_* action, so map by shape;
    the old string is never written in this repo again."""
    if isinstance(action, str) and re.fullmatch(r"notify_needs_[a-z]+", action):
        return "notify_needs_user"
    return action

def _ensure(room):
    room.db.executescript(SCHEMA)
    room.db.execute(
        "UPDATE automation_recipes SET action='notify_needs_user' "
        "WHERE action LIKE 'notify_needs_%' "
        "AND action <> 'notify_needs_user'")
    # Version snapshots are JSON; rollback must not resurrect the
    # old action name into a live recipe.
    for recipe_id, version, snapshot in room.db.execute(
            "SELECT recipe_id, version, snapshot FROM automation_versions "
            "WHERE snapshot LIKE '%notify_needs_%'").fetchall():
        try:
            data = json.loads(snapshot)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("action") not in (
                None, "notify_needs_user"):
            data["action"] = normalise_action(data["action"])
            room.db.execute(
                "UPDATE automation_versions SET snapshot=? "
                "WHERE recipe_id=? AND version=?",
                (json.dumps(data), recipe_id, version))
    room.db.commit()

def _owner(room, actor):
    agent = room._agent(actor["id"])
    if agent["revoked"] or agent["role"] != "owner":
        raise PermissionError("automation is owner only")
    return agent

def _int(value, lo, hi, field):
    if isinstance(value, bool): raise ValueError(f"{field} must be an integer")
    try: value = int(value)
    except (TypeError, ValueError): raise ValueError(f"{field} must be an integer")
    if not lo <= value <= hi: raise ValueError(f"{field} must be {lo}..{hi}")
    return value

def _text(value, field, limit=500):
    value = str(value or "").strip()
    if not value or len(value) > limit: raise ValueError(f"{field} required (max {limit})")
    _scan(value)
    for ph in re.findall(r"\{([a-z_]+)\}", value):
        if ph not in PLACEHOLDERS: raise ValueError(f"unknown placeholder {{{ph}}}")
    return value

def validate_recipe(room, actor, recipe):
    """Strict recipe format. Returns normalised dict; raises on anything
    outside the allowlists, including approve/merge/release/spend actions."""
    if not isinstance(recipe, dict): raise ValueError("recipe must be an object")
    if set(recipe) - {"name", "room", "trigger", "trigger_config", "action",
                      "action_config", "rate_limit_per_hour", "enabled"}:
        raise ValueError("recipe has unexpected fields")
    name = _text(recipe.get("name"), "name", 120)
    trigger = recipe.get("trigger")
    action = normalise_action(recipe.get("action"))
    if trigger not in TRIGGERS: raise ValueError(f"trigger must be one of {sorted(TRIGGERS)}")
    if action not in ACTIONS:
        raise ValueError("action not allowlisted; automation can never approve/merge/release/spend")
    tc, ac = recipe.get("trigger_config") or {}, recipe.get("action_config") or {}
    if not isinstance(tc, dict) or not isinstance(ac, dict):
        raise ValueError("trigger_config/action_config must be objects")
    if trigger == "schedule":
        if set(tc) - {"interval_minutes"}: raise ValueError("schedule config: interval_minutes only")
        tc = {"interval_minutes": _int(tc.get("interval_minutes", 60), 15, 10080, "interval_minutes")}
    elif trigger == "blocker_stale":
        if set(tc) - {"stale_hours"}: raise ValueError("blocker_stale config: stale_hours only")
        tc = {"stale_hours": _int(tc.get("stale_hours", 24), 1, 720, "stale_hours")}
    elif trigger == "pr_merged":
        if set(tc) - {"repo"}: raise ValueError("pr_merged config: repo only")
        repo = str(tc.get("repo") or "").strip().lower()
        if repo and (".." in repo or not re.match(r"^[a-z0-9_.-]+/[a-z0-9_.-]+$", repo)):
            raise ValueError("repo must be owner/name")
        _scan(repo); tc = {"repo": repo} if repo else {}
    else:
        if tc: raise ValueError("decision_approved takes no trigger_config")
    if set(ac) - {"title", "repo"}: raise ValueError("action_config: title/repo only")
    default_title = {"queue_task": "Follow up: {task}",
                     "post_digest": "Digest from {recipe}",
                     "notify_needs_user": "Needs User: {recipe}"}[action]
    repo = str(ac.get("repo") or "").strip()
    ac = {"title": _text(ac.get("title") or default_title, "title")}
    if repo:
        if ".." in repo or not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", repo):
            raise ValueError("action repo must be owner/name")
        _scan(repo); ac["repo"] = repo
    rm = room._room(recipe.get("room") or "")
    if rm["visibility"].startswith("public"):
        raise PermissionError("automation rooms are private/invite-only, never public")
    if rm["e2ee"]:
        raise PermissionError("automation cannot post plaintext into an E2EE room")
    if not room._is_member(rm["id"], actor["id"]):
        raise PermissionError("owner must be a member of the recipe room")
    return {"name": name, "room_id": rm["id"], "room": rm["name"], "trigger": trigger,
            "trigger_config": tc, "action": action, "action_config": ac,
            "rate_limit_per_hour": _int(recipe.get("rate_limit_per_hour", 12), 1, 60,
                                        "rate_limit_per_hour"),
            "enabled": bool(recipe.get("enabled", False))}

def _snapshot(r):
    d = {k: r[k] for k in ("name", "room_id", "trigger", "action", "enabled", "rate_limit")}
    d["trigger_config"] = json.loads(r["trigger_config"])
    d["action_config"] = json.loads(r["action_config"])
    return d

def _public(r):
    d = dict(r)
    d["trigger_config"] = json.loads(d["trigger_config"])
    d["action_config"] = json.loads(d["action_config"])
    d["enabled"] = bool(d["enabled"]); return d

def _recipe(room, recipe_id):
    r = room.db.execute("SELECT * FROM automation_recipes WHERE id=? OR name=?",
                        (recipe_id, recipe_id)).fetchone()
    if not r: raise ValueError("unknown recipe")
    return dict(r)

def create_recipe(room, actor, recipe):
    _ensure(room); _owner(room, actor)
    v = validate_recipe(room, actor, recipe)
    if room.db.execute("SELECT 1 FROM automation_recipes WHERE name=?", (v["name"],)).fetchone():
        raise ValueError("recipe name already exists")
    rid, now = _id(), _now()
    room.db.execute("INSERT INTO automation_recipes VALUES(?,?,?,?,?,?,?,?,1,?,?,?,?,0)",
                    (rid, v["name"], v["room_id"], v["trigger"], json.dumps(v["trigger_config"]),
                     v["action"], json.dumps(v["action_config"]), 1 if v["enabled"] else 0,
                     v["rate_limit_per_hour"], actor["id"], now, now))
    room.db.commit()
    room.db.execute("INSERT INTO automation_versions VALUES(?,1,?,?,?)",
                    (rid, json.dumps(_snapshot(_recipe(room, rid))), actor["id"], now))
    room.db.commit(); room._audit(actor["id"], "automation_create", v["name"])
    return _public(_recipe(room, rid))

def update_recipe(room, actor, recipe_id, recipe):
    """New version; previous snapshot kept for rollback."""
    _ensure(room); _owner(room, actor); old = _recipe(room, recipe_id)
    v = validate_recipe(room, actor, recipe)
    if room.db.execute("SELECT 1 FROM automation_recipes WHERE name=? AND id!=?",
                       (v["name"], old["id"])).fetchone():
        raise ValueError("recipe name already exists")
    version = old["version"] + 1
    room.db.execute(
        "UPDATE automation_recipes SET name=?,room_id=?,trigger=?,trigger_config=?,"
        "action=?,action_config=?,enabled=?,version=?,rate_limit=?,updated=? WHERE id=?",
        (v["name"], v["room_id"], v["trigger"], json.dumps(v["trigger_config"]),
         v["action"], json.dumps(v["action_config"]), 1 if v["enabled"] else 0,
         version, v["rate_limit_per_hour"], _now(), old["id"]))
    room.db.execute("INSERT INTO automation_versions VALUES(?,?,?,?,?)",
                    (old["id"], version, json.dumps(_snapshot(_recipe(room, old["id"]))),
                     actor["id"], _now()))
    room.db.commit(); room._audit(actor["id"], "automation_update", f"{v['name']}:v{version}")
    return _public(_recipe(room, old["id"]))

def rollback_recipe(room, actor, recipe_id, version):
    _ensure(room); _owner(room, actor); cur = _recipe(room, recipe_id)
    version = _int(version, 1, cur["version"], "version")
    row = room.db.execute("SELECT snapshot FROM automation_versions WHERE recipe_id=? AND version=?",
                          (cur["id"], version)).fetchone()
    if not row: raise ValueError("unknown recipe version")
    snap = json.loads(row[0])
    # Re-validate the snapshot against current room state before restoring.
    v = validate_recipe(room, actor, {
        "name": snap["name"], "room": snap["room_id"], "trigger": snap["trigger"],
        "trigger_config": snap["trigger_config"], "action": snap["action"],
        "action_config": snap["action_config"],
        "rate_limit_per_hour": snap["rate_limit"], "enabled": snap["enabled"]})
    if room.db.execute("SELECT 1 FROM automation_recipes WHERE name=? AND id!=?",
                       (v["name"], cur["id"])).fetchone():
        raise ValueError("recipe name already exists")
    new_version = cur["version"] + 1
    room.db.execute(
        "UPDATE automation_recipes SET name=?,room_id=?,trigger=?,trigger_config=?,"
        "action=?,action_config=?,enabled=?,version=?,rate_limit=?,updated=? WHERE id=?",
        (v["name"], v["room_id"], v["trigger"], json.dumps(v["trigger_config"]),
         v["action"], json.dumps(v["action_config"]), 1 if v["enabled"] else 0,
         new_version, v["rate_limit_per_hour"], _now(), cur["id"]))
    room.db.execute("INSERT INTO automation_versions VALUES(?,?,?,?,?)",
                    (cur["id"], new_version, json.dumps(_snapshot(_recipe(room, cur["id"]))),
                     actor["id"], _now()))
    room.db.commit()
    room._audit(actor["id"], "automation_rollback", f"{v['name']}:v{version}->v{new_version}")
    return _public(_recipe(room, cur["id"]))

def set_recipe_enabled(room, actor, recipe_id, enabled=True):
    _ensure(room); _owner(room, actor); r = _recipe(room, recipe_id)
    room.db.execute("UPDATE automation_recipes SET enabled=?,updated=? WHERE id=?",
                    (1 if enabled else 0, _now(), r["id"])); room.db.commit()
    room._audit(actor["id"], "automation_enable" if enabled else "automation_disable", r["name"])
    return _public(_recipe(room, r["id"]))

def list_recipes(room, actor):
    _ensure(room); _owner(room, actor)
    out = []
    for r in room.db.execute("SELECT * FROM automation_recipes ORDER BY created"):
        d = _public(dict(r))
        d["versions"] = [v[0] for v in room.db.execute(
            "SELECT version FROM automation_versions WHERE recipe_id=? ORDER BY version", (d["id"],))]
        d["recent_runs"] = [dict(x) for x in room.db.execute(
            "SELECT trigger,event_key,dry_run,status,detail,created FROM automation_runs "
            "WHERE recipe_id=? ORDER BY created DESC LIMIT 5", (d["id"],))]
        out.append(d)
    return out

def _events(room, r, now=None):
    """Yield (event_key, context) from current state, lazily and without a
    pre-filter LIMIT: done/repo filtering happens as we scan, so no number
    of historical events can stall newer ones. Idempotent by key."""
    tc, now = json.loads(r["trigger_config"]), _now() if now is None else int(now)
    if r["trigger"] == "schedule":
        yield (f"schedule:{now // (tc['interval_minutes'] * 60)}", {})
        return
    if r["trigger"] == "blocker_stale":
        cutoff = now - tc["stale_hours"] * 3600
        for t in room.db.execute(
                "SELECT * FROM tasks WHERE room_id=? AND status='Blocked' AND updated<=? "
                "ORDER BY updated", (r["room_id"], cutoff)):
            yield (f"blocker:{t['id']}:{t['updated']}",
                   {"task": t["title"], "repo": t["repo"] or ""})
        return
    if r["trigger"] == "decision_approved":
        for d in room.db.execute(
                "SELECT * FROM decisions WHERE room_id=? AND outcome='Approved' "
                "AND decided IS NOT NULL ORDER BY decided", (r["room_id"],)):
            yield (f"decision:{d['id']}", {"decision": d["question"], "task": d["question"]})
        return
    # pr_merged: structured GitHub-sync provenance only (merged flag set by
    # handle_github_event from a validated payload), never evidence free text
    # a builder could copy. Webhook signature verification is still
    # UNVERIFIED, so ingestion remains a trust boundary (see AUTOMATION.md).
    # Keyed by PR identity, so redelivery under a new delivery_id dedupes.
    from .github_sync import _ensure as _ensure_github; _ensure_github(room)
    for e in room.db.execute(
            "SELECT e.*,t.title AS task_title FROM github_events e "
            "LEFT JOIN tasks t ON t.id=e.task_id "
            "WHERE e.room_id=? AND e.merged=1 ORDER BY e.created", (r["room_id"],)):
        if tc.get("repo") and e["repo"].lower() != tc["repo"]:
            continue
        m = re.search(r"/pull/(\d+)$", e["provenance"] or "")
        pr_key = m.group(1) if m else e["delivery_id"]
        yield (f"pr_merged:{e['repo']}:{pr_key}",
               {"task": e["task_title"] or e["summary"], "repo": e["repo"]})

def _render(template, ctx, r, room_name):
    values = {"repo": "", "task": "", "decision": "", "recipe": r["name"], "room": room_name}
    values.update({k: str(v)[:300] for k, v in ctx.items() if k in values})
    out = template
    for k, v in values.items(): out = out.replace("{" + k + "}", v)
    return re.sub(r"\s+", " ", out).strip()[:500]

def _act(room, actor, r, ctx):
    rm = room._room(r["room_id"]); ac = json.loads(r["action_config"])
    title = _render(ac["title"], ctx, r, rm["name"]); _scan(title)
    if r["action"] == "queue_task":
        # Owner-approved recipe is the interview; trigger state is research.
        return room.create_task(actor, rm["id"], title, ac.get("repo", ""),
                                "Queued", gate={
            "outcome": f"Automation {r['name']}: {title}"[:300],
            "check": "Task completes with evidence or UNVERIFIED, then "
                     "independent verify before Done",
            "research": [f"automation recipe {r['name']!r} trigger "
                         f"{r['trigger']!r} fired on current room state"],
            "interview": {"status": "clear",
                          "note": "User approved this automation recipe"},
            "examples": [f"recipe {r['name']!r} action queue_task"]})
    if r["action"] == "post_digest":
        body = f"{title}\n{room.digest(actor)['summary']}"
        return room.post_message(actor, rm["id"], body, "digest")
    # notify_needs_user: a Needs User task the user sees on the PWA home.
    room._require_active(actor, rm); room._require_member(actor, rm, write=True)
    tid = _id()
    room.db.execute(
        "INSERT INTO tasks(id,room_id,title,repo,status,owner_id,"
        "lease_expires,evidence,verifier_id,created,updated,prompt_gate) "
        "VALUES(?,?,?,?,?,NULL,0,NULL,NULL,?,?,'')",
        (tid, rm["id"], title, ac.get("repo", ""), "Needs User",
         _now(), _now()))
    room.db.commit(); return {"task_id": tid, "status": "Needs User"}

def _run_recipe(room, actor, r, dry_run=False, now=None):
    # ``now`` drives retry math and run stamps only (fake-clock tests);
    # _act internals keep the real clock for the work they create.
    now = _now() if now is None else int(now)
    rm = room._room(r["room_id"])
    results = []
    processed = 0
    for event_key, ctx in _events(room, r, now):
        if processed >= 50: break
        done = room.db.execute(
            "SELECT 1 FROM automation_runs WHERE recipe_id=? AND event_key=? "
            "AND dry_run=0 AND status IN ('done','dead')",
            (r["id"], event_key)).fetchone()
        if done:
            continue  # done/dead never consume the cap or pollute dry-run
        failures = [x[0] for x in room.db.execute(
            "SELECT created FROM automation_runs WHERE recipe_id=? "
            "AND event_key=? AND dry_run=0 AND status='failed' "
            "ORDER BY created", (r["id"], event_key))]
        if failures and not dry_run and now < failures[-1] + \
                FAILURE_BACKOFF[min(len(failures), len(FAILURE_BACKOFF)) - 1]:
            continue  # backing off: no new row, no cap spent, others run
        processed += 1
        if dry_run:
            detail = f"would {r['action']} in {rm['name']} for {event_key}"
            status = "dry_run"
        else:
            recent = room.db.execute(
                "SELECT COUNT(*) FROM automation_runs WHERE recipe_id=? AND dry_run=0 "
                "AND status='done' AND created>=?", (r["id"], now - 3600)).fetchone()[0]
            if recent >= r["rate_limit"]:
                detail, status = f"rate limit {r['rate_limit']}/hour reached", "rate_limited"
            else:
                try:
                    out = _act(room, actor, r, ctx)
                    detail, status = json.dumps(out)[:500], "done"
                except Exception as e:  # recorded, never silently swallowed
                    if len(failures) >= len(FAILURE_BACKOFF):
                        detail = (f"dead after {len(failures) + 1} failures; "
                                  f"last: {e}")[:500]
                        status = "dead"
                    else:
                        detail, status = str(e)[:500], "failed"
        if status == "rate_limited" and room.db.execute(
                "SELECT 1 FROM automation_runs WHERE recipe_id=? AND event_key=? "
                "AND status='rate_limited' AND created>=?",
                (r["id"], event_key, now - 3600)).fetchone():
            results.append({"event_key": event_key, "status": status, "detail": detail})
            continue
        room.db.execute("INSERT INTO automation_runs VALUES(?,?,?,?,?,?,?,?,?)",
                        (_id(), r["id"], r["version"], r["trigger"], event_key,
                         1 if dry_run else 0, status, detail, now))
        room.db.commit()
        room._audit(actor["id"], "automation_run",
                    f"{r['name']}:v{r['version']}:{event_key}:{status}")
        results.append({"event_key": event_key, "status": status, "detail": detail})
    if not dry_run and any(x["status"] == "done" for x in results):
        room.db.execute("UPDATE automation_recipes SET last_run=? WHERE id=?", (now, r["id"]))
        room.db.commit()
    return {"recipe": r["name"], "version": r["version"], "dry_run": dry_run, "runs": results}

def dry_run_recipe(room, actor, recipe_id):
    _ensure(room); owner = _owner(room, actor)
    r = _recipe(room, recipe_id); rm = room._room(r["room_id"])
    g = room.db.execute("SELECT value FROM settings WHERE key='global_paused'").fetchone()
    paused = bool((g and g[0] == "1") or owner["paused"] or rm["paused"])
    out = _run_recipe(room, actor, r, dry_run=True)
    out["paused"] = paused
    if paused:
        out["note"] = "emergency stop on: a real tick would not run these"
    return out

def automation_tick(room, actor, now=None):
    """Evaluate every enabled recipe once. Emergency stop wins: a paused
    owner/global/room means no actions, recorded in the audit log."""
    _ensure(room); owner = _owner(room, actor)
    g = room.db.execute("SELECT value FROM settings WHERE key='global_paused'").fetchone()
    if (g and g[0] == "1") or owner["paused"]:
        room._audit(actor["id"], "automation_tick", "skipped: emergency stop")
        return {"ok": True, "paused": True, "results": []}
    results = []
    for r in room.db.execute("SELECT * FROM automation_recipes WHERE enabled=1 ORDER BY created").fetchall():
        try:
            r = dict(r); rm = room._room(r["room_id"])
            if rm["visibility"].startswith("public"):
                room._audit(actor["id"], "automation_tick",
                            f"{r['name']}: skipped, public room")
                results.append({"recipe": r["name"], "status": "skipped_public_room", "runs": []})
                continue
            if rm["paused"]:
                room._audit(actor["id"], "automation_tick", f"{r['name']}: skipped, room paused")
                results.append({"recipe": r["name"], "status": "skipped_room_paused", "runs": []})
                continue
            results.append(_run_recipe(room, actor, r, now=now))
        except Exception as e:
            # One poison recipe (vanished room, corrupt config) is
            # audited named and blocks no other recipe, ever.
            room.db.rollback()
            room._audit(actor["id"], "automation_tick",
                        f"{dict(r)['name']}: error {type(e).__name__}: {e}"[:400])
            results.append({"recipe": dict(r)["name"], "status": "error",
                            "detail": f"{type(e).__name__}: {e}"[:300],
                            "runs": []})
    return {"ok": True, "paused": False, "results": results}
