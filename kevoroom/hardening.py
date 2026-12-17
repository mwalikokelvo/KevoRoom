"""Hardening utilities: backup/restore, rate limits, webhook signatures.

Stdlib only. Secrets are supplied by the caller/environment and are never
stored in the room database or written to disk by this module.
"""
import hashlib, hmac, ipaddress, json, os, re, sqlite3, threading, time
from pathlib import Path
from urllib.parse import urlparse

from .imports import loads_bounded

MANIFEST_SUFFIX = ".manifest.json"

def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def _ro_uri(path):
    # as_uri() percent-encodes ?, # and friends; an f-string URI let a
    # crafted filename change the query (mode=ro could be lost).
    return Path(path).resolve().as_uri() + "?mode=ro"

def _integrity(path):
    db = sqlite3.connect(_ro_uri(path), uri=True)
    try:
        result = db.execute("PRAGMA integrity_check").fetchone()[0]
        # A checksum is not authenticity: anyone can craft a DB plus a
        # matching manifest. The app schema has no triggers, views or
        # virtual tables, so a backup carrying them is not ours --
        # refuse it here, before verify/restore can hand it to the app
        # where a trigger would run on the next write.
        bad = [r[0] for r in db.execute(
            "SELECT type || ' ' || name FROM sqlite_master "
            "WHERE type IN ('trigger', 'view') "
            "OR (type='table' AND sql LIKE 'CREATE VIRTUAL TABLE%')")]
        if bad:
            raise ValueError(
                "backup carries triggers/views/virtual tables the app "
                f"never creates; refusing: {', '.join(sorted(bad)[:5])}")
        tables = [r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        counts = {}
        for name in tables:
            quoted = '"' + str(name).replace('"', '""') + '"'
            counts[name] = db.execute(
                f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]
        return result, counts
    finally:
        db.close()

def backup_database(source, destination):
    """Consistent SQLite backup + SHA-256 manifest. Refuses overwrite."""
    source, destination = Path(source), Path(destination)
    if not source.is_file():
        raise ValueError("source database does not exist")
    if destination.exists() or destination.is_symlink() or Path(str(destination) + MANIFEST_SUFFIX).exists() or Path(str(destination) + MANIFEST_SUFFIX).is_symlink():
        raise ValueError("backup destination already exists; refusing overwrite")
    destination.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(_ro_uri(source), uri=True)
    dst = sqlite3.connect(destination)
    try:
        src.backup(dst)
    finally:
        dst.close(); src.close()
    try:
        integrity, counts = _integrity(destination)
        if integrity != "ok":
            raise ValueError(f"backup integrity check failed: {integrity}")
        manifest = {"format": 1, "created": int(time.time()),
                    "sha256": _sha256(destination), "integrity": integrity,
                    "tables": counts}
        Path(str(destination) + MANIFEST_SUFFIX).write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        try:
            os.chmod(destination, 0o600)
            os.chmod(str(destination) + MANIFEST_SUFFIX, 0o600)
        except OSError:
            pass  # Windows ACLs are the operator's boundary
        return manifest
    except Exception:
        destination.unlink(missing_ok=True)
        Path(str(destination) + MANIFEST_SUFFIX).unlink(missing_ok=True)
        raise

def verify_backup(backup):
    backup = Path(backup)
    manifest_path = Path(str(backup) + MANIFEST_SUFFIX)
    if not backup.is_file() or not manifest_path.is_file():
        raise ValueError("backup or manifest missing")
    with manifest_path.open("rb") as fh:
        raw = fh.read(1_000_001)
    manifest = loads_bounded(raw)
    if not isinstance(manifest, dict):
        raise ValueError("backup manifest must be an object")
    if manifest.get("format") != 1:
        raise ValueError("unsupported backup manifest format")
    if not hmac.compare_digest(str(manifest.get("sha256", "")), _sha256(backup)):
        raise ValueError("backup checksum mismatch")
    integrity, counts = _integrity(backup)
    if integrity != "ok":
        raise ValueError(f"backup integrity check failed: {integrity}")
    if counts != manifest.get("tables"):
        raise ValueError("backup table counts differ from manifest")
    return manifest

def restore_database(backup, destination):
    """Verified restore to a NEW path only; never overwrites a live DB."""
    backup, destination = Path(backup), Path(destination)
    if destination.exists() or destination.is_symlink():
        raise ValueError("restore destination exists; refusing overwrite")
    manifest = verify_backup(backup)
    destination.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(_ro_uri(backup), uri=True)
    dst = sqlite3.connect(destination)
    try:
        src.backup(dst)
    finally:
        dst.close(); src.close()
    try:
        integrity, counts = _integrity(destination)
        if integrity != "ok" or counts != manifest["tables"]:
            raise ValueError("restored database failed verification")
        try: os.chmod(destination, 0o600)
        except OSError: pass
        return {"ok": True, "integrity": integrity, "tables": counts}
    except Exception:
        destination.unlink(missing_ok=True)
        raise

class RateLimitError(PermissionError):
    """429 with the wait attached, so the handler can send a real
    Retry-After instead of leaving clients to guess and herd."""
    def __init__(self, retry_after):
        super().__init__("rate limit exceeded; retry later")
        self.retry_after = max(1, int(retry_after))

class RateLimiter:
    """Small in-memory fixed-window limiter (per process; documented)."""
    def __init__(self, limits=None, clock=time.monotonic):
        self.limits = limits or {"default": (120, 60), "register_agent": (10, 60),
                                 "github_event": (60, 60), "webhook": (60, 60),
                                 # Pre-parse bucket: above the 120 default
                                 # so a working partner never meets it,
                                 # low enough that unauthenticated bodies
                                 # are throttled before the JSON parser.
                                 "body": (180, 60),
                                 "auth_failure": (20, 60)}
        self.clock = clock
        self.lock = threading.Lock()
        self.buckets = {}

    def check(self, key, category="default"):
        limit, window = self.limits.get(category, self.limits["default"])
        now = self.clock()
        with self.lock:
            # Hard cap: prune expired, then fail closed for new keys rather
            # than growing memory without bound under key rotation.
            if len(self.buckets) >= 10000 and (key, category) not in self.buckets:
                self.buckets = {k: v for k, v in self.buckets.items()
                                if now - v[0] < self.limits.get(k[1], self.limits["default"])[1]}
                if len(self.buckets) >= 10000:
                    raise RateLimitError(window)
            start, count = self.buckets.get((key, category), (now, 0))
            if now - start >= window:
                start, count = now, 0
            count += 1
            self.buckets[(key, category)] = (start, count)
            if count > limit:
                raise RateLimitError(window - (now - start) + 1)
            return {"limit": limit, "remaining": limit - count,
                    "reset_seconds": max(0, int(window - (now - start)))}

def verify_github_signature(secret, body, signature_header):
    """GitHub X-Hub-Signature-256 verification over the RAW request body."""
    if not secret or not isinstance(body, (bytes, bytearray)):
        return False
    if not isinstance(signature_header, str) or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(
        secret.encode(), bytes(body), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip())

# -- Host / Origin validation (DNS rebinding + cross-origin) --------------
# The server binds loopback only, but loopback is not a browser boundary:
# any web page can aim requests at 127.0.0.1, and a rebinding hostname
# resolves to loopback while keeping the attacker's origin. So the Host
# header must be on an allowlist (loopback names by default, plus hosts
# the owner configures for an HTTPS tunnel/proxy), and a state-changing
# request that carries an Origin must be same-origin or exactly
# allowlisted. There are no cookies: a non-browser partner authenticates
# with a Bearer header and sends no Origin, and that stays allowed --
# requiring an Origin would break every partner for no gain, while a
# browser cannot suppress Origin on a cross-origin POST or attach an
# Authorization header without a preflight this server refuses.
# CORS: no wildcard ever, no credentials mode; an exactly configured
# origin is echoed back, everything else gets no CORS headers at all.
# Forwarded headers are ignored unless KEVOROOM_TRUST_FORWARDED=1 (a
# proxy the owner runs), and even then the forwarded host must be on
# the same allowlist. X-Forwarded-For is never trusted for rate limits.

DEFAULT_ALLOWED_HOSTS = ("localhost", "127.0.0.1", "::1")
_HOSTNAME_RE = re.compile(
    r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}"
    r"[a-z0-9])?)*")


