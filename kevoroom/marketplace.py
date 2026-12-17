"""Private marketplace catalogue. Owner-only, free, never public.

Signed, versioned installable units: skills, bot roles, room templates,
adapters, automation recipes. Manifests are Ed25519-signed (vetted
`cryptography` library, same optional dependency as E2EE; the private
signing key never reaches the server). Installs happen only with explicit
owner approval after a permissions diff, run inside declared sandbox
scopes, and can roll back or uninstall. No paid listings, no public
marketplace, and no scope can approve/merge/release/spend.
"""
import base64, hashlib, json, re
from .core import _id, _now, _scan, ALLOWED_SCOPES

KINDS = {"skill", "bot_role", "room_template", "adapter", "automation_recipe"}
FORBIDDEN_SCOPES = {"approve", "merge", "release", "spend", "pay", "decide",
                    "admin", "owner", "public", "publish"}
PAID_FIELDS = {"price", "price_cents", "currency", "payment", "paid",
               "checkout", "stripe", "paypal"}
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
MAX_MANIFEST_BYTES = 65536

SCHEMA = """
CREATE TABLE IF NOT EXISTS catalogue_versions(
 slug TEXT, version TEXT, kind TEXT, name TEXT, description TEXT,
 scopes TEXT, payload TEXT, signer_fingerprint TEXT, manifest TEXT,
 published_by TEXT, created INTEGER, PRIMARY KEY(slug, version));
CREATE TABLE IF NOT EXISTS catalogue_installs(
 slug TEXT PRIMARY KEY, version TEXT, previous_version TEXT,
 scopes TEXT, status TEXT DEFAULT 'installed',
 installed_by TEXT, installed INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS catalogue_history(
 id INTEGER PRIMARY KEY AUTOINCREMENT, slug TEXT, action TEXT,
 from_version TEXT, to_version TEXT, scopes TEXT, actor_id TEXT, created INTEGER);
"""

def _ensure(room):
    room.db.executescript(SCHEMA); room.db.commit()

def _owner(room, actor):
    agent = room._agent(actor["id"])
    if agent["revoked"] or agent["role"] != "owner":
        raise PermissionError("private catalogue is owner only")
    return agent

def _lib():
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey, Ed25519PublicKey)
        from cryptography.hazmat.primitives import serialization
        from cryptography.exceptions import InvalidSignature
    except ImportError as e:  # pragma: no cover
        raise RuntimeError(
            "marketplace signatures need the vetted 'cryptography' library: "
            "pip install -r requirements-e2ee.txt") from e
    return Ed25519PrivateKey, Ed25519PublicKey, serialization, InvalidSignature

def _b64(raw): return base64.b64encode(raw).decode()
def _unb64(text, length, field):
    try: raw = base64.b64decode(str(text).encode(), validate=True)
    except Exception: raise ValueError(f"{field} must be base64")
    if len(raw) != length: raise ValueError(f"{field} must decode to {length} bytes")
    return raw

def signer_fingerprint(public_key_b64):
    raw = _unb64(public_key_b64, 32, "signer_public_key")
    digest = hashlib.sha256(raw).hexdigest()
    return " ".join(digest[i:i + 4] for i in range(0, len(digest), 4))

