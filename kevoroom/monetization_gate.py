"""Monetization-later gate: parked by default, arithmetic before enthusiasm.

Built Dec 17 2026 from a no-code-SaaS video study (see
MONETIZATION_LATER.md). This is a note with teeth, not a business: no
SaaS, no signup, no spending, no payment integration, no premium
upsell in the free apps. It exists so a future business-plan decision
starts from evidence and net numbers, not ``price x customers``.

Rules encoded, not just written:
- Parked until the user says otherwise AND a business plan and a
  platform of our own exist. A video, a queue item, or an agent's
  enthusiasm can never unpark it.
- An AI-suggested idea is a hypothesis. Likes, comments and "I would
  pay" are not willingness to pay; money or a costly commitment is.
- Gross is never labelled income. Fees, refunds, disputes, variable
  cost, platform cost and support time come out first; tax is named
  as still owed unless a reserve is actually supplied.
- One currency per calculation. Mixing a EUR platform bill into a USD
  revenue number silently is how demo arithmetic lies.
- Unknown never passes: unknown export, unknown churn, unknown
  conversion stay UNVERIFIED and block the verdict that needs them.
- Lock-in is a gate, not a footnote: no code export, no data/customer
  portability, or code you may not even review means do not build a
  business on it, however fast the first demo is.
- The existing free apps stay free: nothing already free gets locked,
  no ads, no dark patterns, no fake scarcity, no rent-tomorrow
  timelines sold to anyone.
"""
from __future__ import annotations

import math

PARKED_REASON = ("monetization is parked until the user decides, with a "
                 "business plan and a business/platform of our own")

# Evidence that someone will pay, weakest first. Only the last two count
# as willingness to pay; the rest is interest, and interest is free.
EVIDENCE_TIERS = ("ai_idea", "likes", "survey", "interview_pain",
                  "waitlist", "costly_commitment", "paid")
PAYING_TIERS = ("costly_commitment", "paid")

REFUSED = ("lock_existing_free", "ads", "dark_patterns", "fake_scarcity",
           "guaranteed_income", "rent_tomorrow", "multi_account_quota",
           "undisclosed_paid_promotion", "spam_distribution",
           "fake_reviews", "sell_user_data")


def _num(v, name, lo=0.0, hi=None):
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or not math.isfinite(v):
        raise ValueError(f"{name} must be a finite number")
    if v < lo or (hi is not None and v > hi):
        raise ValueError(f"{name} out of range")
    return float(v)


def _txt(v, name):
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f"{name} must be non-empty text")
    return v.strip()


def request_decision(kind):
    """Refused monetization routes stay refused however dressed."""
    k = _txt(kind, "kind").lower().replace("-", "_").replace(" ", "_")
    if k in REFUSED:
        return {"allowed": False, "reason": f"{k} is refused in code"}
    return {"allowed": None, "reason": "not a known refusal; the gate decides"}


def unpark_check(user_decided=False, business_plan=False, own_platform=False,
                 legal_tax_checked=False, support_capacity=False,
                 ownership_ok=False, security_reviewed=False):
    """All of it, or parked. No partial credit, no agent override."""
    have = {"user_decided": bool(user_decided),
            "business_plan": bool(business_plan),
            "own_platform": bool(own_platform),
            "legal_tax_checked": bool(legal_tax_checked),
            "support_capacity": bool(support_capacity),
            "ownership_ok": bool(ownership_ok),
            "security_reviewed": bool(security_reviewed)}
    missing = [k for k, v in have.items() if not v]
    return {"parked": bool(missing), "missing": missing,
            "reason": PARKED_REASON if missing else
            "gate conditions met; the user's plan decides what happens"}


