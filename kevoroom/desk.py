"""Desk remainder core: local workflow replay and honesty surfaces.

Original implementation of mechanisms harvested in OPENSKY.md (no code
copied, nothing installed). Everything here is local and deterministic:
no network, no model call, no account. Live acting is injected by the
caller (AnF side); KevoRoom only plans, checks, and records.
"""
import hashlib, hmac, json, math, re, time

try:
    from .pill import classify_action
except Exception:  # standalone use / tests without the pill module
    _WORDS = ("send", "email", "pay", "delete", "release", "spend",
              "wipe", "erase", "publish", "transfer", "buy", "order")
    def classify_action(title):
        words = set(re.findall(r"[a-z]+", str(title).lower()))
        return "approval" if words & set(_WORDS) else None

_SECRET_RE = re.compile(
    r"(sk[-_][A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{12,}|github_pat_\S+|"
    r"xox[baprs]-\S+|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}|"
    r"Bearer\s+\S{12,}|\b(?:pin|otp|one[- ]time code)\b[^0-9]{0,12}\d|"
    r"(?:password|passwd|api[_-]?key|secret|token)\s*[:=]\s*\S+|"
    r"(?:password|passwd|pwd|pin|otp|passcode)\s+(?=\S*\d)\S+)",
    re.I)
_APPROVAL_WORDS = re.compile(
    r"\b(send|sending|sent|text|reply|forward|e-?mail|messag|post|pay|"
    r"paid|buy|bought|order|purchase|checkout|transfer|wire|donate|"
    r"subscribe|book|delete|remove|erase|wipe|trash|purge|release|"
    r"publish|merge|deploy|ship|launch|push|spend|spent|submit|share|"
    r"grant|invite|finali[sz]e)\w*\b", re.I)
# Sharing/access is an approval in every language the user speaks to
# the apps in. Phrases, not bare "access", so "show who has access"
# stays a read. Dec 17 audit: EN had share/grant/invite, ES/FR had
# nothing, and "anyone with the link" sailed through in all three.
_SHARING_WORDS = re.compile(
    r"\b(give|grant|allow|revoke|remove|change|add)\b[^.;,]{0,30}"
    r"\b(access|permission|editor|viewer|owner)s?\b"
    r"|\banyone with the link\b|\bmake (it |this )?public\b"
    r"|\b(compart|conced|invit|permit|autoriz|revoc)\w*\b"
    r"|\b(dar|quitar|cambiar)\b[^.;,]{0,30}\b(acceso|permisos?)\b"
    r"|\bcualquiera con el enlace\b|\bhacer(lo)? p[úu]blico\b"
    r"|\b(partag|accord|invit|autoris|révoqu|revoqu)\w*\b"
    r"|\b(donner|retirer|modifier|changer)\b[^.;,]{0,30}"
    r"\b(accès|acces|autorisations?)\b"
    r"|\btoute personne (ayant|avec) le lien\b|\brendre public\b", re.I)

def classify_step(title):
    """Approval if any clause carries an approval verb. The read-first
    exemption covers only a pure read-noun phrase ("check my payment",
    "read the email") with no second imperative hiding behind it."""
    text = str(title)
    if re.fullmatch(
            r"\s*(read|check|show|list|open|view)\s+(the\s+|my\s+)?"
            r"(e-?mail|mail|inbox|payment|invoice|draft|cart|files?|"
            r"account|balance|notes?|release notes)\s*",
            text, re.I):
        return None
    for clause in re.split(r"[;,.]|\band\b|\bthen\b", text, flags=re.I):
        classified = classify_action(clause)
        if classified not in (None, "read"):
            return classified
        if _APPROVAL_WORDS.search(clause) or _SHARING_WORDS.search(clause):
            return "approval"
    return None

_VAR_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
MAX_STEPS = 100

