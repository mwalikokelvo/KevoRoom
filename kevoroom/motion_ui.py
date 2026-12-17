"""Motion UI shared core: carry, settle, make room -- honestly.

Original contracts from the Dec 17, 2026 nine-video motion study
(see MOTION_UI.md; principles only, no design, layout, copy or assets
copied, and the demos' measured failures are refused here in code:
a 3.38:1 success green, a 34px sole control, a 700ms stagger, a
morph that delivered the readable outcome ~1.1s late, and a header
count that stayed wrong after two removals).

Extends, never replaces, the #88 vocabulary in :mod:`honest_choice`
(unverified checkmark refused) and the #89 design gate. Pure and
local: callers pass the clock (``now_ms``), so every state machine is
testable without sleeping. The browser slice in ``static/motion.js``
+ ``static/motion.css`` mirrors these tokens and rules; tests fail
if the two drift. Device feel is UNVERIFIED until real hardware.

One rule above the rest: motion is a layer over finished state. Data
commits instantly, nothing blocks input, and no animation is ever
the only carrier of information.
"""
from __future__ import annotations

import math

from .design_gate import contrast

# --- Tokens -------------------------------------------------------------
# Routine motion stays <=500ms; the ladder is the study's, tightened
# where the demos wasted time (check-hold, stagger total).
TOKENS = {
    "press_ms": 80, "exit_ms": 150, "fade_ms": 160, "crossfade_ms": 180,
    "enter_ms": 220, "reflow_ms": 240, "check_hold_ms": 300,
    "morph_shrink_ms": 280, "morph_expand_ms": 320, "roll_ms": 350,
    "roll_min_ms": 250, "roll_max_ms": 500, "beat_ms": 400,
    "hero_ms": 400, "hero_back_ms": 300, "stagger_ms": 40,
    "stagger_max_items": 8, "stagger_total_ms": 600,
    "morph_after_ms": 600, "cancel_after_ms": 3000,
    "readable_within_ms": 400, "rise_px": 6, "min_hit_px": 44,
    "press_scale": 0.97, "exit_scale": 0.97,
    "spring_stiffness": 400, "spring_zeta": 0.7,
    "spring_zeta_serious": 1.0, "spring_zeta_small": 0.85,
}
PROPERTIES = ("transform", "opacity")  # never width/height/blur/shadow
VERBS = {"carry": "the thing tapped becomes the thing opened",
         "settle": "gesture-driven things come to rest with physics",
         "make_room": "siblings slide so the eye keeps its place"}
TERMS = ("morph", "rolling_number", "stagger", "spring", "shared_element",
         "layout", "exit", "reduced_motion", "crossfade", "beat")
# Success/error tokens must carry their text at WCAG AA (checked in
# state_tokens); the studied demo green measured 3.38:1 and fails.
STATE_COLOURS = {"success": ("#ffffff", "#166534"),
                 "error": ("#ffffff", "#991b1b"),
                 "timeout": ("#ffffff", "#854d0e")}

REJECTED = {
    "timer_checkmark": "success on a timer, not verification (#88 rule)",
    "fake_sequencing": "choreography delaying data the user already owns",
    "artificial_latency": "spinner/check-hold theatre after the work is done",
    "shrinking_sole_control": "sole control under 44px, label lost mid-op",
    "colour_only_state": "colour flip as the only signal, or under AA",
    "silent_clip_oldest": "oldest row clipped with no see-all affordance",
    "blur_to_sharp": "filter blur on lists; GPU cost, text unreadable longer",
    "unbounded_stagger": "long or virtualised lists cascading without a cap",
    "blank_before_data": "empty frame with no skeleton or cached content",
    "restagger_on_refresh": "cascade on back, filter, sort or refresh",
    "swipe_only_action": "undiscoverable, keyboard/switch hostile",
    "destructive_colour_for_archive": "colour must match consequence",
    "optimistic_toggle": "failed write left looking saved",
    "overshoot_serious": "bounce on wake, alarm or release controls",
    "undecoded_hero": "full-screen flight of an undecoded large bitmap",
    "blocking_navigation": "input or navigation waiting on an animation",
    "shared_element_everywhere": "chat rows and queue items gain nothing",
    "text_over_photo_no_scrim": "contrast left to the user's image",
    "view_transitions_dependency": "progressive enhancement, never a dependency",
    "destructive_by_default": "completion with no undo and no completed list",
    "remote_change_under_eye": "rows sliding under a reading eye or finger",
    "layout_property_animation": "width/height animation on long lists",
    "beat_on_bulk": "400ms beat per item in a bulk clear is treacle",
    "tilt_3d_transitions": "vestibular-hostile and expensive on integrated GPU",
    "casino_numbers": "money theatre, streak-shaming, engagement bait",
    "in_app_toggle_over_os": "an override that can disagree with the OS setting",
    "exit_on_error_or_shutdown": "errors appear and leave instantly, plainly",
    "bounce_wobble_presets": "zeta under 0.5 reads as a toy",
    "text_morphing": "text smeared across a size change; fade it instead",
    "motion_library": "a dependency for three verbs",
    "copied_look_or_copy": "principles only; Always&Forever stays original",
}


