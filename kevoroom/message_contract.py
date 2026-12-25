"""Typed partner messages: finding/objection/correction/revised/blocked/done.

One contract for room posts and the public relay, so a reviewer objection,
a builder correction and the revised result stay machine-readable instead
of copy-paste prose. Roles are the trio: build, review, stress-test.
Payloads are small, bounded and closed: unknown fields are refused, so a
typed message can never smuggle extra authority or unbounded data.
"""
import json

TYPED_KINDS = ("finding", "objection", "correction", "revised",
               "blocked", "done")
ROLES = ("build", "review", "stress-test")
_FIELDS = {"v", "kind", "role", "summary", "evidence", "ref"}


def validate(payload):
    """Return the payload unchanged, or raise ValueError naming the flaw."""
    if not isinstance(payload, dict):
        raise ValueError("typed message must be an object")
    if set(payload) - _FIELDS:
        raise ValueError("typed message has unknown fields")
    if payload.get("v") != 1:
        raise ValueError("typed message v must be 1")
    if payload.get("kind") not in TYPED_KINDS:
        raise ValueError("typed kind must be " + "|".join(TYPED_KINDS))
    if payload.get("role") not in ROLES:
        raise ValueError("typed role must be " + "|".join(ROLES))
    summary = payload.get("summary")
    if not isinstance(summary, str) or not summary.strip() \
            or len(summary) > 2000:
        raise ValueError("typed summary must be text, 1-2000 chars")
    evidence = payload.get("evidence", [])
    if not isinstance(evidence, list) or len(evidence) > 10 or any(
            not isinstance(e, str) or not e or len(e) > 500
            for e in evidence):
        raise ValueError("typed evidence must be <=10 short strings")
    ref = payload.get("ref", "")
    if not isinstance(ref, str) or len(ref) > 200:
        raise ValueError("typed ref must be text, max 200 chars")
    return payload


def encode(kind, role, summary, evidence=None, ref=""):
    """Canonical JSON body for a typed room post or relay frame."""
    payload = {"v": 1, "kind": kind, "role": role, "summary": summary}
    if evidence:
        payload["evidence"] = list(evidence)
    if ref:
        payload["ref"] = ref
    return json.dumps(validate(payload), sort_keys=True,
                      ensure_ascii=False, separators=(",", ":"))


def decode(body):
    """Parse and validate a typed message body; ValueError if malformed."""
    if not isinstance(body, str) or len(body) > 16000:
        raise ValueError("typed message body must be text, max 16000 chars")
    try:
        payload = json.loads(body)
    except ValueError:
        raise ValueError("typed message body must be contract JSON") from None
    return validate(payload)