# -- what leaves this computer, per provider ------------------------------
# tier: local / A (private-ok) / B (public-only). Values are plain words
# for the UI table; "screen"/"mic" mean a live stream, not one prompt.
WHAT_LEAVES = [
    {"provider": "local", "label": "Local model (on this machine)",
     "tier": "local", "screen": "stays", "mic": "stays", "text": "stays",
     "files": "stays", "training": "none",
     "note": "Works offline; no account, no key."},
    {"provider": "groq", "label": "Groq", "tier": "A",
     "screen": "only what you attach", "mic": "only what you attach",
     "text": "prompt leaves", "files": "only what you attach",
     "training": "no training on API prompts",
     "note": "Private-ok tier; your own key."},
    {"provider": "cerebras", "label": "Cerebras", "tier": "A",
     "screen": "only what you attach", "mic": "only what you attach",
     "text": "prompt leaves", "files": "only what you attach",
     "training": "no training on API prompts",
     "note": "Private-ok tier; your own key."},
    {"provider": "openrouter", "label": "OpenRouter (training denied)",
     "tier": "A", "screen": "only what you attach",
     "mic": "only what you attach", "text": "prompt leaves",
     "files": "only what you attach",
     "training": "denied in code (data_collection: deny)",
     "note": "Private-ok only with training denied."},
    {"provider": "gemini", "label": "Gemini free", "tier": "B",
     "screen": "only what you attach", "mic": "only what you attach",
     "text": "prompt leaves", "files": "only what you attach",
     "training": "may train / human review",
     "note": "Public text only; private work refused in code."},
    {"provider": "mistral", "label": "Mistral free", "tier": "B",
     "screen": "only what you attach", "mic": "only what you attach",
     "text": "prompt leaves", "files": "only what you attach",
     "training": "trains unless opt-out is on",
     "note": "Public text only; private work refused in code."},
    {"provider": "nvidia", "label": "NVIDIA trial", "tier": "B",
     "screen": "only what you attach", "mic": "only what you attach",
     "text": "prompt leaves", "files": "only what you attach",
     "training": "evaluation only; may record inputs",
     "note": "Public/testing only; never private repos."},
    {"provider": "live-stream", "label": "Live voice+screen stream",
     "tier": "B", "screen": "streams continuously, even silent",
     "mic": "streams continuously, even silent",
     "text": "transcript leaves", "files": "only what you attach",
     "training": "provider terms apply",
     "note": "Everything visible/audible leaves. Never the default."},
    {"provider": "custom", "label": "Custom endpoint (your server)",
     "tier": "depends", "screen": "only what you attach",
     "mic": "only what you attach", "text": "prompt leaves to your server",
     "files": "only what you attach", "training": "your server's rules",
     "note": "Loopback = local; a remote endpoint is Tier B unless it is yours and no-training."},
]

def what_leaves(provider=None):
    rows = [dict(r) for r in WHAT_LEAVES]
    if provider is None:
        return {"rows": rows, "default": "local"}
    for row in rows:
        if row["provider"] == provider:
            return row
    raise ValueError(f"unknown provider: {provider}")

# -- environment key stripping for child apps ------------------------------
_KEYISH = re.compile(
    r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|PWD|PIN|OTP|PASSCODE|AUTH|CREDENTIAL|PRIVATE|"
    r"SESSION|COOKIE|BEARER|API)", re.I)
_SAFE_ENV = {"PATH", "HOME", "USER", "USERNAME", "LANG", "LC_ALL", "TERM",
             "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "WINDIR", "COMSPEC",
             "PATHEXT", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
             "DISPLAY", "WAYLAND_DISPLAY", "APPDATA", "LOCALAPPDATA",
             "PROGRAMFILES", "USERPROFILE", "OS", "SHELL", "EDITOR"}

def strip_env(environ, allow=()):
    """Child-app environment with key-like variables removed.

    Returns (child_env, removed_names). Values of removed variables are
    never returned, logged, or echoed -- names only.
    """
    # Allowlist only: a denylist always misses a credential-bearing
    # name (DATABASE_URL, HTTP_PROXY, *_PAT, *_DSN, ...). Explicit
    # allow can add non-keyish names, never keyish ones.
    allow = {n for n in (allow or ()) if not _KEYISH.search(str(n))}
    child, removed = {}, []
    for name, value in dict(environ or {}).items():
        if name in _SAFE_ENV or name in allow:
            child[name] = value
        else:
            removed.append(name)
    return child, sorted(removed)

# -- pointer drift ----------------------------------------------------------
def check_drift(target, observed, tolerance_px=24):
    """Refuse to act on a centre that moved since it was chosen."""
    for point in (target, observed):
        if (not isinstance(point, (list, tuple)) or len(point) != 2
                or not all(isinstance(v, (int, float))
                           and not isinstance(v, bool)
                           and math.isfinite(v) for v in point)):
            raise ValueError("point must be [x, y] numbers")
    if not (0 <= tolerance_px <= 100):
        raise ValueError("tolerance_px out of range")
    dx, dy = observed[0] - target[0], observed[1] - target[1]
    dist = math.hypot(dx, dy)
    return {"ok": dist <= tolerance_px, "drift_px": round(dist, 1),
            "tolerance_px": tolerance_px,
            "action": "act" if dist <= tolerance_px else "re-resolve"}

