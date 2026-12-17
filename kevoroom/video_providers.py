"""Honest free-video provider catalogue + BYO-account quota ledger.

Dec 17, 2026 carousel harvest: eight "free videos" claims checked against
primary pricing/terms/privacy pages only (see VIDEO_PROVIDERS.md). Headline:
not one claim survived as stated. Credits are not videos, daily login
credits are not a monthly allowance, a paused generator is not 300/day,
and "unlimited" with no published quota is unverified, not unlimited.

Rules encoded, never worked around:
- Local first. Own footage + motion graphics + captions + licensed local
  TTS (reel_studio) is the only truly unlimited, private, commercial-safe
  route. Cloud is an optional clip source, never the pipeline.
- Bring your own single account. No signup by the app, no multi-account,
  no quota evasion, no scraping/scripted mass generation, no unofficial
  account-automation APIs. Where no official API exists the route is a
  manual handoff: prompt pack out, clip back in with provenance.
- Rights gate before generation: commercial use only where primary terms
  clearly grant it. Conflicting, non-commercial or unverified = refused
  for commercial, labelled for personal.
- Private material never goes to a provider that trains on inputs by
  default or whose training terms are unverified.
- Quotas rot. Every entry carries checked_on; stale entries must be
  re-verified before a job is planned on them. Promos carry an end date
  and stop counting after it.
- Ledger reserves before generation, commits actuals, no rollover unless
  the provider says so, and a dropped/unknown result stays spent until
  the user reconciles it (never auto-retried into a double spend).
"""
import datetime

CHECKED = "2026-12-17"
STALE_DAYS = 30