def _txt(v, n):
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f"{n} required")
    return v.strip()


def _ms(v, n="now_ms"):
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or not math.isfinite(v) or v < 0:
        raise ValueError(f"{n} must be a finite number >= 0")
    return float(v)


def state_tokens():
    """AA-checked state colours; raises rather than shipping a fail."""
    out = {}
    for name, (fg, bg) in STATE_COLOURS.items():
        ratio = contrast(fg, bg)
        if ratio < 4.5:
            raise ValueError(f"{name} {fg} on {bg} = {ratio:.2f} < 4.5 AA")
        out[name] = {"fg": fg, "bg": bg, "contrast": round(ratio, 2)}
    return out


# --- Reduced motion -----------------------------------------------------

def motion_mode(os_reduced=None, low_power=False, override=None):
    """OS setting first. Low power reuses the same degraded path.

    An override may only *add* reduction (or answer when the platform
    cannot report the setting); it can never cancel a declared OS
    preference -- ignoring one is a bug, not a style choice.
    """
    if os_reduced is True:
        return {"mode": "reduced", "reason": "os"}
    if low_power:
        return {"mode": "reduced", "reason": "low_power"}
    if override is True:
        return {"mode": "reduced", "reason": "override"}
    if os_reduced is None:
        return {"mode": "full", "reason": "os_unknown",
                "note": "platform did not report; UNVERIFIED, keep motion small"}
    return {"mode": "full", "reason": "os"}


_REDUCED = {  # replacement, not removal; always finishes sooner
    "roll": (0, "instant value"), "stagger": (0, "instant, in place"),
    "spring": (0, "instant, in place"), "morph": (0, "words in place"),
    "beat": (0, "no beat; undo slot still offered"),
    "ambient": (0, "stopped entirely"), "loop": (0, "stopped entirely"),
    "enter": (TOKENS["crossfade_ms"], "crossfade"),
    "exit": (TOKENS["exit_ms"], "plain fade, no scale"),
    "hero": (TOKENS["crossfade_ms"], "crossfade, scroll still restored"),
    "hero_back": (TOKENS["crossfade_ms"], "crossfade"),
    "reflow": (TOKENS["crossfade_ms"], "crossfade in place"),
    "crossfade": (TOKENS["crossfade_ms"], "crossfade"),
    "fade": (TOKENS["fade_ms"], "fade"), "press": (0, "instant state"),
}
_FULL = {"roll": TOKENS["roll_ms"], "stagger": TOKENS["stagger_total_ms"],
         "spring": 450, "morph": TOKENS["morph_shrink_ms"],
         "beat": TOKENS["beat_ms"], "ambient": 0, "loop": 0,
         "enter": TOKENS["enter_ms"], "exit": TOKENS["exit_ms"],
         "hero": TOKENS["hero_ms"], "hero_back": TOKENS["hero_back_ms"],
         "reflow": TOKENS["reflow_ms"], "crossfade": TOKENS["crossfade_ms"],
         "fade": TOKENS["fade_ms"], "press": TOKENS["press_ms"]}


def resolve(name, mode="full"):
    """Duration + treatment for one primitive under one mode."""
    if name not in _FULL:
        raise ValueError("unknown motion; name it in the vocabulary first")
    if mode not in ("full", "reduced"):
        raise ValueError("mode is full or reduced")
    if mode == "reduced":
        ms, how = _REDUCED[name]
    else:
        ms, how = _FULL[name], name
    return {"name": name, "mode": mode, "duration_ms": ms, "treatment": how,
            "properties": list(PROPERTIES), "blocks_input": False,
            "information_carried_by": "words, count and final state, not motion"}


