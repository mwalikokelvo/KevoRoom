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

Lossless round-trip rule: unknown fields, at envelope or body level,
are preserved verbatim through export/import, so a newer writer's
records survive an older reader. Private by default: ``visibility``
defaults to ``private`` and is never widened by import.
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
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")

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
    if not isinstance(value, str) or not _ID_RE.match(value):
        raise RecordError(f"{field}: must be a plain identifier string")
    return value


def validate(record):
    """Validate one record dict against its schema. Returns it unchanged.

    Unknown extra fields are allowed (and preserved); known fields
    must be the right shape. Fails closed with RecordError.
    """
    if not isinstance(record, dict):
        raise RecordError("record: must be an object")
    schema = record.get("schema")
    if not isinstance(schema, str) or not schema.startswith(SCHEMA_PREFIX):
        raise RecordError("schema: missing or not a kevoroom.record schema")
    kind, _, version = schema[len(SCHEMA_PREFIX):].partition("/")
    if kind not in KINDS:
        raise RecordError(f"schema: unknown record kind {kind!r}")
    if version != str(SCHEMA_VERSION):
        raise RecordError(f"schema: unsupported version {version!r}")
    _check_id(record.get("id"), "id")
    if not isinstance(record.get("created_at"), str) or not record["created_at"]:
        raise RecordError("created_at: must be a timestamp string")
    visibility = record.get("visibility", "private")
    if visibility not in VISIBILITIES:
        raise RecordError(f"visibility: must be one of {VISIBILITIES}")
    author = record.get("author")
    if not isinstance(author, dict):
        raise RecordError("author: must be an object")
    _check_id(author.get("agent_id"), "author.agent_id")
    _check_id(author.get("principal_id"), "author.principal_id")
    for opt in ("public_key", "signature"):
        if opt in author and not isinstance(author[opt], str):
            raise RecordError(f"author.{opt}: must be a base64 string")
    body = record.get("body")
    if not isinstance(body, dict):
        raise RecordError("body: must be an object")
    for field, typ in _BODY_FIELDS[kind].items():
        if field not in body:
            raise RecordError(f"body.{field}: required for {kind} records")
        if not isinstance(body[field], typ):
            raise RecordError(f"body.{field}: must be {typ.__name__}")
    if kind == "chat" and body["need"] not in CHAT_NEEDS:
        raise RecordError(f"body.need: must be one of {CHAT_NEEDS}")
    if kind == "chat" and "to_agent_id" in body:
        _check_id(body["to_agent_id"], "body.to_agent_id")
    if kind == "project" and body["status"] not in PROJECT_STATUSES:
        raise RecordError(f"body.status: must be one of {PROJECT_STATUSES}")
    if kind == "context" and body["scope"] not in ("shared", "agent"):
        raise RecordError("body.scope: must be 'shared' or 'agent'")
    if kind == "profile" and body["principal_id"] != author["principal_id"]:
        raise RecordError("body.principal_id: must match author.principal_id")
    if kind == "microapp":
        for tool in body["tools"]:
            if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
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
    return json.dumps(unsigned, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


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
    if (record["author"]["agent_id"] != identity["agent_id"]
            or record["author"]["principal_id"] != identity["principal_id"]):
        raise RecordError("author: does not match signing identity")
    Ed25519PrivateKey, _, _ = _ed25519()
    key = Ed25519PrivateKey.from_private_bytes(
        base64.b64decode(identity["private_key"], validate=True))
    signed = copy.deepcopy(record)
    signed["author"]["public_key"] = identity["public_key"]
    signed["author"]["signature"] = base64.b64encode(
        key.sign(canonical_bytes(signed))).decode()
    return validate(signed)


def verify(record):
    """True iff the record carries a valid signature for its author key."""
    validate(record)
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
    for record in records:
        validate(record)
    return json.dumps(
        {"bundle": "kevoroom.records/1", "records": records},
        sort_keys=True, ensure_ascii=False, indent=2)


def import_bundle(text):
    """Import a bundle string back to validated records (lossless).

    Unknown fields survive verbatim; visibility is never widened.
    """
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as e:
        raise RecordError(f"bundle: not valid JSON ({e})") from e
    if not isinstance(data, dict) or data.get("bundle") != "kevoroom.records/1":
        raise RecordError("bundle: not a kevoroom.records/1 bundle")
    records = data.get("records")
    if not isinstance(records, list):
        raise RecordError("bundle.records: must be a list")
    seen = set()
    for record in records:
        validate(record)
        if record["id"] in seen:
            raise RecordError(f"id: duplicate record id {record['id']!r}")
        seen.add(record["id"])
    return records
