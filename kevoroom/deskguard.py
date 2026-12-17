"""Target-bound approval and honesty guards (OpenSky exhaustive harvest).

Original implementation of mechanisms documented in OPENSKY-EXHAUSTIVE.md.
No code copied, nothing installed, no network, no model call. The caller
(AnF side) supplies window/display/fingerprint observations; this module
only decides whether an approved batch may still act on what was approved.
"""
import copy, hashlib, json, secrets, time
from urllib.parse import urlparse

# -- allow-once approval bound to the exact target -------------------------
class BoundApproval:
    """One approval authorizes one batch, on one window, one display
    geometry, and the exact target fingerprints previewed. Any drift
    cancels the remainder for re-approval; nothing is sent on mismatch.
    A timer expiring is never consent."""
    def __init__(self, steps, window_id, display, fingerprints,
                 ttl=30.0, now=None):
        if isinstance(steps, (str, bytes)) or \
                isinstance(fingerprints, (str, bytes)):
            raise ValueError("steps and fingerprints must be sequences")
        # Deep-copy: mutating the caller's payloads after preview must
        # not change what was approved.
        self.steps = copy.deepcopy(list(steps))
        self.window_id = window_id
        self.display = tuple(copy.deepcopy(list(display)))  # (x,y,w,h,scale)
        self.fingerprints = list(fingerprints)  # per-step target hash
        # Fail closed: every step needs its own nonempty fingerprint,
        # or later steps would act with no target check at all.
        if len(self.fingerprints) != len(self.steps) or any(
                not isinstance(f, str) or not f.strip()
                for f in self.fingerprints):
            raise ValueError(
                "one nonempty fingerprint per step is required")
        self.expires = (time.time() if now is None else now) + ttl
        self.consumed = False
        self.done = 0
    def _check(self, window_id, display, fingerprint, now):
        if self.consumed:
            return "already used: approval is allow-once"
        if now > self.expires:
            return "expired: waiting is not consent, ask again"
        if window_id != self.window_id:
            return "focus changed: keys would reach another window"
        if tuple(display) != self.display:
            return "display changed since preview"
        if self.done < len(self.fingerprints) and \
                fingerprint != self.fingerprints[self.done]:
            return "target changed since preview"
        return None
    def next_step(self, window_id, display, fingerprint, now=None):
        """Return (step, None) or (None, reason). Focus is re-checked
        before every step, especially keys/typing."""
        now = time.time() if now is None else now
        err = self._check(window_id, display, fingerprint, now)
        if err:
            self.consumed = True
            return None, err + "; remainder needs fresh approval"
        if self.done >= len(self.steps):
            self.consumed = True
            return None, "batch complete"
        step = copy.deepcopy(self.steps[self.done])
        self.done += 1
        if self.done >= len(self.steps):
            self.consumed = True
        return step, None
    def remaining(self):
        return copy.deepcopy(self.steps[self.done:])

def uncertain_outcome():
    """After an uncertain native press, stop: never retry and risk a
    double click. The user checks the app, then re-asks."""
    return {"action": "stop", "retry": False,
            "say": "Not sure that landed. Check the app, then ask again."}

def visible_effect(before_area, after_area, after_area_second):
    """Area-local effect check: animation elsewhere does not count.
    Unchanged after a second sample -> skip dependent steps, inspect.
    Changed is feedback, never proof a payment/save succeeded."""
    if after_area != before_area or after_area_second != before_area:
        return {"effect": "seen", "proof_of_success": False,
                "say": "Something changed there. Check the result in the app."}
    return {"effect": "none", "skip_dependent": True,
            "say": "No visible change there. Skipping the rest; look first."}

# -- headless approval: fresh code on the controlling terminal ------------
class HeadlessApproval:
    """Piping 'yes' approves nothing. Without a terminal, approval-class
    batches are rejected. A fresh code each time means earlier typed
    keys (by user or model) cannot approve a later batch."""
    def __init__(self, steps, has_tty=True):
        # Deep-copy so the prompt shows exactly what was approved,
        # even if the caller mutates its payloads afterwards.
        self.steps = copy.deepcopy(list(steps))
        self.has_tty = has_tty
        self.code = "%04d" % secrets.randbelow(10000)
        self.used = False
    def prompt_lines(self):
        # Every step listed, including text to type: no hidden payload.
        return ["Approve this batch? Type the code to allow it."] + \
               ["- %s" % s for s in self.steps] + ["Code: %s" % self.code]
    def answer(self, typed, source="tty"):
        if self.used:
            return False, "code already used"
        self.used = True
        if not self.has_tty or source != "tty":
            return False, "no terminal: approval batch rejected, nothing sent"
        if str(typed).strip() != self.code:
            return False, "wrong code: cancelled, nothing sent"
        return True, "allowed once"

