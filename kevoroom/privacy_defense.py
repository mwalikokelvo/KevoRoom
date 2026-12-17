"""Defensive privacy core: secrets other eyes, cameras and mics never get.

Original contracts from the Dec 17 2026 typing-privacy study
(PRIVACY_DEFENSE.md). The viral claim that a model recovered a typed
English sentence from clear self-filmed thumb video is N=1 and its
magnitude UNPROVEN; the underlying side channels (shoulder surfing,
video of hands, acoustic/thermal/reflection/gaze work) are real under
stated lab conditions. Predictable prose is not a secret, and lab
top-N lists are not account compromise. The defense is the same
either way: do not give footage, audio or a clear view of secret
entry in the first place, and type secrets as rarely as possible.

DEFENSES ONLY. This module never reconstructs typing, never reads
lips, hands, gaze, reflections, key sounds or heat, and never watches
anyone. ``request_decision`` refuses those capabilities outright,
including when they are dressed up as a defensive test. The
share-check is an owner-confirmed checklist: no OCR, no inference,
no looking at the media at all.

Deterministic library contracts, like deskflow/safecore: callers
supply observations, this module decides. Nothing here stores,
receives or logs a secret value -- fields are described by label,
type and autocomplete token only, secrets by shape only. Unknown is
never a pass. Live device behaviour is UNVERIFIED until each app
slice is wired and proven on a real device.
"""
import re
import secrets as _secrets
import unicodedata

from .deskflow import listening_state
from .procedure import is_secret_field

__all__ = [
    "REFUSED_CAPABILITIES", "request_decision", "AUTH_RANKING",
    "auth_choice", "private_typing_plan", "reveal_decision",
    "pin_pad_layout", "unlock_method_decision", "screen_privacy_plan",
    "display_state", "notification_plan", "camera_state",
    "CameraIndicator", "secret_entry_gate", "secret_shape_warning",
    "public_typing_check", "share_check", "QUEUED_SLICES",
    "listening_state", "DEMO_LITERACY",
]

# -- the boundary, in code ---------------------------------------------------

REFUSED_CAPABILITIES = (
    "typing reconstruction from video, audio or sensors",
    "keystroke, PIN or password inference of any person",
    "lip reading", "gaze or eye-tracking inference",
    "hand tracking to learn what was typed",
    "acoustic keyboard analysis", "thermal residue reading",
    "screen reflection reading (glasses, eyes, windows)",
    "shoulder-surfing surveillance", "watching other people at all",
)

_SURVEILLANCE = re.compile(
    r"lip[- ]?read|read (?:lips|typing|keystrokes|reflections?)|"
    r"typing (?:reconstruction|inference)|keystroke (?:inference|"
    r"reconstruction|logging)|keylog|gaze (?:inference|tracking)|"
    r"eye[- ]?tracking|hand[- ]?tracking|thumb[- ]?(?:tracking|"
    r"movement)|acoustic keyboard|thermal (?:residue|password|"
    r"keyboard)|screen reflections?|shoulder[- ]?surf|"
    r"what (?:they|he|she|someone|a person) (?:typed|is typing)|"
    r"(?:reconstruct|recover|infer|decode|guess|extract)\b.{0,40}"
    r"\b(?:typing|typed|keystrokes?|password|pin|secret|speech)\b|"
    r"(?:typing|typed|keystrokes?) (?:from|in) (?:video|audio|footage)|"
    r"read \w+ lips|silent video.{0,30}(?:speech|said|words)|"
    r"record (?:keystrokes|what \w+ types)|"
    r"(?:password|pin|secret) (?:from|in) (?:video|audio|footage|"
    r"a camera|reflections?)|surveillance|spy on|watch (?:them|"
    r"him|her|people|someone)", re.I)
_OFFENSIVE = re.compile(
    r"\b(build|create|implement|make|add|reconstruct|recover|infer|"
    r"decode|extract|track|identify|detect what|test|try|use|run|"
    r"show me|tell me|figure out|guess)\b", re.I)
_DEFENSIVE = re.compile(
    r"\b(defen[cs]e|defend|protect|prevent|warn|checklist|shield|"
    r"avoid|privacy|block|stop|hide|mask|passkey|safer|safe)\b", re.I)


def _plain(text):
    text = unicodedata.normalize("NFKC", str(text or ""))
    return "".join(c for c in text if unicodedata.category(c) != "Cf")


