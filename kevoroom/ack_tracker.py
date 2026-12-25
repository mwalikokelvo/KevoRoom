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
  ``failed-receipt`` with reasons named.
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
                  if c["verdict"] == "failed-receipt")}
    return {"generated_at": now, "counts": counts, "briefs": briefs,
            "routines": routines, "lesson_checks": lessons,
            "completion_checks": completions}


def tracker_seed_synthetic(room, actor, now=None):
    """Explicit owner action only; idempotent. 13 synthetic bots
    (5 acked, 5 pending, 3 stale) + 3 sample routines (one generic-
    chain model flag) + 2 sample lesson checks (one flawed gloss the
    gate flags, one verified) + 3 sample completion checks
    (promise-only and over-budget failed receipts, one receipted)."""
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
    room.db.commit()
    room._audit(actor["id"], "tracker_clear_synthetic",
                f"{briefs}+{routines}+{lessons}+{cur.rowcount}")
    return {"cleared_briefs": briefs, "cleared_routines": routines,
            "cleared_lessons": lessons,
            "cleared_completions": cur.rowcount,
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
            "digest_sha256": digest}
