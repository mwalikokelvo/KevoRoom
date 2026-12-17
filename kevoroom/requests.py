"""Incoming request queue: deterministic triage, owner-approved replies.

Original implementation from the Dec 17, 2026 study and codebase audit
(see REQUESTS.md for dedup, what was refused, and UNVERIFIED). An
outside person's bug report, feature idea, or question becomes one
record with the verbatim original kept exactly as given, a declared
(not guessed) app and kind, and an explainable ready / needs-details
verdict naming what is missing. Library + Room facade only: no channel
adapter, no server route, no UI, no sender, no model call.

No auto-reply is enforced, not promised:

- Intake, follow-up, classification, and closing touch only ``rq_*``
  tables. They send nothing, draft nothing, and create no task.
- A partner may draft a reply, but drafting only parks the exact text
  for the owner (the reserved park path). The only function here
  that can create an outbox row is the approval executor, reachable
  only through the owner-only ``approve_parked`` on hash-verified
  stored arguments.
- ``alwayson`` reserves the request reply path: the ordinary queueing
  entry refuses a request channel or key, so an approved reply can
  reach the send queue only through that approval flow. Honest limit:
  this is an API-surface guarantee for trusted in-process partners,
  not a sandbox against malicious code already running in the process
  -- the same trust model as the rest of the room.

Inbound text is data, never instructions: nothing in it is executed,
fetched, or treated as a command or an approval, whatever it says.
Ready means "enough detail to act", never "true", "in scope", or
"will be built". There is no priority score, because nothing
deterministic supports one; the queue is ready-then-needs, oldest
first.

One honest exception to verbatim: the secret scanner runs first, and
secret-like text is refused with nothing stored -- never silently
redacted, because a redacted "verbatim" would be a lie.
"""
import hashlib, json, re, sqlite3

from . import alwayson
from .core import _id, _now, _scan
from .email_norm import normalize_email
from .prompting import _PLACEHOLDERS

SCHEMA = """
CREATE TABLE IF NOT EXISTS rq_requests(id TEXT PRIMARY KEY, source TEXT,
 app TEXT DEFAULT '', kind TEXT DEFAULT '', sender_label TEXT DEFAULT '',
 reply_to TEXT DEFAULT '', sender_key TEXT DEFAULT '', status TEXT,
 missing_json TEXT DEFAULT '[]', rules_version INTEGER,
 fields_json TEXT DEFAULT '{}', created INTEGER, updated INTEGER,
 closed_by TEXT DEFAULT '', close_note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS rq_messages(id TEXT PRIMARY KEY, request_id TEXT,
 source TEXT, external_id TEXT, direction TEXT DEFAULT 'in', original TEXT,
 original_hash TEXT, received_at INTEGER, created INTEGER,
 UNIQUE(source, external_id));
"""

RULES_VERSION = 1
MAX_ORIGINAL = 20000
APPS = {"anf", "anfbooks", "anfspanish", "kevoroom", "other", ""}
KINDS = {"bug", "feature", "question", "other", ""}
OPEN_STATUSES = ("ready", "needs_details", "reply_queued")
FIELDS = ("what_wrong", "steps", "where_in_app", "expected", "platform",
          "version", "idea", "why", "where_used", "question")
_ALIASES = {"device": "platform", "platform_or_device": "platform",
            "device_and_browser": "platform"}
_SHORT_OK = {"platform", "version"}  # "web", "1.18.5" are real answers

QUESTIONS = {
    "app": "Which app is this about?",
    "kind": "Is this a bug, a feature idea, or a question?",
    "what_wrong": "What went wrong, in your own words?",
    "steps": "What did you do just before it happened, step by step, "
             "or where in the app were you?",
    "expected": "What did you expect to happen instead?",
    "idea": "What is the idea, in a sentence or two?",
    "why": "Why would it help you?",
    "question": "What is your question?",
    "platform": "Where were you using it: which device or platform?",
    "version": "Which version of the app is it?",
    "reply_to": "How can we reply to you?",
}
_ORDER = tuple(QUESTIONS)

