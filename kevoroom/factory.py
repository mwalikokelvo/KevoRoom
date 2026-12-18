"""Review-round state machine: recorded per-lens verdicts per job.

What was missing (FACTORY.md): review was one boolean. This module
is the sole writer of factory state. A job is an existing gated,
claimed task -- no parallel job system, no synced job folders
(the markdown export is the folder, on demand).

Rules enforced in code, not claimed in prose:
- Lenses routed by surface: code always; security on sensitive
  surfaces or high risk; ux+ui only when the job touches UI.
  Non-required lenses read as n/a, never as a faked PASS.
- Deterministic checks first: red is refused, reviewers never
  spend themselves on red. Verdicts pin the exact head SHA; a
  stale review never counts.
- Wait-all: a round closes only when every required lens is in.
  Missing is pending, named, never pass.
- Max 2 rework rounds, then the code itself builds the
  needs-human card and a linked owner decision. No silent loop.
- Escalation surfaces (signing, release, spending, public,
  access) go to the owner even when every lens passes.
- The factory never merges and never approves the merge Gate.
  Passed only means the task may face the existing verify and
  Gate: green CI, independent review, owner. No bypass -- an
  owner approve on an unfinished round resumes that round, it
  does not skip the missing lenses.

Original code. The pattern was studied as ideas (FACTORY.md);
nothing copied. Council seats, identity snapshots and dissent
live in council.py (COUNCIL.md): identity is self-declared, open
dissent blocks passed, and high risk needs a cross-family or
human seat or the owner. Live partners UNVERIFIED.
"""
import json, re

from .core import _now, _scan

LENSES = ("code", "security", "ux", "ui")
SECURITY_SURFACES = {"auth", "data", "network", "secrets", "release",
                     "signing", "spending", "public", "access"}
ESCALATION_SURFACES = {"signing", "release", "spending", "public",
                       "access"}
SURFACES = SECURITY_SURFACES | {"ui", "docs", "parser", "core",
                                "storage", "automation", "audio",
                                "device", "other"}
