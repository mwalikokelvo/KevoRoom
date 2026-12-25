"""Brief ACK tracker + routine nextRun proof ledger.

Adopted slice (Dec 25 2026): a fleet of partner bots each received a
role brief and each runs cron routines in a named time zone; the room
owed two proofs -- who acknowledged their brief, and when each routine
next fires in its own wall-clock zone. This module is that ledger.

Original implementation. Patterns only from OpenMausBot (Apache-2.0):
per-bot brief distribution with acknowledgement, cron routines pinned
to an IANA zone with a computed next run. No code copied.

Shape, and honest limits:

- Brief rows: one per (bot, brief title, version). State is derived,
  never stored: ``acked`` once an ack time is recorded, ``stale`` when
  still unacked past its stale window, else ``pending``. Re-sending
  clears the ack and restarts the clock, so a stale row can recover.
- Routine rows are a *proof* ledger, not an executor: name + 5-field
  cron + IANA zone + enabled flag, with nextRun computed on read.
  Execution stays with work.routines / automation; nothing here fires,
  sends, approves, merges, releases, or spends.
- Cron: minute hour day-of-month month day-of-week; ``*``, lists,
  ranges, steps, JAN-DEC / SUN-SAT names, 7 = Sunday. When both
  day-of-month and day-of-week are restricted, standard cron OR
  semantics apply (either match fires).
- DST reuses alwayson._Zone: wall time stays wall time across DST;
  a nonexistent spring-forward time shifts forward by the gap
  (02:30 -> 03:30 local, flagged ``shifted_gap``); an ambiguous
  fall-back time fires once, at its first occurrence. Zones beyond
  the built-in table need the system IANA database; unknown zones are
  refused, never guessed.
- Empty by default: a fresh install has no rows. Synthetic seed data
  (13 bots + sample routines) loads only on an explicit owner action,
  is marked synthetic, and clears without touching real rows.
- Receipt export: a JSON proof (counts, states, computed nextRuns)
  with a SHA-256 digest over the canonical rows, so the same state
  re-exports to the same digest and any change is visible.
- Lesson-quality gate: per-bot lesson checks in the same receipt.
  A lesson is ``verified`` only with a trusted-source check
  (RAE / Instituto Cervantes) plus a retrieval drill plus yesterday
  recall; otherwise the verdict is ``needs-source-verification``
  with the missing pieces named. The gate records evidence flags;
  it does not itself verify the language.
- Fleet-health flags: each routine's model must verify per routine
  as ``auto:mausbot`` (a generic provider chain is flagged
  ``needs-auto:mausbot``); completion claims are receipt-or-fail --
  promise-only ("I'll execute") or evidence-free claims, unnamed
  unchecked items, and tool calls over the speed budget are
  ``failed-receipt`` with reasons named. Scholar duty proof: a
  greeting alone is ``not-duty-done`` however many tokens it
  burned; duty requires daily lesson + trusted source, what
  changed recorded, tokens in budget, and brief ACK. Intake
  health: auth-failure runs, stale Grok path, and empty roundups
  are ``intake-flagged``; healthy requires a Windows private log
  path, real inbox sources named, synthetic item routed proof,
  and ``auto:mausbot``. Builder health: stale brief, wandering,
  commands not executing, or empty MCP filesystem is
  ``builder-flagged``; healthy requires corrected brief in
  soul/memory, own worktree repos verified, synthetic feature PR
  proof, and a command execution receipt. HR: unfinished auth,
  wandering, no notes flagged; healthy needs auto:mausbot,
  batched gh max 4, notes receipt/nothing-merged. Room service:
  unfinished auth/no audit flagged; healthy needs auto:mausbot,
  receipt evidence, read-only audit deleting nothing. Prefect:
  monitoring claim without 13-bot roster proof flagged.
"""
import hashlib, json, re, sqlite3
from datetime import datetime, timedelta, timezone

from .alwayson import _Zone
from .core import _id, _now, _scan

SCHEMA = """
CREATE TABLE IF NOT EXISTS brief_acks(id TEXT PRIMARY KEY, bot TEXT,
 title TEXT, version TEXT, sent_at INTEGER, acked_at INTEGER DEFAULT 0,
 ack_note TEXT DEFAULT '', sends INTEGER DEFAULT 1,
 stale_after_hours INTEGER DEFAULT 48, synthetic INTEGER DEFAULT 0,
 created INTEGER, updated INTEGER, UNIQUE(bot, title, version));
CREATE TABLE IF NOT EXISTS ack_routines(id TEXT PRIMARY KEY,
 name TEXT UNIQUE, cron TEXT, tz TEXT, enabled INTEGER DEFAULT 1,
 model TEXT DEFAULT '',
 synthetic INTEGER DEFAULT 0, created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS lesson_checks(id TEXT PRIMARY KEY, bot TEXT,
 lesson TEXT, source TEXT DEFAULT 'none',
 retrieval_drill INTEGER DEFAULT 0, yesterday_recall INTEGER DEFAULT 0,
 note TEXT DEFAULT '', synthetic INTEGER DEFAULT 0,
 created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS completion_checks(id TEXT PRIMARY KEY,
 bot TEXT, task TEXT, claim TEXT DEFAULT '', evidence TEXT DEFAULT '',
 tool_calls INTEGER DEFAULT 0, max_tool_calls INTEGER DEFAULT 25,
 unchecked TEXT DEFAULT '', synthetic INTEGER DEFAULT 0,
 created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS scholar_checks(id TEXT PRIMARY KEY,
 bot TEXT, day TEXT DEFAULT '', activity TEXT DEFAULT '',
 lesson TEXT DEFAULT '', source TEXT DEFAULT 'none',
 what_changed TEXT DEFAULT '', tokens_used INTEGER DEFAULT 0,
 token_budget INTEGER DEFAULT 0, brief_acked INTEGER DEFAULT 0,
 synthetic INTEGER DEFAULT 0, created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS intake_checks(id TEXT PRIMARY KEY,
 bot TEXT, run_label TEXT DEFAULT '', attempts INTEGER DEFAULT 0,
 auth_failures INTEGER DEFAULT 0, provider_path TEXT DEFAULT '',
 roundup_items INTEGER DEFAULT 0, log_path TEXT DEFAULT '',
 inbox_sources TEXT DEFAULT '', synthetic_routed INTEGER DEFAULT 0,
 model TEXT DEFAULT '', synthetic INTEGER DEFAULT 0,
 created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS builder_checks(id TEXT PRIMARY KEY,
 bot TEXT, brief_ref TEXT DEFAULT '',
 brief_corrected_in TEXT DEFAULT 'none', worktrees TEXT DEFAULT '',
 synthetic_pr_proof TEXT DEFAULT '', command_receipt TEXT DEFAULT '',
 wandered INTEGER DEFAULT 0, commands_executing INTEGER DEFAULT 0,
 mcp_filesystem_empty INTEGER DEFAULT 0, synthetic INTEGER DEFAULT 0,
 created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS hr_checks(id TEXT PRIMARY KEY, bot TEXT,
 auth_finished INTEGER DEFAULT 0, wandered INTEGER DEFAULT 0,
 notes_receipt TEXT DEFAULT '', model TEXT DEFAULT '',
 gh_batch_max INTEGER DEFAULT 0, synthetic INTEGER DEFAULT 0,
 created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS room_service_checks(id TEXT PRIMARY KEY,
 bot TEXT, attempts INTEGER DEFAULT 0,
 auth_failures INTEGER DEFAULT 0, audit_done INTEGER DEFAULT 0,
 audit_readonly INTEGER DEFAULT 0, deletions INTEGER DEFAULT 0,
 evidence TEXT DEFAULT '', model TEXT DEFAULT '',
 synthetic INTEGER DEFAULT 0, created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS prefect_checks(id TEXT PRIMARY KEY,
 bot TEXT, claims_monitoring INTEGER DEFAULT 0,
 bots_expected INTEGER DEFAULT 13, bots_acked INTEGER DEFAULT 0,
 bots_model_verified INTEGER DEFAULT 0, last_receipt TEXT DEFAULT '',
 tokens_used INTEGER DEFAULT 0, token_budget INTEGER DEFAULT 0,
 synthetic INTEGER DEFAULT 0, created INTEGER, updated INTEGER);
"""

