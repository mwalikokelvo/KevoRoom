"""Listening pill + parallel lanes UI wiring (Skydive slice 1).

State machine over lanes.LaneBoard: idle / listening / safety-check /
acting / confirm, one surface for voice and typed fallback, kill
switch always available. Push-to-talk is the default; always-listen
needs explicit consent and is never the stored default. Nothing is
recorded in idle (``recording`` is True only in listening), approval
class actions (send/pay/delete/release/spend) park in confirm, and a
barge-in submit stops the foreground lane while background lanes keep
running. In-memory per room process; AnF owns real ears/voice, this
is the room-side status surface. Owner only.
"""

from __future__ import annotations

import re
import time

from .hands_free import parse_spoken_command
from .lanes import APPROVAL_CLASS, LaneBoard
from .numbered import NumberedControls

STATES = ("idle", "listening", "safety-check", "acting", "confirm", "planned")
# Action modes (Freefall harvest Dec 16, 2026; original code):
# dry-run plans and acts on nothing (default), guide explains/points
# and never acts, background acts without moving the pointer, drive
# uses the real pointer and needs explicit enable + user takeover.
ACTION_MODES = ("dry-run", "guide", "background", "drive")
CONFIRM_COUNTDOWN_S = 30
LABELS = {"idle": "Talk or type", "listening": "Listening",
          "safety-check": "Checking for safety", "acting": "Acting",
          "confirm": "Needs your approval", "planned": "Planned, not acting"}
_ACTION_WORDS = (
    ("send", r"send\w*|sent|text\w*|repl\w+|forward\w*|e?mail\w*|messag\w*|post\w*"),
    ("pay", r"pay\w*|paid|buy\w*|bought|order\w*|purchas\w*|checkout|"
            r"transfer\w*|wir\w*|donat\w*|subscrib\w*|book\w*|checking out"),
    ("delete", r"delet\w*|remov\w*|eras\w*|wip\w*|trash\w*|purg\w*"),
    ("release", r"releas\w*|publish\w*|merg\w*|deploy\w*|ship\w*|"
                r"launch\w*|push\w*"),
    ("spend", r"spend\w*|spent"),
)
_READ_FIRST = re.compile(
    r"^(read|check|show|open|list|what|how|play|build|test)\b", re.I)
_BARE_SECRET_RE = re.compile(
    r"\b(pin|otp|code|one[- ]time code|verification code)\b[^0-9]{0,12}\d"
    r"|\b(pin|otp|code)\d+\b|\b\d{4,8}\b[^.]{0,20}\b(pin|otp|code)\b"
    r"|\b(?:\d[ -]?){13,19}\b", re.I)
_BACKGROUND_RE = re.compile(r"^(build|compile|test|render|export)\b", re.I)


def classify_action(title):
    hits = [action for action, words in _ACTION_WORDS
            if re.search(rf"\b({words})\b", title, re.I)]
    if not hits:
        return "read"
    # Single read-first clause: approval word is a noun ("read the
    # email", "check my payment", "build the release notes"). A second
    # clause ("read the draft and send it") still parks in confirm.
    if _READ_FIRST.search(title) and not re.search(
            r"\b(and|then)\b", title, re.I):
        return "read"
    return hits[0]


