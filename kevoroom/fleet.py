"""Fleet routing: which machine should run a job, and who may read whom.

Original KevoRoom slice adopting the pattern of a personal multi-machine
setup: one private network layer, one orchestration layer, and worker
machines with distinct jobs. The rules that matter, encoded plainly:

- Work runs on always-on workers, not on the controller laptop. A sleeping
  machine gets zero jobs, however capable it is.
- Capability is per machine: CI/VM work goes to the box that hosts VMs,
  Apple-platform builds only to Apple-silicon hardware (an Intel or Linux
  host cannot virtualise arm64 macOS).
- Access is asymmetric. The controller holds full access to workers;
  a worker may only *read* the controller, and only with explicit
  approval for that read. Workers get no access to each other by default.
- Routing explains itself: every decision carries human reasons, and a
  job with no eligible machine queues instead of silently landing on the
  wrong (or sleeping) box.

Stdlib only, no network, no credentials. This module decides placement;
transport (how a chosen machine is reached) stays with the runner layer.
"""
from __future__ import annotations

import html
from dataclasses import dataclass, field

# Job kinds a machine can declare. Apple kinds additionally require
# Apple-silicon hardware regardless of what a machine claims.
APPLE_KINDS = {"ios-build", "macos-build", "macos-vm"}
KNOWN_KINDS = APPLE_KINDS | {
    "agent-thread", "ci", "windows-vm", "linux-vm", "linux-desktop",
    "local-model", "overflow-compute",
}
ROLES = {"controller", "worker"}


@dataclass(frozen=True)
class Machine:
    id: str
    role: str = "worker"                 # controller | worker
    kind: str = "real"                   # real | virtual
    os: str = "linux"                    # linux | macos | windows
    arch: str = "x86_64"                 # x86_64 | arm64
    apple_silicon: bool = False
    always_on: bool = False
    awake: bool = True
    capabilities: frozenset = frozenset()
    load: int = 0                        # jobs already running

    def __post_init__(self):
        if self.role not in ROLES:
            raise ValueError(f"unknown role: {self.role}")
        if self.kind not in {"real", "virtual"}:
            raise ValueError(f"unknown kind: {self.kind}")
        unknown = set(self.capabilities) - KNOWN_KINDS
        if unknown:
            raise ValueError(f"unknown capabilities: {sorted(unknown)}")
        if self.load < 0:
            raise ValueError("load cannot be negative")

    @property
    def eligible(self) -> bool:
        """A sleeping machine is never eligible, whatever it can do."""
        return self.awake


@dataclass(frozen=True)
class Job:
    id: str
    kind: str
    needs_controller_data: bool = False  # worker must read the controller
    prefer_always_on: bool = True

    def __post_init__(self):
        if self.kind not in KNOWN_KINDS:
            raise ValueError(f"unknown job kind: {self.kind}")


@dataclass
class Decision:
    job_id: str
    machine_id: str | None               # None => queued, nobody eligible
    approval_required: bool = False
    reasons: list = field(default_factory=list)
    rejected: dict = field(default_factory=dict)  # machine_id -> why not


def _rejection(job: Job, m: Machine) -> str | None:
    if not m.awake:
        return "asleep — sleeping machines get zero jobs"
    if job.kind in APPLE_KINDS and not m.apple_silicon:
        return "Apple-platform work needs Apple-silicon hardware"
    if job.kind not in m.capabilities:
        return f"does not declare {job.kind}"
    return None


def route(job: Job, machines: list[Machine]) -> Decision:
    """Pick the machine for one job, with reasons. Pure and deterministic."""
    if not machines:
        return Decision(job.id, None, reasons=["fleet is empty — job queued"])
    rejected, candidates = {}, []
    for m in machines:
        why = _rejection(job, m)
        if why:
            rejected[m.id] = why
        else:
            candidates.append(m)
    if not candidates:
        return Decision(job.id, None,
                        reasons=[f"no awake machine can run {job.kind} — job queued"],
                        rejected=rejected)

    def rank(m: Machine):
        # Workers before the controller (its lid closes), always-on before
        # opportunistic, then least loaded, then id for determinism.
        return (
            0 if m.role == "worker" else 1,
            0 if (m.always_on or not job.prefer_always_on) else 1,
            m.load,
            m.id,
        )

    winner = min(candidates, key=rank)
    reasons = [f"{winner.id} can run {job.kind} and is awake"]
    if winner.role == "worker":
        reasons.append("worker preferred over controller — work survives the lid closing")
    if winner.always_on:
        reasons.append("always-on machine")
    approval = bool(job.needs_controller_data and winner.role == "worker")
    if approval:
        reasons.append("needs controller data: read-only, approval required before the read")
    return Decision(job.id, winner.id, approval, reasons, rejected)