# Fleet-health flags (Dec 25 2026 lessons, encoded as gates):
# - A routine's model must be verified per routine as auto:mausbot.
#   A generic/default provider chain is a named failure mode: one
#   2AM routine run burned all 20 provider keys on auth failures
#   because it was not pinned to the verified chain.
REQUIRED_ROUTINE_MODEL = "auto:mausbot"
# - Promise-only completion ("I'll execute") is a failed receipt:
#   completion needs evidence, unchecked items named (or "none"),
#   and tool calls inside the speed budget. Receipt or fail.
# - Scholar duty: a greeting alone is not duty done, however many
#   tokens it burned (one hello cost 20,067 of 49,806 tokens).
#   Duty proof requires the daily lesson with a trusted source,
#   what changed recorded later, tokens inside budget, and the
#   brief ACK on record.
# - Intake health: a failed run (20 attempts, 19 auth failures), a
#   stale Grok provider path, or an empty roundup is flagged, never
#   rounded up to healthy. Healthy requires a Windows private log
#   path, real inbox sources named, a synthetic item routed as
#   proof, and the routine model pinned to auto:mausbot.
# - Builder health: a stale brief pasted in chat (AnF-Windows /
#   AnF-Admin), wandering, commands not executing, or an empty MCP
#   filesystem is flagged. Healthy requires the corrected brief in
#   soul/memory, own worktree repos verified, a synthetic feature
#   PR as proof, and a command execution receipt.
# - HR health: unfinished auth, wandering, or no notes is flagged.
#   Healthy requires auth finished, auto:mausbot, batched gh calls
#   (max 4 per batch), and a notes receipt or an explicit
#   nothing-merged statement.
# - Room service: unfinished auth or no audit is flagged. Healthy
#   requires auto:mausbot per routine, receipt evidence, and a
#   read-only audit that deleted nothing.
# - Team prefect: claiming to monitor without roster proof is
#   flagged. Duty requires the 13-bot roster complete (brief ACK
#   and routine model per bot), a last receipt, tokens in budget.

# Lesson-quality gate: a bot lesson is only "verified" when its
# language was checked against a trusted source AND it carries a
# retrieval drill AND yesterday recall. Anything less is flagged
# needs-source-verification, with the exact gaps named -- a fluent
# but wrong gloss (e.g. "Te quedó" for "your turn"; te toca = your
# turn, te queda = you have left) must not pass as teaching.
TRUSTED_LESSON_SOURCES = {"rae", "cervantes", "instituto cervantes"}

_MONTHS = {n: i + 1 for i, n in enumerate(
    ("JAN", "FEB", "MAR", "APR", "MAY", "JUN",
     "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"))}
_DOWS = {n: i for i, n in enumerate(
    ("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"))}
_FIELDS = (("minute", 0, 59, {}), ("hour", 0, 23, {}),
           ("day-of-month", 1, 31, {}), ("month", 1, 12, _MONTHS),
           ("day-of-week", 0, 7, _DOWS))


def _ensure(room):
    if getattr(room, "_ack_tracker_ensured", False):
        return
    room.db.executescript(SCHEMA)
    # Column added after first ship: migrate existing installs.
    cols = {r[1] for r in room.db.execute("PRAGMA table_info(ack_routines)")}
    if "model" not in cols:
        room.db.execute(
            "ALTER TABLE ack_routines ADD COLUMN model TEXT DEFAULT ''")
    room.db.commit()
    room._ack_tracker_ensured = True


def _text(value, field, limit):
    value = str(value or "").strip()
    if not value or len(value) > limit:
        raise ValueError(f"{field} required (max {limit} chars)")
    _scan(value)
    return value


# -- cron --------------------------------------------------------------------

def _field(spec, name, lo, hi, names):
    values = set()
    for part in spec.split(","):
        part = part.strip().upper()
        if not part:
            raise ValueError(f"bad cron {name} field: {spec!r}")
        base, slash, step_s = part.partition("/")
        step = 1
        if slash:
            if not step_s.isdigit() or int(step_s) < 1:
                raise ValueError(f"bad cron {name} step: {part!r}")
            step = int(step_s)

        def num(token):
            if token in names:
                return names[token]
            if token.isdigit() and lo <= int(token) <= hi:
                return int(token)
            raise ValueError(f"bad cron {name} value: {token!r}")

        if base == "*":
            start, end = lo, hi
        elif "-" in base:
            a, _, b = base.partition("-")
            start, end = num(a), num(b)
            if start > end:
                raise ValueError(f"bad cron {name} range: {part!r}")
        else:
            start = end = num(base)
            if slash:  # "2/15" means 2..max step 15, as in Vixie cron
                end = hi
        values.update(range(start, end + 1, step))
    if name == "day-of-week" and 7 in values:
        values.discard(7)
        values.add(0)
    return values


def parse_cron(expr):
    """5-field cron -> {field: set(values), '<field>_restricted': bool}."""
    parts = str(expr or "").split()
    if len(parts) != 5:
        raise ValueError("cron must have 5 fields: "
                         "minute hour day-of-month month day-of-week")
    out = {}
    for spec, (name, lo, hi, names) in zip(parts, _FIELDS):
        out[name] = _field(spec, name, lo, hi, names)
        out[name + "_restricted"] = spec != "*"
    return out


def _day_matches(cron, day):
    if day.month not in cron["month"]:
        return False
    dom = day.day in cron["day-of-month"]
    dow = (day.weekday() + 1) % 7 in cron["day-of-week"]  # Mon=0 -> Sun=0
    if cron["day-of-month_restricted"] and cron["day-of-week_restricted"]:
        return dom or dow
    return dom and dow


def _iso(epoch, offset):
    local = datetime.fromtimestamp(epoch + offset, timezone.utc)
    sign = "+" if offset >= 0 else "-"
    a = abs(offset)
    return (local.strftime("%Y-%m-%dT%H:%M:%S")
            + f"{sign}{a // 3600:02d}:{(a % 3600) // 60:02d}")


def next_run(expr, tz_name, after=None):
    """Next fire strictly after ``after`` (epoch, default now).

    Returns the epoch plus local/UTC ISO proof. A spring-forward gap
    time shifts forward by the gap (flagged); a fall-back ambiguous
    time fires once at its first occurrence."""
    cron = parse_cron(expr)
    zone = _Zone(tz_name)
    after = _now() if after is None else int(after)
    first = zone.local_date(after) - timedelta(days=1)
    for delta in range(0, 372):
        day = first + timedelta(days=delta)
        if not _day_matches(cron, day):
            continue
        candidates = []
        for hour in sorted(cron["hour"]):
            for minute in sorted(cron["minute"]):
                epoch = zone.to_utc(day, hour, minute)
                if epoch > after:
                    offset = zone.offset_at(epoch)
                    wall = datetime.fromtimestamp(epoch + offset,
                                                  timezone.utc)
                    shifted = (wall.hour, wall.minute) != (hour, minute)
                    candidates.append((epoch, shifted))
        if not candidates:
            continue
        # Min over the whole day: a gap-shifted 02:30 lands at 03:30,
        # after a plain 03:00 the same morning. On an epoch tie the
        # plain wall time wins over the shifted one (02:00->03:00 and
        # a plain 03:00 are the same fire, not a gap shift).
        epoch, shifted = min(candidates)
        offset = zone.offset_at(epoch)
        return {"epoch": epoch, "cron": str(expr).strip(),
                "tz": zone.name, "local": _iso(epoch, offset),
                "utc": datetime.fromtimestamp(epoch, timezone.utc)
                       .strftime("%Y-%m-%dT%H:%M:%SZ"),
                "offset_seconds": offset,
                "shifted_gap": shifted}
    raise ValueError(f"cron {expr!r} never fires within a year")


# -- brief ACKs ----------------------------------------------------------------

def _brief_public(row, now):
    d = dict(row)
    if d["acked_at"]:
        d["state"] = "acked"
    elif now - d["sent_at"] > d["stale_after_hours"] * 3600:
        d["state"] = "stale"
    else:
        d["state"] = "pending"
    d["age_hours"] = round(max(0, now - d["sent_at"]) / 3600, 1)
    d["synthetic"] = bool(d["synthetic"])
    return d


def _brief(room, brief_id):
    _ensure(room)
    r = room.db.execute("SELECT * FROM brief_acks WHERE id=?",
                        (brief_id,)).fetchone()
    if not r:
        raise ValueError("unknown brief")
    return dict(r)