# rights: commercial | personal | conflicting | unverified
# training: trains_default | no_training | unverified
# api: official | none_found | paid_separate
CATALOGUE = {
    "local": {
        "name": "Local reel studio", "claim": None, "verdict": "ours",
        "reality": "Own footage, HyperFrames motion graphics, FFmpeg, "
                   "Whisper captions, own voice/licensed local TTS. "
                   "No quota, no watermark, nothing leaves the machine. "
                   "Local text-to-video generation on an 8 GB integrated-"
                   "graphics laptop is NOT claimed; UNVERIFIED and not "
                   "planned on.",
        "quota": None, "period": None, "watermark": "none",
        "rights": "commercial", "training": "no_training", "api": "official",
        "signup": False, "checked_on": CHECKED, "local": True,
    },
    "google_flow": {
        "name": "Google Flow", "claim": "30 videos per month",
        "verdict": "false_as_stated_understated",
        "reality": "50 credits/day, no rollover, refresh on first "
                   "generation; Veo 3.1 Lite 8s 720p = 10 credits, so "
                   "5 clips/day (~150/30 days if used daily). Omni Flash "
                   "1.2 free up to 10s. Veo Fast/Quality retired from "
                   "Flow Dec 5 2026. Non-subscribers may be blocked "
                   "14:00-17:00 UTC peak. 18+ age-verified.",
        "quota": 50, "period": "day", "unit": "credits", "rollover": False,
        "cost_per_clip": 10, "watermark": "SynthID invisible always; "
                        "visible mark toggle (auto in some regions)",
        "rights": "unverified", "training": "trains_default",
        "api": "none_found", "signup": True, "checked_on": CHECKED,
        "notes": "Opt out of product improvement exists; human review "
                 "sample by default. No prominent-people generation.",
    },
    "google_vids": {
        "name": "Google Vids", "claim": "7 videos per month",
        "verdict": "false_as_official_limit",
        "reality": "Personal account baseline 60 seconds/month AI video "
                   "(7x8s arithmetic is likely the claim origin), resets "
                   "1st 12am PT, no rollover. Promo Dec 16 2026: up to 25 "
                   "AI videos at no cost through Jan 31 2027; per-month "
                   "vs total and length cap UNVERIFIED. Google pages "
                   "conflict; one is stale.",
        "quota": 60, "period": "month", "unit": "seconds", "rollover": False,
        "promo_until": "2027-01-31",
        "watermark": "SynthID invisible every clip; visible UNVERIFIED",
        "rights": "conflicting", "training": "unverified",
        "api": "none_found", "signup": True, "checked_on": CHECKED,
        "notes": "Unofficial account-automation Vids APIs exist: refused.",
    },
    "digen": {
        "name": "Digen AI", "claim": "80 videos per month",
        "verdict": "inflated_unverifiable",
        "reality": "50 credits/day on daily login; documented example 5s "
                   "= 30 credits, free 360p/5s only, so ~50 watermarked "
                   "360p clips on perfect attendance if credits "
                   "accumulate (expiry UNVERIFIED). Cheapest house rate "
                   "unpublished.",
        "quota": 50, "period": "day", "unit": "credits", "rollover": False,
        "cost_per_clip": 30, "watermark": "yes, free tier",
        "rights": "conflicting", "training": "trains_default",
        "api": "official", "signup": True, "checked_on": CHECKED,
        "notes": "Pricing FAQ grants free commercial licence, terms tie "
                 "licence to payment and take sublicensable research "
                 "licence; creations may be published/reused. Free API "
                 "quota UNVERIFIED. Lookalike digenai.pro refused.",
    },
    "vidu": {
        "name": "Vidu AI", "claim": "50 videos per month",
        "verdict": "false_order_of_magnitude",
        "reality": "40 free credits/month official; free Q4 540p = 2 "
                   "credits/sec, so 20 seconds total/month (four 5s "
                   "clips). Fifty 5s clips need 500 credits. Paid "
                   "off-peak quotas likely inflated the claim.",
        "quota": 40, "period": "month", "unit": "credits", "rollover": False,
        "cost_per_clip": 10, "watermark": "yes, free tier",
        "rights": "personal", "training": "trains_default",
        "api": "paid_separate", "signup": True, "checked_on": CHECKED,
        "notes": "Perpetual sublicensable licence incl. AI training. "
                 "Botting/VPN circumvention banned.",
    },
    "dola": {
        "name": "Dola AI", "claim": "15 videos per month",
        "verdict": "unverifiable",
        "reality": "Official listing: free video 'a limited number of "
                   "times each day' - no count, duration, resolution or "
                   "watermark published. Region-limited; US availability "
                   "UNVERIFIED from primary. Lookalike domains are not "
                   "Dola and their credits are not Dola's.",
        "quota": None, "period": "day", "unit": "unpublished",
        "watermark": "UNVERIFIED", "rights": "personal",
        "training": "trains_default", "api": "none_found", "signup": True,
        "checked_on": CHECKED,
        "notes": "Private/non-commercial only; one account per phone; "
                 "automation over rate limits banned.",
    },
    "pavo": {
        "name": "Pavo AI", "claim": "unlimited free videos",
        "verdict": "inflated_count_unverified",
        "reality": "Real app publishes no quota, credits, resolution, "
                   "watermark, rights or price. Official Agnes API "
                   "catalog: free video 1 actual executable RPM; token "
                   "plans 500 video-seconds/day. A lookalike site "
                   "claiming to be official has conflicting identity "
                   "and plan names: do not pay there.",
        "quota": None, "period": None, "unit": "unpublished",
        "watermark": "UNVERIFIED", "rights": "unverified",
        "training": "unverified", "api": "official", "signup": True,
        "checked_on": CHECKED,
        "notes": "Unpublished quota is never rendered as unlimited.",
    },
    "vheer": {
        "name": "Vheer (carousel: Veer)", "claim": "300 videos per day",
        "verdict": "unverifiable_misleading",
        "reality": "No primary page states any daily number. "
                   "Image-to-video free Quality 5-20s, 768px long edge, "
                   "watermark-free, cap UNVERIFIED; text-to-video "
                   "generation paused for all plans at check. Pricing "
                   "page unavailable, payment account under review.",
        "quota": None, "period": None, "unit": "unpublished",
        "watermark": "none on free image-to-video at check",
        "rights": "commercial", "training": "no_training",
        "api": "none_found", "signup": True, "checked_on": CHECKED,
        "notes": "Best terms found: full ownership, no training, routine "
                 "media deletion ~6h, video commercial regardless of "
                 "subscription (free text-to-image personal only). "
                 "Paused generator means not a pipeline today.",
    },
    "taaft": {
        "name": "TAAFT (carousel: TafVideo)", "claim": "100 videos per day",
        "verdict": "unverifiable_primary",
        "reality": "Official newsletter: free including commercial use, "
                   "no daily number; terms allow undisclosed daily caps "
                   "at sole discretion. Secondary screenshots of 100/day "
                   "~8s are plausible, not proof. Duration/resolution/"
                   "watermark UNVERIFIED primary.",
        "quota": None, "period": "day", "unit": "undisclosed_cap",
        "watermark": "UNVERIFIED", "rights": "commercial",
        "training": "unverified", "api": "none_found", "signup": True,
        "checked_on": CHECKED,
        "notes": "Scripted mass generation and limit circumvention "
                 "banned; manual handoff only.",
    },
}


def _date(s):
    return datetime.date.fromisoformat(str(s)[:10])


def is_stale(entry, today=None):
    today = _date(today) if today else datetime.date.today()
    return (today - _date(entry["checked_on"])).days > STALE_DAYS


def real_clips(entry):
    """Clips per period from documented math only; None if unpublished.
    Credits are never presented as videos."""
    if entry.get("local"):
        return "no quota (own material)"
    q, c = entry.get("quota"), entry.get("cost_per_clip")
    if q is None or not c:
        return None
    return q // c


