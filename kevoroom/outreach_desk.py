"""Outreach decisions desk (dry-run only, no sending).

Original pattern slice: signal cohort query, why-picked grounded drafts,
one-at-a-time decisions, deterministic pre-send gate, opt-out suppression,
daily cap + send window, pause kill switch. There is deliberately no
send/mailbox/network code here: approving a draft only marks it ready for
the user to send themselves. Real outreach stays the user's word.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

BANNED = ("guaranteed", "act now", "limited time", "you won't believe",
          "100% free money", "risk-free")
PLACEHOLDER = re.compile(r"\{\{[^}]*\}\}|\[(name|company|first_name)\]", re.I)
LINK = re.compile(r"https?://([^\s/]+)", re.I)


@dataclass
class Prospect:
    name: str
    company: str
    address: str            # fake .test in dry-runs
    signals: dict = field(default_factory=dict)   # signal -> (value, source, confidence)
    verified: bool = False  # address checked deliverable


@dataclass
class Draft:
    prospect: Prospect
    subject: str
    body: str
    why: str                # why this person, citing the read source
    status: str = "waiting"  # waiting | approved | rejected | held
    holds: list = field(default_factory=list)


def cohort(prospects, must=(), disqualify=(), min_confidence=0.6):
    """Live cohort query: must-have signals present at confidence, none disqualifying."""
    out = []
    for p in prospects:
        if any(s in p.signals for s in disqualify):
            continue
        if all(s in p.signals and p.signals[s][2] >= min_confidence for s in must):
            out.append(p)
    return out


def pre_send_gate(draft, own_domains=(), max_words=120):
    """Deterministic gate, no model. Returns list of hold reasons (empty = pass)."""
    holds, text = [], f"{draft.subject}\n{draft.body}"
    if PLACEHOLDER.search(text):
        holds.append("unfilled placeholder")
    if any(b in text.lower() for b in BANNED):
        holds.append("banned phrase")
    if len(draft.body.split()) > max_words:
        holds.append("overlong")
    for host in LINK.findall(text):
        if host.lower() not in {d.lower() for d in own_domains}:
            holds.append(f"foreign link: {host}")
    if not draft.prospect.verified:
        holds.append("address not verified")
    if not draft.why.strip():
        holds.append("no why-picked source")
    if "opt out" not in draft.body.lower() and "unsubscribe" not in draft.body.lower():
        holds.append("no opt-out line")
    return holds


class Desk:
    """One decision at a time; approve-all is intentionally not offered."""

    def __init__(self, daily_cap=20, window=(9, 17), own_domains=()):
        self.queue, self.suppressed = [], set()
        self.daily_cap, self.window, self.own_domains = daily_cap, window, own_domains
        self.approved_today, self.paused = 0, False

    def add(self, draft):
        if draft.prospect.address.lower() in self.suppressed:
            draft.status, draft.holds = "held", ["opted out (suppressed)"]
        else:
            draft.holds = pre_send_gate(draft, self.own_domains)
            draft.status = "held" if draft.holds else "waiting"
        self.queue.append(draft)
        return draft

    def current(self):
        return next((d for d in self.queue if d.status == "waiting"), None)

    def counts(self):
        c = {"waiting": 0, "approved": 0, "rejected": 0, "held": 0}
        for d in self.queue:
            c[d.status] = c.get(d.status, 0) + 1
        return c

    def decide(self, approve, hour=None):
        d = self.current()
        if d is None:
            return None
        if approve:
            if self.paused:
                d.holds = ["paused (kill switch)"]; return d
            if self.approved_today >= self.daily_cap:
                d.holds = ["daily cap reached"]; return d
            if hour is not None and not (self.window[0] <= hour < self.window[1]):
                d.holds = ["outside send window"]; return d
            d.status, d.holds = "approved", []
            self.approved_today += 1
        else:
            d.status = "rejected"
        return d

    def opt_out(self, address):
        """Permanent suppression; queued drafts to them are held at once."""
        self.suppressed.add(address.lower())
        for d in self.queue:
            if d.prospect.address.lower() == address.lower() and d.status == "waiting":
                d.status, d.holds = "held", ["opted out (suppressed)"]

    def pause(self):
        self.paused = True


def dry_run_demo():
    """Fake .test data only; zero sends (there is no send path)."""
    prospects = [
        Prospect("Ana Ruiz", "Ruiz Plumbing", "ana@ruiz.example.test",
                 {"phone_only_booking": (True, "their site, read today", 0.9),
                  "few_reviews": (11, "public listing", 0.8)}, verified=True),
        Prospect("Ben Osei", "Osei Drain", "ben@osei.example.test",
                 {"phone_only_booking": (True, "their site, read today", 0.9)}, verified=False),
        Prospect("Cyd Park", "Park HVAC", "cyd@park.example.test",
                 {"online_booking": (True, "their site", 0.95)}, verified=True),
    ]
    picked = cohort(prospects, must=("phone_only_booking",), disqualify=("online_booking",))
    desk = Desk(own_domains=("example.test",))
    for p in picked:
        desk.add(Draft(p, f"{p.company} bookings",
                       f"Hi {p.name.split()[0]}, I saw booking is phone-only on your site. "
                       "Worth a quick look at online booking? Reply opt out to stop.",
                       why=f"phone-only booking ({p.signals['phone_only_booking'][1]})"))
    return desk
