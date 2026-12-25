"""Retention dry-run preview: what *would* leave, before anything does.

Original implementation of a general pattern (preview a cleanup policy
with a notice window, protected rows, and bounded batches) studied from
public documentation. This module never deletes, updates, or archives a
row: it is a receipt the owner reads before deciding whether a real
retention policy should exist at all.

Rules, per domain:
- messages: eligible when older than the keep window. Message bodies and
  envelopes are never read into the receipt (ids and counts only), so
  E2EE rooms preview exactly like plain rooms.
- tasks: eligible only when Done/Rejected and untouched past the window;
  every other status is protected, however old.
- decisions: eligible only when decided past the window; undecided
  decisions are protected.
- audit: eligible when older than the window.

"Protected" means not eligible under this policy: too recent
(messages/audit), still active (tasks), or undecided (decisions).

Each eligible row gets a leaves-at time: the later of (created + keep
window) and an optional policy start floor, so turning a policy on can
never make history vanish without the notice window first. Rows whose
leaves-at is inside the notice window are flagged; rows already past it
are flagged overdue. Sampling is bounded per domain and says so.
"""
from __future__ import annotations

import time

DAY = 86400
DOMAINS = ("messages", "tasks", "decisions", "audit")


def _bounded_int(value, lo, hi, field):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer")
    if not lo <= value <= hi:
        raise ValueError(f"{field} must be between {lo} and {hi}")
    return value


def preview(room, actor, keep_days=90, notice_days=7, starts_at=None,
            batch=100, now=None):
    """Owner-only dry-run receipt. Deletes nothing, ever."""
    room._require_owner(actor)
    keep_days = _bounded_int(keep_days, 1, 3650, "keep_days")
    notice_days = _bounded_int(notice_days, 0, 365, "notice_days")
    batch = _bounded_int(batch, 1, 1000, "batch")
    if starts_at is not None:
        starts_at = _bounded_int(starts_at, 0, 4102444800, "starts_at")
    now = int(time.time()) if now is None else _bounded_int(
        now, 0, 4102444800, "now")
    cutoff = now - keep_days * DAY
    floor = starts_at or 0

    # (eligible sql, protected sql, stamp column) per domain. Only ids and
    # timestamps are selected: no bodies, titles, or questions leak into
    # a receipt that may be screenshotted or pasted into a report.
    queries = {
        "messages": (
            "SELECT id, created AS stamp FROM messages WHERE created<=?",
            "SELECT COUNT(*) FROM messages WHERE created>?"),
        "tasks": (
            "SELECT id, updated AS stamp FROM tasks WHERE updated<=? "
            "AND status IN ('Done','Rejected')",
            "SELECT COUNT(*) FROM tasks WHERE updated<=? "
            "AND status NOT IN ('Done','Rejected')"),
        "decisions": (
            "SELECT id, decided AS stamp FROM decisions "
            "WHERE decided IS NOT NULL AND decided<=?",
            "SELECT COUNT(*) FROM decisions WHERE decided IS NULL"),
        "audit": (
            "SELECT id, created AS stamp FROM audit WHERE created<=?",
            "SELECT COUNT(*) FROM audit WHERE created>?"),
    }
    domains = {}
    totals = {"eligible": 0, "in_notice_window": 0, "overdue": 0,
              "protected": 0}
    with room.lock:
        for name in DOMAINS:
            eligible_sql, protected_sql = queries[name]
            count = room.db.execute(
                f"SELECT COUNT(*) FROM ({eligible_sql})",
                (cutoff,)).fetchone()[0]
            rows = room.db.execute(
                eligible_sql + " ORDER BY stamp, id LIMIT ?",
                (cutoff, batch)).fetchall()
            protected = room.db.execute(
                protected_sql,
                (cutoff,) if "?" in protected_sql else ()).fetchone()[0]
            sample = []
            in_notice = overdue = 0
            for row in rows:
                leaves_at = max(row["stamp"] + keep_days * DAY, floor)
                if leaves_at <= now:
                    state, overdue = "overdue", overdue + 1
                elif leaves_at - now <= notice_days * DAY:
                    state, in_notice = "in_notice_window", in_notice + 1
                else:
                    state = "scheduled"
                sample.append({"id": str(row["id"]),
                               "leaves_at": leaves_at, "state": state})
            domains[name] = {
                "eligible": count,
                "protected": protected,
                "sample": sample,
                "sample_truncated": count > len(sample),
                "stop_reason": "batch_budget" if count > len(sample)
                               else "exhausted",
            }
            totals["eligible"] += count
            totals["protected"] += protected
            totals["in_notice_window"] += in_notice
            totals["overdue"] += overdue
    return {
        "dry_run": True,
        "deletes_nothing": True,
        "policy": {"keep_days": keep_days, "notice_days": notice_days,
                   "starts_at": starts_at, "batch": batch},
        "now": now,
        "cutoff": cutoff,
        "domains": domains,
        "totals": totals,
        "note": "Preview only: no row was deleted, archived, or changed. "
                "Sample states cover the bounded sample, not every "
                "eligible row.",
    }
