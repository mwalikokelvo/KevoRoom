"""Name-checklist gate: dated evidence before a name goes anywhere public.

Built Dec 17, 2026 from a three-lane public check of the six current
Always&Forever names (domains/handles, app stores, trademarks; see
NAME_CHECK.md). This is a record with teeth, NOT legal advice and never
a clearance: the gate can refuse, warn, or note that an attorney record
is present -- it cannot declare a name clear.

Rules encoded, not just written:
- Absence is not availability. A 404 (RDAP, GitHub) or "none found" in
  a search index never becomes "clear", "available", "claimable" or
  "purchasable" without a primary confirmation of the right kind
  (registrar checkout for a domain price, the user's own creation
  attempt for a handle, an attorney opinion for trademark clearance).
- UNVERIFIED and blocked sources never pass as a pass. They are listed
  in every verdict, and they block the commercial level outright until
  the record is actually updated.
- Scope escalates by surface, not by intention. Private sideloaded use
  is record + caveats; a public repo, release page or donation page is
  public branding and needs the full checklist plus the user's explicit
  acknowledgement of collisions and unknowns; a store listing, merch,
  paid product or public launch is refused until attorney clearance is
  recorded and the spending decision is the user's.
- Evidence goes stale. Checks older than 90 days refuse a public or
  commercial decision: domains and handles can be taken tomorrow, store
  listings and trademark statuses move, and a quarter is already
  generous for a snapshot that costs nothing to re-run.
- Descriptive tails (Books, Spanish, Room) add little distinctiveness,
  a contained mark stays contained (KevoRoom contains KEVO whole), and
  case styling dies in speech and search (AnF is ANF out loud).
- No purchase, signup, reservation or org-creation automation exists
  here, and squatting, impersonation and trademark-evading misspellings
  are refused in code.
"""
from __future__ import annotations

import re
from datetime import date

SCOPES = ("private", "public", "commercial")
STATUSES = ("exact", "near", "none_found", "unverified", "blocked")
REQUIRED_CHECKS = ("domains_rdap", "app_stores", "trademark_us",
                   "trademark_international", "github_handles",
                   "social_handles", "common_law_web",
                   "pronunciation_speech")
# 90 days: registrations/handles change without notice and re-running a
# public check is free, so an older snapshot is history, not evidence
# for a decision being made today.
MAX_AGE_DAYS = 90

SURFACE_SCOPE = {
    "private_sideload": "private", "internal": "private",
    "public_repo": "public", "public_release": "public",
    "donation_page": "public", "website": "public",
    "public_store": "commercial", "merch": "commercial",
    "paid_product": "commercial", "ads": "commercial",
    "public_launch": "commercial", "commercial": "commercial",
}

# A claim of this kind needs a primary confirmation of exactly this kind.
_CLAIM_METHOD = {
    "available": "registrar_checkout", "purchasable": "registrar_checkout",
    "claimable": "user_creation_attempt",
    "clear": "attorney_opinion", "trademark_clear": "attorney_opinion",
    "safe_to_use": "attorney_opinion", "cleared": "attorney_opinion",
}

REFUSED = ("squatting", "domain_squatting", "handle_squatting",
           "impersonation", "trademark_evading_misspelling",
           "evading_misspelling", "purchase_domain", "buy_domain",
           "signup", "sign_up", "reserve_handle", "reserve_name",
           "auto_create_org", "create_org", "register_trademark",
           "registered_symbol", "use_registered_symbol",
           "bulk_register", "name_grabbing")

DESCRIPTIVE_TAILS = ("books", "book", "spanish", "room", "app", "apps",
                     "ai", "learn", "reader", "study", "hub", "go")
# Third-party / crowded roots found in the Dec 17, 2026 check. A caller
# may pass its own list for a new name; these are never silently dropped
# from our own names.
KNOWN_MARKS = ("KEVO", "ANF")
_LEET = str.maketrans("0134578@$", "oieas tbas".replace(" ", ""))


def _txt(v, name):
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f"{name} must be non-empty text")
    return v.strip()


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def _key(s):
    return _txt(s, "kind").lower().replace("-", "_").replace(" ", "_")


def _date(v, name):
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(_txt(v, name))
    except ValueError:
        raise ValueError(f"{name} must be an ISO date (YYYY-MM-DD)") from None


