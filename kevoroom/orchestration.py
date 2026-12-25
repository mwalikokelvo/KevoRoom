"""Partner orchestration plan: role team, dispatch, resume.

Original design. This module only *plans* a mission and records its
event log; it never runs an agent, a shell, or a subscription CLI.
Execution stays with the partner that claims a task, and every result
routes back to the thread that asked.

Rules enforced here, by construction:
- reviewer model differs from coder model;
- merger task carries a full-suite + green-and-reviewed gate;
- every task gets its own worktree slug (no shared checkout);
- quota fallback never moves private work to a public/training tier;
- secret-shaped fields are refused: approvals are buttons, and a
  secret value is never seen, stored, or echoed by dispatch;
- learned rules are injected into the next mission with a receipt
  (count + hash) so injection is provable without a second copy;
- routines are paced against a quota window, not just scheduled;
- a dead mission resumes from its event log: the next task whose
  dependencies completed, or a blocked/needs-you state on failure.
"""
from __future__ import annotations

import hashlib
import json
import re

ROLES = ("orchestrator", "coder", "reviewer", "merger", "researcher", "ops")
TIERS = ("private", "public")
_SECRET_KEY = re.compile(r"(secret|token|password|passwd|api[_-]?key|credential)", re.I)
_DEPS = {
    "orchestrator": (),
    "researcher": ("orchestrator",),
    "coder": ("orchestrator", "researcher"),
    "reviewer": ("coder",),
    "merger": ("reviewer",),
    "ops": ("merger",),
}


