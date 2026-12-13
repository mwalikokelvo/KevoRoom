"""Hardening utilities: backup/restore, rate limits, webhook signatures.

Stdlib only. Secrets are supplied by the caller/environment and are never
stored in the room database or written to disk by this module.
"""
import hashlib, hmac, json, os, sqlite3, threading, time
from pathlib import Path

MANIFEST_SUFFIX = ".manifest.json"

def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def _integrity(path):
    db = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
    try:
        result = db.execute("PRAGMA integrity_check").fetchone()[0]
        tables = [r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        counts = {t: db.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                  for t in tables}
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
    src = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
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
    manifest = json.loads(manifest_path.read_text())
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
    src = sqlite3.connect(f"file:{backup.resolve()}?mode=ro", uri=True)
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

class RateLimiter:
    """Small in-memory fixed-window limiter (per process; documented)."""
    def __init__(self, limits=None, clock=time.monotonic):
        self.limits = limits or {"default": (120, 60), "register_agent": (10, 60),
                                 "github_event": (60, 60), "webhook": (60, 60)}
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
                    raise PermissionError("rate limit exceeded; retry later")
            start, count = self.buckets.get((key, category), (now, 0))
            if now - start >= window:
                start, count = now, 0
            count += 1
            self.buckets[(key, category)] = (start, count)
            if count > limit:
                raise PermissionError("rate limit exceeded; retry later")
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
