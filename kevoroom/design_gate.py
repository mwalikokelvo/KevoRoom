"""Design gate: problem first, then tokens, then pixels.

Original implementation of general UI/UX principles (see DESIGN_GATE.md
for the study and allocation; no third-party design, art or text copied).
Machine-checkable parts only -- taste still needs screenshot proof and
the user's real-device judgement, which this module refuses to fake:
a brief can pass structure and still be UNVERIFIED visually.

Principles encoded: ask why/what problem before tools; first idea is
rarely best (>=2 alternatives); one primary action, obvious next step;
<=2 font families; spacing/type from a scale; flow layout (flex/grid,
the code equivalent of auto-layout) instead of hand-placed absolutes;
semantic component names; every state designed (empty/loading/error/
success, focus/disabled); WCAG contrast; thumb-sized targets; text
that survives long strings and other languages; motion that staggers
briefly and yields to prefers-reduced-motion; ship and get feedback
instead of polishing unseen work; "I don't know, let's test" is a
valid, recorded answer.

Omission is not a pass: a brief that simply leaves out fonts, colours,
targets or layout fails, and malformed values come back as problems,
never as a crash or a silent skip. This is a library gate; wiring it
into the room server / PR checks is queued in the registry, so today
it only stops work whose builder or reviewer actually runs it.
"""
import math
import re

SPACING = (0, 4, 8, 12, 16, 24, 32, 48, 64, 96)
TYPE_SCALE = (12, 14, 16, 18, 20, 24, 32, 40, 56)
STATES = ("empty", "loading", "error", "success", "focus", "disabled")
# Screens holding secrets/private content design these too (Dec 17
# privacy batch): masked by default, and what the screen becomes when
# hidden, blurred, shared or idle. Ordinary screens are not taxed.
PRIVACY_STATES = ("masked", "private")
BRIEF_FIELDS = ("problem", "user", "goal", "why", "result")
ROOT_PX = 16  # rem base assumed when auditing CSS; stated, not hidden
_GENERIC = re.compile(r"^(frame|group|rect\w*|layer|div|box|item|copy)\s*\d*$", re.I)
_CSS_KEYWORDS = {"inherit", "initial", "unset", "revert", "none"}


def _on_spacing_scale(v):
    # Hero-scale offsets past the scale stay on a 16px rhythm.
    return v in SPACING or (v > SPACING[-1] and v % 16 == 0)


def _num(v):
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and math.isfinite(v))


def _lum(hex_color):
    if not isinstance(hex_color, str):
        raise ValueError(f"bad colour {hex_color!r}")
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6 or not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        raise ValueError(f"bad colour {hex_color!r}")
    out = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]