# -- unchanged-screen dedup -------------------------------------------------
class ScreenDedup:
    """Do not re-send an identical frame to a model."""
    def __init__(self, now=time.monotonic, max_age_s=30):
        self._now, self.max_age_s = now, max_age_s
        self._hash, self._window, self._at = None, None, None
    @staticmethod
    def fingerprint(frame):
        if isinstance(frame, bytes):
            raw = frame
        else:
            raw = re.sub(r"\s+", " ", str(frame)).strip().encode()
        return hashlib.sha256(raw).hexdigest()
    def check(self, frame, window_id=None, force=False):
        if len(frame) > 1_000_000:
            raise ValueError("frame too large")
        fp, now = self.fingerprint(frame), self._now()
        same = (fp == self._hash and window_id == self._window
                and self._at is not None
                and now - self._at <= self.max_age_s)
        if same and not force:
            return {"send": False, "reason": "unchanged",
                    "age_s": round(now - self._at, 3)}
        reason = ("forced" if force else
                  "window-changed" if window_id != self._window else
                  "stale" if fp == self._hash else "changed")
        self._hash, self._window, self._at = fp, window_id, now
        return {"send": True, "reason": reason, "age_s": 0.0}
    def reset(self):
        self._hash = self._window = self._at = None

# -- exact local commands (no model) ----------------------------------------
_LOCAL = {
    "stop": ("stop", {}), "hide": ("hide", {}),
    "show numbers": ("show_numbers", {}),
    "label hello": ("label_hello", {}),
    "scroll up": ("scroll", {"direction": "up"}),
    "scroll down": ("scroll", {"direction": "down"}),
    "page up": ("scroll", {"direction": "page_up"}),
    "page down": ("scroll", {"direction": "page_down"}),
    "take over": ("takeover", {}), "my turn": ("takeover", {}),
}
def local_command(text):
    """Exact-match commands handled locally; anything else goes to a model."""
    norm = re.sub(r"\s+", " ", str(text or "")).strip().lower()
    norm = norm.strip(".! ")
    if norm in _LOCAL:
        action, args = _LOCAL[norm]
        return {"local": True, "action": action, "args": dict(args),
                "model_calls": 0}
    m = re.fullmatch(r"click (\d{1,2})", norm)
    if m:
        return {"local": True, "action": "select_numbered",
                "args": {"number": int(m.group(1))}, "model_calls": 0}
    return {"local": False, "action": None, "args": {}, "model_calls": 1}

# -- Esc stop / hide ---------------------------------------------------------
class EscHandler:
    """First Esc stops; a second Esc soon after hides; summon resets."""
    def __init__(self, now=time.monotonic, window_s=2.0):
        self._now, self.window_s = now, window_s
        self._stopped_at = None
        self.visible = True
    def press(self):
        now = self._now()
        if (self._stopped_at is not None
                and now - self._stopped_at <= self.window_s):
            self.visible, self._stopped_at = False, None
            return {"action": "hide", "visible": False}
        self._stopped_at = now
        return {"action": "stop", "visible": self.visible}
    def summon(self):
        self.visible, self._stopped_at = True, None
        return {"action": "summon", "visible": True}

# -- update gate: ask before download, ask again before restart -------------
class UpdateGate:
    def __init__(self):
        self.state, self.version, self.sha256 = "idle", None, None
    def offer(self, version, sha256):
        if self.state in ("offered", "download-approved", "restart-offered"):
            raise ValueError("an update is already in flight")
        if not version or not re.fullmatch(r"[0-9a-f]{64}", sha256 or ""):
            raise ValueError("update needs a version and a sha256 checksum")
        self.state, self.version, self.sha256 = "offered", version, sha256
        return self.snapshot()
    def _bound(self, version, sha256):
        if version != self.version or sha256 != self.sha256:
            raise ValueError("approval does not match the offered update")
    def approve_download(self, approve=None, version=None, sha256=None):
        if self.state != "offered":
            raise ValueError("no update on offer")
        self._bound(version, sha256)
        if approve is not True:
            self.state = "declined"
            return self.snapshot()
        self.state = "download-approved"
        return self.snapshot()
    def downloaded(self, sha256):
        if self.state != "download-approved":
            raise ValueError("download was not approved")
        if sha256 != self.sha256:
            self.state = "checksum-failed"
            raise ValueError("checksum mismatch; update discarded")
        self.state = "restart-offered"
        return self.snapshot()
    def approve_restart(self, approve=None, version=None, sha256=None):
        if self.state != "restart-offered":
            raise ValueError("no restart on offer")
        self._bound(version, sha256)
        self.state = "restart-approved" if approve is True else "postponed"
        return self.snapshot()
    def snapshot(self):
        return {"state": self.state, "version": self.version,
                "sha256": self.sha256,
                "auto_download": False, "auto_restart": False}

