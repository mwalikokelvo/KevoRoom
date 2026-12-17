"""Taught-procedure replay core (FreeComputerUse harvest).

Original implementation of mechanisms studied in FREECOMPUTERUSE.md
(no code copied, nothing installed). A procedure is a recorded list
of semantic steps -- element names, never coordinates, screenshots,
or typed values -- replayed deterministically through the desk.py
safety gate (#77/#79): zero model calls when the page still matches,
a model call only to propose a repair for the one step that changed,
and owner approval before submit/send/pay-class steps on every run.
A recorded demonstration is never a standing approval.

KevoRoom plans, checks, and records. Live acting is injected by the
caller (AnF side) as an executor plus a page probe; the repair model
is injected too, so tests use a mock and this module never touches a
network, a browser, or a credential.
"""
import copy, hashlib, hmac, json, re, time, unicodedata
from urllib.parse import urlsplit, urlunsplit

from .desk import (_KEYISH, _SECRET_RE, _VAR_RE, classify_step,
                   sign_workflow)

MAX_STEPS = 100
MAX_REPAIRS_PER_RUN = 2
# Click labels that are consequential even without a desk approval
# verb. Heuristics cannot catch a button called "Continue" that
# submits; the per-step sensitive flag (set at teach time) is the
# backstop, and it can only add caution, never remove it.
_EXTRA_SENSITIVE = re.compile(
    r"\b(confirm|agree|accept|authori[sz]e|approve|allow access|"
    r"place (the )?order|complete (the )?(purchase|order|payment)|"
    r"save and \w+|apply changes|sign (and|&)|i agree|"
    r"enviar|pagar|confirmar|publicar|eliminar|comprar|soumettre|"
    r"envoyer|payer|confirmer|publier|supprimer|submission|"
    r"checkout|buy now|order now)\b", re.I)
_SECRET_FIELD = re.compile(
    r"password|passwd|passcode|\bpin\b|\botp\b|one[- ]time|"
    r"verification code|security code|card|cvv|cvc|iban|\bssn\b|"
    r"secret|token|api[_ -]?key|credential", re.I)
_CARD_RE = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_SECRET_AUTOCOMPLETE = {"current-password", "new-password",
                        "one-time-code", "cc-number", "cc-csc",
                        "cc-exp", "cc-exp-month", "cc-exp-year"}
_FIELDS = {
    "click": {"kind", "name", "role", "alternatives", "sensitive"},
    "type": {"kind", "field", "value", "alternatives", "sensitive"},
    "open": {"kind", "url"},
    "wait": {"kind", "seconds"},
    "expect": {"kind", "text", "alternatives", "timeout_s"},
    "pause": {"kind", "reason"},
}
_TOP = {"name", "version", "steps", "variables", "require_text",
        "first_run_tokens", "first_run_calls"}


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def _text(value, what, limit=200):
    if not isinstance(value, str) or not value.strip() \
            or len(value) > limit:
        raise ValueError(f"{what} must be short text")
    if _SECRET_RE.search(value):
        raise ValueError(f"{what}: secret-like text refused")
    return value.strip()


def _alternatives(step, i):
    alts = step.get("alternatives") or []
    if not isinstance(alts, list) or len(alts) > 8:
        raise ValueError(f"step {i}: alternatives must be a list of <=8")
    return [_text(a, f"step {i} alternative") for a in alts]


def _check_url(url, i):
    url = _text(url, f"step {i} url", 500)
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc \
            or parts.username or parts.password:
        raise ValueError(f"step {i}: url must be http(s), no credentials")
    return url


def _substitute(value, variables):
    if isinstance(value, list):
        return [_substitute(v, variables) for v in value]
    if not isinstance(value, str):
        return value
    def repl(match):
        if match.group(1) not in variables:
            raise ValueError(f"missing variable: {match.group(1)}")
        return str(variables[match.group(1)])
    return _VAR_RE.sub(repl, value)


def _validate_variables(variables):
    variables = variables or {}
    if not isinstance(variables, dict) or len(variables) > 50:
        raise ValueError("variables must be an object of <=50")
    for name, value in variables.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(name)):
            raise ValueError(f"bad variable name: {name}")
        if _KEYISH.search(str(name)):
            raise ValueError(f"variable {name} is secret-like; refused")
        if isinstance(value, (dict, list)) or len(str(value)) > 2000 \
                or _SECRET_RE.search(str(value)) \
                or _CARD_RE.search(str(value)):
            raise ValueError(f"variable {name} looks like a secret")
    return variables