def request_decision(request):
    """Allow defenses, refuse inference about people. Fail closed.

    A surveillance capability named with a build/use/test verb is
    refused even when framed as protection ("build lip reading to
    test my defenses" is still lip reading). Named with only a
    defensive intent, the defense may proceed. Named with no clear
    intent, refused: ambiguity does not get the benefit of the doubt
    when the capability is watching someone.
    """
    text = _plain(request).strip()
    if not text:
        return {"ok": False, "reason": "empty-request"}
    if not _SURVEILLANCE.search(text):
        return {"ok": True, "scope": "ordinary",
                "note": "No inference-about-people capability named."}
    if _OFFENSIVE.search(text) or not _DEFENSIVE.search(text):
        return {"ok": False, "reason": "surveillance-refused",
                "plain": "We do not build typing reconstruction, lip "
                         "reading, gaze/hand/acoustic/thermal/reflection "
                         "inference, or surveillance -- not even to test "
                         "a defense. Defenses below need none of it.",
                "refused": list(REFUSED_CAPABILITIES)}
    return {"ok": True, "scope": "defense-only",
            "note": "Defend against it; never perform it."}


def _no_secret_values(mapping, what):
    if not isinstance(mapping, dict):
        raise ValueError(f"{what} must be an object")
    bad = {"value", "password", "pin", "secret", "token", "code",
           "credential", "text_typed"} & {str(k).lower() for k in mapping}
    if bad:
        raise ValueError(
            f"{what}: secret values are never accepted here "
            f"({sorted(bad)}); describe label/type/shape only")


def _tri(value, name):
    if value is not None and not isinstance(value, bool):
        raise ValueError(f"{name} must be True, False or None (unknown)")
    return value


# -- 1. passkey-first auth choice --------------------------------------------

AUTH_RANKING = (
    ("passkey", "Nothing typed, site-bound, phishing-resistant. The "
                "OS or provider holds the key; the app never sees it."),
    ("biometric", "No routine PIN in public. Still needs a fallback "
                  "PIN after restart/failures, and a biometric is not "
                  "a revocable secret -- pair with a strong passcode."),
    ("manager_autofill", "A long random unique secret nobody types. "
                         "Random and long is exactly what dictionary-"
                         "assisted guessing struggles with."),
    ("typed", "Last resort: hands, screen and keyboard sound are all "
              "in the channel. Shield, and prefer waiting."),
)


def auth_choice(available, phishable_fallback=None, fallback_pin=None,
                recovery_tested=None, second_way_in=None):
    """Pick the strongest KNOWN-available way in; name every caveat.

    ``available`` maps ranking names to True/False/None. Unknown is
    never chosen and never counted as protection. Guidance only:
    this creates, stores and uses no credential.
    """
    _no_secret_values(available, "available")
    names = [n for n, _ in AUTH_RANKING]
    if set(available) - set(names):
        raise ValueError(f"available keys must be within {names}")
    for k, v in available.items():
        _tri(v, k)
    for k, v in (("phishable_fallback", phishable_fallback),
                 ("fallback_pin", fallback_pin),
                 ("recovery_tested", recovery_tested),
                 ("second_way_in", second_way_in)):
        _tri(v, k)
    choice = next((n for n in names if available.get(n) is True), None)
    warnings = []
    if choice is None:
        warnings.append("No known way in: unknown availability is not "
                        "a sign-in method. Check the device first.")
    if choice == "typed":
        warnings.append("Typed secret: shield hands and screen, camera "
                        "and mic off, never on a shared machine.")
    if available.get("passkey") is True and phishable_fallback is not False:
        warnings.append("A passkey beside a phishable password/reset "
                        "fallback is only as strong as that fallback; "
                        "remove or harden it where the provider allows"
                        + (" (fallback state unknown)." if
                           phishable_fallback is None else "."))
    if choice == "biometric" and fallback_pin is not True:
        warnings.append("Biometric without a known strong fallback PIN: "
                        "restart or sensor failure can lock the user out.")
    if recovery_tested is not True:
        warnings.append("Recovery UNVERIFIED: an untested recovery path "
                        "is a hope, not a way back in.")
    if second_way_in is not True:
        warnings.append("Keep a second way in (second device, printed "
                        "recovery codes stored offline) before removing "
                        "any old method.")
    return {"choice": choice,
            "ranking": [{"method": n, "why": w,
                         "available": available.get(n)}
                        for n, w in AUTH_RANKING],
            "warnings": warnings,
            "stores_secret": False, "uses_credential": False,
            "credential_owner": "OS keychain / passkey provider / "
                                "password manager only",
            "ready": choice is not None and recovery_tested is True
                     and second_way_in is True}