def brief_add(room, actor, bot, title, version="v1", stale_after_hours=48,
              now=None):
    room._require_owner(actor)
    _ensure(room)
    bot = _text(bot, "bot", 80)
    title = _text(title, "brief title", 160)
    version = _text(version, "brief version", 40)
    stale = int(stale_after_hours)
    if not 1 <= stale <= 8760:
        raise ValueError("stale_after_hours must be 1..8760")
    now = _now() if now is None else int(now)
    bid = _id()
    try:
        room.db.execute(
            "INSERT INTO brief_acks VALUES(?,?,?,?,?,0,'',1,?,0,?,?)",
            (bid, bot, title, version, now, stale, now, now))
    except sqlite3.IntegrityError:
        room.db.rollback()
        raise ValueError(
            f"brief already tracked for {bot!r} ({title!r} {version}); "
            "re-send it instead of adding a duplicate")
    room.db.commit()
    room._audit(actor["id"], "brief_add", f"{bot}:{title} {version}")
    return _brief_public(_brief(room, bid), now)


def brief_ack(room, actor, brief_id, note="", now=None):
    room._require_owner(actor)
    row = _brief(room, brief_id)
    note = str(note or "").strip()[:300]
    _scan(note)
    now = _now() if now is None else int(now)
    if row["acked_at"]:
        return _brief_public(row, now)  # idempotent: first ack stands
    room.db.execute(
        "UPDATE brief_acks SET acked_at=?,ack_note=?,updated=? WHERE id=?",
        (now, note, now, brief_id))
    room.db.commit()
    room._audit(actor["id"], "brief_ack", row["bot"])
    return _brief_public(_brief(room, brief_id), now)


def brief_resend(room, actor, brief_id, now=None):
    room._require_owner(actor)
    row = _brief(room, brief_id)
    now = _now() if now is None else int(now)
    room.db.execute(
        "UPDATE brief_acks SET sent_at=?,acked_at=0,ack_note='',"
        "sends=sends+1,updated=? WHERE id=?", (now, now, brief_id))
    room.db.commit()
    room._audit(actor["id"], "brief_resend", row["bot"])
    return _brief_public(_brief(room, brief_id), now)


def brief_delete(room, actor, brief_id):
    room._require_owner(actor)
    row = _brief(room, brief_id)
    room.db.execute("DELETE FROM brief_acks WHERE id=?", (brief_id,))
    room.db.commit()
    room._audit(actor["id"], "brief_delete", row["bot"])
    return {"ok": True}


# -- routine proof rows ----------------------------------------------------------

def _routine_public(row, now):
    d = dict(row)
    d["enabled"] = bool(d["enabled"])
    d["synthetic"] = bool(d["synthetic"])
    d["model"] = str(d.get("model") or "")
    # Per-routine model verification: only the pinned verified chain
    # passes; a generic/default chain is flagged, never assumed.
    d["model_verdict"] = ("verified"
                          if d["model"].strip() == REQUIRED_ROUTINE_MODEL
                          else "needs-auto:mausbot")
    try:
        d["next_run"] = next_run(d["cron"], d["tz"], after=now)
    except ValueError as e:
        # A stored row must not take the whole tracker down (e.g. a
        # Feb-29 cron read in a non-leap stretch): name the failure
        # on the row instead of guessing a next run.
        d["next_run"] = None
        d["next_run_error"] = str(e)
    return d


def _routine(room, routine_id):
    _ensure(room)
    r = room.db.execute("SELECT * FROM ack_routines WHERE id=?",
                        (routine_id,)).fetchone()
    if not r:
        raise ValueError("unknown routine")
    return dict(r)


def routine_add(room, actor, name, cron, tz="America/Chicago",
                model="", now=None):
    room._require_owner(actor)
    _ensure(room)
    name = _text(name, "routine name", 120)
    cron = _text(cron, "cron", 120)
    tz = _text(tz, "tz", 60)
    model = str(model or "").strip()[:80]
    _scan(model)
    now = _now() if now is None else int(now)
    next_run(cron, tz, after=now)  # validate cron + zone before storing
    rid = _id()
    try:
        room.db.execute(
            "INSERT INTO ack_routines"
            "(id,name,cron,tz,enabled,model,synthetic,created,updated)"
            " VALUES(?,?,?,?,1,?,0,?,?)",
            (rid, name, cron, tz, model, now, now))
    except sqlite3.IntegrityError:
        room.db.rollback()
        raise ValueError(f"routine already tracked: {name!r}")
    room.db.commit()
    room._audit(actor["id"], "ack_routine_add", name)
    return _routine_public(_routine(room, rid), now)


def routine_set_enabled(room, actor, routine_id, enabled=True, now=None):
    room._require_owner(actor)
    row = _routine(room, routine_id)
    now = _now() if now is None else int(now)
    room.db.execute("UPDATE ack_routines SET enabled=?,updated=? WHERE id=?",
                    (1 if enabled else 0, now, routine_id))
    room.db.commit()
    room._audit(actor["id"], "ack_routine_enabled",
                f"{row['name']}:{bool(enabled)}")
    return _routine_public(_routine(room, routine_id), now)


def routine_delete(room, actor, routine_id):
    room._require_owner(actor)
    row = _routine(room, routine_id)
    room.db.execute("DELETE FROM ack_routines WHERE id=?", (routine_id,))
    room.db.commit()
    room._audit(actor["id"], "ack_routine_delete", row["name"])
    return {"ok": True}


# -- lesson-quality gate ---------------------------------------------------------

def _lesson_public(row):
    d = dict(row)
    d["retrieval_drill"] = bool(d["retrieval_drill"])
    d["yesterday_recall"] = bool(d["yesterday_recall"])
    d["synthetic"] = bool(d["synthetic"])
    missing = []
    if str(d["source"]).strip().lower() not in TRUSTED_LESSON_SOURCES:
        missing.append("source-verification (RAE/Cervantes)")
    if not d["retrieval_drill"]:
        missing.append("retrieval drill")
    if not d["yesterday_recall"]:
        missing.append("yesterday recall")
    d["missing"] = missing
    d["verdict"] = "verified" if not missing else "needs-source-verification"
    return d


def lesson_check_add(room, actor, bot, lesson, source="none",
                     retrieval_drill=False, yesterday_recall=False,
                     note="", now=None):
    room._require_owner(actor)
    _ensure(room)
    bot = _text(bot, "bot", 80)
    lesson = _text(lesson, "lesson", 200)
    source = _text(source or "none", "source", 60)
    note = str(note or "").strip()[:500]
    _scan(note)
    now = _now() if now is None else int(now)
    lid = _id()
    room.db.execute(
        "INSERT INTO lesson_checks VALUES(?,?,?,?,?,?,?,0,?,?)",
        (lid, bot, lesson, source, 1 if retrieval_drill else 0,
         1 if yesterday_recall else 0, note, now, now))
    room.db.commit()
    row = dict(room.db.execute("SELECT * FROM lesson_checks WHERE id=?",
                               (lid,)).fetchone())
    out = _lesson_public(row)
    room._audit(actor["id"], "lesson_check_add",
                f"{bot}:{out['verdict']}")
    return out


def lesson_check_delete(room, actor, check_id):
    room._require_owner(actor)
    _ensure(room)
    r = room.db.execute("SELECT bot FROM lesson_checks WHERE id=?",
                        (check_id,)).fetchone()
    if not r:
        raise ValueError("unknown lesson check")
    room.db.execute("DELETE FROM lesson_checks WHERE id=?", (check_id,))
    room.db.commit()
    room._audit(actor["id"], "lesson_check_delete", r[0])
    return {"ok": True}


# -- completion receipt gate -----------------------------------------------------
# Receipt or fail: a completion claim is "receipted" only with
# evidence, unchecked items named (or explicitly "none"), and tool
# calls inside the speed budget. Promise-only claims ("I'll
# execute") with no evidence are failed receipts, named as such.
_PROMISE_RE = re.compile(
    r"\b(i'll|i will|will execute|will do|will run|going to|"
    r"plan to|next i|about to)\b", re.IGNORECASE)


def _completion_public(row):
    d = dict(row)
    d["synthetic"] = bool(d["synthetic"])
    reasons = []
    if not str(d["evidence"]).strip():
        reasons.append("promise-only" if _PROMISE_RE.search(d["claim"] or "")
                       else "no-evidence")
    if not str(d["unchecked"]).strip():
        reasons.append("unchecked-not-named")
    if d["max_tool_calls"] and d["tool_calls"] > d["max_tool_calls"]:
        reasons.append(
            f"over-tool-budget ({d['tool_calls']}/{d['max_tool_calls']})")
    d["reasons"] = reasons
    d["verdict"] = "failed-receipt" if reasons else "receipted"
    return d