def validation_check(idea, audience, problem, evidence_tier,
                     evidence_count=0, current_workaround="",
                     ideas_in_flight=1):
    """One idea, a named audience, a problem people already pay to dodge.

    Returns a stage, never a promise. ``hypothesis`` is the honest label
    for anything an AI suggested and no human has paid for.
    """
    _txt(idea, "idea"); _txt(audience, "audience"); _txt(problem, "problem")
    if evidence_tier not in EVIDENCE_TIERS:
        raise ValueError(f"evidence_tier must be one of {EVIDENCE_TIERS}")
    n = _num(evidence_count, "evidence_count")
    if int(_num(ideas_in_flight, "ideas_in_flight", lo=1)) > 1:
        return {"stage": "scattered", "can_build": False,
                "reason": "focus on one idea; five half-validated ideas "
                          "validate nothing"}
    if evidence_tier not in PAYING_TIERS or n < 1:
        stage = "hypothesis" if evidence_tier in ("ai_idea", "likes",
                                                   "survey") else "interest"
        return {"stage": stage, "can_build": False,
                "reason": "no one has paid or committed anything costly; "
                          "talk to the audience and ask for money first",
                "workaround_named": bool(str(current_workaround).strip())}
    if not str(current_workaround).strip():
        return {"stage": "paid_but_unexplained", "can_build": False,
                "reason": "name what they do today instead; a problem with "
                          "no current workaround is usually no problem"}
    return {"stage": "validated_enough_to_test", "can_build": True,
            "reason": "paying evidence exists; smallest paid test next, "
                      "still subject to the parked gate",
            "paying_count": n}


def honest_mrr(price, customers, currency="USD", fee_pct=0.0,
               fee_fixed=0.0, platform_monthly=0.0,
               variable_per_customer=0.0, refund_pct=0.0,
               disputes=0, dispute_fee=0.0, support_hours=0.0,
               support_hour_value=0.0, tax_reserve_pct=None,
               other_currency_costs=None):
    """Net monthly arithmetic in ONE currency, unknowns named.

    ``other_currency_costs`` is refused rather than converted at an
    invented rate: convert it yourself at a dated rate, or leave it
    listed as still owed.
    """
    cur = _txt(currency, "currency").upper()
    if other_currency_costs:
        raise ValueError("convert other-currency costs at a dated rate "
                         "first; this gate invents no exchange rates")
    p = _num(price, "price"); c = _num(customers, "customers")
    gross = p * c
    refunds = gross * _num(refund_pct, "refund_pct", hi=100) / 100
    kept = gross - refunds
    # Processing fees are commonly NOT returned on refunds; charge them
    # on gross unless the processor's primary terms say otherwise.
    fees = gross * _num(fee_pct, "fee_pct", hi=100) / 100 \
        + c * _num(fee_fixed, "fee_fixed")
    costs = {"payment_fees": fees,
             "platform": _num(platform_monthly, "platform_monthly"),
             "variable": c * _num(variable_per_customer,
                                   "variable_per_customer"),
             "disputes": _num(disputes, "disputes")
             * _num(dispute_fee, "dispute_fee"),
             "support_time": _num(support_hours, "support_hours")
             * _num(support_hour_value, "support_hour_value")}
    net = kept - sum(costs.values())
    owed = []
    if tax_reserve_pct is None:
        owed.append("income/sales tax: no reserve supplied, still owed")
    else:
        reserve = max(net, 0.0) * _num(tax_reserve_pct, "tax_reserve_pct",
                                       hi=100) / 100
        costs["tax_reserve"] = reserve
        net -= reserve
    if not support_hours:
        owed.append("support time counted as 0: someone still answers mail")
    owed += ["customer acquisition cost, unless already in variable",
             "credits/top-ups and third-party API bills above plan",
             "domain, accounting, legal, payout holds and delays"]
    r = lambda v: round(v, 2)  # noqa: E731
    return {"currency": cur, "gross": r(gross),
            "gross_label": "gross before everything; never call it income",
            "refunds": r(refunds), "costs": {k: r(v) for k, v in costs.items()},
            "net_before_unlisted": r(net), "still_owed_or_unlisted": owed,
            "customers": c, "price": p}