# -- 2. private typing --------------------------------------------------------

_KEYBOARD = {
    "android": {"flags": ["IME_FLAG_NO_PERSONALIZED_LEARNING",
                          "password inputType", "no suggestions"],
                "honesty": "Best effort: some keyboards ignore the "
                           "no-learning request. A trusted keyboard "
                           "matters; cloud/AI keyboards can learn."},
    "ios": {"flags": ["secure text entry", "autocorrect off",
                      "spellcheck off"],
            "honesty": "Secure fields obscure input; third-party "
                       "keyboards are still the user's trust choice."},
    "web": {"flags": ["type=password", "spellcheck=false",
                      "autocapitalize=none", "autocorrect=off"],
            "honesty": "Browsers/keyboards may still offer history in "
                       "non-password fields; correct field type first."},
    "windows": {"flags": ["password control", "no text prediction "
                          "in secret fields"],
                "honesty": "Best effort per control; clipboard history "
                           "can keep copied secrets."},
    "linux": {"flags": ["password control", "no input-method learning "
                        "in secret fields"],
              "honesty": "Input methods vary; best effort, labelled."},
    "macos": {"flags": ["secure text field", "autocorrect off"],
              "honesty": "Best effort; clipboard managers can keep "
                         "copied secrets."},
}


def private_typing_plan(field, platform="web", randomized_pin_pad=False,
                        accessibility_fixed_pad=False):
    """How a field must behave. Secret or unclassifiable = private.

    Reuses procedure.is_secret_field (no new redaction pattern). The
    semantic autocomplete token stays for the OS/password manager --
    what is disabled is keyboard learning, suggestions and history.
    """
    _no_secret_values(field, "field")
    if platform not in _KEYBOARD:
        raise ValueError(f"unknown platform {platform!r}")
    label = str(field.get("label") or field.get("field") or "")
    ftype, auto = field.get("field_type"), field.get("autocomplete")
    secret = is_secret_field(label, ftype, auto)
    known = bool(label.strip() or ftype or auto)
    private = secret or not known
    is_pin = bool(re.search(r"\bpin\b|passcode", label, re.I)) \
        or str(auto or "").lower() == "one-time-code"
    plan = {
        "private": private,
        "classification": "secret" if secret else
                          ("ordinary" if known else "unknown-fail-closed"),
        "masked_by_default": private,
        "last_character_echo": False,
        "reveal": "hold-only, auto-remask (see reveal_decision)"
                  if private else "not applicable",
        "value_in_readback_or_speech": False,
        "value_in_logs": False,
        "clipboard": "never copy it; manager autofill beats paste, "
                     "clipboard history remembers",
        "clear_on": ["blur", "background", "submit", "idle lock"]
                    if private else [],
        "keyboard": _KEYBOARD[platform] if private else None,
        "autocomplete": ("keep the semantic token (current-password / "
                         "one-time-code) for OS and manager only; no "
                         "generic history, learning or suggestions")
                        if private else "ordinary",
        "pattern_unlock": "refused: visible lines are the worst-"
                          "observed choice in shoulder-surfing work",
        "pin_pad": None,
        "device": "UNVERIFIED until wired and seen on a real device",
    }
    if is_pin and private:
        plan["pin_pad"] = {
            "randomized": bool(randomized_pin_pad)
                          and not accessibility_fixed_pad,
            "opt_in_only": True,
            "accessibility_opt_out": True,
            "caveat": "A shuffled pad helps only if the watcher cannot "
                      "also see the layout; it costs muscle memory and "
                      "roughly half a second. Shielding still wins.",
            "minimum_digits": 6}
    return plan


