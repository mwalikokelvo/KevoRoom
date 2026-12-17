"""Always-on plumbing + independent eval verdicts for partner work.

Original implementation of mechanisms studied Dec 17 2026 (see
ALWAYS_ON.md for the dedup against automation/routines/desk/guard and
what was refused). Nothing copied; no network, no model call, no
executor or sender bundled -- callers supply those, this module owns
the state machines so a model never owns recurrence, retries, or its
own grade.

The pieces, and why each is shaped this way:

- Event inbox: one row = one event, UNIQUE(source, external_id), so a
  redelivered webhook is a no-op that is *named* as a duplicate (and a
  redelivery whose payload changed is flagged, never silently
  overwritten). Claims carry a lease; a crashed worker's claims return
  to pending instead of stranding work.
- Timers: a timer is a future event. Recurrence is computed by code in
  the timer's own wall-clock zone, so 09:00 stays 09:00 across DST; a
  failed downstream run cannot end the series because the next
  occurrence is stored before anyone runs anything. Missed while down:
  only the latest occurrence fires, only inside its grace window, and
  the skipped count is recorded -- a week offline never becomes seven
  stale briefings, and a wake time three days old never fires at all.
- Parked approvals: the exact action + arguments are stored with a
  SHA-256 at park time. The owner's yes executes *that stored call*;
  no model is re-asked to reconstruct it. Tampered arguments, expiry,
  and second use are all refused. An executor failure is terminal for
  that approval (uncertain outcome, never auto-retried).
- Outbox: a run never sends directly. One row per idempotency key,
  SILENT/empty produces no row, bounded backoff then dead, and the
  crash window (channel accepted, process died before marking sent)
  becomes ``uncertain`` and waits for the owner -- it is never resent
  on a guess, which is how double delivery happens.
- Eval verdicts: the proposer never grades its own change. A candidate
  is kept only if it beats the incumbent on the same frozen cases,
  fails no must-pass case, and any required judge actually ran --
  a skipped judge is not a pass. Equal keeps the incumbent.
- Status honesty: live / built-unverified / fake-only / skeleton, with
  a checker that refuses to call fake or UNVERIFIED evidence live.

Honest limits: timers fire only while a tick runs (no wake-from-sleep,
no OS alarm -- that backstop belongs to the device slice); zones beyond
the built-in table need the system IANA database (``zoneinfo``), and an
unknown zone is refused, never guessed.
"""
import calendar, hashlib, json, re, sqlite3
from datetime import date, datetime, timedelta, timezone

from .core import _id, _now, _scan

SCHEMA = """
CREATE TABLE IF NOT EXISTS ao_events(id TEXT PRIMARY KEY, source TEXT,
 external_id TEXT, kind TEXT, payload TEXT, payload_hash TEXT,
 status TEXT DEFAULT 'pending', claimant TEXT DEFAULT '',
 lease_until INTEGER DEFAULT 0, available_at INTEGER DEFAULT 0,
 attempts INTEGER DEFAULT 0, detail TEXT DEFAULT '',
 claim_token TEXT DEFAULT '',
 created INTEGER, updated INTEGER, UNIQUE(source, external_id));
CREATE TABLE IF NOT EXISTS ao_timers(id TEXT PRIMARY KEY, name TEXT UNIQUE,
 kind TEXT, at TEXT, tz TEXT, on_date TEXT DEFAULT '', weekday INTEGER,
 month_day INTEGER, grace_seconds INTEGER, payload TEXT,
 enabled INTEGER DEFAULT 1, next_utc INTEGER, next_key TEXT DEFAULT '',
 last_fired_key TEXT DEFAULT '', skipped_total INTEGER DEFAULT 0,
 created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS ao_approvals(id TEXT PRIMARY KEY, action TEXT,
 args_json TEXT, args_hash TEXT, reason TEXT, conversation TEXT DEFAULT '',
 requested_by TEXT, status TEXT DEFAULT 'parked', expires INTEGER,
 decided_by TEXT DEFAULT '', detail TEXT DEFAULT '',
 created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS ao_outbox(id TEXT PRIMARY KEY,
 idempotency_key TEXT UNIQUE, channel TEXT, body TEXT,
 status TEXT DEFAULT 'queued', attempts INTEGER DEFAULT 0,
 available_at INTEGER DEFAULT 0, claimed_at INTEGER DEFAULT 0,
 detail TEXT DEFAULT '', created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS ao_evals(id TEXT PRIMARY KEY, surface TEXT,
 title TEXT, proposer TEXT, grader TEXT, cases_json TEXT, cases_hash TEXT,
 baseline_pass INTEGER, candidate_pass INTEGER, decision TEXT,
 reasons TEXT, promoted INTEGER DEFAULT 0, created INTEGER);
"""

MAX_PAYLOAD = 20000
EVENT_BACKOFF = (30, 300, 1800)
OUTBOX_BACKOFF = (10, 60, 600, 3600)
TIMER_KINDS = ("once", "daily", "weekdays", "weekly", "monthly")
EVAL_SURFACES = ("memory", "skill", "code", "model", "prompt")
STATUS_STATES = ("live", "built-unverified", "fake-only", "skeleton")
# Failure-drill bounds (FAILURE_DRILLS.md): a 4-partner room, so these
# are "consumer is behind, say so" caps, not scale machinery.
MAX_PENDING_PER_SOURCE = 500
MAX_OUTBOX_WAITING = 500
EXECUTING_STALE_SECONDS = 900


class RateLimited(Exception):
    """A sender may raise this (or any exception carrying a
    ``retry_after`` attribute) for a channel 429. Honoured exactly:
    the row waits at least that long and the refusal does not burn
    its dead-letter budget -- being told to slow down is not a
    delivery failure."""

    def __init__(self, retry_after, message="rate limited"):
        super().__init__(message)
        self.retry_after = retry_after


