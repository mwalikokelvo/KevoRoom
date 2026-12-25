"""Approval inbox, watcher definitions, and morning-digest items.

Original KevoRoom surface for draft follow-ups an agent prepares and the
user alone releases. The rules that define this module:

- A draft binds the EXACT action -- recipient + channel + text -- by
  SHA-256 (same binding idea as the human gate's head-SHA review).
  Approval covers that action hash and version only; any edit makes a
  new version that needs a fresh approval (approve-every-edit), and
  dispatch re-checks recipient, channel, text, and version.
- Nothing ever auto-sends. Creating, expiring, or sweeping a draft sends
  nothing. The only send path is ``dispatch`` on an item the user has
  explicitly approved, through a caller-supplied adapter callback, and it
  records the adapter's receipt. There is no ``auto_send`` option; asking
  for one is refused, not ignored.
- Approval is human-only and can arrive as a thumbs-up, a short reply, or
  a voice-note transcript. Negations never approve, in any apostrophe
  spelling: a standalone no/skip/never, any ``n't`` contraction
  (shouldn't/can't/won't/didn't, dropped-apostrophe shouldnt/cant/wont),
  ``cannot``, or refuse/decline vetoes a voice transcript before any
  strong-phrase match, and hedges ("but...", "haven't decided",
  "hold off / holdoff / pause / delay ... send it", "remember to
  send...") and reported speech in any verb form ("she wants me to
  send it", "he wrote send it", "she's asking / he keeps saying /
  she is texting me send it", "she is urging / begging / requesting /
  insisting / messaging ... send it", "she needs / would like me to
  send it") leave it unapproved. Structurally, a strong phrase
  approves only as the whole transcript in leading or first-person
  framing ("send it", "go ahead", "please / yes / no problem, send
  it", "I want you to send it", "I approve") -- never as a substring
  of reported or third-person framing, whatever verb carries it. A
  false dismiss is
  recoverable; a false approve sends, so parsing errs toward not
  approving.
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

Trust boundaries the caller/server lane must own:

- ``actor="user"`` is an unauthenticated label in this module. The server
  lane must bind it to an authenticated human session, never accept it
  from client/agent input. ``dispatch`` has no actor gate by design --
  any caller may send once the user has approved -- so the server lane
  must gate who can dispatch and leave the user a revoke window.
- Adapters MUST dedupe on ``idempotency_key``: concurrent dispatch calls
  and a timeout after a real send both rely on adapter-side dedupe to
  avoid a double-send. A retry of the same version reuses the key; an
  edit is a new version with a new key, so editing after an ambiguous
  send failure can send different text after the first may have landed.
- Import never trusts a portable record's approval: imported
  approved/send_failed drafts downgrade to pending with approval cleared
  and need a fresh human approval; watcher targets/cadence and digest
  status are re-validated the same way.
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
MAX_DIGEST_SECTIONS = 20
MAX_DIGEST_LINES = 100
MAX_DIGEST_LINE = 1000

_APPROVE_PHRASES = {
    "yes", "yep", "yeah", "ok", "okay", "send", "send it", "approved",
    "approve", "go ahead", "looks good", "perfect", "👍", "+1",
}
_DISMISS_PHRASES = {
    "no", "nope", "dismiss", "discard", "delete", "skip", "not now",
    "don't send", "do not send", "never mind", "nevermind",
}
_NEGATION = re.compile(r"\b(\w+n't|cannot|can not|do not|never|not|no)\b"
                       r".*\b(send|approve)\b")
# A standalone veto word anywhere in a transcript kills approval, even
# after an initial "yeah": "yeah, no, let's skip it" dismisses. Any
# n't contraction (shouldn't/can't/won't/didn't/...), cannot, and
# refuse/decline veto too, before strong-phrase matching: "you
# shouldn't send it" must never approve via the "send it" inside it.
_VETO = re.compile(r"\b(no|nope|skip|never|do not|not|dismiss|discard|"
                   r"delete|cancel|stop|cannot|can not|refus\w*|declin\w*)\b"
                   r"|\b\w+n't\b")
# Explicit dismissals override a hedge ("she said we shouldn't send
# it" dismisses). "haven't" is the one n't left out: "haven't decided"
# is a hedge, so it leaves the item pending instead of dismissing it.
_EXPLICIT_DISMISS = re.compile(
    r"\b(no|nope|skip|never|do not|dismiss|discard|delete|cancel|stop|"
    r"cannot|can not|refus\w*|declin\w*)\b|\b(?!haven't\b)\w+n't\b")
# Hedges/deferrals are not approvals and not dismissals: leave pending.
# Includes deferrals ("hold off / holdoff / pause / delay ... send
# it") and reported speech: someone else's wish or words ("she wants
# me to send it", "he wrote send it") are not the user's instruction.
# Reporting verbs hedge outright in every form -- base, past, present,
# and gerund (say/said/says/saying, ask/asked/asks/asking,
# text/texted/texts/texting, message/messaged/messages/messaging,
# urge/urged/urges/urging, beg/begged/begs/begging,
# request/requested/requests/requesting, insist/insisted/insists/
# insisting, need/needed/needs/needing, would like, ...) -- so
# contracted/auxiliary subjects need no pattern of their own: "she's
# asking", "they were asking", "he keeps saying", "she is texting me
# send it", "she is urging / begging / requesting me to send it",
# "he insists / messages send it", and "she needs / would like me to
# send it" all leave it pending, exactly as "I said send it" already
# did. This list is defence in depth only: the structural rule below
# (anchored leading/first-person framing) already leaves ANY reported
# or third-person framing pending, whatever verb carries it, so a
# synonym missing here cannot approve. First-person frames are matched
# before this hedge, so "I need / would like you to send it" and "I'm
# asking / requesting you to send it" still approve.
_HEDGE = re.compile(r"\b(but|wait|hold[ -]?on|hold[ -]?off|pause|paused|"
                    r"pausing|delay|delayed|delaying|later|not yet|maybe|"
                    r"perhaps|remember|said|say|says|saying|told|tell|"
                    r"tells|telling|asked|ask|asks|asking|wants|wanted|"
                    r"wrote|write|writes|writing|text|texted|texts|"
                    r"texting|email|emailed|emails|emailing|message|"
                    r"messaged|messages|messaging|reply|replied|replies|"
                    r"replying|mention|mentioned|mentions|mentioning|"
                    r"suggest|suggested|suggests|suggesting|instruct|"
                    r"instructed|instructs|instructing|quote|quoted|"
                    r"quotes|quoting|call|called|calls|calling|urge|"
                    r"urged|urges|urging|beg|begged|begs|begging|"
                    r"request|requested|requests|requesting|insist|"
                    r"insisted|insists|insisting|need|needed|needs|"
                    r"needing|demand|demanded|demands|demanding|plead|"
                    r"pleaded|pleads|pleading|according to|would like|"
                    r"if|when|haven't|undecided|tomorrow)\b"
                    r"|\bwant(?:s|ed)? (?:me|us) to\b")
# Structural voice approval: a strong phrase approves ONLY as the whole
# transcript in leading or first-person framing -- "send it", "go
# ahead", "please / yes / no problem, send it" (the last is stripped
# to "send it" in _normalise_signal), "I want / need / would like you
# to send it", "I'm asking / requesting you to send it", "I insist you
# send it", "I approve". It is never a substring search: reported or
# third-person framing ("she is urging me to send it", "my boss, send
# it", "after lunch, send it") cannot match an anchored pattern, so it
# stays unknown whatever reporting verb -- listed or not -- carries
# it. A bare interior "yes"/"send" is likewise not an approval ("she
# said yes", "remember to send the invoice" must not approve).
_SEP = r"[,. ]+"
_ASSENT = r"(?:yes|yeah|yep|ok|okay|sure|alright|all right|fine|great|perfect)"
_CORE = (r"(?:send (?:it|that|this)|go ahead(?: and send(?: it)?)?|"
         r"approve it|approved|looks good|send)")
_TAIL = rf"(?:{_SEP}(?:now|please|thanks|thank you))*"
_VOICE_APPROVE = re.compile(
    # Leading: [assent] [please] core [, core] [now/please/thanks]
    rf"(?:{_ASSENT}{_SEP})*(?:(?:please|thanks|thank you){_SEP})*{_CORE}"
    rf"(?:{_SEP}{_CORE})?{_TAIL}"
    # Assent alone (the pre-existing approval phrases only): "yes",
    # "okay please", "perfect thanks" -- a bare "fine"/"sure" is not.
    rf"|(?:yes|yeah|yep|ok|okay|perfect){_TAIL}"
    # First person: "I approve [it] [, send it]"
    rf"|i(?: approve| am approving|'m approving)(?: (?:it|this|that))?"
    rf"(?:{_SEP}{_CORE})?{_TAIL}"
    # First person: "I want / need / would like you to send it"
    r"|i(?: want| need| would like|'d like) you to "
    rf"(?:send (?:it|that|this)|go ahead){_TAIL}"
    # First person: "I'm asking / requesting / urging / begging you to
    # send it", "I ask / request you to send it"
    r"|i(?: am asking|'m asking| am requesting|'m requesting|"
    r" am urging|'m urging| am begging|'m begging| ask| request) you to "
    rf"(?:send (?:it|that|this)|go ahead){_TAIL}"
    # First person: "I insist [that] you send it" / "I insist, send it"
    rf"|i insist(?: that)? you send (?:it|that|this){_TAIL}"
    rf"|i insist{_SEP}{_CORE}{_TAIL}")


class ApprovalError(ValueError):
    """Refused transition; the message names why, nothing was changed."""


def _now(now):
    return int(time.time()) if now is None else int(now)


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _action_sha(recipient, channel, text):
    """Hash binding WHO it goes to, WHERE, and WHAT sends -- approval of
    the text alone would let a swapped recipient ride an old approval."""
    payload = json.dumps([recipient, channel, text], ensure_ascii=False,
                         separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _epoch(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ApprovalError(f"{field} must be an epoch number")
    return int(value)


def _strict_int(value, field):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ApprovalError(f"{field} must be an integer")
    return value


def _strict_bool(value, field):
    if not isinstance(value, bool):
        raise ApprovalError(f"{field} must be true or false")
    return value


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


# Dropped-apostrophe n't forms phone transcription emits; each is
# restored to its contraction so the n't veto sees it.
_DROPPED_NT = {
    "aint": "ain't", "arent": "aren't", "cant": "can't",
    "couldnt": "couldn't", "didnt": "didn't", "doesnt": "doesn't",
    "dont": "don't", "hadnt": "hadn't", "hasnt": "hasn't",
    "havent": "haven't", "isnt": "isn't", "mustnt": "mustn't",
    "neednt": "needn't", "shant": "shan't", "shouldnt": "shouldn't",
    "wasnt": "wasn't", "werent": "weren't", "wont": "won't",
    "wouldnt": "wouldn't",
}


def _normalise_signal(payload):
    """Casefold and unify apostrophe spellings: phone transcription emits
    curly apostrophes (don\u2019t), spaced ones (should n't), and dropped
    ones (shouldnt/cant/wont); all must read as the negation they are
    before any phrase matching."""
    text = payload.casefold()
    for curly in "\u2019\u2018\u201b\u02bc`\u00b4":
        text = text.replace(curly, "'")
    text = re.sub(r"\b(\w+) n't\b", r"\1n't", text)
    for dropped, contraction in _DROPPED_NT.items():
        text = re.sub(rf"\b{dropped}\b", contraction, text)
    text = re.sub(r"\s+", " ", text.strip()).strip(" .!")
    # "no problem, send it" is assent, not a veto; a later real negation
    # ("no problem, don't send") still vetoes below.
    text = re.sub(r"^no (problem|worries)( at all)?[,. ]+", "", text)
    return text


def parse_signal(kind, payload):
    """Classify a user signal as approve / dismiss / unknown.

    Thumbs-up is its own kind so a reaction can never be mistaken for
    typed text, and its payload is strict (``1`` is not a thumbs-up).
    Short replies must match an approval phrase exactly (after
    trim/casefold/punctuation/apostrophe normalisation). Voice
    transcripts approve only when the whole transcript is a strong
    phrase in leading or first-person framing ("send it", "go ahead",
    "please / yes / no problem, send it", "I want you to send it",
    "I approve"); reported or third-person framing ("she is urging /
    begging / requesting / insisting / messaging ... send it", "she
    needs / would like me to send it") is unknown, whatever verb
    carries it. Any veto word (no/skip/never, any n't contraction,
    cannot, refuse/decline) dismisses and any hedge (but/wait/haven't
    decided/hold off/pause/delay/remember to...) leaves it unknown: a
    false dismiss is recoverable, a false approve sends.
    """
    if kind not in SIGNAL_KINDS:
        raise ApprovalError(f"unknown signal kind: {kind!r}")
    if kind == "thumbs_up":
        if payload is True or (isinstance(payload, str)
                               and payload in ("\U0001f44d", "+1")):
            return "approve"
        return "unknown"
    if not isinstance(payload, str) or not payload.strip():
        return "unknown"
    text = _normalise_signal(payload)
    if text in _DISMISS_PHRASES:
        return "dismiss"
    if _EXPLICIT_DISMISS.search(text):
        return "dismiss"  # "she said we shouldn't send it" dismisses
    if kind == "voice_transcript":
        if "?" in payload:
            return "unknown"  # a question is not an instruction to send
        # Anchored leading/first-person framing only, checked before
        # the hedge so first-person "I need / would like / I'm asking
        # you to send it" approves; the pattern admits no hedge word
        # outside that frame, so "yes, but not yet" cannot match it.
        if _VOICE_APPROVE.fullmatch(text):
            return "approve"
    if _HEDGE.search(text):
        return "unknown"  # "yes, but not yet" / "haven't decided"
    if _VETO.search(text) or _NEGATION.search(text):
        return "dismiss"
    if kind == "short_reply":
        return "approve" if text in _APPROVE_PHRASES else "unknown"
    return "unknown"


class SyntheticAdapter:
    """Adapter callback double: records sends, delivers nothing anywhere.

    Real adapters implement the same ``send`` shape, return a receipt
    dict with at least ``receipt_id``, and MUST dedupe on
    ``idempotency_key`` (return the original receipt for a repeated key
    without sending again): concurrent dispatch and post-send timeouts
    rely on that dedupe. ``fail_times`` simulates transient adapter
    failure so the retry path is provable without a real channel.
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
        expires_at = _epoch(expires_at, "expires_at")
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
        item["action_sha256"] = _action_sha(item["recipient"],
                                            item["channel"],
                                            item["exact_text"])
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
        """Expire drafts past their deadline. Sends nothing. Approved and
        send_failed drafts expire too, so status never claims an approval
        that dispatch would refuse."""
        now = _now(now)
        expired = []
        for item in self._items.values():
            if (item["status"] in ("pending", "approved", "send_failed")
                    and item["expires_at"] <= now):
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
                expected_sha256=None, expected_action_sha256=None,
                now=None):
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
        if (expected_action_sha256 is not None
                and expected_action_sha256 != item["action_sha256"]):
            raise ApprovalError(
                "expected_action_sha256 does not match the current "
                "recipient+channel+text; the action changed since it "
                "was shown")
        verdict = parse_signal(signal_kind, signal)
        if verdict == "dismiss":
            return self.dismiss(item_id, actor=actor, now=now)
        if verdict != "approve":
            raise ApprovalError("signal is not a recognisable approval; "
                                "item left pending")
        item["status"] = "approved"
        item["approval"] = {"by": actor, "signal_kind": signal_kind,
                            "at": now, "version": item["version"],
                            "text_sha256": item["text_sha256"],
                            "action_sha256": item["action_sha256"],
                            "recipient": item["recipient"],
                            "channel": item["channel"]}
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
        item["action_sha256"] = _action_sha(item["recipient"],
                                            item["channel"],
                                            item["exact_text"])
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
        if (approval.get("by") != "user"
                or approval.get("version") != item["version"]
                or approval.get("text_sha256") != item["text_sha256"]
                or _sha(item["exact_text"]) != item["text_sha256"]
                or approval.get("action_sha256") != item["action_sha256"]
                or _action_sha(item["recipient"], item["channel"],
                               item["exact_text"]) != item["action_sha256"]):
            raise ApprovalError(
                "recipient/channel/text/version no longer match the "
                "approval; not sent")
        # The key carries the full action hash, not just the text: a
        # changed recipient/channel is a different action and must
        # never dedupe onto (inherit the receipt of) another action's
        # send, even with identical text.
        key = (f"{item['id']}:v{item['version']}:"
               f"{item['text_sha256'][:16]}:{item['action_sha256']}")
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
                           "text_sha256": item["text_sha256"],
                           "action_sha256": item["action_sha256"]}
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
            "action_sha256": item["action_sha256"],
        }

    # -- watcher definitions ---------------------------------------------
    def define_watcher(self, *, name, cadence_minutes, source, instruction,
                       deliver_to="approval_inbox", enabled=True, now=None):
        if deliver_to not in WATCHER_TARGETS:
            raise ApprovalError(
                f"watcher output must land in {WATCHER_TARGETS}, "
                "never a direct send")
        cadence = _strict_int(cadence_minutes, "cadence_minutes")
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
            "enabled": _strict_bool(enabled, "enabled"),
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
        watcher["enabled"] = _strict_bool(enabled, "enabled")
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
    @staticmethod
    def _clean_sections(sections):
        """Bound caller sections: count, total lines, and line length are
        refused past the caps, never silently truncated."""
        if not isinstance(sections, list) or not sections:
            raise ApprovalError("digest needs at least one section")
        if len(sections) > MAX_DIGEST_SECTIONS:
            raise ApprovalError(
                f"digest has more than {MAX_DIGEST_SECTIONS} sections")
        clean, total_lines = [], 0
        for section in sections:
            if not isinstance(section, dict):
                raise ApprovalError("digest sections must be dicts")
            heading = _label(section.get("heading", ""), "heading")
            lines = section.get("lines") or []
            if not isinstance(lines, list) or not all(
                    isinstance(line, str) for line in lines):
                raise ApprovalError("digest lines must be strings")
            total_lines += len(lines)
            if total_lines > MAX_DIGEST_LINES:
                raise ApprovalError(
                    f"digest has more than {MAX_DIGEST_LINES} lines")
            if any(len(line) > MAX_DIGEST_LINE for line in lines):
                raise ApprovalError(
                    f"digest line longer than {MAX_DIGEST_LINE} characters")
            clean.append({"heading": heading, "lines": list(lines)})
        return clean

    def build_digest(self, *, date_label, deliver_at, sections, now=None):
        """Queue one morning-digest delivery item.

        ``sections`` is a list of {heading, lines:[str]}. Pending approval
        summaries are attached automatically (recipient, expiry, version)
        so the digest points at the inbox instead of carrying sendable
        text. Building a digest sends nothing.
        """
        now = _now(now)
        clean = self._clean_sections(sections)
        self.expire_due(now=now)
        digest = {
            "kind": "morning_digest",
            "id": uuid.uuid4().hex,
            "date_label": _label(date_label, "date_label"),
            "deliver_at": _epoch(deliver_at, "deliver_at"),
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
    def import_(cls, data, now=None):
        """Rebuild an inbox from portable records, trusting none of them.

        A record crossing a trust boundary (sync/relay/partner) must not
        be able to forge the human gate: approved/send_failed drafts
        downgrade to pending with approval and receipt cleared (fresh
        human approval after import), watcher target/cadence are
        re-validated, delivered/acknowledged digests downgrade to
        queued, and text/action hashes must match the record's own
        recipient+channel+text. Terminal sent/dismissed/expired drafts
        stay terminal (a sent draft must never become sendable again).
        Malformed records raise ApprovalError, never bare KeyError.
        """
        now = _now(now)
        if not isinstance(data, dict):
            raise ApprovalError("import data must be a dict")
        inbox = cls()
        try:
            items = data.get("items", [])
            watchers = data.get("watchers", [])
            digests = data.get("digests", [])
            for name, records in (("items", items), ("watchers", watchers),
                                  ("digests", digests)):
                if not isinstance(records, list):
                    raise ApprovalError(f"import {name} must be a list")
            for raw in items:
                item = cls._import_item(raw, now)
                if item["id"] in inbox._items:
                    raise ApprovalError(
                        f"duplicate imported item id: {item['id']!r}")
                inbox._items[item["id"]] = item
            for raw in watchers:
                watcher = cls._import_watcher(raw)
                if watcher["id"] in inbox._watchers:
                    raise ApprovalError(
                        f"duplicate imported watcher id: {watcher['id']!r}")
                if any(w["name"] == watcher["name"]
                       for w in inbox._watchers.values()):
                    raise ApprovalError(
                        f"duplicate imported watcher name: "
                        f"{watcher['name']!r}")
                inbox._watchers[watcher["id"]] = watcher
            for raw in digests:
                digest = cls._import_digest(raw, inbox)
                if digest["id"] in inbox._digests:
                    raise ApprovalError(
                        f"duplicate imported digest id: {digest['id']!r}")
                inbox._digests[digest["id"]] = digest
        except ApprovalError:
            raise
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ApprovalError(f"malformed import record: {exc}") from exc
        return inbox

    @staticmethod
    def _import_item(raw, now):
        if not isinstance(raw, dict):
            raise ApprovalError("imported item must be a dict")
        item = copy.deepcopy(raw)
        item["id"] = _label(item.get("id"), "id")
        item["kind"] = "approval"
        item["recipient"] = _label(item.get("recipient"), "recipient")
        item["channel"] = _label(item.get("channel"), "channel")
        item["exact_text"] = _exact_text(item.get("exact_text"))
        context = item.get("context") or ""
        item["context"] = _label(context, "context") if context else ""
        item["created_by"] = _label(item.get("created_by") or "agent",
                                    "created_by")
        if item.get("status") not in STATUSES:
            raise ApprovalError(
                f"imported item has unknown status: {item.get('status')!r}")
        item["version"] = _strict_int(item.get("version"), "version")
        if item["version"] < 1:
            raise ApprovalError("imported item version must be >= 1")
        item["created_at"] = _strict_int(item.get("created_at"),
                                         "created_at")
        item["expires_at"] = _strict_int(item.get("expires_at"),
                                         "expires_at")
        if not isinstance(item.get("history", []), list):
            raise ApprovalError("imported item history must be a list")
        item.setdefault("history", [])
        if _sha(item["exact_text"]) != item.get("text_sha256"):
            raise ApprovalError(
                "imported draft text does not match its text_sha256; "
                "refusing the whole import")
        action_sha = _action_sha(item["recipient"], item["channel"],
                                 item["exact_text"])
        if item.get("action_sha256") not in (None, action_sha):
            raise ApprovalError(
                "imported draft recipient/channel/text do not match its "
                "action_sha256; refusing the whole import")
        item["action_sha256"] = action_sha
        approval = item.get("approval")
        if approval is not None and not isinstance(approval, dict):
            raise ApprovalError("imported approval must be a dict or null")
        if approval and approval.get("text_sha256") not in (
                None, item["text_sha256"]):
            raise ApprovalError(
                "imported approval is bound to different text; "
                "refusing the whole import")
        if item["status"] in ("pending", "approved", "send_failed"):
            if item["status"] != "pending":
                item["history"].append(
                    {"event": "imported_downgraded_to_pending", "at": now,
                     "version": item["version"],
                     "from_status": item["status"]})
            # Never trust an imported approval: fresh human approval
            # after import is the only way back to dispatchable.
            item["status"] = "pending"
            item["approval"] = None
            item["receipt"] = None
        elif item["status"] == "sent":
            receipt = item.get("receipt")
            if not isinstance(receipt, dict) or not receipt.get("receipt_id"):
                raise ApprovalError(
                    "imported sent draft has no receipt_id; "
                    "refusing the whole import")
        else:  # dismissed / expired stay terminal, approval cleared
            item["approval"] = None
            item["receipt"] = None
        return item

    @staticmethod
    def _import_watcher(raw):
        if not isinstance(raw, dict):
            raise ApprovalError("imported watcher must be a dict")
        watcher = copy.deepcopy(raw)
        watcher["id"] = _label(watcher.get("id"), "id")
        watcher["kind"] = "watcher"
        watcher["name"] = _label(watcher.get("name"), "name")
        watcher["source"] = _label(watcher.get("source"), "source")
        watcher["instruction"] = _instruction(watcher.get("instruction"))
        if watcher.get("deliver_to") not in WATCHER_TARGETS:
            raise ApprovalError(
                f"imported watcher output must land in {WATCHER_TARGETS}, "
                "never a direct send")
        cadence = _strict_int(watcher.get("cadence_minutes"),
                              "cadence_minutes")
        if not MIN_CADENCE_MINUTES <= cadence <= MAX_CADENCE_MINUTES:
            raise ApprovalError(
                f"imported cadence_minutes must be "
                f"{MIN_CADENCE_MINUTES}..{MAX_CADENCE_MINUTES}")
        watcher["cadence_minutes"] = cadence
        watcher["enabled"] = _strict_bool(watcher.get("enabled", True),
                                          "enabled")
        watcher["created_at"] = _strict_int(watcher.get("created_at"),
                                            "created_at")
        last = watcher.get("last_run_at")
        watcher["last_run_at"] = (None if last is None
                                  else _strict_int(last, "last_run_at"))
        return watcher

    @classmethod
    def _import_digest(cls, raw, inbox):
        if not isinstance(raw, dict):
            raise ApprovalError("imported digest must be a dict")
        digest = copy.deepcopy(raw)
        digest["id"] = _label(digest.get("id"), "id")
        digest["kind"] = "morning_digest"
        digest["date_label"] = _label(digest.get("date_label"),
                                      "date_label")
        digest["deliver_at"] = _strict_int(digest.get("deliver_at"),
                                           "deliver_at")
        digest["created_at"] = _strict_int(digest.get("created_at"),
                                           "created_at")
        digest["sections"] = cls._clean_sections(digest.get("sections"))
        if digest.get("status") not in ("queued", "delivered",
                                        "acknowledged"):
            raise ApprovalError(
                f"imported digest has unknown status: "
                f"{digest.get('status')!r}")
        # Never trust an imported delivery/acknowledgement receipt.
        digest["status"] = "queued"
        digest["receipt"] = None
        digest.pop("acknowledged_at", None)
        # Pending summaries are rebuilt from the imported inbox, not
        # trusted from the record (they must carry no sendable text).
        digest["pending_approvals"] = [
            {"id": i["id"], "recipient": i["recipient"],
             "channel": i["channel"], "expires_at": i["expires_at"],
             "version": i["version"]}
            for i in inbox._items.values() if i["status"] == "pending"]
        return digest

    def export_json(self):
        return json.dumps(self.export(), sort_keys=True)
