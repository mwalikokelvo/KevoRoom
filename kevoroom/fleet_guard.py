"""Fleet lessons, in code (original, Dec 25 2026).

Learned operating a 14-bot external fleet; each rule is a pure function
so any runner (ours or a partner's) can be judged the same way:

- Receipt-or-fail: a finished run without a complete receipt is a
  FAILED run, however good its prose sounds. No receipt, no credit.
- Blind declaration: a scheduled agent with no shell/tool access must
  say so in its receipt; blind runs may not present recycled counts
  as live. Claim = proof.
- Per-routine pin: every routine names its model chain, timezone and
  daily cap up front; unpinned routines do not start.
- Runaway auto-pause: a run past its time/token budget pauses the
  routine until a human resumes it. Silence is never consent to burn.
- Stale-reference stripper: known-dead paths/names are removed from
  bot configs deterministically, with a count, never by hand-waving.
- Update-restart safe: an update may restart only when nothing is
  running; otherwise it waits. State survives the restart.
"""
from __future__ import annotations

RECEIPT_FIELDS = ("routine", "started_at", "finished_at", "model",
                  "tools_available", "outcome", "evidence")


def check_routine(spec: dict) -> list[str]:
    """Problems that stop a routine starting. Empty list = may run."""
    problems = []
    if not spec.get("model"):
        problems.append("model not pinned")
    if not spec.get("timezone"):
        problems.append("timezone not pinned")
    cap = spec.get("daily_cap")
    if not isinstance(cap, int) or cap < 1:
        problems.append("daily_cap missing or invalid")
    if not spec.get("time_budget_s"):
        problems.append("time_budget_s missing")
    return problems


def judge_receipt(receipt: dict | None) -> dict:
    """Receipt-or-fail + blind declaration. Returns verdict dict."""
    if not receipt:
        return {"verdict": "failed", "reason": "no receipt"}
    missing = [f for f in RECEIPT_FIELDS if receipt.get(f) in (None, "")]
    if missing:
        return {"verdict": "failed",
                "reason": f"receipt missing {', '.join(missing)}"}
    if not receipt["tools_available"]:
        if not receipt.get("blind_declared"):
            return {"verdict": "failed",
                    "reason": "blind run did not declare blindness"}
        if receipt.get("claims_live_counts"):
            return {"verdict": "failed",
                    "reason": "blind run claimed live counts"}
        return {"verdict": "blind-ok", "reason": "blind, declared, no live claims"}
    return {"verdict": "ok", "reason": "receipt complete"}


def runaway_decision(spec: dict, elapsed_s: float,
                     tokens_used: int = 0) -> dict:
    """Auto-pause decision for one run against its budgets."""
    over_time = elapsed_s > spec.get("time_budget_s", float("inf"))
    budget = spec.get("token_budget")
    over_tokens = budget is not None and tokens_used > budget
    if over_time or over_tokens:
        why = "time" if over_time else "tokens"
        return {"pause_routine": True,
                "reason": f"{why} budget exceeded; paused until human resume"}
    return {"pause_routine": False, "reason": "within budget"}


def strip_stale(config: dict, stale: set[str]) -> tuple[dict, int]:
    """Remove stale references (exact string values / list items).

    Returns (cleaned copy, removed count). Input is not mutated.
    """
    removed = 0

    def clean(value):
        nonlocal removed
        if isinstance(value, dict):
            out = {}
            for k, v in value.items():
                if isinstance(v, str) and v in stale:
                    removed += 1
                else:
                    out[k] = clean(v)
            return out
        if isinstance(value, list):
            out = []
            for item in value:
                if isinstance(item, str) and item in stale:
                    removed += 1
                else:
                    out.append(clean(item))
            return out
        return value

    return clean(config), removed


def ack_roster(bots: list[dict]) -> dict:
    """Prefect table: who acked the current brief, who is owed."""
    acked = [b["name"] for b in bots if b.get("brief_ack")]
    owed = [b["name"] for b in bots if not b.get("brief_ack")]
    return {"total": len(bots), "acked": acked, "owed": owed,
            "complete": not owed}


def update_may_restart(running: list[str]) -> dict:
    """Update-restart safe: restart only when nothing is running."""
    if running:
        return {"restart": False,
                "reason": f"waiting on: {', '.join(running)}"}
    return {"restart": True, "reason": "nothing running; state persists"}
