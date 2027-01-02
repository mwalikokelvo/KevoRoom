#!/usr/bin/env python3
"""Factory gate: a feature is only "working" with a fresh proof pack.

Original, stdlib-only, vendored identically in each app repo.
Rules (see docs/factory-gate.md):
- claimed "working" without full fresh proof FAILS and auto-downgrades
  to "unverified"; a failed core journey or an uncaught seeded-bad
  case downgrades to "quarantined" instead.
- honest "unverified" / "quarantined" claims pass.
- UNVERIFIED is worked by the loop itself first (synthetic runs,
  emulation, screenshot/audio analysis, partner prover); the owner is
  first user, never QA. Only true ears/eyes/taste reaches the owner.
- owner-only decisions go to a batched owner packet and the lane
  continues on other work; everything else the factory decides.
"""
import argparse
import datetime
import json
import sys

STALE_DAYS_DEFAULT = 30
STATUSES = {"working", "unverified", "quarantined"}
OWNER_ONLY = {
    "spending", "secrets", "deletion", "release", "danger",
    "irreversible", "taste-final", "account",
}
FAIL_VALUES = {False, "fail", "failed", "failing", "broken", "no"}


def _truthy(value):
    return value not in (None, False, "", [], {}, "fail", "failed", "no")


def _proof_reasons(proof, today, stale_days):
    """Return (missing_or_stale, quarantine) reason lists for a proof pack."""
    missing, quarantine = [], []
    if not isinstance(proof, dict):
        return ["proof pack absent"], quarantine

    core = proof.get("core_journey")
    if core in FAIL_VALUES:
        quarantine.append("core_journey failed")
    elif not _truthy(core):
        missing.append("core_journey")

    if not _truthy(proof.get("artifact_head")):
        missing.append("artifact_head")
    if proof.get("tests_exact_head_green") is not True:
        missing.append("tests_exact_head_green")
    if not _truthy(proof.get("independent_review")):
        missing.append("independent_review")

    shots = proof.get("screenshots")
    if isinstance(shots, dict):
        for view in ("desktop", "mobile"):
            if not (isinstance(shots.get(view), str) and _truthy(shots.get(view))):
                missing.append(f"screenshots.{view} (path required)")
    else:
        missing.append("screenshots.desktop")
        missing.append("screenshots.mobile")

    if not _truthy(proof.get("functioning_receipt")):
        missing.append("functioning_receipt")

    seeded = proof.get("seeded_bad_caught")
    if seeded is False:
        quarantine.append("seeded_bad_caught is false: seeded bad case escaped")
    elif seeded is not True:
        missing.append("seeded_bad_caught")

    raw_date = proof.get("proof_date")
    if not raw_date:
        missing.append("proof_date")
    else:
        try:
            proof_date = datetime.date.fromisoformat(str(raw_date))
        except ValueError:
            missing.append(f"proof_date unparseable: {raw_date!r}")
        else:
            age = (today - proof_date).days
            if age < 0:
                missing.append("proof_date is in the future")
            elif age > stale_days:
                missing.append(f"proof_date stale: {age}d > {stale_days}d")
    return missing, quarantine


def effective_status(claim, today=None, stale_days=STALE_DAYS_DEFAULT):
    """Return (effective_status, reasons). Auto-downgrades overclaims."""
    today = today or datetime.date.today()
    claimed = claim.get("status")
    if claimed != "working":
        return claimed, []
    missing, quarantine = _proof_reasons(claim.get("proof"), today, stale_days)
    if quarantine:
        return "quarantined", quarantine + [f"missing: {m}" for m in missing]
    if missing:
        return "unverified", [f"missing/stale: {m}" for m in missing]
    return "working", []