def check_job(provider_id, commercial=False, private=False, today=None,
              account="own", automation=False):
    """Return (allowed, reasons). Refusals are in code, not warnings."""
    e = CATALOGUE.get(provider_id)
    if e is None:
        return False, [f"unknown provider {provider_id!r}; catalogue only"]
    r = []
    if account != "own":
        r.append("bring your own single account; multi-account and "
                 "quota evasion refused")
    if automation and e["api"] != "official":
        r.append("no official API: manual handoff only, no scraping, "
                 "scripted mass generation or account automation")
    if commercial and e["rights"] != "commercial":
        r.append(f"commercial use refused: rights are {e['rights']} "
                 "in primary terms")
    if private and e["training"] != "no_training":
        r.append(f"private material refused: training terms are "
                 f"{e['training']}")
    if not e.get("local") and is_stale(e, today):
        r.append(f"catalogue entry checked {e['checked_on']} is stale "
                 f"(>{STALE_DAYS} days); re-verify primary terms first")
    return not r, r


def recommend(commercial=False, private=False, today=None):
    """Local always first; cloud only what passes the gates, labelled."""
    out = []
    for pid, e in CATALOGUE.items():
        ok, why = check_job(pid, commercial, private, today)
        out.append({"id": pid, "name": e["name"], "allowed": ok,
                    "refusals": why, "clips_per_period": real_clips(e),
                    "period": e.get("period"), "watermark": e["watermark"],
                    "rights": e["rights"], "verdict": e["verdict"],
                    "route": "local" if e.get("local") else
                    ("official API, own key" if e["api"] == "official"
                     else "manual handoff")})
    out.sort(key=lambda x: (x["id"] != "local", not x["allowed"]))
    return out


def prompt_pack(provider_id, scenes, disclosure=True):
    """Manual-handoff pack: what to paste, what to bring back. The app
    never logs in, never scripts the provider site."""
    e = CATALOGUE[provider_id]
    return {
        "provider": e["name"], "route": "manual, own account",
        "prompts": [s.get("visual", "") for s in scenes],
        "before": ["Check the quota shown in your account against the "
                   "ledger; the catalogue may have rotted",
                   "No private faces/documents unless terms allow it"],
        "bring_back": ["clip file", "date generated", "credits actually "
                       "spent", "watermark present?"],
        "disclosure": ("AI/synthetic clip disclosed in export metadata"
                       if disclosure else None),
        "provenance_required": True,
    }


class QuotaLedger:
    """One account per provider. Reserve -> commit actual / release.
    Unknown results stay spent until reconciled by the user."""

    def __init__(self, state=None):
        self.state = state or {}   # pid -> {account, periods:{k:{spent,reserved}}}

    def _period_key(self, e, today):
        d = _date(today) if today else datetime.date.today()
        return d.isoformat() if e.get("period") == "day" else d.strftime("%Y-%m")

    def _slot(self, pid, today, account):
        e = CATALOGUE[pid]
        s = self.state.setdefault(pid, {"account": account, "periods": {}})
        if s["account"] != account:
            raise ValueError("second account for a provider refused: "
                             "quota evasion, not a feature")
        k = self._period_key(e, today)
        return e, s["periods"].setdefault(k, {"spent": 0, "reserved": 0,
                                              "unknown": 0})

    def remaining(self, pid, today=None, account="own"):
        e, p = self._slot(pid, today, account)
        if e.get("quota") is None:
            return None        # unpublished: never invented, never infinite
        return e["quota"] - p["spent"] - p["reserved"] - p["unknown"]

    def reserve(self, pid, amount, today=None, account="own"):
        if not isinstance(amount, (int, float)) or isinstance(amount, bool) \
                or amount <= 0:
            return False, "amount must be positive"
        e, p = self._slot(pid, today, account)
        if e.get("quota") is not None and amount > self.remaining(pid, today, account):
            return False, (f"only {self.remaining(pid, today, account)} "
                           f"{e.get('unit')} left this {e.get('period')}; "
                           "no rollover, no second account - use local "
                           "or wait for the reset")
        p["reserved"] += amount
        return True, "reserved"

    def commit(self, pid, reserved, actual, today=None, account="own"):
        _, p = self._slot(pid, today, account)
        p["reserved"] = max(0, p["reserved"] - reserved)
        p["spent"] += actual
        return p

    def unknown(self, pid, reserved, today=None, account="own"):
        """Dropped result: stays counted, never auto-retried."""
        _, p = self._slot(pid, today, account)
        p["reserved"] = max(0, p["reserved"] - reserved)
        p["unknown"] += reserved
        return p

    def reconcile(self, pid, amount, was_spent, today=None, account="own"):
        _, p = self._slot(pid, today, account)
        p["unknown"] = max(0, p["unknown"] - amount)
        if was_spent:
            p["spent"] += amount
        return p