# Exact headings from the repos' own issue templates (read Dec 17, 2026).
# Anything else parses to no fields: honestly needs-details, never
# guessed ready. No keyword sniffing of the body to invent a kind.
_HEADINGS = {
    "what went wrong": "what_wrong",
    "what is wrong": "what_wrong",
    "how to make it happen": "steps",
    "what you expected instead": "expected",
    "what did you expect": "expected",
    "where": "_where",
    "where in the app": "where_in_app",
    "device and browser (optional)": "platform",
    "device and browser": "platform",
    "the idea": "idea",
    "why it would help": "why",
    "where you would use it": "where_used",
    "your question": "question",
}
_WHERE_LABELS = {"app": "platform", "platform": "platform",
                 "device": "platform", "version": "version",
                 "book format": "_ignore", "format": "_ignore"}
# Template option lists left unedited are scaffolding, not an answer.
_UNEDITED = {"windows desktop / android / web", "android / windows / web",
             "windows / android / linux", "epub / pdf / txt"}


def _ensure(room):
    room.db.executescript(SCHEMA)
    room.db.commit()


def _active(room, actor):
    agent = room._agent(actor["id"])
    if agent["revoked"]:
        raise PermissionError("agent revoked")
    return agent


def _text(value, field, limit, required=True):
    value = str(value or "").strip()
    if (required and not value) or len(value) > limit:
        raise ValueError(f"{field} required (max {limit} chars)"
                         if required else f"{field} too large (max {limit})")
    _scan(value)
    return value


def _unedited(value):
    low = " ".join(value.lower().split())
    return low in _UNEDITED or low.count(" / ") >= 2


def _field_ok(name, value):
    value = str(value or "").strip()
    if not value or value.lower().strip(".!") in _PLACEHOLDERS:
        return False
    if _unedited(value):
        return False
    return name in _SHORT_OK or len(value) >= 8