def validate_procedure(procedure, variables=None):
    """Strict shape check; returns substituted steps.

    Classification-relevant checks run AFTER substitution, so a
    variable cannot smuggle a "Submit" label or a password field
    past the gate. Typed values are variables only: a procedure
    never stores what was typed.
    """
    if not isinstance(procedure, dict) or set(procedure) - _TOP:
        raise ValueError("procedure must be an object with known fields")
    _text(procedure.get("name"), "procedure name", 80)
    version = procedure.get("version", 1)
    if not isinstance(version, int) or isinstance(version, bool) \
            or not 1 <= version <= 10000:
        raise ValueError("version must be a positive integer")
    for key in ("first_run_tokens", "first_run_calls"):
        got = procedure.get(key)
        if got is not None and (not isinstance(got, int)
                                or isinstance(got, bool)
                                or not 0 < got <= 10_000_000):
            raise ValueError(f"{key} must be a positive integer")
    if procedure.get("require_text") is not None:
        _text(procedure["require_text"], "require_text")
    steps = procedure.get("steps")
    if not isinstance(steps, list) or not steps \
            or len(steps) > MAX_STEPS:
        raise ValueError(f"procedure needs 1-{MAX_STEPS} steps")
    variables = _validate_variables(variables)
    out = []
    for i, raw in enumerate(steps):
        if not isinstance(raw, dict) or raw.get("kind") not in _FIELDS:
            raise ValueError(f"step {i}: unknown kind")
        if set(raw) - _FIELDS[raw["kind"]]:
            raise ValueError(f"step {i}: unknown fields")
        if "sensitive" in raw and not isinstance(raw["sensitive"], bool):
            raise ValueError(f"step {i}: sensitive must be true/false")
        if raw["kind"] == "type":
            value = raw.get("value")
            if not isinstance(value, str) or not re.fullmatch(
                    r"\{\{\s*[A-Za-z_][A-Za-z0-9_]*\s*\}\}", value):
                raise ValueError(
                    f"step {i}: typed value must be one {{{{variable}}}}; "
                    "procedures never store typed text")
        step = {k: _substitute(v, variables) for k, v in raw.items()}
        kind = step["kind"]
        if kind == "click":
            step["name"] = _text(step.get("name"), f"step {i} name")
            if step.get("role") is not None:
                step["role"] = _text(step["role"], f"step {i} role", 30)
            step["alternatives"] = _alternatives(step, i)
        elif kind == "type":
            step["field"] = _text(step.get("field"), f"step {i} field")
            step["alternatives"] = _alternatives(step, i)
            if _SECRET_FIELD.search(step["field"]) or any(
                    _SECRET_FIELD.search(a) for a in step["alternatives"]):
                raise ValueError(
                    f"step {i}: secret fields are never replayed; "
                    "use a pause so the user types it")
        elif kind == "open":
            step["url"] = _check_url(step.get("url"), i)
        elif kind == "wait":
            secs = step.get("seconds")
            if not isinstance(secs, (int, float)) \
                    or isinstance(secs, bool) or not 0 <= secs <= 300:
                raise ValueError(f"step {i}: wait seconds out of range")
            step["seconds"] = float(secs)
        elif kind == "expect":
            step["text"] = _text(step.get("text"), f"step {i} text")
            step["alternatives"] = _alternatives(step, i)
            timeout = step.get("timeout_s", 10)
            if not isinstance(timeout, (int, float)) \
                    or isinstance(timeout, bool) \
                    or not 0 <= timeout <= 120:
                raise ValueError(f"step {i}: timeout out of range")
            step["timeout_s"] = float(timeout)
        elif kind == "pause":
            step["reason"] = _text(step.get("reason") or "user step",
                                   f"step {i} reason", 80)
        out.append(step)
    return out


def _for_classification(text):
    # Zero-width and format characters must not hide "Submit".
    text = unicodedata.normalize("NFKC", str(text))
    return "".join(c for c in text
                   if unicodedata.category(c) != "Cf")