def completion_check_add(room, actor, bot, task, claim="", evidence="",
                         tool_calls=0, max_tool_calls=25, unchecked="",
                         now=None):
    room._require_owner(actor)
    _ensure(room)
    bot = _text(bot, "bot", 80)
    task = _text(task, "task", 200)
    claim = str(claim or "").strip()[:500]
    evidence = str(evidence or "").strip()[:500]
    unchecked = str(unchecked or "").strip()[:500]
    _scan(claim, evidence, unchecked)
    tool_calls = int(tool_calls)
    max_tool_calls = int(max_tool_calls)
    if tool_calls < 0 or not 1 <= max_tool_calls <= 10000:
        raise ValueError("tool_calls >= 0 and max_tool_calls 1..10000")
    now = _now() if now is None else int(now)
    cid = _id()
    room.db.execute(
        "INSERT INTO completion_checks VALUES(?,?,?,?,?,?,?,?,0,?,?)",
        (cid, bot, task, claim, evidence, tool_calls, max_tool_calls,
         unchecked, now, now))
    room.db.commit()
    row = dict(room.db.execute(
        "SELECT * FROM completion_checks WHERE id=?", (cid,)).fetchone())
    out = _completion_public(row)
    room._audit(actor["id"], "completion_check_add",
                f"{bot}:{out['verdict']}")
    return out


def completion_check_delete(room, actor, check_id):
    room._require_owner(actor)
    _ensure(room)
    r = room.db.execute("SELECT bot FROM completion_checks WHERE id=?",
                        (check_id,)).fetchone()
    if not r:
        raise ValueError("unknown completion check")
    room.db.execute("DELETE FROM completion_checks WHERE id=?", (check_id,))
    room.db.commit()
    room._audit(actor["id"], "completion_check_delete", r[0])
    return {"ok": True}


# -- Scholar duty proof gate -------------------------------------------------------
# Greeting alone is not duty done. Verdict "duty-done" only with:
# daily lesson + trusted source, what-changed recorded, tokens
# inside the stated budget, and brief ACK on record. Every gap is
# named; a greeting with no lesson is named greeting-only with its
# token cost, so an expensive hello cannot pass as scholarship.

def _scholar_public(row):
    d = dict(row)
    d["brief_acked"] = bool(d["brief_acked"])
    d["synthetic"] = bool(d["synthetic"])
    reasons = []
    if not str(d["lesson"]).strip():
        reasons.append(
            f"greeting-only ({d['tokens_used']} tokens, no lesson)"
            if d["tokens_used"] else "no-lesson")
    if str(d["source"]).strip().lower() not in TRUSTED_LESSON_SOURCES:
        reasons.append("source-verification (RAE/Cervantes)")
    if not str(d["what_changed"]).strip():
        reasons.append("what-changed-not-recorded")
    if not d["token_budget"]:
        reasons.append("token-budget-not-stated")
    elif d["tokens_used"] > d["token_budget"]:
        reasons.append(
            f"over-token-budget ({d['tokens_used']}/{d['token_budget']})")
    if not d["brief_acked"]:
        reasons.append("brief-ack-missing")
    d["reasons"] = reasons
    d["verdict"] = "not-duty-done" if reasons else "duty-done"
    return d


def scholar_check_add(room, actor, bot, day="", activity="", lesson="",
                      source="none", what_changed="", tokens_used=0,
                      token_budget=0, brief_acked=False, now=None):
    room._require_owner(actor)
    _ensure(room)
    bot = _text(bot, "bot", 80)
    day = str(day or "").strip()[:20]
    activity = str(activity or "").strip()[:300]
    lesson = str(lesson or "").strip()[:300]
    source = _text(source or "none", "source", 60)
    what_changed = str(what_changed or "").strip()[:500]
    _scan(day, activity, lesson, what_changed)
    tokens_used = int(tokens_used)
    token_budget = int(token_budget)
    if tokens_used < 0 or token_budget < 0:
        raise ValueError("tokens_used and token_budget must be >= 0")
    now = _now() if now is None else int(now)
    sid = _id()
    room.db.execute(
        "INSERT INTO scholar_checks VALUES(?,?,?,?,?,?,?,?,?,?,0,?,?)",
        (sid, bot, day, activity, lesson, source, what_changed,
         tokens_used, token_budget, 1 if brief_acked else 0, now, now))
    room.db.commit()
    row = dict(room.db.execute(
        "SELECT * FROM scholar_checks WHERE id=?", (sid,)).fetchone())
    out = _scholar_public(row)
    room._audit(actor["id"], "scholar_check_add",
                f"{bot}:{out['verdict']}")
    return out


def scholar_check_delete(room, actor, check_id):
    room._require_owner(actor)
    _ensure(room)
    r = room.db.execute("SELECT bot FROM scholar_checks WHERE id=?",
                        (check_id,)).fetchone()
    if not r:
        raise ValueError("unknown scholar check")
    room.db.execute("DELETE FROM scholar_checks WHERE id=?", (check_id,))
    room.db.commit()
    room._audit(actor["id"], "scholar_check_delete", r[0])
    return {"ok": True}


# -- Intake health gate ------------------------------------------------------------
# Flagged, never rounded up: auth-failure runs, stale Grok path,
# empty roundup. Healthy only with a Windows private log path
# (C:\Users\<user>\..., never a Public folder), real inbox sources
# named (synthetic-only does not count), a synthetic item routed as
# end-to-end proof, and model pinned to auto:mausbot.

_WINDOWS_PRIVATE_LOG_RE = re.compile(
    r"^[A-Za-z]:\\Users\\[^\\/:*?\"<>|]+\\.+", re.IGNORECASE)


def _intake_public(row):
    d = dict(row)
    d["synthetic_routed"] = bool(d["synthetic_routed"])
    d["synthetic"] = bool(d["synthetic"])
    reasons = []
    if not d["attempts"]:
        reasons.append("no-attempts-recorded")
    elif d["auth_failures"] * 2 >= d["attempts"]:
        reasons.append(
            f"auth-failure-run ({d['auth_failures']}/{d['attempts']}"
            " attempts)")
    path = str(d["provider_path"]).strip()
    if not path:
        reasons.append("provider-path-not-named")
    elif "grok" in path.lower():
        reasons.append("stale-grok-path")
    if not d["roundup_items"]:
        reasons.append("empty-roundup")
    log_path = str(d["log_path"]).strip()
    if (not _WINDOWS_PRIVATE_LOG_RE.match(log_path)
            or "\\public\\" in log_path.lower()):
        reasons.append("windows-private-log-path-missing")
    sources = [s.strip() for s in str(d["inbox_sources"]).split(",")
               if s.strip()]
    real = [s for s in sources
            if s.lower() not in ("synthetic", "none")]
    if not real:
        reasons.append("inbox-sources-not-named")
    if not d["synthetic_routed"]:
        reasons.append("synthetic-route-unproven")
    if str(d["model"]).strip() != REQUIRED_ROUTINE_MODEL:
        reasons.append("needs-auto:mausbot")
    d["reasons"] = reasons
    d["verdict"] = "intake-flagged" if reasons else "intake-healthy"
    return d


def intake_check_add(room, actor, bot, run_label="", attempts=0,
                     auth_failures=0, provider_path="", roundup_items=0,
                     log_path="", inbox_sources="",
                     synthetic_routed=False, model="", now=None):
    room._require_owner(actor)
    _ensure(room)
    bot = _text(bot, "bot", 80)
    run_label = str(run_label or "").strip()[:200]
    provider_path = str(provider_path or "").strip()[:120]
    log_path = str(log_path or "").strip()[:300]
    inbox_sources = str(inbox_sources or "").strip()[:500]
    model = str(model or "").strip()[:80]
    _scan(run_label, provider_path, log_path, inbox_sources, model)
    attempts = int(attempts)
    auth_failures = int(auth_failures)
    roundup_items = int(roundup_items)
    if attempts < 0 or auth_failures < 0 or roundup_items < 0:
        raise ValueError("attempts, auth_failures, roundup_items >= 0")
    if auth_failures > attempts:
        raise ValueError("auth_failures cannot exceed attempts")
    now = _now() if now is None else int(now)
    iid = _id()
    room.db.execute(
        "INSERT INTO intake_checks(id,bot,run_label,attempts,"
        "auth_failures,provider_path,roundup_items,log_path,"
        "inbox_sources,synthetic_routed,model,synthetic,created,updated)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,0,?,?)",
        (iid, bot, run_label, attempts, auth_failures, provider_path,
         roundup_items, log_path, inbox_sources,
         1 if synthetic_routed else 0, model, now, now))
    room.db.commit()
    row = dict(room.db.execute(
        "SELECT * FROM intake_checks WHERE id=?", (iid,)).fetchone())
    out = _intake_public(row)
    room._audit(actor["id"], "intake_check_add",
                f"{bot}:{out['verdict']}")
    return out