def sequence_plan(steps):
    """Serial causality without fake sequencing of truth.

    Each step: {name, data_ready_ms, show_ms, duration_ms}. Showing
    data later than it was ready is refused; overlapping routine
    motion is refused unless a step declares why it must run beside
    another (one moving thing at a time is why motion is legible).
    """
    if not steps:
        raise ValueError("a sequence with no steps proves nothing")
    out, busy_until = [], -1
    for s in steps:
        name = _txt(s.get("name"), "step name")
        ready, show = _ms(s.get("data_ready_ms")), _ms(s.get("show_ms"))
        dur = _ms(s.get("duration_ms"))
        if show > ready:
            raise ValueError(f"{name}: data ready at {ready:g}ms shown at "
                             f"{show:g}ms; animate the arrival, never schedule it")
        if dur > 500:
            raise ValueError(f"{name}: routine motion over 500ms")
        if show < busy_until and not s.get("beside_reason"):
            raise ValueError(f"{name} overlaps the previous motion; one hero "
                             "at a time, or state the reason")
        busy_until = max(busy_until, show + dur)
        out.append({"name": name, "show_ms": show, "duration_ms": dur})
    return {"steps": out, "rule": "cause then effect; data never waits"}


# --- AsyncButton --------------------------------------------------------

class AsyncButton:
    """idle/pressed/busy/success/error/timeout/cancelled/disabled.

    The label stays readable in every state (a morph moves the spinner,
    never eats the words), the hit area never drops under 44px,
    duplicate submits are blocked in code, a cancel appears past 3s
    where the op can really cancel, morph polish only starts once an
    op has proven itself long (>600ms), and success exists only on a
    verified result with words -- immediately, not after theatre.
    """

    def __init__(self, label, width_px=220, height_px=48, variant="text",
                 cancellable=False, reduced=False, disabled_reason=""):
        self.label = _txt(label, "label")
        if len(self.label.split()) < 2:
            raise ValueError("label states verb + object, not a bare verb")
        if variant not in ("text", "morph"):
            raise ValueError("variant is text or morph")
        if _ms(width_px, "width_px") < 44 or _ms(height_px, "height_px") < 44:
            raise ValueError("control under 44px before it even moves")
        self.width, self.height = float(width_px), float(height_px)
        self.variant, self.cancellable, self.reduced = variant, cancellable, reduced
        self.state = "disabled" if disabled_reason else "idle"
        self.disabled_reason = str(disabled_reason).strip()
        self.started = self.finished = None
        self.outcome = self.detail = ""
        self.blocked_submits = 0
        self._announcement = None

    def press(self, now_ms):
        _ms(now_ms)
        if self.state == "busy":
            self.blocked_submits += 1
            return False
        if self.state == "disabled":
            return False
        self.state = "pressed"
        return True

    def start(self, now_ms):
        if self.state == "busy":
            self.blocked_submits += 1
            return False
        if self.state == "disabled":
            raise ValueError(f"disabled: {self.disabled_reason}")
        self.state, self.started, self.finished = "busy", _ms(now_ms), None
        self.outcome = self.detail = ""
        return True

    def _elapsed(self, now_ms):
        return 0 if self.started is None else max(0.0, _ms(now_ms) - self.started)

    def cancel(self, now_ms):
        if self.state != "busy":
            raise ValueError("nothing running to cancel")
        if not self.cancellable:
            raise ValueError("this op cannot really cancel; do not offer it")
        if self._elapsed(now_ms) <= TOKENS["cancel_after_ms"]:
            raise ValueError("cancel appears only past 3s")
        self.state, self.finished = "cancelled", _ms(now_ms)
        self.outcome = f"{self.label} cancelled"
        self._announcement = self.outcome
        return self.view(now_ms)

    def succeed(self, now_ms, verified, outcome, detail=""):
        if self.state != "busy":
            raise ValueError("success without a running op is theatre")
        if verified is not True:
            raise ValueError("unverified success refused: no check, no green, "
                             "for 'model said so' (#88)")
        self.outcome = _txt(outcome, "outcome words")  # check + words, never check alone
        self.detail = str(detail).strip()
        self.state, self.finished = "success", _ms(now_ms)
        self._announcement = self.outcome
        return self.view(now_ms)

    def fail(self, now_ms, reason, timeout=False):
        if self.state != "busy":
            raise ValueError("failure without a running op")
        self.state = "timeout" if timeout else "error"
        self.outcome = _txt(reason, "reason")
        self.finished = _ms(now_ms)
        self._announcement = self.outcome
        return self.view(now_ms)

    def view(self, now_ms):
        elapsed = self._elapsed(now_ms)
        morphed = (self.variant == "morph" and not self.reduced
                   and self.state == "busy" and elapsed > TOKENS["morph_after_ms"])
        announcement, self._announcement = self._announcement, None
        return {
            "state": self.state, "label": self.label, "label_visible": True,
            "aria_busy": self.state == "busy",
            "aria_label": self.label + (" - working" if self.state == "busy" else ""),
            "hit_px": min(self.height, self.width) if not morphed else 44,
            "height_px": self.height, "centre_fixed": True,
            "press_scale": TOKENS["press_scale"] if self.state == "pressed"
                           and not self.reduced else 1.0,
            "morphed": morphed,
            "morph_note": "spinner beside the words; words never eaten"
                          if morphed else "",
            "check": self.state == "success",
            "check_hold_ms": TOKENS["check_hold_ms"] if self.state == "success" else 0,
            "outcome": self.outcome, "detail": self.detail,
            "result_slot_reserved": True,  # success shifts nothing below
            "cancel_offered": (self.state == "busy" and self.cancellable
                               and elapsed > TOKENS["cancel_after_ms"]),
            "retry_offered": self.state in ("error", "timeout", "cancelled"),
            "duplicate_submits_blocked": self.blocked_submits,
            # Words land with the result itself, so this is 0 by design;
            # the gate ceiling is readable_within_ms for other surfaces.
            "time_to_readable_outcome_ms": 0 if self.finished is not None else None,
            "announce_once": announcement,
            "colours": state_tokens().get(self.state),
            "disabled_reason": self.disabled_reason,
            "blocks_input": False, "properties": list(PROPERTIES),
        }