def step_sensitive(step):
    """Approval class for a substituted step, or None.

    The typed VALUE never classifies (notes saying "pay invoice"
    must not park); the element label and the teach-time flag do.
    sensitive=False cannot downgrade a label that classifies.
    """
    if step["kind"] == "type":
        # Typing is not sending: an "Email" or "Message" field must
        # not park. Only the teach-time flag gates a type step; the
        # click that submits it is gated below.
        return "approval" if step.get("sensitive") is True else None
    if step["kind"] != "click":
        return None
    label = step.get("name") or step.get("field") or ""
    labels = [label] + list(step.get("alternatives") or [])
    for text in labels:
        text = _for_classification(text)
        hit = classify_step(text)
        if hit:
            return hit
        if step["kind"] == "click" and _EXTRA_SENSITIVE.search(text):
            return "approval"
    return "approval" if step.get("sensitive") is True else None


def is_secret_field(field="", field_type=None, autocomplete=None,
                    value=""):
    """The one secure-field classifier other cores reuse (privacy
    defense imports this rather than adding another pattern).

    True for password controls, secret autocomplete tokens,
    secret-shaped labels, or a secret/card-like value. Callers that
    must not touch values simply omit ``value``; label/type alone
    still classify. A False here means "no signal", not proof a
    field is harmless -- callers with no signal at all fail closed.
    """
    field, value = str(field or ""), str(value or "")
    return (str(field_type or "").lower() == "password"
            or str(autocomplete or "").lower() in _SECRET_AUTOCOMPLETE
            or bool(_SECRET_FIELD.search(_for_classification(field)))
            or bool(value and (_SECRET_RE.search(value)
                               or _CARD_RE.search(value))))


# -- teach-mode recording contract -------------------------------------------
def _slug(text, taken):
    base = re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")
    if not base or base[0].isdigit():
        base = "value_" + base
    base = base[:40]
    if _KEYISH.search(base):
        base = "value"
    name, n = base, 2
    while name in taken:
        name, n = f"{base}_{n}", n + 1
    return name


def record_procedure(name, events, params=None, require_text=None,
                     expect_text=None):
    """Turn teach-mode events into a procedure that stores no secrets.

    Contract, stricter than the studied app: password / one-time-code
    / card fields are excluded entirely (replaced by a pause so the
    user types them at replay; not even the field name is kept),
    typed values are never stored (each becomes a variable),
    coordinates and screenshots are dropped, and opened URLs lose
    their query and fragment (where tokens live). params maps a
    variable name to the literal typed during teaching, used only
    to recognise that field; the literal itself is discarded.
    """
    _text(name, "procedure name", 80)
    if not isinstance(events, list) or not events or len(events) > 200:
        raise ValueError("events must be a list of 1-200")
    params = params or {}
    for var in params:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(var)) \
                or _KEYISH.search(str(var)):
            raise ValueError(f"bad or secret-like param name: {var}")
    by_literal = {str(v): k for k, v in params.items()}
    steps, variables, field_vars, excluded = [], [], {}, 0
    for event in events:
        if not isinstance(event, dict):
            raise ValueError("each event must be an object")
        kind = event.get("type")
        if kind in ("navigate", "open"):
            raw_url = event.get("url")
            if not isinstance(raw_url, str) or len(raw_url) > 500:
                raise ValueError("url must be short text")
            # Parse before the secret scan: query/fragment (where
            # tokens live) are dropped below, never stored or echoed.
            parts = urlsplit(raw_url.strip())
            if parts.scheme not in ("http", "https") or not parts.netloc \
                    or parts.username or parts.password:
                raise ValueError("url must be http(s), no credentials")
            steps.append({"kind": "open", "url": urlunsplit(
                (parts.scheme, parts.netloc, parts.path, "", ""))})
        elif kind == "click":
            step = {"kind": "click",
                    "name": _text(event.get("name"), "click name")}
            if event.get("role"):
                step["role"] = _text(event["role"], "role", 30)
            if event.get("sensitive") is True:
                step["sensitive"] = True
            steps.append(step)
        elif kind in ("type", "input", "select"):
            field = str(event.get("field") or event.get("name") or "")
            value = str(event.get("value") or "")
            if is_secret_field(field, event.get("field_type"),
                               event.get("autocomplete"), value):
                excluded += 1
                if not steps or steps[-1]["kind"] != "pause":
                    steps.append({"kind": "pause",
                                  "reason": "secret field: user types it"})
                continue
            field = _text(field, "field")
            var = (by_literal.get(value) if value else None) \
                or field_vars.get(field)
            if var is None:
                var = _slug(field, set(variables) | set(params))
            field_vars[field] = var
            if var not in variables:
                variables.append(var)
            step = {"kind": "type", "field": field,
                    "value": "{{" + var + "}}"}
            if event.get("sensitive") is True:
                step["sensitive"] = True
            steps.append(step)
        elif kind == "wait":
            steps.append({"kind": "wait",
                          "seconds": event.get("seconds", 0)})
        elif kind == "expect":
            steps.append({"kind": "expect",
                          "text": _text(event.get("text"), "expect text")})
        else:
            raise ValueError(f"unknown teach event: {kind}")
    if expect_text:
        steps.append({"kind": "expect",
                      "text": _text(expect_text, "expect text")})
    procedure = {"name": name.strip(), "version": 1, "steps": steps,
                 "variables": variables}
    if require_text:
        procedure["require_text"] = _text(require_text, "require_text")
    validate_procedure(procedure, {v: "1" for v in variables})
    return {"procedure": procedure,
            "excluded_secret_fields": excluded,
            "stored_typed_values": 0,
            "note": "Replay asks for variable values each run; secret "
                    "fields pause for the user; submit/send/pay steps "
                    "still need approval on every run."}


