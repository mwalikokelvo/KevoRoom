"""Swarm budget guard + loopback local-endpoint connector.

Hermes Agent + Unsloth swarm video lessons (Dec 17, 2026, mechanisms
only, original code): a local inference endpoint on 127.0.0.1 with a
token scoped to inference only, custom endpoints that auto-detect
their API mode, discover models and offer a test button, effort
levels, and the cautionary tale at the centre of the video -- a swarm
that burned thousands of dollars of tokens because nothing stopped
it. Local tokens cost no money and still cost the machine: an 8 GB
laptop paging under a swarm is its own bill. So caps here are
mandatory, there is no unlimited, and hitting one is a hard stop,
never a warning that scrolls past.

Rules encoded:

- Loopback literal only (127.0.0.1 / ::1). ``localhost`` is a name a
  resolver can point elsewhere, so it is refused, as are LAN, remote,
  credentials in the URL, query and fragment.
- The token is inference-only: models/test/inference operations pass,
  admin/settings/training/files are refused in code. The token never
  appears in a snapshot, repr or error.
- Models are discovered, not typed from memory, and a model whose
  stated size cannot fit the machine's RAM budget (24.47 GiB on an
  8 GB laptop) is named as not fitting and cannot be selected.
- Every swarm has positive token, cost, step and agent caps before
  its first call. Usage is reserved before a call and settled after;
  unknown usage charges the full reservation (fail closed). A settle
  that crosses a cap halts the whole swarm. Raising a cap takes the
  owner, a reason, and leaves an audit entry.
- Lane status reuses ``lanes.LaneBoard``: each agent is a visible
  background lane, and a budget halt stops running lanes with the
  reason named instead of letting them fade out silently.

Transport is injected (``transport(method, url, headers, body,
timeout) -> (status, dict)``) so tests never touch a network and the
caller owns real HTTP.
"""

from __future__ import annotations

import math
import copy
import threading
from urllib.parse import urlsplit

from .lanes import LaneBoard

LOOPBACK = frozenset({"127.0.0.1", "::1"})
INFERENCE_OPS = frozenset({"models", "test", "inference"})
EFFORT = {"low": 512, "medium": 2048, "high": 8192}
MAX_MODELS = 128
ALERTS = (0.5, 0.8, 1.0)


