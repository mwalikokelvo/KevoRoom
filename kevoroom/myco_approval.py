"""Approval inbox, watcher definitions, and morning-digest items.

Original KevoRoom surface for draft follow-ups an agent prepares and the
user alone releases. The rules that define this module:

- A draft binds the EXACT action text by SHA-256 (same binding idea as the
  human gate's head-SHA review). Approval covers that hash and version
  only; any edit makes a new version that needs a fresh approval
  (approve-every-edit).
- Nothing ever auto-sends. Creating, expiring, or sweeping a draft sends
  nothing. The only send path is ``dispatch`` on an item the user has
  explicitly approved, through a caller-supplied adapter callback, and it
  records the adapter's receipt. There is no ``auto_send`` option; asking
  for one is refused, not ignored.
- Approval is human-only and can arrive as a thumbs-up, a short reply, or
  a voice-note transcript. Negated phrases ("don't send") never approve.
- Pending drafts expire. An expired draft can no longer be approved or
  dispatched; expiry itself sends nothing.
- Watchers are definitions only: name, cadence, source, instruction, and
  where their output lands (the approval inbox or the morning digest).
  This module never runs a watcher and never lets one send directly.
- A morning digest is a delivery item: queued, delivered with a receipt,
  acknowledged. Building or delivering a digest sends no follow-up.

Items are plain JSON-shaped dicts so they can ride the needs-you attention
queue (kind ``approval`` / ``morning_digest``) and portable records
without a new table. No channel is read or claimed here: recipient and
channel are labels the caller supplies, and the only adapter shipped is
synthetic (records calls, sends nothing anywhere).
"""
import copy
import hashlib
import json
import re
import time
import uuid

STATUSES = ("pending", "approved", "sent", "send_failed", "dismissed",
            "expired")
TERMINAL = ("sent", "dismissed", "expired")
SIGNAL_KINDS = ("thumbs_up", "short_reply", "voice_transcript")
WATCHER_TARGETS = ("approval_inbox", "morning_digest")
MAX_TEXT = 4000
MAX_LABEL = 120
MIN_CADENCE_MINUTES = 15
MAX_CADENCE_MINUTES = 7 * 24 * 60

_APPROVE_PHRASES = {
    "yes", "yep", "yeah", "ok", "okay", "send", "send it", "approved",
    "approve", "go ahead", "looks good", "perfect", "👍", "+1",
}
_DISMISS_PHRASES = {
    "no", "nope", "dismiss", "discard", "delete", "skip", "not now",
    "don't send", "do not send", "never mind", "nevermind",
}
_NEGATION = re.compile(r"\b(don't|do not|never|not|no)\b.*\b(send|approve)\b")


class ApprovalError(ValueError):
    """Refused transition; the message names why, nothing was changed."""


def _now(now):
    return int(time.time()) if now is None else int(now)


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _label(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ApprovalError(f"{field} must be a non-empty label")
    value = value.strip()
    if len(value) > MAX_LABEL:
        raise ApprovalError(f"{field} is longer than {MAX_LABEL} characters")
    return value


def _instruction(value):
    if not isinstance(value, str) or not value.strip():
        raise ApprovalError("instruction must be non-empty")
    if len(value) > MAX_TEXT:
        raise ApprovalError("instruction is too long")
    return value.strip()


def _exact_text(value):
    if not isinstance(value, str) or not value.strip():
        raise ApprovalError("exact_text must be non-empty")
    if len(value) > MAX_TEXT:
        raise ApprovalError(f"exact_text is longer than {MAX_TEXT} characters")
    return value  # verbatim: never stripped or normalised, it is what sends


def parse_signal(kind, payload):
    """Classify a user signal as approve / dismiss / unknown.

    Thumbs-up is its own kind so a reaction can never be mistaken for
    typed text. Short replies must match an approval phrase exactly
    (after trim/casefold/punctuation). Voice transcripts may carry the
    phrase inside a sentence, but a negation anywhere wins: "don't send
    it yet" is a dismissal, never an approval.
    """
    if kind not in SIGNAL_KINDS:
        raise ApprovalError(f"unknown signal kind: {kind!r}")
    if kind == "thumbs_up":
        return "approve" if payload in (True, "👍", "+1") else "unknown"
    if not isinstance(payload, str) or not payload.strip():
        return "unknown"
    text = re.sub(r"\s+", " ", payload.strip().casefold()).strip(" .!")
    if text in _DISMISS_PHRASES or _NEGATION.search(text):
        return "dismiss"
    if kind == "voice_transcript" and re.search(
            r"\b(not yet|wait|hold on|later)\b", text):
        return "unknown"  # "yes, but not yet" must never approve
    if kind == "short_reply":
        return "approve" if text in _APPROVE_PHRASES else "unknown"
    # voice transcript: approval phrase as a whole word-run, unnegated
    for phrase in sorted(_APPROVE_PHRASES, key=len, reverse=True):
        if re.search(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])", text):
            return "approve"
    return "unknown"