def validate_claims(data, today=None):
    """Return (ok, results, errors). Honest labels pass; overclaims fail."""
    today = today or datetime.date.today()
    errors, results = [], []
    if isinstance(data, list):
        claims, stale_days = data, STALE_DAYS_DEFAULT
    elif isinstance(data, dict):
        claims = data.get("claims")
        stale_days = data.get("stale_days", STALE_DAYS_DEFAULT)
        if not isinstance(claims, list):
            return False, [], ["top level must hold a 'claims' list"]
    else:
        return False, [], ["claims data must be an object or a list"]

    seen = set()
    for claim in claims:
        if not isinstance(claim, dict):
            errors.append(f"claim is not an object: {claim!r}")
            continue
        cid = claim.get("id") or "<no id>"
        if cid in seen:
            errors.append(f"{cid}: duplicate id")
        seen.add(cid)
        if not claim.get("feature"):
            errors.append(f"{cid}: missing feature")
        if claim.get("status") not in STATUSES:
            errors.append(f"{cid}: status must be one of {sorted(STATUSES)}")
        # The loop proves it first; the owner is first user, never QA.
        if not _truthy(claim.get("self_test_route")):
            errors.append(f"{cid}: missing self_test_route "
                          "(loop proves UNVERIFIED itself first)")
        if claim.get("owner_role") != "first-user":
            errors.append(f"{cid}: owner_role must be 'first-user' "
                          "(never a QA chore)")
        effective, reasons = effective_status(claim, today, stale_days)
        downgraded = claim.get("status") == "working" and effective != "working"
        if downgraded:
            errors.append(
                f"{cid}: claimed working, auto-downgraded to {effective} "
                f"({'; '.join(reasons)})")
        results.append({
            "id": cid,
            "feature": claim.get("feature"),
            "claimed": claim.get("status"),
            "effective": effective,
            "reasons": reasons,
        })
    return not errors, results, errors


def route_decision(item):
    """Owner-only kinds -> batched owner packet, lane continues.
    Everything else -> factory decides, with rationale, reversibility
    and a timeout default. The lane never waits idle either way."""
    if isinstance(item, str):
        item = {"kind": item}
    kind = str(item.get("kind") or item.get("category") or "").strip().lower()
    flagged = {k for k in OWNER_ONLY if item.get(k) is True}
    owner_kinds = ({kind} & OWNER_ONLY) | flagged
    if item.get("reversible") is False:
        owner_kinds = owner_kinds | {"irreversible"}
    if owner_kinds:
        return {
            "decision": "owner_packet",
            "kinds": sorted(owner_kinds),
            "lane_continues": True,
            "rationale": "owner-only decision; batched into one packet, "
                         "factory keeps building other work meanwhile",
            "reversible": False,
            "timeout_default": "none taken on the owner-only item itself; "
                               "lane continues, packet waits for the owner",
        }
    return {
        "decision": "factory_decides",
        "kinds": [kind] if kind else [],
        "lane_continues": True,
        "rationale": item.get("rationale") or
                     "not owner-only; factory decides and records why",
        "reversible": item.get("reversible", True),
        "timeout_default": item.get("timeout_default") or
                           "proceed with the reversible default; "
                           "revisit on new evidence",
    }


def _good_proof(today):
    return {
        "core_journey": "pass",
        "artifact_head": "0123456789abcdef0123456789abcdef01234567",
        "tests_exact_head_green": True,
        "independent_review": "approved",
        "screenshots": {"desktop": "proof/desktop.png",
                        "mobile": "proof/mobile.png"},
        "functioning_receipt": "proof/receipt.json",
        "seeded_bad_caught": True,
        "proof_date": today.isoformat(),
    }


def _claim(cid, status, proof=None, **extra):
    claim = {
        "id": cid, "feature": cid, "status": status, "proof": proof or {},
        "self_test_route": "synthetic run + screenshot analysis",
        "owner_role": "first-user",
    }
    claim.update(extra)
    return claim