def _positive_int(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer, no unlimited")
    return value


def _nonneg_int(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


class BudgetExceeded(RuntimeError):
    pass


class LocalEndpoint:
    """One loopback inference endpoint, token scoped to inference."""

    def __init__(self, base_url, token="", ram_gib=8.3, transport=None):
        parts = urlsplit(str(base_url))
        if parts.scheme != "http":
            raise ValueError("local endpoint is plain http on loopback")
        if parts.hostname not in LOOPBACK:
            raise ValueError("loopback literal only: 127.0.0.1 or ::1")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("no credentials, query or fragment in endpoint URL")
        try:
            port = parts.port
        except ValueError:
            raise ValueError("bad port") from None
        if not port:
            raise ValueError("endpoint port required")
        path = parts.path.rstrip("/")
        if path:
            raise ValueError("endpoint root only; API paths are fixed in code")
        if isinstance(ram_gib, bool) or not isinstance(ram_gib, (int, float)) \
                or not math.isfinite(ram_gib) or ram_gib <= 0:
            raise ValueError("ram_gib must be a positive number")
        host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
        self.base = f"http://{host}:{port}{path}"
        self.ram_gib = float(ram_gib)
        self._token = str(token or "")
        self._transport = transport
        self.api_mode = None
        self.models = []

    def __repr__(self):
        return f"LocalEndpoint({self.base!r}, mode={self.api_mode!r})"

    ROUTES = {"models_openai": ("GET", "/v1/models"),
              "models_ollama": ("GET", "/api/tags"),
              "inference_openai": ("POST", "/v1/chat/completions"),
              "inference_ollama": ("POST", "/api/chat")}

    def _call(self, op, body=None):
        # Fixed (method, path) per op: a caller suffix could retarget
        # the host or reach admin routes with the token attached.
        if op not in self.ROUTES:
            raise ValueError(f"token is inference-only; {op!r} refused")
        method, suffix = self.ROUTES[op]
        if self._transport is None:
            raise ValueError("no transport configured")
        headers = {"Content-Type": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        status, data = self._transport(method, self.base + suffix,
                                        headers, body, 10)
        return status, data if isinstance(data, dict) else {}

    def discover(self):
        """Auto-detect API mode and list models. Read-only, no inference."""
        self.api_mode, self.models = None, []
        status, data = self._call("models_openai")
        if status == 200 and isinstance(data.get("data"), list):
            self.api_mode = "openai-compatible"
            raw = [(m.get("id"), m.get("size_gib")) for m in data["data"]
                   if isinstance(m, dict)]
        else:
            status, data = self._call("models_ollama")
            if status != 200 or not isinstance(data.get("models"), list):
                raise ValueError("endpoint answered neither /v1/models "
                                 "nor /api/tags; mode unknown, not guessed")
            self.api_mode = "ollama"
            raw = []
            for m in data["models"]:
                if not isinstance(m, dict):
                    continue
                size = m.get("size")
                gib = size / 1024 ** 3 if isinstance(size, (int, float)) \
                    and not isinstance(size, bool) and 0 < size < 10 ** 15 else None
                raw.append((m.get("name"), gib))
        self.models = []
        for name, gib in raw[:MAX_MODELS]:
            if not isinstance(name, str) or not name.strip():
                continue
            fits = None
            if isinstance(gib, (int, float)) and not isinstance(gib, bool) \
                    and 0 < gib < 10 ** 6 and math.isfinite(gib):
                # Weights plus KV/OS headroom: a model near total RAM
                # pages, it does not "just fit".
                fits = gib <= self.ram_gib * 0.7
            else:
                gib = None
            prev = next((m for m in self.models if m["id"] == name), None)
            entry = {"id": name, "size_gib": gib, "fits": fits}
            if prev is None:
                self.models.append(entry)
            elif prev["size_gib"] is not None and \
                    (gib is None or gib > prev["size_gib"]):
                prev.update(entry)  # duplicate id: worst case wins
        return self.snapshot()

    def select(self, model_id, owner_ack_unknown=False):
        for model in self.models:
            if model["id"] == model_id:
                if model["fits"] is False:
                    raise ValueError(
                        f"{model_id} is {model['size_gib']:.2f} GiB; this "
                        f"machine has {self.ram_gib:g} GB RAM. It would "
                        "page, not run. Refused.")
                if model["fits"] is None and owner_ack_unknown is not True:
                    raise ValueError(
                        f"{model_id} size unknown on this endpoint; unknown "
                        "fails closed unless the owner acknowledges it")
                return dict(model)
        raise ValueError("model not discovered on this endpoint; "
                         "discover first, never type from memory")

    def test(self):
        """Test button: reachability + mode, zero tokens burned."""
        snap = self.discover()
        return {"ok": True, "api_mode": snap["api_mode"],
                "models": len(snap["models"]), "tokens_burned": 0}

    def inference(self, model_id, messages, max_tokens,
                  owner_ack_unknown=False):
        self.select(model_id, owner_ack_unknown=owner_ack_unknown)
        max_tokens = _positive_int(max_tokens, "max_tokens")
        body = {"model": model_id, "messages": messages,
                "max_tokens": max_tokens, "stream": False}
        op = "inference_ollama" if self.api_mode == "ollama" else "inference_openai"
        return self._call(op, body)

    def snapshot(self):
        return {"base": self.base, "api_mode": self.api_mode,
                "ram_gib": self.ram_gib, "token_set": bool(self._token),
                "scope": "inference-only",
                "models": [dict(m) for m in self.models]}


class SwarmBudget:
    """Mandatory caps, reserve-then-settle, hard stop, visible lanes.

    Cost is integer micro-dollars so accounting never drifts on floats.
    Local inference prices at 0 and is still bounded by tokens, steps
    and agents.
    """

    def __init__(self, token_cap, cost_cap_micro, step_cap, agent_cap,
                 per_lane_token_cap=None, inflight_cap=None):
        self.caps = {"tokens": _positive_int(token_cap, "token_cap"),
                     "cost_micro": _positive_int(cost_cap_micro, "cost_cap"),
                     "steps": _positive_int(step_cap, "step_cap"),
                     "agents": _positive_int(agent_cap, "agent_cap")}
        self.per_lane = (_positive_int(per_lane_token_cap, "per_lane_token_cap")
                         if per_lane_token_cap is not None else None)
        self.used = {"tokens": 0, "cost_micro": 0, "steps": 0}
        self._reserved = {"tokens": 0, "cost_micro": 0}
        self._lane_tokens = {}
        self._open = {}
        self._seq = 0
        self.halted = ""
        self.audit = []
        self.board = LaneBoard()
        self.inflight_cap = (_positive_int(inflight_cap, "inflight_cap")
                             if inflight_cap is not None
                             else self.caps["agents"])
        self._lock = threading.RLock()

    # -- lanes ---------------------------------------------------------
    def add_agent(self, lane_id, title):
        with self._lock:
            if self.halted:
                raise BudgetExceeded(self.halted)
            if len(self._lane_tokens) >= self.caps["agents"]:
                raise BudgetExceeded(
                    f"agent cap {self.caps['agents']} reached; a swarm "
                    "grows only when the owner raises the cap")
            self.board.add(lane_id, title, kind="background", action="spend")
            self.board.start(lane_id)
            # Safety check passed honestly: owner-set mandatory caps
            # exist before this lane could be added.
            self.board.safety_result(lane_id, True)
            self._lane_tokens[lane_id] = 0
            return self.snapshot()

    # -- accounting ----------------------------------------------------
    def reserve(self, lane_id, est_tokens, est_cost_micro, effort="medium"):
        with self._lock:
            if self.halted:
                raise BudgetExceeded(self.halted)
            if lane_id not in self._lane_tokens:
                raise ValueError(f"unknown lane: {lane_id}")
            lane = next(l for l in self.board.snapshot()["lanes"]
                        if l["id"] == lane_id)
            if lane["status"] != "running":
                raise BudgetExceeded(f"lane {lane_id} is {lane['status']}; stopped lanes do not spend")
            if len(self._open) >= self.inflight_cap:
                raise BudgetExceeded("in-flight cap reached; wait, do not pile calls on the machine")
            if effort not in EFFORT:
                raise ValueError(f"bad effort: {effort}")
            est_tokens = _positive_int(est_tokens, "est_tokens")
            est_cost_micro = _nonneg_int(est_cost_micro, "est_cost_micro")
            if est_tokens > EFFORT[effort] * 16:
                raise ValueError("estimate far beyond effort level; "
                                 "split the call or raise effort openly")
            if self.used["steps"] + len(self._open) >= self.caps["steps"]:
                raise BudgetExceeded("step cap would be crossed; call refused")
            for key, est in (("tokens", est_tokens),
                             ("cost_micro", est_cost_micro)):
                if self.used[key] + self._reserved[key] + est > self.caps[key]:
                    raise BudgetExceeded(
                        f"{key} cap would be crossed "
                        f"({self.used[key]} used + {self._reserved[key]} "
                        f"reserved + {est} > {self.caps[key]}); call refused "
                        "before it burns anything")
            lane_open = sum(t for l, t, _ in self._open.values() if l == lane_id)
            if self.per_lane is not None and \
                    self._lane_tokens[lane_id] + lane_open + est_tokens > self.per_lane:
                raise BudgetExceeded(f"lane {lane_id} token cap would be crossed")
            self._seq += 1
            rid = f"r{self._seq}"
            self._open[rid] = (lane_id, est_tokens, est_cost_micro)
            self._reserved["tokens"] += est_tokens
            self._reserved["cost_micro"] += est_cost_micro
            return rid

    def settle(self, reservation_id, actual_tokens=None, actual_cost_micro=None):
        with self._lock:
            try:
                lane_id, est_t, est_c = self._open.pop(reservation_id)
            except KeyError:
                raise ValueError("unknown or already-settled reservation") from None
            self._reserved["tokens"] -= est_t
            self._reserved["cost_micro"] -= est_c
            # Unknown usage charges the full reservation: a provider
            # that will not say what it burned does not get it free.
            def _actual(v, est):
                try:
                    return est if v is None else _nonneg_int(v, "actual")
                except ValueError:
                    return est  # malformed usage never frees the budget
            tokens, cost = _actual(actual_tokens, est_t), _actual(actual_cost_micro, est_c)
            self.used["tokens"] += tokens
            self.used["cost_micro"] += cost
            self.used["steps"] += 1
            self._lane_tokens[lane_id] += tokens
            crossed = [k for k in ("tokens", "cost_micro", "steps")
                       if self.used[k] >= self.caps[k]]
            if self.per_lane is not None and \
                    self._lane_tokens[lane_id] >= self.per_lane:
                crossed.append(f"lane:{lane_id}")
            if crossed:
                self._halt("hard stop: " + ", ".join(crossed) + " cap reached")
            return self.snapshot()

    def cancel(self, reservation_id):
        with self._lock:
            try:
                _, est_t, est_c = self._open.pop(reservation_id)
            except KeyError:
                raise ValueError("unknown reservation") from None
            self._reserved["tokens"] -= est_t
            self._reserved["cost_micro"] -= est_c
            return self.snapshot()

    def _halt(self, reason):
        if self.halted:
            return
        self.halted = reason
        self.audit.append({"event": "halt", "reason": reason,
                           "used": dict(self.used)})
        for lane in self.board.snapshot()["lanes"]:
            if lane["status"] == "running":
                self.board.stop(lane["id"])

    def raise_cap(self, key, new_cap, reason, owner=False):
        with self._lock:
            if owner is not True:
                raise ValueError("only the owner raises a swarm cap")
            if key not in self.caps:
                raise ValueError(f"bad cap: {key}")
            if not str(reason or "").strip():
                raise ValueError("cap raise needs a reason")
            new_cap = _positive_int(new_cap, "new_cap")
            if new_cap <= self.caps[key]:
                raise ValueError("new cap must be higher; lowering is a "
                                 "new swarm, not a quiet edit")
            self.audit.append({"event": "raise_cap", "key": key,
                               "from": self.caps[key], "to": new_cap,
                               "reason": str(reason).strip()[:200]})
            self.caps[key] = new_cap
            if self.halted and all(self.used[k] < self.caps[k]
                                   for k in self.used):
                self.halted = ""
                self.audit.append({"event": "revived_by_owner_cap_raise"})
            return self.snapshot()

    def alerts(self):
        out = []
        for key in ("tokens", "cost_micro", "steps"):
            frac = (self.used[key] + self._reserved.get(key, 0)) / self.caps[key]
            hit = [a for a in ALERTS if frac >= a]
            if hit:
                out.append({"key": key, "fraction": round(frac, 3),
                            "threshold": hit[-1]})
        return out

    def snapshot(self):
        return {"caps": dict(self.caps), "used": dict(self.used),
                "reserved": dict(self._reserved),
                "per_lane_token_cap": self.per_lane,
                "lane_tokens": dict(self._lane_tokens),
                "halted": self.halted, "alerts": self.alerts(),
                "cost_dollars": round(self.used["cost_micro"] / 1_000_000, 6),
                "lanes": self.board.snapshot(),
                "audit": copy.deepcopy(self.audit)}


def guarded_inference(budget, endpoint, lane_id, model_id, messages,
                      est_tokens, est_cost_micro, effort="medium",
                      owner_ack_unknown=False):
    """The only sanctioned path from swarm to model: reserve first,
    bind the provider max_tokens to the reservation, settle from
    reported usage or charge the full reservation. Cost estimate is
    mandatory -- explicit 0 means local, omitted means nobody thought
    about it."""
    endpoint.select(model_id, owner_ack_unknown=owner_ack_unknown)
    rid = budget.reserve(lane_id, est_tokens, est_cost_micro, effort=effort)
    try:
        status, data = endpoint.inference(
            model_id, messages, est_tokens,
            owner_ack_unknown=owner_ack_unknown)
    except Exception:
        budget.settle(rid)  # a call that may have run is charged
        raise
    usage = data.get("usage") if isinstance(data, dict) else None
    actual = usage.get("total_tokens") if isinstance(usage, dict) else None
    budget.settle(rid, actual_tokens=actual)
    return status, data
