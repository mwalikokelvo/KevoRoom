"""Job lifecycle, catalog truth, coding lane (Dec 17 ten-video batch).

Original contracts from the free-repos, canvas and routing videos; no
third-party code, design or text. lanes.py owns live lanes, swarm.py
budgets, honest_choice.py model cost rows, foldmap.py context maps.
The gaps: a generated-thing tile that fails honestly and retries with
everything restored, a catalog that is the truth about cost/licence,
consent that travels with a cloned voice, and coding-lane records
(hash-anchored edits, diagnostics, imported rules never auto-trusted).
Pure functions; nothing runs, downloads, or spends.
"""
import hashlib
import math
import re

STATES = ("skeleton", "running", "done", "failed", "cancelled")


def _txt(v, name, limit=400):
    if not isinstance(v, str) or not v.strip() or len(v) > limit:
        raise ValueError(f"{name} must be short non-empty text")
    return v.strip()


def _num(v, name, lo=0):
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or not math.isfinite(v) or v < lo:
        raise ValueError(f"{name} must be a finite number >= {lo}")
    return v


# -- 8: tiles, catalog, consent, capability --------------------------------

def job_tile(job_id, settings, deadline_seconds, size=None):
    """Skeleton first, same size as the result, with a deadline -- a
    job with no deadline is a spinner forever."""
    if not isinstance(settings, dict) or not settings:
        raise ValueError("settings must be a non-empty dict (retry needs them)")
    return {"id": _txt(job_id, "job_id", 80), "state": "skeleton",
            "settings": dict(settings),
            "deadline_seconds": _num(deadline_seconds, "deadline", 1),
            "size": size, "reason": None, "favourite": False}


def tile_transition(tile, state, reason=None, elapsed=None):
    if state not in STATES:
        raise ValueError(f"state must be one of {STATES}")
    tile = {**tile}
    if elapsed is not None and _num(elapsed, "elapsed") \
            > tile["deadline_seconds"] and state == "running":
        state, reason = "failed", reason or "deadline passed"
    if state == "failed" and not str(reason or "").strip():
        raise ValueError("a failed tile must say why")
    tile.update(state=state, reason=reason)
    return tile


def retry_tile(tile):
    """Retry restores ALL settings, not the prompt alone."""
    if tile.get("state") not in ("failed", "cancelled", "done"):
        raise ValueError("only a finished tile retries/reuses")
    return {**tile, "state": "skeleton", "reason": None,
            "settings": dict(tile["settings"]), "restored": "all settings"}


def undo_window(seconds=8, elapsed=0):
    s, e = _num(seconds, "seconds", 1), _num(elapsed, "elapsed")
    return {"open": e < s, "remaining": max(s - e, 0),
            "draining_fraction": min(e / s, 1.0),
            "label": "Undo" if e < s else "undo window closed"}


def ageing(items, keep_days=90):
    """Old work ages out only by report; favourites are exempt and
    nothing is deleted by this function."""
    out = {"exempt": [], "ageing": [], "keep": []}
    for it in items:
        age = _num(it.get("age_days"), "age_days")
        bucket = "exempt" if it.get("favourite") else \
            "ageing" if age > keep_days else "keep"
        out[bucket].append(it["id"])
    return {**out, "deleted": [], "action": "report only, user decides"}


def empty_starter(kind, examples):
    if not isinstance(examples, list) or not examples:
        raise ValueError("an empty state needs at least one starter")
    return {"kind": _txt(kind, "kind", 80), "starters": examples[:3],
            "blank": False}


def bulk_report(results):
    """Bulk work reports refusals by name; '12 done' hiding 3 refused
    is the dishonest version."""
    done = [r["id"] for r in results if r.get("ok") is True]
    refused = [{"id": r["id"], "why": r.get("why") or "unspecified"}
               for r in results if r.get("ok") is not True]
    return {"done": done, "refused": refused,
            "label": f"{len(done)} done, {len(refused)} refused"}


def key_gate(provider, has_key):
    """A missing key opens the setup modal; it never silently falls
    back to another provider or a worse engine."""
    if has_key is True:
        return {"proceed": True, "provider": provider}
    return {"proceed": False, "open": "key_setup_modal",
            "provider": _txt(provider, "provider", 80),
            "silent_fallback": False,
            "say": f"{provider} needs your own key first"}


