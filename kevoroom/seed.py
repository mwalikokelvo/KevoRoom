"""Explicit, idempotent capability-registry seed (see REGISTRY.md).

The seed file (seed/registry.json) is owner-applied data, never loaded
automatically: every install starts empty. Re-running the seed upserts
by normalized capability/rule name, so counts stay stable and no
duplicates appear. The whole seed is pre-validated before any write:
a queued/built entry without a valid Prompt Pyramid gate, a duplicate
name, bad allocation, missing evidence, or secret-like text rejects
the seed untouched instead of half-applying it.

Usage (owner token stays in its file, never printed):
  python -m kevoroom.seed seed/registry.json \
      --db kevoroom.db --token-file owner-token.txt
"""
import argparse, json
from pathlib import Path

from .prompting import validate_gate
from .registry import _GATE_REQUIRED, _norm, _scan, _str, _str_list, _validate

_FIELDS = ("capability", "source", "status", "evidence", "allocation",
           "reuse_candidates", "next_action", "owner", "gate")


def _pre_validate(data):
    if not isinstance(data, dict) \
            or not isinstance(data.get("capabilities"), list) \
            or not isinstance(data.get("rules", []), list):
        raise ValueError("seed must be {capabilities: [...], rules: [...]}")
    seen = set()
    for e in data["capabilities"]:
        if not isinstance(e, dict):
            raise ValueError("seed capability must be an object")
        name = _str(e.get("capability"), "capability", required=True).strip()
        if not name or not _norm(name):
            raise ValueError("seed capability needs searchable text")
        if _norm(name) in seen:
            raise ValueError(f"duplicate capability in seed: {name}")
        seen.add(_norm(name))
        status = _str(e.get("status", "learned"), "status")
        _validate(status, e.get("allocation"), e.get("evidence", ""))
        reuse = _str_list(e.get("reuse_candidates"), "reuse_candidates")
        texts = [name, reuse]
        for field in ("source", "evidence", "next_action", "owner"):
            texts.append(_str(e.get(field, ""), field))
        gate = e.get("gate")
        if status in _GATE_REQUIRED and gate is None:
            raise ValueError(
                f"seed entry {name!r} is {status} without a Prompt "
                "Pyramid gate; add a real gate spec or keep it learned "
                "until the interview is done (PROMPTING.md)")
        if gate is not None:
            texts.append(json.dumps(validate_gate(gate, name)))
        _scan(*[t for t in texts if isinstance(t, str)],
              *[t for t in texts if isinstance(t, list) for t in t])
    seen_rules = set()
    for r in data.get("rules", []):
        if not isinstance(r, dict):
            raise ValueError("seed rule must be an object")
        rule = _str(r.get("rule"), "rule", required=True).strip()
        if not rule or not _norm(rule):
            raise ValueError("seed rule needs searchable text")
        if _norm(rule) in seen_rules:
            raise ValueError(f"duplicate rule in seed: {rule[:80]}")
        seen_rules.add(_norm(rule))
        _scan(rule, _str(r.get("source", ""), "source"))


def seed_registry(room, actor, data, overwrite=False):
    """Upsert every seed capability + rule. Safe to re-run.

    Failure memory wins over the snapshot: if a capability already in
    the room has diverged from the seed (e.g. marked failed with
    failure evidence after a device test), re-seeding refreshes
    gate/allocation/reuse/source/owner but preserves its live status,
    evidence and next_action, and reports it under "preserved". Pass
    overwrite=True (CLI --overwrite) only when the seed snapshot
    should replace live operational state.
    """
    room._require_owner(actor)
    _pre_validate(data)
    existing = {_norm(r["capability"]): r for r in
                room.registry_list(actor)["capabilities"]}
    preserved = []
    for e in data["capabilities"]:
        status = e.get("status", "learned")
        evidence = e.get("evidence", "")
        next_action = e.get("next_action", "")
        cur = existing.get(_norm(e["capability"]))
        if cur and not overwrite and (
                cur["status"], cur["evidence"], cur["next_action"]) != (
                status, evidence, next_action):
            preserved.append({"capability": cur["capability"],
                              "live_status": cur["status"],
                              "seed_status": status})
            status, evidence = cur["status"], cur["evidence"]
            next_action = cur["next_action"]
        room.registry_add(
            actor, e["capability"], source=e.get("source", ""),
            status=status, evidence=evidence,
            allocation=e.get("allocation"),
            reuse_candidates=e.get("reuse_candidates"),
            next_action=next_action,
            owner=e.get("owner", ""), gate=e.get("gate"))
    for r in data.get("rules", []):
        room.add_rule(actor, r["rule"], source=r.get("source", ""))
    audit = room.registry_audit(actor)
    return {"seeded_capabilities": len(data["capabilities"]),
            "seeded_rules": len(data.get("rules", [])),
            "preserved": preserved,
            "total": audit["total"], "counts": audit["counts"],
            "duplicates": audit["duplicates"],
            "rules_total": len(room.list_rules(actor)["rules"])}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("seed", nargs="?", default="seed/registry.json")
    parser.add_argument("--db", default="kevoroom.db")
    parser.add_argument("--token-file", required=True,
                        help="file holding the owner token (never printed)")
    parser.add_argument("--overwrite", action="store_true",
                        help="replace live status/evidence/next_action "
                             "with the seed snapshot (default: preserve)")
    args = parser.parse_args(argv)
    from .core import Room
    room = Room(args.db)
    try:
        actor = room.auth(Path(args.token_file).read_text(
            encoding="utf-8").strip())
        from .imports import loads_bounded
        with Path(args.seed).open("rb") as fh:
            raw = fh.read(5_000_001)
        data = loads_bounded(raw, max_bytes=5_000_000, max_nodes=200_000)
        print(json.dumps(seed_registry(room, actor, data,
                                       overwrite=args.overwrite),
                         indent=2))
    finally:
        room.db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