def export_procedure(procedure):
    """Shareable copy: steps, variable names, checks -- never values,
    history, or keys (there are none to leak by construction)."""
    names = set()
    for step in procedure.get("steps") or []:
        for value in (step or {}).values():
            for text in value if isinstance(value, list) else [value]:
                if isinstance(text, str):
                    names.update(_VAR_RE.findall(text))
    validate_procedure(procedure, {n: "1" for n in names})
    return {"name": procedure["name"],
            "version": procedure.get("version", 1),
            "steps": copy.deepcopy(procedure["steps"]),
            "variables": sorted(names),
            **({"require_text": procedure["require_text"]}
               if procedure.get("require_text") else {}),
            "signed": False,
            "note": "Import is dry-run only until the owner signs it."}


# -- token savings meter ------------------------------------------------------
class SavingsMeter:
    """Cumulative calls/tokens. Savings are claimed only against a
    recorded first run -- never an invented estimate."""
    def __init__(self):
        self.runs = self.model_calls = self.tokens_spent = 0
        self.tokens_saved = self.measured_runs = 0

    def record(self, result):
        meter = (result or {}).get("meter") or {}
        self.runs += 1
        self.model_calls += int(meter.get("model_calls") or 0)
        self.tokens_spent += int(meter.get("tokens_spent") or 0)
        if meter.get("tokens_saved") is not None:
            self.tokens_saved += int(meter["tokens_saved"])
            self.measured_runs += 1
        return self.snapshot()

    def snapshot(self):
        return {"runs": self.runs, "model_calls": self.model_calls,
                "tokens_spent": self.tokens_spent,
                "tokens_saved": self.tokens_saved
                if self.measured_runs else None,
                "measured_runs": self.measured_runs,
                "note": "Saved = recorded first-run tokens minus replay "
                        "tokens, only where a first run was recorded."}


