"""Bounded parsing for anything that arrives from outside.

There is no file upload in Kevo Room: the HTTP surface is JSON only,
backups are local CLI files, and imports are closed JSON/markdown
forms (pinned by tests/test_import_security.py). This module is the
one place outside bytes become objects, so the caps live here instead
of being re-derived per endpoint:

- byte cap before decoding, strict UTF-8;
- nesting depth scanned before json.loads (the C parser recurses, so
  a deep body must be refused before it, not caught after it);
- NaN/Infinity and overflowing floats (1e999) refused -- json.loads
  accepts them and json.dumps would then emit invalid JSON;
- duplicate object keys refused (two readers can disagree on which
  value won);
- total node count capped after parsing, iteratively.

check_public_https_url is the gate for bot public.read URLs. No
executor is wired in the server today (calls are recorded only), so
this is defence in depth: it refuses the SSRF shapes a prefix check
let through. A gate alone cannot stop DNS rebinding -- whoever wires
an executor must still resolve, check every address is global, pin
the connection to the checked address, and re-check redirects.
"""
import ipaddress, json, math, re
from urllib.parse import urlparse

MAX_DEPTH = 32
MAX_NODES = 50_000


def _scan_depth(text, max_depth):
    depth = 0
    in_string = escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            if depth > max_depth:
                raise ValueError(f"json nested deeper than {max_depth}")
        elif ch in "]}":
            depth -= 1


def _no_duplicates(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate json key {key!r}")
        out[key] = value
    return out


def _finite(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("json number out of range")
    return value


def _refuse_constant(name):
    raise ValueError(f"json constant {name} refused")


def loads_bounded(raw, max_bytes=1_000_000, max_depth=MAX_DEPTH,
                  max_nodes=MAX_NODES):
    """json.loads with hard caps. Raises ValueError, never RecursionError."""
    if isinstance(raw, (bytes, bytearray)):
        if len(raw) > max_bytes:
            raise ValueError("json too large")
        try:
            text = bytes(raw).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("json must be utf-8") from exc
    elif isinstance(raw, str):
        if len(raw.encode("utf-8", "ignore")) > max_bytes:
            raise ValueError("json too large")
        text = raw
    else:
        raise ValueError("json must be bytes or text")
    _scan_depth(text, max_depth)
    try:
        value = json.loads(
            text, object_pairs_hook=_no_duplicates, parse_float=_finite,
            parse_constant=_refuse_constant)
    except RecursionError as exc:  # belt: depth scan should have caught it
        raise ValueError("json nested too deeply") from exc
    nodes, stack = 0, [value]
    while stack:
        item = stack.pop()
        nodes += 1
        if nodes > max_nodes:
            raise ValueError(f"json has more than {max_nodes} values")
        if isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return value


_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
_PRIVATE_SUFFIXES = (".local", ".internal", ".home", ".lan", ".intranet",
                     ".corp", ".onion", ".localhost")


def check_public_https_url(url):
    """Refuse SSRF-shaped URLs; return the URL unchanged if it passes.

    https only, no userinfo, port 443 or none, IP literals must be
    globally routable, names must be real multi-label DNS names (this
    also kills numeric encodings: 2130706433, 0x7f000001, 0177.0.0.1,
    127.1 all fail the label/TLD shape).
    """
    if not isinstance(url, str) or not url or len(url) > 2000 \
            or any(ord(c) <= 0x20 or ord(c) == 0x7F for c in url):
        raise ValueError("public.read url must be clean text, max 2000 chars")
    parts = urlparse(url)
    if parts.scheme != "https":
        raise ValueError("public.read takes https urls only")
    if parts.username or parts.password:
        raise ValueError("public.read url must carry no userinfo")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("public.read url has a bad port") from exc
    if port not in (None, 443):
        raise ValueError("public.read url port must be 443")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise ValueError("public.read url needs a host")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None:
        if not address.is_global:
            raise ValueError(
                "public.read refuses private/loopback/link-local addresses")
        return url
    if not host.isascii():
        try:
            host = host.encode("idna").decode("ascii")
        except (UnicodeError, ValueError) as exc:
            raise ValueError("public.read url host is not a DNS name") from exc
    labels = host.split(".")
    if host == "localhost" or host.endswith(_PRIVATE_SUFFIXES) \
            or len(labels) < 2 or len(host) > 253 \
            or not all(_LABEL.fullmatch(label) for label in labels) \
            or not (labels[-1].isalpha() and len(labels[-1]) >= 2
                    or labels[-1].startswith("xn--")):
        raise ValueError("public.read host must be a public DNS name")
    return url