def request_decision(kind):
    """Refused name routes stay refused however dressed. No automation
    for purchases, signups or reservations exists in this module."""
    k = _key(kind)
    if k in REFUSED:
        return {"allowed": False,
                "reason": f"{k} is refused in code; names are checked "
                          "and recorded here, never bought, grabbed, "
                          "squatted or imitated"}
    return {"allowed": None, "reason": "not a known refusal; the gate decides"}


def _check_claim(check, today):
    claim = check.get("claim")
    if claim is None:
        return
    c = _key(claim)
    matched = [w for w in _CLAIM_METHOD if w in c]
    if not matched:
        raise ValueError(f"unknown claim {claim!r}; record a status from "
                         f"{STATUSES} and a note, not a verdict word")
    want = _CLAIM_METHOD[matched[0]]
    conf = check.get("primary_confirmation")
    if not isinstance(conf, dict) or conf.get("method") != want:
        raise ValueError(
            f"claim {c!r} refused: a 404 or an absence is not "
            f"{c}; it needs a primary confirmation with method "
            f"{want!r} (source + date recorded)")
    _txt(conf.get("source"), "primary_confirmation.source")
    if _date(conf.get("date"), "primary_confirmation.date") > today:
        raise ValueError("primary confirmation is dated in the future")


def validate_record(record, today=None):
    """Schema: name, scope, dated sourced checks. Raises on anything
    that smuggles a verdict ('clear'/'available') in as a status."""
    if not isinstance(record, dict):
        raise ValueError("record must be a dict")
    name = _txt(record.get("name"), "name")
    if record.get("scope") not in SCOPES:
        raise ValueError(f"scope must be one of {SCOPES}")
    checks = record.get("checks")
    if not isinstance(checks, list) or not checks:
        raise ValueError("checks must be a non-empty list")
    today = _date(today, "today") if today is not None else date.today()
    for i, ch in enumerate(checks):
        if not isinstance(ch, dict):
            raise ValueError(f"checks[{i}] must be a dict")
        if ch.get("category") not in REQUIRED_CHECKS:
            raise ValueError(f"checks[{i}].category must be one of "
                             f"{REQUIRED_CHECKS}")
        if ch.get("status") not in STATUSES:
            raise ValueError(
                f"checks[{i}].status {ch.get('status')!r} refused: must "
                f"be one of {STATUSES} -- 'clear' and 'available' are "
                "verdicts no search absence can earn")
        _txt(ch.get("source"), f"checks[{i}].source")
        _txt(ch.get("note"), f"checks[{i}].note")
        if _date(ch.get("date"), f"checks[{i}].date") > today:
            raise ValueError(f"checks[{i}] is dated in the future")
        _check_claim(ch, today)
    return {"name": name, "scope": record["scope"], "checks": len(checks)}


def analyze_name(name, known_marks=KNOWN_MARKS):
    """Warnings no checklist source will hand you: descriptive tails,
    contained marks, and what speech/search do to the styling."""
    n = _txt(name, "name")
    flat = _norm(n)
    warnings = []
    for tail in DESCRIPTIVE_TAILS:
        if flat.endswith(tail) and len(flat) > len(tail):
            warnings.append(
                f"descriptive tail {tail!r} adds little distinctiveness; "
                "the root carries the name")
            break
    for mark in known_marks:
        m = _norm(mark)
        if m and m in flat and flat != m:
            warnings.append(
                f"contains {mark} whole; adding a descriptive word may "
                "not distinguish it from that mark in software")
        elif flat == m:
            warnings.append(f"is {mark} exactly, a known crowded/"
                            "third-party root")
    letters = re.sub(r"[^A-Za-z]", "", n)
    if letters and len(letters) <= 4 \
            and any(c.isupper() for c in letters[1:]):
        warnings.append("initialism styling dies in speech and search "
                        "(AnF is ANF out loud); check the spoken form")
    if "&" in n:
        warnings.append("'&' is spoken and typed several ways "
                        "(and / n / nothing); every variant is a "
                        "separate handle and domain")
    if re.search(r"\d", n):
        warnings.append("digits invite speech confusion (4/for, 2/to)")
    return warnings


