"""Local project listing drafts: discoverable, honest, never for sale here.

Pattern studied (public marketplaces for side projects): a listing works
when a stranger can find it, see what it does in one line, tell what
works from what does not, see what would transfer, and trust the
numbers because each number carries its source. This module builds
that draft locally. It never posts, prices, or sells anything: paid
fields and public visibility are rejected, matching the private
catalogue rules in MARKETPLACE.md. Posting anywhere stays a human
decision made outside this app.
"""
import html
import re

INTENTS = ("showcase", "co_founder", "handover_note")
# A draft is a description, not a deal: money/visibility fields are refused.
_FORBIDDEN = {"price", "currency", "asking_price", "public", "visibility",
              "for_sale", "commission", "escrow"}
_SECRETISH = re.compile(r"(sk-[A-Za-z0-9]|ghp_|github_pat_|AKIA|-----BEGIN|"
                        r"password\s*[:=]|api[_-]?key\s*[:=])", re.I)


def _text(value, field, limit):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} is required")
    value = value.strip()
    if len(value) > limit:
        raise ValueError(f"{field} must be at most {limit} characters")
    if _SECRETISH.search(value):
        raise ValueError(f"{field} looks like it contains a secret; remove it")
    return value


def _lines(value, field):
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"{field} must be a list of strings")
    return [_text(v, field, 200) for v in value if v.strip()][:20]


def _metric(m):
    if not isinstance(m, dict):
        raise ValueError("each metric must be an object")
    label = _text(m.get("label"), "metric label", 60)
    value = _text(str(m.get("value", "")), "metric value", 40)
    source = m.get("source", "self_reported")
    if source not in ("self_reported", "provider_verified"):
        raise ValueError("metric source must be self_reported or provider_verified")
    as_of = _text(m.get("as_of"), "metric as_of date", 20)
    # Verified means a payment/analytics provider produced the number;
    # the provider must be named so the claim can be checked, not trusted.
    provider = _text(m.get("provider"), "metric provider", 60) \
        if source == "provider_verified" else ""
    return {"label": label, "value": value, "source": source,
            "provider": provider, "as_of": as_of}


def build_draft(spec):
    """Validate a listing spec and return draft + readiness checklist."""
    if not isinstance(spec, dict):
        raise ValueError("spec must be an object")
    bad = _FORBIDDEN & set(spec)
    if bad:
        raise ValueError(
            f"drafts carry no {sorted(bad)[0]}: pricing, sale and public "
            "posting are human decisions outside this app")
    intent = spec.get("intent", "showcase")
    if intent not in INTENTS:
        raise ValueError(f"intent must be one of {INTENTS}")
    draft = {
        "intent": intent,
        "name": _text(spec.get("name"), "name", 50),
        "pitch": _text(spec.get("pitch"), "pitch", 80),
        "description": _text(spec.get("description"), "description", 2000),
        "works": _lines(spec.get("works"), "works"),
        "does_not_work": _lines(spec.get("does_not_work"), "does_not_work"),
        "transfers": _lines(spec.get("transfers"), "transfers"),
        "stack": _lines(spec.get("stack"), "stack"),
        "metrics": [_metric(m) for m in (spec.get("metrics") or [])][:10],
        "demo_url": _text(spec["demo_url"], "demo_url", 300)
                    if spec.get("demo_url") else "",
    }
    if draft["demo_url"] and not draft["demo_url"].startswith(("https://", "http://")):
        raise ValueError("demo_url must start with http:// or https://")
    checks = {
        "one_line_pitch": bool(draft["pitch"]),
        "says_what_works": bool(draft["works"]),
        "says_what_does_not": bool(draft["does_not_work"]),
        "says_what_transfers": bool(draft["transfers"]),
        "names_the_stack": bool(draft["stack"]),
        "numbers_carry_source_and_date": all(
            m["as_of"] for m in draft["metrics"]),
        "has_a_demo_link": bool(draft["demo_url"]),
    }
    draft["readiness"] = {
        "checks": checks,
        "ready": all(checks.values()),
        "missing": [k for k, v in checks.items() if not v],
    }
    draft["markdown"] = _markdown(draft)
    return draft


def _markdown(d):
    out = [f"# {d['name']} ({d['intent'].replace('_', ' ')})", "",
           d["pitch"], "", d["description"], ""]
    for title, key in (("What works", "works"),
                       ("What does not work yet", "does_not_work"),
                       ("What transfers", "transfers"),
                       ("Stack", "stack")):
        if d[key]:
            out += [f"## {title}"] + [f"- {v}" for v in d[key]] + [""]
    if d["metrics"]:
        out.append("## Numbers")
        for m in d["metrics"]:
            src = (f"verified via {m['provider']}"
                   if m["source"] == "provider_verified" else "self-reported")
            out.append(f"- {m['label']}: {m['value']} ({src}, as of {m['as_of']})")
        out.append("")
    if d["demo_url"]:
        out += [f"Demo: {d['demo_url']}", ""]
    out.append("Draft only — not posted, priced, or offered for sale.")
    return "\n".join(out)


def render_preview_html(draft):
    """Standalone preview page for the draft (escaped, no scripts)."""
    e = html.escape
    sections = ""
    for title, key in (("What works", "works"),
                       ("What does not work yet", "does_not_work"),
                       ("What transfers", "transfers"), ("Stack", "stack")):
        if draft[key]:
            items = "".join(f"<li>{e(v)}</li>" for v in draft[key])
            sections += f"<h2>{title}</h2><ul>{items}</ul>"
    metrics = ""
    for m in draft["metrics"]:
        badge = (f"verified via {e(m['provider'])}"
                 if m["source"] == "provider_verified" else "self-reported")
        metrics += (f"<li>{e(m['label'])}: <strong>{e(m['value'])}</strong> "
                    f"<span class='badge'>{badge} · {e(m['as_of'])}</span></li>")
    if metrics:
        sections += f"<h2>Numbers</h2><ul>{metrics}</ul>"
    missing = draft["readiness"]["missing"]
    state = ("Ready to share" if not missing
             else "Still missing: " + ", ".join(missing))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(draft['name'])} — listing draft</title><style>
body{{font-family:system-ui,sans-serif;margin:0;background:#0d2018;color:#f2ead8}}
main{{max-width:720px;margin:0 auto;padding:32px 20px 56px}}
h1{{margin-bottom:4px}} .pitch{{font-size:1.15rem;color:#d8c690}}
.badge{{background:#1d3a2a;border:1px solid #c9a227;border-radius:999px;
padding:1px 8px;font-size:.8rem}} .state{{margin-top:28px;color:#c9a227}}
footer{{opacity:.75;font-size:.9rem;margin-top:8px}}</style></head><body><main>
<h1>{e(draft['name'])}</h1><p class="pitch">{e(draft['pitch'])}</p>
<p>{e(draft['description'])}</p>{sections}
<p class="state">{e(state)}</p>
<footer>Draft only — not posted, priced, or offered for sale.</footer>
</main></body></html>"""
