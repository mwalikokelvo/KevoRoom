"""Security coverage ledger + synthetic validators (Dec 17 batch).

Method lesson from the audit videos, in our own code: an automated
finding is a lead, not proof, so every class carries checked/how/when
per repo and a verdict of confirmed, needs-validation or rejected.
Read-only audit is the default; executing anything against a system is
a separate approval this module cannot grant. Validators below are
pure functions over caller-supplied values (synthetic in tests) -- no
network, no probing, no third-party targets. ship_check.py lists
pre-ship hygiene and guard/ blocks catastrophic repo patterns; this
is the coverage record plus the cheap checks neither had.
"""
import hashlib
import hmac
import ipaddress
import re
import time
from urllib.parse import urlparse

# 18 common hole classes from the study, paraphrased, + our own seven.
CLASSES = (
    "secrets_in_client", "cross_user_data", "client_trusted_amounts",
    "debug_on", "unvalidated_input", "env_exposed", "plain_passwords",
    "no_https", "no_rate_limit", "cors_wildcard", "no_timeouts",
    "secrets_in_logs", "sql_injection", "xss", "csrf", "ssrf",
    "insecure_upload", "verbose_errors",
    "path_traversal", "supply_chain", "idor", "rate_limit_abuse",
    "localhost_binding", "android_permissions", "webhook_replay",
)
REPOS = ("AnF", "AnFBooks", "AnFSpanish", "KevoRoom")
VERDICTS = ("confirmed", "needs_validation", "rejected", "clean")
_WILDCARD = "0.0.0" + ".0"


def ledger_entry(repo, hole, verdict, how, when, evidence=""):
    if repo not in REPOS:
        raise ValueError(f"repo must be one of {REPOS}")
    if hole not in CLASSES:
        raise ValueError(f"unknown class {hole!r}")
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {VERDICTS}")
    for v, n in ((how, "how"), (when, "when")):
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f"{n} required: checked means how and when")
    if verdict in ("confirmed", "rejected") and not str(evidence).strip():
        raise ValueError("confirmed/rejected need evidence; a lead alone "
                         "stays needs_validation")
    return {"repo": repo, "class": hole, "verdict": verdict, "how": how,
            "when": when, "evidence": evidence, "mode": "read_only"}


def coverage(entries):
    """Per-repo coverage with the unchecked classes named. 100 percent
    of a list is not 'secure' and the record says so."""
    if not isinstance(entries, list):
        raise ValueError("entries must be a list")
    out = {}
    for repo in REPOS:
        mine = {e["class"]: e for e in entries if e.get("repo") == repo}
        out[repo] = {
            "checked": len(mine), "of": len(CLASSES),
            "unchecked": [c for c in CLASSES if c not in mine],
            "confirmed": [c for c, e in mine.items()
                          if e["verdict"] == "confirmed"],
            "needs_validation": [c for c, e in mine.items()
                                 if e["verdict"] == "needs_validation"]}
    return {"repos": out, "note": "coverage of a list, not proof of safety",
            "execution": "separate approval, never implied by an audit"}


# -- synthetic validators: pure, local, no network ------------------------

def ssrf_check(url, allowed_hosts=()):
    """Outbound URL gate: https only, no private/loopback/link-local/
    metadata addresses, no credentials in the URL, allowlist wins.
    Hostnames are not resolved here (no network); the caller must
    re-check the resolved address at fetch time -- stated, not hidden."""
    if not isinstance(url, str):
        raise ValueError("url must be a string")
    p = urlparse(url)
    if p.scheme != "https" or not p.hostname:
        return {"ok": False, "why": "https with a host only"}
    if p.username or p.password:
        return {"ok": False, "why": "credentials in URL"}
    host = p.hostname.lower()
    if allowed_hosts and host not in {h.lower() for h in allowed_hosts}:
        return {"ok": False, "why": "host not on allowlist"}
    if host in ("localhost",) or host.endswith((".local", ".internal")):
        return {"ok": False, "why": "local hostname"}
    if re.fullmatch(r"[0-9]+|0x[0-9a-f]+|[0-9.]+", host) and \
            not re.fullmatch(r"(\d{1,3}\.){3}\d{1,3}", host):
        return {"ok": False, "why": "numeric/hex host encoding"}
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return {"ok": True, "host": host,
                "caveat": "re-check resolved IP at fetch time"}
    if not ip.is_global:
        return {"ok": False, "why": "non-global address "
                "(private/loopback/metadata)"}
    return {"ok": True, "host": host}


def cors_check(origin, allowed_origins, credentials=False):
    """Exact origin match only. Wildcard never passes, with or without
    credentials; a suffix lookalike is not the origin."""
    if not isinstance(allowed_origins, (list, tuple)):
        raise ValueError("allowed_origins must be a list")
    if "*" in allowed_origins:
        return {"ok": False, "why": "wildcard origin configured"}
    return {"ok": origin in allowed_origins,
            "why": None if origin in allowed_origins else "origin not exact"}