# -- replay -------------------------------------------------------------------
class ProcedureReplay:
    """Deterministic replay; the model is asked only about change.

    probe() -> {"text": str, "controls": [{"name"/"label", "role",
    "disabled", "password"}]} or None. executor(step) -> truthy/False.
    repairer(context) -> {"name": label, "tokens": int} | label | None;
    context carries the changed step's label and visible control
    names only -- no typed or variable values, no page text.

    Dry-run is the default. Live acting needs an executor, a probe,
    and the procedure+variables signed by the owner (desk.py
    sign_workflow), exactly like workflow replay. Repairs stop the
    run as a proposal: nothing the model suggests is acted on, or
    saved, until the owner accepts it, and the approval gate runs
    again on the repaired step.
    """
    def __init__(self, executor=None, probe=None, repairer=None,
                 now=time.monotonic, sleep=time.sleep):
        self.executor, self.probe, self.repairer = executor, probe, repairer
        self._now, self._sleep = now, sleep
        self._pending = None

    def run(self, procedure, variables=None, acts=False, secret=None,
            signature=None):
        steps = validate_procedure(procedure, variables)
        if acts is not True and acts is not False:
            raise ValueError("acts must be True or False")
        if acts:
            if self.executor is None or self.probe is None:
                raise ValueError("live replay needs an executor and a probe")
            if not isinstance(signature, str) or not secret or \
                    not hmac.compare_digest(
                        signature,
                        sign_workflow(procedure, secret, variables)):
                raise ValueError(
                    "live replay needs procedure+variables signed by owner")
        self._pending = None
        run = {"procedure": copy.deepcopy(procedure),
                "variables": dict(variables or {}), "steps": steps,
                "acts": acts, "model_calls": 0, "tokens_spent": 0,
                "repairs": 0, "results": [], "repaired": False}
        if procedure.get("require_text") and self.probe is not None:
            page = self._page()
            if page is None or procedure["require_text"].lower() \
                    not in page["text"].lower():
                return self._finish(run, "page-changed")
        return self._execute(run, 0)

    # owner decisions on a parked run
    def approve_pending(self, approve=None):
        run, pending = self._take("approval")
        if approve is not True:
            return self._finish(run, "rejected")
        return self._execute(run, pending["index"],
                             approved=(pending["index"],
                                       pending["step_hash"]))

    def accept_repair(self, approve=None):
        """Save the proposed label as an alternative (the old label is
        kept), bump the version, and resume at that step. The next
        live run needs a fresh owner signature for the new version."""
        run, pending = self._take("repair")
        if approve is not True:
            return self._finish(run, "repair-rejected")
        i, label = pending["index"], pending["proposal"]
        for step in (run["procedure"]["steps"][i], run["steps"][i]):
            alts = step.setdefault("alternatives", [])
            if label not in alts:
                if len(alts) >= 8:
                    alts.pop(0)  # keep the procedure valid
                alts.append(label)
        run["procedure"]["version"] = \
            run["procedure"].get("version", 1) + 1
        run["repaired"] = True
        return self._execute(run, i)

    def resume_after_pause(self):
        run, pending = self._take("pause")
        return self._execute(run, pending["index"] + 1)

    def _take(self, kind):
        if not self._pending or self._pending["kind"] != kind:
            raise ValueError(f"nothing parked for {kind}")
        pending, self._pending = self._pending, None
        return pending["run"], pending

    def _page(self):
        if self.probe is None:
            return None
        got = self.probe()
        if not isinstance(got, dict) or ("text" not in got
                                         and "controls" not in got):
            return None  # no observation is not an empty page
        return {"text": str(got.get("text") or ""),
                "controls": [c for c in (got.get("controls") or [])
                             if isinstance(c, dict)]}

    @staticmethod
    def _label(control):
        return str(control.get("name") or control.get("label") or "")

    def _match(self, step, page):
        """(status, matched_label). Exact unique semantic match only;
        password controls are never candidates."""
        wanted = [step.get("name") or step.get("field")] \
            + list(step.get("alternatives") or [])
        for label in wanted:
            hits = [c for c in page["controls"]
                    if self._label(c).strip().lower() == label.lower()
                    and not c.get("password")
                    and str(c.get("type") or "").lower() != "password"
                    and (not step.get("role") or str(
                        c.get("role") or "").lower()
                        == step["role"].lower())]
            if len(hits) > 1:
                return "ambiguous", None
            if hits:
                return ("disabled", None) if hits[0].get("disabled") \
                    else ("ok", self._label(hits[0]))
        return "missing", None

    def _repair(self, run, i, step, page):
        """One model call, for this changed step only. Returns a
        validated proposal label or None; the proposal must name
        exactly one visible, enabled, non-password control."""
        run["model_calls"] += 1
        run["repairs"] += 1
        template = run["procedure"]["steps"][i]
        context = {
            "step_kind": step["kind"],
            # Template label: {{variables}} unfilled, so no run value
            # leaves in the repair request.
            "recorded_label": template.get("name") or template.get("field"),
            "known_alternatives": list(template.get("alternatives") or []),
            "visible_controls": [
                self._label(c) for c in page["controls"]
                if not c.get("password")
                and str(c.get("type") or "").lower() != "password"
                and self._label(c)
                and not _SECRET_RE.search(self._label(c))][:50],
        }
        try:
            got = self.repairer(context)
        except Exception:
            return None
        if isinstance(got, dict):
            tokens = got.get("tokens")
            if isinstance(tokens, int) and not isinstance(tokens, bool):
                run["tokens_spent"] += max(0, min(tokens, 100_000))
            got = got.get("name")
        if not isinstance(got, str) or not got.strip() \
                or len(got) > 200 or _SECRET_RE.search(got):
            return None
        probe_step = dict(step, alternatives=[],
                          **({"name": got.strip()} if step["kind"] == "click"
                             else {"field": got.strip()}))
        if step["kind"] == "type" and _SECRET_FIELD.search(got):
            return None
        status, matched = self._match(probe_step, page)
        return matched if status == "ok" else None

    def _execute(self, run, start, approved=None):
        steps = run["steps"]
        for i in range(start, len(steps)):
            step = steps[i]
            entry = {"index": i, "kind": step["kind"],
                     "label": step.get("name") or step.get("field")
                     or step.get("text") or step.get("url")
                     or step.get("reason") or ""}
            if step["kind"] == "pause":
                entry["status"] = "paused-for-user"
                run["results"].append(entry)
                self._pending = {"kind": "pause", "index": i, "run": run}
                return self._finish(run, "paused-for-user")
            if step["kind"] == "wait":
                if run["acts"]:
                    self._sleep(step["seconds"])
                entry.update(status="waited" if run["acts"] else "would-wait",
                             seconds=step["seconds"])
                run["results"].append(entry)
                continue
            if step["kind"] == "expect":
                wanted = [step["text"]] + list(step["alternatives"])
                deadline = self._now() + step["timeout_s"]
                while True:
                    page = self._page()
                    met = page is not None and any(
                        w.lower() in page["text"].lower() for w in wanted)
                    if met or not run["acts"] or self._now() >= deadline:
                        break
                    self._sleep(min(0.25, max(0.0, deadline - self._now())))
                entry["status"] = "met" if met else "unmet"
                run["results"].append(entry)
                if not met:
                    return self._finish(run, "expect-unmet")
                continue
            matched = None
            if step["kind"] in ("click", "type") and self.probe is not None:
                page = self._page()
                if page is None:
                    entry["status"] = "no-observation"
                    run["results"].append(entry)
                    return self._finish(run, "no-observation")
                status, matched = self._match(step, page)
                if status != "ok":
                    entry.update(status="drift", drift=status)
                    run["results"].append(entry)
                    if status != "missing" or self.repairer is None:
                        return self._finish(run, "drift")
                    if run["repairs"] >= MAX_REPAIRS_PER_RUN:
                        # Most of the page changed: stop for the user
                        # instead of re-planning the rest unasked.
                        return self._finish(run, "too-much-drift")
                    proposal = self._repair(run, i, step, page)
                    if proposal is None:
                        return self._finish(run, "repair-failed")
                    self._pending = {"kind": "repair", "index": i,
                                     "run": run, "proposal": proposal}
                    return self._finish(run, "repair-proposed")
                entry["matched"] = matched
            approval = step_sensitive(step)
            step_hash = hashlib.sha256(_canonical(step)).hexdigest()
            if approval and approved != (i, step_hash):
                entry.update(status="needs-approval", approval=approval)
                run["results"].append(entry)
                self._pending = {"kind": "approval", "index": i,
                                 "run": run, "step_hash": step_hash}
                return self._finish(run, "needs-approval")
            if not run["acts"]:
                entry["status"] = "planned"
            else:
                act = {"kind": step["kind"]}
                if step["kind"] == "click":
                    act["name"] = matched or step["name"]
                    if step.get("role"):
                        act["role"] = step["role"]
                elif step["kind"] == "type":
                    act.update(field=matched or step["field"],
                               value=step["value"])
                else:
                    act["url"] = step["url"]
                try:
                    ok = self.executor(act)
                except Exception as exc:  # class only: messages can leak
                    entry.update(status="failed",
                                 error=type(exc).__name__)
                    run["results"].append(entry)
                    return self._finish(run, "step-failed")
                entry["status"] = "done" if ok is not False else "failed"
                if ok is False:
                    run["results"].append(entry)
                    return self._finish(run, "step-failed")
            run["results"].append(entry)
        return self._finish(run, "done")

    def _finish(self, run, state):
        baseline = run["procedure"].get("first_run_tokens")
        out = {"state": state, "acts": run["acts"],
               "steps": run["results"],
               "version": run["procedure"].get("version", 1),
               "meter": {
                   "model_calls": run["model_calls"],
                   "tokens_spent": run["tokens_spent"],
                   "baseline_tokens": baseline,
                   "baseline_source": "recorded first run"
                   if baseline else "none recorded",
                   # A failed or parked run saved nothing yet.
                   "tokens_saved": max(0, baseline - run["tokens_spent"])
                   if baseline and state == "done" else None,
                   "first_run_calls": run["procedure"].get(
                       "first_run_calls")},
               "pending": None}
        if self._pending:
            out["pending"] = {"kind": self._pending["kind"],
                              "index": self._pending["index"],
                              **({"proposal": self._pending["proposal"]}
                                 if self._pending["kind"] == "repair"
                                 else {})}
        if run["repaired"]:
            out["updated_procedure"] = run["procedure"]
        return out