# -- first-run no-account test ----------------------------------------------
def first_run_test(controls=None):
    """Prove the local route before any account or key exists.

    With controls, passes when a Hello label is found locally. Without,
    renders the label test itself. Either way: no account, no key, no
    network, no model call.
    """
    found = None
    for control in controls or []:
        name = str((control or {}).get("name")
                   or (control or {}).get("label") or "")
        if name.strip().lower() == "hello":
            found = name
            break
    if not found:
        return {"ok": False, "label": None, "source": "screen",
                "account": False, "key": False, "network": False,
                "model_calls": 0,
                "detail": "Not proven yet: run label Hello on the device; only a found on-screen label passes."}
    return {"ok": True, "label": found or "Hello",
            "source": "screen" if found else "local-overlay",
            "account": False, "key": False, "network": False,
            "model_calls": 0,
            "detail": "Local route works; add a key only if you want cloud."}

# -- local workflow replay: wait / expect / variables ------------------------
def _canonical(workflow):
    return json.dumps(workflow, sort_keys=True,
                      separators=(",", ":")).encode()

def sign_workflow(workflow, secret, variables=None):
    if not secret or len(str(secret)) < 8:
        raise ValueError("owner secret (8+ chars) required to sign")
    payload = {"workflow": workflow, "variables": variables or {}}
    return hmac.new(str(secret).encode(), _canonical(payload),
                    hashlib.sha256).hexdigest()

def _substitute(value, variables):
    if not isinstance(value, str):
        return value
    def repl(match):
        name = match.group(1)
        if name not in variables:
            raise ValueError(f"unknown variable: {name}")
        return str(variables[name])
    return _VAR_RE.sub(repl, value)

def _validate(workflow, variables):
    if not isinstance(workflow, dict):
        raise ValueError("workflow must be an object")
    steps = workflow.get("steps")
    if not isinstance(steps, list) or not steps or len(steps) > MAX_STEPS:
        raise ValueError(f"workflow needs 1-{MAX_STEPS} steps")
    if len(variables or {}) > 50:
        raise ValueError("too many variables")
    for name, value in (variables or {}).items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(name)):
            raise ValueError(f"bad variable name: {name}")
        if _KEYISH.search(str(name)):
            raise ValueError(f"variable name {name} is secret-like; refused")
        if len(str(value)) > 2000 or _SECRET_RE.search(str(value)):
            raise ValueError(f"variable {name} looks like a secret; refused")
    out = []
    for i, step in enumerate(steps):
        if not isinstance(step, dict):
            raise ValueError(f"step {i} must be an object")
        kind = step.get("kind")
        allowed = {"act": {"kind", "title", "target", "observed",
                           "tolerance_px"},
                   "wait": {"kind", "seconds"},
                   "expect": {"kind", "text", "absent", "control",
                              "timeout_s"}}
        if kind not in allowed:
            raise ValueError(f"step {i}: kind must be act, wait, or expect")
        extra = set(step) - allowed[kind]
        if extra:
            raise ValueError(f"step {i}: unknown fields {sorted(extra)}")
        for value in step.values():
            if isinstance(value, (dict, list)) and kind != "act":
                raise ValueError(f"step {i}: nested values refused")
        step = {k: _substitute(v, variables or {})
                for k, v in step.items()}
        for value in step.values():
            if isinstance(value, str) and _SECRET_RE.search(value):
                raise ValueError(f"step {i}: secret-like text refused")
        if kind == "act":
            for field in ("target", "observed"):
                if step.get(field) is not None:
                    check_drift(step[field], step[field])
            if step.get("tolerance_px") is not None and not (
                    isinstance(step["tolerance_px"], (int, float))
                    and 0 <= step["tolerance_px"] <= 100):
                raise ValueError(f"step {i}: tolerance_px out of range")
            if not isinstance(step.get("title"), str) or \
                    not step["title"].strip() or len(step["title"]) > 500:
                raise ValueError(f"step {i}: act needs a short title")
        if kind == "wait":
            secs = float(step.get("seconds", 0))
            if not 0 <= secs <= 300:
                raise ValueError(f"step {i}: wait seconds out of range")
            step["seconds"] = secs
        if kind == "expect":
            chosen = [k for k in ("text", "absent", "control")
                      if step.get(k)]
            if len(chosen) != 1:
                raise ValueError(
                    f"step {i}: expect needs exactly one of text/absent/control")
            timeout = float(step.get("timeout_s", 10))
            if not 0 <= timeout <= 120:
                raise ValueError(f"step {i}: expect timeout out of range")
            step["timeout_s"] = timeout
        out.append(step)
    return out