def _jitter(row_id, attempt, base):
    """Deterministic retry spread: same row+attempt always lands on
    the same second (tests need no sleeps or seeds), but a backlog
    that failed together does not retry in the same second."""
    spread = max(1, min(300, base // 2))
    digest = hashlib.sha256(f"{row_id}:{attempt}".encode()).hexdigest()
    return int(digest[:8], 16) % spread


def _lease(value, high):
    if isinstance(value, bool):
        raise ValueError("lease_seconds must be an integer")
    try:
        value = int(value)
    except (TypeError, ValueError):
        raise ValueError("lease_seconds must be an integer")
    if not 10 <= value <= high:
        raise ValueError(f"lease_seconds must be 10..{high} "
                         "(a negative or endless lease is a bug, "
                         "refused rather than clamped quietly)")
    return value


def _ensure(room):
    room.db.executescript(SCHEMA)
    cols = {r[1] for r in room.db.execute("PRAGMA table_info(ao_events)")}
    if "claim_token" not in cols:  # fencing token, added Dec 17 drills
        room.db.execute("ALTER TABLE ao_events ADD COLUMN "
                        "claim_token TEXT DEFAULT ''")
    room.db.commit()


def _active(room, actor):
    agent = room._agent(actor["id"])
    if agent["revoked"]:
        raise PermissionError("agent revoked")
    return agent


def _paused(room):
    g = room.db.execute(
        "SELECT value FROM settings WHERE key='global_paused'").fetchone()
    return bool(g and g[0] == "1")


def _canonical(value, field="payload"):
    """Strict JSON: string keys, finite numbers, bounded, secret-scanned.
    Returns (text, sha256). The stored text is the thing that gets
    hashed, compared, and (for approvals) executed -- one form only."""
    def check(v):
        if isinstance(v, dict):
            if not all(isinstance(k, str) for k in v):
                raise ValueError(f"{field} keys must be strings")
            for x in v.values():
                check(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                check(x)
        elif not isinstance(v, (str, int, float, bool)) and v is not None:
            raise ValueError(f"{field} must be plain JSON data")
    check(value)
    try:
        text = json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be finite plain JSON data")
    if len(text) > MAX_PAYLOAD:
        raise ValueError(f"{field} too large (max {MAX_PAYLOAD} chars)")
    _scan(text)
    return text, hashlib.sha256(text.encode()).hexdigest()


def _safe_detail(value):
    detail = str(value or "")[:300]
    try:
        _scan(detail)
    except ValueError:
        return "[withheld: secret-like]"
    return detail


def _text(value, field, limit=300):
    value = str(value or "").strip()
    if not value or len(value) > limit:
        raise ValueError(f"{field} required (max {limit} chars)")
    _scan(value)
    return value


# -- time zones ---------------------------------------------------------------
# zoneinfo when the system has an IANA database; a small built-in table
# otherwise (Windows Python ships no tz database, and the core stays
# stdlib-only). Built-in DST is the post-2007 US rule; anything else
# unknown is refused rather than guessed.
_US = {  # zone -> (standard offset hours, observes DST)
    "America/New_York": (-5, True), "America/Chicago": (-6, True),
    "America/Denver": (-7, True), "America/Los_Angeles": (-8, True),
    "America/Anchorage": (-9, True), "America/Phoenix": (-7, False),
    "Pacific/Honolulu": (-10, False), "Africa/Nairobi": (3, False),
    "UTC": (0, False),
}


def _nth_weekday(year, month, weekday, n):
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _us_offset(std_hours, dst, ts):
    if not dst:
        return std_hours * 3600
    year = datetime.fromtimestamp(ts, timezone.utc).year
    for y in (year - 1, year, year + 1):
        # DST: 2nd Sunday of March 02:00 standard -> 1st Sunday of
        # November 02:00 daylight, both expressed in UTC.
        start_d = _nth_weekday(y, 3, 6, 2)
        end_d = _nth_weekday(y, 11, 6, 1)
        start = calendar.timegm(start_d.timetuple()) + 2 * 3600 - std_hours * 3600
        end = calendar.timegm(end_d.timetuple()) + 2 * 3600 - (std_hours + 1) * 3600
        if start <= ts < end:
            return (std_hours + 1) * 3600
    return std_hours * 3600


class _Zone:
    def __init__(self, name):
        self.name = _text(name, "tz", 60)
        self._zi = None
        m = re.fullmatch(r"([+-])(\d{2}):(\d{2})", self.name)
        if m:
            sign = 1 if m.group(1) == "+" else -1
            hours, mins = int(m.group(2)), int(m.group(3))
            if hours > 14 or mins > 59 or (hours == 14 and mins):
                raise ValueError(f"bad fixed offset {self.name!r}")
            self._fixed = sign * (hours * 3600 + mins * 60)
            return
        self._fixed = None
        try:
            from zoneinfo import ZoneInfo
            self._zi = ZoneInfo(self.name)
        except Exception:
            self._zi = None
        if self._zi is None and self.name not in _US:
            raise ValueError(
                f"unknown time zone {self.name!r} (no IANA database here; "
                f"built in: {', '.join(sorted(_US))}, or a fixed +HH:MM)")

    def offset_at(self, ts):
        if self._fixed is not None:
            return self._fixed
        if self._zi is not None:
            return int(datetime.fromtimestamp(ts, timezone.utc)
                       .astimezone(self._zi).utcoffset().total_seconds())
        return _us_offset(*_US[self.name], ts)

    def local_date(self, ts):
        return datetime.fromtimestamp(ts + self.offset_at(ts),
                                      timezone.utc).date()

    def to_utc(self, day, hour, minute):
        """Wall time -> epoch. Ambiguous (fall-back) takes the first
        occurrence, so it fires once; nonexistent (spring-forward)
        shifts forward by the gap, so 02:30 becomes 03:30 local rather
        than vanishing or firing an hour early."""
        naive = calendar.timegm(day.timetuple()) + hour * 3600 + minute * 60
        offsets = {self.offset_at(naive + d)
                   for d in (-2 * 86400, -86400, 0, 86400, 2 * 86400)}
        valid = sorted(naive - o for o in offsets
                       if self.offset_at(naive - o) == o)
        if valid:
            return valid[0]
        return naive - self.offset_at(naive - 86400)  # in the gap


# -- event inbox ----------------------------------------------------------------
def record_event(room, actor, source, external_id, kind="event",
                 payload=None, now=None):
    """Insert one event; a redelivery is a named no-op. A redelivery
    whose payload differs is flagged and the original kept -- the first
    accepted copy is the record, later copies cannot rewrite history."""
    _ensure(room)
    _active(room, actor)
    now = _now() if now is None else int(now)
    source = _text(source, "source", 60)
    external_id = _text(external_id, "external_id", 200)
    kind = _text(kind, "kind", 60)
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    text, digest = _canonical(payload)
    row = room.db.execute(
        "SELECT * FROM ao_events WHERE source=? AND external_id=?",
        (source, external_id)).fetchone()
    if row:
        return {"id": row["id"], "duplicate": True,
                "payload_mismatch": row["payload_hash"] != digest,
                "status": row["status"]}
    waiting = room.db.execute(
        "SELECT COUNT(*) FROM ao_events WHERE source=? AND "
        "status IN ('pending','claimed')", (source,)).fetchone()[0]
    if waiting >= MAX_PENDING_PER_SOURCE:
        raise PermissionError(
            f"inbox full for source {source!r}: {waiting} events "
            "waiting, consumer behind; new events refused, "
            "redeliveries of known events still answered")
    eid = _id()
    try:
        room.db.execute(
            "INSERT INTO ao_events(id,source,external_id,kind,payload,"
            "payload_hash,available_at,created,updated) VALUES(?,?,?,?,?,?,?,?,?)",
            (eid, source, external_id, kind, text, digest, now, now, now))
        room.db.commit()
    except sqlite3.IntegrityError:  # lost a race; unique row is the record
        room.db.rollback()
        row = room.db.execute(
            "SELECT * FROM ao_events WHERE source=? AND external_id=?",
            (source, external_id)).fetchone()
        if not row:
            raise
        return {"id": row["id"], "duplicate": True,
                "payload_mismatch": row["payload_hash"] != digest,
                "status": row["status"]}
    return {"id": eid, "duplicate": False, "payload_mismatch": False,
            "status": "pending"}


def claim_events(room, actor, limit=10, lease_seconds=600, now=None):
    """Claim due pending events under a lease. Expired claims (crashed
    or vanished worker) return to pending first, so restart recovery
    needs no special path."""
    _ensure(room)
    agent = _active(room, actor)
    now = _now() if now is None else int(now)
    limit = max(1, min(int(limit), 100))
    lease = _lease(lease_seconds, 86400)
    # An expired claim is a failed attempt, counted here: a worker
    # that crashes before fail_event every time (the poison shape
    # polite failures never show) spends the same budget and dies
    # visible instead of crash-looping forever. Recovery stays
    # immediate -- no extra backoff on top of the lost lease.
    for r in room.db.execute(
            "SELECT id, attempts FROM ao_events WHERE status='claimed' "
            "AND lease_until<=?", (now,)).fetchall():
        attempts = r["attempts"] + 1
        if attempts > len(EVENT_BACKOFF):
            room.db.execute(
                "UPDATE ao_events SET status='dead', attempts=?, "
                "claimant='', claim_token='', detail=?, updated=? "
                "WHERE id=? AND status='claimed' AND lease_until<=?",
                (attempts,
                 f"lease expired without finishing (attempt {attempts}); "
                 "crash-loop budget spent, owner may requeue",
                 now, r["id"], now))
        else:
            room.db.execute(
                "UPDATE ao_events SET status='pending', attempts=?, "
                "claimant='', claim_token='', updated=? WHERE id=? "
                "AND status='claimed' AND lease_until<=?",
                (attempts, now, r["id"], now))
    room.db.commit()
    rows = room.db.execute(
        "SELECT * FROM ao_events WHERE status='pending' AND available_at<=? "
        "ORDER BY created, id LIMIT ?", (now, limit)).fetchall()
    claimed = []
    for r in rows:
        try:
            payload = json.loads(r["payload"])
        except (ValueError, TypeError):
            # One corrupt row dies named; it never aborts the claim.
            room.db.execute(
                "UPDATE ao_events SET status='dead', detail=?, updated=? "
                "WHERE id=? AND status='pending'",
                ("corrupt payload JSON; isolated, owner may inspect",
                 now, r["id"]))
            continue
        token = _id() + _id()  # fencing: minted per claim, never reused
        cur = room.db.execute(
            "UPDATE ao_events SET status='claimed', claimant=?, "
            "claim_token=?, lease_until=?, updated=? WHERE id=? "
            "AND status='pending'",
            (agent["id"], token, now + lease, now, r["id"]))
        if cur.rowcount == 1:
            claimed.append({"id": r["id"], "source": r["source"],
                            "external_id": r["external_id"], "kind": r["kind"],
                            "payload": payload, "attempts": r["attempts"],
                            "claim_token": token, "lease_until": now + lease})
    room.db.commit()
    return claimed

def _claimed_event(room, actor, event_id, claim_token, now):
    """Fencing: claimant id alone is not proof. The write must carry
    this claim's token (a restarted bot's zombie incarnation holds
    the old one) and land inside the lease (an expired holder that
    nobody reclaimed yet still cannot write)."""
    agent = _active(room, actor)
    r = room.db.execute("SELECT * FROM ao_events WHERE id=?",
                        (event_id,)).fetchone()
    if not r:
        raise ValueError("unknown event")
    if r["status"] != "claimed" or r["claimant"] != agent["id"]:
        raise PermissionError("only the current claimant can finish an event")
    if not claim_token or claim_token != r["claim_token"]:
        raise PermissionError("claim token does not match the current "
                              "claim; a stale incarnation cannot write")
    if r["lease_until"] <= now:
        raise PermissionError("claim lease has expired; reclaim before "
                              "finishing, expired holders cannot write")
    return r, agent


def complete_event(room, actor, event_id, detail="", now=None,
                   claim_token=None):
    _ensure(room)
    now = _now() if now is None else int(now)
    _, agent = _claimed_event(room, actor, event_id, claim_token, now)
    cur = room.db.execute(
        "UPDATE ao_events SET status='done', claim_token='', detail=?, "
        "updated=? WHERE id=? AND status='claimed' AND claimant=? "
        "AND claim_token=? AND lease_until>?",
        (_safe_detail(detail), now, event_id, agent["id"], claim_token, now))
    room.db.commit()
    if cur.rowcount != 1:
        raise PermissionError("claim changed; event not finished by you")
    return {"id": event_id, "status": "done"}


def fail_event(room, actor, event_id, detail="", now=None,
               claim_token=None):
    """Bounded retry with backoff, then dead and visible -- a poison
    event cannot spin a worker forever or vanish quietly."""
    _ensure(room)
    now = _now() if now is None else int(now)
    r, agent = _claimed_event(room, actor, event_id, claim_token, now)
    attempts = r["attempts"] + 1
    if attempts > len(EVENT_BACKOFF):
        status, available = "dead", now
    else:
        base = EVENT_BACKOFF[attempts - 1]
        status = "pending"
        available = now + base + _jitter(event_id, attempts, base)
    cur = room.db.execute(
        "UPDATE ao_events SET status=?, attempts=?, available_at=?, "
        "claimant='', claim_token='', detail=?, updated=? WHERE id=? "
        "AND status='claimed' AND claimant=? AND claim_token=? "
        "AND lease_until>?",
        (status, attempts, available, _safe_detail(detail), now, event_id,
         agent["id"], claim_token, now))
    room.db.commit()
    if cur.rowcount != 1:
        raise PermissionError("claim changed; event not finished by you")
    return {"id": event_id, "status": status, "attempts": attempts,
            "available_at": available}


# -- timers -----------------------------------------------------------------------
def _matches(kind, day, weekday, month_day):
    if kind == "daily":
        return True
    if kind == "weekdays":
        return day.weekday() < 5
    if kind == "weekly":
        return day.weekday() == weekday
    if kind == "monthly":
        # The 31st clamps to the month's last day, named here so nobody
        # discovers February by surprise.
        return day.day == min(month_day,
                              calendar.monthrange(day.year, day.month)[1])
    return False


def _next_occurrence(spec, after):
    """First occurrence strictly after ``after`` as (utc, local-date key),
    or None. Pure code; no model ever computes a recurrence."""
    zone = _Zone(spec["tz"])
    hour, minute = (int(x) for x in spec["at"].split(":"))
    if spec["kind"] == "once":
        day = date.fromisoformat(spec["on_date"])
        ts = zone.to_utc(day, hour, minute)
        return (ts, day.isoformat()) if ts > after else None
    start = zone.local_date(after) - timedelta(days=1)
    for i in range(400):
        day = start + timedelta(days=i)
        if _matches(spec["kind"], day, spec.get("weekday"),
                    spec.get("month_day")):
            ts = zone.to_utc(day, hour, minute)
            if ts > after:
                return ts, day.isoformat()
    return None


def create_timer(room, actor, name, kind, at, tz, on_date=None, weekday=None,
                 month_day=None, grace_seconds=43200, payload=None, now=None):
    """Owner-only wall-clock timer. ``at`` is local HH:MM in ``tz``;
    grace is how late the latest missed occurrence may still fire."""
    _ensure(room)
    room._require_owner(actor)
    now = _now() if now is None else int(now)
    name = _text(name, "name", 120)
    if kind not in TIMER_KINDS:
        raise ValueError(f"kind must be one of {', '.join(TIMER_KINDS)}")
    m = re.fullmatch(r"(\d{2}):(\d{2})", str(at or ""))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError("at must be HH:MM (24-hour local wall time)")
    _Zone(tz)  # refuse an unknown zone at creation, not at fire time
    if kind == "once":
        try:
            day = date.fromisoformat(str(on_date or ""))
        except ValueError:
            raise ValueError("a one-shot timer needs on_date YYYY-MM-DD")
        on_date = day.isoformat()
    else:
        on_date = ""
    if kind == "weekly" and (not isinstance(weekday, int)
                             or isinstance(weekday, bool)
                             or not 0 <= weekday <= 6):
        raise ValueError("weekly needs weekday 0..6 (Monday=0)")
    if kind == "monthly" and (not isinstance(month_day, int)
                              or isinstance(month_day, bool)
                              or not 1 <= month_day <= 31):
        raise ValueError("monthly needs month_day 1..31")
    grace = int(grace_seconds)
    if not 0 <= grace <= 7 * 86400:
        raise ValueError("grace_seconds must be 0..604800")
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    text, _ = _canonical(payload)
    spec = {"kind": kind, "at": at, "tz": tz, "on_date": on_date,
            "weekday": weekday, "month_day": month_day}
    nxt = _next_occurrence(spec, now)
    if not nxt:
        raise ValueError("timer has no future occurrence (past one-shots "
                         "are refused, not fired late)")
    if kind == "once" and nxt[0] > now + 366 * 86400:
        raise ValueError("one-shot timers are capped at a year out")
    tid = _id()
    try:
        room.db.execute(
            "INSERT INTO ao_timers(id,name,kind,at,tz,on_date,weekday,"
            "month_day,grace_seconds,payload,next_utc,next_key,created,updated)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (tid, name, kind, at, tz, on_date, weekday, month_day, grace,
             text, nxt[0], nxt[1], now, now))
        room.db.commit()
    except sqlite3.IntegrityError:
        room.db.rollback()
        raise ValueError(f"a timer named {name!r} already exists")
    room._audit(actor["id"], "create_timer", name)
    return {"id": tid, "name": name, "next_utc": nxt[0], "next_key": nxt[1]}


def cancel_timer(room, actor, timer_id, now=None):
    _ensure(room)
    room._require_owner(actor)
    cur = room.db.execute(
        "UPDATE ao_timers SET enabled=0, updated=? WHERE id=? OR name=?",
        (_now() if now is None else int(now), timer_id, timer_id))
    room.db.commit()
    if cur.rowcount != 1:
        raise ValueError("unknown timer")
    return {"ok": True}


def list_timers(room, actor):
    _ensure(room)
    room._require_owner(actor)
    return [dict(r) for r in room.db.execute(
        "SELECT id,name,kind,at,tz,on_date,weekday,month_day,grace_seconds,"
        "enabled,next_utc,next_key,last_fired_key,skipped_total "
        "FROM ao_timers ORDER BY name")]


def timers_tick(room, actor, now=None):
    """Fire due timers into the inbox. Idempotent per occurrence
    (``timer:<id>:<local date>``), so a double tick, a restart, or two
    tickers cannot double-fire. Event and series advance both land
    before downstream work runs, so a failing job never ends it."""
    _ensure(room)
    owner = room._require_owner(actor)
    now = _now() if now is None else int(now)
    if _paused(room):
        return {"paused": True, "fired": [], "skipped": [], "errors": []}
    fired, skipped, errors = [], [], []
    due = [dict(r) for r in room.db.execute(
        "SELECT * FROM ao_timers WHERE enabled=1 AND next_utc IS NOT NULL "
        "AND next_utc<=? ORDER BY next_utc", (now,))]
    for t in due:
        try:
            spec = {"kind": t["kind"], "at": t["at"], "tz": t["tz"],
                    "on_date": t["on_date"], "weekday": t["weekday"],
                    "month_day": t["month_day"]}
            # Walk every due occurrence, however long the downtime: a cap
            # here would leave `cur` still in the past and a naive update
            # could disable a live series. Daily for a decade is ~3650
            # cheap steps; the loop ends because occurrences strictly rise.
            occurrences, cur = [], (t["next_utc"], t["next_key"])
            while cur and cur[0] <= now:
                occurrences.append(cur)
                nxt = _next_occurrence(spec, cur[0])
                if nxt and nxt[0] <= cur[0]:  # never spin on a bad spec
                    raise ValueError(f"timer {t['name']!r} does not advance")
                cur = nxt
            latest = occurrences[-1]
            within = now - latest[0] <= t["grace_seconds"]
            n_skipped = len(occurrences) - (1 if within else 0)
            # A recurring series is disabled only if it truly has no future
            # occurrence; a one-shot that never fired ends expired, named.
            ended = cur is None
            # Record the idempotent event first, then advance the series,
            # both before any downstream work runs: a crash between the two
            # retries into the same deduped event instead of losing the
            # fire, and a failing job never ends the schedule.
            ev = None
            if within:
                ev = record_event(
                    room, owner, "timer", f"timer:{t['id']}:{latest[1]}",
                    kind="timer", now=now, payload={
                        "timer": t["name"], "scheduled_for": latest[0],
                        "local_date": latest[1], "late_seconds": now - latest[0],
                        "skipped_before": n_skipped,
                        "data": json.loads(t["payload"])})
            upd = room.db.execute(
                "UPDATE ao_timers SET next_utc=?, next_key=?, enabled=?, "
                "skipped_total=skipped_total+?, last_fired_key=?, updated=? "
                "WHERE id=? AND next_utc=?",
                (cur[0] if cur else None, cur[1] if cur else "",
                 0 if ended else 1, n_skipped,
                 latest[1] if within else t["last_fired_key"], now,
                 t["id"], t["next_utc"]))
            room.db.commit()
            if upd.rowcount != 1:
                continue  # another ticker advanced this series; it owns the report
            if n_skipped:
                entry = {"timer": t["name"], "occurrences": n_skipped,
                         "why": "older than grace" if not within
                         else "only the latest missed occurrence fires"}
                if ended and not within:
                    entry["state"] = "expired: one-shot never fired"
                skipped.append(entry)
            if ev is not None:
                fired.append({"timer": t["name"], "event_id": ev["id"],
                              "duplicate": ev["duplicate"],
                              "late_seconds": now - latest[0]})
        except Exception as e:
            # One poison timer (corrupt payload, bad spec) errors
            # named every tick and blocks nothing else; it is not
            # auto-disabled -- the owner sees it and cancels it.
            room.db.rollback()
            errors.append({"timer": t["name"],
                           "why": _safe_detail(f"{type(e).__name__}: {e}")})
    return {"paused": False, "fired": fired, "skipped": skipped,
            "errors": errors}


# -- parked approvals ---------------------------------------------------------------
def park_approval(room, actor, action, args, reason, conversation="",
                  ttl_seconds=72 * 3600, now=None):
    """Store the exact call for the owner's yes. One parked call per
    conversation, so a yes can never be ambiguous about what it
    approves. No executor ships in this module; wiring decides which
    actions exist at all.

    The request reply and bot actions and their conversations are
    reserved:
    only requests.draft_reply may park one, after its closed,
    reply_to, one-draft, and channel checks. Parking it directly
    here would bypass those checks."""
    if (str(action or "").strip().lower() == "request.reply"
            or str(conversation or "").strip().lower().startswith(
                "request:")):
        raise PermissionError(
            "request replies are reserved: use requests.draft_reply "
            "so its checks run; direct parking is refused")
    if (str(action or "").strip().lower().startswith("bot.")
            or str(conversation or "").strip().lower().startswith(
                ("bot:", "bot-text:"))):
        raise PermissionError(
            "bot calls are reserved: use bots.run_bot / bots.missed_call "
            "so the bot gates run; direct parking is refused")
    return _park_reserved(room, actor, action, args, reason,
                          conversation=conversation,
                          ttl_seconds=ttl_seconds, now=now)


def _park_reserved(room, actor, action, args, reason, conversation="",
                   ttl_seconds=72 * 3600, now=None):
    """The park insert itself. Private: park_approval guards the
    ordinary path; only requests.draft_reply and bots call this
    for a reserved reply or bot call."""
    _ensure(room)
    agent = _active(room, actor)
    now = _now() if now is None else int(now)
    action = str(action or "").strip()
    if not re.fullmatch(r"[a-z][a-z0-9_.-]{1,60}", action):
        raise ValueError("action must be a plain dotted name")
    if not isinstance(args, dict):
        raise ValueError("args must be an object")
    reason = _text(reason, "reason", 500)
    conversation = str(conversation or "").strip()[:120]
    ttl = int(ttl_seconds)
    if not 60 <= ttl <= 7 * 86400:
        raise ValueError("ttl_seconds must be 60..604800")
    text, _ = _canonical(args, "args")
    digest = hashlib.sha256(f"{action}\n{text}".encode()).hexdigest()
    if conversation and room.db.execute(
            "SELECT 1 FROM ao_approvals WHERE conversation=? AND "
            "status='parked' AND expires>?", (conversation, now)).fetchone():
        raise ValueError("that conversation already has a parked call; "
                         "decide it before parking another")
    aid = _id()
    room.db.execute(
        "INSERT INTO ao_approvals(id,action,args_json,args_hash,reason,"
        "conversation,requested_by,expires,created,updated) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (aid, action, text, digest, reason, conversation, agent["id"],
         now + ttl, now, now))
    room.db.commit()
    return {"id": aid, "action": action, "args_hash": digest,
            "expires": now + ttl, "status": "parked"}


def _approval(room, approval_id):
    r = room.db.execute("SELECT * FROM ao_approvals WHERE id=?",
                        (approval_id,)).fetchone()
    if not r:
        raise ValueError("unknown approval")
    return dict(r)


def approve_parked(room, actor, approval_id, executors, now=None):
    """The owner's yes executes the stored call exactly -- same action,
    same arguments, verified against the park-time hash. Nothing is
    re-asked of a model, and a yes from anyone else counts for nothing
    because only the owner reaches this line."""
    _ensure(room)
    owner = room._require_owner(actor)
    now = _now() if now is None else int(now)
    r = _approval(room, approval_id)
    if r["status"] != "parked":
        raise ValueError(f"approval is {r['status']}, not parked "
                         "(allow-once: a decided call never runs again)")
    if now > r["expires"]:
        cur = room.db.execute(
            "UPDATE ao_approvals SET status='expired', updated=? "
            "WHERE id=? AND status='parked'", (now, approval_id))
        room.db.commit()
        if cur.rowcount != 1:
            raise ValueError("approval state changed; nothing executed")
        raise ValueError("approval expired: waiting is not consent, "
                         "park it again so the owner sees fresh arguments")
    digest = hashlib.sha256(
        f"{r['action']}\n{r['args_json']}".encode()).hexdigest()
    if digest != r["args_hash"]:
        cur = room.db.execute(
            "UPDATE ao_approvals SET status='tampered', updated=? "
            "WHERE id=? AND status='parked'", (now, approval_id))
        room.db.commit()
        if cur.rowcount != 1:
            raise ValueError("approval state changed; nothing executed")
        room._audit(owner["id"], "approval_tampered", r["action"])
        raise PermissionError("stored arguments no longer match the "
                              "park-time hash; refused, nothing executed")
    if not isinstance(executors, dict) or r["action"] not in executors:
        raise ValueError(f"no executor wired for {r['action']!r}; "
                         "the call stays parked")
    cur = room.db.execute(
        "UPDATE ao_approvals SET status='executing', decided_by=?, "
        "updated=? WHERE id=? AND status='parked'",
        (owner["id"], now, approval_id))
    room.db.commit()
    if cur.rowcount != 1:
        raise ValueError("approval state changed; nothing executed")
    try:
        result = executors[r["action"]](json.loads(r["args_json"]))
    except Exception as e:
        # Terminal, not retried: the outcome may be half-done, and only
        # a human looking at the real thing can say what happens next.
        room.db.execute(
            "UPDATE ao_approvals SET status='failed', detail=?, updated=? "
            "WHERE id=? AND status='executing'",
            (_safe_detail(f"{type(e).__name__}: {e}"), now, approval_id))
        room.db.commit()
        return {"id": approval_id, "status": "failed",
                "why": "executor raised; outcome uncertain, never "
                       "auto-retried -- check the real thing first"}
    detail = _safe_detail(result) if result is not None else ""
    room.db.execute(
        "UPDATE ao_approvals SET status='executed', detail=?, updated=? "
        "WHERE id=? AND status='executing'", (detail, now, approval_id))
    room.db.commit()
    room._audit(owner["id"], "approval_executed", r["action"])
    return {"id": approval_id, "status": "executed", "action": r["action"],
            "args": json.loads(r["args_json"]), "detail": detail}


def reject_parked(room, actor, approval_id, now=None):
    _ensure(room)
    owner = room._require_owner(actor)
    now = _now() if now is None else int(now)
    cur = room.db.execute(
        "UPDATE ao_approvals SET status='rejected', decided_by=?, "
        "updated=? WHERE id=? AND status='parked'",
        (owner["id"], now, approval_id))
    room.db.commit()
    if cur.rowcount != 1:
        raise ValueError("approval is not parked")
    return {"id": approval_id, "status": "rejected"}


# -- outbox -------------------------------------------------------------------------
def enqueue_outbox(room, actor, idempotency_key, channel, body, now=None):
    """One row per key. Empty or SILENT is a first-class decision to say
    nothing, and produces no row at all.

    The request reply path is reserved: a ``request:`` channel or a
    ``request-reply:`` key is refused here, so a reply to an outside
    person can reach the send queue only through the owner-approved
    flow in requests.py, never by ordinary queueing. API-surface
    guarantee for trusted in-process partners, not a sandbox."""
    if (str(channel or "").strip().lower().startswith("request:")
            or str(idempotency_key or "").strip().lower().startswith(
                "request-reply:")):
        raise PermissionError(
            "request replies are reserved: draft one and let the owner "
            "approve the exact text (requests.py); ordinary queueing "
            "cannot send to an outside person")
    return _enqueue_reserved(room, actor, idempotency_key, channel, body,
                             now=now)


def _enqueue_reserved(room, actor, idempotency_key, channel, body, now=None,
                      commit=True):
    """The outbox insert itself. Private: enqueue_outbox guards the
    ordinary path; only the request approval executor calls this with
    a reserved channel or key. commit=False lets a caller that has
    already ensured the schema make the insert atomic with its own
    state change: either both land or neither does."""
    if commit:
        _ensure(room)
    _active(room, actor)
    now = _now() if now is None else int(now)
    body = str(body or "").strip()
    if not body or body == "SILENT":
        return {"queued": False, "reason": "silent: no row, no send"}
    if len(body) > 4000:
        raise ValueError("body too large (max 4000 chars)")
    _scan(body)
    key = _text(idempotency_key, "idempotency_key", 200)
    channel = _text(channel, "channel", 60)
    row = room.db.execute("SELECT * FROM ao_outbox WHERE idempotency_key=?",
                          (key,)).fetchone()
    if row:
        return {"queued": True, "id": row["id"], "duplicate": True,
                "status": row["status"],
                "payload_mismatch": row["body"] != body
                or row["channel"] != channel}
    if commit:  # reserved owner-approved replies are never capped out
        waiting = room.db.execute(
            "SELECT COUNT(*) FROM ao_outbox WHERE status IN "
            "('queued','retry','sending')").fetchone()[0]
        if waiting >= MAX_OUTBOX_WAITING:
            raise PermissionError(
                f"outbox full: {waiting} sends waiting, channel "
                "behind; new rows refused, duplicates still answered")
    oid = _id()
    try:
        room.db.execute(
            "INSERT INTO ao_outbox(id,idempotency_key,channel,body,"
            "available_at,created,updated) VALUES(?,?,?,?,?,?,?)",
            (oid, key, channel, body, now, now, now))
        if commit:
            room.db.commit()
    except sqlite3.IntegrityError:  # lost a race; the unique row wins
        room.db.rollback()
        row = room.db.execute(
            "SELECT * FROM ao_outbox WHERE idempotency_key=?",
            (key,)).fetchone()
        return {"queued": True, "id": row["id"], "duplicate": True,
                "status": row["status"],
                "payload_mismatch": row["body"] != body
                or row["channel"] != channel}
    return {"queued": True, "id": oid, "duplicate": False, "status": "queued"}


def send_outbox(room, actor, sender, now=None, lease_seconds=120,
                limit=50):
    """Send due rows through ``sender(message)``; the message carries
    its idempotency key so a channel that can dedup, does. A row found
    mid-send past its lease is ``uncertain`` -- the channel may already
    have it -- and is never resent without the owner saying so."""
    _ensure(room)
    room._require_owner(actor)
    now = _now() if now is None else int(now)
    if _paused(room):
        return {"paused": True, "sent": [], "retried": [], "dead": [],
                "uncertain": []}
    lease = _lease(lease_seconds, 3600)
    limit = max(1, min(int(limit), 500))
    uncertain = []
    for r in room.db.execute(
            "SELECT id FROM ao_outbox WHERE status='sending' "
            "AND claimed_at<=?", (now - lease,)).fetchall():
        cur = room.db.execute(
            "UPDATE ao_outbox SET status='uncertain', updated=? WHERE "
            "id=? AND status='sending' AND claimed_at<=?",
            (now, r["id"], now - lease))
        if cur.rowcount == 1:
            uncertain.append(r["id"])
    room.db.commit()
    sent, retried, dead = [], [], []
    due = [dict(r) for r in room.db.execute(
        "SELECT * FROM ao_outbox WHERE status IN ('queued','retry') "
        "AND available_at<=? ORDER BY created, id LIMIT ?",
        (now, limit))]  # a backlog drains over ticks, never one herd
    for r in due:
        cur = room.db.execute(
            "UPDATE ao_outbox SET status='sending', claimed_at=?, "
            "attempts=attempts+1, updated=? WHERE id=? AND status IN "
            "('queued','retry')", (now, now, r["id"]))
        room.db.commit()
        if cur.rowcount != 1:
            continue
        attempts = r["attempts"] + 1
        try:
            ok = sender({"id": r["id"], "channel": r["channel"],
                         "body": r["body"],
                         "idempotency_key": r["idempotency_key"],
                         "attempt": attempts})
            if ok is False:
                raise RuntimeError("sender refused")
        except Exception as e:
            # The reason stays in the row, never in a user-facing message.
            keep_attempts, entry = attempts, None
            retry_after = getattr(e, "retry_after", None)
            if isinstance(retry_after, bool) or not isinstance(
                    retry_after, (int, float)):
                retry_after = None
            if retry_after is not None:
                # Channel 429: wait at least as long as told, spread
                # the herd deterministically, burn no budget.
                told = max(1, min(int(retry_after), 86400))
                base = max(told, OUTBOX_BACKOFF[
                    min(attempts, len(OUTBOX_BACKOFF)) - 1])
                status, keep_attempts = "retry", r["attempts"]
                available = now + base + _jitter(r["id"], attempts, base)
                detail = _safe_detail(
                    f"rate limited; retry after {told}s honoured: {e}")
                entry = {"id": r["id"], "attempts": keep_attempts,
                         "available_at": available, "rate_limited": True}
                retried.append(entry)
            elif attempts > len(OUTBOX_BACKOFF):
                status, available = "dead", now
                detail = _safe_detail(f"{type(e).__name__}: {e}")
                dead.append(r["id"])
            else:
                base = OUTBOX_BACKOFF[attempts - 1]
                status = "retry"
                available = now + base + _jitter(r["id"], attempts, base)
                detail = _safe_detail(f"{type(e).__name__}: {e}")
                retried.append({"id": r["id"], "attempts": attempts,
                                "available_at": available})
            cur = room.db.execute(
                "UPDATE ao_outbox SET status=?, attempts=?, "
                "available_at=?, detail=?, updated=? WHERE id=? "
                "AND status='sending'",
                (status, keep_attempts, available, detail, now, r["id"]))
            room.db.commit()
            if cur.rowcount != 1:  # row moved under us; claim nothing
                dead[:] = [x for x in dead if x != r["id"]]
                retried[:] = [x for x in retried if x["id"] != r["id"]]
            continue
        cur = room.db.execute(
            "UPDATE ao_outbox SET status='sent', updated=? WHERE id=? "
            "AND status='sending'", (now, r["id"]))
        room.db.commit()
        if cur.rowcount == 1:
            sent.append(r["id"])
    return {"paused": False, "sent": sent, "retried": retried,
            "dead": dead, "uncertain": uncertain}


def resolve_uncertain(room, actor, outbox_id, decision, now=None):
    """Only the owner closes the crash window: it either arrived
    (mark_sent) or a resend is knowingly accepted (resend)."""
    _ensure(room)
    room._require_owner(actor)
    now = _now() if now is None else int(now)
    if decision not in ("mark_sent", "resend"):
        raise ValueError("decision must be mark_sent or resend")
    status = "sent" if decision == "mark_sent" else "queued"
    cur = room.db.execute(
        "UPDATE ao_outbox SET status=?, available_at=?, updated=? "
        "WHERE id=? AND status='uncertain'", (status, now, now, outbox_id))
    room.db.commit()
    if cur.rowcount != 1:
        raise ValueError("that row is not uncertain")
    return {"id": outbox_id, "status": status}


def resolve_executing(room, actor, approval_id, decision, now=None):
    """Only the owner closes a crashed approval, mirroring the outbox
    crash window: a process that died mid-executor leaves ``executing``
    with an outcome nobody may guess. Never auto-re-executed; the
    owner looks at the real thing and says executed or failed. A
    fresh ``executing`` row may be a live executor and is refused."""
    _ensure(room)
    room._require_owner(actor)
    now = _now() if now is None else int(now)
    if decision not in ("executed", "failed"):
        raise ValueError("decision must be executed or failed")
    cur = room.db.execute(
        "UPDATE ao_approvals SET status=?, detail=?, updated=? "
        "WHERE id=? AND status='executing' AND updated<=?",
        (decision, "owner resolved a crashed execution; outcome "
                   "checked on the real thing, never re-run on a guess",
         now, approval_id, now - EXECUTING_STALE_SECONDS))
    room.db.commit()
    if cur.rowcount != 1:
        raise ValueError("that approval is not a stale executing row")
    return {"id": approval_id, "status": decision}


def requeue_dead(room, actor, kind, row_id, now=None):
    """Dead letters are actionable, not just visible: the owner may
    reset one dead event or send after fixing the cause. Only dead
    rows; uncertain keeps its own verb, done/sent never replay."""
    _ensure(room)
    room._require_owner(actor)
    now = _now() if now is None else int(now)
    if kind == "event":
        cur = room.db.execute(
            "UPDATE ao_events SET status='pending', attempts=0, "
            "claimant='', claim_token='', available_at=?, detail=?, "
            "updated=? WHERE id=? AND status='dead'",
            (now, "requeued by owner", now, row_id))
        status = "pending"
    elif kind == "outbox":
        cur = room.db.execute(
            "UPDATE ao_outbox SET status='queued', attempts=0, "
            "available_at=?, detail=?, updated=? WHERE id=? "
            "AND status='dead'", (now, "requeued by owner", now, row_id))
        status = "queued"
    else:
        raise ValueError("kind must be event or outbox")
    room.db.commit()
    if cur.rowcount != 1:
        raise ValueError("that row is not dead")
    return {"id": row_id, "kind": kind, "status": status}


def waiting_list(room, actor, now=None):
    """One place that answers "what is waiting on whom": parked calls,
    next timers, dead/uncertain sends, dead events. Batch, don't drip."""
    _ensure(room)
    room._require_owner(actor)
    now = _now() if now is None else int(now)
    room.db.execute("UPDATE ao_approvals SET status='expired', updated=? "
                    "WHERE status='parked' AND expires<=?", (now, now))
    room.db.commit()
    return {
        "parked_approvals": [
            {**dict(r), "args": json.loads(r["args_json"])}
            for r in room.db.execute(
                "SELECT id,action,args_json,reason,conversation,"
                "requested_by,expires,created FROM ao_approvals "
                "WHERE status='parked' ORDER BY created")],
        "timers": [dict(r) for r in room.db.execute(
            "SELECT name,kind,at,tz,next_utc,next_key,skipped_total FROM "
            "ao_timers WHERE enabled=1 ORDER BY next_utc")],
        "outbox_needing_owner": [dict(r) for r in room.db.execute(
            "SELECT id,channel,status,attempts,detail FROM ao_outbox "
            "WHERE status IN ('dead','uncertain') ORDER BY created")],
        "uncertain_approvals": [dict(r) for r in room.db.execute(
            "SELECT id,action,reason,conversation,requested_by,updated "
            "FROM ao_approvals WHERE status='executing' AND updated<=? "
            "ORDER BY created", (now - EXECUTING_STALE_SECONDS,))],
        "dead_events": [dict(r) for r in room.db.execute(
            "SELECT id,source,external_id,kind,attempts,detail FROM "
            "ao_events WHERE status='dead' ORDER BY created")],
    }


# -- independent eval verdicts --------------------------------------------------------
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numbers(text):
    out = []
    for raw in _NUM.findall(str(text or "")):
        s = raw.replace(",", "").rstrip(".")
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        whole, _, frac = s.partition(".")
        whole = whole.lstrip("0") or "0"
        out.append(f"{whole}.{frac}" if frac else whole)
    return out


def grounded_numbers(claim, sources=()):
    """Every number in a claim must appear in its sources -- all of
    them, not 90% of them, because the invented one is the point.
    No numbers is n/a with a reason, never a quiet pass. Honest limit:
    a copied number attached to the wrong claim still passes; this
    catches invention, not misattribution."""
    claimed = _numbers(claim)
    if not claimed:
        return {"state": "n/a", "why": "claim carries no numbers"}
    grounded = set()
    for s in sources or ():
        grounded.update(_numbers(s))
    missing = sorted({n for n in claimed if n not in grounded})
    if missing:
        return {"state": "failed", "ungrounded": missing,
                "why": "numbers in the claim appear in no source"}
    return {"state": "passed", "numbers": len(claimed)}


def turn_checks(reply, sources=(), error_labels=(), elapsed_s=None,
                budget_s=None):
    """Deterministic post-hoc checks on one finished turn. They never
    block or rewrite a reply; they make the morning report honest.
    Budget is minutes of local hardware, not dollars."""
    checks = {"grounded_numbers": grounded_numbers(reply, sources)}
    labels = [str(x) for x in error_labels or () if str(x).strip()]
    if not labels:
        checks["errors_surfaced"] = {"state": "n/a",
                                     "why": "no errors occurred"}
    else:
        low = str(reply or "").lower()
        hidden = [x for x in labels if x.lower() not in low]
        checks["errors_surfaced"] = (
            {"state": "failed", "hidden": hidden,
             "why": "an error happened and the reply never names it"}
            if hidden else {"state": "passed"})
    if elapsed_s is None or budget_s is None:
        checks["time_budget"] = {"state": "n/a",
                                 "why": "no elapsed time or no budget set"}
    else:
        checks["time_budget"] = (
            {"state": "passed", "elapsed_s": elapsed_s}
            if elapsed_s <= budget_s else
            {"state": "failed", "elapsed_s": elapsed_s,
             "budget_s": budget_s})
    return checks


def record_eval(room, actor, proposer_id, surface, title, cases,
                judge_required=False, judge=None, now=None):
    """Keep-or-revert on frozen cases, graded by someone who did not
    propose the change. ``actor`` is the grader. A candidate is kept
    only if it strictly beats the incumbent, fails no must-pass case,
    and a required judge actually passed -- skipped is blocked, never
    counted as a pass. The verdict is recorded either way; promotion
    is a separate owner act."""
    _ensure(room)
    grader = _active(room, actor)
    now = _now() if now is None else int(now)
    proposer = room._agent(str(proposer_id or ""))
    if proposer["id"] == grader["id"]:
        raise PermissionError("the proposer never grades its own change")
    if surface not in EVAL_SURFACES:
        raise ValueError(f"surface must be one of {', '.join(EVAL_SURFACES)}")
    title = _text(title, "title", 300)
    if not isinstance(cases, list) or not cases or len(cases) > 500:
        raise ValueError("cases must be a non-empty list (max 500)")
    seen, clean = set(), []
    for c in cases:
        if not isinstance(c, dict) or set(c) - {
                "id", "baseline", "candidate", "must_pass", "held_out"}:
            raise ValueError("each case: id, baseline, candidate, "
                             "optional must_pass/held_out")
        cid = _text(c.get("id"), "case id", 120)
        if cid in seen:
            raise ValueError(f"duplicate case {cid!r}")
        seen.add(cid)
        for f in ("baseline", "candidate"):
            if not isinstance(c.get(f), bool):
                raise ValueError(f"case {cid}: {f} must be True or False "
                                 "(unrun is not a result)")
        clean.append({"id": cid, "baseline": c["baseline"],
                      "candidate": c["candidate"],
                      "must_pass": c.get("must_pass") is True,
                      "held_out": c.get("held_out") is True})
    if judge not in (None, "pass", "fail", "skipped"):
        raise ValueError("judge must be pass, fail, skipped, or absent")
    base = sum(c["baseline"] for c in clean)
    cand = sum(c["candidate"] for c in clean)
    broken = [c["id"] for c in clean if c["must_pass"] and not c["candidate"]]
    regressed = [c["id"] for c in clean
                 if c["baseline"] and not c["candidate"]]
    reasons = []
    if broken:
        reasons.append(f"must-pass cases failed: {', '.join(broken)}")
    if judge_required and judge != "pass":
        reasons.append("required judge did not pass "
                       f"({judge or 'not run'}); a skipped judge is not a pass")
    elif judge == "fail":
        reasons.append("judge failed the candidate")
    if cand <= base:
        reasons.append(f"candidate {cand}/{len(clean)} does not beat "
                       f"incumbent {base}/{len(clean)}; equal keeps the "
                       "incumbent")
    decision = "keep" if not reasons else "revert"
    if regressed and decision == "keep":
        reasons.append("kept despite regressions, named: "
                       + ", ".join(regressed))
    text, digest = _canonical({"surface": surface, "cases": clean}, "cases")
    eid = _id()
    room.db.execute(
        "INSERT INTO ao_evals(id,surface,title,proposer,grader,cases_json,"
        "cases_hash,baseline_pass,candidate_pass,decision,reasons,created) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (eid, surface, title, proposer["id"], grader["id"], text, digest,
         base, cand, decision, json.dumps(reasons), now))
    room.db.commit()
    return {"id": eid, "decision": decision, "baseline_pass": base,
            "candidate_pass": cand, "cases": len(clean),
            "held_out": sum(c["held_out"] for c in clean),
            "regressed": regressed, "reasons": reasons,
            "cases_hash": digest, "promoted": False}


