"""Mass-assignment guard for the network surface. Stdlib only.

Rule: a request body is never saved straight into a record. Handlers
pick named fields, role/owner are set server-side, and privileged
fields a client supplies are dropped at the dispatch boundary before
any handler runs. The probe helpers generate the hostile payloads the
test suite fires at real endpoints, so a future handler that starts
trusting the whole body fails CI instead of shipping.

Queue card: queue/anfroom-mass-assignment-probe.md (spine). The probe
tool there proved the shape; this module is the app wiring.
"""

# Fields a client must never set on a record it creates or updates.
# Server code sets these itself (or they do not exist here at all).
PRIVILEGED_FIELDS = (
    "isAdmin", "is_admin", "is_owner", "role", "plan",
    "user_id", "userId", "owner_id", "ownerId",
    "id", "created_at", "verified", "balance",
)

# Methods where a privileged-sounding name is a legitimate, validated
# parameter rather than a record field. register_agent: the owner
# invites with an explicit role and inviting another owner is refused
# in the handler; bootstrap ignores it and server-sets "owner".
# mission_event / session_append: role labels the event/message, it
# never changes the actor's own role.
METHOD_EXCEPTIONS = {
    "register_agent": frozenset({"role"}),
    "mission_event": frozenset({"role"}),
    "session_append": frozenset({"role"}),
}


def filter_fields(body, allowed):
    """(kept, dropped): only allowlisted keys survive."""
    kept = {k: v for k, v in body.items() if k in allowed}
    dropped = sorted(k for k in body if k not in allowed)
    return kept, dropped


def strip_privileged(method, args):
    """Drop privileged top-level fields for one dispatch method.

    Returns (clean_args, dropped_names). Nested payloads (spec, body,
    envelope) are content, not record fields, and pass through; the
    handlers that consume them pick named fields themselves.
    """
    if not isinstance(args, dict):
        return args, []
    keep = METHOD_EXCEPTIONS.get(method, frozenset())
    dropped = sorted(k for k in args
                     if k in PRIVILEGED_FIELDS and k not in keep)
    if not dropped:
        return args, []
    return {k: v for k, v in args.items() if k not in dropped}, dropped


def probe_cases(base, allowed=()):
    """One hostile payload per privileged field not allowlisted."""
    return [{**base, f: True if f.startswith("is") else "admin"}
            for f in PRIVILEGED_FIELDS if f not in allowed]


def audit(handler, base, allowed=()):
    """handler(payload) -> saved record. FAIL if a privileged field
    the client supplied survives into the record."""
    leaked = []
    cases = probe_cases(base, allowed)
    for payload in cases:
        saved = handler(dict(payload))
        leaked += [f for f in PRIVILEGED_FIELDS
                   if f in saved and f not in allowed]
    return {"probes": len(cases), "leaked": sorted(set(leaked)),
            "verdict": "FAIL" if leaked else "PASS"}