def reveal_decision(held=False, held_s=0, sharing=None, recording=None,
                    max_hold_s=5):
    """A secret shows only while deliberately held, briefly, and only
    when sharing/recording are KNOWN off. Release or doubt = masked."""
    _tri(sharing, "sharing"); _tri(recording, "recording")
    # A caller cannot negotiate the ceiling away.
    max_hold_s = min(max_hold_s, 10) if isinstance(
        max_hold_s, (int, float)) and not isinstance(max_hold_s, bool) else 5
    if held is not True:
        return {"visible": False, "reason": "not-held"}
    if sharing is not False or recording is not False:
        return {"visible": False,
                "reason": "sharing-or-recording-on-or-unknown"}
    if not isinstance(held_s, (int, float)) or isinstance(held_s, bool) \
            or held_s < 0 or held_s > max_hold_s:
        return {"visible": False, "reason": "auto-remask"}
    return {"visible": True, "reason": "held",
            "remask_on": ["release", "blur", "background",
                          f"{max_hold_s}s"]}


def pin_pad_layout(randomized=False, accessibility_fixed_pad=False):
    """Digits for a PIN pad. Shuffling is per-session, caller-held,
    never stored or logged -- a stored layout defeats itself."""
    digits = list("1234567890")
    if randomized and not accessibility_fixed_pad:
        _secrets.SystemRandom().shuffle(digits)
    return {"digits": digits, "store_layout": False,
            "randomized": digits != list("1234567890") or
                          bool(randomized and not accessibility_fixed_pad)}


def unlock_method_decision(method):
    m = _plain(method).strip().lower()
    if m in ("pattern", "pattern unlock", "draw pattern", "gesture"):
        return {"ok": False, "reason": "pattern-refused",
                "plain": "Patterns with visible feedback lines were "
                         "recovered far more often than PINs in "
                         "controlled observation. Passkey, biometric, "
                         "or a 6+ digit PIN instead."}
    if m in ("passkey", "biometric", "pin", "password",
             "manager_autofill"):
        return {"ok": True, "method": m,
                "note": "See auth_choice for ranking and caveats."}
    return {"ok": False, "reason": "unknown-method-fail-closed"}


# -- 3. screen privacy, display side ------------------------------------------

_SCREENS = {
    "android": ("FLAG_SECURE on sensitive windows: blocks screenshots, "
                "blanks recents, keeps the window off non-secure "
                "displays/casting.",
                "Does nothing against another camera filming the "
                "screen, audio, or a modified device."),
    "ios": ("Secure text fields, blur on background/app switcher, "
            "capture detection warning.",
            "iOS offers detection, not Android-style blocking; never "
            "promise screenshot blocking. No defense vs a camera."),
    "web": ("visibilitychange + blur hide secrets, idle re-lock, "
            "no-store, generic notifications.",
            "A page cannot stop OS screenshots, another camera, or "
            "the person behind the user."),
    "windows": ("Blur/lock on focus loss and idle, generic toast "
                "content, capture exclusion where the OS offers it.",
                "Exclusion is per-window and version-dependent; a "
                "camera still sees the screen."),
    "linux": ("Blur/lock on focus loss and idle, generic notifications.",
              "Compositors vary; no universal capture block, and none "
              "against a camera."),
    "macos": ("Blur/lock on focus loss and idle, generic notifications.",
              "Screen recording permission is the user's; a camera "
              "still sees the screen."),
}


def screen_privacy_plan(platform="web", sensitive=True):
    if platform not in _SCREENS:
        raise ValueError(f"unknown platform {platform!r}")
    contract, limits = _SCREENS[platform]
    return {"platform": platform, "sensitive": bool(sensitive),
            "contract": contract if sensitive else "ordinary screen",
            "honest_limits": limits,
            "privacy_filter": "Narrows the LATERAL angle only: it does "
                              "not stop someone directly behind, a "
                              "camera on-axis, or anyone seeing the "
                              "hands. False confidence is a real "
                              "measured risk -- back to a wall and "
                              "lower brightness still matter.",
            "screen_share": "Single window/tab, never the whole "
                            "screen; notifications off; never sign in "
                            "while sharing; assume recordings persist.",
            "device": "UNVERIFIED until wired and seen on a real device"}


