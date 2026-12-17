"""Parallel task lanes — visible status, safety check, approve-for-me.

Skydive multitask lesson (Dec 15, 2026): music, app-building, email,
photo and game run as parallel lanes; the pill reads "Still
building..." while a background build continues under foreground voice
tasks, each action shows a safety-check state before it acts, and
"approve for me" is an explicit per-lane grant, never a blanket one.

Pure state machine, stdlib only, no I/O. UI renders ``snapshot()``;
callers enforce real execution. Rules encoded here:

- Foreground and background lanes are independent: starting, stopping
  or failing one never blocks or cancels another.
- Every lane passes ``checking_safety`` before ``running``; a failed
  check parks it in ``waiting_approval`` with the reason named.
- ``approve_for_me`` is per-lane, revocable, and never covers the
  approval class (send/pay/delete/release/spend) — those always wait
  for the owner, grant or not.
- Pill text is honest aggregate: background work is named, never
  hidden behind the foreground task.
"""

from __future__ import annotations

STATUSES = ("queued", "checking_safety", "running", "waiting_approval",
            "planned", "done", "failed", "stopped")
APPROVAL_CLASS = frozenset({"send", "pay", "delete", "release", "spend"})


class Lane:
    def __init__(self, lane_id, title, kind="foreground", action="read"):
        if kind not in ("foreground", "background"):
            raise ValueError(f"bad lane kind: {kind}")
        self.id, self.title, self.kind, self.action = lane_id, title, kind, action
        self.status = "queued"
        self.detail = ""
        self.approve_for_me = False

    def to_dict(self):
        return {"id": self.id, "title": self.title, "kind": self.kind,
                "action": self.action, "status": self.status,
                "detail": self.detail,
                "approve_for_me": self.approve_for_me}


class LaneBoard:
    def __init__(self):
        self._lanes = {}

    def add(self, lane_id, title, kind="foreground", action="read"):
        if lane_id in self._lanes:
            raise ValueError(f"duplicate lane: {lane_id}")
        lane = Lane(lane_id, title, kind, action)
        self._lanes[lane_id] = lane
        return lane.to_dict()

    def _get(self, lane_id):
        try:
            return self._lanes[lane_id]
        except KeyError:
            raise ValueError(f"unknown lane: {lane_id}") from None

    def start(self, lane_id):
        """Queued -> checking_safety. Nothing runs unchecked."""
        lane = self._get(lane_id)
        if lane.status != "queued":
            raise ValueError(f"lane {lane_id} is {lane.status}, not queued")
        lane.status = "checking_safety"
        return lane.to_dict()

    def safety_result(self, lane_id, ok, reason=""):
        lane = self._get(lane_id)
        if lane.status != "checking_safety":
            raise ValueError(f"lane {lane_id} is not checking safety")
        if ok:
            lane.status, lane.detail = "running", ""
        elif lane.approve_for_me and lane.action not in APPROVAL_CLASS:
            lane.status = "running"
            lane.detail = f"approved for you: {reason}".strip()
        else:
            lane.status, lane.detail = "waiting_approval", reason
        return lane.to_dict()

    def plan(self, lane_id, detail=""):
        """Dry-run/guide: checked and planned, explicitly not running."""
        lane = self._get(lane_id)
        if lane.status != "checking_safety":
            raise ValueError(f"lane {lane_id} is not checking safety")
        lane.status, lane.detail = "planned", detail
        return lane.to_dict()

    def grant_approve_for_me(self, lane_id, granted=True):
        lane = self._get(lane_id)
        lane.approve_for_me = bool(granted)
        return lane.to_dict()

    def approve(self, lane_id):
        """Owner approval releases a parked lane (any class)."""
        lane = self._get(lane_id)
        if lane.status != "waiting_approval":
            raise ValueError(f"lane {lane_id} is not waiting approval")
        lane.status, lane.detail = "running", ""
        return lane.to_dict()

    def finish(self, lane_id, ok=True, detail=""):
        lane = self._get(lane_id)
        if lane.status not in ("running", "checking_safety", "planned"):
            raise ValueError(f"lane {lane_id} cannot finish from {lane.status}")
        lane.status = "done" if ok else "failed"
        lane.detail = detail
        return lane.to_dict()

    def stop(self, lane_id):
        lane = self._get(lane_id)
        if lane.status in ("done", "failed", "stopped"):
            raise ValueError(f"lane {lane_id} already {lane.status}")
        lane.status = "stopped"
        return lane.to_dict()

    def pill_text(self):
        lanes = list(self._lanes.values())
        waiting = [l for l in lanes if l.status == "waiting_approval"]
        if waiting:
            return f"Needs your approval: {waiting[0].title}"
        checking = [l for l in lanes if l.status == "checking_safety"]
        if checking:
            return f"Checking for safety: {checking[0].title}"
        bg = [l for l in lanes if l.kind == "background"
              and l.status == "running"]
        fg = [l for l in lanes if l.kind == "foreground"
              and l.status == "running"]
        if bg and fg:
            return f"{fg[0].title} · Still building: {bg[0].title}"
        if bg:
            return f"Still building: {bg[0].title}"
        if fg:
            return fg[0].title
        return "Talk or type"

    def snapshot(self):
        return {"pill": self.pill_text(),
                "lanes": [l.to_dict() for l in self._lanes.values()]}
