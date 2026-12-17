"""Vocabulary that can be checked (Dec 17 ten-video batch).

The lesson under the UI-vocabulary and sidebar videos: a named part
with a number and a constraint can be built and verified; "make it
cleaner" cannot. Original terms and wording; design_gate.py already
owns briefs/contrast/tokens, so this adds the say-this-not-that board,
measured layout checks (including a real 0px sidebar claim), a vague
adjective detector, and honest karaoke timing. No copied board, text
or design. Measurements are caller-supplied; nothing is eyeballed here.
"""
import math
import re

# term -> (area, say this, not that, measurable constraint)
TERMS = {
    "sidebar": ("ui", "sidebar, 240px, labels beside icons",
                "the side bit", "width_px and label_icon_gap_px"),
    "hit area": ("ui", "hit area at least 44x44px", "bigger buttons",
                 "min_target_px >= 44"),
    "primary action": ("ui", "one primary action per screen",
                       "make it pop", "primary_count == 1"),
    "empty state": ("ui", "empty state with one starter action",
                    "blank page fix", "starter present"),
    "skeleton": ("ui", "skeleton tile matching final size",
                 "loading spinner somewhere", "size matches loaded tile"),
    "layout shift": ("ui", "reserve space, shift under 0.1",
                     "stop it jumping", "cls < 0.1"),
    "tabular numbers": ("typography", "tabular figures for counters",
                        "numbers wiggle", "font-variant-numeric tabular"),
    "line height": ("typography", "body line height 1.5",
                    "more breathing room", "1.4 <= lh <= 1.7"),
    "measure": ("typography", "45-75 characters per line",
                "text too wide", "45 <= chars <= 75"),
    "hierarchy": ("typography", "one size step between levels",
                  "make headings stand out", "levels on type scale"),
    "easing": ("motion", "ease-out 200ms for entry", "smoother",
               "duration_ms and curve named"),
    "reduced motion": ("motion", "same outcome, no movement",
                       "calm mode maybe", "outcome identical"),
    "stagger": ("motion", "stagger 30ms, capped at 8 items",
                "cascade nicely", "step_ms and cap named"),
    "undo window": ("motion", "undo visible 8 seconds",
                    "a way back", "seconds named, draining shown"),
    "periphrasis": ("spanish", "verb frame: ir a + infinitive",
                    "future-ish phrase", "frame pattern named"),
    "graded level": ("spanish", "A2: known words 95 percent",
                     "easy Spanish", "level and coverage named"),
    "gloss": ("spanish", "tap word, one-line gloss in context",
              "dictionary help", "one line, in context"),
    "shadowing": ("spanish", "listen, repeat same sentence, compare",
                  "speaking practice", "same sentence, compare step"),
}
VAGUE = ("clean", "cleaner", "modern", "nice", "nicer", "sleek", "pop",
         "premium", "beautiful", "better", "polished", "fresh", "bold",
         "minimal", "stunning", "professional", "smooth", "smoother")
HIT_MIN = 44


def _num(v, name, lo=0):
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or not math.isfinite(v) or v < lo:
        raise ValueError(f"{name} must be a finite number >= {lo}")
    return v


def term(name):
    key = str(name).strip().lower()
    if key not in TERMS:
        raise ValueError(f"unknown term {name!r}; known: {sorted(TERMS)}")
    area, say, not_that, constraint = TERMS[key]
    return {"term": key, "area": area, "say_this": say,
            "not_that": not_that, "constraint": constraint}


def board(area=None):
    return [term(k) for k in sorted(TERMS)
            if area is None or TERMS[k][0] == area]


def spec_line(name, number, unit, constraint):
    """Name + number + constraint, or it is not a spec yet."""
    for v, n in ((name, "name"), (unit, "unit"), (constraint, "constraint")):
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f"{n} required")
    return {"name": name.strip(), "number": _num(number, "number"),
            "unit": unit.strip(), "constraint": constraint.strip(),
            "checkable": True}