# --- RollingNumber ------------------------------------------------------

_NEVER_ROLL = {"clock", "playback", "streaming", "live_metric",
               "token_counter", "reading_position", "alarm"}


def _format(v, decimals):
    return f"{abs(v):,.{decimals}f}"


def rolling_number(old, new, kind="count", decimals=0, prefix="", suffix="",
                   reduced=False, loss_sensitive=False, updates_per_sec=0,
                   reset=False):
    """Changed digits only, tabular, direction = sign, final once.

    The value commits instantly; the roll is confirmation after the
    fact. Clocks, playback and streaming counters never roll, a
    loss-sensitive number (a streak, say) never gets a dramatic
    down-roll, and resets fade instead of pretending to be events.
    """
    for v, n in ((old, "old"), (new, "new")):
        if isinstance(v, bool) or not isinstance(v, (int, float)) \
                or not math.isfinite(v):
            raise ValueError(f"{n} must be a finite number")
    if kind in _NEVER_ROLL:
        raise ValueError(f"{kind} never rolls: motion becomes noise")
    if decimals not in (0, 1, 2):
        raise ValueError("decimals 0-2")
    final = prefix + ("-" if new < 0 else "") + _format(new, decimals) + suffix
    base = {"committed_value": new, "final": final, "announce_once": final,
            "intermediates_aria_hidden": True, "tabular": True,
            "clip_to_line": True, "blocks_input": False}
    if reset:
        return {**base, "treatment": "fade", "duration_ms": TOKENS["fade_ms"],
                "digits": []}
    if reduced or old == new or updates_per_sec > 1 or (old < 0) != (new < 0):
        return {**base, "treatment": "instant", "duration_ms": 0, "digits": []}
    if loss_sensitive and new < old:
        return {**base, "treatment": "plain fade, no dramatic down-roll",
                "duration_ms": TOKENS["fade_ms"], "digits": []}
    up = new > old
    a, b = _format(old, decimals), _format(new, decimals)
    # Align on the right (same decimals => decimal points agree); a
    # width change (999 -> 1,000) reserves the wider width up front.
    width = max(len(a), len(b))
    a, b = a.rjust(width), b.rjust(width)
    digits, max_steps = [], 0
    for i, (ca, cb) in enumerate(zip(a, b)):
        if not cb.isdigit() and not ca.isdigit():
            digits.append({"at": i, "glyph": cb if cb.strip() else ca,
                           "changed": False, "pinned": True})
            continue
        if ca == cb:
            digits.append({"at": i, "glyph": cb, "changed": False})
            continue
        start = int(ca) if ca.isdigit() else 0
        end = int(cb) if cb.isdigit() else 0
        wheel, d = [start], start
        while d != end:  # pass through intermediates: magnitude is felt
            d = (d + 1) % 10 if up else (d - 1) % 10
            wheel.append(d)
        max_steps = max(max_steps, len(wheel) - 1)
        digits.append({"at": i, "glyph": cb, "changed": True, "wheel": wheel,
                       "new_slot": not ca.isdigit()})
    duration = min(TOKENS["roll_max_ms"],
                   max(TOKENS["roll_min_ms"], 250 + 30 * max_steps))
    return {**base, "treatment": "roll", "direction": "up" if up else "down",
            "duration_ms": duration, "digits": digits,
            "reserved_width_chars": width + len(prefix) + len(suffix),
            "properties": list(PROPERTIES)}