class PillBoard:
    def __init__(self, now=time.monotonic):
        self.board = LaneBoard()
        self.state = "idle"
        self.mode = "push_to_talk"
        self.action_mode = "dry-run"
        self.consent = False
        self._seq = 0
        self._current = None
        self._now = now
        self._steps = []
        self._steps_lane = None
        self._confirm_deadline = None
        self._mode_detail = ""
        # Numbered badges + approval/name-sharing settings (OpenSky
        # harvest, OPENSKY.md); names never enter the snapshot.
        self.numbered = NumberedControls(now=now)

    def set_action_mode(self, mode, allow_drive=False):
        if mode not in ACTION_MODES:
            raise ValueError(f"bad action mode: {mode}")
        if mode == "drive" and allow_drive is not True:
            raise ValueError("drive mode needs explicit enable")
        if self.state != "idle" or any(
                l["status"] not in ("done", "failed", "stopped")
                for l in self.board.snapshot()["lanes"]):
            raise ValueError("switch action mode only while idle")
        self.action_mode = mode
        return self.snapshot()

    @property
    def _acts(self):
        return self.action_mode in ("background", "drive")

    # -- listening ---------------------------------------------------
    def listen(self, mode="push_to_talk", consent=False):
        if mode not in ("push_to_talk", "always"):
            raise ValueError(f"bad listening mode: {mode}")
        if mode == "always" and consent is not True:
            raise ValueError("always-listen needs explicit consent")
        if self.state in ("safety-check", "confirm"):
            raise ValueError(f"cannot listen while {self.state}")
        self.mode, self.consent = mode, bool(consent)
        self.state = "listening"
        return self.snapshot()

    def stop_listening(self):
        self.mode, self.consent = "push_to_talk", False
        if self.state == "listening":
            self._sync()
        return self.snapshot()

    # -- command flow --------------------------------------------------
    def submit(self, title, kind=None, action=None, steps=None):
        title = " ".join(str(title or "").split())
        if not title:
            raise ValueError("empty command")
        parsed = parse_spoken_command(title)
        if parsed["kind"] == "refused" or _BARE_SECRET_RE.search(title):
            raise ValueError(
                f"refused ({parsed.get('reason', 'secret_like_text')}); "
                "nothing posted or stored")
        if self.state in ("safety-check", "confirm"):
            raise ValueError(f"finish the {self.state} step first, or stop")
        # Validate before mutating: explicit action/kind may only upgrade
        # into the approval class / background, never downgrade past it.
        if kind is not None and kind not in ("foreground", "background"):
            raise ValueError(f"bad lane kind: {kind}")
        if action is not None and not isinstance(action, str):
            raise ValueError("action must be a string")
        classified = classify_action(title)
        explicit = (action or "").strip().lower()
        effective = classified if classified in APPROVAL_CLASS else (
            explicit if explicit in APPROVAL_CLASS else classified)
        derived_kind = ("background" if _BACKGROUND_RE.search(title)
                        else "foreground")
        kind = derived_kind if kind == "background" and \
            derived_kind == "foreground" else (kind or derived_kind)
        if steps is None:
            steps = []
        if not isinstance(steps, list) or len(steps) > 20 or not all(
                isinstance(x, str) and 0 < len(x.strip()) <= 120
                and not _BARE_SECRET_RE.search(x)
                and parse_spoken_command(x)["kind"] != "refused"
                for x in steps):
            raise ValueError("steps must be a list of up to 20 short strings")
        clean_steps = [{"title": " ".join(x.split()), "status": "pending",
                        "duration_s": None, "_t0": None} for x in steps]
        # Barge-in from lane state, not pill state: listening must not
        # mask a running foreground lane.
        for lane in self.board.snapshot()["lanes"]:
            if lane["kind"] == "foreground" and lane["status"] in (
                    "running", "planned"):
                self.board.stop(lane["id"])
        self.mode, self.consent = "push_to_talk", False
        self._seq += 1
        lane_id = f"lane-{self._seq}"
        self._steps, self._mode_detail = clean_steps, ""
        self._steps_lane = lane_id
        self.board.add(lane_id, title, kind, effective)
        self.board.start(lane_id)  # queued -> checking_safety, never unchecked
        self._current = lane_id
        self.state = "safety-check"
        return self.snapshot()

    def safety_check(self):
        if self.state != "safety-check" or not self._current:
            raise ValueError("no safety check in progress")
        lane = self._lane(self._current)
        if not self._acts:  # dry-run/guide: plan only, nothing to approve
            self._mode_detail = (f"{self.action_mode}: would "
                                 f"{lane['action']}, acts on nothing")
            self.board.plan(self._current, self._mode_detail)
            self.state = "planned"
            return self.snapshot()
        step_hits = [classify_action(st["title"]) for st in self._steps]
        step_hits = [a for a in step_hits if a in APPROVAL_CLASS]
        ok = lane["action"] not in APPROVAL_CLASS and not step_hits
        why = lane["action"] if lane["action"] in APPROVAL_CLASS else (
            step_hits[0] if step_hits else "")
        self.board.safety_result(
            self._current, ok,
            "" if ok else f"{why} needs your approval")
        self.state = "acting" if ok else "confirm"
        self._confirm_deadline = (None if ok else
                                  self._now() + CONFIRM_COUNTDOWN_S)
        return self.snapshot()

    def tick(self):
        """Countdown expiry stops the parked lane; never auto-approves."""
        if (self.state == "confirm" and self._confirm_deadline is not None
                and self._now() >= self._confirm_deadline and self._current):
            self.board.stop(self._current)
            if self._steps_lane == self._current:
                self._steps, self._steps_lane = [], None
            self._current = self._confirm_deadline = None
            self._sync()
        return self.snapshot()

    def user_takeover(self):
        """User touched mouse/keyboard: drive/dry-run foreground stops,
        background lanes keep running (pointer never theirs)."""
        stopped = []
        if self.action_mode in ("drive", "dry-run", "guide"):
            for lane in self.board.snapshot()["lanes"]:
                if lane["kind"] == "foreground" and lane["status"] not in (
                        "done", "failed", "stopped"):
                    self.board.stop(lane["id"]); stopped.append(lane["id"])
                    if lane["id"] == self._current:
                        self._current = None
            if stopped:
                self._confirm_deadline = None
                self._steps, self._steps_lane = [], None
            self._sync()
        return {**self.snapshot(), "stopped": stopped}

    # -- step timings --------------------------------------------------
    def start_step(self, index):
        self._require_step_owner()
        step = self._step(index)
        if any(st["status"] in ("pending", "running")
               for st in self._steps[:index]):
            raise ValueError("steps run in order")
        if step["status"] != "pending":
            raise ValueError("step not pending")
        if any(s["status"] == "running" for s in self._steps):
            raise ValueError("a step is already running")
        step["status"], step["_t0"] = "running", self._now()
        return self.snapshot()

    def finish_step(self, index, ok=None):
        if not isinstance(ok, bool):
            raise ValueError("ok must be a boolean")
        self._require_step_owner()
        step = self._step(index)
        if step["status"] != "running":
            raise ValueError("step not running")
        step["duration_s"] = round(self._now() - step["_t0"], 3)
        step["status"], step["_t0"] = ("done" if ok else "failed"), None
        return self.snapshot()

    def _require_step_owner(self):
        lanes = {l["id"]: l for l in self.board.snapshot()["lanes"]}
        owner = lanes.get(self._steps_lane or "")
        if not owner or owner["status"] not in ("running", "planned"):
            raise ValueError("steps need their lane running or planned")

    def _step(self, index):
        if not isinstance(index, int) or isinstance(index, bool) \
                or not 0 <= index < len(self._steps):
            raise ValueError("bad step index")
        return self._steps[index]

    def confirm(self, approve=None):
        if not isinstance(approve, bool):
            raise ValueError("approve must be a boolean")
        if self.state != "confirm" or not self._current:
            raise ValueError("nothing waiting for confirmation")
        if (self._confirm_deadline is not None
                and self._now() >= self._confirm_deadline):
            self.tick()
            raise ValueError("confirmation expired; nothing was approved")
        self._confirm_deadline = None
        if approve:
            self.board.approve(self._current)
        else:
            self.board.stop(self._current)
            if self._steps_lane == self._current:
                self._steps, self._steps_lane = [], None
        self._current = None
        self._sync()
        return self.snapshot()

    def finish_lane(self, lane_id, ok=None):
        if not isinstance(ok, bool):
            raise ValueError("ok must be a boolean")
        self.board.finish(lane_id, ok)
        if self._steps_lane == lane_id:
            self._steps, self._steps_lane = [], None
        self._sync()
        return self.snapshot()

    def stop_lane(self, lane_id):
        self.board.stop(lane_id)
        if self._steps_lane == lane_id:
            self._steps, self._steps_lane = [], None
        if lane_id == self._current:
            self._current = None
        self._sync()
        return self.snapshot()

    # -- numbered controls + provider safety ---------------------------
    def register_numbered(self, window_id, controls):
        self.numbered.register(window_id, controls)
        return self.snapshot()

    def select_numbered(self, number, actor="owner"):
        return self.numbered.select(number, actor)

    def hide_numbered(self):
        self.numbered.hide()
        return self.snapshot()

    def set_approval_mode(self, mode, actor="owner"):
        self.numbered.settings.set_approval_mode(mode, actor)
        return self.snapshot()

    def set_share_names(self, share, actor="owner"):
        self.numbered.settings.set_share_names(share, actor)
        return self.snapshot()

    def provider_changed(self, provider, actor="system"):
        # Consent never carries across providers: approval resets to
        # ask-sensitive, name sharing off, badges cleared.
        self.numbered.provider_changed(provider, actor)
        return self.snapshot()

    def kill(self):
        """Kill switch: stop every live lane, back to idle, consent reset."""
        stopped = []
        for lane in self.board.snapshot()["lanes"]:
            if lane["status"] not in ("done", "failed", "stopped"):
                self.board.stop(lane["id"])
                stopped.append(lane["id"])
        self.state, self.mode, self.consent, self._current = (
            "idle", "push_to_talk", False, None)
        self._confirm_deadline = None
        self.action_mode, self._steps, self._steps_lane, self._mode_detail = "dry-run", [], None, ""
        self.numbered.stop()
        self.numbered.settings.provider_changed(
            self.numbered.settings.provider)
        return {**self.snapshot(), "stopped": stopped}

    # -- snapshot --------------------------------------------------------
    def _lane(self, lane_id):
        return next(l for l in self.board.snapshot()["lanes"]
                    if l["id"] == lane_id)

    def _sync(self):
        lanes = self.board.snapshot()["lanes"]
        if any(l["status"] == "waiting_approval" for l in lanes):
            self.state = "confirm"
        elif any(l["status"] == "checking_safety" for l in lanes):
            self.state = "safety-check"
        elif any(l["status"] == "running" for l in lanes):
            self.state = "acting"
        elif any(l["status"] == "planned" for l in lanes):
            self.state = "planned"
        else:
            self.state = "idle"
            self.mode, self.consent = "push_to_talk", False

    def snapshot(self):
        snap = self.board.snapshot()
        text = snap["pill"]
        if self.state == "listening" and text == "Talk or type":
            text = "Listening\u2026 talk or type"
        remaining = None
        if self.state == "confirm" and self._confirm_deadline is not None:
            remaining = max(0, round(self._confirm_deadline - self._now(), 1))
        return {"state": self.state, "label": LABELS[self.state],
                "pill": text, "lanes": snap["lanes"],
                "mode": self.mode, "consent": self.consent,
                "action_mode": self.action_mode, "acts": self._acts,
                "pointer_moves": self.action_mode == "drive",
                "confirm_countdown_s": remaining,
                "mode_detail": self._mode_detail,
                "steps": [{k: v for k, v in st.items() if k != "_t0"}
                          for st in self._steps],
                "approval_mode": self.numbered.settings.approval_mode,
                "share_names": self.numbered.settings.share_names,
                "numbered": {"count": self.numbered.snapshot()["count"],
                             "expires_in_s":
                                 self.numbered.snapshot()["expires_in_s"]},
                "recording": self.state == "listening",
                "typed_fallback": True, "kill_switch": True}


