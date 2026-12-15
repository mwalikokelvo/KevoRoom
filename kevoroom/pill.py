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

from .hands_free import parse_spoken_command
from .lanes import APPROVAL_CLASS, LaneBoard

STATES = ("idle", "listening", "safety-check", "acting", "confirm")
LABELS = {"idle": "Talk or type", "listening": "Listening",
          "safety-check": "Checking for safety", "acting": "Acting",
          "confirm": "Needs your approval"}
_ACTION_WORDS = (
    ("send", r"send|email|message|post"),
    ("pay", r"pay|buy|order|purchase|checkout"),
    ("delete", r"delete|remove|erase"),
    ("release", r"release|publish|merge|deploy"),
    ("spend", r"spend"),
)
_BACKGROUND_RE = re.compile(r"\b(build|compile|test|render|export)\b", re.I)


def classify_action(title):
    for action, words in _ACTION_WORDS:
        if re.search(rf"\b({words})\b", title, re.I):
            return action
    return "read"


class PillBoard:
    def __init__(self):
        self.board = LaneBoard()
        self.state = "idle"
        self.mode = "push_to_talk"
        self.consent = False
        self._seq = 0
        self._current = None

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
        if self.state == "listening":
            self._sync()
        return self.snapshot()

    # -- command flow --------------------------------------------------
    def submit(self, title, kind=None, action=None):
        title = " ".join(str(title or "").split())
        if not title:
            raise ValueError("empty command")
        if parse_spoken_command(title)["kind"] == "refused":
            raise ValueError("secret-like text refused; nothing posted")
        if self.state in ("safety-check", "confirm"):
            raise ValueError(f"finish the {self.state} step first, or stop")
        if self.state == "acting":  # barge-in: foreground yields, bg runs on
            for lane in self.board.snapshot()["lanes"]:
                if lane["kind"] == "foreground" and lane["status"] == "running":
                    self.board.stop(lane["id"])
        self._seq += 1
        lane_id = f"lane-{self._seq}"
        kind = kind or ("background" if _BACKGROUND_RE.search(title)
                        else "foreground")
        self.board.add(lane_id, title, kind, action or classify_action(title))
        self.board.start(lane_id)  # queued -> checking_safety, never unchecked
        self._current = lane_id
        self.state = "safety-check"
        return self.snapshot()

    def safety_check(self):
        if self.state != "safety-check" or not self._current:
            raise ValueError("no safety check in progress")
        lane = self._lane(self._current)
        ok = lane["action"] not in APPROVAL_CLASS
        self.board.safety_result(
            self._current, ok,
            "" if ok else f"{lane['action']} needs your approval")
        self.state = "acting" if ok else "confirm"
        return self.snapshot()

    def confirm(self, approve=True):
        if not isinstance(approve, bool):
            raise ValueError("approve must be a boolean")
        if self.state != "confirm" or not self._current:
            raise ValueError("nothing waiting for confirmation")
        if approve:
            self.board.approve(self._current)
        else:
            self.board.stop(self._current)
        self._current = None
        self._sync()
        return self.snapshot()

    def finish_lane(self, lane_id, ok=True):
        self.board.finish(lane_id, bool(ok))
        self._sync()
        return self.snapshot()

    def stop_lane(self, lane_id):
        self.board.stop(lane_id)
        if lane_id == self._current:
            self._current = None
        self._sync()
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
        else:
            self.state = "idle"

    def snapshot(self):
        snap = self.board.snapshot()
        text = snap["pill"]
        if self.state == "listening" and text == "Talk or type":
            text = "Listening\u2026 talk or type"
        return {"state": self.state, "label": LABELS[self.state],
                "pill": text, "lanes": snap["lanes"],
                "mode": self.mode, "consent": self.consent,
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


def submit(room, actor, title, kind=None, action=None):
    return _board(room, actor).submit(title, kind, action)


def safety_check(room, actor):
    return _board(room, actor).safety_check()


def confirm(room, actor, approve=True):
    return _board(room, actor).confirm(approve)


def finish_lane(room, actor, lane_id, ok=True):
    return _board(room, actor).finish_lane(lane_id, ok)


def stop_lane(room, actor, lane_id):
    return _board(room, actor).stop_lane(lane_id)


def kill(room, actor):
    return _board(room, actor).kill()