class WorkflowReplay:
    """Replay a saved workflow through the same safety gate as live work.

    Dry-run is the default: act steps are planned, never executed, and
    waits are recorded, not slept. Live acting needs an explicit
    executor plus a signed workflow verified with the owner secret.
    Approval-class act steps park until the owner approves that step.
    """
    def __init__(self, executor=None, probe=None, now=time.monotonic,
                 sleep=time.sleep):
        self.executor, self.probe = executor, probe
        self._now, self._sleep = now, sleep
        self._pending = None
    def _screen(self):
        # No probe (or a probe with no observation) is not an empty
        # screen: expectations stay unmet rather than fabricating one,
        # so expect-absent can never pass on missing evidence.
        if self.probe is None:
            return None
        got = self.probe()
        if got is None:
            return None
        if isinstance(got, str):
            return {"text": got, "controls": []}
        if not isinstance(got, dict) or \
                ("text" not in got and "controls" not in got):
            return None  # no observation fields: not an empty screen
        return {"text": str(got.get("text") or ""),
                "controls": list(got.get("controls") or [])}
    def _expect_met(self, step):
        screen = self._screen()
        if screen is None:
            return False
        if step.get("text"):
            return str(step["text"]).lower() in screen["text"].lower()
        if step.get("absent"):
            return str(step["absent"]).lower() not in screen["text"].lower()
        names = [str((c or {}).get("name") or (c or {}).get("label") or "")
                 for c in screen["controls"]]
        return str(step["control"]).lower() in [n.lower() for n in names]
    def run(self, workflow, variables=None, acts=False, secret=None,
            signature=None):
        steps = _validate(workflow, variables)
        if acts is not True and acts is not False:
            raise ValueError("acts must be True or False")
        if acts:
            if self.executor is None:
                raise ValueError("live replay needs an executor")
            if self.probe is None and any(
                    s["kind"] == "expect" for s in steps):
                raise ValueError(
                    "live replay with expect steps needs a probe")
            if not isinstance(signature, str) or not secret or \
                    not hmac.compare_digest(
                        signature,
                        sign_workflow(workflow, secret, variables)):
                raise ValueError(
                    "live replay needs workflow+variables signed by owner")
        self._pending = None
        return self._execute(steps, 0, acts, workflow)
    def approve_pending(self, approve=None):
        """Resume exactly at the parked step; earlier steps never re-run.
        Approval is bound to the parked step's hash."""
        if not self._pending:
            raise ValueError("nothing parked for approval")
        pending, self._pending = self._pending, None
        if approve is not True:
            return {"state": "rejected", "acts": pending["acts"],
                    "steps": [], "pending_step": None}
        return self._execute(pending["steps"], pending["index"],
                             pending["acts"], pending["workflow"],
                             approved_index=pending["index"],
                             approved_hash=pending["step_hash"])
    def _execute(self, steps, start, acts, workflow,
                 approved_index=None, approved_hash=None):
        results, state = [], "done"
        for i in range(start, len(steps)):
            step = steps[i]
            started = self._now()
            title = step.get("title") or step.get("text") \
                or step.get("control") or ""
            entry = {"index": i, "kind": step["kind"],
                     "title": _SECRET_RE.sub("[redacted]", str(title))}
            if step["kind"] == "wait":
                if acts:
                    self._sleep(step["seconds"])
                entry.update(status="waited" if acts else "would-wait",
                             seconds=step["seconds"])
            elif step["kind"] == "expect":
                deadline = started + step["timeout_s"]
                met = self._expect_met(step)
                while acts and not met and self._now() < deadline:
                    self._sleep(min(0.25, max(0.0, deadline - self._now())))
                    met = self._expect_met(step)
                entry.update(status="met" if met else "unmet")
                if not met:
                    state = "expect-unmet"
            else:
                if step.get("target") is not None and \
                        step.get("observed") is not None:
                    drift = check_drift(step["target"], step["observed"],
                                        step.get("tolerance_px", 24))
                    entry["drift"] = drift
                    if not drift["ok"]:
                        entry["status"] = "drift-refused"
                        state = "drift-refused"
                        entry["elapsed_s"] = round(self._now() - started, 3)
                        results.append(entry)
                        break
                approval = classify_step(step["title"])
                step_hash = hashlib.sha256(
                    _canonical(step)).hexdigest()
                approved = (i == approved_index
                            and step_hash == approved_hash)
                if approval and not approved:
                    entry.update(status="needs-approval",
                                 approval=approval)
                    state = "needs-approval"
                    self._pending = {"index": i, "steps": steps,
                                     "acts": acts, "workflow": workflow,
                                     "step_hash": step_hash}
                    entry["elapsed_s"] = round(self._now() - started, 3)
                    results.append(entry)
                    break
                if not acts:
                    entry["status"] = "planned"
                else:
                    ok = self.executor(step)
                    entry["status"] = "done" if ok is not False else "failed"
                    if ok is False:
                        state = "step-failed"
            entry["elapsed_s"] = round(self._now() - started, 3)
            results.append(entry)
            if state != "done":
                break
        return {"state": state, "acts": bool(acts), "steps": results,
                "pending_step": self._pending["index"]
                if state == "needs-approval" and self._pending else None}