# --- Lists: stagger, make room, remote changes -------------------------

def stagger_plan(count, first_paint=True, reason="first_paint", reduced=False):
    """40ms apart, first 8 only, total capped, first paint only."""
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError("count is a whole number >= 0")
    if reduced or not first_paint or reason != "first_paint":
        return {"delays_ms": [0] * count, "duration_ms": 0, "total_ms": 0,
                "treatment": "instant", "interactive_immediately": True,
                "header_and_count_first": True, "blur": False}
    n = min(count, TOKENS["stagger_max_items"])
    delays = [i * TOKENS["stagger_ms"] if i < n else 0 for i in range(count)]
    total = (delays[n - 1] + TOKENS["enter_ms"]) if n else 0
    assert total <= TOKENS["stagger_total_ms"]
    return {"delays_ms": delays, "duration_ms": TOKENS["enter_ms"],
            "total_ms": total, "treatment": "opacity + 6px rise, reading order",
            "animated_items": n, "interactive_immediately": True,
            "header_and_count_first": True, "exit": "together, never staggered",
            "blur": False, "properties": list(PROPERTIES),
            "layout_reserved": True}


class ListModel:
    """Make-room contract: counts correct in the same beat, undo real.

    Fixes the studied flaw by construction -- the displayed count
    excludes a row the moment it is acknowledged, not when the
    animation ends. Agent/CI/queue removals need verification before
    any check or vanish; remote changes wait behind an updates pill;
    insertion never yanks a scrolled list; the last row out lands on
    words plus an action, never blank.
    """

    def __init__(self, items, empty_words, empty_action, reduced=False,
                 fixed_container=True):
        self.empty_words = _txt(empty_words, "empty words")
        self.empty_action = _txt(empty_action, "empty action")
        self.reduced, self.fixed_container = reduced, fixed_container
        self.items, self.pending, self._leaving, self._undo = [], [], {}, None
        for it in items:
            self._check_item(it)
            if any(x["id"] == it["id"] for x in self.items):
                raise ValueError(f"duplicate key {it['id']!r}: layout animation "
                                 "would move the wrong rows")
            self.items.append(dict(it))

    @staticmethod
    def _check_item(it):
        if not isinstance(it, dict) or not str(it.get("id", "")).strip():
            raise ValueError("every row needs a stable id")
        _txt(it.get("label"), "row label")
        if it.get("tag_colour") and not it.get("tag"):
            raise ValueError("tags are text; colour only reinforces")

    @property
    def count(self):
        return len([i for i in self.items if i["id"] not in self._leaving])

    def insert(self, item, at_top=True, scroll_at_top=True, remote=False):
        self._check_item(item)
        if any(x["id"] == item["id"] for x in self.items + self.pending):
            raise ValueError(f"duplicate key {item['id']!r}")
        if remote or (at_top and not scroll_at_top):
            self.pending.append(dict(item))
            return {"applied": False, "pill": f"{len(self.pending)} new",
                    "scroll_anchored": True, "count": self.count}
        self.items.insert(0 if at_top else len(self.items), dict(item))
        return {"applied": True, "count": self.count,
                "treatment": "siblings part, row fades in; container fixed, "
                             "primary unmoved, see-all kept",
                "duration_ms": 0 if self.reduced else TOKENS["reflow_ms"],
                "properties": list(PROPERTIES), "visible_window_only": True}

    def apply_pending(self):
        """The user tapped the pill; only then do remote rows land."""
        n = len(self.pending)
        self.items = self.pending + self.items
        self.pending = []
        return {"applied": n, "count": self.count, "scroll_anchored": True}

    def remove(self, key, now_ms=0, kind="local", verified=None, bulk=False):
        if kind in ("agent", "ci", "queue", "sync") and verified is not True:
            raise ValueError("unverified check-vanish refused: a check means "
                             "verified, and the row stays until it is (#88)")
        idx = next((i for i, x in enumerate(self.items) if x["id"] == key), None)
        if idx is None or key in self._leaving:
            raise ValueError(f"no live row {key!r}")
        beat = 0 if (self.reduced or bulk) else TOKENS["beat_ms"]
        self._leaving[key] = {"index": idx, "item": self.items[idx],
                              "at": _ms(now_ms), "beat_ms": beat}
        rest = [x for x in self.items if x["id"] not in self._leaving]
        focus = rest[min(idx, len(rest) - 1)]["id"] if rest else "heading"
        return {"phases": ["acknowledge", "beat", "fade", "reflow"],
                "beat_ms": beat, "fade_ms": TOKENS["fade_ms"],
                "reflow_ms": 0 if self.reduced else TOKENS["reflow_ms"],
                "count": self.count,  # correct in-beat, the demo's flaw fixed
                "check": kind == "local" or verified is True,
                "undo_offered": True, "beat_is_undo_window": bool(beat),
                "focus_to": focus, "announce": f"{self.items[idx]['label']} done, "
                                               f"{self.count} left",
                "empty": self._empty() if not rest else None,
                "properties": list(PROPERTIES), "visible_window_only": True,
                "fixed_container": self.fixed_container,
                "hover_reflows_nothing": True, "same_rhythm_every_time": True}

    def _empty(self):
        return {"words": self.empty_words, "action": self.empty_action}

    def tick(self, now_ms):
        """Finalise rows whose beat + fade have passed; undo survives."""
        now = _ms(now_ms)
        for key, lv in list(self._leaving.items()):
            if now >= lv["at"] + lv["beat_ms"] + TOKENS["fade_ms"]:
                self.items = [x for x in self.items if x["id"] != key]
                self._undo = lv
                del self._leaving[key]
        return {"count": self.count, "leaving": sorted(self._leaving),
                "empty": self._empty() if self.count == 0 else None}

    def undo(self):
        """During the beat this cancels; after, it restores in place."""
        if self._leaving:
            key, lv = next(iter(self._leaving.items()))
            del self._leaving[key]
            return {"restored": key, "count": self.count, "when": "in the beat"}
        if self._undo is None:
            raise ValueError("nothing to undo")
        lv, self._undo = self._undo, None
        self.items.insert(min(lv["index"], len(self.items)), lv["item"])
        return {"restored": lv["item"]["id"], "count": self.count,
                "when": "after exit, original place"}


