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
"""
import re

SPACING = (0, 4, 8, 12, 16, 24, 32, 48, 64, 96)
TYPE_SCALE = (12, 14, 16, 18, 20, 24, 32, 40, 56)
STATES = ("empty", "loading", "error", "success")
BRIEF_FIELDS = ("problem", "user", "goal", "why", "result")
_GENERIC = re.compile(r"^(frame|group|rect\w*|layer|div|box|item|copy)\s*\d*$", re.I)


def _lum(hex_color):
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        raise ValueError(f"bad colour {hex_color!r}")
    out = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]


def contrast(fg, bg):
    """WCAG 2.x contrast ratio, 1..21."""
    a, b = sorted((_lum(fg), _lum(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def check_brief(brief):
    """Validate a UI brief dict. Returns list of problems ([] = pass).

    Keys: problem/user/goal/why/result (str), alternatives (list),
    primary_actions (int), fonts (list), spacing/type_sizes (lists of
    px), layout ('flex'|'grid'|'flow'), absolute_justified (bool),
    components (names), states (designed states), colours (list of
    (fg,bg,large_bool)), min_target_px, long_text_tested,
    reduced_motion, motion_ms, stagger_ms, screenshots (list incl.
    'desktop'/'mobile'), unknown (list of honest unknowns + test plan).
    """
    p = []
    for f in BRIEF_FIELDS:
        if not str(brief.get(f) or "").strip():
            p.append(f"brief missing {f}: lead with the problem, not pixels")
    if len(brief.get("alternatives") or []) < 2:
        p.append("fewer than 2 alternatives: first idea is rarely the best")
    if brief.get("primary_actions", 1) != 1:
        p.append("exactly one primary action per screen; the rest support it")
    fonts = brief.get("fonts") or []
    if len(set(fonts)) > 2:
        p.append(f"{len(set(fonts))} font families; two is the ceiling")
    for v in brief.get("spacing") or []:
        if v not in SPACING:
            p.append(f"spacing {v}px off scale {SPACING}")
    for v in brief.get("type_sizes") or []:
        if v not in TYPE_SCALE:
            p.append(f"type {v}px off scale {TYPE_SCALE}")
    if brief.get("layout", "flow") not in ("flex", "grid", "flow"):
        p.append("layout must flow (flex/grid); hand-placement breaks on resize/long text")
    if brief.get("absolute_count", 0) and not brief.get("absolute_justified"):
        p.append("absolute positioning needs a stated reason (overlay/badge), not layout")
    for name in brief.get("components") or []:
        if _GENERIC.match(str(name).strip()):
            p.append(f"component {name!r} unnamed: name layers/components semantically")
    missing = [s for s in STATES if s not in (brief.get("states") or [])]
    if missing:
        p.append(f"undesigned states {missing}: empty guides, error explains in one sentence + next step")
    for fg, bg, large in brief.get("colours") or []:
        need = 3.0 if large else 4.5
        if contrast(fg, bg) < need:
            p.append(f"contrast {fg} on {bg} = {contrast(fg, bg):.2f} < {need} (WCAG AA)")
    if brief.get("min_target_px", 44) < 44:
        p.append("touch targets under 44px")
    if not brief.get("long_text_tested"):
        p.append("not tested with long/other-language strings (clean mockups lie)")
    if brief.get("motion_ms", 0) > 600:
        p.append("motion over 600ms: delight must not delay the task")
    if brief.get("stagger_ms", 0) > 300:
        p.append("stagger over 300ms per element reads as lag")
    if brief.get("motion_ms", 0) and not brief.get("reduced_motion"):
        p.append("motion without prefers-reduced-motion path")
    shots = brief.get("screenshots") or []
    for need in ("desktop", "mobile"):
        if need not in shots:
            p.append(f"no {need} screenshot proof: unseen work cannot be Done")
    for u in brief.get("unknown") or []:
        if not isinstance(u, dict) or not u.get("test"):
            p.append("'I don't know' is fine, but each unknown needs a test plan")
    return p


def scan_css(css):
    """Cheap audit of real CSS: font families, absolutes, off-scale
    spacing, reduced-motion and focus presence. Findings, not verdicts
    on taste."""
    fonts = set()
    for decl in re.findall(r"font-family\s*:\s*([^;}]+)", css):
        first = decl.split(",")[0].strip().strip("'\"")
        if first and not first.startswith("var("):
            fonts.add(first.lower())
    spacing = []
    for decl in re.findall(r"(?:margin|padding|gap)[\w-]*\s*:\s*([^;}]+)", css):
        spacing += [int(v) for v in re.findall(r"(\d+)px", decl)]
    return {
        "font_families": sorted(fonts),
        "fonts_over_ceiling": len(fonts) > 2,
        "absolute_count": len(re.findall(r"position\s*:\s*absolute", css)),
        "flow_layouts": len(re.findall(r"display\s*:\s*(?:flex|grid|inline-flex)", css)),
        "off_scale_spacing": sorted({v for v in spacing if v not in SPACING}),
        "reduced_motion": "prefers-reduced-motion" in css,
        "focus_visible": ":focus" in css,
    }


def ship_check(brief, css=""):
    """Ship, don't polish forever -- but only past the gate. Returns
    dict; visual verdict stays UNVERIFIED until the user sees it on a
    real device, however green the structure is."""
    problems = check_brief(brief)
    audit = scan_css(css) if css else None
    if audit and audit["fonts_over_ceiling"]:
        problems.append(f"CSS uses {audit['font_families']}: over the 2-font ceiling")
    return {"pass": not problems, "problems": problems, "css": audit,
            "visual": "UNVERIFIED until user real-device judgement",
            "next": "ship to feedback" if not problems else "fix gate problems first"}
