"""Evidence honesty, intake, release proof, routing records.

Dec 17 ten-video batch, original code (BATCH_DEC17_TEN.md). Existing
ship_check.py is a pre-ship list, controlplane.bench_report summarises
samples, honest_choice.py labels cost/hardware, hardening.py verifies
backups; the gaps built here are the records around them: a benchmark
that can be compared, a claim that is not evidence, a curated intake
queue, release proof observed on the target, and a routing record that
discloses the engine actually used. No network, no execution, no
release action -- a release still happens only on the user's tap.
"""
import hashlib
import math
import re

TIERS = ("primary", "practitioner", "aggregator", "thumbnail")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_SECRETISH = re.compile(
    r"(?i)\b(api[_-]?key|secret|token|password|authorization)\b\s*[:=]\s*\S+"
    r"|\b(?:sk|ghp|gho)-[A-Za-z0-9_-]{12,}\b|Bearer\s+\S+")


def _txt(v, name, limit=400):
    if not isinstance(v, str) or not v.strip() or len(v) > limit:
        raise ValueError(f"{name} must be short non-empty text")
    return v.strip()


def _num(v, name, lo=0):
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or not math.isfinite(v) or v < lo:
        raise ValueError(f"{name} must be a finite number >= {lo}")
    return v


def _sha(v, name):
    if not isinstance(v, str) or not _SHA.match(v.lower()):
        raise ValueError(f"{name} must be a sha256 hex digest")
    return v.lower()


# -- 3: benchmark / demo / import honesty ---------------------------------

