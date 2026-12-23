"""Structured handoffs + validation contracts for live agent coordination.

Original slice from the Dec 23, 2026 smart-watch study (multi-agent relay
topic). Patterns adopted, no code or text copied: a worker never just says
"done" -- it hands over what was completed, what is left, the commands it
actually ran with exit codes, issues found, and whether it followed the
agreed procedure. Correctness is defined before building (a validation
contract of assertions, each owned by a feature), and the validator is
never the creator. Pure records: no network, no execution, no secrets --
secret-shaped text is refused so a handoff can travel the relay safely.
"""
import re

_SECRETISH = re.compile(
    r"(?i)\b(api[_-]?key|secret|token|password|authorization)\b\s*[:=]\s*\S+"
    r"|\b(?:sk|ghp|gho)-[A-Za-z0-9_-]{12,}\b|Bearer\s+\S+")


def _txt(v, name, limit=400):
    if not isinstance(v, str) or not v.strip() or len(v) > limit:
        raise ValueError(f"{name} must be short non-empty text")
    v = v.strip()
    if _SECRETISH.search(v):
        raise ValueError(f"{name} looks secret-shaped; handoffs carry no secrets")
    return v


def _list(v, name, limit=50):
    if not isinstance(v, (list, tuple)) or len(v) > limit:
        raise ValueError(f"{name} must be a list of at most {limit}")
    return [_txt(x, name) for x in v]


def validation_contract(assertions):
    """Assertions written before building; each owned by exactly one feature.

    assertions: [{"id": "A1", "feature": "relay", "check": "bad token refused"}]
    Returns the contract; duplicate ids or unowned assertions are refused,
    so coverage can be proved later instead of remembered.
    """
    if not isinstance(assertions, (list, tuple)) or not assertions:
        raise ValueError("a contract needs at least one assertion")
    seen, out = set(), []
    for a in assertions:
        if not isinstance(a, dict):
            raise ValueError("each assertion is a dict")
        aid = _txt(a.get("id"), "assertion id", 40)
        if aid in seen:
            raise ValueError(f"duplicate assertion id {aid}")
        seen.add(aid)
        out.append({"id": aid, "feature": _txt(a.get("feature"), "feature", 80),
                    "check": _txt(a.get("check"), "check")})
    return {"assertions": out, "features": sorted({a["feature"] for a in out})}


def coverage(contract, feature_assertions):
    """Prove every contract assertion is owned; name the gaps, never hide them."""
    if not isinstance(contract, dict) or "assertions" not in contract:
        raise ValueError("pass validation_contract() output")
    if not isinstance(feature_assertions, dict):
        raise ValueError("feature_assertions maps feature -> [assertion ids]")
    owned = {}
    for feature, ids in feature_assertions.items():
        for aid in ids or []:
            owned.setdefault(_txt(aid, "assertion id", 40), []).append(
                _txt(feature, "feature", 80))
    want = {a["id"] for a in contract["assertions"]}
    missing = sorted(want - set(owned))
    unknown = sorted(set(owned) - want)
    doubled = sorted(a for a, fs in owned.items() if len(fs) > 1)
    return {"covered": sorted(want & set(owned)), "missing": missing,
            "unknown": unknown, "doubled": doubled,
            "complete": not (missing or unknown or doubled)}


def handoff(worker, feature, completed, left, commands, issues=(),
            followed_procedure=True, assertions=()):
    """One worker's structured handoff. `commands` is [(cmd, exit_code), ...]
    actually run -- an empty list is honest, a missing exit code is not.
    A handoff with work left or a failed command is never 'ready'."""
    if not isinstance(commands, (list, tuple)):
        raise ValueError("commands must be [(command, exit_code), ...]")
    cmds = []
    for c in commands:
        if not (isinstance(c, (list, tuple)) and len(c) == 2
                and isinstance(c[1], int) and not isinstance(c[1], bool)):
            raise ValueError("each command needs its real integer exit code")
        cmds.append({"command": _txt(c[0], "command"), "exit_code": c[1]})
    if not isinstance(followed_procedure, bool):
        raise ValueError("followed_procedure must be true or false")
    left = _list(left, "left")
    failed = [c["command"] for c in cmds if c["exit_code"] != 0]
    return {"worker": _txt(worker, "worker", 80),
            "feature": _txt(feature, "feature", 80),
            "completed": _list(completed, "completed"),
            "left": left, "commands": cmds, "failed_commands": failed,
            "issues": _list(issues, "issues"),
            "followed_procedure": followed_procedure,
            "assertions": [_txt(a, "assertion id", 40) for a in assertions],
            "ready_for_validation": bool(not left and not failed
                                         and followed_procedure)}


def milestone_gate(contract, handoffs, validator):
    """Milestone verdict: contract fully covered by handoffs, every handoff
    ready, and the validator is not any of the creators (fresh eyes, no
    sunk-cost bias). Returns problems by name; empty problems = pass."""
    if not isinstance(handoffs, (list, tuple)) or not handoffs:
        raise ValueError("a milestone needs at least one handoff")
    validator = _txt(validator, "validator", 80)
    problems = []
    cov = coverage(contract, {h["feature"]: h["assertions"] for h in handoffs})
    if cov["missing"]:
        problems.append(f"uncovered assertions: {', '.join(cov['missing'])}")
    if cov["unknown"]:
        problems.append(f"assertions not in contract: {', '.join(cov['unknown'])}")
    if cov["doubled"]:
        problems.append(f"assertions claimed twice: {', '.join(cov['doubled'])}")
    for h in handoffs:
        if h["worker"] == validator:
            problems.append(f"{validator} created {h['feature']}; validator must differ")
        if not h["ready_for_validation"]:
            why = []
            if h["left"]:
                why.append(f"{len(h['left'])} left undone")
            if h["failed_commands"]:
                why.append(f"failed: {', '.join(h['failed_commands'])}")
            if not h["followed_procedure"]:
                why.append("procedure not followed")
            problems.append(f"{h['feature']} not ready ({'; '.join(why)})")
    return {"validator": validator, "coverage": cov, "problems": problems,
            "pass": not problems}
