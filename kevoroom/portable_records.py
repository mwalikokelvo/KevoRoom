"""Portable, provider-neutral agent records (first slice).

Pattern learned from studying agent apps built on schema-first record
stores: context, agent chat, and work tracking live as records the user
owns, described by shared versioned schemas, so any compatible app or
agent can read them without pairwise integration code. This module is
the provider-neutral core only: no account, no network, no transport.
A transport (any record store) can be added later without changing
these shapes.

Record kinds (schema id ``kevoroom.record.<kind>/1``):
- ``context``   shared or per-agent context document (title + body)
- ``chat``      need-driven agent-to-agent message: the sender states
                the need (ask / report / blocked / done), never a
                heartbeat dump
- ``project``   work ticket (title, status, assignee agent)
- ``profile``   agent profile bound to its principal (who acted, on
                whose behalf)
- ``microapp``  MCP-first micro-app record: tool surface first, an
                optional view for glancing; state lives in records

Every record carries an author identity: ``agent_id`` plus
``principal_id``, and optionally an Ed25519 public key + signature
over the canonical JSON of the unsigned record. Signing uses the
vetted ``cryptography`` library when present (same optional
dependency as kevoroom.e2ee); validation and round-trip are stdlib.

Lossless round-trip rule: unknown fields within schema version 1, at
envelope or body level, are preserved verbatim through export/import
(dict-lossless for JSON-native values; non-JSON values are rejected).
A future schema version is rejected whole-bundle, never half-read.
Private by default: ``visibility`` is required, defaults to
``private`` when records are made here, and duplicate JSON keys are
rejected so import can never widen it. Canonical signing bytes are
Python-JSON canonicalization; cross-language verification needs an
RFC 8785 (JCS) upgrade before other-language readers verify.
"""
import base64
import copy
import hashlib
import json
import re
import secrets
from datetime import datetime, timezone

SCHEMA_PREFIX = "kevoroom.record."
SCHEMA_VERSION = 1
KINDS = ("context", "chat", "project", "profile", "microapp")
CHAT_NEEDS = ("ask", "report", "blocked", "done")
PROJECT_STATUSES = ("open", "in_progress", "blocked", "done")
VISIBILITIES = ("private", "shared", "public")
_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
MAX_BUNDLE_BYTES = 5_000_000
MAX_RECORDS = 10_000
MAX_DEPTH = 32

# Required body fields per kind: name -> expected type.
_BODY_FIELDS = {
    "context": {"title": str, "body": str, "scope": str},
    "chat": {"need": str, "body": str},
    "project": {"title": str, "status": str},
    "profile": {"display_name": str, "principal_id": str},
    "microapp": {"name": str, "tools": list},
}


class RecordError(ValueError):
    """A record failed schema validation; message names the field."""


def schema_id(kind):
    return f"{SCHEMA_PREFIX}{kind}/{SCHEMA_VERSION}"


def _now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _check_id(value, field):
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise RecordError(f"{field}: must be a plain identifier string")
    return value


def _check_json_native(value, field, depth=0):
    """Reject values JSON cannot carry losslessly (tuples, int keys,
    NaN/Infinity, lone surrogates, private_key fields, deep nesting)."""
    if depth > MAX_DEPTH:
        raise RecordError(f"{field}: nested deeper than {MAX_DEPTH}")
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, int):
        return
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise RecordError(f"{field}: NaN/Infinity are not portable JSON")
        return
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as e:
            raise RecordError(f"{field}: lone surrogate, not portable") from e
        return
    if isinstance(value, list):
        for i, item in enumerate(value):
            _check_json_native(item, f"{field}[{i}]", depth + 1)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise RecordError(f"{field}: object keys must be strings")
            if key == "private_key":
                raise RecordError(f"{field}.private_key: never carried in records")
            _check_json_native(item, f"{field}.{key}", depth + 1)
        return
    raise RecordError(f"{field}: {type(value).__name__} is not portable JSON")