def catalog_entry(name, settings_schema, cost, licence_code,
                  licence_weights=None, needs_paid_key=False,
                  data_leaves=False, ram_gb=None):
    """Catalog as truth: settings allowlist from the schema, true cost,
    and licence per weights -- code licence does not cover weights,
    and 'free' with a paid key is labelled not free."""
    if not isinstance(settings_schema, dict) or not settings_schema:
        raise ValueError("settings_schema required")
    free = _num(cost, "cost") == 0 and not needs_paid_key
    return {"name": _txt(name, "name", 80),
            "settings": sorted(settings_schema),
            "schema": dict(settings_schema), "cost": cost,
            "licence_code": _txt(licence_code, "licence_code", 80),
            "licence_weights": licence_weights or "UNVERIFIED",
            "needs_paid_key": needs_paid_key is True,
            "data_leaves": data_leaves is True, "ram_gb": ram_gb,
            "free": free,
            "label": "free, local" if free and not data_leaves else
            "free tier, data leaves" if free else
            "not free: paid key or cost"}


def validate_settings(entry, settings):
    unknown = sorted(set(settings) - set(entry["settings"]))
    return {"ok": not unknown, "unknown": unknown,
            "clean": {k: v for k, v in settings.items()
                      if k in entry["settings"]}}


def voice_consent(voice_id, whose, consent_given, scope, sample_sha256):
    """Consent attaches to the cloned voice itself and travels with
    it; no consent, no clone -- including for a famous voice."""
    if consent_given is not True:
        return {"allowed": False, "voice": voice_id,
                "why": "no recorded consent from the voice's owner"}
    if not re.fullmatch(r"[0-9a-f]{64}", str(sample_sha256).lower()):
        raise ValueError("sample_sha256 must pin the consented sample")
    return {"allowed": True, "voice": _txt(voice_id, "voice_id", 80),
            "whose": _txt(whose, "whose", 80), "scope": _txt(scope, "scope"),
            "sample_sha256": sample_sha256.lower(),
            "revocable": True, "travels_with_voice": True}


def validate_preset(preset, entry, offline=True):
    """A preset is checked offline against the catalog before saving,
    so a saved preset cannot be one that never worked."""
    check = validate_settings(entry, preset.get("settings", {}))
    problems = list(check["unknown"])
    if not str(preset.get("name", "")).strip():
        problems.append("unnamed preset")
    return {"save": not problems, "problems": problems,
            "checked": "offline" if offline else "online",
            "network_used": not offline}


def kernel_probe(probed):
    """Probe, do not detect-and-assume: a capability counts only when
    a tiny real run succeeded; detection alone stays UNVERIFIED."""
    out = {}
    for name, r in (probed or {}).items():
        out[name] = "works" if isinstance(r, dict) and r.get("ran") is True \
            and r.get("ok") is True else \
            "failed" if isinstance(r, dict) and r.get("ran") is True \
            else "UNVERIFIED (detected, not run)"
    return out


def capability_matrix(rows):
    """Per platform: yes, or no WITH the reason (RAM, GPU, OS, store)."""
    out = []
    for r in rows:
        if r.get("available") is not True and not str(
                r.get("reason", "")).strip():
            raise ValueError(f"{r.get('platform')}: unavailable needs a reason")
        out.append({"platform": _txt(r.get("platform"), "platform", 40),
                    "feature": _txt(r.get("feature"), "feature", 80),
                    "available": r.get("available") is True,
                    "reason": r.get("reason")})
    return out


# -- 10: coding lane ---------------------------------------------------------

def hash_anchored_edit(path, expected_sha256, current_bytes, new_text):
    """An edit anchored to the file it was written against: if the
    file moved, refuse instead of applying to the wrong text."""
    actual = hashlib.sha256(bytes(current_bytes)).hexdigest()
    if actual != str(expected_sha256).lower():
        return {"apply": False, "path": path,
                "why": "file changed since the edit was written",
                "actual_sha256": actual}
    return {"apply": True, "path": _txt(path, "path"), "new_text": new_text,
            "anchored_to": actual}


def diagnostics_hook(changed_files, diagnostics):
    """Post-edit diagnostics contract: every changed file reports, a
    file with no diagnostics entry is unchecked, not clean."""
    if not isinstance(diagnostics, dict):
        raise ValueError("diagnostics must be a dict by file")
    unchecked = [f for f in changed_files if f not in diagnostics]
    errors = {f: d for f, d in diagnostics.items() if d}
    return {"clean": not unchecked and not errors,
            "unchecked": unchecked, "errors": errors}