# -- board: owner-only API surface -------------------------------------------
class DeskBoard:
    def __init__(self, now=time.monotonic):
        self.dedup = ScreenDedup(now=now)
        self.esc = EscHandler(now=now)
        self.update = UpdateGate()
        self.replay = WorkflowReplay(now=now)
        self.audit = AuditChain()
        self.recovery = CrashRecovery()
    def snapshot(self):
        return {"what_leaves": what_leaves(),
                "update": self.update.snapshot(),
                "visible": self.esc.visible,
                "first_run": first_run_test()}

def _board(room, actor):
    room._require_owner(actor)
    board = getattr(room, "_desk_board", None)
    if board is None:
        board = room._desk_board = DeskBoard()
    return board

def snapshot(room, actor):
    return _board(room, actor).snapshot()

def what_leaves_api(room, actor, provider=None):
    _board(room, actor)
    return what_leaves(provider)

def local_command_api(room, actor, text, last_action=None,
                      seconds_since=999):
    _board(room, actor)
    return local_grammar(text, last_action, seconds_since)

def esc_api(room, actor):
    return _board(room, actor).esc.press()

def summon_api(room, actor):
    return _board(room, actor).esc.summon()

def first_run_api(room, actor, controls=None):
    _board(room, actor)
    return first_run_test(controls)

def dedup_api(room, actor, frame, window_id=None, force=False):
    return _board(room, actor).dedup.check(frame, window_id, bool(force))

def strip_env_api(room, actor, names):
    """Preview only: which names would be stripped. Values never cross."""
    _board(room, actor)
    probe = {str(n): "" for n in (names or [])}
    _, removed = strip_env(probe)
    return {"removed": removed, "kept": sorted(set(probe) - set(removed))}

def workflow_dry_run(room, actor, workflow, variables=None):
    """KevoRoom plans; acting stays on the device side (AnF)."""
    return _board(room, actor).replay.run(workflow, variables, acts=False)

def update_offer(room, actor, version, sha256):
    return _board(room, actor).update.offer(version, sha256)

def update_approve_download(room, actor, approve=None, version=None,
                            sha256=None):
    return _board(room, actor).update.approve_download(
        approve, version, sha256)

def update_downloaded(room, actor, sha256):
    return _board(room, actor).update.downloaded(sha256)

def update_approve_restart(room, actor, approve=None, version=None,
                           sha256=None):
    return _board(room, actor).update.approve_restart(
        approve, version, sha256)

# -- deeper mine: targeting, capture, providers, recovery -------------------
def resolve_target(controls, query):
    """Accessibility-tree-first lookup before any screenshot/model call.

    Exact unique match on a supported control resolves locally: invoke
    directly when the control supports it (pointer stays put), else
    click its centre after a drift re-check. Ambiguity or no match
    falls back to a screenshot on demand -- never a guess.
    """
    wanted = str(query or "").strip().lower()
    if not wanted:
        raise ValueError("query required")
    matches = []
    for control in controls or []:
        if not isinstance(control, dict):
            continue
        if control.get("editable") or control.get("password") \
                or control.get("disabled"):
            continue
        name = str(control.get("name") or control.get("label") or "")
        if name.strip().lower() == wanted:
            matches.append(control)
    if len(matches) != 1:
        return {"route": "screenshot-on-demand", "matches": len(matches),
                "model_calls": 1, "screenshot": True,
                "reason": "ambiguous" if matches else "no-local-match"}
    control = matches[0]
    centre = control.get("centre") or control.get("center")
    if control.get("invokable") and str(
            control.get("role") or "").lower() in ("button", "link",
                                                   "menuitem", "tab"):
        return {"route": "invoke", "matches": 1, "model_calls": 0,
                "screenshot": False, "pointer_moves": False,
                "centre": centre, "needs_approval": True}
    return {"route": "click-centre", "matches": 1, "model_calls": 0,
            "screenshot": False, "pointer_moves": True,
            "centre": centre, "needs_approval": True,
            "drift_recheck": True}

def capture_decision(mode, changed, dedup_send=True, listening=False):
    """Screenshot on demand by default; streaming is change-gated."""
    if mode == "on-demand":
        return {"send": True, "reason": "requested",
                "streaming": False}
    if mode == "stream":
        if not listening:
            return {"send": False, "reason": "not-listening",
                    "streaming": False}
        if changed and dedup_send:
            return {"send": True, "reason": "screen-changed",
                    "streaming": True, "check_interval_s": 1}
        return {"send": False, "reason": "unchanged-note",
                "streaming": True, "check_interval_s": 1}
    raise ValueError("mode must be on-demand or stream")

