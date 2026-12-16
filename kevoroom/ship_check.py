"""Ship checklist core: 22 things before ship (Dec 16, 2026 harvest).

Original implementation of generic pre-ship hygiene mechanisms.
A starting list, not a promise: every item needs evidence, and
'unverified' is an honest state, never silently counted as pass.
No network, no execution; evaluation is over caller-supplied evidence.
"""

# id, title, applies_to (app kinds), evidence hint
ITEMS = [
    ("S01", "API keys stay server-side / never in client bundle",
     {"web", "native", "local"}, "secret scan clean; keys via server or user vault"),
    ("S02", "A signed-in user sees only their own data",
     {"web", "native"}, "authz tests: cross-user read/write denied"),
    ("S03", "Never trust price/amounts the client sends",
     {"web", "native"}, "server recomputes totals; client amount ignored"),
    ("S04", "Debug mode off before going live",
     {"web", "native", "local"}, "release build flags checked"),
    ("S05", "Validate every form/input on the server side",
     {"web", "native", "local"}, "server/local core rejects bad input, not just UI"),
    ("S06", ".env and secret files hidden from the web/repo",
     {"web", "native", "local"}, "gitignore + secret scan + no static serving"),
    ("S07", "Passwords hashed, never plain text",
     {"web", "native"}, "argon2/bcrypt/scrypt; no reversible storage"),
    ("S08", "Whole app served over HTTPS (or loopback only)",
     {"web", "native", "local"}, "https everywhere; local binds 127.0.0.1"),
    ("S09", "Rate-limit sign-in and password reset",
     {"web", "native"}, "throttle + lockout/backoff tested"),
    ("S10", "CORS locked to your own site",
     {"web"}, "no wildcard origin with credentials"),
    ("S11", "Timeouts on external API calls",
     {"web", "native", "local"}, "every outbound call has a deadline"),
    ("S12", "Never log tokens or passwords",
     {"web", "native", "local"}, "log redaction; grep logs clean"),
    ("S13", "Skeleton/loading state while content loads",
     {"web", "native", "local"}, "no blank/frozen screen on slow load"),
    ("S14", "Images in a modern format, sized for use",
     {"web", "native"}, "webp/avif or compressed; no multi-MB heroes"),
    ("S15", "Paginate or virtualise long lists",
     {"web", "native", "local"}, "bounded queries/renders"),
    ("S16", "Slow work off the request/UI path",
     {"web", "native", "local"}, "background job/queue; UI stays responsive"),
    ("S17", "Lazy-load images below the fold",
     {"web", "native"}, "loading=lazy / deferred decode"),
    ("S18", "Strip test accounts and debug flags",
     {"web", "native", "local"}, "no seeded creds or debug toggles shipped"),
    ("S19", "Hide stack traces on error pages",
     {"web", "native", "local"}, "friendly error + correlation id only"),
    ("S20", "Cap upload size and file type",
     {"web", "native", "local"}, "size/type/extension allowlist enforced"),
    ("S21", "Directory listing off",
     {"web"}, "no index of uploads/static dirs"),
    ("S22", "Test those checks, then send a report",
     {"web", "native", "local"}, "this report, evidence attached, gaps named"),
]

STATES = {"pass", "fail", "na", "unverified"}


def applicable(kind):
    return [i for i in ITEMS if kind in i[2]]


def evaluate(kind, evidence):
    """evidence: {item_id: (state, note)}. Missing = unverified.

    Returns (rows, verdict). Verdict is 'ready' only when every
    applicable item passes or is justified na; any fail blocks;
    unverified means not ready to claim, however green CI looks.
    """
    if kind not in {"web", "native", "local"}:
        raise ValueError(f"unknown app kind {kind!r}")
    rows = []
    for iid, title, kinds, hint in ITEMS:
        if kind not in kinds:
            rows.append((iid, title, "na", "not applicable to " + kind))
            continue
        state, note = (evidence or {}).get(iid, ("unverified", hint))
        if state not in STATES:
            raise ValueError(f"{iid}: bad state {state!r}")
        if state in ("pass", "na") and not str(note).strip():
            raise ValueError(f"{iid}: {state} needs evidence note")
        rows.append((iid, title, state, str(note)))
    states = [r[2] for r in rows]
    if "fail" in states:
        verdict = "blocked"
    elif "unverified" in states:
        verdict = "unverified"
    else:
        verdict = "ready"
    return rows, verdict


def report_md(kind, evidence, app="app"):
    rows, verdict = evaluate(kind, evidence)
    icon = {"pass": "OK", "fail": "FAIL", "na": "n/a",
            "unverified": "UNVERIFIED"}
    lines = [f"# Ship check: {app} ({kind}) — {verdict.upper()}",
             "", "A starting list, not a promise.", ""]
    for iid, title, state, note in rows:
        lines.append(f"- [{icon[state]}] {iid} {title} — {note}")
    return "\n".join(lines) + "\n"