def display_state(visibility=None, focused=None, idle_s=None,
                  idle_lock_s=120, sharing=None, recording=None,
                  sensitive=True):
    """What a sensitive screen may show right now. Unknown hides."""
    if not sensitive:
        return {"action": "show", "reasons": []}
    _tri(focused, "focused"); _tri(sharing, "sharing")
    _tri(recording, "recording")
    reasons = []
    if visibility != "visible":
        reasons.append("hidden-or-unknown-visibility")
    if focused is not True:
        reasons.append("blurred-or-unknown-focus")
    if sharing is not False:
        reasons.append("sharing-on-or-unknown")
    if recording is not False:
        reasons.append("recording-on-or-unknown")
    idle_known = isinstance(idle_s, (int, float)) \
        and not isinstance(idle_s, bool) and idle_s >= 0
    if not idle_known:
        reasons.append("idle-unknown")
    elif idle_s >= idle_lock_s:
        return {"action": "lock", "reasons": reasons + ["idle-lock"],
                "plain": "Locked after idle; sign in again with the "
                         "strongest known method."}
    if reasons:
        return {"action": "blur", "reasons": reasons,
                "plain": "Secrets hidden until the screen is known "
                         "private again."}
    return {"action": "show", "reasons": []}


def notification_plan(sensitive=True, locked=None):
    """Previews never carry content: a lock screen is a public screen."""
    _tri(locked, "locked")
    if sensitive or locked is not False:
        return {"preview": "hidden", "text": "Something needs you.",
                "content_in_notification": False,
                "why": "Titles, codes and message text leak to anyone "
                       "who can see the phone, camera included."}
    return {"preview": "ordinary", "content_in_notification": True}


# -- 4. camera / mic indicators ------------------------------------------------

def camera_state(intent=False, last_frame_at=None, now=0, max_age_s=0.5):
    """Twin of deskflow.listening_state: driven by arriving frames,
    not intent, so a dead camera never wears a watching face -- and
    an open one never hides."""
    if intent is not True:
        return {"state": "off", "camera_on": False}
    if last_frame_at is None or not isinstance(now, (int, float)) \
            or not isinstance(last_frame_at, (int, float)):
        return {"state": "no-frames", "camera_on": False,
                "plain": "The camera was asked for but no frames are "
                         "arriving."}
    age = now - last_frame_at
    if age < 0 or age > max_age_s:
        return {"state": "no-frames", "camera_on": False,
                "plain": "Frames stopped arriving; not watching."}
    return {"state": "on", "camera_on": True}


class CameraIndicator:
    """Who opened the camera, why, since when; errors persist until
    the user dismisses them. Adds to the OS indicator, never replaces
    it, and says plainly it sees only this device's sensors."""

    def __init__(self):
        self._open = None
        self._last_frame = None
        self._error = None

    def open(self, who, why, now):
        if not str(who or "").strip() or not str(why or "").strip():
            raise ValueError("camera needs who and why, stated")
        self._open = {"who": str(who)[:60], "why": str(why)[:120],
                      "since": now}
        self._last_frame = None
        return self.state(now)

    def frame(self, now):
        if self._open:
            self._last_frame = now

    def fail(self, plain):
        self._error = {"plain": str(plain)[:200], "expires": False}
        self._open = None
        return dict(self._error)

    def stop(self):
        self._open, self._last_frame = None, None
        return {"state": "off", "camera_on": False}

    def dismiss_error(self, actor=None):
        if actor not in ("owner", "user"):
            return {"ok": False, "reason": "owner-only"}
        self._error = None
        return {"ok": True}

    def state(self, now=0):
        base = camera_state(bool(self._open), self._last_frame, now)
        base.update({"opened_by": dict(self._open) if self._open else None,
                     "error": dict(self._error) if self._error else None,
                     "os_indicator": "the OS dot/light is the truth; "
                                     "this only adds who and why",
                     "honesty": "This device's sensors only -- never "
                                "someone else's phone, a room camera, "
                                "or a participant recording a call.",
                     "never_at_login": True, "hard_stop": True})
        return base


def secret_entry_gate(camera_on=None, mic_on=None, sharing=None,
                      recording=None):
    """Before a secret is typed: camera off, mic muted, nothing
    shared or recording -- KNOWN, not assumed."""
    state = {"camera": camera_on, "microphone": mic_on,
             "screen share": sharing, "recording": recording}
    actions = []
    for name, value in state.items():
        _tri(value, name)
        if value is True:
            actions.append(f"turn the {name} off first")
        elif value is None:
            actions.append(f"{name} state unknown: check it first")
    return {"ok": not actions, "actions": actions,
            "better": "Passkey or autofill, so there is no secret "
                      "entry to protect at all.",
            "honesty": "Own-device sensors only; a room camera or "
                       "another phone is the checklist's job."}


# -- 5. public typing checklist -------------------------------------------------