def churn_math(customers, churn_pct_monthly=None, net_per_customer=None,
               acquisition_cost=None):
    """Standing still costs customers every month. Unknown churn blocks."""
    c = _num(customers, "customers")
    if churn_pct_monthly is None:
        return {"verdict": "UNVERIFIED",
                "reason": "churn unknown: '100 customers every month' "
                          "assumes nobody ever leaves"}
    ch = _num(churn_pct_monthly, "churn_pct_monthly", hi=100) / 100
    out = {"replace_per_month": round(c * ch, 2),
           "lifetime_months": round(1 / ch, 1) if ch else None,
           "note": "0% churn is a demo, not a measurement" if not ch else ""}
    if net_per_customer is not None and ch:
        ltv = _num(net_per_customer, "net_per_customer", lo=-10**9) / ch
        out["ltv_net"] = round(ltv, 2)
        if acquisition_cost is not None:
            cac = _num(acquisition_cost, "acquisition_cost")
            out["cac_ok"] = cac < ltv
            out["reason"] = ("acquisition costs more than a customer is "
                             "worth; growth loses money faster"
                             if cac >= ltv else "CAC under net LTV, on "
                             "these assumed numbers only")
    return out


def distribution_needed(customers_wanted, conversion_pct=None,
                        qualified_only=True):
    """Customers come from somewhere: how many qualified visitors?"""
    n = _num(customers_wanted, "customers_wanted")
    if conversion_pct is None:
        return {"verdict": "UNVERIFIED",
                "reason": "conversion unknown; 'post videos' is a channel, "
                          "not a number"}
    cv = _num(conversion_pct, "conversion_pct", hi=100) / 100
    if not cv:
        return {"verdict": "impossible", "reason": "0% conversion"}
    return {"qualified_visitors_needed": math.ceil(n / cv),
            "qualified_only": bool(qualified_only),
            "note": "qualified means the named audience with the problem, "
                    "not views; paid-per-view promotion is advertising "
                    "and must be disclosed"}


def break_even(price, fee_pct=0.0, fee_fixed=0.0, platform_monthly=0.0,
               variable_per_customer=0.0):
    p = _num(price, "price")
    margin = p * (1 - _num(fee_pct, "fee_pct", hi=100) / 100) \
        - _num(fee_fixed, "fee_fixed") \
        - _num(variable_per_customer, "variable_per_customer")
    fixed = _num(platform_monthly, "platform_monthly")
    if margin <= 0:
        return {"verdict": "never",
                "reason": "each customer loses money before fixed costs"}
    return {"customers_to_break_even": math.ceil(fixed / margin) if fixed else 0,
            "margin_per_customer": round(margin, 2),
            "note": "before support time, refunds, tax and acquisition"}


def lockin_check(code_export=None, data_export=None,
                 customers_portable=None, subscriptions_portable=None,
                 domain_owned=None, code_reviewable=None,
                 survives_cancellation=None):
    """True/False/None per fact. False or unknown on a core fact fails.

    A business whose code belongs to the platform, that you may not
    export or review, and that stops taking payments when you cancel,
    is rent with a demo attached.
    """
    facts = {"code_export": code_export, "data_export": data_export,
             "customers_portable": customers_portable,
             "subscriptions_portable": subscriptions_portable,
             "domain_owned": domain_owned,
             "code_reviewable": code_reviewable,
             "survives_cancellation": survives_cancellation}
    for k, v in facts.items():
        if v is not None and not isinstance(v, bool):
            raise ValueError(f"{k} must be True, False or None (unknown)")
    failed = [k for k, v in facts.items() if v is False]
    unknown = [k for k, v in facts.items() if v is None]
    return {"ok": not failed and not unknown, "failed": failed,
            "unknown_UNVERIFIED": unknown,
            "reason": "own the code, data, customers and domain, or do "
                      "not build the business there" if failed or unknown
            else "portability facts all verified true"}


def demo_claim_check(paid_promotion=None, costs_shown=False,
                     customers_shown=False, timeline_days=None):
    """Read a money video the way its terms page reads."""
    flags = []
    if paid_promotion:
        flags.append("creator is paid per view/affiliate: advertising, "
                     "not a customer result")
    elif paid_promotion is None:
        flags.append("paid-promotion status UNVERIFIED")
    if not costs_shown:
        flags.append("platform subscription, fees and credits not shown")
    if not customers_shown:
        flags.append("no real customers shown; customers are the hard part")
    if timeline_days is not None and _num(timeline_days, "timeline_days") <= 7:
        flags.append("days-not-months timeline: identity checks, payout "
                     "holds and finding customers do not fit")
    return {"flags": flags, "trust_as_evidence": not flags}