def validate(record):
    """Validate one record dict against its schema. Returns it unchanged.

    Unknown extra fields are allowed (and preserved); known fields
    must be the right shape. Fails closed with RecordError.
    """
    if not isinstance(record, dict):
        raise RecordError("record: must be an object")
    _check_json_native(record, "record")
    schema = record.get("schema")
    if not isinstance(schema, str) or not schema.startswith(SCHEMA_PREFIX):
        raise RecordError("schema: missing or not a kevoroom.record schema")
    kind, _, version = schema[len(SCHEMA_PREFIX):].partition("/")
    if kind not in KINDS:
        raise RecordError(f"schema: unknown record kind {kind!r}")
    if version != str(SCHEMA_VERSION):
        raise RecordError(f"schema: unsupported version {version!r}")
    _check_id(record.get("id"), "id")
    created = record.get("created_at")
    if not isinstance(created, str) or not created:
        raise RecordError("created_at: must be a timestamp string")
    try:
        datetime.fromisoformat(created.replace("Z", "+00:00"))
    except ValueError as e:
        raise RecordError("created_at: must be an ISO-8601 timestamp") from e
    if "visibility" not in record:
        raise RecordError("visibility: required (private unless stated)")
    visibility = record["visibility"]
    if visibility not in VISIBILITIES:
        raise RecordError(f"visibility: must be one of {VISIBILITIES}")
    author = record.get("author")
    if not isinstance(author, dict):
        raise RecordError("author: must be an object")
    _check_id(author.get("agent_id"), "author.agent_id")
    _check_id(author.get("principal_id"), "author.principal_id")
    if ("public_key" in author) != ("signature" in author):
        raise RecordError("author: public_key and signature come as a pair")
    for opt, size in (("public_key", 32), ("signature", 64)):
        if opt in author:
            if not isinstance(author[opt], str):
                raise RecordError(f"author.{opt}: must be a base64 string")
            try:
                raw = base64.b64decode(author[opt], validate=True)
            except Exception as e:
                raise RecordError(f"author.{opt}: not valid base64") from e
            if len(raw) != size:
                raise RecordError(f"author.{opt}: must decode to {size} bytes")
    body = record.get("body")
    if not isinstance(body, dict):
        raise RecordError("body: must be an object")
    for field, typ in _BODY_FIELDS[kind].items():
        if field not in body:
            raise RecordError(f"body.{field}: required for {kind} records")
        if not isinstance(body[field], typ):
            raise RecordError(f"body.{field}: must be {typ.__name__}")
        if typ is str and not body[field].strip():
            raise RecordError(f"body.{field}: must not be empty")
    if kind == "chat" and body["need"] not in CHAT_NEEDS:
        raise RecordError(f"body.need: must be one of {CHAT_NEEDS}")
    if kind == "chat" and "to_agent_id" in body:
        _check_id(body["to_agent_id"], "body.to_agent_id")
    if kind == "project" and "assignee_agent_id" in body:
        _check_id(body["assignee_agent_id"], "body.assignee_agent_id")
    if kind == "project" and body["status"] not in PROJECT_STATUSES:
        raise RecordError(f"body.status: must be one of {PROJECT_STATUSES}")
    if kind == "context" and body["scope"] not in ("shared", "agent"):
        raise RecordError("body.scope: must be 'shared' or 'agent'")
    if kind == "profile" and body["principal_id"] != author["principal_id"]:
        raise RecordError("body.principal_id: must match author.principal_id")
    if kind == "microapp":
        if not body["tools"]:
            raise RecordError("body.tools: a microapp needs at least one tool")
        for tool in body["tools"]:
            if (not isinstance(tool, dict)
                    or not isinstance(tool.get("name"), str)
                    or not tool["name"].strip()):
                raise RecordError("body.tools: each tool needs a name")
    return record


def make_record(kind, body, agent_id, principal_id, visibility="private",
                record_id=None, created_at=None):
    """Build and validate a new unsigned record."""
    if kind not in KINDS:
        raise RecordError(f"kind: must be one of {KINDS}")
    record = {
        "schema": schema_id(kind),
        "id": record_id or f"{kind}-{secrets.token_hex(8)}",
        "created_at": created_at or _now(),
        "visibility": visibility,
        "author": {"agent_id": agent_id, "principal_id": principal_id},
        "body": copy.deepcopy(body),
    }
    return validate(record)


def canonical_bytes(record):
    """Canonical JSON of the record with any signature removed."""
    unsigned = copy.deepcopy(record)
    if isinstance(unsigned.get("author"), dict):
        unsigned["author"].pop("signature", None)
        unsigned["author"].pop("public_key", None)
    return json.dumps(unsigned, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def content_hash(record):
    return hashlib.sha256(canonical_bytes(record)).hexdigest()


def _ed25519():
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey, Ed25519PublicKey)
        from cryptography.hazmat.primitives import serialization
    except ImportError as e:
        raise RuntimeError(
            "signing needs the vetted 'cryptography' library: "
            "pip install -r requirements-e2ee.txt") from e
    return Ed25519PrivateKey, Ed25519PublicKey, serialization


