"""Original agent/process/memory graph dashboard core (Dec 16 video harvest).

Mechanisms learned, UI not copied: one glanceable map of agents,
processes, memory, skills, channels; live status states; deep
customization of theme/layout/behaviour. Local-first: pure functions,
no network, no paid service, secrets never enter the payload.
AnF renders this later; KevoRoom owns the shared core.
"""
import math
import re
from urllib.parse import urlparse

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
# Credential shapes only: known prefixes, URL-embedded passwords, and
# keyword assignments (a keyword, a separator or a digit-bearing
# value). Bare ordinary words ("Token budget", "Password manager",
# "Auth 2.0 flow") pass; status phrases ("token is expired",
# "password: required", "secret is sauce") pass.
_STATUS_INNER = (r"ready|expired|valid|invalid|required|missing|"
                 r"empty|set|enabled|disabled|rotated|changed|reset|"
                 r"wrong|correct")
_STATUS_WORDS = "(?:" + _STATUS_INNER + ")"
# Separator/"is" assignment, plus a bare space-separated value only
# when it bears a digit ("password hunter2", not "Password manager").
_ASSIGN = (r"[\"']?\s*(?:[:=]\s*[\"']?(?!" + _STATUS_WORDS +
           r"\b)[^\s\"']+|\bis\s+[\"']?(?!(?:"
           + _STATUS_INNER + r"|sauce|out)\b)[^\s\"']+|"
           r"\s+[\"']?(?=[^\s\"']*\d)[^\s\"']+)")
# "auth" alone takes separator/"is" forms only, so "Auth 2.0" passes.
_ASSIGN_NO_SPACE = _ASSIGN.rsplit("|", 1)[0] + ")"
_SECRET = re.compile(
    r"((?<![A-Za-z0-9])(?:sk-[A-Za-z0-9]|(?:sk|rk)_(?:live|test)_|"
    r"whsec_[A-Za-z0-9]{8,}|gh[pousr]_[A-Za-z0-9]{8,}|github_pat_|"
    r"glpat-|xox[baprs]-|xapp-\d|npm_[A-Za-z0-9]{8,}|"
    r"pypi-[A-Za-z0-9_-]{8,}|hf_[A-Za-z0-9]{10,}|gsk_[A-Za-z0-9]{10,}|"
    r"xai-[A-Za-z0-9]{10,}|pplx-[A-Za-z0-9]{10,}|sbp_[A-Za-z0-9]{10,}|"
    r"lin_api_[A-Za-z0-9]{8,}|shpat_[A-Za-z0-9]{8,}|"
    r"sq0atp-[A-Za-z0-9_-]{8,}|dop_v1_[A-Za-z0-9]{8,}|"
    r"r8_[A-Za-z0-9]{16,}|(?:AKIA|ASIA)[0-9A-Z]{16}|"
    r"AIza[0-9A-Za-z_-]{10,}|SG\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}|"
    r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}|-----BEGIN)|"
    r"://[^\s/:@]+:[^\s/@]+@|"
    r"(?<![A-Za-z0-9])(?:x[ _-]?api[ _-]?key|api[ _-]?key|"
    r"access[ _-]?token|refresh[ _-]?token|auth[ _-]?token|token|"
    r"password|passwd|pwd|client[ _-]?secret|secret|"
    r"private[ _-]?key|authorization|credentials?)" + _ASSIGN + "|"
    r"(?<![A-Za-z0-9])auth" + _ASSIGN_NO_SPACE + "|"
    # Bearer values need no digit; exempt ordinary following words.
    r"bearer\s+(?!(?:authentication|authorization|bonds?|"
    r"instruments?|cheques?|checks?|shares?|securities|tokens?|"
    r"credentials?)\b)[A-Za-z0-9._~+/=-]{8,})", re.I)
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_SECRET_KEYS = {"token", "accesstoken", "refreshtoken", "authtoken",
                "apikey", "xapikey", "password", "passwd", "pwd",
                "secret", "clientsecret", "privatekey", "authorization",
                "auth", "credential", "credentials", "bearer"}


def _secret_in(value, seen=None, depth=0):
    """True if any string inside value (dict/list/tuple/set, cycle-safe)
    looks like a credential, or a credential-named field holds any
    value (string or not) other than None/empty-string.
    Non-serializable values are walked, never json-dumped, so malformed
    types cannot crash validation."""
    if depth > 50:  # pathological nesting: refuse, never recurse-crash
        return True
    if isinstance(value, str):
        return bool(_SECRET.search(value))
    if isinstance(value, (bytes, bytearray)):
        return bool(_SECRET.search(bytes(value).decode("utf-8", "ignore")))
    if isinstance(value, dict):
        seen = seen if seen is not None else set()
        if id(value) in seen:
            return False
        seen.add(id(value))
        for k, v in value.items():
            key = re.sub(r"[^a-z0-9]", "", k.lower()) \
                if isinstance(k, str) else ""
            if key in _SECRET_KEYS and v is not None and v != "":
                return True
            if _secret_in(k, seen, depth + 1) or \
                    _secret_in(v, seen, depth + 1):
                return True
        return False
    if isinstance(value, (list, tuple, set, frozenset)):
        seen = seen if seen is not None else set()
        if id(value) in seen:
            return False
        seen.add(id(value))
        return any(_secret_in(v, seen, depth + 1) for v in value)
    return False


def _finite_number(value):
    return not isinstance(value, bool) and (
        isinstance(value, int) or
        (isinstance(value, float) and math.isfinite(value)))


