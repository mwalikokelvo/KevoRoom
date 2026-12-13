"""Email normalization against dot/+tag alias abuse (Kelvin video Dec 13).

One Gmail inbox can mint unlimited addresses (dots ignored, +tag ignored),
so duplicate checks must run on the normalized form BEFORE the DB lookup,
never on the raw string. Gmail/googlemail: strip dots + tag, canonicalize
domain. Other providers: lowercase + strip +tag only (dots may matter).
Phone OTP (one number, one account) is queued only if money/bonus ever
appears — no paid SMS, no spending.
"""
import re

GMAIL_DOMAINS = {"gmail.com", "googlemail.com"}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(email):
    if not isinstance(email, str):
        raise ValueError("email required")
    e = email.strip().lower()
    if len(e) > 254 or not _EMAIL.match(e):
        raise ValueError("invalid email")
    local, domain = e.rsplit("@", 1)
    local = local.split("+", 1)[0]
    if domain in GMAIL_DOMAINS:
        local = local.replace(".", "")
        domain = "gmail.com"
    if not local:
        raise ValueError("invalid email")
    return f"{local}@{domain}"