PROVIDER_MATRIX = [
    {"provider": "local", "voice": "local-whisper", "vision": True,
     "tools": True, "stream": False, "offline": True, "tier": "local"},
    {"provider": "groq", "voice": False, "vision": False, "tools": True,
     "stream": False, "offline": False, "tier": "A"},
    {"provider": "cerebras", "voice": False, "vision": False,
     "tools": True, "stream": False, "offline": False, "tier": "A"},
    {"provider": "openrouter", "voice": "clip", "vision": True,
     "tools": True, "stream": False, "offline": False, "tier": "A"},
    {"provider": "gemini", "voice": "live", "vision": True, "tools": True,
     "stream": True, "offline": False, "tier": "B"},
    {"provider": "mistral", "voice": False, "vision": True, "tools": True,
     "stream": False, "offline": False, "tier": "B"},
    {"provider": "nvidia", "voice": False, "vision": True, "tools": True,
     "stream": False, "offline": False, "tier": "B"},
    {"provider": "live-stream", "voice": "live", "vision": True,
     "tools": True, "stream": True, "offline": False, "tier": "B"},
    {"provider": "custom", "voice": "local-whisper", "vision": True,
     "tools": True, "stream": False, "offline": "loopback-only",
     "tier": "depends"},
]

def provider_matrix():
    return {"rows": [dict(r) for r in PROVIDER_MATRIX],
            "default": "local",
            "rule": "capability never overrides the Tier A/B wall"}

_GRAMMAR = [
    (r"open (downloads|documents|home)", "open_folder"),
    (r"(next|previous) tab", "tab_move"),
    (r"switch to tab ([1-8])", "tab_select"),
    (r"go (back|forward)", "history"),
    (r"zoom (in|out)|reset zoom", "zoom"),
    (r"press primary\+([a-z])", "shortcut"),
    (r"hide numbers", "hide_numbers"),
    (r"a little more", "follow_up"),
]
def local_grammar(text, last_action=None, seconds_since=999):
    """Wider exact local grammar; follow-ups only inside 15 seconds."""
    base = local_command(text)
    if base["local"]:
        return base
    norm = re.sub(r"\s+", " ", str(text or "")).strip().lower().strip(".! ")
    for pattern, action in _GRAMMAR:
        match = re.fullmatch(pattern, norm)
        if match:
            if action == "follow_up" and not (
                    last_action and seconds_since <= 15):
                return {"local": False, "action": None, "args": {},
                        "model_calls": 1}
            return {"local": True, "action": action,
                    "args": {"match": match.group(0)}, "model_calls": 0}
    return {"local": False, "action": None, "args": {}, "model_calls": 1}

def workflow_export(workflow):
    """Shareable copy: templates only, never runtime values or secrets."""
    if not isinstance(workflow, dict):
        raise ValueError("workflow must be an object")
    names = set()
    for step in workflow.get("steps") or []:
        if not isinstance(step, dict):
            raise ValueError("workflow step must be an object")
        for value in step.values():
            if isinstance(value, str):
                names.update(_VAR_RE.findall(value))
    _validate(workflow, {n: "1" for n in names})
    steps = [dict(step) for step in workflow["steps"]]
    name = str(workflow.get("name") or "workflow")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{0,47}", name):
        raise ValueError("workflow name: letter, then letters/numbers/-")
    return {"name": name, "steps": steps, "signed": False,
            "note": "Import is dry-run only until the owner signs it."}

def workflow_import_preview(payload):
    if not isinstance(payload, dict):
        raise ValueError("import must be an object")
    exported = workflow_export(payload)
    approval = [i for i, s in enumerate(exported["steps"])
                if s["kind"] == "act" and classify_step(s["title"])]
    return {**exported, "approval_steps": approval,
            "acts": False, "dry_run_only": True}

def update_channel(channel="stable", daily_check=False):
    if channel not in ("stable", "prerelease"):
        raise ValueError("channel must be stable or prerelease")
    return {"channel": channel, "daily_check": bool(daily_check),
            "check_payload": "version only; no commands, keys, "
                             "screenshots, or audio",
            "ask_before_download": True, "ask_before_restart": True}

class CrashRecovery:
    """Resume after a crash without ever re-acting a completed step;
    an uncertain step stops the replay instead of double-clicking."""
    def __init__(self):
        self.completed, self.uncertain = [], None
    def checkpoint(self, index, status):
        if status == "done":
            if index not in self.completed:
                self.completed.append(index)
        elif status == "uncertain":
            self.uncertain = index
        return self.snapshot()
    def resume_from(self, total_steps):
        if self.uncertain is not None:
            return {"resume": False, "reason": "uncertain-step",
                    "step": self.uncertain,
                    "detail": "Check the app; never click twice."}
        nxt = next((i for i in range(total_steps)
                    if i not in self.completed), None)
        return {"resume": nxt is not None, "step": nxt,
                "completed": sorted(self.completed)}
    def snapshot(self):
        return {"completed": sorted(self.completed),
                "uncertain": self.uncertain,
                "temp_cleanup": "delete temp media on start and stop"}