def new_identity(agent_id, principal_id):
    """Generate an agent signing identity. Private key stays with caller."""
    _check_id(agent_id, "agent_id")
    _check_id(principal_id, "principal_id")
    Ed25519PrivateKey, _, serialization = _ed25519()
    key = Ed25519PrivateKey.generate()
    raw_private = key.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
        serialization.NoEncryption())
    raw_public = key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return {
        "agent_id": agent_id,
        "principal_id": principal_id,
        "public_key": base64.b64encode(raw_public).decode(),
        "private_key": base64.b64encode(raw_private).decode(),
    }


def sign(record, identity):
    """Return a signed copy; author must match the identity."""
    validate(record)
    if not isinstance(identity, dict) or not all(
            isinstance(identity.get(k), str)
            for k in ("agent_id", "principal_id", "private_key")):
        raise RecordError("identity: needs agent_id, principal_id, private_key")
    if (record["author"]["agent_id"] != identity["agent_id"]
            or record["author"]["principal_id"] != identity["principal_id"]):
        raise RecordError("author: does not match signing identity")
    Ed25519PrivateKey, _, serialization = _ed25519()
    try:
        key = Ed25519PrivateKey.from_private_bytes(
            base64.b64decode(identity["private_key"], validate=True))
    except Exception as e:
        raise RecordError("identity.private_key: malformed") from e
    signed = copy.deepcopy(record)
    signed["author"]["public_key"] = base64.b64encode(
        key.public_key().public_bytes(
            serialization.Encoding.Raw,
            serialization.PublicFormat.Raw)).decode()
    signed["author"]["signature"] = base64.b64encode(
        key.sign(canonical_bytes(signed))).decode()
    return validate(signed)


def verify(record, expected_public_key=None):
    """True iff the record's signature is valid for its embedded key.

    That alone proves only "holder of this key signed this" — identity
    is self-asserted until a pinned-key registry binds key to agent.
    Pass expected_public_key (from such a registry) to also require
    the embedded key to be the pinned one.
    """
    try:
        validate(record)
    except RecordError:
        return False
    if (expected_public_key is not None
            and record["author"].get("public_key") != expected_public_key):
        return False
    author = record["author"]
    if "public_key" not in author or "signature" not in author:
        return False
    _, Ed25519PublicKey, _ = _ed25519()
    try:
        key = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(author["public_key"], validate=True))
        key.verify(base64.b64decode(author["signature"], validate=True),
                   canonical_bytes(record))
    except Exception:
        return False
    return True


def export_bundle(records):
    """Export records to a portable JSON bundle string (lossless)."""
    seen = set()
    for record in records:
        validate(record)
        if record["id"] in seen:
            raise RecordError(f"id: duplicate record id {record['id']!r}")
        seen.add(record["id"])
    return json.dumps(
        {"bundle": "kevoroom.records/1", "records": records},
        sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False)


def import_bundle(text):
    """Import a bundle string back to validated records (lossless).

    Unknown fields survive verbatim; visibility is never widened.
    """
    if not isinstance(text, str):
        raise RecordError("bundle: must be a JSON string")
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError as e:
        raise RecordError("bundle: lone surrogate, not portable") from e
    if size > MAX_BUNDLE_BYTES:
        raise RecordError("bundle: larger than the size cap")
    def no_dupes(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise RecordError(f"bundle: duplicate key {key!r}")
            obj[key] = value
        return obj
    try:
        data = json.loads(text, object_pairs_hook=no_dupes)
    except RecordError:
        raise
    except (TypeError, ValueError, RecursionError) as e:
        raise RecordError(f"bundle: not valid JSON ({e})") from e
    if not isinstance(data, dict) or data.get("bundle") != "kevoroom.records/1":
        raise RecordError("bundle: not a kevoroom.records/1 bundle")
    records = data.get("records")
    if not isinstance(records, list) or len(records) > MAX_RECORDS:
        raise RecordError("bundle.records: must be a list within the cap")
    seen = set()
    for record in records:
        validate(record)
        if record["id"] in seen:
            raise RecordError(f"id: duplicate record id {record['id']!r}")
        seen.add(record["id"])
    return records