def promote_eval(room, actor, eval_id):
    """Owner-only, keep-verdicts only. A revert verdict cannot be
    promoted around; run a better candidate instead."""
    _ensure(room)
    room._require_owner(actor)
    r = room.db.execute("SELECT * FROM ao_evals WHERE id=?",
                        (eval_id,)).fetchone()
    if not r:
        raise ValueError("unknown eval")
    if r["decision"] != "keep":
        raise PermissionError("verdict was revert; nothing to promote")
    room.db.execute("UPDATE ao_evals SET promoted=1 WHERE id=?", (eval_id,))
    room.db.commit()
    room._audit(actor["id"], "eval_promoted", r["title"][:120])
    return {"id": eval_id, "promoted": True, "surface": r["surface"]}


def eval_history(room, actor, limit=50):
    _ensure(room)
    _active(room, actor)
    return [dict(r) for r in room.db.execute(
        "SELECT id,surface,title,proposer,grader,cases_hash,baseline_pass,"
        "candidate_pass,decision,reasons,promoted,created FROM ao_evals "
        "ORDER BY created DESC LIMIT ?", (max(1, min(int(limit), 200)),))]


# -- status honesty -------------------------------------------------------------------
OWN_STATUS = (
    {"feature": "always-on core state machines", "state": "built-unverified",
     "evidence": "deterministic tests with fake clocks and fake senders; "
                 "no live partner, channel, or morning yet"},
    {"feature": "server wiring for ticks and waiting list",
     "state": "skeleton",
     "evidence": "library plus Room facade only; no HTTP route, no "
                 "background ticker"},
    {"feature": "wake-from-sleep / OS alarm backstop", "state": "skeleton",
     "evidence": "timers fire only while a tick runs; device slice owed"},
    {"feature": "channel senders and action executors", "state": "fake-only",
     "evidence": "callers supply them; tests use fakes, none bundled"},
)