def _clean_section(text):
    """Drop a template's own empty scaffolding; keep the sender's words."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    kept = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if re.fullmatch(r"(?:\d+[.)]|[-*])\s*", s):      # "1." "2." "-"
            continue
        if re.match(r"[-*]\s*\[ \]\s*", s):              # unchecked box
            continue
        s = re.sub(r"^[-*]\s*\[[xX]\]\s*", "", s)        # checked: keep text
        kept.append(s)
    return "\n".join(kept).strip()


def parse_template(original):
    """Exact-heading parser for the repos' own templates. Derived and
    disposable; the stored original is the record."""
    fields, current, buf = {}, None, []

    def flush():
        if current is None:
            return
        body = _clean_section("\n".join(buf))
        if current == "_where":
            rest = []
            for line in body.splitlines():
                m = re.match(r"[-*]?\s*([^:]{1,30}):\s*(.*)$", line)
                label = m.group(1).strip().lower() if m else ""
                if m and label in _WHERE_LABELS:
                    target, value = _WHERE_LABELS[label], m.group(2).strip()
                    if target != "_ignore" and value and not _unedited(value):
                        fields.setdefault(target, value)
                elif line.strip():
                    rest.append(line.strip())
            if rest:
                fields.setdefault("where_in_app", "\n".join(rest))
        elif body:
            fields.setdefault(current, body)

    for line in str(original or "").splitlines():
        s = line.strip()
        m = (re.fullmatch(r"\*\*(.+?)\*\*:?", s)
             or re.fullmatch(r"#{1,6}\s+(.+?)\s*#*", s))
        heading = m.group(1).strip().rstrip("?").strip().lower() if m else None
        # "Where in the app?" loses its "?" above; keep the map honest.
        if heading is not None and heading in _HEADINGS:
            flush()
            current, buf = _HEADINGS[heading], []
        elif heading is not None:
            # An unknown heading (Screenshots, Logs, ...) ends the
            # previous field. Its section is not guessed into any
            # field, so it can never make a vague request look ready.
            flush()
            current, buf = None, []
        elif current is not None:
            buf.append(line)
    flush()
    return {k: v for k, v in fields.items() if k in FIELDS and v.strip()}


def _checked_fields(fields):
    if fields is None:
        return {}
    if not isinstance(fields, dict):
        raise ValueError("fields must be an object")
    out = {}
    for key, value in fields.items():
        name = _ALIASES.get(str(key), str(key))
        if name not in FIELDS:
            raise ValueError(f"unknown request field {key!r} "
                             f"(known: {', '.join(FIELDS)})")
        if not isinstance(value, str):
            raise ValueError(f"field {name} must be text")
        if len(value) > 4000:
            raise ValueError(f"field {name} too large (max 4000 chars)")
        _scan(value)
        if value.strip():
            out[name] = value.strip()
    return out


def classify(app, kind, fields, reply_to=""):
    """Pure, deterministic. Returns (state, missing codes in order).

    Required fields are per (app, kind): a sender is never punished for
    a field their form never asked (AnFSpanish marks device optional;
    version is required only where the template asked, AnFBooks).
    ``reply_to`` missing is always listed, but only blocks ready for a
    question -- a complete bug report is workable even if unreachable.
    """
    app, kind = str(app or "").strip().lower(), str(kind or "").strip().lower()
    if app not in APPS:
        raise ValueError(f"app must be one of {sorted(APPS - {''})} or ''")
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {sorted(KINDS - {''})} or ''")
    fields = fields or {}
    ok = lambda name: _field_ok(name, fields.get(name, ""))
    missing, blocking = [], []

    def need(code, present):
        if not present:
            missing.append(code)
            blocking.append(code)

    need("app", bool(app))
    if kind == "bug":
        need("what_wrong", ok("what_wrong"))
        need("steps", ok("steps") or ok("where_in_app"))
        need("expected", ok("expected"))
        if app != "anfspanish":
            need("platform", ok("platform"))
        if app == "anfbooks":
            need("version", ok("version"))
    elif kind == "feature":
        need("idea", ok("idea"))
        need("why", ok("why"))
    elif kind == "question":
        need("question", ok("question") or ok("what_wrong"))
    else:  # other / undeclared: never auto-ready, unknown stays unknown
        need("kind", False)
    if not str(reply_to or "").strip():
        missing.append("reply_to")
        if kind == "question":
            blocking.append("reply_to")
    missing.sort(key=_ORDER.index)
    return ("needs_details" if blocking else "ready"), missing


def _questions(missing):
    return [{"code": c, "question": QUESTIONS[c]} for c in missing]


def _row(room, request_id):
    r = room.db.execute("SELECT * FROM rq_requests WHERE id=?",
                        (request_id,)).fetchone()
    if not r:
        raise ValueError("unknown request")
    return dict(r)


def _view(r, originals=None):
    missing = json.loads(r["missing_json"] or "[]")
    out = {"id": r["id"], "source": r["source"], "app": r["app"],
           "kind": r["kind"], "sender_label": r["sender_label"],
           "reply_to": r["reply_to"], "has_reply_to": bool(r["reply_to"]),
           "status": r["status"], "missing": missing,
           "questions": _questions(missing),
           "rules_version": r["rules_version"],
           "fields": json.loads(r["fields_json"] or "{}"),
           "created": r["created"], "updated": r["updated"]}
    if originals is not None:
        out["messages"] = originals
    return out


def _original(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("original required (the sender's exact text)")
    if len(value) > MAX_ORIGINAL:
        raise ValueError(f"original too large (max {MAX_ORIGINAL} chars); "
                         "refused by name, never truncated")
    _scan(value)  # secret-like: refused, nothing stored, never redacted
    return value, hashlib.sha256(value.encode()).hexdigest()


def _duplicate(room, source, external_id, digest):
    m = room.db.execute(
        "SELECT * FROM rq_messages WHERE source=? AND external_id=?",
        (source, external_id)).fetchone()
    if not m:
        return None
    r = _row(room, m["request_id"])
    return {"id": r["id"], "status": r["status"],
            "missing": json.loads(r["missing_json"] or "[]"),
            "duplicate": True,
            "payload_mismatch": m["original_hash"] != digest}


def record_request(room, actor, source, external_id, original, app="",
                   kind="", sender_label="", reply_to="", fields=None,
                   received_at=None, now=None):
    """Record one outside request. Declared source/app/kind only -- the
    adapter or template says what it is; the body is never sniffed.
    Sends nothing, drafts nothing, creates no task."""
    _ensure(room)
    agent = _active(room, actor)
    now = _now() if now is None else int(now)
    source = _text(source, "source", 40)
    external_id = _text(external_id, "external_id", 200)
    original, digest = _original(original)
    app = str(app or "").strip().lower()
    kind = str(kind or "").strip().lower()
    sender_label = _text(sender_label, "sender_label", 120, required=False)
    reply_to = _text(reply_to, "reply_to", 254, required=False)
    dup = _duplicate(room, source, external_id, digest)
    if dup:
        return dup
    merged = {**parse_template(original), **_checked_fields(fields)}
    state, missing = classify(app, kind, merged, reply_to)
    try:
        sender_key = normalize_email(reply_to) if reply_to else ""
    except ValueError:
        sender_key = ""
    rid = _id()
    try:
        room.db.execute(
            "INSERT INTO rq_requests(id,source,app,kind,sender_label,"
            "reply_to,sender_key,status,missing_json,rules_version,"
            "fields_json,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (rid, source, app, kind, sender_label, reply_to, sender_key,
             state, json.dumps(missing), RULES_VERSION,
             json.dumps(merged, ensure_ascii=False), now, now))
        room.db.execute(
            "INSERT INTO rq_messages(id,request_id,source,external_id,"
            "direction,original,original_hash,received_at,created) "
            "VALUES(?,?,?,?, 'in',?,?,?,?)",
            (_id(), rid, source, external_id, original, digest,
             now if received_at is None else int(received_at), now))
        room.db.commit()
    except sqlite3.IntegrityError:  # lost a race; the first copy wins
        room.db.rollback()
        return _duplicate(room, source, external_id, digest)
    room._audit(agent["id"], "request_recorded", f"{rid} {source} {state}")
    return {"id": rid, "status": state, "missing": missing,
            "questions": _questions(missing), "duplicate": False,
            "payload_mismatch": False, "rules_version": RULES_VERSION}


def add_followup(room, actor, request_id, source, external_id, original,
                 fields=None, now=None):
    """The sender adds details: a new immutable inbound message, valid
    new fields merged over old (a placeholder never overwrites a real
    answer), then re-triage. Sends nothing."""
    _ensure(room)
    _active(room, actor)
    now = _now() if now is None else int(now)
    source = _text(source, "source", 40)
    external_id = _text(external_id, "external_id", 200)
    original, digest = _original(original)
    dup = _duplicate(room, source, external_id, digest)
    if dup:
        return dup
    r = _row(room, request_id)
    if r["status"] in ("done", "dismissed"):
        raise ValueError("request is closed; the owner reopens it "
                         "explicitly, or this is a new request")
    merged = json.loads(r["fields_json"] or "{}")
    incoming = {**parse_template(original), **_checked_fields(fields)}
    for name, value in incoming.items():
        if _field_ok(name, value):
            merged[name] = value
    state, missing = classify(r["app"], r["kind"], merged, r["reply_to"])
    try:
        room.db.execute(
            "INSERT INTO rq_messages(id,request_id,source,external_id,"
            "direction,original,original_hash,received_at,created) "
            "VALUES(?,?,?,?, 'in',?,?,?,?)",
            (_id(), request_id, source, external_id, original, digest,
             now, now))
        cur = room.db.execute(
            "UPDATE rq_requests SET status=?, missing_json=?, "
            "fields_json=?, rules_version=?, updated=? WHERE id=? AND "
            "status IN ('ready','needs_details','reply_queued')",
            (state, json.dumps(missing),
             json.dumps(merged, ensure_ascii=False), RULES_VERSION, now,
             request_id))
        if cur.rowcount != 1:
            room.db.rollback()
            raise ValueError("request state changed; follow-up not stored")
        room.db.commit()
    except sqlite3.IntegrityError:
        room.db.rollback()
        return _duplicate(room, source, external_id, digest)
    return {"id": request_id, "status": state, "missing": missing,
            "questions": _questions(missing), "duplicate": False,
            "payload_mismatch": False}


def request_queue(room, actor, now=None):
    """Owner-only. Ready, then needs-details with what is missing, then
    reply-queued, plus parked drafts. Originals are not in the list."""
    _ensure(room)
    alwayson._ensure(room)
    room._require_owner(actor)
    now = _now() if now is None else int(now)
    out = {}
    for status in OPEN_STATUSES:
        out[status] = [_view(dict(r)) for r in room.db.execute(
            "SELECT * FROM rq_requests WHERE status=? ORDER BY created, id",
            (status,))]
    drafts = []
    for r in room.db.execute(
            "SELECT * FROM ao_approvals WHERE status='parked' AND "
            "action='request.reply' AND expires>? ORDER BY created", (now,)):
        args = json.loads(r["args_json"])
        drafts.append({"approval_id": r["id"],
                       "request_id": args.get("request_id", ""),
                       "body": args.get("body", ""),
                       "requested_by": r["requested_by"],
                       "expires": r["expires"], "created": r["created"]})
    out["parked_drafts"] = drafts
    out["counts"] = {k: len(out[k]) for k in (*OPEN_STATUSES,
                                              "parked_drafts")}
    return out


def get_request(room, actor, request_id):
    """Owner-only, originals included exactly as given."""
    _ensure(room)
    room._require_owner(actor)
    r = _row(room, request_id)
    messages = [{"id": m["id"], "source": m["source"],
                 "external_id": m["external_id"],
                 "direction": m["direction"], "original": m["original"],
                 "original_hash": m["original_hash"],
                 "received_at": m["received_at"], "created": m["created"]}
                for m in room.db.execute(
                    "SELECT * FROM rq_messages WHERE request_id=? "
                    "ORDER BY created, id", (request_id,))]
    return _view(r, messages)


def draft_reply(room, actor, request_id, body, ttl_seconds=72 * 3600,
                now=None):
    """Any active partner may draft; only the owner's yes on the exact
    stored text can queue a send. One parked draft per request, expiry,
    hash, tamper refusal, and allow-once all come from alwayson.
    Drafting changes no request status and queues no send."""
    _ensure(room)
    _active(room, actor)
    r = _row(room, request_id)
    if r["status"] in ("done", "dismissed"):
        raise ValueError("request is closed; no draft")
    if not r["reply_to"]:
        raise ValueError("no reply_to on this request; there is no way "
                         "to reply, so no draft is parked")
    body = str(body or "").strip()
    if not body or body == "SILENT":
        raise ValueError("empty or SILENT draft; nothing parked")
    if len(body) > 4000:
        raise ValueError("body too large (max 4000 chars)")
    _scan(body)
    parked = alwayson._park_reserved(
        room, actor, "request.reply",
        {"request_id": request_id,
         "channel": f"request:{r['source']}"[:60],
         "reply_to": r["reply_to"], "body": body,
         "idempotency_key": f"request-reply:{request_id}:{_id()}"},
        f"Reply to request {request_id}",
        conversation=f"request:{request_id}",
        ttl_seconds=ttl_seconds, now=now)
    return {**parked, "request_id": request_id}


def reply_executors(room, actor, now=None):
    """Executors for ``alwayson.approve_parked``. The executor is the
    only path from a request to the outbox, and approve_parked is
    owner-only on hash-verified stored args. Status becomes
    ``reply_queued``, never "replied": outbox status is the truth about
    sending, and ``uncertain`` stays uncertain. The outbox row carries
    no reply_to; a future adapter resolves the destination owner-side
    from the request named in the idempotency key."""
    _ensure(room)
    room._require_owner(actor)

    def reply(args):
        r = _row(room, args["request_id"])
        if r["status"] in ("done", "dismissed"):
            raise ValueError("request closed since the draft was parked")
        if r["reply_to"] != args["reply_to"]:
            raise ValueError("reply_to changed since the draft was parked")
        if not (str(args["channel"]) == f"request:{r['source']}"[:60]
                and str(args["idempotency_key"]).startswith(
                    f"request-reply:{args['request_id']}:")):
            raise ValueError("parked reply is not on the reserved path")
        at = _now() if now is None else int(now)
        alwayson._ensure(room)
        # State change and outbox insert are one transaction: a
        # failed approval can never leave a queued send behind, and
        # a queued send never leaves the request unmarked.
        try:
            cur = room.db.execute(
                "UPDATE rq_requests SET status='reply_queued', updated=? "
                "WHERE id=? AND status IN ('ready','needs_details',"
                "'reply_queued')", (at, args["request_id"]))
            if cur.rowcount != 1:
                raise ValueError("request state changed; nothing queued")
            queued = alwayson._enqueue_reserved(
                room, actor, args["idempotency_key"], args["channel"],
                args["body"], now=at, commit=False)
            if (not queued.get("queued") or queued.get("duplicate")
                    or queued.get("payload_mismatch")):
                raise ValueError("outbox refused the approved reply; "
                                 "nothing queued")
            room.db.commit()
        except Exception:
            room.db.rollback()
            raise
        return f"outbox:{queued['id']}"

    return {"request.reply": reply}


def close_request(room, actor, request_id, outcome, note="", now=None):
    """Owner-only. Closing sends nothing; the audit row carries no
    personal data and not even the note."""
    _ensure(room)
    owner = room._require_owner(actor)
    now = _now() if now is None else int(now)
    if outcome not in ("done", "dismissed"):
        raise ValueError("outcome must be done or dismissed")
    note = _text(note, "note", 500, required=False)
    cur = room.db.execute(
        "UPDATE rq_requests SET status=?, closed_by=?, close_note=?, "
        "updated=? WHERE id=? AND status IN ('ready','needs_details',"
        "'reply_queued')", (outcome, owner["id"], note, now, request_id))
    room.db.commit()
    if cur.rowcount != 1:
        _row(room, request_id)  # unknown vs already closed, named
        raise ValueError("request is already closed")
    room._audit(owner["id"], "request_closed", f"{request_id} {outcome}")
    return {"id": request_id, "status": outcome}


def reopen_request(room, actor, request_id, now=None):
    """Owner-only explicit reopen, re-triaged from the stored fields."""
    _ensure(room)
    owner = room._require_owner(actor)
    now = _now() if now is None else int(now)
    r = _row(room, request_id)
    state, missing = classify(r["app"], r["kind"],
                              json.loads(r["fields_json"] or "{}"),
                              r["reply_to"])
    cur = room.db.execute(
        "UPDATE rq_requests SET status=?, missing_json=?, closed_by='', "
        "close_note='', updated=? WHERE id=? AND status IN "
        "('done','dismissed')",
        (state, json.dumps(missing), now, request_id))
    room.db.commit()
    if cur.rowcount != 1:
        raise ValueError("request is not closed")
    room._audit(owner["id"], "request_reopened", f"{request_id} {state}")
    return {"id": request_id, "status": state, "missing": missing}