def benchmark_record(job, model, runs, tier, cost, exclusions=(),
                     hardware="unspecified", vendor_claim=False):
    """Comparable or labelled incomparable: same job and model named,
    at least 4 runs, tier, cost, and what was excluded. A vendor's
    own numbers stay a claim however many runs they report."""
    if not isinstance(runs, list) or not runs:
        raise ValueError("runs must be a non-empty list of numbers")
    runs = [_num(r, "run") for r in runs]
    if not isinstance(exclusions, (list, tuple)):
        raise ValueError("exclusions must be a list")
    problems = []
    if len(runs) < 4:
        problems.append(f"only {len(runs)} runs, need >= 4")
    if hardware == "unspecified":
        problems.append("hardware unspecified")
    return {"job": _txt(job, "job"), "model": _txt(model, "model"),
            "runs": runs, "n": len(runs), "median": sorted(runs)[len(runs) // 2]
            if len(runs) % 2 else
            (sorted(runs)[len(runs) // 2 - 1] + sorted(runs)[len(runs) // 2]) / 2,
            "spread": max(runs) - min(runs), "tier": _txt(tier, "tier", 40),
            "cost": _num(cost, "cost"), "exclusions": list(exclusions),
            "hardware": hardware,
            "state": "CLAIM_UNVERIFIED" if vendor_claim else
            ("measured" if not problems else "UNVERIFIED"),
            "problems": problems}


def comparable(a, b):
    """Two benchmarks compare only on the same job and hardware, both
    measured. Different exclusions are surfaced, not averaged away."""
    for r in (a, b):
        if not isinstance(r, dict) or "job" not in r:
            raise ValueError("pass benchmark_record() output")
    why = []
    if a["job"] != b["job"]:
        why.append("different job")
    if a["hardware"] != b["hardware"]:
        why.append("different hardware")
    if a["state"] != "measured" or b["state"] != "measured":
        why.append("at least one side is not measured")
    return {"comparable": not why, "why": why,
            "exclusion_diff": sorted(set(a["exclusions"])
                                     ^ set(b["exclusions"]))}


def import_fidelity(editable, flattened, dropped=()):
    """What an import really kept: editable parts vs flattened pictures
    vs dropped. 'Imported' alone is not a fidelity claim."""
    for v, n in ((editable, "editable"), (flattened, "flattened")):
        if not isinstance(v, (list, tuple)):
            raise ValueError(f"{n} must be a list")
    total = len(editable) + len(flattened) + len(dropped)
    return {"editable": list(editable), "flattened": list(flattened),
            "dropped": list(dropped),
            "editable_fraction": len(editable) / total if total else 0,
            "label": "nothing imported" if not total else
            f"{len(editable)}/{total} parts still editable, "
            f"{len(flattened)} flattened, {len(dropped)} dropped"}


def measurable_change(items):
    """Each claimed change needs before, after and how it was measured;
    the rest come back UNVERIFIED instead of riding along."""
    if not isinstance(items, list):
        raise ValueError("items must be a list")
    out = []
    for i, it in enumerate(items):
        if not isinstance(it, dict) or "change" not in it:
            raise ValueError(f"item {i} needs 'change'")
        ok = all(it.get(k) not in (None, "") for k in
                 ("before", "after", "measured_by"))
        out.append({**it, "state": "measured" if ok else "UNVERIFIED"})
    return {"items": out, "all_measured": bool(out) and all(
        i["state"] == "measured" for i in out)}


def demo_honesty(edited=False, sped_up=False, scripted=False,
                 real_device=False, failures_shown=False):
    """Label a demo (ours or a video's) for what it is."""
    flags = [n for n, v in (("edited", edited), ("sped up", sped_up),
                            ("scripted", scripted)) if v is True]
    return {"flags": flags, "real_device": real_device is True,
            "failures_shown": failures_shown is True,
            "evidence": real_device is True and not flags,
            "label": ("real device, unedited" if real_device and not flags
                      else "demo only: " + (", ".join(flags) or
                                            "not a real device")
                      + " -- not evidence")}


# -- 4: intake curation ----------------------------------------------------

def intake_item(title, source, tier, date, changes_which_build,
                minutes=30):
    """One curated item: source tier named, dated, timeboxed, and it
    must say what build it could change or it is entertainment."""
    if tier not in TIERS:
        raise ValueError(f"tier must be one of {TIERS}")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(date)):
        raise ValueError("date must be YYYY-MM-DD")
    return {"title": _txt(title, "title"), "source": _txt(source, "source"),
            "tier": tier, "rank": TIERS.index(tier), "date": date,
            "changes": _txt(changes_which_build, "changes_which_build"),
            "timebox_minutes": _num(minutes, "minutes", 1),
            "key": hashlib.sha256(
                re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
                .encode()).hexdigest()[:16]}


def intake_queue(items, budget_minutes=240):
    """Deduped, primary-first, inside a timebox; what falls off the
    end is listed, not silently dropped. Thumbnail-tier items never
    outrank a primary source on the same topic."""
    if not isinstance(items, list):
        raise ValueError("items must be a list")
    seen, dupes = {}, []
    for it in items:
        if it["key"] in seen:
            keep = min(seen[it["key"]], it, key=lambda x: x["rank"])
            dupes.append(it["title"] if keep is seen[it["key"]]
                         else seen[it["key"]]["title"])
            seen[it["key"]] = keep
        else:
            seen[it["key"]] = it
    ordered = sorted(seen.values(), key=lambda x: (x["rank"], x["date"]))
    budget, used, taken, deferred = _num(budget_minutes, "budget"), 0, [], []
    for it in ordered:
        if used + it["timebox_minutes"] <= budget:
            taken.append(it)
            used += it["timebox_minutes"]
        else:
            deferred.append(it["title"])
    return {"queue": taken, "minutes": used, "duplicates": dupes,
            "deferred": deferred}


def failure_card(machine, model, job, error, date):
    """A failure worth finding again: machine, model, job, exact error.
    Secrets are redacted before the card exists."""
    return {"machine": _txt(machine, "machine"), "model": _txt(model, "model"),
            "job": _txt(job, "job"), "date": _txt(date, "date", 20),
            "error": redact_log(_txt(error, "error", 2000)),
            "status": "failed", "reclaim_as_working": False}


def budget_warning(spent, cap, unit="tokens"):
    """Warn before the wall, with the numbers, while there is still a
    choice -- not at 100 percent when the only choice is stop."""
    spent, cap = _num(spent, "spent"), _num(cap, "cap", 1)
    frac = spent / cap
    state = "stopped" if frac >= 1 else "warning" if frac >= 0.75 else "ok"
    return {"state": state, "fraction": round(frac, 4),
            "remaining": max(cap - spent, 0), "unit": unit,
            "say": f"{spent} of {cap} {unit} used" +
            (" -- decide now what matters most" if state == "warning"
             else "")}


# -- 5: release evidence (release itself stays the user's tap) -----------

def release_manifest(target, version, artifact_sha256, data_schema,
                     built_from):
    return {"target": _txt(target, "target"), "version": _txt(version, "version", 40),
            "sha256": _sha(artifact_sha256, "artifact_sha256"),
            "data_schema": _txt(data_schema, "data_schema", 80),
            "built_from": _txt(built_from, "built_from", 80),
            "release": "user tap only, never this module"}


def observed_proof(manifest, observed_sha256=None, observed_on="",
                   verified_by=""):
    """Claim is not evidence: the hash must be observed on the target
    by a named verifier. No observation, no pass -- UNVERIFIED."""
    if not isinstance(manifest, dict) or "sha256" not in manifest:
        raise ValueError("pass release_manifest() output")
    if observed_sha256 is None:
        return {"state": "UNVERIFIED", "why": "nothing observed on target"}
    obs = _sha(observed_sha256, "observed_sha256")
    if not observed_on or not verified_by:
        return {"state": "UNVERIFIED",
                "why": "observation needs target and verifier"}
    return {"state": "proven" if obs == manifest["sha256"] else "MISMATCH",
            "observed_on": observed_on, "verified_by": verified_by,
            "hash_matches": obs == manifest["sha256"]}


def drill_record(kind, passed=None, when="", detail=""):
    """Persistence/restart, backup-restore and fallback-smoke drills:
    a backup never restored is a hope, so unrun drills say UNVERIFIED."""
    kinds = ("persistence_restart", "backup_restore", "fallback_smoke",
             "health_real_path")
    if kind not in kinds:
        raise ValueError(f"kind must be one of {kinds}")
    if passed is None:
        return {"kind": kind, "state": "UNVERIFIED", "when": None}
    if not when:
        raise ValueError("a run drill needs its date")
    return {"kind": kind, "state": "passed" if passed is True else "failed",
            "when": when, "detail": redact_log(str(detail)[:500])}


def health_check(path_exercised, ok, detail=""):
    """Health means the real path answered, not that a process exists."""
    p = _txt(path_exercised, "path_exercised")
    if p in ("process", "pid", "port_open"):
        return {"healthy": None, "state": "UNVERIFIED",
                "why": "a live process is not a working path"}
    return {"healthy": ok is True, "path": p, "detail": str(detail)[:200]}


def rollback_plan(known_good, current_schema, known_good_schema,
                  data_compatible=None):
    """Rollback needs a known-good build AND data it can still read;
    unknown compatibility blocks the plan instead of hoping."""
    if data_compatible is None and current_schema != known_good_schema:
        return {"ready": False, "state": "UNVERIFIED",
                "why": "schema changed and compatibility untested"}
    return {"ready": data_compatible is not False,
            "known_good": _txt(known_good, "known_good", 80),
            "data_compatible": True if current_schema == known_good_schema
            else data_compatible,
            "restore_backup_first": data_compatible is False}


def leak_playbook(what):
    """Rotate first, investigate second: a leaked credential is live
    until replaced, and history scrubbing does not un-leak it."""
    return {"what": _txt(what, "what"), "steps": [
        "rotate/revoke the credential now", "check where it was used",
        "scrub copies (history rewrite only on the user's explicit word)",
        "record a failure card", "add a guard rule if one would catch it"],
        "never": "repeat the value in chat, logs or the repo"}


def redact_log(text):
    if not isinstance(text, str):
        raise ValueError("text must be a string")
    return _SECRETISH.sub("[redacted]", text)


# -- 7: routing record ------------------------------------------------------

def routing_record(task_class, tier, effort, executor, plan_artifact,
                   engine_requested, engine_used, private=True,
                   escalation_trigger=None, verifier_deviations=(),
                   seconds=None, tokens=None, rework=0):
    """Strong-plan/cheap-execute with receipts. Escalation must cite an
    observed failure, the plan is an artifact not a vibe, and a
    substituted engine is disclosed in the record itself -- the voice
    lesson applied to models. Private work never records Tier B."""
    if tier not in ("local", "A", "B"):
        raise ValueError("tier must be local, A or B")
    if private and tier == "B":
        raise ValueError("private work never routes to Tier B")
    if escalation_trigger is not None and not str(
            escalation_trigger).strip():
        raise ValueError("escalation needs the observed failure")
    req, used = _txt(engine_requested, "engine_requested", 80), \
        _txt(engine_used, "engine_used", 80)
    return {"task_class": _txt(task_class, "task_class", 80), "tier": tier,
            "effort": _txt(effort, "effort", 40),
            "executor": _txt(executor, "executor", 80),
            "plan_artifact": _txt(plan_artifact, "plan_artifact"),
            "engine_requested": req, "engine_used": used,
            "substituted": req != used,
            "disclosure": None if req == used else
            f"asked for {req}, actually used {used}",
            "escalation_trigger": escalation_trigger,
            "verifier_deviations": list(verifier_deviations),
            "seconds": seconds, "tokens": tokens,
            "rework": _num(rework, "rework")}


def sequential_models(models, ram_gb=8.3, reserve_gb=2.0):
    """One resident model at a time on the small machine: order the
    load/unload steps, refuse what cannot fit even alone."""
    if not isinstance(models, list) or not models:
        raise ValueError("models must be a non-empty list")
    steps, refused = [], []
    for m in models:
        name = _txt(m.get("name"), "name", 80)
        gb = _num(m.get("gb"), "gb", 0.01)
        if gb + reserve_gb > ram_gb:
            refused.append({"name": name, "gb": gb,
                            "why": f"{gb} GB + {reserve_gb} reserve "
                                   f"> {ram_gb} GB machine"})
        else:
            steps += [f"load {name}", f"run {name}", f"unload {name}"]
    return {"steps": steps, "refused": refused, "resident_at_once": 1}


def tiny_router(task):
    """Deterministic first lane: exact local commands and cheap reads
    never wake a big model. Returns a lane, executes nothing."""
    t = _txt(task, "task").lower()
    if re.match(r"^(stop|pause|resume|mute|volume|time|date)\b", t):
        return {"lane": "deterministic", "model": None}
    if t.split()[0] in ("search", "list", "read", "show", "summarise",
                        "summarize"):
        return {"lane": "cheap", "model": "small local or Tier A"}
    if re.search(r"\b(design|architect|debug|plan|review|security)\b", t):
        return {"lane": "strong_plan", "model": "strong, then cheap execute"}
    return {"lane": "local", "model": "always-on local"}
