"""Approve-every-edit partner gate (original).

Lessons adopted from desktop coding-agent study, rebuilt for KevoRoom:
reads flow, edits/commands ask, upstream keys never reach the agent,
loopback adapter gets a temporary token, provider errors surface safely,
and a validation receipt separates proven from unverified.
"""
import hashlib, hmac, json, re, secrets
from urllib.parse import urlparse

READ_TOOLS = {"read", "glob", "grep", "list", "search"}
ASK_TOOLS = {"edit", "write", "shell", "bash", "delete", "move", "network"}
SECRET_ENV = re.compile(r"(?i)(api[_-]?key|token|secret|password|credential|_key$|auth)")
MAX_BODY = 4 * 1024 * 1024

def decide(tool, approved=False):
    tool = str(tool or "").strip().lower()
    if tool in READ_TOOLS:
        return {"decision": "allow", "reason": "read-only tool"}
    if tool in ASK_TOOLS:
        return {"decision": "allow" if approved else "ask",
                "reason": "approved by user" if approved else "edit/command needs approval"}
    return {"decision": "ask", "reason": "unknown tool defaults to ask"}

def clean_env(env):
    """Strip credential-shaped vars before spawning a partner engine."""
    return {k: v for k, v in dict(env or {}).items()
            if v is not None and not SECRET_ENV.search(str(k))}

def adapter_credential():
    """Temporary loopback credential; upstream key stays in main process."""
    return secrets.token_hex(32)

def check_adapter_token(given, expected):
    return bool(given and expected) and hmac.compare_digest(str(given), str(expected))

def validate_provider(base_url, model):
    u = urlparse(str(base_url or ""))
    local = u.hostname in {"localhost", "127.0.0.1", "::1"}
    if u.scheme != "https" and not (u.scheme == "http" and local):
        raise ValueError("provider must be https, or http on loopback only")
    if not str(model or "").strip():
        raise ValueError("model id required")
    return {"base_url": str(base_url).rstrip("/"), "model": str(model).strip(),
            "local": local}

def choose_provider(own_key_saved, publik_ready):
    if own_key_saved:
        return "own-key"
    return "publik" if publik_ready else "none"

def body_ok(size):
    return 0 <= int(size) < MAX_BODY

def safe_top_up(url, allowed_host="publikhq.com"):
    u = urlparse(str(url or ""))
    if u.scheme == "https" and u.hostname == allowed_host:
        return str(url)
    return None

def payment_error(payload):
    err = (payload or {}).get("error") or {}
    msg = str(err.get("message") or "Balance needed.")[:300]
    link = safe_top_up(err.get("top_up_url"))
    return {"status": 402, "message": msg, **({"top_up_url": link} if link else {})}

def saved_key_label(saved):
    """Show saved state without ever echoing the key."""
    return "Saved — replace to change" if saved else "Not saved"

def validation_receipt(proven, unverified):
    body = {"proven": list(proven), "unverified": list(unverified)}
    body["receipt"] = hashlib.sha256(
        json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]
    return body