def _reject_secrets(value, path="input"):
    if isinstance(value, dict):
        for key, item in value.items():
            if _SECRET_KEY.search(str(key)):
                raise ValueError(f"secret field refused at {path}.{key}: "
                                 "approvals are buttons, secrets are never seen")
            _reject_secrets(item, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            _reject_secrets(item, f"{path}[{i}]")


def _validate_team(team):
    if not isinstance(team, list) or not team:
        raise ValueError("team must be a non-empty list of role assignments")
    seen = {}
    for entry in team:
        role = entry.get("role")
        if role not in ROLES:
            raise ValueError(f"unknown role: {role!r}")
        if role in seen:
            raise ValueError(f"duplicate role: {role}")
        for field in ("agent", "model"):
            if not str(entry.get(field) or "").strip():
                raise ValueError(f"{role} assignment needs a {field}")
        tier = entry.get("tier", "private")
        if tier not in TIERS:
            raise ValueError(f"{role} tier must be one of {TIERS}")
        for fb in entry.get("fallback") or []:
            if not str(fb.get("model") or "").strip():
                raise ValueError(f"{role} fallback needs a model")
            fb_tier = fb.get("tier", tier)
            if fb_tier not in TIERS:
                raise ValueError(f"{role} fallback tier must be one of {TIERS}")
            if tier == "private" and fb_tier != "private":
                raise ValueError(
                    f"{role}: private work never falls back to a {fb_tier} tier")
        seen[role] = entry
    for required in ("coder", "reviewer"):
        if required not in seen:
            raise ValueError(f"team needs a {required}")
    if seen["reviewer"]["model"] == seen["coder"]["model"]:
        raise ValueError("reviewer must be a different model than coder")
    return seen


def _pace_routine(routine):
    if routine is None:
        return None
    interval = int(routine.get("interval_minutes") or 0)
    window = int(routine.get("window_minutes") or 0)
    quota = int(routine.get("quota_per_window") or 0)
    if interval < 5:
        raise ValueError("routine interval_minutes must be at least 5 (paced, not spammed)")
    if window < interval or quota <= 0:
        raise ValueError("routine needs window_minutes >= interval and quota_per_window > 0")
    runs = window // interval
    return {
        "interval_minutes": interval,
        "window_minutes": window,
        "quota_per_window": quota,
        "max_runs_per_window": runs,
        "quota_per_run": quota // runs,
        "on_quota_exhausted": "pause_until_next_window",
    }


def plan_mission(job, asking_thread, team, learned_rules=None, routine=None):
    """Return a JSON-serializable mission plan. Raises ValueError on
    any rule above; nothing is executed and no secret is accepted."""
    job = str(job or "").strip()
    asking_thread = str(asking_thread or "").strip()
    if not job or not asking_thread:
        raise ValueError("job and asking_thread are required")
    _reject_secrets({"team": team, "routine": routine})
    by_role = _validate_team(team)
    rules = [str(r).strip() for r in (learned_rules or []) if str(r).strip()]
    _reject_secrets({"learned_rules": rules})
    digest = hashlib.sha256(json.dumps(
        {"job": job, "thread": asking_thread,
         "team": sorted((e["role"], e["agent"], e["model"]) for e in team)},
        sort_keys=True).encode()).hexdigest()[:12]
    mission_id = f"mission-{digest}"
    memory_block = "\n".join(f"- {r}" for r in rules)
    tasks = []
    for role in ROLES:
        if role not in by_role:
            continue
        entry = by_role[role]
        task = {
            "task_id": f"{mission_id}:{role}",
            "role": role,
            "agent": entry["agent"],
            "model": entry["model"],
            "tier": entry.get("tier", "private"),
            "fallback_chain": [
                {"model": fb["model"], "tier": fb.get("tier", entry.get("tier", "private"))}
                for fb in entry.get("fallback") or []],
            "worktree": f"wt/{mission_id}/{role}",
            "depends_on": [f"{mission_id}:{d}" for d in _DEPS[role] if d in by_role],
            "memory_block": memory_block,
            "result_to_thread": asking_thread,
        }
        if role == "reviewer":
            task["gate"] = {"different_model_than_coder": by_role["coder"]["model"]}
        if role == "merger":
            task["gate"] = {"full_suite_required": True,
                            "merge_only_green_and_reviewed": True,
                            "one_at_a_time": True}
        tasks.append(task)
    return {
        "mission_id": mission_id,
        "job": job,
        "asking_thread": asking_thread,
        "result_routing": {"return_to_thread": asking_thread},
        "tasks": tasks,
        "memory_receipt": {
            "rule_count": len(rules),
            "rules_sha256": hashlib.sha256(memory_block.encode()).hexdigest(),
            "injected_into": [t["task_id"] for t in tasks],
        },
        "approval": {"actions": ["approve", "reject"], "secret_fields_seen": False},
        "routine": _pace_routine(routine),
        "events": [{"seq": 1, "type": "mission_planned", "task_id": None}],
    }


def record_event(mission, event_type, task_id=None):
    """Append one event; returns the mission with a contiguous seq."""
    if event_type not in ("task_completed", "task_failed", "mission_paused"):
        raise ValueError(f"unknown event type: {event_type!r}")
    if event_type != "mission_paused" and task_id not in {
            t["task_id"] for t in mission["tasks"]}:
        raise ValueError(f"unknown task_id: {task_id!r}")
    mission = {**mission, "events": list(mission["events"])}
    mission["events"].append(
        {"seq": len(mission["events"]) + 1, "type": event_type, "task_id": task_id})
    return mission


def resume_mission(mission):
    """Reconstruct state from the event log alone (dead-mission resume)."""
    events = mission["events"]
    if [e["seq"] for e in events] != list(range(1, len(events) + 1)):
        raise ValueError("event log seq must be contiguous from 1")
    completed, failed, paused = set(), set(), False
    for event in events:
        if event["type"] == "task_completed":
            completed.add(event["task_id"])
        elif event["type"] == "task_failed":
            failed.add(event["task_id"])
        elif event["type"] == "mission_paused":
            paused = True
    pending = [t for t in mission["tasks"]
               if t["task_id"] not in completed and t["task_id"] not in failed]
    nxt = next((t for t in pending
                if all(d in completed for d in t["depends_on"])), None)
    if failed:
        status = "blocked"
    elif not pending:
        status = "done"
    elif paused and nxt is not None:
        status = "paused"
    else:
        status = "running"
    return {
        "mission_id": mission["mission_id"],
        "status": status,
        "completed": sorted(completed),
        "failed": sorted(failed),
        "next_task": nxt["task_id"] if nxt and status in ("running", "paused") else None,
        "needs_you": status == "blocked",
        "result_to_thread": mission["asking_thread"],
    }