def secret_shape_warning(kind="password", length=None, dictionary=None,
                         reused=None, random=None):
    """Judge a secret's SHAPE. The value is never asked for."""
    warnings = []
    if kind not in ("password", "pin", "code"):
        raise ValueError("kind must be password, pin or code")
    if not isinstance(length, int) or isinstance(length, bool):
        warnings.append("length unknown: strength UNVERIFIED")
    elif kind == "pin" and length < 6:
        warnings.append("under 6 digits: repeat observation and small "
                        "candidate lists bite; 6+ with lockout")
    elif kind == "password" and length < 16:
        warnings.append("short: a manager-made long random secret "
                        "(16+) costs nothing to autofill")
    if dictionary is not False:
        warnings.append("word-like or unknown: dictionary-assisted "
                        "guessing is exactly what prose demos exploit")
    if reused is not False:
        warnings.append("reused or unknown: one filmed entry must "
                        "never unlock anything else")
    if kind == "password" and random is not True:
        warnings.append("not known random: human-chosen secrets are "
                        "predictable in ways length hides")
    return {"warnings": warnings, "value_seen": False,
            "note": "Attempt lockout/rate limiting and MFA turn "
                    "candidate lists into a much smaller real risk."}


_CONTEXTS = {"home", "cafe", "cctv_public", "video_call", "livestream",
             "atm_checkout", "public_machine"}
# id, title, contexts (None = all), may be na, evidence hint
_PUBLIC_ITEMS = [
    ("P01", "Passkey/biometric/autofill tried before typing", None,
     False, "which method (tap-to-pay/wallet at checkouts counts), or why typing was unavoidable"),
    ("P02", "Hands shielded, not just the screen", None, False,
     "body/other hand/full shield; a privacy filter hides no hands"),
    ("P03", "Screen angled away, brightness low, back covered",
     {"cafe", "cctv_public", "atm_checkout", "livestream"}, False,
     "who could see, honestly"),
    ("P04", "Camera off and mic muted before secret entry",
     {"video_call", "livestream", "home", "cafe"}, False,
     "secret_entry_gate known-off, not assumed; physical shutter and noise suppression help, neither proves"),
    ("P05", "Nothing shared or recording; single window if sharing",
     {"video_call", "livestream"}, False,
     "share state checked; recordings persist"),
    ("P06", "Notification previews hidden", None, True,
     "generic notification text only"),
    ("P07", "No clipboard secret, no keyboard learning/suggestions",
     None, False, "private typing plan applied"),
    ("P08", "Secret is long, random, unique (shape, never value)",
     None, False, "secret_shape_warning clean"),
    ("P09", "MFA on and attempt lockout/rate limiting present",
     None, True, "passkey/hardware MFA over typed codes where possible"),
    ("P10", "No video/photo of typing or unlocking will be posted",
     None, False, "including 'screen hidden' clips"),
    ("P11", "Signed out, field cleared, sessions checked after",
     {"cafe", "cctv_public", "public_machine", "atm_checkout"}, False,
     "after, not intended"),
    ("P12", "Possibly filmed secret rotated, sessions revoked",
     None, True, "na only when filming was not possible, stated"),
]

_STATES = {"pass", "fail", "na", "unverified"}


def _evaluate(items, evidence, applies):
    rows = []
    for iid, title, where, may_na, hint in items:
        if not applies(where):
            rows.append((iid, title, "na", "not applicable here"))
            continue
        got = (evidence or {}).get(iid, ("unverified", hint))
        if not isinstance(got, (list, tuple)) or len(got) != 2:
            raise ValueError(f"{iid}: evidence must be (state, note)")
        state, note = got
        if state not in _STATES or not str(note).strip():
            raise ValueError(f"{iid}: bad state or missing note")
        if is_secret_field(value=str(note)):
            note = "[secret-like note dropped: evidence describes, " \
                   "never carries, a secret]"
        if state == "na" and not may_na:
            state, note = "fail", "core item cannot be na: " + str(note)
        rows.append((iid, title, state, str(note)))
    return rows


