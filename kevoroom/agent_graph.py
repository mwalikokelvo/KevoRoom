"""Original agent/process/memory graph dashboard core (Dec 16 video harvest).

Mechanisms learned, UI not copied: one glanceable map of agents,
processes, memory, skills, channels; live status states; deep
customization of theme/layout/behaviour. Local-first: pure functions,
no network, no paid service, secrets never enter the payload.
AnF renders this later; KevoRoom owns the shared core.
"""
import json
import math
import re

KINDS = {"agent", "process", "memory", "skill", "channel", "model", "ui"}
STATUSES = {"idle", "working", "waiting", "blocked", "failed", "done",
            "offline", "unknown"}
EDGE_KINDS = {"runs", "uses", "remembers", "talks_to", "feeds", "shows"}
THEMES = {  # original Always&Forever palettes, not a copied HUD
    "common_table": {"bg": "#10231c", "panel": "#1a352a", "ink": "#f3ead8",
                     "accent": "#c9a227", "alert": "#d97757"},
    "parchment": {"bg": "#f6f0e2", "panel": "#fffaf0", "ink": "#243028",
                  "accent": "#7a5c14", "alert": "#b23c17"},
    "night_watch": {"bg": "#101418", "panel": "#1c232b", "ink": "#e8eef2",
                    "accent": "#7fb069", "alert": "#e4572e"},
}
LAYOUTS = {"graph", "list", "table"}
_SECRET = re.compile(
    r"((?<![A-Za-z0-9])sk-[A-Za-z0-9]|ghp_|github_pat_|AKIA[0-9A-Z]{16}|xox[baprs]-|"
    r"-----BEGIN|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}|"
    r"sk_(live|test)_|AIza[0-9A-Za-z_-]{10,}|glpat-|hf_[A-Za-z0-9]{10,}|api[ _-]?key|token|password|secret|bearer\s)", re.I)
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def validate_graph(nodes, edges):
    """Problems list; empty = safe to render. Rejects secrets outright."""
    p, ids = [], set()
    if not nodes:
        return ["graph needs at least one node"]
    for i, n in enumerate(nodes):
        if not isinstance(n, dict) or not isinstance(n.get("id"), str) or not isinstance(n.get("label"), str):
            p.append(f"node {i}: needs id and label")
            continue
        if n["id"] in ids:
            p.append(f"node {i}: duplicate id {n['id']}")
        ids.add(n["id"])
        if n.get("kind") not in KINDS:
            p.append(f"node {n['id']}: kind must be one of {sorted(KINDS)}")
        if n.get("status", "unknown") not in STATUSES:
            p.append(f"node {n['id']}: unknown status {n.get('status')}")
        if _SECRET.search(json.dumps(n)):
            p.append(f"node {n['id']}: secret-like value refused; "
                     "dashboard shows names/status only")
        if n.get("endpoint"):
            host = str(n["endpoint"]).split("://")[-1].split("/")[0].rsplit("@", 1)[-1]
            host = host[1:].split("]")[0] if host.startswith("[") \
                else host.split(":")[0]
            if host not in ("127.0.0.1", "localhost", "::1"):
                if n.get("user_added") is not True:
                    p.append(f"node {n['id']}: non-local endpoint must be "
                             "explicitly user_added (local-first default)")
    for i, e in enumerate(edges or []):
        if not isinstance(e, dict):
            p.append(f"edge {i}: must be an object")
            continue
        if e.get("source") not in ids or e.get("target") not in ids:
            p.append(f"edge {i}: source/target must be node ids")
        if e.get("kind", "uses") not in EDGE_KINDS:
            p.append(f"edge {i}: unknown kind {e.get('kind')}")
        if e.get("source") == e.get("target"):
            p.append(f"edge {i}: self-loop refused")
    return p