def _board(room, actor):
    room._require_owner(actor)
    board = getattr(room, "_pill_board", None)
    if board is None:
        board = room._pill_board = PillBoard()
    return board


def snapshot(room, actor):
    return _board(room, actor).snapshot()


def listen(room, actor, mode="push_to_talk", consent=False):
    return _board(room, actor).listen(mode, consent)


def stop_listening(room, actor):
    return _board(room, actor).stop_listening()


def submit(room, actor, title, kind=None, action=None, steps=None):
    return _board(room, actor).submit(title, kind, action, steps)


def set_action_mode(room, actor, mode, allow_drive=False):
    return _board(room, actor).set_action_mode(mode, allow_drive)


def tick(room, actor):
    return _board(room, actor).tick()


def user_takeover(room, actor):
    return _board(room, actor).user_takeover()


def start_step(room, actor, index):
    return _board(room, actor).start_step(index)


def finish_step(room, actor, index, ok=None):
    return _board(room, actor).finish_step(index, ok)


def safety_check(room, actor):
    return _board(room, actor).safety_check()


def confirm(room, actor, approve=None):
    return _board(room, actor).confirm(approve)


def finish_lane(room, actor, lane_id, ok=None):
    return _board(room, actor).finish_lane(lane_id, ok)


def stop_lane(room, actor, lane_id):
    return _board(room, actor).stop_lane(lane_id)


def kill(room, actor):
    return _board(room, actor).kill()


def register_numbered(room, actor, window_id, controls):
    return _board(room, actor).register_numbered(window_id, controls)


def select_numbered(room, actor, number):
    return _board(room, actor).select_numbered(number)


def hide_numbered(room, actor):
    return _board(room, actor).hide_numbered()


def set_approval_mode(room, actor, mode):
    return _board(room, actor).set_approval_mode(mode)


def set_share_names(room, actor, share):
    return _board(room, actor).set_share_names(share)


def provider_changed(room, actor, provider):
    return _board(room, actor).provider_changed(provider)