def webhook_check(secret, body, signature, timestamp, now=None,
                  window_seconds=300, seen_ids=(), event_id=None):
    """HMAC over timestamp+body, fresh window, replay by event id.
    hardening.verify_github_signature covers GitHub's header; this is
    the generic replay-aware contract for our own webhooks."""
    if not secret or not isinstance(body, (bytes, bytearray)):
        return {"ok": False, "why": "missing secret or raw body"}
    now = time.time() if now is None else now
    if not isinstance(timestamp, (int, float)) \
            or isinstance(timestamp, bool):
        return {"ok": False, "why": "bad timestamp"}
    if abs(now - timestamp) > window_seconds:
        return {"ok": False, "why": "stale or future timestamp"}
    if event_id is not None and event_id in set(seen_ids):
        return {"ok": False, "why": "replayed event id"}
    expected = hmac.new(str(secret).encode(),
                        f"{int(timestamp)}.".encode() + bytes(body),
                        hashlib.sha256).hexdigest()
    ok = isinstance(signature, str) and hmac.compare_digest(
        expected, signature.strip().removeprefix("sha256="))
    return {"ok": ok, "why": None if ok else "signature mismatch"}


_MAGIC = {"png": b"\x89PNG\r\n\x1a\n", "jpg": b"\xff\xd8\xff",
          "pdf": b"%PDF-", "zip": b"PK\x03\x04", "epub": b"PK\x03\x04",
          "mp3": b"ID3"}


def import_check(data, claimed_ext, max_bytes=50_000_000,
                 zip_entries=None, zip_uncompressed=None):
    """Magic bytes over extensions, size cap, zip-bomb limits. Text
    formats must actually decode as text."""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("data must be bytes")
    ext = str(claimed_ext).lower().lstrip(".")
    if len(data) > max_bytes:
        return {"ok": False, "why": f"over {max_bytes} bytes"}
    if ext in ("txt", "md", "csv", "json"):
        try:
            bytes(data).decode("utf-8")
        except UnicodeDecodeError:
            return {"ok": False, "why": "claimed text is not utf-8"}
        if b"\x00" in data:
            return {"ok": False, "why": "NUL bytes in text"}
        return {"ok": True, "kind": ext}
    magic = _MAGIC.get(ext)
    if magic is None:
        return {"ok": False, "why": f"format {ext} not accepted"}
    if not bytes(data).startswith(magic) and not (
            ext == "mp3" and bytes(data[:2]) in (b"\xff\xfb", b"\xff\xf3")):
        return {"ok": False, "why": "magic bytes do not match extension"}
    if ext in ("zip", "epub"):
        if zip_entries is None or zip_uncompressed is None:
            return {"ok": False, "why": "archive limits unmeasured"}
        if zip_entries > 5000 or zip_uncompressed > 500_000_000 \
                or (len(data) and zip_uncompressed / len(data) > 100):
            return {"ok": False, "why": "archive expansion limits exceeded"}
    return {"ok": True, "kind": ext}


def field_allowlist(payload, allowed):
    """Mass-assignment gate: unknown fields are refused by name, and
    privilege-shaped fields are never allowlistable from a client."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be a dict")
    privileged = {"admin", "is_admin", "role", "owner", "verified",
                  "balance", "price_cents"}
    allowed = set(allowed) - privileged
    refused = sorted(set(payload) - allowed)
    return {"ok": not refused, "refused": refused,
            "clean": {k: v for k, v in payload.items() if k in allowed}}


def client_admin_flag(payload, server_role):
    """A client saying admin is data about the client, not authority."""
    claimed = isinstance(payload, dict) and bool(
        payload.get("admin") or payload.get("is_admin")
        or payload.get("role") == "admin")
    return {"admin": server_role == "admin", "client_claimed": claimed,
            "trusted": False}


def csrf_check(method, origin, host, token_ok=False):
    """State-changing requests need same-origin (exact) or a valid
    token; a missing Origin on a POST is not a pass."""
    if str(method).upper() in ("GET", "HEAD", "OPTIONS"):
        return {"ok": True, "why": "safe method"}
    if token_ok is True:
        return {"ok": True, "why": "token"}
    if not origin:
        return {"ok": False, "why": "no Origin on state-changing request"}
    return {"ok": urlparse(origin).netloc == host,
            "why": None if urlparse(origin).netloc == host
            else "cross-origin"}


def binding_check(host):
    """Local servers bind loopback; anything else needs the user's
    explicit decision and an auth story first."""
    if host in ("127.0.0.1", "::1", "localhost"):
        return {"ok": True, "scope": "loopback"}
    return {"ok": False, "scope": "network" if host != _WILDCARD
            else "all interfaces",
            "why": "network exposure needs user decision + auth"}


def android_permissions(requested, justified):
    """Every permission justified by a feature the user asked for;
    the rest are refused, sensitive ones called out."""
    sensitive = {"RECORD_AUDIO", "CAMERA", "READ_CONTACTS",
                 "ACCESS_FINE_LOCATION", "READ_SMS", "MANAGE_EXTERNAL_STORAGE"}
    req, jus = set(requested), set(justified)
    return {"ok": req <= jus, "unjustified": sorted(req - jus),
            "sensitive": sorted(req & sensitive)}


def traversal_check(name):
    """A supplied filename stays a filename: no separators, no dots
    games, no absolute or drive paths (Windows shapes included)."""
    if not isinstance(name, str) or not name.strip():
        return {"ok": False, "why": "empty name"}
    if name.split(".")[0].upper() in {"CON","PRN","AUX","NUL"} or \
            re.fullmatch(r"(?i)(com|lpt)[1-9](\..*)?", name):
        return {"ok": False, "why": "reserved device name"}
    if re.search(r"[/\\]|\.\.|^[a-zA-Z]:|^\.|[\x00-\x1f]|\s$|\.$", name):
        return {"ok": False, "why": "path shape in filename"}
    return {"ok": True, "name": name}