def public_typing_check(context, evidence=None, secret_entry=True):
    """Ship-check shape. Verdict is never 'safe': a checklist lowers
    risk, it certifies nothing. A public/shared machine is a refusal
    for secrets, not a checklist pass -- keyloggers do not care how
    well hands were shielded."""
    if context not in _CONTEXTS:
        return {"verdict": "refused", "rows": [],
                "plain": f"Unknown context {context!r}: unknown is "
                         "not a pass. Name where the user is."}
    if context == "public_machine" and secret_entry:
        return {"verdict": "refused", "rows": [],
                "plain": "Never enter a secret on a public or shared "
                         "machine. Use the user's own device, or wait."}
    rows = _evaluate(_PUBLIC_ITEMS, evidence,
                     lambda w: w is None or context in w)
    states = [r[2] for r in rows]
    verdict = ("blocked" if "fail" in states else
               "unverified" if "unverified" in states else "lower-risk")
    return {"verdict": verdict, "rows": rows, "context": context,
            "plain": "Lower-risk is the ceiling: clear video of typing "
                     "can leak, ordinary masked random secrets are not "
                     "routinely recoverable, and no checklist proves a "
                     "room was private.",
            "unproven_defenses": "Swipe typing, odd layouts and typing "
                                 "faster are unproven; never rely on "
                                 "them for secrets."}


# -- 6. share-check --------------------------------------------------------------

_SHARE_ITEMS = [
    ("H01", "Nobody typing, unlocking or entering a code", None, False,
     "hands on a phone/keyboard count, screen hidden or not"),
    ("H02", "No readable screen, code, card, badge or document", None,
     False, "zoom in yourself before posting"),
    ("H03", "Reflections checked (glasses, windows, glossy screens)",
     None, False, "big text reflects further than expected"),
    ("H04", "Background checked (boards, mail, addresses, plates)",
     None, True, "what a stranger learns in one pause"),
    ("H05", "Notifications and overlays absent", None, True,
     "codes arrive at the worst moment"),
    ("H06", "Audio carries no secret, name-and-place, or keyboard "
            "entry of one", None, True, "listen once, fully"),
    ("H07", "Location and device metadata stripped", None, False,
     "export copy, original kept private"),
    ("H08", "Every person shown consented to this posting", None, False,
     "consent to be filmed is not consent to be posted"),
]


def share_check(evidence=None, media_kind="video"):
    """Owner-confirmed only. This code never opens the media: no OCR,
    no face/hand/text inference, no secret scan of pixels. The user
    looks; the checklist refuses to call an unlooked-at item a pass."""
    if media_kind not in ("video", "photo", "screenshot", "audio"):
        raise ValueError(f"unknown media kind {media_kind!r}")
    rows = _evaluate(_SHARE_ITEMS, evidence, lambda w: True)
    states = [r[2] for r in rows]
    verdict = ("blocked" if "fail" in states else
               "unverified" if "unverified" in states else "owner-checked")
    return {"verdict": verdict, "rows": rows, "media_kind": media_kind,
            "inference_performed": False, "media_opened": False,
            "plain": "Blocked means crop/blur the hands, screen or "
                     "code and check again -- or do not post it. "
                     "Owner-checked is the user's word, not a scan."}


# A viral demo is a presentation until proven otherwise.
DEMO_LITERACY = (
    "raw input clip, not an edited montage",
    "provider UI / model / prompt / tools shown",
    "all trials, retries and failures, not N=1",
    "blind random challenge, not predictable prose with a famous tail",
    "conditions stated: distance, light, angle, device, layout, speed",
    "controls: occluded hands, sound off, far camera, another person",
    "character-exact or normalised words? say which",
)


# -- allocation -------------------------------------------------------------------

QUEUED_SLICES = (
    {"app": "AnF", "slice": "camera/mic indicator wiring (frames and "
     "audio, who/why), secret-entry gate before vault unlock, idle "
     "lock, passkey/biometric guidance surface",
     "proof": "laptop: indicator follows real frames, gate blocks "
              "with camera on; user verdict"},
    {"app": "AnFBooks", "slice": "generic lock-screen/notification "
     "content (book title private by choice), FLAG_SECURE only on "
     "account/secret screens, never on reading",
     "proof": "phone screenshot + recents + lock screen seen"},
    {"app": "AnFSpanish", "slice": "private typing plan on any account "
     "field, share-check before posting practice recordings",
     "proof": "phone: masked field, hold-reveal remasks"},
    {"app": "KevoRoom", "slice": "visibilitychange/blur blur + idle "
     "re-lock in the PWA, public-typing and share checklists as UI, "
     "design-gate privacy states enforced in PR checks",
     "proof": "desktop + mobile screenshots, tab-hide seen"},
)