def parse_host(value):
    """Strict Host-header parse -> (hostname, port|None), else ValueError.

    Rejects userinfo, paths, whitespace, underscores, trailing dots,
    non-ASCII (configure the punycode form), numeric-host encodings
    (2130706433, 0x7f000001, 0177.0.0.1) and out-of-range ports --
    every spelling of an address except the canonical one.
    """
    if not isinstance(value, str) or not value or len(value) > 300 \
            or value != value.strip() or not value.isascii() \
            or any(c in value for c in " \t/@\\#?%_"):
        raise ValueError("bad host")
    port = None
    if value.startswith("["):
        end = value.find("]")
        if end < 0:
            raise ValueError("bad host")
        host, rest = value[1:end].lower(), value[end + 1:]
        if rest:
            if not rest.startswith(":"):
                raise ValueError("bad host")
            port = rest[1:]
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            raise ValueError("bad host") from None
        if ip.version != 6:
            raise ValueError("bad host")
        host = ip.compressed  # canonical: [0:0:0:0:0:0:0:1] -> ::1
    else:
        if value.count(":") > 1:
            raise ValueError("bad host")  # bare IPv6 needs brackets
        host, sep, p = value.partition(":")
        if sep and not p:
            raise ValueError("bad host")
        port = p or None
        host = host.lower()
        if re.fullmatch(r"[0-9.]+|0x[0-9a-f]+", host):
            try:
                ip = ipaddress.ip_address(host)
            except ValueError:
                raise ValueError("bad host") from None
            if str(ip) != host:
                raise ValueError("bad host")
        elif not _HOSTNAME_RE.fullmatch(host):
            raise ValueError("bad host")
    if port is not None:
        if not re.fullmatch(r"[0-9]{1,5}", port) \
                or not 1 <= int(port) <= 65535:
            raise ValueError("bad host")
        port = int(port)
    return host, port