def canonical_bytes(manifest):
    """Bytes that get signed: whole manifest minus the signature itself."""
    body = {k: v for k, v in manifest.items() if k != "signature"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()

# -- client-side signing helpers (private key stays with the publisher) -----
def generate_signing_key():
    Ed25519PrivateKey, _, serialization, _ = _lib()
    priv = Ed25519PrivateKey.generate()
    priv_raw = priv.private_bytes(serialization.Encoding.Raw,
                                  serialization.PrivateFormat.Raw,
                                  serialization.NoEncryption())
    pub_raw = priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return {"private_key": _b64(priv_raw), "public_key": _b64(pub_raw),
            "fingerprint": signer_fingerprint(_b64(pub_raw))}

def sign_manifest(manifest, private_key_b64):
    Ed25519PrivateKey, _, _, _ = _lib()
    priv = Ed25519PrivateKey.from_private_bytes(
        _unb64(private_key_b64, 32, "private_key"))
    pub_raw = priv.public_key().public_bytes_raw() \
        if hasattr(priv.public_key(), "public_bytes_raw") else None
    if pub_raw is None:  # pragma: no cover - older cryptography
        from cryptography.hazmat.primitives import serialization
        pub_raw = priv.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    signed = dict(manifest)
    signed["signer_public_key"] = _b64(pub_raw)
    signed["signature"] = _b64(priv.sign(canonical_bytes(signed)))
    return signed

def _verify_signature(manifest):
    _, Ed25519PublicKey, _, InvalidSignature = _lib()
    pub = Ed25519PublicKey.from_public_bytes(
        _unb64(manifest["signer_public_key"], 32, "signer_public_key"))
    sig = _unb64(manifest["signature"], 64, "signature")
    try:
        pub.verify(sig, canonical_bytes(manifest))
    except InvalidSignature:
        raise ValueError("manifest signature does not verify")

# -- manifest validation ------------------------------------------------------
def _text(value, field, limit):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    value = value.strip()
    if not value or len(value) > limit:
        raise ValueError(f"{field} required (max {limit})")
    return value

SECRET_KEYS = {"password", "passwd", "api_key", "apikey", "secret", "token",
               "private_key", "access_key", "credential", "credentials"}
def _reject_paid_or_public(obj, path="manifest"):
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = re.sub(r"[^a-z0-9]", "_", str(k).lower())
            if key in PAID_FIELDS or any(t in key for t in
                    ("price", "pricing", "checkout", "payment", "currency")):
                raise ValueError("paid listings are not allowed in the private catalogue")
            if key in SECRET_KEYS or key.endswith(("_password", "_secret", "_token")):
                raise ValueError("secret-named fields are blocked; never put secrets in a manifest")
            if key == "visibility" and "public" in json.dumps(v).lower():
                raise ValueError("catalogue items are private; public visibility not allowed")
            if key == "public" and v:
                raise ValueError("catalogue items are private; public flag not allowed")
            _reject_paid_or_public(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _reject_paid_or_public(v, f"{path}[{i}]")

PAYLOAD_FIELDS = {
    "skill": {"instructions"},
    "bot_role": {"role", "prompt", "lane"},
    "room_template": {"room_name", "visibility", "description"},
    "adapter": {"partner", "adapter_version", "api_versions", "capabilities"},
    "automation_recipe": {"trigger", "action", "title"},
}
def _validate_payload(kind, payload):
    if not isinstance(payload, dict) or not payload:
        raise ValueError("payload must be a non-empty object")
    if set(payload) - PAYLOAD_FIELDS[kind]:
        raise ValueError(f"payload fields for {kind} must be within "
                         f"{sorted(PAYLOAD_FIELDS[kind])}")
    if kind == "skill":
        _text(payload.get("instructions"), "payload.instructions", 8000)
        from .prompting import validate_prompt_text
        validate_prompt_text(payload["instructions"], "payload.instructions")
    elif kind == "bot_role":
        _text(payload.get("role"), "payload.role", 120)
        _text(payload.get("prompt"), "payload.prompt", 8000)
        from .prompting import validate_prompt_text
        validate_prompt_text(payload["prompt"], "payload.prompt")
        if "lane" in payload:
            _text(payload["lane"], "payload.lane", 120)
    elif kind == "room_template":
        _text(payload.get("room_name"), "payload.room_name", 120)
        if payload.get("visibility", "private") not in ("private", "invite-only"):
            raise ValueError("room templates are private/invite-only, never public")
        if "description" in payload:
            _text(payload["description"], "payload.description", 500)
    elif kind == "adapter":
        _text(payload.get("partner"), "payload.partner", 120)
        if not isinstance(payload.get("adapter_version"), str) or \
                not SEMVER_RE.match(payload["adapter_version"]):
            raise ValueError("payload.adapter_version must be semver x.y.z")
        for field in ("api_versions", "capabilities"):
            values = payload.get(field)
            if field == "capabilities" and values is None:
                continue
            if not isinstance(values, list) or not values or len(values) > 64 or \
                    not all(isinstance(v, str) and 0 < len(v) <= 64
                            for v in values):
                raise ValueError(
                    f"payload.{field} must be 1-64 short strings")
    elif kind == "automation_recipe":
        from .automation import TRIGGERS, ACTIONS, normalise_action
        if payload.get("trigger") not in TRIGGERS:
            raise ValueError(f"payload.trigger must be one of {sorted(TRIGGERS)}")
        if normalise_action(payload.get("action")) not in ACTIONS:
            raise ValueError("payload.action not allowlisted; automation can "
                             "never approve/merge/release/spend")
        if "title" in payload:
            _text(payload["title"], "payload.title", 500)

def validate_manifest(manifest):
    """Strict manifest check incl. signature. Returns normalised summary."""
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be an object")
    allowed = {"slug", "name", "kind", "version", "description", "scopes",
               "payload", "signer_public_key", "signature"}
    if set(manifest) - allowed:
        raise ValueError(f"manifest has unexpected fields: {sorted(set(manifest) - allowed)}")
    try:
        blob_len = len(json.dumps(manifest, allow_nan=False).encode())
    except ValueError:
        raise ValueError("manifest must be finite JSON")
    if blob_len > MAX_MANIFEST_BYTES:
        raise ValueError("manifest too large")
    _reject_paid_or_public(manifest)
    _scan(json.dumps({k: v for k, v in manifest.items()
                      if k not in ("signature", "signer_public_key")}))
    slug = str(manifest.get("slug") or "")
    if not SLUG_RE.match(slug):
        raise ValueError("slug must be lowercase letters/digits/hyphens")
    kind = manifest.get("kind")
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {sorted(KINDS)}")
    version = str(manifest.get("version") or "")
    if not SEMVER_RE.match(version):
        raise ValueError("version must be semver x.y.z")
    name = _text(manifest.get("name"), "name", 120)
    description = _text(manifest.get("description"), "description", 500)
    scopes = manifest.get("scopes")
    if not isinstance(scopes, list) or not scopes or \
            not all(isinstance(s, str) for s in scopes):
        raise ValueError("scopes must be a non-empty list")
    if len(set(scopes)) != len(scopes):
        raise ValueError("scopes must not repeat")
    if set(scopes) & FORBIDDEN_SCOPES:
        raise ValueError("forbidden scope; catalogue items can never "
                         "approve/merge/release/spend or go public")
    if not set(scopes) <= ALLOWED_SCOPES:
        raise ValueError(f"scopes must be within sandbox {sorted(ALLOWED_SCOPES)}")
    _validate_payload(kind, manifest.get("payload"))
    if not manifest.get("signer_public_key") or not manifest.get("signature"):
        raise ValueError("manifest must be signed (signer_public_key + signature)")
    _verify_signature(manifest)
    return {"slug": slug, "name": name, "kind": kind, "version": version,
            "description": description, "scopes": sorted(scopes),
            "signer_fingerprint": signer_fingerprint(manifest["signer_public_key"]),
            "signature_verified": True}

def _semver(version):
    return tuple(int(p) for p in version.split("."))

# -- catalogue operations (owner only) -----------------------------------------
def publish(room, actor, manifest):
    _ensure(room); _owner(room, actor); room._require_active(actor)
    info = validate_manifest(manifest)
    existing = room.db.execute(
        "SELECT manifest FROM catalogue_versions WHERE slug=? AND version=?",
        (info["slug"], info["version"])).fetchone()
    blob = json.dumps(manifest, sort_keys=True, allow_nan=False)
    if existing:
        if existing[0] == blob:
            return {**info, "already_published": True}
        raise ValueError("slug+version already published with different content; "
                         "versions are immutable, bump the version")
    other = room.db.execute(
        "SELECT kind FROM catalogue_versions WHERE slug=? LIMIT 1",
        (info["slug"],)).fetchone()
    if other and other[0] != info["kind"]:
        raise ValueError("slug already used for a different kind")
    room.db.execute(
        "INSERT INTO catalogue_versions VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (info["slug"], info["version"], info["kind"], info["name"],
         info["description"], json.dumps(info["scopes"]),
         json.dumps(manifest["payload"], sort_keys=True),
         info["signer_fingerprint"], blob, actor["id"], _now()))
    room.db.commit()
    room._audit(actor["id"], "catalogue_publish",
                f"{info['slug']}@{info['version']}")
    return {**info, "already_published": False}

def _versions(room, slug):
    rows = room.db.execute(
        "SELECT * FROM catalogue_versions WHERE slug=?", (slug,)).fetchall()
    return sorted((dict(r) for r in rows), key=lambda r: _semver(r["version"]))

def _first_signer(room, slug):
    """Signer of the first-published version (publish order, not semver),
    so a backdated version cannot launder a signer change."""
    r = room.db.execute(
        "SELECT signer_fingerprint FROM catalogue_versions WHERE slug=?"
        " ORDER BY rowid LIMIT 1", (slug,)).fetchone()
    return r[0] if r else None

def _installed(room, slug):
    r = room.db.execute("SELECT * FROM catalogue_installs WHERE slug=?",
                        (slug,)).fetchone()
    return dict(r) if r else None

def _public_version(row, installed_version=None):
    return {"slug": row["slug"], "name": row["name"], "kind": row["kind"],
            "version": row["version"], "description": row["description"],
            "scopes": json.loads(row["scopes"]),
            "signer_fingerprint": row["signer_fingerprint"],
            "installed": installed_version == row["version"]}

def search(room, actor, query="", kind=None):
    _ensure(room); _owner(room, actor)
    if kind and kind not in KINDS:
        raise ValueError(f"kind must be one of {sorted(KINDS)}")
    q = str(query or "").strip().lower()
    _scan(q)
    slugs = [r[0] for r in room.db.execute(
        "SELECT DISTINCT slug FROM catalogue_versions ORDER BY slug")]
    out = []
    for slug in slugs:
        versions = _versions(room, slug)
        latest = versions[-1]
        if kind and latest["kind"] != kind:
            continue
        haystack = " ".join([slug, latest["name"], latest["description"],
                             latest["kind"]]).lower()
        if q and q not in haystack:
            continue
        inst = _installed(room, slug)
        installed_version = inst["version"] if inst and inst["status"] == "installed" else None
        item = _public_version(latest, installed_version)
        item["versions"] = [v["version"] for v in versions]
        item["installed_version"] = installed_version
        item["previous_version"] = inst["previous_version"] if inst else None
        out.append(item)
    return out

def preview_install(room, actor, slug, version=None):
    """Permissions diff the owner sees before approving an install."""
    _ensure(room); _owner(room, actor)
    versions = _versions(room, slug)
    if not versions:
        raise ValueError("unknown catalogue slug")
    target = next((v for v in versions if v["version"] == version), None) \
        if version else versions[-1]
    if target is None:
        raise ValueError("unknown catalogue version")
    inst = _installed(room, slug)
    current = inst if inst and inst["status"] == "installed" else None
    old_scopes = set(json.loads(current["scopes"])) if current else set()
    new_scopes = set(json.loads(target["scopes"]))
    old_signer = None
    if current:
        row = next((v for v in versions if v["version"] == current["version"]), None)
        old_signer = row["signer_fingerprint"] if row else None
    return {"slug": slug, "kind": target["kind"], "name": target["name"],
            "from_version": current["version"] if current else None,
            "to_version": target["version"],
            "scopes_added": sorted(new_scopes - old_scopes),
            "scopes_removed": sorted(old_scopes - new_scopes),
            "scopes": sorted(new_scopes),
            "signer_fingerprint": target["signer_fingerprint"],
            "signer_changed": bool(
                target["signer_fingerprint"] != _first_signer(room, slug)
                or (old_signer and
                    old_signer != target["signer_fingerprint"])),
            "requires_owner_approval": True}

def _record(room, actor, slug, action, from_version, to_version, scopes):
    room.db.execute(
        "INSERT INTO catalogue_history(slug,action,from_version,to_version,"
        "scopes,actor_id,created) VALUES(?,?,?,?,?,?,?)",
        (slug, action, from_version, to_version, json.dumps(sorted(scopes)),
         actor["id"], _now()))

def install(room, actor, slug, version=None, approve=False):
    _ensure(room); _owner(room, actor); room._require_active(actor)
    if approve is not True:
        raise PermissionError("install requires explicit owner approval "
                              "after the permissions diff")
    if not version:
        raise ValueError("install requires the explicit version from the "
                         "previewed permissions diff")
    preview = preview_install(room, actor, slug, version)
    if preview["from_version"] == preview["to_version"]:
        return {**preview, "installed": True, "already_installed": True}
    inst = _installed(room, slug)
    from_version = preview["from_version"]
    previous = from_version or (inst["previous_version"] if inst else None)
    if previous == preview["to_version"]:
        previous = None
    room.db.execute(
        "INSERT OR REPLACE INTO catalogue_installs VALUES(?,?,?,?,?,?,?,?)",
        (slug, preview["to_version"], previous,
         json.dumps(preview["scopes"]), "installed", actor["id"],
         inst["installed"] if inst else _now(), _now()))
    _record(room, actor, slug,
            "upgrade" if from_version and from_version != preview["to_version"]
            else "install",
            from_version, preview["to_version"], preview["scopes"])
    room.db.commit()
    room._audit(actor["id"], "catalogue_install",
                f"{slug}@{preview['to_version']} scopes={preview['scopes']}")
    return {**preview, "installed": True}

def rollback(room, actor, slug, version=None, approve=False):
    _ensure(room); _owner(room, actor); room._require_active(actor)
    if approve is not True:
        raise PermissionError("rollback requires explicit owner approval")
    inst = _installed(room, slug)
    if not inst or inst["status"] != "installed":
        raise ValueError("slug is not installed")
    if not version:
        raise ValueError("rollback requires the explicit version from the "
                         "previewed permissions diff")
    target_version = version
    if target_version == inst["version"]:
        raise ValueError("already on that version")
    preview = preview_install(room, actor, slug, target_version)
    room.db.execute(
        "UPDATE catalogue_installs SET version=?, previous_version=?, scopes=?,"
        " updated=? WHERE slug=?",
        (target_version, inst["version"], json.dumps(preview["scopes"]),
         _now(), slug))
    _record(room, actor, slug, "rollback", inst["version"], target_version,
            preview["scopes"])
    room.db.commit()
    room._audit(actor["id"], "catalogue_rollback",
                f"{slug} {inst['version']}->{target_version}")
    return {**preview, "installed": True, "rolled_back": True}

def uninstall(room, actor, slug, approve=False):
    _ensure(room); _owner(room, actor); room._require_active(actor)
    if approve is not True:
        raise PermissionError("uninstall requires explicit owner approval")
    inst = _installed(room, slug)
    if not inst or inst["status"] != "installed":
        raise ValueError("slug is not installed")
    room.db.execute(
        "UPDATE catalogue_installs SET status='uninstalled',"
        " version=NULL, scopes='[]', updated=? WHERE slug=?", (_now(), slug))
    _record(room, actor, slug, "uninstall", inst["version"], None, [])
    room.db.commit()
    room._audit(actor["id"], "catalogue_uninstall", slug)
    return {"slug": slug, "uninstalled": True,
            "was_version": inst["version"]}

def list_installed(room, actor):
    _ensure(room); _owner(room, actor)
    out = []
    for r in room.db.execute(
            "SELECT * FROM catalogue_installs WHERE status='installed' ORDER BY slug"):
        d = dict(r); d["scopes"] = json.loads(d["scopes"]); out.append(d)
    return out

def require_installed_scope(room, slug, scope):
    """Sandbox gate: an installed item may act only inside its scopes."""
    _ensure(room)
    paused = room.db.execute(
        "SELECT value FROM settings WHERE key='global_paused'").fetchone()
    if paused and paused[0] == "1":
        raise PermissionError("paused by emergency stop")
    if scope in FORBIDDEN_SCOPES or scope not in ALLOWED_SCOPES:
        raise PermissionError(f"scope {scope} is outside the catalogue sandbox")
    inst = _installed(room, slug)
    if not inst or inst["status"] != "installed":
        raise PermissionError("catalogue item is not installed")
    if scope not in json.loads(inst["scopes"]):
        raise PermissionError(f"installed item lacks sandbox scope {scope}")
    return {"ok": True, "slug": slug, "version": inst["version"],
            "scope": scope}