def selftest():
    today = datetime.date.today()
    checks = []

    def check(name, condition):
        checks.append((name, bool(condition)))

    # Past owner-caught class, generic: show-only surface claimed working.
    show_only = _claim("show-only-panel", "working", {
        "core_journey": None, "artifact_head": None,
        "tests_exact_head_green": False, "independent_review": None,
        "screenshots": {"desktop": "proof/desktop.png"},
        "functioning_receipt": None, "seeded_bad_caught": None,
        "proof_date": None,
    })
    ok, results, _ = validate_claims({"claims": [show_only]}, today)
    check("seeded show-only claimed-working is caught (validate FAILS)",
          not ok)
    check("show-only auto-downgrades to unverified",
          results[0]["effective"] == "unverified")

    escaped = _good_proof(today)
    escaped["seeded_bad_caught"] = False
    ok, results, _ = validate_claims(
        {"claims": [_claim("seeded-escaped", "working", escaped)]}, today)
    check("uncaught seeded-bad claimed-working FAILS", not ok)
    check("uncaught seeded-bad quarantines",
          results[0]["effective"] == "quarantined")

    broken = _good_proof(today)
    broken["core_journey"] = "fail"
    _, results, _ = validate_claims(
        {"claims": [_claim("core-broken", "working", broken)]}, today)
    check("failed core journey quarantines",
          results[0]["effective"] == "quarantined")

    stale = _good_proof(today - datetime.timedelta(days=31))
    ok, results, _ = validate_claims(
        {"claims": [_claim("stale-proof", "working", stale)]}, today)
    check("stale proof (>30d) FAILS and downgrades to unverified",
          not ok and results[0]["effective"] == "unverified")

    ok, results, errors = validate_claims(
        {"claims": [_claim("proven", "working", _good_proof(today))]}, today)
    check("full fresh proof pack passes as working",
          ok and results[0]["effective"] == "working")

    ok, _, _ = validate_claims({"claims": [
        _claim("honest-unverified", "unverified"),
        _claim("honest-quarantined", "quarantined"),
    ]}, today)
    check("honest unverified/quarantined pass", ok)

    ok, _, _ = validate_claims({"claims": [
        _claim("qa-chore", "unverified", owner_role="qa")]}, today)
    check("owner as QA chore is rejected", not ok)

    for kind in sorted(OWNER_ONLY):
        decision = route_decision(kind)
        check(f"owner-only '{kind}' -> owner_packet, lane continues",
              decision["decision"] == "owner_packet"
              and decision["lane_continues"] is True)
    decision = route_decision({"kind": "bugfix", "rationale": "red check"})
    check("non-owner work -> factory_decides with rationale/reversible/"
          "timeout default, lane continues",
          decision["decision"] == "factory_decides"
          and decision["lane_continues"] is True
          and bool(decision["rationale"])
          and decision["reversible"] is True
          and bool(decision["timeout_default"]))

    failed = [name for name, passed in checks if not passed]
    for name, passed in checks:
        print(f"{'PASS' if passed else 'FAIL'}  {name}")
    print(f"factory-gate selftest: {len(checks) - len(failed)}/"
          f"{len(checks)} passed")
    return 1 if failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true")
    sub = parser.add_subparsers(dest="command")
    validate = sub.add_parser("validate")
    validate.add_argument("file")
    validate.add_argument("--today", help="YYYY-MM-DD, for testing")
    route = sub.add_parser("route")
    route.add_argument("kind")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if args.command == "validate":
        with open(args.file, encoding="utf-8") as handle:
            data = json.load(handle)
        today = (datetime.date.fromisoformat(args.today)
                 if args.today else None)
        ok, results, errors = validate_claims(data, today)
        for result in results:
            line = (f"{result['id']}: claimed={result['claimed']} "
                    f"effective={result['effective']}")
            if result["reasons"]:
                line += f" ({'; '.join(result['reasons'])})"
            print(line)
        for error in errors:
            print(f"FAIL  {error}", file=sys.stderr)
        print("factory-gate validate: " + ("PASS" if ok else "FAIL"))
        return 0 if ok else 1
    if args.command == "route":
        print(json.dumps(route_decision(args.kind), indent=2))
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