def intake_check_delete(room, actor, check_id):
    room._require_owner(actor)
    _ensure(room)
    r = room.db.execute("SELECT bot FROM intake_checks WHERE id=?",
                        (check_id,)).fetchone()
    if not r:
        raise ValueError("unknown intake check")
    room.db.execute("DELETE FROM intake_checks WHERE id=?", (check_id,))
    room.db.commit()
    room._audit(actor["id"], "intake_check_delete", r[0])
    return {"ok": True}


# -- Builder health gate -----------------------------------------------------------
# A builder running on a stale brief pasted in chat, wandering,
# with commands not executing and an empty MCP filesystem, is not
# building -- flagged by name. Healthy only with the corrected
# brief in soul/memory, own worktree repos verified, a synthetic
# feature PR as proof, and a command execution receipt.

_STALE_BRIEF_MARKERS = ("anf-windows", "anf-admin")
_CORRECTED_BRIEF_PLACES = {"soul", "memory", "soul+memory", "memory+soul"}


def _builder_public(row):
    d = dict(row)
    d["wandered"] = bool(d["wandered"])
    d["commands_executing"] = bool(d["commands_executing"])
    d["mcp_filesystem_empty"] = bool(d["mcp_filesystem_empty"])
    d["synthetic"] = bool(d["synthetic"])
    reasons = []
    brief_ref = str(d["brief_ref"]).lower()
    if any(m in brief_ref for m in _STALE_BRIEF_MARKERS):
        reasons.append("stale-brief (AnF-Windows/AnF-Admin)")
    if (str(d["brief_corrected_in"]).strip().lower()
            not in _CORRECTED_BRIEF_PLACES):
        reasons.append("corrected-brief-not-in-soul-memory")
    if not str(d["worktrees"]).strip():
        reasons.append("own-worktree-repos-not-verified")
    if not str(d["synthetic_pr_proof"]).strip():
        reasons.append("synthetic-feature-pr-unproven")
    if not str(d["command_receipt"]).strip():
        reasons.append("command-execution-receipt-missing")
    if d["wandered"]:
        reasons.append("wandered")
    if not d["commands_executing"]:
        reasons.append("commands-not-executing")
    if d["mcp_filesystem_empty"]:
        reasons.append("mcp-filesystem-empty")
    d["reasons"] = reasons
    d["verdict"] = "builder-flagged" if reasons else "builder-healthy"
    return d


def builder_check_add(room, actor, bot, brief_ref="",
                      brief_corrected_in="none", worktrees="",
                      synthetic_pr_proof="", command_receipt="",
                      wandered=False, commands_executing=False,
                      mcp_filesystem_empty=False, now=None):
    room._require_owner(actor)
    _ensure(room)
    bot = _text(bot, "bot", 80)
    brief_ref = str(brief_ref or "").strip()[:300]
    brief_corrected_in = _text(brief_corrected_in or "none",
                               "brief_corrected_in", 40)
    worktrees = str(worktrees or "").strip()[:500]
    synthetic_pr_proof = str(synthetic_pr_proof or "").strip()[:300]
    command_receipt = str(command_receipt or "").strip()[:300]
    _scan(brief_ref, worktrees, synthetic_pr_proof, command_receipt)
    now = _now() if now is None else int(now)
    bid = _id()
    room.db.execute(
        "INSERT INTO builder_checks(id,bot,brief_ref,brief_corrected_in,"
        "worktrees,synthetic_pr_proof,command_receipt,wandered,"
        "commands_executing,mcp_filesystem_empty,synthetic,created,"
        "updated) VALUES(?,?,?,?,?,?,?,?,?,?,0,?,?)",
        (bid, bot, brief_ref, brief_corrected_in, worktrees,
         synthetic_pr_proof, command_receipt, 1 if wandered else 0,
         1 if commands_executing else 0,
         1 if mcp_filesystem_empty else 0, now, now))
    room.db.commit()
    row = dict(room.db.execute(
        "SELECT * FROM builder_checks WHERE id=?", (bid,)).fetchone())
    out = _builder_public(row)
    room._audit(actor["id"], "builder_check_add",
                f"{bot}:{out['verdict']}")
    return out


def builder_check_delete(room, actor, check_id):
    room._require_owner(actor)
    _ensure(room)
    r = room.db.execute("SELECT bot FROM builder_checks WHERE id=?",
                        (check_id,)).fetchone()
    if not r:
        raise ValueError("unknown builder check")
    room.db.execute("DELETE FROM builder_checks WHERE id=?", (check_id,))
    room.db.commit()
    room._audit(actor["id"], "builder_check_delete", r[0])
    return {"ok": True}


# -- HR / Room service / Team prefect gates ----------------------------------------
# Same receipt-or-flag shape as the gates above; each verdict is
# derived, every gap named.

def _hr_public(row):
    d = dict(row)
    d["auth_finished"] = bool(d["auth_finished"])
    d["wandered"] = bool(d["wandered"])
    d["synthetic"] = bool(d["synthetic"])
    reasons = []
    if not d["auth_finished"]:
        reasons.append("unfinished-auth")
    if d["wandered"]:
        reasons.append("wandered")
    if not str(d["notes_receipt"]).strip():
        reasons.append("no-notes")
    if str(d["model"]).strip() != REQUIRED_ROUTINE_MODEL:
        reasons.append("needs-auto:mausbot")
    if not d["gh_batch_max"]:
        reasons.append("gh-batching-not-recorded")
    elif d["gh_batch_max"] > 4:
        reasons.append(f"gh-batch-over-max ({d['gh_batch_max']}/4)")
    d["reasons"] = reasons
    d["verdict"] = "hr-flagged" if reasons else "hr-healthy"
    return d


def hr_check_add(room, actor, bot, auth_finished=False, wandered=False,
                 notes_receipt="", model="", gh_batch_max=0, now=None):
    room._require_owner(actor)
    _ensure(room)
    bot = _text(bot, "bot", 80)
    notes_receipt = str(notes_receipt or "").strip()[:500]
    model = str(model or "").strip()[:80]
    _scan(notes_receipt, model)
    gh_batch_max = int(gh_batch_max)
    if gh_batch_max < 0:
        raise ValueError("gh_batch_max >= 0")
    now = _now() if now is None else int(now)
    hid = _id()
    room.db.execute(
        "INSERT INTO hr_checks(id,bot,auth_finished,wandered,"
        "notes_receipt,model,gh_batch_max,synthetic,created,updated)"
        " VALUES(?,?,?,?,?,?,?,0,?,?)",
        (hid, bot, 1 if auth_finished else 0, 1 if wandered else 0,
         notes_receipt, model, gh_batch_max, now, now))
    room.db.commit()
    out = _hr_public(dict(room.db.execute(
        "SELECT * FROM hr_checks WHERE id=?", (hid,)).fetchone()))
    room._audit(actor["id"], "hr_check_add", f"{bot}:{out['verdict']}")
    return out


def hr_check_delete(room, actor, check_id):
    return _delete_check(room, actor, "hr_checks", check_id,
                         "hr_check_delete")


def _room_service_public(row):
    d = dict(row)
    d["audit_done"] = bool(d["audit_done"])
    d["audit_readonly"] = bool(d["audit_readonly"])
    d["synthetic"] = bool(d["synthetic"])
    reasons = []
    if not d["attempts"]:
        reasons.append("no-attempts-recorded")
    elif d["auth_failures"] * 2 >= d["attempts"]:
        reasons.append(
            f"unfinished-auth ({d['auth_failures']}/{d['attempts']}"
            " attempts)")
    if not d["audit_done"]:
        reasons.append("no-audit")
    elif not d["audit_readonly"]:
        reasons.append("audit-not-read-only")
    if d["deletions"]:
        reasons.append(f"deletions-made ({d['deletions']})")
    if not str(d["evidence"]).strip():
        reasons.append("failed-receipt (no evidence)")
    if str(d["model"]).strip() != REQUIRED_ROUTINE_MODEL:
        reasons.append("needs-auto:mausbot")
    d["reasons"] = reasons
    d["verdict"] = ("room-service-flagged" if reasons
                    else "room-service-healthy")
    return d