_FAKE_WORDS = ("fake", "mock", "synthetic", "stub", "unverified",
               "simulated", "no live")


def check_status_claims(claims):
    """A status file cannot drift into marketing: ``live`` needs real
    evidence, and evidence that says fake/UNVERIFIED/no-live refuses
    the live label outright."""
    if not isinstance(claims, (list, tuple)) or not claims:
        raise ValueError("claims must be a non-empty list")
    findings = []
    for c in claims:
        if not isinstance(c, dict):
            raise ValueError("each claim is an object")
        feature = _text(c.get("feature"), "feature", 200)
        state = c.get("state")
        if state not in STATUS_STATES:
            findings.append({"feature": feature,
                             "why": f"state must be one of "
                                    f"{', '.join(STATUS_STATES)}"})
            continue
        evidence = str(c.get("evidence") or "").strip()
        if state == "live" and not evidence:
            findings.append({"feature": feature,
                             "why": "live with no evidence"})
        elif state == "live" and any(w in evidence.lower()
                                     for w in _FAKE_WORDS):
            findings.append({"feature": feature,
                             "why": "evidence says fake/UNVERIFIED; that "
                                    "is built-unverified at best, not live"})
    return {"ok": not findings, "findings": findings,
            "states": {s: sum(1 for c in claims
                              if isinstance(c, dict) and c.get("state") == s)
                       for s in STATUS_STATES}}
