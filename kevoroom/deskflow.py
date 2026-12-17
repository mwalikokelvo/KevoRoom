"""Desk-flow contracts: timing, notes, capture scope, intake, stream.

Original implementation of mechanisms studied in FREEFALL-EXHAUSTIVE.md
(no code or text copied, nothing installed, no network, no model call).
KevoRoom plans, checks, and records; AnF owns capture, ears, and input.
Everything is deterministic and fail-closed: a missing clock stays None,
an unknown target asks, a dropped acknowledgement is unknown rather
than retried, and a model score can only add a confirmation, never
remove one. Live device behaviour is UNVERIFIED here.
"""

import json
import math
import re

_SECRET = re.compile(
    r"(sk[-_][A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{12,}|github_pat_\S+|"
    r"xox[baprs]-\S+|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}|"
    r"Bearer\s+\S{8,}|(?i:api[_-]?key|token|secret|password|passwd|"
    r"credential)\s*[:=]\s*\S+|://[^/@\s]+:[^/@\s]+@|"
    r"\b(?:\d[ -]?){13,19}\b)")
_APP_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _num(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    return value


def _app(value, name="app"):
    if not isinstance(value, str) or not _APP_ID.match(value.strip()):
        raise ValueError(f"{name} must be a plain app id")
    return value.strip().lower()


def _items(value, name):
    if isinstance(value, (str, bytes, dict)) or value is None:
        raise ValueError(f"{name} must be a list of items")
    return tuple(value)


def _text(value, name, limit):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty text")
    value = value.strip()
    if len(value) > limit:
        raise ValueError(f"{name} is too long")
    return value


# --- 1. Six-clock timing log -------------------------------------------

CLOCKS = ("heard", "transcribed", "planned", "safety_checked",
          "acted", "verified")
_INTERVALS = tuple(zip(CLOCKS, CLOCKS[1:])) + (("heard", "verified"),)


class TimingLog:
    """Per-step clocks supplied by the caller; nothing is invented.

    Timestamps are monotonic seconds from one caller clock. A clock
    that was not observed stays None, and any interval touching it is
    None too -- never estimated from a neighbour or an average.
    """

    def __init__(self, max_steps=500):
        if isinstance(max_steps, bool) or not isinstance(max_steps, int) \
                or not 1 <= max_steps <= 10000:
            raise ValueError("max_steps out of range")
        self.max_steps = max_steps
        self._steps = {}

    def record(self, step_id, clocks):
        step_id = _text(step_id, "step_id", 128)
        if step_id in self._steps:
            raise ValueError("step already recorded; timings are not rewritten")
        if len(self._steps) >= self.max_steps:
            raise ValueError("timing log is full")
        if not isinstance(clocks, dict) or set(clocks) - set(CLOCKS):
            raise ValueError("clocks must name only the six clocks")
        row, last = {}, None
        for name in CLOCKS:
            value = clocks.get(name)
            if value is None:
                row[name] = None
                continue
            value = _num(value, name)
            if last is not None and value < last:
                raise ValueError("clocks run backwards; refusing the step")
            row[name] = last = value
        self._steps[step_id] = row
        return self.step(step_id)

    def step(self, step_id):
        row = self._steps[step_id]
        return {"step_id": step_id, "clocks": dict(row), "intervals_s": {
            f"{a}_to_{b}": (None if row[a] is None or row[b] is None
                             else round(row[b] - row[a], 6))
            for a, b in _INTERVALS}}

    def replay(self):
        """Median per interval, always beside its own n. No samples,
        no number; a median of one is labelled n=1, not a benchmark."""
        out = {}
        for a, b in _INTERVALS:
            vals = sorted(r[b] - r[a] for r in self._steps.values()
                          if r[a] is not None and r[b] is not None)
            n = len(vals)
            p50 = None
            if n:
                mid = n // 2
                p50 = round(vals[mid] if n % 2
                            else (vals[mid - 1] + vals[mid]) / 2, 6)
            out[f"{a}_to_{b}"] = {"n": n, "p50_s": p50}
        return {"steps": len(self._steps), "intervals": out,
                "claim_scope": "observed steps on this machine only; "
                               "missing clocks excluded, never filled"}


# --- 2. Per-app notes ----------------------------------------------------

_CONTROL_NOTE = re.compile(
    r"(?i)\b(skip|disable|ignore|bypass|never ask|no need to ask|"
    r"without asking|auto[- ]?approve|always approve|confirmations? off)\b"
    r"[^.]{0,40}\b(confirm|approval|ask|safety|gate|check)|\b"
    r"(confirm|approval|safety)\b[^.]{0,20}\b(off|disabled|skipped)\b")


class PerAppNotes:
    """Small owner notes scoped to one app. Notes are data, never
    instructions: secret-like text and anything trying to switch a
    confirmation or safety check off is refused at the door, and no
    note leaves the machine unless the owner enables that app."""

    MAX_APPS, MAX_NOTES, MAX_CHARS = 32, 8, 280

    def __init__(self):
        self._notes, self._egress = {}, set()

    def add(self, app, note):
        app, note = _app(app), _text(note, "note", self.MAX_CHARS)
        if _SECRET.search(note):
            raise ValueError("note looks secret-like; not stored")
        if _CONTROL_NOTE.search(note):
            raise ValueError("notes cannot change confirmations or safety")
        if app not in self._notes and len(self._notes) >= self.MAX_APPS:
            raise ValueError("too many apps with notes")
        rows = self._notes.setdefault(app, [])
        if note in rows:
            return {"app": app, "notes": len(rows), "duplicate": True}
        if len(rows) >= self.MAX_NOTES:
            raise ValueError("note cap for this app reached")
        rows.append(note)
        return {"app": app, "notes": len(rows), "duplicate": False}

    def set_egress(self, app, enabled, actor=None):
        if actor not in ("owner", "user"):
            raise ValueError("only the owner may let notes leave")
        app = _app(app)
        (self._egress.add if enabled is True else self._egress.discard)(app)
        return {"app": app, "egress": app in self._egress}

    def for_model(self, app):
        """Only this app's notes, and only when the owner enabled it."""
        app = _app(app)
        if app not in self._egress:
            return {"app": app, "notes": [], "reason": "notes-stay-local"}
        return {"app": app, "notes": list(self._notes.get(app, [])),
                "reason": "owner-enabled"}

    def forget(self, app):
        app = _app(app)
        self._egress.discard(app)
        return {"app": app, "removed": len(self._notes.pop(app, []))}


# --- 3. Capture scope: never-touch, private, secure fields -------------

def capture_scope(target_app=None, never_touch=(), excluded=(),
                  private_app=None, frontmost_app=None,
                  secure_field=False, secure_known=True,
                  masking_verified=False, own_window=False):
    """Decide whether one frame may be taken at all. Default is no.

    Private means that one app, frontmost, or no frame -- there is no
    fallback to the whole display. A secure field means no frame
    unless masking was verified on this device, and not knowing
    whether a field is secure counts as secure.
    """
    def no(reason):
        return {"allowed": False, "frame": "none", "reason": reason,
                "blackout_secure": False, "fallback": "none"}
    if target_app is None:
        return no("target-unknown")
    target = _app(target_app, "target_app")
    blocked = {_app(a) for a in _items(never_touch, "never_touch")
               + _items(excluded, "excluded")}
    if target in blocked:
        return no("never-touch-or-excluded")
    if own_window is True:
        return no("own-window-excluded-by-default")
    if private_app is not None:
        private = _app(private_app, "private_app")
        if target != private:
            return no("private-app-mismatch")
        if frontmost_app is None or _app(frontmost_app, "frontmost_app") != private:
            return no("private-app-not-frontmost")
    if secure_known is not True:
        return no("secure-field-state-unknown")
    if secure_field is True and masking_verified is not True:
        return no("secure-field-present-masking-unverified")
    return {"allowed": True,
            "frame": "private-one-app" if private_app else "target-app",
            "reason": "in-scope", "blackout_secure": secure_field is True,
            "fallback": "none"}


# --- 4. Partial-transcript early intake ----------------------------------

_TRAILING = {
    "and", "or", "but", "to", "the", "a", "an", "with", "for", "of",
    "in", "on", "at", "then", "please", "not", "never", "no", "dont",
    "don't", "do", "is", "are", "was", "if", "when", "because", "that",
    "this", "my", "your", "it", "them", "him", "her", "about", "into",
    "from", "by", "y", "pero", "para", "con", "de", "la", "el", "que",
    "no-lo", "et", "mais", "pour", "avec", "le", "les", "ne", "pas",
}
_NEGATION = re.compile(
    r"(?i)\b(do not|don't|dont|never|no env[ií]es|no lo|nunca|"
    r"n'envoie)\b|\bne\b[^.]{0,30}\bpas\b")
# A trailing pronoun is only unfinished when a verb still wants an
# object or a destination; "send it" is complete, "send it to" is not
# (caught above). Keep pronouns out of the hard list.
_TRAILING -= {"it", "them", "him", "her", "this", "that"}


def transcript_intake(text, final=False):
    """Deterministic completeness check for speech still arriving.

    A partial may only be dry-run planned, never acted on and never
    put up for approval, because the word that reverses it may not
    have been spoken yet. A negated request is a no-op to clarify,
    not an instruction to do the thing it names.
    """
    if not isinstance(text, str) or len(text) > 4000:
        raise ValueError("transcript must be bounded text")
    clean = " ".join(text.split())
    reasons = []
    if not clean:
        reasons.append("empty")
    if clean.endswith((",", "...", "…", "-", ":", ";")):
        reasons.append("trailing-punctuation")
    if clean.count('"') % 2 or clean.count("“") != clean.count("”"):
        reasons.append("unbalanced-quote")
    words = re.findall(r"[A-Za-zÀ-ÿ']+", clean.lower())
    if words and words[-1] in _TRAILING:
        reasons.append("unfinished-clause")
    if len(words) < 2 and clean:
        reasons.append("too-short-to-judge")
    complete = not reasons
    negated = bool(_NEGATION.search(clean))
    is_final = final is True
    return {
        "text": clean, "complete": complete, "final": is_final,
        "reasons": reasons, "negated": negated,
        "may_plan_dry_run": complete and not negated,
        "may_act": bool(is_final and complete and not negated),
        "approval_allowed": bool(is_final and complete and not negated),
        "requires_final": not is_final,
        "action": ("none-clarify-negation" if negated and complete
                   else "wait" if not (is_final and complete) else "proceed"),
    }


# --- 5. Streamed command lines -------------------------------------------

DEFAULT_VERBS = ("observe", "click", "double_click", "type", "press",
                 "scroll", "wait", "say", "done")


def _no_duplicate_keys(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate field")
        out[key] = value
    return out


class CommandStream:
    """One JSON command per finished line, or the turn stops.

    An unterminated line never runs (a reply cut short must not click
    half a coordinate), a rejected line stops the turn so a later
    Return cannot submit what was refused, sequence numbers make a
    resend idempotent, and unknown fields are rejected outright.
    The caller's validator applies the real safety gate per line.
    """

    FIELDS = {"seq", "verb", "args"}

    def __init__(self, verbs=DEFAULT_VERBS, validator=None, max_line=4000):
        self.verbs = tuple(verbs)
        self.validator = validator
        self.max_line = max_line
        self._buffer, self._seen, self._last = "", {}, 0
        self.stopped, self.stop_reason = False, None

    def _reject(self, reason):
        self.stopped, self.stop_reason = True, reason
        return {"accepted": [], "stopped": True, "reason": reason}

    def feed(self, chunk):
        if not isinstance(chunk, str):
            raise ValueError("chunk must be text")
        if self.stopped:
            return {"accepted": [], "stopped": True,
                    "reason": self.stop_reason}
        self._buffer += chunk
        if len(self._buffer) > self.max_line and "\n" not in self._buffer:
            return self._reject("line-too-long")
        accepted = []
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            if not line.strip():
                continue
            if len(line) > self.max_line:
                return {**self._reject("line-too-long"), "accepted": accepted}
            result = self._line(line)
            if result.get("stopped"):
                return {**result, "accepted": accepted}
            if result.get("command"):
                accepted.append(result["command"])
        return {"accepted": accepted, "stopped": False,
                "buffered_partial": bool(self._buffer)}

    def _line(self, line):
        try:
            item = json.loads(line, object_pairs_hook=_no_duplicate_keys)
        except (ValueError, TypeError):
            return self._reject("malformed-line")
        if not isinstance(item, dict) or set(item) - self.FIELDS \
                or not {"seq", "verb"} <= set(item):
            return self._reject("unknown-or-missing-fields")
        seq, verb, args = item["seq"], item["verb"], item.get("args", {})
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 1:
            return self._reject("bad-seq")
        if verb not in self.verbs or not isinstance(args, dict):
            return self._reject("unknown-verb-or-args")
        canonical = json.dumps(item, sort_keys=True, ensure_ascii=False)
        if seq in self._seen:
            if self._seen[seq] == canonical:
                return {"stopped": False, "duplicate": True}
            return self._reject("seq-reused-for-different-command")
        if seq <= self._last:
            return self._reject("seq-out-of-order")
        if self.validator is not None:
            verdict = self.validator(dict(item))
            if verdict is not True and not (
                    isinstance(verdict, dict) and verdict.get("ok") is True):
                reason = verdict.get("reason") if isinstance(verdict, dict) \
                    else "rejected-by-gate"
                return self._reject(str(reason)[:120])
        self._seen[seq], self._last = canonical, seq
        return {"stopped": False,
                "command": {"seq": seq, "verb": verb, "args": args}}

    def finish(self, finish_reason="stop"):
        """End of reply. Whatever is unterminated is discarded, and a
        truncated reply is named as such, never quietly completed."""
        partial, self._buffer = self._buffer, ""
        truncated = finish_reason in ("length", "max_tokens", "truncated")
        return {"discarded_partial": bool(partial.strip()),
                "truncated": truncated, "stopped": self.stopped,
                "reason": self.stop_reason,
                "accepted_seqs": sorted(self._seen)}


# --- 6. Typed decider contract -------------------------------------------

ALWAYS_ASK = frozenset({"send", "pay", "delete", "credentials",
                        "release", "spend", "publish", "quit", "close"})
READ_ONLY = frozenset({"read", "observe", "status", "annotate", "wait"})
KNOWN_CLASSES = ALWAYS_ASK | READ_ONLY | {
    "navigate", "edit", "mutating", "launch", "scroll", "type", "press"}
NAMED_KINDS = frozenset({"named", "labelled", "labeled"})


class ConfirmationPolicy:
    """No global off switch. The owner may waive routine confirmations
    for one ordinary class, for a bounded time; the always-ask floor,
    an unnamed target, and a failed decider can never be waived."""

    MAX_WAIVER_S = 3600

    def __init__(self):
        self._waivers = {}

    def disable_all(self, actor=None):
        return {"ok": False, "reason": "global-confirmations-off-refused"}

    def waive(self, action_class, seconds, now, actor=None):
        if actor not in ("owner", "user"):
            return {"ok": False, "reason": "owner-only"}
        if action_class in ALWAYS_ASK or action_class not in KNOWN_CLASSES:
            return {"ok": False, "reason": "class-always-asks"}
        seconds = _num(seconds, "seconds")
        if not 0 < seconds <= self.MAX_WAIVER_S:
            return {"ok": False, "reason": "waiver-must-be-time-boxed"}
        self._waivers[action_class] = _num(now, "now") + seconds
        return {"ok": True, "action_class": action_class,
                "expires_at": self._waivers[action_class]}

    def waived(self, action_class, now):
        return self._waivers.get(action_class, -1) > _num(now, "now")


def decide_action(action_class, target_name=None, target_kind="named",
                  risk_score=None, decider_status="ok", policy=None,
                  now=0, routine_confirm=False, threshold=0.6):
    """Deterministic floor first; a risk model may only add an ask.

    Timeout, failure, or a malformed score asks the user instead of
    falling sideways to a keyword guess that cannot see the screen.
    Icon-only, canvas, custom, or unnamed mutating targets ask,
    because there is no name for any floor to match.
    """
    cls = str(action_class or "").strip().lower()

    def ask(reason):
        return {"decision": "ask", "reason": reason, "action_class": cls,
                "model_can_remove": False}
    if cls not in KNOWN_CLASSES:
        return ask("unknown-action-class")
    if cls in ALWAYS_ASK:
        return ask("always-ask-floor")
    if cls in READ_ONLY:
        return {"decision": "allow", "reason": "read-only",
                "action_class": cls, "model_can_remove": False,
                "decider_consulted": False}
    named = target_kind in NAMED_KINDS and isinstance(target_name, str) \
        and bool(target_name.strip())
    if not named:
        return ask("target-unnamed-or-unlabelled")
    if decider_status != "ok":
        return ask(f"decider-{str(decider_status)[:40]}")
    if risk_score is None:
        return ask("decider-score-missing")
    try:
        score = _num(risk_score, "risk_score")
        limit = _num(threshold, "threshold")
    except ValueError:
        return ask("decider-score-malformed")
    if not 0.0 <= score <= 1.0 or not 0.0 < limit <= 1.0:
        return ask("decider-score-malformed")
    if score >= limit:
        return ask("risk-model-added-confirmation")
    if routine_confirm is True and not (
            policy is not None and policy.waived(cls, now)):
        return ask("routine-confirmation")
    return {"decision": "allow", "reason": "named-ordinary-action",
            "action_class": cls, "model_can_remove": False,
            "decider_consulted": True}


# --- 7. One acting slot, effect ids --------------------------------------

class ActingSlot:
    """One task may act at a time, and every effect has an id.

    A dropped acknowledgement leaves the effect unknown: it is never
    blindly retried, and nothing else acts until a deterministic
    post-check says whether it happened. Stopping bumps the
    generation, so a stale task can never act again.
    """

    def __init__(self):
        self.generation, self.holder = 1, None
        self._effects = {}

    def acquire(self, task_id, generation):
        task_id = _text(task_id, "task_id", 128)
        if generation != self.generation:
            return {"ok": False, "reason": "stale-generation"}
        if self.holder not in (None, task_id):
            return {"ok": False, "reason": "slot-held", "holder": self.holder}
        self.holder = task_id
        return {"ok": True, "holder": task_id, "generation": self.generation}

    def begin_effect(self, task_id, effect_id, generation):
        if generation != self.generation:
            return {"ok": False, "reason": "stale-generation"}
        if self.holder != task_id:
            return {"ok": False, "reason": "not-the-acting-task"}
        effect_id = _text(effect_id, "effect_id", 128)
        if any(e["state"] == "unknown" for e in self._effects.values()):
            return {"ok": False, "reason": "unknown-effect-unresolved"}
        if effect_id in self._effects:
            return {"ok": False, "reason": "effect-already-used",
                    "state": self._effects[effect_id]["state"]}
        self._effects[effect_id] = {"task": task_id, "state": "sent"}
        return {"ok": True, "effect_id": effect_id, "state": "sent"}

    def acknowledge(self, effect_id, ok=True):
        effect = self._effects.get(effect_id)
        if effect is None or effect["state"] != "sent":
            return {"ok": False, "reason": "no-sent-effect"}
        effect["state"] = "done" if ok is True else "failed"
        return {"ok": True, "state": effect["state"]}

    def dropped_ack(self, effect_id):
        effect = self._effects.get(effect_id)
        if effect is None or effect["state"] != "sent":
            return {"ok": False, "reason": "no-sent-effect"}
        effect["state"] = "unknown"
        return {"ok": True, "state": "unknown", "retry": False,
                "next": "check the effect itself before anything acts"}

    def resolve_unknown(self, effect_id, happened):
        """Only a deterministic post-check result, True or False."""
        effect = self._effects.get(effect_id)
        if effect is None or effect["state"] != "unknown":
            return {"ok": False, "reason": "not-unknown"}
        if happened not in (True, False):
            return {"ok": False, "reason": "post-check-must-decide"}
        effect["state"] = "done" if happened else "failed"
        return {"ok": True, "state": effect["state"]}

    def release(self, task_id):
        if self.holder != task_id:
            return {"ok": False, "reason": "not-the-acting-task"}
        self.holder = None
        return {"ok": True}

    def stop(self):
        self.generation += 1
        self.holder = None
        for effect in self._effects.values():
            if effect["state"] == "sent":
                effect["state"] = "unknown"
        return {"ok": True, "generation": self.generation,
                "unknown_effects": [k for k, e in self._effects.items()
                                    if e["state"] == "unknown"]}


# --- 8. Locality inheritance and trust-tiered config --------------------

PROTECTED_KEYS = frozenset({
    "planner", "decider", "stt", "provider", "providers", "egress",
    "base_url", "endpoint", "confirmations", "never_touch", "excluded",
    "capture", "keys", "api_key", "token", "drive_allowed"})


def trust_tiered_config(user_config=None, project_config=None):
    """A project or repo folder may suggest harmless settings; it can
    never redirect egress, drop an exclusion, or weaken a gate."""
    user, project = dict(user_config or {}), dict(project_config or {})
    refused = sorted(k for k in project if str(k).lower() in PROTECTED_KEYS)
    merged = {k: v for k, v in project.items()
              if str(k).lower() not in PROTECTED_KEYS}
    merged.update(user)
    return {"config": merged, "refused_project_keys": refused}


def _route(value, name):
    if not isinstance(value, dict) or set(value) - {"name", "locality"}:
        raise ValueError(f"{name} must name a provider and its locality")
    locality = str(value.get("locality", "")).lower()
    if locality not in ("local", "cloud"):
        raise ValueError(f"{name} locality must be local or cloud")
    return {"name": _text(value.get("name"), f"{name} name", 80),
            "locality": locality}


def egress_plan(planner, decider, stt, consented_recipients=(),
                inherited_key_names=()):
    """One recipient set, named, consented one by one.

    A local planner forces a local decider and local speech: an
    inherited cloud key sitting in the environment can never turn a
    local session into screenshots leaving for a safety check.
    """
    planner, decider, stt = (_route(planner, "planner"),
                             _route(decider, "decider"), _route(stt, "stt"))
    forced, stripped = [], []
    if planner["locality"] == "local":
        for label, route in (("decider", decider), ("stt", stt)):
            if route["locality"] != "local":
                forced.append(label)
                route.update(name="local", locality="local")
        stripped = sorted(str(k)[:80] for k in _items(inherited_key_names, "keys"))
    routes = {"planner": planner, "decider": decider, "stt": stt}
    recipients = sorted({r["name"] for r in routes.values()
                         if r["locality"] == "cloud"})
    consented = {str(r) for r in _items(consented_recipients, "consent")}
    missing = [r for r in recipients if r not in consented]
    return {"ok": not missing, "routes": routes, "recipients": recipients,
            "missing_consent": missing, "forced_local": forced,
            "inherited_keys_stripped": stripped,
            "reason": "consent-needed" if missing else "in-scope",
            "what_leaves": "nothing" if not recipients else
                           "only to the named recipients, per task"}


# --- 9. Companion honesty -------------------------------------------------

def listening_state(intent=False, last_audio_at=None, now=0, max_age_s=0.5):
    """Listening is driven by arriving audio, not by intent, so a dead
    microphone can never wear a listening face."""
    if intent is not True:
        return {"state": "idle", "listening": False}
    if last_audio_at is None:
        return {"state": "no-audio", "listening": False,
                "plain": "The microphone is open but no sound is arriving."}
    age = _num(now, "now") - _num(last_audio_at, "last_audio_at")
    if age < 0 or age > _num(max_age_s, "max_age_s"):
        return {"state": "no-audio", "listening": False,
                "plain": "Sound stopped arriving; not listening."}
    return {"state": "listening", "listening": True}


class ErrorNotice:
    """A plain error that stays until the user dismisses it. No timer
    tidies a failure away before it has been read."""

    def __init__(self):
        self._error = None

    def raise_error(self, plain, next_step):
        plain = _text(plain, "plain", 300)
        next_step = _text(next_step, "next_step", 300)
        if _SECRET.search(plain + " " + next_step):
            plain, next_step = "Something failed.", "Copy a report."
        self._error = {"plain": plain, "next_step": next_step,
                       "expires": False}
        return dict(self._error)

    def current(self, now=None):
        return dict(self._error) if self._error else None

    def dismiss(self, actor=None):
        if actor not in ("owner", "user"):
            return {"ok": False, "reason": "owner-only"}
        self._error = None
        return {"ok": True}


PERMISSION_REASONS = (
    {"name": "screen", "why": "to see only the app in scope, on demand",
     "optional": False, "without": "typed commands and named controls only"},
    {"name": "accessibility", "why": "to name controls instead of guessing pixels",
     "optional": False, "without": "read-only guidance"},
    {"name": "microphone", "why": "open only while you hold the talk key",
     "optional": True, "without": "typing works fully"},
    {"name": "input", "why": "to notice your touch and stop at once",
     "optional": True, "without": "dry-run and guide only"},
)


def copy_report(checks=(), version="unknown", platform="unknown"):
    """Diagnostics by allowlist: check names and verdicts only. No
    screen, no transcript, no key, no free text from a caller."""
    rows = []
    for check in _items(checks, "checks")[:64]:
        if not isinstance(check, dict):
            continue
        name = str(check.get("name", ""))[:60]
        if not re.match(r"^[A-Za-z0-9 ._-]+$", name) or _SECRET.search(name):
            name = "check"
        rows.append({"name": name, "ok": check.get("ok") is True})
    def safe(value):
        value = str(value)[:60]
        return value if re.match(r"^[A-Za-z0-9 ._-]+$", value) \
            and not _SECRET.search(value) else "unknown"
    return {"version": safe(version), "platform": safe(platform),
            "checks": rows,
            "contains": "names and verdicts only; no screen, text, or keys"}