def validate_customization(c):
    """Theme/layout/behaviour the user owns; safe defaults, no switches
    that disable safety: confirm_destructive can never be turned off."""
    p = []
    if c is not None and not isinstance(c, dict):
        return ["customization must be an object"]
    c = c or {}
    if c.get("theme", "common_table") not in THEMES:
        p.append(f"theme must be one of {sorted(THEMES)}")
    pal = c.get("palette")
    if pal is not None:
        if not isinstance(pal, dict) or set(pal) != \
                {"bg", "panel", "ink", "accent", "alert"}:
            p.append("palette needs exactly bg/panel/ink/accent/alert")
        else:
            for k, v in pal.items():
                if not _HEX.match(str(v)):
                    p.append(f"palette.{k} must be #rrggbb")
            if pal.get("ink") == pal.get("bg") or \
                    pal.get("alert") == pal.get("bg"):
                p.append("palette ink/alert must differ from bg "
                         "(alerts stay visible)")
    if c.get("layout", "graph") not in LAYOUTS:
        p.append(f"layout must be one of {sorted(LAYOUTS)}")
    if c.get("density", "comfortable") not in ("comfortable", "compact"):
        p.append("density must be comfortable or compact")
    if c.get("motion", "reduced") not in ("reduced", "full", "none"):
        p.append("motion must be reduced, full or none")
    r = c.get("refresh_s", 15)
    if isinstance(r, bool) or not isinstance(r, (int, float)) or \
            not math.isfinite(r) or not 5 <= r <= 3600:
        p.append("refresh_s must be 5..3600 (no busy polling)")
    if c.get("confirm_destructive") is False:
        p.append("confirm_destructive stays on; customization never "
                 "removes a safety confirmation")
    return p


def _host(endpoint):
    h = str(endpoint).split("://")[-1].split("/")[0].rsplit("@", 1)[-1]
    return h[1:].split("]")[0] if h.startswith("[") else h.split(":")[0]


def _remote(nodes):
    return [n["id"] for n in nodes if n.get("endpoint")
            and _host(n["endpoint"]) not in ("127.0.0.1", "localhost", "::1")]


def dashboard(nodes, edges, customization=None, now=None):
    """Deterministic payload any UI can render: ring layout by kind,
    status counts, stale flags. Raises ValueError on unsafe input."""
    problems = validate_graph(nodes, edges) + \
        validate_customization(customization)
    if problems:
        raise ValueError("; ".join(problems))
    c = customization or {}
    theme = c.get("theme", "common_table")
    palette = c.get("palette") or THEMES[theme]
    by_kind = {}
    for n in nodes:
        by_kind.setdefault(n["kind"], []).append(n)
    placed, counts = [], {}
    for ring, kind in enumerate(sorted(by_kind)):
        group = sorted(by_kind[kind], key=lambda n: n["id"])
        for i, n in enumerate(group):
            angle = 2 * math.pi * i / max(len(group), 1)
            radius = 0.14 + 0.30 * ring / max(len(by_kind) - 1, 1)
            status = n.get("status", "unknown")
            stale = bool(now and isinstance(n.get("updated_at"),
                         (int, float)) and now - n["updated_at"] > 900
                         and status in ("working", "waiting"))
            shown = "stale" if stale else status
            counts[shown] = counts.get(shown, 0) + 1
            placed.append({
                "id": n["id"], "label": n["label"], "kind": kind,
                "status": shown,
                "x": round(0.5 + radius * math.cos(angle), 4),
                "y": round(0.5 + radius * math.sin(angle), 4)})
    attention = [n["id"] for n in placed
                 if n["status"] in ("blocked", "failed", "stale")]
    return {
        "theme": theme, "palette": palette,
        "layout": c.get("layout", "graph"),
        "density": c.get("density", "comfortable"),
        "motion": c.get("motion", "reduced"),
        "refresh_s": c.get("refresh_s", 15),
        "confirm_destructive": True,
        "nodes": placed,
        "edges": [{"source": e["source"], "target": e["target"],
                   "kind": e.get("kind", "uses")} for e in edges or []],
        "counts": counts, "attention": attention,
        "local_first": not _remote(nodes),
        "remote_nodes": _remote(nodes)}
