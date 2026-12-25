"""Room Doctor: one honest health check for the room's agent setup.

Original synthesis of widely-taught agent-hygiene ideas (skills over
one-off agents, hide unused tools to save context, audit before
launch, deleting chats is not deleting memories, keep your own
export so a platform cannot strand your work). Read-only: it reports
and recommends, it never deletes, hides, or edits anything itself.
"""
from __future__ import annotations

from .skill_architect import audit_skills, prune_plan

MAX_INPUT = 500


def _clean_list(values, label):
    if values is None:
        return []
    if not isinstance(values, (list, tuple)):
        raise ValueError(f"{label} must be a list")
    out = [str(v).strip() for v in values if str(v).strip()]
    if len(out) > MAX_INPUT:
        raise ValueError(f"{label} too large (max {MAX_INPUT})")
    return out


def doctor_report(skills=None, tools_available=None, tools_used=None,
                  memory_items=0, chat_items=0, last_export_days=None,
                  roles=None):
    """skills: {name: {relpath: text}} as in skill_architect.

    Returns checks, each {id, status: ok|warn|fix, headline, detail,
    next_step}. Status is evidence from the inputs only; anything not
    supplied is reported unknown, never assumed healthy.
    """
    checks = []

    # 1. Skills: validated folders, duplicates, budgets (skill_architect).
    if skills:
        if not isinstance(skills, dict) or len(skills) > MAX_INPUT:
            raise ValueError("skills must be an object of skill folders")
        audit = audit_skills(skills)
        plan = prune_plan(skills)
        bad = [r.name for r in audit["reports"] if r.errors]
        warn = [r.name for r in audit["reports"] if r.warnings and not r.errors]
        status = "fix" if bad or audit["over_count_cap"] else (
            "warn" if warn or audit["duplicates"] else "ok")
        checks.append({
            "id": "skills", "status": status,
            "headline": f"{audit['count']} skills, {len(bad)} broken, "
                        f"{len(warn)} with warnings, "
                        f"{len(audit['duplicates'])} duplicate groups",
            "detail": ("Broken: " + ", ".join(bad) if bad else
                       "Every skill folder validates within budget."),
            "next_step": ("Archive or fix broken skills in a reviewed batch; "
                          "nothing is deleted automatically."
                          if bad else "Keep skills small; load bodies on match."),
            "plan": {k: [n for n, _ in v] for k, v in plan.items()
                     if isinstance(v, list)},
        })
    else:
        checks.append({"id": "skills", "status": "warn",
                       "headline": "No skills supplied to check",
                       "detail": "Unknown, not healthy: pass the skill folders.",
                       "next_step": "Supply skills and re-run the doctor."})

    # 2. Unused tools: every exposed tool costs context on every turn.
    available = _clean_list(tools_available, "tools_available")
    used = set(_clean_list(tools_used, "tools_used"))
    if available:
        unused = [t for t in available if t not in used]
        pct = round(100 * len(unused) / len(available))
        checks.append({
            "id": "unused-tools",
            "status": "warn" if pct >= 30 else "ok",
            "headline": f"{len(unused)} of {len(available)} tools unused "
                        f"({pct}% of the tool list)",
            "detail": "Unused tools still occupy context and invite "
                      "wrong calls: " + (", ".join(unused[:20]) or "none"),
            "next_step": "Hide unused tools per role; re-enable on demand. "
                         "Measure tokens before/after on a real lane; "
                         "savings are UNVERIFIED until measured.",
            "unused": unused,
        })
    else:
        checks.append({"id": "unused-tools", "status": "warn",
                       "headline": "Tool usage not supplied",
                       "detail": "Unknown: pass available and used tool names.",
                       "next_step": "Log tool calls for a week, then re-run."})

    # 3. Memory vs chats: deleting one does not delete the other.
    try:
        memory_items = int(memory_items); chat_items = int(chat_items)
    except (TypeError, ValueError):
        raise ValueError("memory_items and chat_items must be numbers")
    checks.append({
        "id": "memory-vs-chats",
        "status": "warn" if memory_items else "ok",
        "headline": f"{memory_items} saved memories, {chat_items} chats",
        "detail": "Deleting chats does not necessarily delete the "
                  "memories saved from them; archive hides, delete removes.",
        "next_step": "Review saved memories separately from chat history; "
                     "offer delete and archive as distinct choices.",
    })

    # 4. Own export: platform-held work can vanish with the platform.
    if last_export_days is None:
        status, head = "warn", "No export on record"
        detail = "Unknown when work was last exported to your own files."
    else:
        try:
            days = int(last_export_days)
        except (TypeError, ValueError):
            raise ValueError("last_export_days must be a number or null")
        status = "ok" if days <= 7 else ("warn" if days <= 30 else "fix")
        head = f"Last own export {days} day(s) ago"
        detail = "Work that only lives on a platform is one policy or " \
                 "outage away from gone."
    checks.append({"id": "own-export", "status": status, "headline": head,
                   "detail": detail,
                   "next_step": "Export room data to your own files weekly; "
                                "verify the export opens."})

    # 5. Roles: buckets of work, each with its own workspace; start 2-3.
    role_list = _clean_list(roles, "roles")
    if not role_list:
        status, head = "warn", "No agent roles named"
        detail = "One general agent doing everything mixes workspaces."
    elif len(role_list) > 6:
        status, head = "warn", f"{len(role_list)} roles is a lot to supervise"
        detail = "More roles than you can review means unreviewed work."
    else:
        status, head = "ok", f"{len(role_list)} role(s): " + ", ".join(role_list)
        detail = "Each role gets its own workspace and tool list."
    checks.append({"id": "roles", "status": status, "headline": head,
                   "detail": detail,
                   "next_step": "Start with 2-3 roles by bucket of work, "
                                "not by single task; add only on evidence."})

    rank = {"ok": 0, "warn": 1, "fix": 2}
    overall = max((c["status"] for c in checks), key=lambda s: rank[s])
    return {"overall": overall, "checks": checks,
            "rule": "Read-only report. Nothing here deletes, hides, or "
                    "edits; every fix is a reviewed, reversible step."}