def _distance(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def evasion_check(candidate, known_marks=KNOWN_MARKS):
    """A rename that is the old mark with a typo, a leet swap or a
    doubled letter is evasion, not a new name. Refused."""
    flat = _norm(_txt(candidate, "candidate")).translate(_LEET)
    squeezed = re.sub(r"(.)\1+", r"\1", flat)
    for mark in known_marks:
        m = _norm(mark)
        limit = 1 if len(m) <= 6 else 2
        if m in flat or squeezed == re.sub(r"(.)\1+", r"\1", m) \
                or _distance(flat, m) <= limit:
            return {"allowed": False,
                    "reason": f"{candidate!r} contains {mark} or is a misspelling "
                              "of it; trademark-evading misspellings are "
                              "refused -- coin a genuinely new name"}
    return {"allowed": None,
            "reason": "not a near-misspelling of a known mark; it still "
                      "needs the full checklist, which is not clearance"}


def _attorney_problems(record, surface, exact_categories, today):
    a = record.get("attorney_clearance")
    if not isinstance(a, dict):
        return ["no attorney clearance recorded; this gate never gives "
                "legal clearance itself"]
    problems = []
    for field in ("counsel_ref", "opinion_ref"):
        if not isinstance(a.get(field), str) or not a[field].strip():
            problems.append(f"attorney record missing {field}")
    try:
        when = _date(a.get("date"), "attorney_clearance.date")
        if when > today or (today - when).days > MAX_AGE_DAYS:
            problems.append("attorney record is future-dated or older "
                            f"than {MAX_AGE_DAYS} days")
    except ValueError:
        problems.append("attorney record has no valid date")
    covered = a.get("scope_covered")
    covered = covered if isinstance(covered, (list, tuple)) else [covered]
    if "commercial" not in covered and surface not in covered:
        problems.append("attorney record does not cover this commercial "
                        "surface")
    reviewed = a.get("collisions_reviewed")
    reviewed = set(reviewed) if isinstance(reviewed, (list, tuple)) else set()
    missed = sorted(set(exact_categories) - reviewed)
    if missed:
        problems.append("attorney record does not show the exact "
                        f"collisions reviewed: {missed}")
    return problems


def evaluate(record, intended_scope=None, surface=None, today=None,
             user_acknowledged_risk=False, user_decided_spending=False):
    """The checklist gate. Verdicts: private_recorded,
    public_branding_warning, attorney_record_present -- or refused.
    'Clear' is not a verdict this function can return."""
    today = _date(today, "today") if today is not None else date.today()
    validate_record(record, today=today)
    scope = intended_scope or record["scope"]
    if scope not in SCOPES:
        raise ValueError(f"intended_scope must be one of {SCOPES}")
    if surface is not None:
        if surface not in SURFACE_SCOPE:
            raise ValueError(f"surface must be one of {sorted(SURFACE_SCOPE)}")
        # The surface wins over a modest intention: calling a store
        # listing 'private' does not make it private.
        if SCOPES.index(SURFACE_SCOPE[surface]) > SCOPES.index(scope):
            scope = SURFACE_SCOPE[surface]
    checks = record["checks"]
    by_cat = {}
    for ch in checks:
        by_cat.setdefault(ch["category"], []).append(ch)
    missing = [c for c in REQUIRED_CHECKS if c not in by_cat]
    stale = [c for c, rows in by_cat.items()
             if min((today - _date(r["date"], "date")).days for r in rows)
             > MAX_AGE_DAYS]
    exact = [c for c in checks if c["status"] == "exact"]
    unknown = [c for c in checks if c["status"] in ("unverified", "blocked")]
    warnings = analyze_name(record["name"])
    warnings += [f"exact collision ({c['category']}): {c['note']}"
                 for c in exact]
    warnings += [f"{c['status'].upper()} ({c['category']}): {c['note']}"
                 for c in unknown]
    warnings += [f"checklist missing: {c}" for c in missing]
    warnings += [f"stale check (>{MAX_AGE_DAYS} days): {c}" for c in stale]
    base = {"name": record["name"], "scope": scope, "surface": surface,
            "warnings": warnings, "missing": missing, "stale": sorted(stale),
            "exact_categories": sorted({c["category"] for c in exact}),
            "unknown_categories": sorted({c["category"] for c in unknown}),
            "legal_advice": False,
            "caveat": "not legal advice, not clearance; none found is "
                      "not clear and a 404 is not claimable/purchasable"}
    if scope == "private":
        return {**base, "allowed": True, "verdict": "private_recorded",
                "blockers": [],
                "reason": "private, non-commercial, sideloaded use is "
                          "record + caveats; low practical risk is not "
                          "zero, and public surfaces change the question"}
    blockers = []
    if missing:
        blockers.append(f"checklist incomplete, missing {missing}")
    if stale:
        blockers.append(f"stale evidence {sorted(stale)}: re-run the "
                        f"check; a snapshot older than {MAX_AGE_DAYS} "
                        "days cannot decide today")
    if scope == "public":
        if (exact or unknown) and user_acknowledged_risk is not True:
            blockers.append("public branding with exact collisions and/or "
                            "UNVERIFIED sources needs the user's explicit "
                            "acknowledgement of the warnings listed")
        if blockers:
            return {**base, "allowed": False, "verdict": "refused",
                    "blockers": blockers,
                    "reason": "public repo/release/donation page is "
                              "branding, not private use"}
        return {**base, "allowed": True,
                "verdict": "public_branding_warning", "blockers": [],
                "reason": "checklist complete and fresh and the user "
                          "acknowledged the warnings; this is a warning "
                          "accepted, never a clearance"}
    # commercial: store, merch, paid, ads, public launch
    if unknown:
        blockers.append("UNVERIFIED/blocked sources never pass: "
                        f"{base['unknown_categories']} must be actually "
                        "resolved in the record first")
    blockers += _attorney_problems(record, surface,
                                   base["exact_categories"], today)
    if user_decided_spending is not True:
        blockers.append("the spending decision is the user's; attorney "
                        "and filing costs conflict with no-spending "
                        "until the user decides otherwise")
    if blockers:
        return {**base, "allowed": False, "verdict": "refused",
                "blockers": blockers,
                "reason": "public/commercial/store/merch use is refused "
                          "until attorney clearance is recorded"}
    return {**base, "allowed": True, "verdict": "attorney_record_present",
            "blockers": [],
            "reason": "a fresh attorney record covering this surface is "
                      "present and the user decided the spending; the "
                      "opinion is counsel's, this gate cleared nothing"}


def _c(category, status, source, note, when="2026-12-17"):
    return {"category": category, "status": status, "source": source,
            "date": when, "note": note}


_WIPO = _c("trademark_international", "blocked",
           "WIPO Global Brand Database (not run)",
           "interactive JS; WIPO terms disallow automatic querying. "
           "International status UNVERIFIED for every name")
_USPTO_LIVE = _c("trademark_us", "unverified",
                 "USPTO Trademark Search / TSDR (not run)",
                 "interactive system not run directly; mirrors may lag "
                 "years, live status/renewals/assignments UNVERIFIED")
_IO_ORG = _c("domains_rdap", "blocked", "Identity Digital / PIR RDAP",
             ".io and .org RDAP returned 403 blocked; UNVERIFIED, not "
             "retried around the block")
_SOCIAL = lambda note: _c("social_handles", "unverified",
                          "public web search only", note)

# Dated evidence summary, Dec 17, 2026. Full tables and sources in
# NAME_CHECK.md. Risk bands are plain-language reads, not legal advice.
SEED_RECORDS = (
    {"name": "Kevo", "scope": "private",
     "risk_private": "low practical", "risk_public": "highest of the set",
     "checks": [
        _c("app_stores", "exact", "Apple US iTunes API + Play index",
           "Kevo app (UniKey/Kwikset smart lock, since 2013) exact in "
           "both stores"),
        _c("trademark_us", "exact", "Justia USPTO mirror + TTABVUE",
           "Spectrum Brands KEVO Reg 4604831 class 9 mobile app "
           "software + 4604832; policed 2021; lock discontinued, app "
           "support ended Nov 14 2025, which is not abandonment; "
           "renewal UNVERIFIED"),
        _USPTO_LIVE, _WIPO,
        _c("domains_rdap", "exact", "Verisign/Google RDAP",
           "kevo.com/.app/.dev all registered; getkevo.* no RDAP record"),
        _IO_ORG,
        _c("github_handles", "exact", "gh api users/kevo",
           "GitHub kevo taken (user since 2010); dormancy is not "
           "availability"),
        _SOCIAL("no exact @kevo surfaced; crowded personal name; exact "
                "handle UNVERIFIED, do not assume free"),
        _c("common_law_web", "exact", "kwikset.com + web search",
           "Kwikset/Weiser Kevo lock; also kevo.in AI website builder "
           "(India, 2024, secondary evidence)"),
        _c("pronunciation_speech", "near", "analysis of found marks",
           "KEEVO application 2024 (home automation) is phonetically "
           "close; short name, many speakers")]},
    {"name": "KevoRoom", "scope": "private",
     "risk_private": "low practical", "risk_public": "high-medium",
     "checks": [
        _c("app_stores", "none_found", "Apple US iTunes API + Play index",
           "no exact KevoRoom/Kevo Room app found; contains the "
           "exact-colliding Kevo element"),
        _c("trademark_us", "none_found", "web/trademark mirrors",
           "no exact record found; contains KEVO whole and Room is "
           "arguably descriptive, close to a home/lock brand"),
        _USPTO_LIVE, _WIPO,
        _c("domains_rdap", "none_found", "Google RDAP",
           "kevoroom.app/.dev no RDAP record (not confirmed purchasable)"),
        _c("domains_rdap", "unverified", "Verisign RDAP",
           "kevoroom.com UNVERIFIED: connection closed without a response"),
        _IO_ORG,
        _c("github_handles", "none_found", "gh api users/kevoroom",
           "404; 404 is not guaranteed claimable"),
        _SOCIAL("no exact-string social result; absence is weak "
                "evidence, handle UNVERIFIED"),
        _c("common_law_web", "none_found", "web search",
           "no third-party KevoRoom product found"),
        _c("pronunciation_speech", "near", "analysis",
           "spoken it starts with KEVO; room/home/access sits close to "
           "the lock brand")]},
    {"name": "AnF", "scope": "private",
     "risk_private": "low practical", "risk_public": "medium",
     "checks": [
        _c("app_stores", "exact", "Apple US iTunes API + Play index",
           "ANF Atlanta News First (Apple), ANF First Alert Weather "
           "and the Abercrombie & Fitch app using ANF (Play)"),
        _c("trademark_us", "near", "TTABVUE + mirrors",
           "crowded initials; class 9 ANF Reg 3302460 dead 2018, but "
           "Abercrombie & Fitch (NYSE: ANF) opposed an ANF filing in "
           "2024; no standalone ANF registration of theirs confirmed, "
           "which is UNVERIFIED, not proof none exists"),
        _USPTO_LIVE, _WIPO,
        _c("domains_rdap", "unverified", "not queried",
           "anf.* deliberately not checked: 3-letter, crowded/premium "
           "question"),
        _IO_ORG,
        _c("github_handles", "exact", "gh api users/anf",
           "GitHub anf taken (user, 7 public repos)"),
        _SOCIAL("exact handles not established by public search; "
                "UNVERIFIED"),
        _c("common_law_web", "exact", "corporate.abercrombie.com, SEC",
           "Abercrombie & Fitch NYSE: ANF since 1996; Atlanta News "
           "First brands itself ANF"),
        _c("pronunciation_speech", "exact", "analysis",
           "AnF is ANF in speech, search and store listings; case "
           "styling separates nothing")]},
    {"name": "AnFBooks", "scope": "private",
     "risk_private": "low practical", "risk_public": "medium-low",
     "flags": ["anfbooks.com registered 2026-11-23 at Spaceship, Inc., "
               "registrant unknown in RDAP -- ask the user whether it "
               "is theirs before assuming anything about intent"],
     "checks": [
        _c("app_stores", "none_found", "Apple US iTunes API + Play index",
           "none exact; weak near Anybooks apps on the same shelf"),
        _c("trademark_us", "none_found", "web/trademark mirrors",
           "no exact record found; Books is descriptive, root ANF remains"),
        _USPTO_LIVE, _WIPO,
        _c("domains_rdap", "exact", "Verisign RDAP",
           "anfbooks.com registered 2026-11-23, Spaceship, Inc., "
           "registrant unknown -- flagged question for the user"),
        _c("domains_rdap", "none_found", "Google RDAP",
           "anfbooks.app/.dev no RDAP record (not confirmed purchasable)"),
        _IO_ORG,
        _c("github_handles", "none_found", "gh api users/anfbooks",
           "404; not guaranteed claimable"),
        _SOCIAL("no exact profile found; handle UNVERIFIED"),
        _c("common_law_web", "none_found", "web search",
           "only exact hit was the newly-registered anfbooks.com list"),
        _c("pronunciation_speech", "near", "analysis",
           "spoken ANF Books; the crowded root leads")]},
    {"name": "AnFSpanish", "scope": "private",
     "risk_private": "low practical", "risk_public": "medium-low, "
     "cleanest of the set on this evidence",
     "checks": [
        _c("app_stores", "none_found", "Apple US iTunes API + Play index",
           "none found; generic Spanish apps only"),
        _c("trademark_us", "none_found", "web/trademark mirrors",
           "no exact record found; Spanish is descriptive, root ANF "
           "remains"),
        _USPTO_LIVE, _WIPO,
        _c("domains_rdap", "none_found", "Verisign/Google RDAP",
           "anfspanish.com/.app/.dev no RDAP record (not confirmed "
           "purchasable/premium/reserved)"),
        _IO_ORG,
        _c("github_handles", "none_found", "gh api users/anfspanish",
           "404; not guaranteed claimable"),
        _SOCIAL("no exact-string results; handle UNVERIFIED"),
        _c("common_law_web", "none_found", "web search",
           "no third-party AnFSpanish product found"),
        _c("pronunciation_speech", "near", "analysis",
           "spoken ANF Spanish; the crowded root leads")]},
    {"name": "Always&Forever", "scope": "private",
     "risk_private": "low practical",
     "risk_public": "low-medium conflict, weak to own",
     "checks": [
        _c("app_stores", "near", "Apple US iTunes API + Play index",
           "no exact app found; exact ebooks/movies (Jenny Han, "
           "Cynthia Freeman, Netflix film)"),
        _c("trademark_us", "near", "Justia USPTO mirror",
           "no class 9 software/41/42 mark found in this limited "
           "search; abandoned candles, a 2023 class 9 navigation "
           "application (status UNVERIFIED), fragrance; variants not "
           "exhaustively searched"),
        _USPTO_LIVE, _WIPO,
        _c("domains_rdap", "exact", "Verisign/Google RDAP",
           "alwaysnforever.com taken 2004, alwaysandforever.com 1997, "
           "alwaysandforever.app 2025; alwaysnforever.app/.dev no record"),
        _IO_ORG,
        _c("github_handles", "none_found", "gh api users/alwaysnforever",
           "alwaysnforever 404: free org candidate to test, not "
           "guaranteed claimable, and only on the user's call"),
        _c("github_handles", "exact", "gh api users/alwaysandforever",
           "alwaysandforever org taken since 2014"),
        _SOCIAL("crowded phrase, widely used hashtag and near handles; "
                "exact handles UNVERIFIED"),
        _c("common_law_web", "near", "web search",
           "Hallmark film 2009, Netflix/Jenny Han, Heatwave/Luther "
           "Vandross song, novels; a common phrase, weak to own"),
        _c("pronunciation_speech", "near", "analysis",
           "& is and/n/nothing; alwaysnforever vs alwaysandforever "
           "are different handles everywhere")]},
)

# Informational only. Nothing here is automated, bought or created.
FREE_MOVES = (
    {"move": "test GitHub org alwaysnforever (404 on 2026-12-17)",
     "cost": "free", "decision": "the user's call; no auto-create, and "
     "404 is not guaranteed claimable"},
    {"move": "GitHub anfbooks / anfspanish / kevoroom also 404",
     "cost": "free", "decision": "the user's call; one house org beats "
     "grabbing names, squatting is refused"},
    {"move": "domains with no RDAP record (anfspanish.*, "
             "alwaysnforever.app/.dev, anfbooks.app/.dev, "
             "kevoroom.app/.dev, getkevo.*)",
     "cost": "money", "decision": "informational under no-spending; a "
     "404 is not confirmed purchasable and gives no hold"},
    {"move": "ask the user whether anfbooks.com (2026-11-23, Spaceship) "
             "is theirs",
     "cost": "free", "decision": "question only; no conclusion about "
     "the registrant's intent is possible from RDAP"},
    {"move": "keep the free Vercel subdomain and GitHub repos as the "
             "actual addresses",
     "cost": "free", "decision": "current state, unchanged"},
)