def regression_eval(task, expected, got=None, real_task=True):
    """Evals from real tasks we actually failed, not synthetic trivia;
    unrun stays UNVERIFIED."""
    if real_task is not True:
        return {"task": task, "state": "rejected",
                "why": "synthetic eval; use a real failed task"}
    return {"task": _txt(task, "task"), "expected": expected,
            "state": "UNVERIFIED" if got is None else
            "passed" if got == expected else "failed", "got": got}


def imported_rules(rules, approvals=()):
    """Imported rules/skills: preview + per-item approval, never
    auto-trust. Instruction-shaped text from outside is data."""
    if not isinstance(rules, list):
        raise ValueError("rules must be a list")
    approved = set(approvals)
    return {"preview": [{"n": i + 1, "rule": str(r)[:300],
                         "approved": (i + 1) in approved}
                        for i, r in enumerate(rules)],
            "active": [r for i, r in enumerate(rules)
                       if (i + 1) in approved],
            "auto_trusted": False}


def dependency_order(tasks):
    """Blocked-by links resolved, cycles named instead of looping."""
    ids = {t["id"] for t in tasks}
    for t in tasks:
        missing = set(t.get("blocked_by", ())) - ids
        if missing:
            raise ValueError(f"{t['id']} blocked by unknown {sorted(missing)}")
    order, done, pending = [], set(), list(tasks)
    while pending:
        ready = [t for t in pending
                 if set(t.get("blocked_by", ())) <= done]
        if not ready:
            return {"order": order, "cycle": [t["id"] for t in pending]}
        for t in ready:
            order.append(t["id"])
            done.add(t["id"])
            pending.remove(t)
    return {"order": order, "cycle": []}


def waiting_on(threads, now_day):
    """Who is each conversation waiting on, and for how long -- so a
    thread waiting on the user is not mistaken for agent silence."""
    out = []
    for t in threads:
        who = t.get("waiting_on")
        if who not in ("user", "agent", "third_party", "nobody"):
            raise ValueError("waiting_on must be user/agent/third_party/nobody")
        out.append({"thread": t["id"], "waiting_on": who,
                    "age_days": _num(now_day, "now_day")
                    - _num(t.get("since_day"), "since_day")})
    return sorted(out, key=lambda x: -x["age_days"])


def progress_dashes(done, total):
    """Progress as filled/total dashes plus the plain numbers; never a
    percent of an unknown total."""
    if total is None:
        return {"label": f"{done} done, total unknown", "dashes": None}
    d, t = int(_num(done, "done")), int(_num(total, "total", 1))
    if d > t:
        raise ValueError("done cannot exceed total")
    return {"dashes": "▰" * d + "▱" * (t - d), "label": f"{d} of {t}"}


def briefing_delta(label, before, after, unit=""):
    """A briefing card says what changed in plain words."""
    b, a = _num(before, "before", -10**9), _num(after, "after", -10**9)
    word = "unchanged" if a == b else "up" if a > b else "down"
    return {"label": _txt(label, "label", 80), "before": b, "after": a,
            "say": f"{label}: {word}" + ("" if a == b else
                                          f" {abs(a - b)} {unit}".rstrip())
            + f", now {a} {unit}".rstrip()}


GLOSS = {"tier b": "cloud that may train on prompts; public work only",
         "ci": "automatic tests on every change",
         "pr": "a proposed change, reviewed before it lands",
         "unverified": "built but not yet proven on a real device",
         "gate": "a check that must pass before the next step",
         "ram": "working memory; the laptop has about 8 GB",
         "sha256": "a fingerprint proving a file is the expected one"}


def gloss_inline(text):
    """First use of jargon carries its plain meaning inline."""
    out, seen = str(text), []
    for term, meaning in GLOSS.items():
        out, n = re.subn(rf"\b({re.escape(term)})\b",
                         lambda m: f"{m.group(0)} ({meaning})", out,
                         count=1, flags=re.I)
        if n:
            seen.append(term)
    return {"text": out, "glossed": seen}


def admin_claim(claimed_locally, network_exposed):
    """Claim admin locally before any network exposure: the first
    network visitor must never be able to become the owner."""
    if network_exposed and claimed_locally is not True:
        return {"expose": False,
                "why": "unclaimed admin must not face a network"}
    return {"expose": bool(network_exposed), "claimed": claimed_locally is True,
            "note": "loopback remains the default"}