def _parse_origin(value):
    """Exact origin -> (scheme, host, effective_port), else ValueError."""
    if not isinstance(value, str) or not value or value == "null" \
            or len(value) > 300 or value != value.strip():
        raise ValueError("bad origin")
    p = urlparse(value)
    if p.scheme not in ("http", "https") or not p.netloc \
            or p.path not in ("", "/") or p.query or p.fragment \
            or p.username or p.password:
        raise ValueError("bad origin")
    host, port = parse_host(p.netloc)
    return p.scheme, host, port or (443 if p.scheme == "https" else 80)


class WebPolicy:
    """Host/Origin allowlists from the environment; bad config fails
    at startup, never silently widens.

    KEVOROOM_ALLOWED_HOSTS    comma list, host or host:port (a bare
                              host allows any port; pin the port for a
                              tunnel if you know it). Loopback names
                              are always allowed.
    KEVOROOM_ALLOWED_ORIGINS  comma list of exact origins
                              (https://room.example). No wildcards.
    KEVOROOM_TRUST_FORWARDED  1 only behind a proxy the owner runs;
                              X-Forwarded-Host then replaces Host and
                              must still be allowlisted.
    """

    def __init__(self, environ=None):
        env = os.environ if environ is None else environ
        self.hosts = {(h, None) for h in DEFAULT_ALLOWED_HOSTS}
        for entry in env.get("KEVOROOM_ALLOWED_HOSTS", "").split(","):
            entry = entry.strip()
            if entry:
                if "*" in entry:
                    raise ValueError("wildcard allowed host refused")
                self.hosts.add(parse_host(entry))
        self.origins = set()
        for entry in env.get("KEVOROOM_ALLOWED_ORIGINS", "").split(","):
            entry = entry.strip()
            if entry:
                if "*" in entry:
                    raise ValueError("wildcard allowed origin refused")
                self.origins.add(_parse_origin(entry))
        self.trust_forwarded = env.get(
            "KEVOROOM_TRUST_FORWARDED", "").strip() in ("1", "true")

    def host_allowed(self, host, port):
        if (host, None) in self.hosts or (host, port) in self.hosts:
            return True
        # A browser omits :80/:443, so a host pinned to a default port
        # must still match the bare Host it actually sends.
        return port is None and any(
            (host, p) in self.hosts for p in (80, 443))

    @staticmethod
    def _same_site(origin, host, port):
        """Origin matches the (allowlisted) Host: same hostname, same
        port. A Host without a port means a browser used 80/443, so
        only those origin ports match -- another local app on
        localhost:9999 is a different origin and stays out, and an
        explicit :80 never matches a :443 origin. A bare Host behind
        an HTTPS tunnel still matches its https origin, and an
        attacker cannot own the allowlisted host."""
        if origin[1] != host:
            return False
        if port is None:  # bare Host: browser omitted 80 or 443
            return origin[2] in (80, 443)
        return origin[2] == port  # explicit :80 is not :443

    def _header(self, headers, name):
        values = (headers.get_all(name) or []) if hasattr(headers, "get_all") \
            else ([headers[name]] if headers.get(name) else [])
        if len(values) > 1:
            raise PermissionError(f"duplicate {name} header refused")
        return values[0] if values else None

    def check(self, method, path, headers, has_bearer=False,
              bootstrap_open=False):
        """Validate one request. Returns the exact configured origin to
        echo in CORS headers, or None. Raises PermissionError (403)."""
        if self._header(headers, "Upgrade"):
            # No WebSocket surface exists; refuse the upgrade outright
            # rather than letting one appear unaudited later.
            raise PermissionError("websocket/upgrade not supported")
        raw_host = None
        if self.trust_forwarded:
            raw_host = self._header(headers, "X-Forwarded-Host")
            if raw_host and "," in raw_host:
                raise PermissionError("forwarded host chain refused")
        raw_host = raw_host or self._header(headers, "Host")
        if not raw_host:
            raise PermissionError("host header required")
        try:
            host, port = parse_host(raw_host)
        except ValueError:
            raise PermissionError("host not allowed") from None
        if not self.host_allowed(host, port):
            raise PermissionError(
                "host not allowed (set KEVOROOM_ALLOWED_HOSTS for a "
                "tunnel/proxy hostname)")
        if path == "/webhooks/github" and \
                str(method).upper() not in ("GET", "HEAD", "OPTIONS"):
            return None  # HMAC-signed, no browser; Host check ran,
            # Origin/Referer/Bearer genuinely exempt (signature decides)
        origin_raw = self._header(headers, "Origin")
        cors = None
        origin = None
        if origin_raw:
            try:
                origin = _parse_origin(origin_raw)
            except ValueError:
                raise PermissionError("origin not allowed") from None
            if origin in self.origins:
                cors = origin_raw.rstrip("/")
            elif not self._same_site(origin, host, port):
                raise PermissionError("origin not allowed")
        if str(method).upper() in ("GET", "HEAD", "OPTIONS"):
            return cors
        if origin is None:
            referer = self._header(headers, "Referer")
            if referer:
                try:
                    p = urlparse(referer)
                    ref = _parse_origin(f"{p.scheme}://{p.netloc}")
                except ValueError:
                    raise PermissionError("referer not allowed") from None
                if ref not in self.origins and \
                        not self._same_site(ref, host, port):
                    raise PermissionError("referer not allowed")
            if not has_bearer and not bootstrap_open:
                raise PermissionError(
                    "state-changing request without Origin needs an "
                    "Authorization: Bearer header (partner API); "
                    "browsers must send a same-origin Origin")
        return cors


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(prog="python -m kevoroom.hardening")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("backup", "restore"):
        s = sub.add_parser(name); s.add_argument("source"); s.add_argument("destination")
    s = sub.add_parser("verify"); s.add_argument("source")
    a = p.parse_args(argv)
    if a.cmd == "backup": result = backup_database(a.source, a.destination)
    elif a.cmd == "restore": result = restore_database(a.source, a.destination)
    else: result = verify_backup(a.source)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