# --- Exit + destructive confirm -----------------------------------------

class ExitTransition:
    """Leaving faster than arriving; dead UI is never clickable.

    State commits at the click, pointer and focus leave at exit start,
    focus returns to the invoker, scrim and surface fade together,
    and reopening mid-exit reverses from the current opacity.
    """

    def __init__(self, surface, invoker, reduced=False):
        self.surface, self.invoker = _txt(surface, "surface"), _txt(invoker, "invoker")
        self.reduced, self.state, self._at = reduced, "open", None

    def close(self, now_ms, reason="dismiss"):
        if self.state != "open":
            raise ValueError("only an open surface exits")
        self._at = _ms(now_ms)
        instant = reason in ("error", "shutdown")
        self.state = "closed" if instant else "exiting"
        return {"state": self.state, "committed_immediately": True,
                "duration_ms": 0 if instant else TOKENS["exit_ms"],
                "enter_ms": TOKENS["enter_ms"], "faster_than_entry": True,
                "scale_to": 1.0 if self.reduced else TOKENS["exit_scale"],
                "scrim_synced": True, "pointer_events": "none",
                "in_tab_order": False, "focus_to": self.invoker,
                "underneath_already_final": True, "delays_undo": False,
                "properties": list(PROPERTIES)}

    def opacity(self, now_ms):
        if self.state == "open":
            return 1.0
        if self.state == "closed":
            return 0.0
        p = min(1.0, max(0.0, (_ms(now_ms) - self._at) / TOKENS["exit_ms"]))
        if p >= 1.0:
            self.state = "closed"
        return round(1.0 - p, 3)

    def reopen(self, now_ms):
        """Interruptible: reverse from here, never snap or queue."""
        current = self.opacity(now_ms)
        self.state, self._at = "open", None
        return {"state": "open", "from_opacity": current,
                "duration_ms": round(TOKENS["enter_ms"] * (1 - current)),
                "pointer_events": "auto", "in_tab_order": True}