def validate_graph(nodes, edges):
    """Problems list; empty = safe to render. Rejects secrets outright.
    Malformed types are reported as problems, never raised."""
    p, ids = [], set()
    if not isinstance(nodes, (list, tuple)) or not nodes:
        return ["graph needs at least one node"]
    if edges is None:
        edges = []
    elif not isinstance(edges, (list, tuple)):
        p.append("edges must be a list")
        edges = []
    for i, n in enumerate(nodes):
        if not isinstance(n, dict) or \
                not isinstance(n.get("id"), str) or not n["id"].strip() or \
                not isinstance(n.get("label"), str) or \
                not n["label"].strip():
            p.append(f"node {i}: needs non-empty id and label")
            continue
        if n["id"] in ids:
            p.append(f"node {i}: duplicate id {n['id']}")
        ids.add(n["id"])
        if not isinstance(n.get("kind"), str) or n["kind"] not in KINDS:
            p.append(f"node {n['id']}: kind must be one of {sorted(KINDS)}")
        status = n.get("status", "unknown")
        if not isinstance(status, str) or status not in STATUSES:
            p.append(f"node {n['id']}: unknown status {status!r}")
        if _secret_in(n):
            p.append(f"node {n['id']}: secret-like value refused; "
                     "dashboard shows names/status only")
        endpoint = n.get("endpoint")
        if endpoint is not None and endpoint != "":
            if not isinstance(endpoint, str):
                p.append(f"node {n['id']}: endpoint must be a string")
            elif _host(endpoint) not in ("127.0.0.1", "localhost", "::1"):
                if n.get("user_added") is not True:
                    p.append(f"node {n['id']}: non-local endpoint must be "
                             "explicitly user_added (local-first default)")
    for i, e in enumerate(edges):
        if not isinstance(e, dict):
            p.append(f"edge {i}: must be an object")
            continue
        source, target = e.get("source"), e.get("target")
        if not isinstance(source, str) or source not in ids or \
                not isinstance(target, str) or target not in ids:
            p.append(f"edge {i}: source/target must be node ids")
        kind = e.get("kind", "uses")
        if not isinstance(kind, str) or kind not in EDGE_KINDS:
            p.append(f"edge {i}: unknown kind {kind!r}")
        if isinstance(source, str) and source == target:
            p.append(f"edge {i}: self-loop refused")
    return p


def validate_customization(c):
    """Theme/layout/behaviour the user owns; safe defaults, no switches
    that disable safety: confirm_destructive can never be turned off."""
    p = []
    if c is not None and not isinstance(c, dict):
        return ["customization must be an object"]
    c = c or {}
    theme = c.get("theme", "common_table")
    if not isinstance(theme, str) or theme not in THEMES:
        p.append(f"theme must be one of {sorted(THEMES)}")
    pal = c.get("palette")
    if pal is not None:
        if not isinstance(pal, dict) or set(pal) != \
                {"bg", "panel", "ink", "accent", "alert"}:
            p.append("palette needs exactly bg/panel/ink/accent/alert")
        else:
            for k, v in pal.items():
                if not isinstance(v, str) or not _HEX.match(v):
                    p.append(f"palette.{k} must be #rrggbb")
            lowered = {k: v.lower() for k, v in pal.items()
                       if isinstance(v, str)}
            if lowered.get("ink") == lowered.get("bg") or \
                    lowered.get("alert") == lowered.get("bg"):
                p.append("palette ink/alert must differ from bg "
                         "(alerts stay visible)")
    if not isinstance(c.get("layout", "graph"), str) or \
            c.get("layout", "graph") not in LAYOUTS:
        p.append(f"layout must be one of {sorted(LAYOUTS)}")
    if c.get("density", "comfortable") not in ("comfortable", "compact") \
            or not isinstance(c.get("density", "comfortable"), str):
        p.append("density must be comfortable or compact")
    if c.get("motion", "reduced") not in ("reduced", "full", "none") \
            or not isinstance(c.get("motion", "reduced"), str):
        p.append("motion must be reduced, full or none")
    r = c.get("refresh_s", 15)
    # Range check alone rejects nan/inf/huge ints without float overflow.
    if isinstance(r, bool) or not isinstance(r, (int, float)) or \
            not 5 <= r <= 3600:
        p.append("refresh_s must be 5..3600 (no busy polling)")
    if "confirm_destructive" in c and \
            c["confirm_destructive"] is not True:
        p.append("confirm_destructive stays on; customization never "
                 "removes a safety confirmation")
    return p


def _host(endpoint):
    if not isinstance(endpoint, str):
        return ""
    try:
        return urlparse(endpoint if "://" in endpoint
                        else "//" + endpoint).hostname or ""
    except ValueError:  # malformed bracketed host etc.
        return ""


def _remote(nodes):
    return [n["id"] for n in nodes if isinstance(n.get("endpoint"), str)
            and n["endpoint"]
            and _host(n["endpoint"]) not in ("127.0.0.1", "localhost", "::1")]


def dashboard(nodes, edges, customization=None, now=None):
    """Deterministic payload any UI can render: ring layout by kind,
    status counts, stale flags. Raises ValueError on unsafe input."""
    problems = validate_graph(nodes, edges) + \
        validate_customization(customization)
    if problems:
        raise ValueError("; ".join(problems))
    if now is not None and not _finite_number(now):
        raise ValueError("now must be a finite number")
    c = customization or {}
    theme = c.get("theme", "common_table")
    # Copy (and normalize case) so mutating the payload can never
    # mutate THEMES or the caller's customization dict.
    palette = {k: v.lower() for k, v in
               (c.get("palette") or THEMES[theme]).items()}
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
            stale = False
            if now is not None and _finite_number(n.get("updated_at")) \
                    and status in ("working", "waiting"):
                try:
                    stale = now - n["updated_at"] > 900
                except OverflowError:  # huge int vs float
                    stale = now > n["updated_at"]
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