def room_service_check_add(room, actor, bot, attempts=0,
                           auth_failures=0, audit_done=False,
                           audit_readonly=False, deletions=0,
                           evidence="", model="", now=None):
    room._require_owner(actor)
    _ensure(room)
    bot = _text(bot, "bot", 80)
    evidence = str(evidence or "").strip()[:500]
    model = str(model or "").strip()[:80]
    _scan(evidence, model)
    attempts, auth_failures, deletions = (int(attempts),
                                          int(auth_failures),
                                          int(deletions))
    if attempts < 0 or auth_failures < 0 or deletions < 0:
        raise ValueError("attempts, auth_failures, deletions >= 0")
    if auth_failures > attempts:
        raise ValueError("auth_failures cannot exceed attempts")
    now = _now() if now is None else int(now)
    rid = _id()
    room.db.execute(
        "INSERT INTO room_service_checks(id,bot,attempts,auth_failures,"
        "audit_done,audit_readonly,deletions,evidence,model,synthetic,"
        "created,updated) VALUES(?,?,?,?,?,?,?,?,?,0,?,?)",
        (rid, bot, attempts, auth_failures, 1 if audit_done else 0,
         1 if audit_readonly else 0, deletions, evidence, model,
         now, now))
    room.db.commit()
    out = _room_service_public(dict(room.db.execute(
        "SELECT * FROM room_service_checks WHERE id=?",
        (rid,)).fetchone()))
    room._audit(actor["id"], "room_service_check_add",
                f"{bot}:{out['verdict']}")
    return out


def room_service_check_delete(room, actor, check_id):
    return _delete_check(room, actor, "room_service_checks", check_id,
                         "room_service_check_delete")


def _prefect_public(row):
    d = dict(row)
    d["claims_monitoring"] = bool(d["claims_monitoring"])
    d["synthetic"] = bool(d["synthetic"])
    reasons = []
    if not d["claims_monitoring"]:
        reasons.append("not-monitoring")
    if d["bots_acked"] < d["bots_expected"]:
        reasons.append(
            f"roster-ack-missing ({d['bots_acked']}/"
            f"{d['bots_expected']} bots)")
    if d["bots_model_verified"] < d["bots_expected"]:
        reasons.append(
            f"roster-model-missing ({d['bots_model_verified']}/"
            f"{d['bots_expected']} bots)")
    if not str(d["last_receipt"]).strip():
        reasons.append("last-receipt-missing")
    if not d["token_budget"]:
        reasons.append("token-budget-not-stated")
    elif d["tokens_used"] > d["token_budget"]:
        reasons.append(
            f"over-token-budget ({d['tokens_used']}/{d['token_budget']})")
    d["reasons"] = reasons
    d["verdict"] = "prefect-flagged" if reasons else "prefect-healthy"
    return d


def prefect_check_add(room, actor, bot, claims_monitoring=False,
                      bots_expected=13, bots_acked=0,
                      bots_model_verified=0, last_receipt="",
                      tokens_used=0, token_budget=0, now=None):
    room._require_owner(actor)
    _ensure(room)
    bot = _text(bot, "bot", 80)
    last_receipt = str(last_receipt or "").strip()[:500]
    _scan(last_receipt)
    bots_expected = int(bots_expected)
    bots_acked = int(bots_acked)
    bots_model_verified = int(bots_model_verified)
    tokens_used = int(tokens_used)
    token_budget = int(token_budget)
    if bots_expected < 1 or bots_acked < 0 or bots_model_verified < 0 \
            or tokens_used < 0 or token_budget < 0:
        raise ValueError("roster counts and tokens must be >= 0, "
                         "bots_expected >= 1")
    now = _now() if now is None else int(now)
    pid = _id()
    room.db.execute(
        "INSERT INTO prefect_checks(id,bot,claims_monitoring,"
        "bots_expected,bots_acked,bots_model_verified,last_receipt,"
        "tokens_used,token_budget,synthetic,created,updated)"
        " VALUES(?,?,?,?,?,?,?,?,?,0,?,?)",
        (pid, bot, 1 if claims_monitoring else 0, bots_expected,
         bots_acked, bots_model_verified, last_receipt, tokens_used,
         token_budget, now, now))
    room.db.commit()
    out = _prefect_public(dict(room.db.execute(
        "SELECT * FROM prefect_checks WHERE id=?", (pid,)).fetchone()))
    room._audit(actor["id"], "prefect_check_add",
                f"{bot}:{out['verdict']}")
    return out


def prefect_check_delete(room, actor, check_id):
    return _delete_check(room, actor, "prefect_checks", check_id,
                         "prefect_check_delete")


_CHECK_SQL = {  # literal SQL per table; no formatted identifiers
    "hr_checks": ("SELECT bot FROM hr_checks WHERE id=?",
                  "DELETE FROM hr_checks WHERE id=?"),
    "room_service_checks": (
        "SELECT bot FROM room_service_checks WHERE id=?",
        "DELETE FROM room_service_checks WHERE id=?"),
    "prefect_checks": ("SELECT bot FROM prefect_checks WHERE id=?",
                       "DELETE FROM prefect_checks WHERE id=?"),
}


def _delete_check(room, actor, table, check_id, action):
    room._require_owner(actor)
    _ensure(room)
    select_sql, delete_sql = _CHECK_SQL[table]
    r = room.db.execute(select_sql, (check_id,)).fetchone()
    if not r:
        raise ValueError(f"unknown check in {table}")
    room.db.execute(delete_sql, (check_id,))
    room.db.commit()
    room._audit(actor["id"], action, r[0])
    return {"ok": True}


# -- snapshot, synthetic seed, receipt -------------------------------------------

def tracker_snapshot(room, actor, now=None):
    room._require_owner(actor)
    _ensure(room)
    now = _now() if now is None else int(now)
    briefs = [_brief_public(dict(r), now) for r in room.db.execute(
        "SELECT * FROM brief_acks ORDER BY bot, title, version")]
    routines = [_routine_public(dict(r), now) for r in room.db.execute(
        "SELECT * FROM ack_routines ORDER BY name")]
    lessons = [_lesson_public(dict(r)) for r in room.db.execute(
        "SELECT * FROM lesson_checks ORDER BY bot, lesson, created")]
    completions = [_completion_public(dict(r)) for r in room.db.execute(
        "SELECT * FROM completion_checks ORDER BY bot, task, created")]
    scholars = [_scholar_public(dict(r)) for r in room.db.execute(
        "SELECT * FROM scholar_checks ORDER BY bot, day, created")]
    intakes = [_intake_public(dict(r)) for r in room.db.execute(
        "SELECT * FROM intake_checks ORDER BY bot, run_label, created")]
    builders = [_builder_public(dict(r)) for r in room.db.execute(
        "SELECT * FROM builder_checks ORDER BY bot, created")]
    hrs = [_hr_public(dict(r)) for r in room.db.execute(
        "SELECT * FROM hr_checks ORDER BY bot, created")]
    room_services = [_room_service_public(dict(r))
                     for r in room.db.execute(
                         "SELECT * FROM room_service_checks"
                         " ORDER BY bot, created")]
    prefects = [_prefect_public(dict(r)) for r in room.db.execute(
        "SELECT * FROM prefect_checks ORDER BY bot, created")]
    counts = {"briefs": len(briefs),
              "acked": sum(1 for b in briefs if b["state"] == "acked"),
              "pending": sum(1 for b in briefs if b["state"] == "pending"),
              "stale": sum(1 for b in briefs if b["state"] == "stale"),
              "routines": len(routines),
              "routines_enabled": sum(1 for r in routines if r["enabled"]),
              "routines_model_verified": sum(
                  1 for r in routines if r["model_verdict"] == "verified"),
              "routines_model_flagged": sum(
                  1 for r in routines
                  if r["model_verdict"] == "needs-auto:mausbot"),
              "lessons_checked": len(lessons),
              "lessons_verified": sum(
                  1 for l in lessons if l["verdict"] == "verified"),
              "lessons_needs_source_verification": sum(
                  1 for l in lessons
                  if l["verdict"] == "needs-source-verification"),
              "completions_checked": len(completions),
              "completions_receipted": sum(
                  1 for c in completions if c["verdict"] == "receipted"),
              "completions_failed_receipt": sum(
                  1 for c in completions
                  if c["verdict"] == "failed-receipt"),
              "scholar_checked": len(scholars),
              "scholar_duty_done": sum(
                  1 for s in scholars if s["verdict"] == "duty-done"),
              "scholar_not_duty_done": sum(
                  1 for s in scholars if s["verdict"] == "not-duty-done"),
              "intake_checked": len(intakes),
              "intake_healthy": sum(
                  1 for i in intakes if i["verdict"] == "intake-healthy"),
              "intake_flagged": sum(
                  1 for i in intakes if i["verdict"] == "intake-flagged"),
              "builder_checked": len(builders),
              "builder_healthy": sum(
                  1 for b in builders if b["verdict"] == "builder-healthy"),
              "builder_flagged": sum(
                  1 for b in builders if b["verdict"] == "builder-flagged"),
              "hr_checked": len(hrs),
              "hr_healthy": sum(1 for h in hrs
                                if h["verdict"] == "hr-healthy"),
              "hr_flagged": sum(1 for h in hrs
                                if h["verdict"] == "hr-flagged"),
              "room_service_checked": len(room_services),
              "room_service_healthy": sum(
                  1 for r in room_services
                  if r["verdict"] == "room-service-healthy"),
              "room_service_flagged": sum(
                  1 for r in room_services
                  if r["verdict"] == "room-service-flagged"),
              "prefect_checked": len(prefects),
              "prefect_healthy": sum(
                  1 for p in prefects if p["verdict"] == "prefect-healthy"),
              "prefect_flagged": sum(
                  1 for p in prefects if p["verdict"] == "prefect-flagged")}
    return {"generated_at": now, "counts": counts, "briefs": briefs,
            "routines": routines, "lesson_checks": lessons,
            "completion_checks": completions,
            "scholar_checks": scholars, "intake_checks": intakes,
            "builder_checks": builders, "hr_checks": hrs,
            "room_service_checks": room_services,
            "prefect_checks": prefects}