MAX_REWORKS = 2
_SHA = re.compile(r"^[0-9a-f]{7,64}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS factory_jobs(task_id TEXT PRIMARY KEY,
 builder_id TEXT, surfaces TEXT, risk TEXT, required_lenses TEXT,
 assumptions TEXT, criteria TEXT, round INTEGER DEFAULT 0,
 reworks INTEGER DEFAULT 0, state TEXT, head_sha TEXT,
 checks TEXT, card TEXT, decision_id TEXT,
 created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS factory_verdicts(task_id TEXT,
 round INTEGER, lens TEXT, reviewer_id TEXT, verdict TEXT,
 findings TEXT, criteria TEXT, evidence TEXT, head_sha TEXT,
 created INTEGER, PRIMARY KEY(task_id, round, lens));
"""


def _ensure(room):
    room.db.executescript(SCHEMA)
    # Additive council migrations (COUNCIL.md); old rows keep every
    # value and read unknown identity / private.
    for table, cols in (("factory_jobs", ("builder_identity",
                                          "sensitivity", "pr_ref")),
                        ("factory_verdicts", ("reviewer_identity",))):
        have = {r[1] for r in room.db.execute(
            f"PRAGMA table_info({table})")}
        for col in cols:
            if have and col not in have:
                room.db.execute(f"ALTER TABLE {table} ADD COLUMN "
                                f"{col} TEXT")
    room.db.commit()
    from .factory_brain import _ensure as _brain
    _brain(room)
    from .council import _ensure_tables
    _ensure_tables(room)


def route_lenses(surfaces, risk="normal"):
    """Code always; security when sensitive/high; ux+ui only UI."""
    lenses = ["code"]
    if set(surfaces) & SECURITY_SURFACES or risk == "high":
        lenses.append("security")
    if "ui" in surfaces:
        lenses += ["ux", "ui"]
    return lenses


def _strings(value, what, lo, hi, limit=300):
    if value is None:
        value = []
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{what} must be a list of short strings")
    out = []
    for item in value:
        if not isinstance(item, str) or not item.strip() \
                or len(item.strip()) > limit:
            raise ValueError(f"{what}: each item 1-{limit} chars")
        out.append(item.strip())
    if not lo <= len(out) <= hi:
        raise ValueError(f"{what}: {lo}-{hi} items")
    if len(set(out)) != len(out):
        raise ValueError(f"{what}: duplicates refused")
    _scan(json.dumps(out))
    return out


def _job_row(room, task_id):
    _ensure(room)
    r = room.db.execute("SELECT * FROM factory_jobs WHERE task_id=?",
                        (task_id,)).fetchone()
    if not r:
        raise ValueError("no factory job for this task")
    return dict(r)


def _verdicts(room, task_id, round_no=None):
    q = "SELECT * FROM factory_verdicts WHERE task_id=?"
    args = [task_id]
    if round_no is not None:
        q += " AND round=?"; args.append(round_no)
    out = []
    for r in room.db.execute(q + " ORDER BY round, lens", args):
        d = dict(r)
        d["findings"] = json.loads(d["findings"])
        d["criteria"] = json.loads(d["criteria"])
        from .council import parse_identity
        d["identity"] = parse_identity(d.pop("reviewer_identity",
                                             None))
        out.append(d)
    return out


def _criteria_state(job, verdicts):
    """Unmet wins: one lens naming a criterion unmet beats any
    number calling it met. Never-confirmed is unmet too."""
    criteria = json.loads(job["criteria"])
    met, unmet = set(), set()
    for v in verdicts:
        met |= set(v["criteria"].get("met", []))
        unmet |= set(v["criteria"].get("unmet", []))
    met -= unmet
    return ([c for c in criteria if c in met],
            [c for c in criteria if c not in met])


def _summary(room, job):
    required = json.loads(job["required_lenses"])
    current = _verdicts(room, job["task_id"], job["round"]) \
        if job["round"] else []
    by_lens = {v["lens"]: v["verdict"] for v in current}
    met, unmet = _criteria_state(job, current)
    from . import council
    builder_identity = council.parse_identity(
        job.get("builder_identity"))
    seats = [{"agent_id": v["reviewer_id"], "identity": v["identity"],
              "lens": v["lens"]} for v in current]
    council_rows = council.opinions(room, job["task_id"],
                                    job["head_sha"]) \
        if job["head_sha"] else []
    seats += [{"agent_id": r["author_id"], "identity": r["identity"],
               "lens": r["lens"]} for r in council_rows
              if r["kind"] in ("opinion", "challenge")]
    dissent = council.open_dissent(room, job["task_id"],
                                   job["head_sha"])
    sensitivity = job.get("sensitivity") or "private"
    flags = []
    if sensitivity == "private":
        # Kept and flagged, never refused: refusing the record
        # would hide the incident. The packet gate is prevention.
        for who, ident in [("builder", builder_identity)] + [
                (x["agent_id"], x["identity"]) for x in seats]:
            if ident["tier"] == "B":
                flags.append(f"Tier B (public-only) identity "
                             f"recorded on a private job: {who} "
                             f"{ident['provider']}/{ident['model']}")
    return {
        "task_id": job["task_id"], "state": job["state"],
        "builder_id": job["builder_id"],
        "surfaces": json.loads(job["surfaces"]), "risk": job["risk"],
        "required_lenses": required,
        "lenses": {lens: (by_lens.get(lens, "pending")
                          if lens in required else "n/a")
                   for lens in LENSES},
        "pending": [l for l in required if l not in by_lens]
                   if job["state"] == "in_review" else [],
        "round": job["round"], "reworks": job["reworks"],
        "max_reworks": MAX_REWORKS, "head_sha": job["head_sha"],
        "checks": json.loads(job["checks"]) if job["checks"] else None,
        "assumptions": json.loads(job["assumptions"]),
        "criteria": json.loads(job["criteria"]),
        "criteria_met": met, "criteria_unmet": unmet,
        "findings": [{"lens": v["lens"], "finding": f}
                     for v in current for f in v["findings"]],
        "builder_identity": builder_identity,
        "sensitivity": sensitivity, "pr_ref": job.get("pr_ref"),
        "diversity": council.diversity(builder_identity, seats),
        "open_dissent": dissent,
        "council_opinions": council_rows,
        "privacy_flags": flags,
        "card": json.loads(job["card"]) if job["card"] else None,
        "decision_id": job["decision_id"],
        "ui_note": ("A ui PASS means structure and screenshot proof "
                    "were supplied; the visual verdict stays "
                    "UNVERIFIED until the owner looks on a real "
                    "device.") if "ui" in required else None,
        "head_start": (json.loads(job["head_start"])
                       if job.get("head_start") else None),
        "harness": (json.loads(job["harness"])
                    if job.get("harness") else "undeclared"),
        "deciders": {"review_lenses": required,
                     "needs_human": "owner",
                     "merge": "independent reviewer, green CI, owner",
                     "release_spending_secrets": "owner only, never "
                                                 "the factory"},
        "merge_note": ("The factory never merges. Passed still faces "
                       "verify, the merge Gate, green CI and the "
                       "owner."),
    }


def _context(room, actor, task_id, write=True):
    task = room._task(task_id)
    rm = room._room(task["room_id"])
    room._require_not_public(rm, "factory review")
    room._require_active(actor, rm)
    room._require_member(actor, rm, write=write)
    return task, rm


def factory_start(room, actor, task_id, surfaces, assumptions=None,
                  acceptance_criteria=None, risk="normal",
                  harness=None, identity=None,
                  sensitivity="private"):
    """Attach the round machine to a gated, claimed task.

    Assumptions and criteria are factory-only on purpose: the
    Prompt Pyramid gate is not made stricter for every existing
    task and registry entry (FACTORY.md)."""
    _ensure(room)
    task, _ = _context(room, actor, task_id)
    if task["owner_id"] != actor["id"]:
        raise PermissionError("only the claim owner (builder) starts "
                              "the factory job")
    if task["status"] not in ("Claimed", "In flight"):
        raise ValueError("job starts on a claimed, in-flight task")
    if not (task.get("prompt_gate") or "").strip():
        raise PermissionError("prompt gate missing; ungated work is "
                              "intake, not a factory job")
    if not isinstance(surfaces, (list, tuple)) or not surfaces:
        raise ValueError("surfaces: name at least one")
    surfaces = sorted({str(s).strip().lower() for s in surfaces})
    unknown = set(surfaces) - SURFACES
    if unknown:
        # A typo must never silently drop the security lens.
        raise ValueError(f"unknown surfaces {sorted(unknown)}; "
                         f"known: {sorted(SURFACES)}")
    if risk not in ("normal", "high"):
        raise ValueError("risk is normal or high")
    if sensitivity not in ("private", "public"):
        raise ValueError("sensitivity is private or public")
    from .council import identity_for
    builder_identity = identity_for(room, actor, identity)
    assumptions = _strings(assumptions, "assumptions", 0, 12)
    criteria = _strings(acceptance_criteria, "acceptance_criteria",
                        1, 12)
    if room.db.execute("SELECT 1 FROM factory_jobs WHERE task_id=?",
                       (task_id,)).fetchone():
        raise ValueError("factory job already exists for this task")
    from .factory_brain import (head_start, review_pressure,
                                validate_harness)
    harness = validate_harness(harness)
    packet = head_start(room, task["repo"], surfaces, task["title"],
                        room_id=task["room_id"])
    pressure = review_pressure(room, task["room_id"])
    lenses = route_lenses(surfaces, risk)
    room.db.execute(
        "INSERT INTO factory_jobs(task_id,builder_id,surfaces,risk,"
        "required_lenses,assumptions,criteria,round,reworks,state,"
        "head_sha,checks,card,decision_id,created,updated,"
        "head_start,harness,builder_identity,sensitivity,pr_ref) "
        "VALUES(?,?,?,?,?,?,?,0,0,'building',NULL,NULL,NULL,NULL,"
        "?,?,?,?,?,?,NULL)",
        (task_id, actor["id"], json.dumps(surfaces), risk,
         json.dumps(lenses), json.dumps(assumptions),
         json.dumps(criteria), _now(), _now(), json.dumps(packet),
         json.dumps(harness) if harness else None,
         json.dumps(builder_identity), sensitivity))
    room.db.commit()
    room._audit(actor["id"], "factory_start",
                f"{task['title']}:{','.join(lenses)}")
    out = _summary(room, _job_row(room, task_id))
    out["review"] = pressure  # advisory; lanes are never capped
    return out


def factory_submit(room, actor, task_id, head_sha, checks,
                   pr_ref=None, not_tested=None):
    """Builder hands a round to review. Deterministic checks are
    recorded and must state pass: red is refused outright, no
    reviewers on red. The head SHA is pinned for the round."""
    job = _job_row(room, task_id)
    task, _ = _context(room, actor, task_id)
    if actor["id"] != job["builder_id"]:
        raise PermissionError("only the builder submits a round")
    if job["state"] not in ("building", "rework"):
        raise ValueError(f"cannot submit from state {job['state']}")
    head_sha = str(head_sha or "").strip().lower()
    if not _SHA.match(head_sha):
        raise ValueError("head_sha must be a commit SHA (7-64 hex)")
    from .council import opinions, sha_alias
    alias = sha_alias(head_sha, [job["head_sha"]]
                      + [v["head_sha"]
                         for v in _verdicts(room, task_id)]
                      + [r["head_sha"]
                         for r in opinions(room, task_id)])
    if alias:
        # Records key on the exact string: an abbreviation of a
        # prior head would shed its dissent and verdicts and read
        # as a fix. Identical resubmits with its record intact.
        raise ValueError(f"head_sha {head_sha} only abbreviates or "
                         f"extends the recorded {alias}; a new round "
                         f"is a new commit, or the exact same head "
                         f"with its dissent still standing")
    if not isinstance(checks, dict) \
            or set(checks) != {"command", "result", "guard"}:
        raise ValueError("checks must be exactly {command, result, "
                         "guard}")
    command = str(checks["command"] or "").strip()
    if not command or len(command) > 300:
        raise ValueError("checks.command: what was run (max 300)")
    _scan(command)
    if checks["result"] != "pass" or checks["guard"] != "pass":
        from .factory_brain import record_lesson
        record_lesson(room, "red_checks",
                      f"checks red before review: {command}",
                      task["repo"], json.loads(job["surfaces"]),
                      task_id, f"result={checks['result']} "
                               f"guard={checks['guard']}",
                      room_id=task["room_id"])
        raise ValueError("deterministic checks are red; fix them "
                         "first -- reviewers never review red")
    if job.get("harness"):
        declared = json.loads(job["harness"])["done_checks"]
        if not all(c in command for c in declared):
            raise ValueError("checks.command must run every one of the "
                             f"harness done checks {declared}; the "
                             "walls declared at start decide done")
    not_tested = _strings(not_tested, "not_tested", 0, 12,
                          limit=500)
    if pr_ref is not None:
        pr_ref = str(pr_ref).strip()
        if not pr_ref or len(pr_ref) > 200:
            raise ValueError("pr_ref: PR number or URL, max 200")
        _scan(pr_ref)
    round_no = job["round"] + 1
    # Reuse the existing completion transition (claim owner, runner
    # repo allowlist, conditional UPDATE) -- one writer for the
    # task moving to In review, under the same room lock.
    room._complete_task(actor, task_id, evidence=(
        f"factory round {round_no} head {head_sha}; local checks "
        f"pass, guard pass: {command}"), _factory=True)
    cur = room.db.execute(
        "UPDATE factory_jobs SET round=?,state='in_review',"
        "head_sha=?,checks=?,card=NULL,decision_id=NULL,"
        "pr_ref=COALESCE(?,pr_ref),updated=? "
        "WHERE task_id=? AND state IN ('building','rework') "
        "AND round=?",
        (round_no, head_sha, json.dumps(
            {"command": command, "result": "pass", "guard": "pass",
             "round": round_no, "head_sha": head_sha,
             "not_tested": not_tested}),
         pr_ref, _now(), task_id, job["round"]))
    room.db.commit()
    if cur.rowcount != 1:
        raise ValueError("factory state changed; round not opened")
    room._audit(actor["id"], "factory_submit",
                f"{task['title']}:round {round_no} {head_sha}")
    return _summary(room, _job_row(room, task_id))


def _needs_human(room, actor, job, task, why, round_complete,
                 extra_questions=()):
    """The code builds the card; a linked owner decision carries
    it. The card keeps exactly what was shown."""
    current = _verdicts(room, job["task_id"], job["round"]) \
        if job["round"] else []
    met, unmet = _criteria_state(job, current)
    escalation = sorted(set(json.loads(job["surfaces"]))
                        & ESCALATION_SURFACES)
    questions = [f"Criterion not met: {c!r} -- approve anyway, or "
                 f"send it back with a note?" for c in unmet]
    questions += [f"This job touches {s}; that surface is yours "
                  f"even when every lens passes. Approve, or send "
                  f"it back?" for s in escalation]
    from .council import open_dissent
    dissent = open_dissent(room, job["task_id"], job["head_sha"])
    questions += [f"Open dissent [{d['id']}] ({d['lens']}): "
                  f"{'; '.join(d['findings'])} -- adjudicate it on "
                  f"evidence, or send the job back? Approval is "
                  f"refused while it is open." for d in dissent]
    questions += list(extra_questions)
    if not questions:
        questions = ["Approve this job, or send it back with a note?"]
    card = {
        "why": why, "round_complete": bool(round_complete),
        "return_state": job["state"],
        "criteria_met": met, "criteria_unmet": unmet,
        "findings": {v["lens"]: v["findings"] for v in current
                     if v["findings"]},
        "verdicts": {v["lens"]: v["verdict"] for v in current},
        "pending": [l for l in json.loads(job["required_lenses"])
                    if l not in {v["lens"] for v in current}],
        "round": job["round"], "reworks": job["reworks"],
        "max_reworks": MAX_REWORKS, "head_sha": job["head_sha"],
        "rounds": [{"round": v["round"], "lens": v["lens"],
                    "verdict": v["verdict"], "head_sha": v["head_sha"]}
                   for v in _verdicts(room, job["task_id"])],
        "escalation_surfaces": escalation, "dissent": dissent,
        "questions": questions,
        "recommendation": (
            "Send it back with a note unless the unmet criteria are "
            "acceptable as named; approval here still faces verify, "
            "the merge Gate, green CI and your tap."
            if unmet else
            "Every criterion is met; the call is the surface itself. "
            "Approval still faces verify, the merge Gate, green CI "
            "and your tap."),
        "created": _now(),
    }
    try:
        decision = room._request_decision(
            actor, task["room_id"],
            f"Factory job needs you: {task['title']} ({why})"[:300],
            card["recommendation"], ["approve", "rework"])
    except ValueError as exc:
        # A title the decision gate rejects (e.g. acronym-heavy or
        # legacy) must never strand a job whose verdict is already
        # committed: ask by task id instead; the card keeps why.
        # Other refusals (secrets, no owner) still raise.
        if "decision question" not in str(exc):
            raise
        decision = room._request_decision(
            actor, task["room_id"],
            f"Factory job needs you: task {job['task_id']} ({why})",
            card["recommendation"], ["approve", "rework"])
    room.db.execute(
        "UPDATE factory_jobs SET state='needs_human',card=?,"
        "decision_id=?,updated=? WHERE task_id=?",
        (json.dumps(card), decision["decision_id"], _now(),
         job["task_id"]))
    room.db.commit()
    room._audit(actor["id"], "factory_needs_human",
                f"{task['title']}:{why}")
    return card


def _back_to_builder(room, job, task, reworks):
    cur = room.db.execute(
        "UPDATE tasks SET status='Claimed',owner_id=?,"
        "lease_expires=?,updated=? WHERE id=? AND status='In review'",
        (job["builder_id"], _now() + 3600, _now(), job["task_id"]))
    if cur.rowcount != 1:
        raise ValueError("task state changed; cannot return it to "
                         "the builder")
    room.db.execute(
        "UPDATE factory_jobs SET state='rework',reworks=?,updated=? "
        "WHERE task_id=?", (reworks, _now(), job["task_id"]))
    room.db.commit()


def factory_verdict(room, actor, task_id, lens, verdict, head_sha,
                    findings=None, criteria_met=None,
                    criteria_unmet=None, evidence="",
                    identity=None):
    """One lens, one verdict, pinned to the round's SHA. The round
    closes only when every required lens is in (wait-all)."""
    job = _job_row(room, task_id)
    task, rm = _context(room, actor, task_id)
    room._require_capability(actor, "verify")
    if actor["id"] == job["builder_id"]:
        raise PermissionError("reviewer cannot be the builder")
    if job["state"] != "in_review":
        raise ValueError(f"no open review round (state {job['state']})")
    required = json.loads(job["required_lenses"])
    if lens not in required:
        raise ValueError(f"lens {lens!r} is n/a for this job; "
                         f"required: {required}")
    if verdict not in ("PASS", "CHANGES"):
        raise ValueError("verdict is PASS or CHANGES")
    if str(head_sha or "").strip().lower() != job["head_sha"]:
        raise ValueError("stale review: verdict SHA does not match "
                         "the pinned head; re-review the current head")
    findings = _strings(findings, "findings", 0, 20, limit=500)
    if verdict == "CHANGES" and not findings:
        raise ValueError("CHANGES needs at least one named finding")
    criteria = json.loads(job["criteria"])
    met = _strings(criteria_met, "criteria_met", 0, 12)
    unmet = _strings(criteria_unmet, "criteria_unmet", 0, 12)
    if not set(met + unmet) <= set(criteria):
        raise ValueError("criteria must be copied from the job spec")
    if verdict == "PASS" and unmet:
        raise ValueError("PASS with an unmet criterion is CHANGES; "
                         "name it as a finding")
    if set(met) & set(unmet):
        raise ValueError("a criterion cannot be met and unmet in "
                         "one verdict")
    evidence = str(evidence or "").strip()
    if not evidence or len(evidence) > 500:
        raise ValueError("evidence required (what you ran or read; "
                         "the ui lens names its screenshot proof)")
    _scan(evidence)
    from .council import identity_for
    reviewer_identity = identity_for(room, actor, identity)
    if room.db.execute(
            "SELECT 1 FROM factory_verdicts WHERE task_id=? AND "
            "round=? AND lens=?",
            (task_id, job["round"], lens)).fetchone():
        raise ValueError("this lens already judged this round; "
                         "verdicts are not overwritten")
    existing = _verdicts(room, task_id, job["round"])
    if verdict == "PASS" and len(existing) + 1 == len(required) \
            and all(v["verdict"] == "PASS" for v in existing):
        # Checked before the insert: a refused verdict leaves the
        # lens pending to resubmit, never a committed duplicate.
        _, unconfirmed = _criteria_state(
            job, existing + [{"criteria": {"met": met,
                                           "unmet": unmet}}])
        if unconfirmed:
            raise ValueError(
                "every lens passing is not enough: criteria never "
                f"confirmed met: {unconfirmed}; confirm them in "
                "criteria_met, or return CHANGES with findings "
                "(the round stays in review)")
    room.db.execute(
        "INSERT INTO factory_verdicts(task_id,round,lens,"
        "reviewer_id,verdict,findings,criteria,evidence,head_sha,"
        "created,reviewer_identity) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (task_id, job["round"], lens, actor["id"], verdict,
         json.dumps(findings),
         json.dumps({"met": met, "unmet": unmet}), evidence,
         job["head_sha"], _now(), json.dumps(reviewer_identity)))
    room.db.commit()
    if verdict == "CHANGES":
        from .factory_brain import record_lesson
        for f in findings:
            record_lesson(room, "finding", f, task["repo"],
                          json.loads(job["surfaces"]), task_id,
                          f"{lens} review round {job['round']}, "
                          f"head {job['head_sha']}",
                          room_id=task["room_id"])
    room._audit(actor["id"], "factory_verdict",
                f"{task['title']}:{lens} {verdict} r{job['round']}")
    current = _verdicts(room, task_id, job["round"])
    if len(current) < len(required):
        return _summary(room, _job_row(room, task_id))  # wait-all
    from .council import open_dissent
    dissent = open_dissent(room, task_id, job["head_sha"])
    if all(v["verdict"] == "PASS" for v in current) and not dissent:
        div = _summary(room, _job_row(room, task_id))["diversity"]
        if set(json.loads(job["surfaces"])) & ESCALATION_SURFACES:
            _needs_human(room, actor, job, task,
                         "escalation surface, all lenses passed",
                         round_complete=True)
        elif job["risk"] == "high" and not (div["cross_family"]
                                            or div["human_seat"]):
            # Normal risk is label-only (most real lanes are
            # same-family today; a hard block would stall them).
            # High risk passes only cross-family, human, or here.
            _needs_human(
                room, actor, job, task,
                f"high risk, review diversity is {div['label']}: "
                f"no cross-family or human seat",
                round_complete=True,
                extra_questions=[
                    "High risk with no cross-family or human seat "
                    "(identities self-declared). Your approval is "
                    "the human call, or send it back for a diverse "
                    "seat?"])
        else:
            room.db.execute(
                "UPDATE factory_jobs SET state='passed',updated=? "
                "WHERE task_id=? AND state='in_review'",
                (_now(), task_id))
            room.db.commit()
    elif job["reworks"] < MAX_REWORKS:
        _back_to_builder(room, job, task, job["reworks"] + 1)
    else:
        _needs_human(room, actor, job, task,
                     f"rework cap exhausted ({MAX_REWORKS} reworks, "
                     f"still changes requested"
                     + (", open dissent" if dissent else "") + ")",
                     round_complete=True)
    return _summary(room, _job_row(room, task_id))


def factory_escalate(room, actor, task_id, questions):
    """The builder asks for the owner, with exact questions. This
    never skips a lens: an owner approve resumes the open round."""
    job = _job_row(room, task_id)
    task, _ = _context(room, actor, task_id)
    if actor["id"] != job["builder_id"]:
        raise PermissionError("only the builder escalates its job")
    if job["state"] not in ("building", "rework", "in_review"):
        raise ValueError(f"cannot escalate from state {job['state']}")
    questions = _strings(questions, "questions", 1, 8, limit=500)
    _needs_human(room, actor, job, task, "builder asked",
                 round_complete=False, extra_questions=questions)
    return _summary(room, _job_row(room, task_id))


def factory_decide(room, actor, task_id, action, note=""):
    """Owner only. Approve a finished round -> passed (Gate and
    green CI still ahead); approve an unfinished one -> it resumes,
    lenses intact. Rework needs a written note and a fresh cap.
    The linked decision records the outcome immutably."""
    job = _job_row(room, task_id)
    task = room._task(task_id)
    room._require_not_public(room._room(task["room_id"]),
                             "factory decisions")
    room._require_owner(actor)
    if job["state"] != "needs_human" or not job["decision_id"]:
        raise ValueError("this job is not waiting on the owner")
    if action not in ("approve", "rework"):
        raise ValueError("action is approve or rework")
    note = str(note or "").strip()
    if len(note) > 1000:
        raise ValueError("note max 1000 chars")
    if action == "rework" and not note:
        raise ValueError("rework needs a written note saying what "
                         "to change")
    _scan(note)
    card = json.loads(job["card"]) if job["card"] else {}
    if action == "approve" and card.get("round_complete"):
        from .council import open_dissent
        dissent = open_dissent(room, task_id, job["head_sha"])
        if dissent:
            raise ValueError(
                f"open dissent at the pinned head "
                f"({', '.join(d['id'] for d in dissent)}) blocks "
                f"passed, owner included: adjudicate it on "
                f"evidence (council_adjudicate) or rework")
    # Immutable outcome first, through the existing decision path
    # (approver check included); the card keeps what was shown.
    room._decide(actor, job["decision_id"],
                 f"factory:{action}" + (f" -- {note}" if note else ""))
    if action == "approve" and card.get("round_complete"):
        state = "passed"
        room.db.execute(
            "UPDATE factory_jobs SET state=?,updated=? WHERE task_id=?",
            (state, _now(), task_id)); room.db.commit()
    elif action == "approve":
        room.db.execute(
            "UPDATE factory_jobs SET state=?,decision_id=NULL,"
            "updated=? WHERE task_id=?",
            (card.get("return_state", "building"), _now(), task_id))
        room.db.commit()
    else:
        if task["status"] == "In review":
            _back_to_builder(room, job, task, 0)  # fresh cap
        else:
            room.db.execute(
                "UPDATE factory_jobs SET state='rework',reworks=0,"
                "updated=? WHERE task_id=?", (_now(), task_id))
            room.db.commit()
        room.db.execute(
            "UPDATE factory_jobs SET card=?,updated=? WHERE task_id=?",
            (json.dumps({**card, "owner_note": note}), _now(),
             task_id)); room.db.commit()
    if note:
        from .factory_brain import record_lesson
        record_lesson(room, "owner_note", note, task["repo"],
                      json.loads(job["surfaces"]), task_id,
                      f"owner {action} on a needs-human card",
                      room_id=task["room_id"])
    room._audit(actor["id"], "factory_decide",
                f"{task['title']}:{action}")
    return _summary(room, _job_row(room, task_id))


def factory_job(room, actor, task_id):
    job = _job_row(room, task_id)
    _context(room, actor, task_id, write=False)
    out = _summary(room, job)
    out["verdicts"] = _verdicts(room, task_id)
    return out


def factory_board(room, actor):
    """Owner view: jobs by state, pending lenses named."""
    _ensure(room)
    room._require_owner(actor)
    board = {}
    for r in room.db.execute(
            "SELECT j.*,t.title,t.repo,t.status AS task_status FROM "
            "factory_jobs j JOIN tasks t ON t.id=j.task_id "
            "JOIN rooms rm ON rm.id=t.room_id "
            "WHERE rm.visibility NOT LIKE 'public%' "
            "ORDER BY j.updated DESC LIMIT 200"):
        job = dict(r)
        item = _summary(room, job)
        item.update(title=job["title"], repo=job["repo"],
                    task_status=job["task_status"])
        board.setdefault(job["state"], []).append(item)
    from .factory_brain import review_pressure
    return {"jobs_by_state": board, "max_reworks": MAX_REWORKS,
            "review": review_pressure(room)}


def factory_export(room, actor, task_id):
    """The job folder, on demand: spec, rounds, verdict-first lens
    sections, card. A read -- nothing synced, nothing written."""
    job = _job_row(room, task_id)
    task, _ = _context(room, actor, task_id, write=False)
    s = _summary(room, job)
    lines = [f"# Factory job: {task['title']}", "",
             f"- Repo: {task['repo'] or 'unnamed'} · task "
             f"{task['status']} · factory {s['state']} · round "
             f"{s['round']} · rework {s['reworks']} of {MAX_REWORKS}",
             f"- Surfaces: {', '.join(s['surfaces'])} · risk "
             f"{s['risk']} · lenses: "
             + ", ".join(f"{k} {v}" for k, v in s["lenses"].items()),
             f"- Head: {s['head_sha'] or 'not submitted'}",
             "", "## Assumptions", ""]
    lines += [f"- {a}" for a in s["assumptions"]] or ["- none named"]
    lines += ["", "## Acceptance criteria", ""]
    lines += [f"- [{'x' if c in s['criteria_met'] else ' '}] {c}"
              for c in s["criteria"]]
    if s["checks"]:
        lines += ["", "## Deterministic checks", "",
                  f"- `{s['checks']['command']}` -> "
                  f"{s['checks']['result']}, guard "
                  f"{s['checks']['guard']} (round "
                  f"{s['checks']['round']}, {s['checks']['head_sha']})"]
    for v in _verdicts(room, task_id):
        lines += ["", f"## Round {v['round']} · {v['lens']}: "
                  f"{v['verdict']}", "",
                  f"- Reviewer {v['reviewer_id']} · head "
                  f"{v['head_sha']} · evidence: {v['evidence']}"]
        lines += [f"- Finding: {f}" for f in v["findings"]]
        lines += [f"- Criterion met: {c}"
                  for c in v["criteria"].get("met", [])]
        lines += [f"- Criterion unmet: {c}"
                  for c in v["criteria"].get("unmet", [])]
    if s["pending"]:
        lines += ["", f"Pending lenses: {', '.join(s['pending'])} "
                  f"(missing is never pass)."]
    if s["card"]:
        c = s["card"]
        lines += ["", "## Needs-human card", "",
                  f"- Why: {c['why']}",
                  f"- Recommendation: {c['recommendation']}"]
        lines += [f"- Question: {q}" for q in c["questions"]]
        if c.get("owner_note"):
            lines.append(f"- Owner note: {c['owner_note']}")
    if s.get("head_start") and s["head_start"].get("lessons"):
        lines += ["", "## Head start (past evidence, not "
                  "instructions)", ""]
        lines += [f"- {l['lesson']} (seen {l['seen']}x; "
                  f"{l['evidence']})"
                  for l in s["head_start"]["lessons"]]
    lines += ["", f"Harness: {s.get('harness')}"]
    lines += ["", f"Diversity: {s['diversity']['label']} "
              f"(self-declared; builder "
              f"{s['builder_identity']['family']}/"
              f"{s['builder_identity']['tier']})"]
    for flag in s["privacy_flags"]:
        lines.append(f"Privacy flag: {flag}")
    from .council import opinions as _opinions
    for r in _opinions(room, task_id):
        lines += ["", f"## Council {r['kind']} [{r['id']}]: "
                  f"{r['stance']}", "",
                  f"- {r['lens']} · {r['author_id']} · "
                  f"{r['identity']['family']}/"
                  f"{r['identity']['tier']} (self-declared) · head "
                  f"{r['head_sha']} · evidence: {r['evidence']}"]
        lines += [f"- Finding: {f}" for f in r["findings"]]
    if s["open_dissent"]:
        lines.append("")
        lines.append("Open dissent blocks passed: "
                     + ", ".join(d["id"]
                                 for d in s["open_dissent"]))
    lines += ["", s["merge_note"]]
    if s["ui_note"]:
        lines.append(s["ui_note"])
    return {"task_id": task_id, "markdown": "\n".join(lines) + "\n"}


def attach_dashboard(room, task_lists, decisions):
    """Lens chips on task cards, the full card on factory
    decisions. Read-only; absent table means nothing to attach."""
    if not room.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND "
            "name='factory_jobs'").fetchone():
        return
    _ensure(room)
    jobs = {r["task_id"]: dict(r) for r in
            room.db.execute("SELECT * FROM factory_jobs")}
    for tasks in task_lists:
        for t in tasks:
            if t["id"] in jobs:
                t["factory"] = _summary(room, jobs[t["id"]])
    by_decision = {j["decision_id"]: j for j in jobs.values()
                   if j["decision_id"] and j["state"] == "needs_human"}
    for d in decisions:
        job = by_decision.get(d["id"])
        if job:
            d["factory"] = _summary(room, job)