def route_all(jobs: list[Job], machines: list[Machine]) -> list[Decision]:
    """Route a batch, counting each placement toward that machine's load."""
    load = {m.id: m.load for m in machines}
    decisions = []
    for job in jobs:
        current = [Machine(**{**m.__dict__, "load": load[m.id]}) for m in machines]
        d = route(job, current)
        if d.machine_id:
            load[d.machine_id] += 1
        decisions.append(d)
    return decisions


def access_matrix(machines: list[Machine]) -> dict:
    """Who may do what to whom. Asymmetric by design.

    controller -> worker : full
    worker -> controller : read-only, approval required per read
    worker -> worker     : none by default
    self                 : full
    """
    matrix = {}
    for src in machines:
        row = {}
        for dst in machines:
            if src.id == dst.id:
                row[dst.id] = "full"
            elif src.role == "controller" and dst.role == "worker":
                row[dst.id] = "full"
            elif src.role == "worker" and dst.role == "controller":
                row[dst.id] = "read-only+approval"
            else:
                row[dst.id] = "none"
        matrix[src.id] = row
    return matrix


def fleet_summary(machines: list[Machine]) -> dict:
    return {
        "total": len(machines),
        "real": sum(1 for m in machines if m.kind == "real"),
        "virtual": sum(1 for m in machines if m.kind == "virtual"),
        "always_on": sum(1 for m in machines if m.always_on),
        "awake": sum(1 for m in machines if m.awake),
        "asleep": [m.id for m in machines if not m.awake],
    }


def render_board(machines: list[Machine], decisions: list[Decision]) -> str:
    """Small self-contained HTML board: fleet, placements, access rules."""
    s = fleet_summary(machines)
    esc = html.escape
    rows = []
    for m in machines:
        state = "24/7 · running" if (m.always_on and m.awake) else (
            "awake" if m.awake else "asleep · 0 jobs")
        caps = ", ".join(sorted(m.capabilities)) or "—"
        rows.append(
            f"<tr class='{'asleep' if not m.awake else ''}'><td><b>{esc(m.id)}</b>"
            f"<br><span>{esc(m.role)} · {esc(m.kind)} · {esc(m.os)}/{esc(m.arch)}"
            f"{' · Apple silicon' if m.apple_silicon else ''}</span></td>"
            f"<td>{esc(state)}</td><td>{esc(caps)}</td><td>{m.load}</td></tr>")
    placed = []
    for d in decisions:
        where = esc(d.machine_id) if d.machine_id else "<i>queued — no eligible machine</i>"
        gate = " · approval required" if d.approval_required else ""
        placed.append(f"<li><b>{esc(d.job_id)}</b> → {where}{gate}"
                      f"<br><span>{esc('; '.join(d.reasons))}</span></li>")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fleet board</title><style>
body{{font-family:system-ui,sans-serif;margin:0;padding:24px;background:#0d1f16;color:#eef3ee}}
.card{{max-width:860px;margin:auto;background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.14);
border-radius:18px;padding:24px;backdrop-filter:blur(8px)}}
h1{{margin:0 0 4px}} .sub{{opacity:.75;margin-bottom:18px}}
table{{width:100%;border-collapse:collapse;table-layout:fixed}} td,th{{padding:10px 8px;border-top:1px solid rgba(255,255,255,.12);text-align:left;overflow-wrap:anywhere;vertical-align:top}}
@media(max-width:520px){{body{{padding:12px}}.card{{padding:16px}}td,th{{padding:8px 4px;font-size:.9em}}}}
span{{opacity:.7;font-size:.85em}} .asleep{{opacity:.45}} li{{margin:10px 0}}
.rule{{margin-top:18px;padding:12px;border:1px solid rgba(212,175,55,.5);border-radius:12px}}
</style></head><body><div class="card">
<h1>Fleet board</h1><div class="sub">{s['total']} machines · {s['real']} real · {s['virtual']} virtual · {s['always_on']} always-on · {s['awake']} awake</div>
<table><tr><th>Machine</th><th>State</th><th>Can run</th><th>Load</th></tr>{''.join(rows)}</table>
<h2>Placements</h2><ul>{''.join(placed) or '<li>No jobs.</li>'}</ul>
<div class="rule">Access: controller → workers full · worker → controller read-only, approval per read · worker → worker none. Sleeping machines get zero jobs.</div>
</div></body></html>"""