def tracker_seed_synthetic(room, actor, now=None):
    """Explicit owner action only; idempotent. 13 synthetic bots
    (5 acked, 5 pending, 3 stale) + 3 sample routines (one generic-
    chain model flag) + 2 sample lesson checks (one flawed gloss the
    gate flags, one verified) + 3 sample completion checks
    (promise-only and over-budget failed receipts, one receipted)
    + 2 sample Scholar duty checks (greeting-only not-duty-done,
    one duty-done) + 2 sample Intake checks (auth-failure run on a
    stale Grok path with empty roundup flagged, one healthy)
    + 2 sample Builder checks (stale brief/wandered flagged,
    one healthy) + HR/Room-service/Prefect pairs (flagged, healthy)."""
    room._require_owner(actor)
    _ensure(room)
    now = _now() if now is None else int(now)
    added = 0
    for i in range(1, 14):
        bot = f"bot-{i:02d}"
        if room.db.execute(
                "SELECT 1 FROM brief_acks WHERE bot=? AND synthetic=1",
                (bot,)).fetchone():
            continue
        if i <= 5:      # acked
            sent, acked = now - 26 * 3600, now - 25 * 3600
        elif i <= 10:   # pending, inside the stale window
            sent, acked = now - 5 * 3600, 0
        else:           # stale: sent 72h ago, 48h window
            sent, acked = now - 72 * 3600, 0
        room.db.execute(
            "INSERT INTO brief_acks VALUES(?,?,?,?,?,?,'',1,48,1,?,?)",
            (_id(), bot, "Synthetic role brief", "v1", sent, acked,
             now, now))
        added += 1
    for name, cron, model in (
            ("Synthetic morning digest", "6 8 * * *", REQUIRED_ROUTINE_MODEL),
            ("Synthetic weekday sweep", "48 6 * * 1-5",
             REQUIRED_ROUTINE_MODEL),
            # Flagged example: generic chain, not pinned per routine.
            ("Synthetic DST gap check", "30 2 * * *", "generic-chain")):
        if room.db.execute(
                "SELECT 1 FROM ack_routines WHERE name=?",
                (name,)).fetchone():
            continue
        room.db.execute(
            "INSERT INTO ack_routines"
            "(id,name,cron,tz,enabled,model,synthetic,created,updated)"
            " VALUES(?,?,?,'America/Chicago',1,?,1,?,?)",
            (_id(), name, cron, model, now, now))
        added += 1
    for lesson, source, drill, recall, note in (
            ("Synthetic Spanish gloss check", "none", 0, 0,
             "Flawed gloss caught by the gate: 'Te quedó' glossed as "
             "'your turn' is wrong -- te toca = your turn; "
             "te queda = you have left."),
            ("Synthetic Spanish verified lesson", "RAE", 1, 1,
             "Source-checked gloss with retrieval drill and "
             "yesterday recall.")):
        if room.db.execute(
                "SELECT 1 FROM lesson_checks WHERE lesson=? AND synthetic=1",
                (lesson,)).fetchone():
            continue
        room.db.execute(
            "INSERT INTO lesson_checks VALUES(?,'bot-es',?,?,?,?,?,1,?,?)",
            (_id(), lesson, source, drill, recall, note, now, now))
        added += 1
    for task, claim, evidence, calls, budget, unchecked in (
            ("Synthetic competitor watch",
             "I'll execute the sweep next", "", 3, 25, ""),
            ("Synthetic provider sweep", "Sweep complete",
             "run log attached (synthetic)", 41, 25,
             "provider key health"),
            ("Synthetic digest post", "Digest posted",
             "message id recorded (synthetic)", 12, 25, "none")):
        if room.db.execute(
                "SELECT 1 FROM completion_checks"
                " WHERE task=? AND synthetic=1", (task,)).fetchone():
            continue
        room.db.execute(
            "INSERT INTO completion_checks"
            " VALUES(?,'bot-01',?,?,?,?,?,?,1,?,?)",
            (_id(), task, claim, evidence, calls, budget, unchecked,
             now, now))
        added += 1
    for day, activity, lesson, source, changed, used, budget, acked in (
            # Greeting alone, however expensive, is not duty done.
            ("synthetic-day-1", "Hello greeting only (synthetic)",
             "", "none", "", 20067, 49806, 0),
            ("synthetic-day-2", "Daily lesson posted (synthetic)",
             "Synthetic daily lesson", "RAE",
             "Gloss corrected and drill added (synthetic)",
             3200, 10000, 1)):
        if room.db.execute(
                "SELECT 1 FROM scholar_checks"
                " WHERE day=? AND synthetic=1", (day,)).fetchone():
            continue
        room.db.execute(
            "INSERT INTO scholar_checks"
            " VALUES(?,'bot-scholar',?,?,?,?,?,?,?,?,1,?,?)",
            (_id(), day, activity, lesson, source, changed, used,
             budget, acked, now, now))
        added += 1
    for label, attempts, auth, path, items, log, sources, routed, model in (
            # Failed run: 20 attempts, 19 auth failures, stale Grok
            # path, empty roundup, nothing else proven.
            ("Synthetic failed intake run", 20, 19, "grok (stale)",
             0, "", "", 0, "generic-chain"),
            ("Synthetic healthy intake run", 12, 0, "mausbot",
             7, r"C:\Users\operator\logs\intake.log",
             "inbox-a, inbox-b", 1, REQUIRED_ROUTINE_MODEL)):
        if room.db.execute(
                "SELECT 1 FROM intake_checks"
                " WHERE run_label=? AND synthetic=1", (label,)).fetchone():
            continue
        room.db.execute(
            "INSERT INTO intake_checks(id,bot,run_label,attempts,"
            "auth_failures,provider_path,roundup_items,log_path,"
            "inbox_sources,synthetic_routed,model,synthetic,created,"
            "updated) VALUES(?,'bot-intake',?,?,?,?,?,?,?,?,?,1,?,?)",
            (_id(), label, attempts, auth, path, items, log, sources,
             routed, model, now, now))
        added += 1
    for brief, corrected, trees, pr, receipt, wandered, executing, empty in (
            # Stale brief pasted in chat, wandered, nothing executing,
            # MCP filesystem empty: flagged on every count.
            ("AnF-Windows/AnF-Admin brief pasted in chat (synthetic)",
             "none", "", "", "", 1, 0, 1),
            ("Corrected builder brief (synthetic)", "soul+memory",
             "repo-a worktree, repo-b worktree (synthetic)",
             "synthetic feature PR proof recorded",
             "command execution receipt recorded (synthetic)",
             0, 1, 0)):
        if room.db.execute(
                "SELECT 1 FROM builder_checks"
                " WHERE brief_ref=? AND synthetic=1", (brief,)).fetchone():
            continue
        room.db.execute(
            "INSERT INTO builder_checks(id,bot,brief_ref,"
            "brief_corrected_in,worktrees,synthetic_pr_proof,"
            "command_receipt,wandered,commands_executing,"
            "mcp_filesystem_empty,synthetic,created,updated)"
            " VALUES(?,'bot-builder',?,?,?,?,?,?,?,?,1,?,?)",
            (_id(), brief, corrected, trees, pr, receipt, wandered,
             executing, empty, now, now))
        added += 1
    # HR / Room service / Prefect synthetic pairs (flagged, healthy).
    seed_rows = (
        ("hr_checks", "bot-hr",
         "(id,bot,auth_finished,wandered,notes_receipt,model,"
         "gh_batch_max,synthetic,created,updated)",
         [(0, 1, "", "generic-chain", 9),
          (1, 0, "notes receipt; nothing merged (synthetic)",
           REQUIRED_ROUTINE_MODEL, 4)]),
        ("room_service_checks", "bot-room",
         "(id,bot,attempts,auth_failures,audit_done,audit_readonly,"
         "deletions,evidence,model,synthetic,created,updated)",
         [(20, 19, 0, 0, 0, "", "generic-chain"),
          (12, 0, 1, 1, 0, "audit receipt recorded (synthetic)",
           REQUIRED_ROUTINE_MODEL)]),
        ("prefect_checks", "bot-prefect",
         "(id,bot,claims_monitoring,bots_expected,bots_acked,"
         "bots_model_verified,last_receipt,tokens_used,token_budget,"
         "synthetic,created,updated)",
         [(1, 13, 0, 0, "", 20127, 0),
          (1, 13, 13, 13, "roster receipt recorded (synthetic)",
           4200, 10000)]),
    )
    for table, bot, cols, rows in seed_rows:
        if room.db.execute(
                f"SELECT 1 FROM {table} WHERE synthetic=1").fetchone():
            continue
        for row in rows:
            marks = ",".join("?" * (len(row) + 5))
            room.db.execute(
                f"INSERT INTO {table}{cols} VALUES({marks})",
                (_id(), bot, *row, 1, now, now))
            added += 1
    room.db.commit()
    room._audit(actor["id"], "tracker_seed_synthetic", str(added))
    return {"added": added, **tracker_snapshot(room, actor, now=now)}