# -- custom gateway URL + key hygiene --------------------------------------
def check_gateway_url(url):
    """HTTPS for remote, HTTP only on loopback. Reject credentials,
    query, fragment (secrets must not ride in a stored plain-text URL)."""
    try:
        p = urlparse(str(url))
        # Accessing .port/.hostname validates them: malformed ports
        # and broken IPv6 literals raise ValueError here.
        host, port = p.hostname, p.port
        username, password = p.username, p.password
    except ValueError:
        return False, "malformed address"
    if port == 0:
        return False, "malformed address"
    if p.scheme not in ("http", "https") or not host:
        return False, "need an http(s) address"
    if username or password:
        return False, "no credentials in the address"
    if p.query or p.fragment:
        return False, "no query or fragment in the address"
    loop = host in ("localhost", "127.0.0.1", "::1")
    if p.scheme == "http" and not loop:
        return False, "remote servers need HTTPS"
    return True, "loopback" if loop else "remote https"

def gateway_key_cleared(old_url, new_url):
    """Changing host/port/scheme/path clears the saved key and automatic
    listening; a trailing slash alone changes nothing. Never borrow a
    key from another provider."""
    def root(u):
        try:
            p = urlparse(str(u))
            return (p.scheme, p.hostname, p.port, p.path.rstrip("/"))
        except ValueError:
            return None  # malformed: cannot prove same root
    old, new = root(old_url), root(new_url)
    if old is None or new is None:
        return True  # fail safe: clear the key
    return old != new

def refuse_weak_key_store(backend):
    """Do not save a key where the only store is plain text."""
    return str(backend).lower() in ("basic_text", "plaintext", "none", "")

# -- launch / clipboard / follow-up micro-rules ----------------------------
def login_start_may_listen(started_at_login, listen_on_launch):
    """A login start never turns on mic or screen sharing, even when
    listen-on-launch is enabled. Voice starts only when asked."""
    if started_at_login:
        return False
    return bool(listen_on_launch)

def clipboard_restore(saved, current, pasted):
    """Restore the old clipboard after a paste workaround, unless the
    user copied something new in between."""
    return saved if current == pasted else current

class FollowUp:
    """'A little more' repeats the last scroll direction within 15s.
    An intervening command or Stop clears the direction."""
    def __init__(self, window=15.0):
        self.window = window
        self.direction = None
        self.at = 0.0
    def scrolled(self, direction, now=None):
        self.direction = direction
        self.at = time.time() if now is None else now
    def other_command(self):
        self.direction = None
    def stop(self):
        self.direction = None
    def a_little_more(self, now=None):
        now = time.time() if now is None else now
        if self.direction and now - self.at <= self.window:
            self.at = now
            return self.direction, 200
        self.direction = None
        return None, 0

# -- cost honesty -----------------------------------------------------------
ACTIVITY = {  # requests/hour, speech seconds, responses, session group
    "light": (10, 4, 1, 1), "regular": (30, 6, 2, 3), "heavy": (60, 8, 3, 5)}

def estimate_hour(activity="regular", sharing_minutes=10,
                  rate_per_minute=0.0, rate_per_request=0.0, local=False):
    """Plain estimate, labelled as one. Local/built-in routes cost zero
    per request. Live sharing charges while thinking, not only talking;
    long sessions cost more as history is reprocessed."""
    if local:
        return {"usd": 0.0, "estimate": True,
                "note": "Local route: no per-request fee; hardware is yours."}
    req = ACTIVITY[activity][0]
    usd = round(sharing_minutes * rate_per_minute + req * rate_per_request, 2)
    return {"usd": usd, "estimate": True, "requests": req,
            "sharing_minutes": sharing_minutes,
            "note": "Estimate only; provider dashboard shows actual. "
                    "Sharing charges through silence; press Stop when away."}

def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True,
                          default=str).encode()).hexdigest()[:16]
