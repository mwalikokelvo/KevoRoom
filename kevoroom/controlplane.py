"""Desktop control-plane core (DeskDive harvest, DESKDIVE.md).

Original deterministic mechanisms only; no install, no copied code.
KevoRoom plans/checks/records; AnF supplies device observations and
owns capture/input. Nothing here touches a real desktop.

Lessons built: brain/motor/verify routing split, stale-coordinate
envelope fencing, physical-takeover deadband with held-input release,
capability degradation to read-only when takeover/confirm cannot be
guaranteed, HUD-excluded capture fail-closed, repeat-action loop
guard, doctor/bench JSON shapes, MCP surface where confirm is
unreachable, overlay annotation validation, ROI flicker-tolerant diff
before visual verification.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time

SESSION_STATES = ("active", "paused", "reviewing", "terminated")
MUTATING = ("click", "type", "key", "launch", "focus", "drag", "scroll")
READ_ONLY = ("observe", "annotate", "wait", "stop", "status")
ANNOTATION_SHAPES = ("circle", "box", "arrow", "label")
# Tier B providers may train/human-review; private screen/voice never
# routes there (three-tier rule). Local + Tier A only for private.
TIER_B = ("gemini", "mistral", "nvidia")
# Private screen/voice cloud allowlist (Tier A + local). Denylist
# alone is bypassable by aliases and unknown providers.
PRIVATE_OK = ("", "local", "ollama", "groq", "cerebras", "openrouter")
_SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|token|secret|password|authorization)[\"']?\s*[:=]\s*"
    r"[\"']?(?:bearer\s+)?[^\s\"',}]+"
    r"|\bbearer\s+[^\s\"',}]+"
    r"|\b(?:sk|gsk|AIza)[A-Za-z0-9_\-]{8,}\b"
    r"|://[^/@\s]+:[^/@\s]+@")


def _redact(text):
    return _SECRET_RE.sub("[redacted]", str(text))
VERIFY_MODES = ("os", "visual", "os_then_visual")
# Destructive classification is derived here, never trusted from the
# caller/model flag alone (flag can only add caution, not remove it).
_DESTRUCTIVE_RE = re.compile(
    r"\b(delet\w*|remov\w*|eras\w*|wip\w*|trash\w*|reset|format|"
    r"send|pay|buy|order|checkout|transfer|publish|release|deploy|"
    r"shutdown|restart|uninstall|overwrite)\b", re.I)


def _pct(values, q):
    if not values:
        return None
    s = sorted(values)
    k = min(len(s) - 1, max(0, math.ceil(q * len(s)) - 1))
    return s[k]


class ControlSession:
    """One supervised desktop session with revision-fenced actions."""

    def __init__(self, capabilities=None, deadband_px=24, now=time.monotonic,
                 repeat_limit=3, repeat_window_s=30):
        caps = capabilities or {}
        self.capabilities = {
            k: caps.get(k, True) is True
            for k in ("capture", "input", "hud", "takeover", "hud_exclusion")
        }
        self.deadband_px = max(1, int(deadband_px))
        self._now = now
        self.state = "active"
        self.revision = 0
        self.geometry = None
        self.monitor_id = None
        self.held = []
        self._repeat_limit = max(2, int(repeat_limit))
        self._repeat_window_s = float(repeat_window_s)
        self._actions = []  # (fingerprint, at)
        self.annotations = []
        self._pending = None
        self._cum_dx = 0.0
        self._cum_dy = 0.0

    # -- capability degradation -------------------------------------
    @property
    def mutating_allowed(self):
        # No input, no takeover guarantee, or no local confirm surface
        # means read-only. Acting without an escape hatch is refused.
        c = self.capabilities
        return all(c.values())

    def observe(self, geometry, monitor_id=None, hud_excluded=True):
        if self.state == "terminated":
            return {"ok": False, "reason": "terminated"}
        if self.state == "reviewing":
            return {"ok": False, "reason": "reviewing-confirm-pending"}
        if not self.capabilities["capture"]:
            return {"ok": False, "reason": "capture-unavailable"}
        if hud_excluded is not True or not self.capabilities["hud_exclusion"]:
            # Fail closed: never capture our own overlay into the frame
            # the model reasons over, never return stale coordinates.
            return {"ok": False, "reason": "hud-exclusion-unproven"}
        try:
            geo = tuple(int(v) for v in geometry)
        except (TypeError, ValueError):
            return {"ok": False, "reason": "bad-geometry"}
        if len(geo) != 4 or geo[2] <= 0 or geo[3] <= 0:
            return {"ok": False, "reason": "bad-geometry"}
        self.geometry = geo
        self.monitor_id = monitor_id
        self.revision += 1
        return {"ok": True, "revision": self.revision,
                "geometry": list(self.geometry), "monitor_id": monitor_id,
                "mutating_allowed": self.mutating_allowed}

    def envelope(self):
        return {"revision": self.revision, "geometry": (
            list(self.geometry) if self.geometry else None),
            "monitor_id": self.monitor_id}

    # -- actions ------------------------------------------------------
    def act(self, action, envelope=None, destructive=False, actor="owner"):
        kind = str(action.get("kind", "")).lower()
        if self.state == "terminated" and kind not in ("status", "stop"):
            return {"ok": False, "reason": "terminated"}
        if kind in READ_ONLY:
            if kind == "stop":
                return self.stop(actor=actor)
            if kind == "annotate":
                return self.annotate(action.get("annotations") or [])
            return {"ok": True, "state": self.state, "revision": self.revision}
        if kind not in MUTATING:
            return {"ok": False, "reason": "unknown-action"}
        if self.state == "paused":
            return {"ok": False, "reason": "paused-takeover"}
        if self.state == "reviewing":
            return {"ok": False, "reason": "reviewing-confirm-pending"}
        if not self.mutating_allowed:
            return {"ok": False, "reason": "read-only-backend",
                    "capabilities": dict(self.capabilities)}
        if self.geometry is None:
            return {"ok": False, "reason": "no-observation-yet"}
        env = envelope or {}
        if (env.get("revision") != self.revision
                or tuple(env.get("geometry") or ()) != tuple(self.geometry or ())
                or env.get("monitor_id") != self.monitor_id):
            return {"ok": False, "reason": "stale-envelope",
                    "current": self.envelope()}
        # Repeat-action loop guard: same fingerprint too often pauses
        # for owner review instead of clicking forever.
        fp_src = {"kind": kind, "label": str(action.get("label", "")).lower(),
                  "target": str(action.get("target", "")).lower()}
        fp = hashlib.sha256(json.dumps(
            fp_src, sort_keys=True).encode()).hexdigest()[:16]
        at = self._now()
        self._actions = [(f, t) for f, t in self._actions
                         if at - t <= self._repeat_window_s]
        repeats = sum(1 for f, _ in self._actions if f == fp)
        if repeats >= self._repeat_limit:
            self.state = "reviewing"
            self._pending = dict(action)
            self._release()
            return {"ok": False, "reason": "repeat-loop-guard",
                    "state": self.state, "fingerprint": fp}
        self._actions.append((fp, at))
        label = str(action.get("label", "")) + " " + str(action.get("text", ""))
        if destructive or _DESTRUCTIVE_RE.search(label):
            self.state = "reviewing"
            self._pending = dict(action)
            self._release()
            return {"ok": False, "reason": "confirm-required",
                    "state": self.state,
                    "confirm_via": "local-owner-only"}
        if kind in ("click", "drag", "scroll", "move"):
            x, y = action.get("x"), action.get("y")
            if x is not None and y is not None:
                gx, gy, gw, gh = self.geometry
                if not (gx <= x < gx + gw and gy <= y < gy + gh):
                    return {"ok": False, "reason": "out-of-bounds"}
        if action.get("hold"):
            self.held.append(str(action["hold"]))
        self.revision += 1
        return {"ok": True, "state": self.state, "revision": self.revision}

    def confirm(self, actor=None, via=None):
        # Confirm is unreachable via MCP/model/synthetic input.
        if via != "local" or actor != "owner":
            return {"ok": False, "reason": "confirm-local-owner-only"}
        if self.state != "reviewing":
            return {"ok": False, "reason": "nothing-reviewing"}
        pending, self._pending = self._pending, None
        self.state = "active"
        self._actions.clear()
        self.revision += 1
        return {"ok": True, "state": self.state, "revision": self.revision,
                "released_action": pending}

    def physical_input(self, dx=0, dy=0, key=False):
        """Owner touching mouse/keyboard pauses automation at once."""
        if self.state in ("terminated", "paused"):
            return {"ok": True, "state": self.state, "paused": self.state == "paused"}
        if not (math.isfinite(dx) and math.isfinite(dy)):
            key = True
            dx = dy = 0
        self._cum_dx += dx
        self._cum_dy += dy
        if key or math.hypot(self._cum_dx, self._cum_dy) > self.deadband_px:
            if self.state == "reviewing":
                # Takeover must never dissolve a pending confirm.
                released = self._release()
                return {"ok": True, "state": self.state, "paused": False,
                        "released": released, "confirm_still_pending": True}
            self.state = "paused"
            self._cum_dx = self._cum_dy = 0.0
            released = self._release()
            self.revision += 1
            return {"ok": True, "state": self.state, "paused": True,
                    "released": released}
        return {"ok": True, "state": self.state, "paused": False}

    def resume(self, actor=None):
        if actor != "owner":
            return {"ok": False, "reason": "resume-owner-only"}
        if self.state == "terminated":
            return {"ok": False, "reason": "terminated"}
        if self.state == "reviewing":
            return {"ok": False, "reason": "confirm-pending"}
        self.state = "active"
        self.revision += 1
        return {"ok": True, "state": self.state, "revision": self.revision}

    def stop(self, actor="owner"):
        released = self._release()
        self.state = "terminated"
        self.annotations = []
        self._pending = None
        self._cum_dx = 0.0
        self._cum_dy = 0.0
        self.revision += 1
        return {"ok": True, "state": self.state, "released": released,
                "revision": self.revision}

    def _release(self):
        held, self.held = self.held, []
        return held

    def annotate(self, annotations, ttl_s=20):
        if self.state == "terminated":
            return {"ok": False, "reason": "terminated"}
        clean = []
        for a in annotations[:32]:
            shape = str(a.get("shape", "")).lower()
            if shape not in ANNOTATION_SHAPES:
                return {"ok": False, "reason": f"bad-shape:{shape}"}
            label = _redact(a.get("label", ""))[:80]
            clean.append({"shape": shape, "label": label,
                          "x": a.get("x"), "y": a.get("y"),
                          "w": a.get("w"), "h": a.get("h"),
                          "click_through": True,
                          "expires_at": self._now() + max(1, min(120, ttl_s))})
        self.annotations = clean  # empty list clears the canvas
        return {"ok": True, "annotations": len(clean)}

    def status(self):
        return {"state": self.state, "revision": self.revision,
                "mutating_allowed": self.mutating_allowed,
                "capabilities": dict(self.capabilities),
                "held": list(self.held)}


def route_plan(brain="fast", motor="direct", verify="os", private=True,
               provider="", deadline_s=60):
    """Brain/motor/verify split with tier wall + bounded deadline."""
    provider = str(provider).lower().strip()
    if private and any(t in provider for t in TIER_B):
        return {"ok": False, "reason": "tier-b-private-refused",
                "provider": provider}
    if private and provider not in PRIVATE_OK:
        return {"ok": False, "reason": "private-provider-not-allowlisted",
                "provider": provider}
    if verify not in VERIFY_MODES:
        return {"ok": False, "reason": "bad-verify-mode"}
    if motor not in ("direct", "grounded", "vla"):
        return {"ok": False, "reason": "bad-motor"}
    if brain not in ("fast", "reason", "live", "local"):
        return {"ok": False, "reason": "bad-brain"}
    # Live streaming sends mic+screen continuously: private work
    # needs local brain, never a cloud live session by default.
    if brain == "live" and private and provider not in ("", "local"):
        return {"ok": False, "reason": "live-private-cloud-refused"}
    deadline = max(5, min(600, float(deadline_s)))
    return {"ok": True, "brain": brain, "motor": motor, "verify": verify,
            "deadline_s": deadline,
            "visual_verify_only_if_inconclusive": verify == "os_then_visual",
            "what_leaves": ("nothing" if provider in ("", "local", "ollama")
                            else "screenshots+prompts per turn")}


def roi_diff(before, after, cell_tolerance=8, flicker_cells=()):
    """Flicker-tolerant ROI diff over flat grayscale cell lists.

    Returns conclusive change / no-change, or inconclusive when the
    only differences sit in known-flicker cells (clock, cursor,
    spinner) -- the caller then escalates to visual verify instead
    of paying for it on every step.
    """
    if len(before) != len(after) or not before:
        return {"verdict": "inconclusive", "reason": "shape-mismatch"}
    flicker = set(flicker_cells)
    changed = [i for i, (a, b) in enumerate(zip(before, after))
               if abs(int(a) - int(b)) > cell_tolerance]
    real = [i for i in changed if i not in flicker]
    if real:
        return {"verdict": "changed", "changed_cells": len(real),
                "flicker_cells_ignored": len(changed) - len(real)}
    if changed:
        return {"verdict": "inconclusive", "reason": "flicker-only",
                "flicker_cells_ignored": len(changed)}
    return {"verdict": "unchanged", "changed_cells": 0}


def doctor_report(checks):
    """Zero-key readiness shape: every failure carries one fix line,
    secrets never echoed, network probes disclosed."""
    out = []
    for c in checks:
        item = {"name": _redact(c.get("name", ""))[:60],
                "ok": bool(c.get("ok")),
                "detail": _redact(c.get("detail", ""))[:200]}
        if not item["ok"]:
            item["fix"] = _redact(c.get("fix", "see docs"))[:200]
        if c.get("network_probe"):
            item["network_probe"] = _redact(c["network_probe"])[:120]
        out.append(item)
    return {"ok": bool(out) and all(i["ok"] for i in out), "checks": out,
            "keys_required": False}


def bench_report(samples_ms, hardware="unspecified", condition="unspecified"):
    """Honest bench shape: n, condition and hardware always named,
    percentiles instead of a single best number."""
    vals = [float(v) for v in samples_ms if float(v) >= 0]
    return {"n": len(vals), "hardware": _redact(hardware)[:120],
            "condition": _redact(condition)[:120],
            "p50_ms": _pct(vals, 0.50), "p95_ms": _pct(vals, 0.95),
            "min_ms": min(vals) if vals else None,
            "claim_scope": "this machine, this condition only"}


MCP_TOOLS = ("observe", "act", "annotate", "status", "resume", "stop")


def mcp_dispatch(session, tool, args=None, actor=None):
    actor = "mcp"  # caller-supplied actor never trusted
    """MCP surface: observe/act/annotate/status/resume/stop.

    Confirm is deliberately absent -- a model or MCP client can
    never clear a reviewing gate, and resume needs the owner.
    """
    args = args or {}
    if tool not in MCP_TOOLS:
        return {"ok": False, "reason": "unknown-tool",
                "confirm_available_via_mcp": False}
    if tool == "observe":
        return session.observe(args.get("geometry") or (0, 0, 0, 0),
                               monitor_id=args.get("monitor_id"),
                               hud_excluded=args.get("hud_excluded") is True)
    if tool == "act":
        return session.act(args.get("action") or {},
                           envelope=args.get("envelope"),
                           destructive=bool(args.get("destructive")),
                           actor=actor)
    if tool == "annotate":
        return session.annotate(args.get("annotations") or [])
    if tool == "status":
        return {"ok": True, **session.status()}
    if tool == "resume":
        return session.resume(actor=actor)
    return session.stop(actor=actor)