def vague_check(request):
    """Vague adjectives are a question, not a task: return the words
    found and numbered parts to choose from, never a silent guess."""
    if not isinstance(request, str) or not request.strip():
        raise ValueError("request required")
    found = [w for w in VAGUE if re.search(rf"\b{w}\b", request, re.I)]
    has_number = bool(re.search(r"\d", request))
    named = [k for k in TERMS if k in request.lower()]
    if not found or (has_number and named):
        return {"checkable": True, "vague": found, "parts": []}
    parts = [{"n": i + 1, **term(k)} for i, k in enumerate(
        named or ("sidebar", "hit area", "layout shift", "hierarchy"))]
    return {"checkable": False, "vague": found, "parts": parts,
            "ask": "Which numbered part, and what number should it hit?"}


def measured_layout(targets=(), cls=None, tabular_counters=None,
                    sidebar=None):
    """Measured-or-UNVERIFIED layout checks. Omission is reported as
    UNVERIFIED, never counted as a pass (design_gate lesson). A 0px
    label-icon gap claim passes only when the measurement is 0 --
    a demo saying 0px is a claim, not evidence."""
    checks = {}
    if targets:
        bad = []
        for t in targets:
            if not isinstance(t, dict) or "name" not in t:
                raise ValueError("each target needs a name")
            w, h = _num(t.get("w"), "w"), _num(t.get("h"), "h")
            if w < HIT_MIN or h < HIT_MIN:
                bad.append(f"{t['name']} {w}x{h}")
        checks["hit_area_44"] = {"ok": not bad, "bad": bad}
    else:
        checks["hit_area_44"] = {"ok": None, "state": "UNVERIFIED"}
    checks["layout_shift"] = {"ok": _num(cls, "cls") < 0.1, "cls": cls} \
        if cls is not None else {"ok": None, "state": "UNVERIFIED"}
    checks["tabular"] = {"ok": tabular_counters is True} \
        if tabular_counters is not None else \
        {"ok": None, "state": "UNVERIFIED"}
    if sidebar is not None:
        if not isinstance(sidebar, dict):
            raise ValueError("sidebar must be a measurement dict")
        gap = _num(sidebar.get("label_icon_gap_px"), "label_icon_gap_px")
        claimed = sidebar.get("claimed_gap_px")
        checks["sidebar"] = {
            "gap_px": gap, "claimed_px": claimed,
            "ok": claimed is None or gap == _num(claimed, "claimed"),
            "note": "claim equals measurement" if claimed == gap else
            "claim not borne out by measurement"}
    else:
        checks["sidebar"] = {"ok": None, "state": "UNVERIFIED"}
    return {"checks": checks,
            "passed": all(c["ok"] is True for c in checks.values()),
            "unverified": [k for k, c in checks.items() if c["ok"] is None]}


def karaoke(sentences, word_timings=None):
    """Honest read-along highlight: word level only when real word
    timings exist for every word, sentence level otherwise. Timings
    are never interpolated and dressed up as measured."""
    if not isinstance(sentences, list) or not sentences or not all(
            isinstance(s, str) and s.strip() for s in sentences):
        raise ValueError("sentences must be non-empty strings")
    words = [s.split() for s in sentences]
    if word_timings is None:
        return {"level": "sentence", "sentences": sentences,
                "label": "sentence highlight (no word timings)",
                "faked": False}
    if not isinstance(word_timings, list) \
            or len(word_timings) != len(sentences):
        raise ValueError("word_timings must match sentences")
    out = []
    for i, (ws, ts) in enumerate(zip(words, word_timings)):
        if not isinstance(ts, list) or len(ts) != len(ws):
            return {"level": "sentence", "sentences": sentences,
                    "label": f"sentence highlight (sentence {i} timings "
                             "incomplete)", "faked": False}
        spans = []
        last = -1
        for w, t in zip(ws, ts):
            if not isinstance(t, (list, tuple)) or len(t) != 2:
                raise ValueError("each timing is [start, end]")
            a, b = _num(t[0], "start"), _num(t[1], "end")
            if b <= a or a < last:
                raise ValueError("timings must increase and have length")
            last = a
            spans.append({"word": w, "start": a, "end": b})
        out.append(spans)
    return {"level": "word", "sentences": out,
            "label": "word highlight (measured timings)", "faked": False}
