"""Original shared cores harvested from five-repo study (Dec 15, 2026).

Ideas only, no copied code: local follow-list feeds (Invidious lesson,
ad bypass rejected), study passport claim ledger (academic-research-skills
lesson, CC BY-NC material not copied), lesson scene contract (OpenMAIC
lesson). Deterministic, local, no network in this module.
"""
import re
import xml.etree.ElementTree as ET

# --- Follow list: safe feed parsing -------------------------------------
# Security lessons: reject DTD/entities, cap size, https links only.

MAX_FEED_BYTES = 2_000_000


def parse_feed(xml_text, source_id):
    """Parse RSS/Atom into chronological items. Raises ValueError unsafe."""
    if len(xml_text.encode()) > MAX_FEED_BYTES:
        raise ValueError("feed too large")
    if "<!DOCTYPE" in xml_text or "<!ENTITY" in xml_text:
        raise ValueError("DTD/entities refused")
    root = ET.fromstring(xml_text)
    items = []
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag not in ("item", "entry"):
            continue
        fields = {}
        for child in el:
            ctag = child.tag.rsplit("}", 1)[-1]
            if ctag == "link":
                fields["link"] = child.get("href") or (child.text or "")
            elif ctag in ("title", "id", "guid", "published", "updated", "pubDate"):
                fields[ctag] = (child.text or "").strip()
        link = fields.get("link", "").strip()
        if not link.startswith("https://"):
            continue  # official https only; no proxy/scrape routes
        items.append({
            "source": source_id,
            "id": fields.get("id") or fields.get("guid") or link,
            "title": fields.get("title", ""),
            "link": link,
            "date": fields.get("published") or fields.get("updated")
                    or fields.get("pubDate", ""),
        })
    seen, out = set(), []
    for it in items:
        if it["id"] not in seen:
            seen.add(it["id"])
            out.append(it)
    return sorted(out, key=lambda i: i["date"], reverse=True)


def opml_export(sources):
    """sources: [{title, feed_url}] -> OPML string (user owns the list)."""
    def esc(s):
        return (s.replace("&", "&amp;").replace('"', "&quot;")
                 .replace("<", "&lt;"))
    rows = "\n".join(
        f'    <outline text="{esc(s["title"])}" type="rss" '
        f'xmlUrl="{esc(s["feed_url"])}"/>' for s in sources
        if s["feed_url"].startswith("https://"))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<opml version="1.0">'
            f"\n  <body>\n{rows}\n  </body>\n</opml>\n")


# --- Study passport: claim ledger ---------------------------------------
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")


def validate_claim(claim):
    """Return list of problems; empty = claim may be used.

    Every factual claim needs a source locator; quote vs paraphrase is
    explicit; fabricated-looking DOI rejected; retracted blocked.
    """
    problems = []
    if not claim.get("text", "").strip():
        problems.append("claim text empty")
    src = claim.get("source") or {}
    if not src.get("title"):
        problems.append("source title missing")
    if not src.get("locator"):
        problems.append("source locator missing (page/chapter/paragraph)")
    if claim.get("kind") not in ("quote", "paraphrase", "own-idea"):
        problems.append("kind must be quote/paraphrase/own-idea")
    doi = src.get("doi")
    if doi and not DOI_RE.match(doi.strip()):
        problems.append("DOI malformed")
    if src.get("status") == "retracted":
        problems.append("source retracted")
    if src.get("status") not in (None, "verified", "unverified", "retracted"):
        problems.append("unknown source status")
    return problems


def study_request_mode(text):
    """Academic integrity: graded-work writing -> tutoring, never drafting."""
    t = text.lower()
    graded = ("write my essay", "write my paper", "do my homework",
              "answer my exam", "write the assignment")
    if any(p in t for p in graded):
        return "tutoring-only"
    return "study-help"


# --- Lesson scene contract ----------------------------------------------
SCENE_KINDS = ("explain", "check", "discuss", "do")


def validate_lesson(lesson):
    """Outline -> scenes; generated claims need citations; budget capped."""
    problems = []
    scenes = lesson.get("scenes") or []
    if not scenes:
        problems.append("no scenes")
    for i, s in enumerate(scenes):
        if s.get("kind") not in SCENE_KINDS:
            problems.append(f"scene {i}: bad kind")
        for claim in s.get("claims", []):
            if not claim.get("citation"):
                problems.append(f"scene {i}: claim without citation")
        if "<script" in s.get("html", "").lower():
            problems.append(f"scene {i}: raw script refused")
    cap = lesson.get("budget_cap")
    est = lesson.get("estimated_cost", 0)
    if cap is not None and est > cap:
        problems.append("estimated cost over budget cap")
    return problems