def display_point(point, display):
    """Logical<->physical coordinates for multi-monitor / DPI scaling."""
    scale = float((display or {}).get("scale", 1))
    if not 0.5 <= scale <= 4:
        raise ValueError("display scale out of range")
    origin = (display or {}).get("origin", [0, 0])
    size = (display or {}).get("size")
    x = origin[0] + point[0] * scale
    y = origin[1] + point[1] * scale
    inside = True
    if size:
        inside = (origin[0] <= x < origin[0] + size[0] * scale
                  and origin[1] <= y < origin[1] + size[1] * scale)
    return {"physical": [round(x, 1), round(y, 1)], "scale": scale,
            "inside": inside,
            "primary_only_capture": bool(
                (display or {}).get("primary", True))}

KEYBOARD_PATH = [
    {"keys": "Ctrl+Space", "action": "summon / push-to-talk"},
    {"keys": "Esc", "action": "stop; Esc again hides"},
    {"keys": "Enter", "action": "approve once, only while review "
                                 "is visible"},
    {"keys": "Tab / Shift+Tab", "action": "move through controls"},
    {"keys": "Arrow keys", "action": "move badge selection"},
    {"keys": "Type a number + Enter", "action": "select numbered "
                                               "control, then review"},
]

class AuditChain:
    """Append-only hash-chained audit; replay verifies every link."""
    def __init__(self):
        self.entries = []
    def append(self, action, detail=""):
        detail = _SECRET_RE.sub("[redacted]", str(detail))[:500]
        prev = self.entries[-1]["hash"] if self.entries else "genesis"
        body = {"seq": len(self.entries),
                "action": _SECRET_RE.sub("[redacted]", str(action))[:100],
                "detail": detail, "prev": prev}
        body["hash"] = hashlib.sha256(
            _canonical(body)).hexdigest()
        self.entries.append(body)
        return dict(body)
    def head(self):
        return self.entries[-1]["hash"] if self.entries else "genesis"
    def verify(self, expected_entries=None, expected_head=None):
        if expected_entries is not None and \
                len(self.entries) != expected_entries:
            return {"ok": False, "at": len(self.entries),
                    "reason": "truncated-or-extended"}
        if expected_head is not None and self.head() != expected_head:
            return {"ok": False, "at": len(self.entries),
                    "reason": "head-mismatch"}
        prev = "genesis"
        for i, entry in enumerate(self.entries):
            body = {k: entry[k] for k in ("seq", "action", "detail",
                                          "prev")}
            if entry["seq"] != i or entry["prev"] != prev or \
                    entry["hash"] != hashlib.sha256(
                        _canonical(body)).hexdigest():
                return {"ok": False, "at": i}
            prev = entry["hash"]
        return {"ok": True, "entries": len(self.entries)}

def deeper_snapshot(room, actor):
    _board(room, actor)
    return {"provider_matrix": provider_matrix(),
            "keyboard_path": KEYBOARD_PATH,
            "update_channel": update_channel(),
            "capture_default": "on-demand",
            "targeting": "accessibility-tree-first, invoke before click"}

def resolve_target_api(room, actor, controls, query):
    _board(room, actor)
    return resolve_target(controls, query)

def workflow_import_api(room, actor, payload):
    _board(room, actor)
    return workflow_import_preview(payload)


def capture_api(room, actor, mode, changed, dedup_send=True,
                listening=False):
    _board(room, actor)
    return capture_decision(mode, bool(changed), bool(dedup_send),
                            bool(listening))

def workflow_export_api(room, actor, workflow):
    _board(room, actor)
    return workflow_export(workflow)

def display_point_api(room, actor, point, display):
    _board(room, actor)
    return display_point(point, display)

def workflow_approve_pending_api(room, actor, approve=None):
    return _board(room, actor).replay.approve_pending(approve)

def audit_append_api(room, actor, action, detail=""):
    return _board(room, actor).audit.append(action, detail)

def audit_verify_api(room, actor, expected_entries=None,
                     expected_head=None):
    board = _board(room, actor)
    return {**board.audit.verify(expected_entries, expected_head),
            "head": board.audit.head(),
            "entries": len(board.audit.entries),
            "persisted": False}

def recovery_checkpoint_api(room, actor, index, status):
    return _board(room, actor).recovery.checkpoint(index, status)

def recovery_resume_api(room, actor, total_steps):
    board = _board(room, actor)
    return {**board.recovery.resume_from(total_steps),
            "persisted": False}