def contrast(fg, bg):
    """WCAG 2.x contrast ratio, 1..21. Raises ValueError on non-hex."""
    a, b = sorted((_lum(fg), _lum(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def _list(brief, key, problems, required=True):
    v = brief.get(key)
    if v is None:
        if required:
            problems.append(f"brief missing {key}: omission is not a pass")
        return []
    if not isinstance(v, (list, tuple)):
        problems.append(f"{key} must be a list, not {type(v).__name__}")
        return []
    return list(v)


def _strings(values, key, problems):
    out = []
    for v in values:
        if isinstance(v, str) and v.strip():
            out.append(v.strip())
        else:
            problems.append(f"{key} entries must be non-empty strings: {v!r}")
    return out


def check_brief(brief):
    """Validate a UI brief dict. Returns list of problems ([] = pass).

    Required keys: problem/user/goal/why/result (str), alternatives
    (>=2 distinct), primary_actions (int), fonts (1-2), spacing and
    type_sizes (non-empty px lists), layout ('flex'|'grid'|'flow'),
    components (semantic names), states (all of STATES), colours
    (non-empty list of (fg, bg, large_bool) hex), min_target_px,
    long_text_tested (True), screenshots (incl. 'desktop'/'mobile').
    Optional: absolute_count + absolute_justified (reason string),
    motion_ms/stagger_ms + reduced_motion, unknown (dicts with
    'q' and 'test')."""
    if not isinstance(brief, dict):
        return ["brief must be a dict: lead with the problem, not pixels"]
    p = []
    for f in BRIEF_FIELDS:
        if not isinstance(brief.get(f), str) or not brief[f].strip():
            p.append(f"brief missing {f}: lead with the problem, not pixels")
    alts = _strings(_list(brief, "alternatives", p), "alternatives", p)
    if len({a.lower() for a in alts}) < 2:
        p.append("fewer than 2 distinct alternatives: first idea is rarely the best")
    primary = brief.get("primary_actions")
    if not _num(primary) or primary != 1:
        p.append("exactly one primary action per screen; the rest support it")
    fonts = _strings(_list(brief, "fonts", p), "fonts", p)
    if not fonts:
        p.append("no font families declared; two is the ceiling, zero is a dodge")
    elif len({f.lower() for f in fonts}) > 2:
        p.append(f"{len({f.lower() for f in fonts})} font families; two is the ceiling")
    spacing = _list(brief, "spacing", p)
    if not spacing:
        p.append("no spacing values declared: tokens from a scale, stated")
    for v in spacing:
        if not _num(v) or not _on_spacing_scale(v):
            p.append(f"spacing {v!r}px off scale {SPACING} (16px rhythm past 96)")
    sizes = _list(brief, "type_sizes", p)
    if not sizes:
        p.append("no type sizes declared: hierarchy from a scale, stated")
    for v in sizes:
        if not _num(v) or v not in TYPE_SCALE:
            p.append(f"type {v!r}px off scale {TYPE_SCALE}")
    if brief.get("layout") not in ("flex", "grid", "flow"):
        p.append("layout must flow (flex/grid); hand-placement breaks on resize/long text")
    absolutes = brief.get("absolute_count", 0)
    if not _num(absolutes) or absolutes < 0 or int(absolutes) != absolutes:
        p.append("absolute_count must be a whole number >= 0")
    elif absolutes and not (isinstance(brief.get("absolute_justified"), str)
                            and brief["absolute_justified"].strip()):
        p.append("absolute positioning needs a stated reason (overlay/badge), not layout")
    components = _strings(_list(brief, "components", p), "components", p)
    if not components:
        p.append("no components declared: name what is being designed")
    for name in components:
        if _GENERIC.match(name):
            p.append(f"component {name!r} unnamed: name layers/components semantically")
    states = _strings(_list(brief, "states", p), "states", p)
    missing = [s for s in STATES if s not in states]
    if missing:
        p.append(f"undesigned states {missing}: empty guides, error explains in one sentence + next step")
    colours = _list(brief, "colours", p)
    if not colours:
        p.append("no colour pairs declared: contrast cannot pass unmeasured")
    for entry in colours:
        if not isinstance(entry, (list, tuple)) or len(entry) != 3 \
                or not isinstance(entry[2], bool):
            p.append(f"colours entry {entry!r} must be (fg, bg, large_bool)")
            continue
        fg, bg, large = entry
        try:
            ratio = contrast(fg, bg)
        except ValueError:
            p.append(f"colours {fg!r} on {bg!r}: hex pairs only, so contrast is measurable")
            continue
        need = 3.0 if large else 4.5
        if ratio < need:
            p.append(f"contrast {fg} on {bg} = {ratio:.2f} < {need} (WCAG AA)")
    target = brief.get("min_target_px")
    if not _num(target) or target < 44:
        p.append("touch targets under 44px (or undeclared)")
    if brief.get("long_text_tested") is not True:
        p.append("not tested with long/other-language strings (clean mockups lie)")
    motion = brief.get("motion_ms", 0)
    stagger = brief.get("stagger_ms", 0)
    if not _num(motion) or motion < 0 or not _num(stagger) or stagger < 0:
        p.append("motion_ms/stagger_ms must be numbers >= 0")
        motion = stagger = 0
    if motion > 600:
        p.append("motion over 600ms: delight must not delay the task")
    if stagger > 300:
        p.append("stagger over 300ms per element reads as lag")
    if (motion or stagger) and brief.get("reduced_motion") is not True:
        p.append("motion without prefers-reduced-motion path")
    sensitive = brief.get("sensitive_content")
    if sensitive is not None and not isinstance(sensitive, bool):
        p.append("sensitive_content must be True or False, stated")
    elif sensitive is True:
        missing = [x for x in PRIVACY_STATES if x not in states]
        if missing:
            p.append(f"sensitive screen, undesigned privacy states "
                     f"{missing}: masked by default, private when "
                     f"hidden/blurred/shared/idle")
        if brief.get("screenshot_masking_checked") is not True:
            p.append("sensitive screenshot proof must pass masking "
                     "first (safecore.masking_plan): proof must not "
                     "leak the secret it proves is hidden")
    shots = _strings(_list(brief, "screenshots", p), "screenshots", p)
    for need in ("desktop", "mobile"):
        if need not in shots:
            p.append(f"no {need} screenshot proof: unseen work cannot be Done")
    for u in _list(brief, "unknown", p, required=False):
        if not isinstance(u, dict) \
                or not (isinstance(u.get("q"), str) and u["q"].strip()) \
                or not (isinstance(u.get("test"), str) and u["test"].strip()):
            p.append("'I don't know' is fine, but each unknown needs a question + test plan")
    return p


def _resolve_vars(value, props, depth=0):
    if depth > 3:
        return value
    def sub(m):
        name, fallback = m.group(1), (m.group(2) or "").strip()
        return props.get(name, fallback)
    out = re.sub(r"var\(\s*(--[\w-]+)\s*(?:,([^)]*))?\)", sub, value)
    return _resolve_vars(out, props, depth + 1) if "var(" in out else out


def scan_css(css):
    """Cheap audit of real CSS: font families (var() and font: shorthand
    resolved, comments ignored), absolutes, off-scale spacing in px and
    rem (ROOT_PX base), motion, reduced-motion and focus presence.
    em/calc()/unresolved var() spacing is counted as unaudited, never
    silently passed. Findings, not verdicts on taste."""
    if not isinstance(css, str):
        raise ValueError("css must be text")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    props = {k: v.strip() for k, v in
             re.findall(r"(--[\w-]+)\s*:\s*([^;}]+)", css)}
    fonts = set()

    def add_family(value):
        value = _resolve_vars(value, props).replace("!important", "")
        first = value.split(",")[0].strip().strip("'\"").strip()
        if first and first.lower() not in _CSS_KEYWORDS and "var(" not in first:
            fonts.add(first.lower())

    for decl in re.findall(r"font-family\s*:\s*([^;}]+)", css, re.I):
        add_family(decl)
    for decl in re.findall(r"(?<![\w-])font\s*:\s*([^;}]+)", css, re.I):
        m = re.search(r"(?:\d*\.?\d+(?:px|rem|em|%|pt|vw|vh)|xx?-small|"
                      r"small|medium|large|xx?-large|larger|smaller)"
                      r"(?:\s*/\s*[^\s,]+)?\s+(.+)$", decl.strip(), re.I)
        if m:
            add_family(m.group(1))
    spacing, unaudited = [], 0
    for decl in re.findall(r"(?:margin|padding|gap)[\w-]*\s*:\s*([^;}]+)",
                           css, re.I):
        decl = _resolve_vars(decl, props)
        for n, unit in re.findall(r"(-?\d*\.?\d+)(px|rem)\b", decl, re.I):
            v = abs(float(n) * (ROOT_PX if unit.lower() == "rem" else 1))
            spacing.append(int(v) if v == int(v) else round(v, 2))
        if re.search(r"\d*\.?\d+em\b|calc\(|var\(", decl, re.I):
            unaudited += 1
    return {
        "font_families": sorted(fonts),
        "fonts_over_ceiling": len(fonts) > 2,
        "absolute_count": len(re.findall(r"position\s*:\s*absolute", css, re.I)),
        "flow_layouts": len(re.findall(
            r"display\s*:\s*(?:flex|grid|inline-flex|inline-grid)\b", css, re.I)),
        "off_scale_spacing": sorted({v for v in spacing
                                     if not _on_spacing_scale(v)}),
        "spacing_unaudited": unaudited,
        "has_motion": bool(re.search(
            r"\b(?:transition|animation)(?:-\w+)?\s*:(?!\s*none\b)", css, re.I)),
        "reduced_motion": "prefers-reduced-motion" in css,
        "focus_visible": ":focus" in css,
    }


def ship_check(brief, css=""):
    """Ship, don't polish forever -- but only past the gate. Supplied CSS
    is judged too, not just reported: fonts, off-scale spacing,
    unjustified absolutes, missing focus, and motion without a
    reduced-motion path all block. Returns dict; visual verdict stays
    UNVERIFIED until the user sees it on a real device, however green
    the structure is."""
    problems = check_brief(brief)
    audit = scan_css(css) if css else None
    if audit:
        if audit["fonts_over_ceiling"]:
            problems.append(f"CSS uses {audit['font_families']}: over the 2-font ceiling")
        if audit["off_scale_spacing"]:
            problems.append(f"CSS spacing off scale (px, rem at {ROOT_PX}): "
                            f"{audit['off_scale_spacing']}")
        justified = isinstance(brief, dict) and isinstance(
            brief.get("absolute_justified"), str) \
            and brief["absolute_justified"].strip()
        if audit["absolute_count"] and not justified:
            problems.append(f"CSS has {audit['absolute_count']} absolute(s) "
                            "without a stated reason in the brief")
        if not audit["focus_visible"]:
            problems.append("CSS has no :focus style: keyboard users are lost")
        if audit["has_motion"] and not audit["reduced_motion"]:
            problems.append("CSS animates without a prefers-reduced-motion path")
    return {"pass": not problems, "problems": problems, "css": audit,
            "visual": "UNVERIFIED until user real-device judgement",
            "next": "ship to feedback" if not problems else "fix gate problems first"}


# --- Motion proof (Dec 17 motion study; see MOTION_UI.md) --------------
# Budgets mirror kevoroom.motion_ui.TOKENS; a test fails if they drift.
# This module stays importable without motion_ui (which imports
# contrast from here), so the numbers are stated, then pinned by test.
MOTION_BUDGETS = {"stagger_total_ms": 600, "readable_within_ms": 400,
                  "min_hit_px": 44, "routine_ms": 500, "check_hold_ms": 300}
_MOTION_OK = {"transform", "opacity"}


def check_motion_proof(proof):
    """Validate motion proof for a surface. [] = pass; omission fails.

    Required: motions (non-empty list of dicts with name, question it
    answers, entry + exit treatments, duration_ms, properties,
    reduced treatment, blocks_input False, interruptible True),
    reduced_motion_proof, ab_same_fixture, action_runs >= 2,
    cancel_path_shown, cursor_shown, muted_legible, one_hero_at_a_time
    (all True), hit_area_during_px, stagger_total_ms,
    time_to_readable_outcome_ms, state_colours ((fg, bg) hex pairs,
    AA), post_state ({"expected": {...}, "observed": {...}} -- counts
    and state after the animation, because polish can hide wrong
    data). Optional: check_hold_ms, height_animation_perf_proof.
    """
    if not isinstance(proof, dict):
        return ["motion proof must be a dict: film it, then check the state"]
    p = []
    motions = _list(proof, "motions", p)
    if not motions:
        p.append("no motions declared: omission is not a pass")
    for m in motions:
        if not isinstance(m, dict):
            p.append(f"motion {m!r} must be a dict")
            continue
        name = m.get("name") if isinstance(m.get("name"), str) and m["name"].strip() else "?"
        if name == "?":
            p.append("a motion with no name: name it in the vocabulary first")
        if not (isinstance(m.get("question"), str) and m["question"].strip()):
            p.append(f"{name}: answers no question (where did it go / same "
                     "thing / did that register) -- cut it")
        if not (isinstance(m.get("entry"), str) and m["entry"].strip()):
            p.append(f"{name}: no entry treatment declared")
        if not (isinstance(m.get("exit"), str) and m["exit"].strip()):
            p.append(f"{name}: entry without an exit; vanishing reads as a glitch")
        if not (isinstance(m.get("reduced"), str) and m["reduced"].strip()):
            p.append(f"{name}: no reduced-motion replacement (crossfade or "
                     "instant, same information)")
        dur = m.get("duration_ms")
        if not _num(dur) or dur < 0:
            p.append(f"{name}: duration_ms must be a number >= 0; numbers end arguments")
        elif dur > MOTION_BUDGETS["routine_ms"]:
            p.append(f"{name}: {dur:g}ms over the 500ms routine budget")
        props = m.get("properties")
        if not isinstance(props, (list, tuple)) or not props:
            p.append(f"{name}: properties undeclared (transform + opacity only)")
        else:
            bad = sorted({str(x) for x in props} - _MOTION_OK)
            if bad and not (bad == ["height"]
                            and proof.get("height_animation_perf_proof") is True):
                p.append(f"{name}: animates {bad}; transform + opacity only "
                         "(height needs its own perf proof, blur never)")
        if m.get("blocks_input") is not False:
            p.append(f"{name}: motion must never block input, navigation or a save")
        if m.get("interruptible") is not True:
            p.append(f"{name}: not interruptible; any frame can be reversed, "
                     "re-grabbed or navigated away from")
    for key, why in (
            ("reduced_motion_proof", "setting actually on in proof, not just a media query"),
            ("ab_same_fixture", "same fixture, one variable, or the comparison lies"),
            ("cancel_path_shown", "exits matter most on the path used to back out"),
            ("cursor_shown", "show the real click that causes it, at real speed"),
            ("muted_legible", "understandable muted and in screenshots"),
            ("one_hero_at_a_time", "one hero motion per screen; chrome stays still")):
        if proof.get(key) is not True:
            p.append(f"{key} not proven: {why}")
    runs = proof.get("action_runs")
    if not _num(runs) or runs < 2:
        p.append("action shown fewer than twice: once can be luck")
    hit = proof.get("hit_area_during_px")
    if not _num(hit) or hit < MOTION_BUDGETS["min_hit_px"]:
        p.append("hit area during animation under 44px (or unmeasured); a "
                 "morph may not shrink the only control")
    total = proof.get("stagger_total_ms")
    if not _num(total) or total < 0:
        p.append("stagger_total_ms undeclared: cap the total, not the step")
    elif total > MOTION_BUDGETS["stagger_total_ms"]:
        p.append(f"stagger total {total:g}ms over 600ms; the last item is "
                 "punished for being last")
    readable = proof.get("time_to_readable_outcome_ms")
    if not _num(readable) or readable < 0:
        p.append("time-to-readable-outcome unmeasured: smoothness is not the metric")
    elif readable > MOTION_BUDGETS["readable_within_ms"]:
        p.append(f"outcome words {readable:g}ms after the result; motion that "
                 "adds latency is a regression")
    hold = proof.get("check_hold_ms", 0)
    if not _num(hold) or hold < 0 or hold > MOTION_BUDGETS["check_hold_ms"]:
        p.append("check-hold over 300ms is theatre stacked on finished work")
    colours = _list(proof, "state_colours", p)
    if not colours:
        p.append("no state colour pairs: success/error AA cannot pass unmeasured")
    for entry in colours:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            p.append(f"state_colours entry {entry!r} must be (fg, bg)")
            continue
        try:
            ratio = contrast(entry[0], entry[1])
        except ValueError:
            p.append(f"state colours {entry!r}: hex pairs only")
            continue
        if ratio < 4.5:
            p.append(f"state contrast {entry[0]} on {entry[1]} = {ratio:.2f} < 4.5 AA")
    post = proof.get("post_state")
    if not isinstance(post, dict) or not isinstance(post.get("expected"), dict) \
            or not post["expected"] or not isinstance(post.get("observed"), dict):
        p.append("no post-animation state assertion: polish can hide wrong "
                 "data (a count that never changed)")
    elif post["observed"] != post["expected"]:
        p.append(f"state after animation {post['observed']} != expected "
                 f"{post['expected']}: the animation was polished, the data was not")
    return p
