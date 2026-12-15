"""Clean-link: strip tracking parameters, keep functional ones.

Safer route for tracker/ad tech: links opened or shared from the room
carry no utm/fbclid/gclid-style identifiers. This never rewrites a link
to defeat a paywall, ad, or access control; signed/functional parameters
are kept unless they are known trackers.
"""
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TRACKERS = {
    "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "igshid",
    "si", "feature", "ref_src", "ref_url", "_hsenc", "_hsmi", "vero_id",
    "wickedid", "yclid", "twclid", "li_fat_id", "s_cid",
}
_PREFIXES = ("utm_", "pk_", "mtm_", "hsa_")


def clean_link(url):
    """Return url without tracking params. Raises ValueError if not http(s)."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("url required")
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("only http(s) links can be cleaned")
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if k.lower() not in _TRACKERS and not k.lower().startswith(_PREFIXES)]
    return urlunsplit((parts.scheme, parts.netloc, parts.path,
                       urlencode(kept), parts.fragment))