def destructive_confirm(verb, obj, blast_radius, undo_available=False):
    """Names the object and the blast radius; verbs, never OK/Yes."""
    verb = _txt(verb, "verb")
    if verb.lower() in ("ok", "yes", "confirm", "submit", "proceed"):
        raise ValueError("the destructive button says the verb, not OK/Yes")
    return {"title": f"{verb} {_txt(obj, 'object')}?",
            "blast_radius": _txt(blast_radius, "blast radius"),
            "destructive": {"label": verb, "colour": state_tokens()["error"]},
            "safe": {"label": "Cancel", "same_size": True, "quiet": True},
            "red_only_on_destructive_verb": True,
            "undo_offered_after": bool(undo_available),
            "exit": "150ms fade on either path; Cancel is the path most taken"}


# --- Spring settle, drag, toggle ----------------------------------------

_SERIOUS = {"wake", "alarm", "release", "repair", "spend"}


class Spring:
    """Physics for gesture-driven motion; easing is for the system.

    Stored as stiffness + zeta, not magic pairs. Zeta 0.7 is one small
    overshoot; serious controls (wake, alarm, release) refuse zeta
    under 1.0. Interruptible by construction: retarget or re-grab
    keeps position and velocity. Settle time is specified, not a
    duration -- it emerges from distance and release velocity.
    """

    def __init__(self, x=0.0, target=0.0, velocity=0.0, stiffness=400,
                 zeta=None, kind="panel", small_control=False):
        if kind in ("text", "scroll", "number"):
            raise ValueError(f"never spring {kind} being read or compared")
        self.kind = kind
        self.zeta = (TOKENS["spring_zeta_serious"] if kind in _SERIOUS
                     else TOKENS["spring_zeta_small"] if small_control
                     else TOKENS["spring_zeta"]) if zeta is None else zeta
        if kind in _SERIOUS and self.zeta < 1.0:
            raise ValueError("serious controls get zeta >= 1: no bounce on an alarm")
        if self.zeta < 0.5:
            raise ValueError("zeta under 0.5 is a toy, refused")
        self.k = _ms(stiffness, "stiffness") or 400
        self.c = 2 * self.zeta * math.sqrt(self.k)
        self.x, self.target, self.v = float(x), float(target), float(velocity)

    def step(self, dt_ms):
        dt = min(_ms(dt_ms, "dt_ms"), 50) / 1000.0
        for _ in range(max(1, int(dt / 0.001))):  # 1ms substeps, stable
            h = dt / max(1, int(dt / 0.001))
            self.v += (-self.k * (self.x - self.target) - self.c * self.v) * h
            self.x += self.v * h
        if abs(self.x - self.target) < 0.5 and abs(self.v) < 5:
            self.x, self.v = self.target, 0.0
        return self.x

    @property
    def settled(self):
        return self.x == self.target and self.v == 0.0

    def retarget(self, target):
        self.target = float(target)  # x and v kept: no restart, no jump
        return self

    def settle_ms(self, limit_ms=3000):
        s = Spring(self.x, self.target, self.v, self.k, self.zeta, self.kind)
        t = 0
        while not s.settled and t < limit_ms:
            s.step(10)
            t += 10
        return t