def tracker_clear_synthetic(room, actor, now=None):
    room._require_owner(actor)
    _ensure(room)
    cur = room.db.execute("DELETE FROM brief_acks WHERE synthetic=1")
    briefs = cur.rowcount
    cur = room.db.execute("DELETE FROM ack_routines WHERE synthetic=1")
    routines = cur.rowcount
    cur = room.db.execute("DELETE FROM lesson_checks WHERE synthetic=1")
    lessons = cur.rowcount
    cur = room.db.execute("DELETE FROM completion_checks WHERE synthetic=1")
    completions = cur.rowcount
    cur = room.db.execute("DELETE FROM scholar_checks WHERE synthetic=1")
    scholars = cur.rowcount
    cur = room.db.execute("DELETE FROM intake_checks WHERE synthetic=1")
    intakes = cur.rowcount
    cur = room.db.execute("DELETE FROM builder_checks WHERE synthetic=1")
    builders = cur.rowcount
    cleared = {}
    for sql, key in (
            ("DELETE FROM hr_checks WHERE synthetic=1", "cleared_hr"),
            ("DELETE FROM room_service_checks WHERE synthetic=1",
             "cleared_room_service"),
            ("DELETE FROM prefect_checks WHERE synthetic=1",
             "cleared_prefect")):
        cur = room.db.execute(sql)
        cleared[key] = cur.rowcount
    room.db.commit()
    room._audit(actor["id"], "tracker_clear_synthetic",
                f"{briefs}+{routines}+{lessons}+{completions}"
                f"+{scholars}+{intakes}+{builders}"
                f"+{sum(cleared.values())}")
    return {"cleared_briefs": briefs, "cleared_routines": routines,
            "cleared_lessons": lessons,
            "cleared_completions": completions,
            "cleared_scholar": scholars,
            "cleared_intake": intakes,
            "cleared_builder": builders, **cleared,
            **tracker_snapshot(room, actor, now=now)}


def tracker_receipt(room, actor, now=None):
    """Proof receipt: counts, states and computed nextRuns, digested.
    The digest covers the canonical rows only, so re-exporting the
    same state yields the same digest."""
    snap = tracker_snapshot(room, actor, now=now)
    canonical = {
        "briefs": [[b["bot"], b["title"], b["version"], b["state"],
                    b["sent_at"], b["acked_at"], b["sends"]]
                   for b in snap["briefs"]],
        "routines": [[r["name"], r["cron"], r["tz"], r["enabled"],
                      r["model"], r["model_verdict"],
                      r["next_run"]["epoch"] if r["next_run"] else None,
                      r["next_run"]["local"] if r["next_run"] else None]
                     for r in snap["routines"]],
        "lesson_checks": [[l["bot"], l["lesson"], l["source"],
                           l["retrieval_drill"], l["yesterday_recall"],
                           l["verdict"], l["missing"]]
                          for l in snap["lesson_checks"]],
        "completion_checks": [[c["bot"], c["task"], c["claim"],
                               c["evidence"], c["tool_calls"],
                               c["max_tool_calls"], c["unchecked"],
                               c["verdict"], c["reasons"]]
                              for c in snap["completion_checks"]],
        "scholar_checks": [[s["bot"], s["day"], s["activity"],
                            s["lesson"], s["source"], s["what_changed"],
                            s["tokens_used"], s["token_budget"],
                            s["brief_acked"], s["verdict"], s["reasons"]]
                           for s in snap["scholar_checks"]],
        "intake_checks": [[i["bot"], i["run_label"], i["attempts"],
                           i["auth_failures"], i["provider_path"],
                           i["roundup_items"], i["log_path"],
                           i["inbox_sources"], i["synthetic_routed"],
                           i["model"], i["verdict"], i["reasons"]]
                          for i in snap["intake_checks"]],
        "builder_checks": [[b["bot"], b["brief_ref"],
                            b["brief_corrected_in"], b["worktrees"],
                            b["synthetic_pr_proof"],
                            b["command_receipt"], b["wandered"],
                            b["commands_executing"],
                            b["mcp_filesystem_empty"], b["verdict"],
                            b["reasons"]]
                           for b in snap["builder_checks"]],
        "hr_checks": [[h["bot"], h["auth_finished"], h["wandered"],
                       h["notes_receipt"], h["model"],
                       h["gh_batch_max"], h["verdict"], h["reasons"]]
                      for h in snap["hr_checks"]],
        "room_service_checks": [[r["bot"], r["attempts"],
                                 r["auth_failures"], r["audit_done"],
                                 r["audit_readonly"], r["deletions"],
                                 r["evidence"], r["model"],
                                 r["verdict"], r["reasons"]]
                                for r in snap["room_service_checks"]],
        "prefect_checks": [[p["bot"], p["claims_monitoring"],
                            p["bots_expected"], p["bots_acked"],
                            p["bots_model_verified"],
                            p["last_receipt"], p["tokens_used"],
                            p["token_budget"], p["verdict"],
                            p["reasons"]]
                           for p in snap["prefect_checks"]],
    }
    digest = hashlib.sha256(json.dumps(
        canonical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    room._audit(actor["id"], "tracker_receipt", digest[:12])
    return {"kind": "kevoroom-ack-routine-proof", "version": 1,
            "generated_at": snap["generated_at"],
            "counts": snap["counts"], "briefs": snap["briefs"],
            "routines": snap["routines"],
            "lesson_checks": snap["lesson_checks"],
            "completion_checks": snap["completion_checks"],
            "scholar_checks": snap["scholar_checks"],
            "intake_checks": snap["intake_checks"],
            "builder_checks": snap["builder_checks"],
            "hr_checks": snap["hr_checks"],
            "room_service_checks": snap["room_service_checks"],
            "prefect_checks": snap["prefect_checks"],
            "digest_sha256": digest}