class SyntheticAdapter:
    """Adapter callback double: records sends, delivers nothing anywhere.

    Real adapters implement the same ``send`` shape and return a receipt
    dict with at least ``receipt_id``. ``fail_times`` simulates transient
    adapter failure so the retry path is provable without a real channel.
    """

    name = "synthetic"

    def __init__(self, fail_times=0):
        self.calls = []
        self._fail_times = fail_times
        self._receipts = {}

    def send(self, *, recipient, channel, text, idempotency_key):
        if idempotency_key in self._receipts:
            return dict(self._receipts[idempotency_key])
        self.calls.append({"recipient": recipient, "channel": channel,
                           "text": text, "idempotency_key": idempotency_key})
        if self._fail_times > 0:
            self._fail_times -= 1
            raise ApprovalError("synthetic adapter failure")
        receipt = {"receipt_id": "syn-" + _sha(idempotency_key)[:16],
                   "adapter": self.name, "channel": channel}
        self._receipts[idempotency_key] = receipt
        return dict(receipt)


class ApprovalInbox:
    """Draft follow-ups awaiting the user, plus watchers and digests."""

    def __init__(self):
        self._items = {}
        self._watchers = {}
        self._digests = {}

    # -- drafts ---------------------------------------------------------
    def create_draft(self, *, recipient, channel, exact_text, expires_at,
                     context="", created_by="agent", now=None, **extra):
        if extra:
            # auto_send (or anything unknown) is refused loudly: a caller
            # who believes this can send itself must find out here.
            raise ApprovalError(
                f"unsupported option(s): {', '.join(sorted(extra))}; "
                "drafts never auto-send")
        now = _now(now)
        expires_at = int(expires_at)
        if expires_at <= now:
            raise ApprovalError("expires_at must be in the future")
        item = {
            "kind": "approval",
            "id": uuid.uuid4().hex,
            "recipient": _label(recipient, "recipient"),
            "channel": _label(channel, "channel"),
            "exact_text": _exact_text(exact_text),
            "context": _label(context, "context") if context else "",
            "created_by": _label(created_by, "created_by"),
            "status": "pending",
            "version": 1,
            "created_at": now,
            "expires_at": expires_at,
            "approval": None,
            "receipt": None,
            "history": [{"event": "created", "at": now, "version": 1}],
        }
        item["text_sha256"] = _sha(item["exact_text"])
        self._items[item["id"]] = item
        return copy.deepcopy(item)

    def _get(self, item_id):
        try:
            return self._items[item_id]
        except KeyError:
            raise ApprovalError(f"unknown approval item: {item_id!r}") from None

    def get(self, item_id):
        return copy.deepcopy(self._get(item_id))

    def pending(self, now=None):
        self.expire_due(now=now)
        return [copy.deepcopy(i) for i in self._items.values()
                if i["status"] == "pending"]

    def expire_due(self, now=None):
        """Expire pending drafts past their deadline. Sends nothing."""
        now = _now(now)
        expired = []
        for item in self._items.values():
            if item["status"] == "pending" and item["expires_at"] <= now:
                item["status"] = "expired"
                item["history"].append({"event": "expired", "at": now,
                                        "version": item["version"]})
                expired.append(item["id"])
        return expired

    def _live_pending(self, item, now):
        if item["status"] == "pending" and item["expires_at"] <= now:
            self.expire_due(now=now)
        if item["status"] != "pending":
            raise ApprovalError(
                f"item is {item['status']}, not pending; nothing changed")

    def approve(self, item_id, *, signal_kind, signal, actor="user",
                expected_sha256=None, now=None):
        """Record the user's approval of the exact current text.

        Approving sends nothing by itself; ``dispatch`` is the separate,
        explicit send step. A dismiss signal dismisses; an unknown signal
        changes nothing and says so.
        """
        now = _now(now)
        item = self._get(item_id)
        if actor != "user":
            raise ApprovalError("approval is human-only; agents cannot approve")
        self._live_pending(item, now)
        if expected_sha256 is not None and expected_sha256 != item["text_sha256"]:
            raise ApprovalError(
                "expected_sha256 does not match the current exact text; "
                "the draft changed since it was shown")
        verdict = parse_signal(signal_kind, signal)
        if verdict == "dismiss":
            return self.dismiss(item_id, actor=actor, now=now)
        if verdict != "approve":
            raise ApprovalError("signal is not a recognisable approval; "
                                "item left pending")
        item["status"] = "approved"
        item["approval"] = {"by": actor, "signal_kind": signal_kind,
                            "at": now, "version": item["version"],
                            "text_sha256": item["text_sha256"]}
        item["history"].append({"event": "approved", "at": now,
                                "version": item["version"],
                                "signal_kind": signal_kind})
        return copy.deepcopy(item)

    def edit(self, item_id, *, exact_text, actor="user", now=None):
        """Replace the draft text: new version, approval cleared.

        The edited text is a new exact action and must be approved again;
        a prior approval never carries across an edit.
        """
        now = _now(now)
        item = self._get(item_id)
        if item["status"] in TERMINAL:
            raise ApprovalError(f"item is {item['status']}; it cannot be edited")
        if item["expires_at"] <= now:
            self.expire_due(now=now)
            raise ApprovalError("item expired before the edit; nothing changed")
        item["exact_text"] = _exact_text(exact_text)
        item["text_sha256"] = _sha(item["exact_text"])
        item["version"] += 1
        item["status"] = "pending"
        item["approval"] = None
        item["receipt"] = None
        item["history"].append({"event": "edited", "at": now,
                                "version": item["version"], "by": actor})
        return copy.deepcopy(item)

    def dismiss(self, item_id, *, actor="user", now=None):
        now = _now(now)
        item = self._get(item_id)
        if actor != "user":
            raise ApprovalError("dismissal is human-only")
        if item["status"] in TERMINAL:
            raise ApprovalError(f"item is already {item['status']}")
        item["status"] = "dismissed"
        item["history"].append({"event": "dismissed", "at": now,
                                "version": item["version"]})
        return copy.deepcopy(item)

    def dispatch(self, item_id, *, adapter, now=None):
        """Send an approved draft through the adapter; store its receipt.

        Refused unless the item is approved, unexpired, and the text still
        hashes to the approved hash. One successful dispatch per version:
        a second call is refused, and a failed attempt retries under the
        same idempotency key so the adapter cannot double-send.
        """
        now = _now(now)
        item = self._get(item_id)
        if item["status"] == "sent":
            raise ApprovalError("already sent; receipt is on the item")
        if item["status"] not in ("approved", "send_failed"):
            raise ApprovalError(
                f"item is {item['status']}; only an approved draft can send")
        if item["expires_at"] <= now:
            raise ApprovalError("approval expired before dispatch; not sent")
        approval = item["approval"] or {}
        if (approval.get("text_sha256") != item["text_sha256"]
                or _sha(item["exact_text"]) != item["text_sha256"]):
            raise ApprovalError("exact text no longer matches the approval; "
                                "not sent")
        key = f"{item['id']}:v{item['version']}:{item['text_sha256'][:16]}"
        try:
            receipt = adapter.send(recipient=item["recipient"],
                                   channel=item["channel"],
                                   text=item["exact_text"],
                                   idempotency_key=key)
        except Exception as exc:  # adapter failure: named, retryable, unsent
            item["status"] = "send_failed"
            item["history"].append({"event": "send_failed", "at": now,
                                    "version": item["version"],
                                    "error": str(exc)[:200]})
            raise ApprovalError(f"adapter send failed: {exc}") from exc
        if not isinstance(receipt, dict) or not receipt.get("receipt_id"):
            item["status"] = "send_failed"
            raise ApprovalError("adapter returned no receipt_id; "
                                "treated as not sent")
        item["status"] = "sent"
        item["receipt"] = {**receipt, "at": now, "version": item["version"],
                           "text_sha256": item["text_sha256"]}
        item["history"].append({"event": "sent", "at": now,
                                "version": item["version"],
                                "receipt_id": receipt["receipt_id"]})
        return copy.deepcopy(item)

    def attention_item(self, item_id, now=None):
        """Needs-you queue shape for one draft (extends, not duplicates)."""
        now = _now(now)
        item = self._get(item_id)
        if item["status"] == "pending" and item["expires_at"] <= now:
            self.expire_due(now=now)
        return {
            "kind": "approval",
            "action": "decide",
            "id": item["id"],
            "title": f"Approve follow-up to {item['recipient']} "
                     f"via {item['channel']}",
            "status": item["status"],
            "waiting_on": "user" if item["status"] == "pending" else None,
            "actionable": item["status"] == "pending",
            "expires_at": item["expires_at"],
            "version": item["version"],
            "text_sha256": item["text_sha256"],
        }

    # -- watcher definitions ---------------------------------------------
    def define_watcher(self, *, name, cadence_minutes, source, instruction,
                       deliver_to="approval_inbox", enabled=True, now=None):
        if deliver_to not in WATCHER_TARGETS:
            raise ApprovalError(
                f"watcher output must land in {WATCHER_TARGETS}, "
                "never a direct send")
        cadence = int(cadence_minutes)
        if not MIN_CADENCE_MINUTES <= cadence <= MAX_CADENCE_MINUTES:
            raise ApprovalError(
                f"cadence_minutes must be {MIN_CADENCE_MINUTES}.."
                f"{MAX_CADENCE_MINUTES}")
        watcher = {
            "kind": "watcher",
            "id": uuid.uuid4().hex,
            "name": _label(name, "name"),
            "cadence_minutes": cadence,
            "source": _label(source, "source"),
            "instruction": _instruction(instruction),
            "deliver_to": deliver_to,
            "enabled": bool(enabled),
            "created_at": _now(now),
            "last_run_at": None,
        }
        if any(w["name"] == watcher["name"] for w in self._watchers.values()):
            raise ApprovalError(f"watcher named {watcher['name']!r} exists")
        self._watchers[watcher["id"]] = watcher
        return copy.deepcopy(watcher)

    def watchers(self):
        return [copy.deepcopy(w) for w in self._watchers.values()]

    def set_watcher_enabled(self, watcher_id, enabled):
        try:
            watcher = self._watchers[watcher_id]
        except KeyError:
            raise ApprovalError(f"unknown watcher: {watcher_id!r}") from None
        watcher["enabled"] = bool(enabled)
        return copy.deepcopy(watcher)

    def due_watchers(self, now=None):
        """Enabled watchers whose cadence has elapsed (definitions only)."""
        now = _now(now)
        due = []
        for watcher in self._watchers.values():
            if not watcher["enabled"]:
                continue
            last = watcher["last_run_at"]
            if last is None or last + watcher["cadence_minutes"] * 60 <= now:
                due.append(copy.deepcopy(watcher))
        return due

    def mark_watcher_run(self, watcher_id, now=None):
        try:
            watcher = self._watchers[watcher_id]
        except KeyError:
            raise ApprovalError(f"unknown watcher: {watcher_id!r}") from None
        watcher["last_run_at"] = _now(now)
        return copy.deepcopy(watcher)

    # -- morning digest ---------------------------------------------------
    def build_digest(self, *, date_label, deliver_at, sections, now=None):
        """Queue one morning-digest delivery item.

        ``sections`` is a list of {heading, lines:[str]}. Pending approval
        summaries are attached automatically (recipient, expiry, version)
        so the digest points at the inbox instead of carrying sendable
        text. Building a digest sends nothing.
        """
        now = _now(now)
        if not isinstance(sections, list) or not sections:
            raise ApprovalError("digest needs at least one section")
        clean = []
        for section in sections:
            if not isinstance(section, dict):
                raise ApprovalError("digest sections must be dicts")
            heading = _label(section.get("heading", ""), "heading")
            lines = section.get("lines") or []
            if not all(isinstance(line, str) for line in lines):
                raise ApprovalError("digest lines must be strings")
            clean.append({"heading": heading,
                          "lines": [line[:MAX_TEXT] for line in lines]})
        self.expire_due(now=now)
        digest = {
            "kind": "morning_digest",
            "id": uuid.uuid4().hex,
            "date_label": _label(date_label, "date_label"),
            "deliver_at": int(deliver_at),
            "sections": clean,
            "pending_approvals": [
                {"id": i["id"], "recipient": i["recipient"],
                 "channel": i["channel"], "expires_at": i["expires_at"],
                 "version": i["version"]}
                for i in self._items.values() if i["status"] == "pending"],
            "status": "queued",
            "receipt": None,
            "created_at": now,
        }
        self._digests[digest["id"]] = digest
        return copy.deepcopy(digest)

    def deliver_digest(self, digest_id, *, receipt_id, now=None):
        """Mark a queued digest delivered, with the delivery receipt."""
        try:
            digest = self._digests[digest_id]
        except KeyError:
            raise ApprovalError(f"unknown digest: {digest_id!r}") from None
        if digest["status"] != "queued":
            raise ApprovalError(f"digest is {digest['status']}, not queued")
        digest["status"] = "delivered"
        digest["receipt"] = {"receipt_id": _label(receipt_id, "receipt_id"),
                             "at": _now(now)}
        return copy.deepcopy(digest)

    def acknowledge_digest(self, digest_id, *, actor="user", now=None):
        try:
            digest = self._digests[digest_id]
        except KeyError:
            raise ApprovalError(f"unknown digest: {digest_id!r}") from None
        if actor != "user":
            raise ApprovalError("acknowledgement is human-only")
        if digest["status"] != "delivered":
            raise ApprovalError(f"digest is {digest['status']}, not delivered")
        digest["status"] = "acknowledged"
        digest["acknowledged_at"] = _now(now)
        return copy.deepcopy(digest)

    # -- portability --------------------------------------------------------
    def export(self):
        return {"items": copy.deepcopy(list(self._items.values())),
                "watchers": copy.deepcopy(list(self._watchers.values())),
                "digests": copy.deepcopy(list(self._digests.values()))}

    @classmethod
    def import_(cls, data):
        """Rebuild an inbox, refusing any draft whose text was tampered."""
        inbox = cls()
        for item in data.get("items", []):
            if _sha(item["exact_text"]) != item.get("text_sha256"):
                raise ApprovalError(
                    "imported draft text does not match its text_sha256; "
                    "refusing the whole import")
            approval = item.get("approval")
            if approval and approval.get("text_sha256") != item["text_sha256"]:
                raise ApprovalError(
                    "imported approval is bound to different text; "
                    "refusing the whole import")
            inbox._items[item["id"]] = copy.deepcopy(item)
        for watcher in data.get("watchers", []):
            inbox._watchers[watcher["id"]] = copy.deepcopy(watcher)
        for digest in data.get("digests", []):
            inbox._digests[digest["id"]] = copy.deepcopy(digest)
        return inbox

    def export_json(self):
        return json.dumps(self.export(), sort_keys=True)
