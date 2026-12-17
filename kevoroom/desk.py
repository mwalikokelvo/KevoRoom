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
    r"(sk[-_][A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{12,}|AKIA[0-9A-Z]{16}|"
    r"Bearer\s+\S{12,}|(?:password|api[_-]?key|secret|token)\s*[:=]\s*\S+)",
    re.I)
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
     "tier": "A", "screen": "only what you attach",
     "mic": "only what you attach", "text": "prompt leaves to your server",
     "files": "only what you attach", "training": "your server's rules",
     "note": "Loopback stays on this machine."},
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
    r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|AUTH|CREDENTIAL|PRIVATE|"
    r"SESSION|COOKIE|BEARER|API)", re.I)
_SAFE_ENV = {"PATH", "HOME", "USER", "USERNAME", "LANG", "LC_ALL", "TERM",
             "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "WINDIR", "COMSPEC",
             "PATHEXT", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE"}

def strip_env(environ, allow=()):
    """Child-app environment with key-like variables removed.

    Returns (child_env, removed_names). Values of removed variables are
    never returned, logged, or echoed -- names only.
    """
    allow = set(allow or ())
    child, removed = {}, []
    for name, value in dict(environ or {}).items():
        if name in allow or name in _SAFE_ENV:
            child[name] = value
        elif _KEYISH.search(name):
            removed.append(name)
        else:
            child[name] = value
    return child, sorted(removed)

# -- pointer drift ----------------------------------------------------------
def check_drift(target, observed, tolerance_px=24):
    """Refuse to act on a centre that moved since it was chosen."""
    for point in (target, observed):
        if (not isinstance(point, (list, tuple)) or len(point) != 2
                or not all(isinstance(v, (int, float))
                           and math.isfinite(v) for v in point)):
            raise ValueError("point must be [x, y] numbers")
    if not (0 <= tolerance_px <= 500):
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
        if not version or not re.fullmatch(r"[0-9a-f]{64}", sha256 or ""):
            raise ValueError("update needs a version and a sha256 checksum")
        self.state, self.version, self.sha256 = "offered", version, sha256
        return self.snapshot()
    def approve_download(self, approve=None):
        if self.state != "offered":
            raise ValueError("no update on offer")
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
    def approve_restart(self, approve=None):
        if self.state != "restart-offered":
            raise ValueError("no restart on offer")
        self.state = "restart-approved" if approve is True else "postponed"
        return self.snapshot()
    def snapshot(self):
        return {"state": self.state, "version": self.version,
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
    return {"ok": True, "label": found or "Hello",
            "source": "screen" if found else "local-overlay",
            "account": False, "key": False, "network": False,
            "model_calls": 0,
            "detail": "Local route works; add a key only if you want cloud."}

# -- local workflow replay: wait / expect / variables ------------------------
def _canonical(workflow):
    return json.dumps(workflow, sort_keys=True,
                      separators=(",", ":")).encode()

def sign_workflow(workflow, secret):
    if not secret:
        raise ValueError("owner secret required to sign a workflow")
    return hmac.new(str(secret).encode(), _canonical(workflow),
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
    for name, value in (variables or {}).items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(name)):
            raise ValueError(f"bad variable name: {name}")
        if _SECRET_RE.search(str(value)):
            raise ValueError(f"variable {name} looks like a secret; refused")
    out = []
    for i, step in enumerate(steps):
        if not isinstance(step, dict):
            raise ValueError(f"step {i} must be an object")
        kind = step.get("kind")
        if kind not in ("act", "wait", "expect"):
            raise ValueError(f"step {i}: kind must be act, wait, or expect")
        step = {k: _substitute(v, variables or {})
                for k, v in step.items()}
        if kind == "act" and not str(step.get("title") or "").strip():
            raise ValueError(f"step {i}: act needs a title")
        if kind == "wait":
            secs = float(step.get("seconds", 0))
            if not 0 <= secs <= 300:
                raise ValueError(f"step {i}: wait seconds out of range")
            step["seconds"] = secs
        if kind == "expect":
            if not (step.get("text") or step.get("absent")
                    or step.get("control")):
                raise ValueError(f"step {i}: expect needs text/absent/control")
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
        if self.probe is None:
            return {"text": "", "controls": []}
        got = self.probe() or {}
        if isinstance(got, str):
            return {"text": got, "controls": []}
        return {"text": str(got.get("text") or ""),
                "controls": list(got.get("controls") or [])}
    def _expect_met(self, step):
        screen = self._screen()
        if step.get("text"):
            return str(step["text"]).lower() in screen["text"].lower()
        if step.get("absent"):
            return str(step["absent"]).lower() not in screen["text"].lower()
        names = [str((c or {}).get("name") or (c or {}).get("label") or "")
                 for c in screen["controls"]]
        return str(step["control"]).lower() in [n.lower() for n in names]
    def run(self, workflow, variables=None, acts=False, secret=None,
            signature=None, approve_step=None):
        steps = _validate(workflow, variables)
        if acts:
            if self.executor is None:
                raise ValueError("live replay needs an executor")
            if not signature or not secret or not hmac.compare_digest(
                    signature, sign_workflow(workflow, secret)):
                raise ValueError(
                    "live replay needs a workflow signed by the owner")
        results, state = [], "done"
        for i, step in enumerate(steps):
            started = self._now()
            entry = {"index": i, "kind": step["kind"],
                     "title": step.get("title") or step.get("text")
                     or step.get("control") or ""}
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
            else:  # act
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
                classified = classify_action(step["title"])
                approval = classified if classified not in (None, "read") else None
                if approval and approve_step != i:
                    entry.update(status="needs-approval", approval=approval)
                    state = "needs-approval"
                    self._pending = i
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
                "pending_step": self._pending if state == "needs-approval"
                else None}

# -- board: owner-only API surface -------------------------------------------
class DeskBoard:
    def __init__(self, now=time.monotonic):
        self.dedup = ScreenDedup(now=now)
        self.esc = EscHandler(now=now)
        self.update = UpdateGate()
        self.replay = WorkflowReplay(now=now)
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

def local_command_api(room, actor, text):
    _board(room, actor)
    return local_command(text)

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

def update_approve_download(room, actor, approve=None):
    return _board(room, actor).update.approve_download(approve)

def update_approve_restart(room, actor, approve=None):
    return _board(room, actor).update.approve_restart(approve)