def swipe_plan(action, visible_alternative, consequence="reversible",
               offset_px=0, threshold_px=72, from_edge=False):
    """Swipe is never the only way, and never truncates its label."""
    if not visible_alternative:
        raise ValueError("swipe-only refused: pair it with a visible button/menu")
    action = _txt(action, "action")
    if consequence not in ("reversible", "destructive"):
        raise ValueError("consequence is reversible or destructive")
    return {"action": action, "visible_alternative": _txt(visible_alternative,
                                                           "alternative"),
            "tracking": "1:1 while the finger is down, zero smoothing lag",
            "reveal": "under the row: icon when narrow, icon + full label when wide",
            "colour": "danger" if consequence == "destructive" else "neutral",
            "edge_gesture_excluded": True,
            "commits": (not from_edge) and abs(offset_px) >= threshold_px,
            "below_threshold": "return home, no partial commit, no dialog",
            "detent_at_threshold": "haptic/colour deepen -- device UNVERIFIED",
            "cancel_paths": ["escape", "pointer-cancel", "scroll takeover"]}


def toggle_plan(name, on, persisted=True, reduced=False):
    """Position carries the state; a failed write springs back."""
    if not persisted:
        return {"name": _txt(name, "name"), "on": not on, "springs_back": True,
                "message": f"{name} could not be saved; it is still "
                           f"{'off' if on else 'on'}", "lies": False}
    return {"name": _txt(name, "name"), "on": bool(on),
            "state_carried_by": "knob position, colour reinforces",
            "zeta": TOKENS["spring_zeta_small"], "overshoot_scaled_down": True,
            "duration_ms": 0 if reduced else None,
            "settle": "within 1px by 450ms", "focus_ring": True,
            "keyboard": "space toggles, same state"}


# --- Shared element (carry) contract ------------------------------------

_VISUAL = {"book_cover", "story_cover", "artwork", "photo", "media"}


def carry_plan(kind, has_image=True, source_rect=True, item_exists=True,
               deep_link=False, reduced=False, decoded=True):
    """One hero carries identity; everything else crossfades.

    Contract only -- the AnFBooks cover pilot is queued gated and
    proves itself on a real phone before it spreads. Every missing
    piece has a designed fallback instead of a broken flight.
    """
    if kind not in _VISUAL:
        raise ValueError("carry is for visual objects; chat, settings and "
                         "queue rows gain nothing and cost a lot")
    if reduced or deep_link or not source_rect or not item_exists:
        why = ("reduced motion" if reduced else "deep link, no source"
               if deep_link else "no source rect" if not source_rect
               else "item deleted, no cell to return to")
        return {"treatment": "crossfade", "why": why,
                "duration_ms": TOKENS["crossfade_ms"],
                "scroll_restored": True, "blocks_input": False,
                "navigation_works_without_animation": True}
    if not decoded:
        raise ValueError("decode/downscale before flight; no memory spike")
    return {"treatment": "shared_element",
            "hero": "image" if has_image else "placeholder container "
                                               "(colour block, initials)",
            "heroes": 1, "neighbours": "fade in place, never scatter",
            "crop": "animate crop and radius, never stretch the bitmap",
            "text": "old fades early, new fades in late; never morphed",
            "content_after_ms": 80, "controls": "destination layer, never flown",
            "forward_ms": TOKENS["hero_ms"], "back_ms": TOKENS["hero_back_ms"],
            "back_faster_than_forward": True,
            "return_to": "exact cell and scroll position",
            "scrim_under_text": True, "same_file_same_crop_anchor": True,
            "bitmap_budget": "capped hero, will-change only during flight",
            "interruptible": "tap or back mid-flight queues or cancels cleanly",
            "blocks_input": False, "properties": list(PROPERTIES),
            "pilot": "AnFBooks cover first, queued gated; device UNVERIFIED"}


# --- Small list craft ----------------------------------------------------

def relative_time(age_s, clock="", weekday="", date=""):
    """Compresses by age: now, minutes, clock, weekday, date."""
    age = _ms(age_s, "age_s")
    if age < 60:
        return "now"
    if age < 3600:
        return f"{int(age // 60)}m"
    if age < 86400:
        return clock or f"{int(age // 3600)}h"
    if age < 7 * 86400:
        return weekday or f"{int(age // 86400)}d"
    return date or f"{int(age // 86400)}d"
