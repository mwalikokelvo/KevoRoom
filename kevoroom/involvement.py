"""Involvement router + dictation trio (Dec 17 ten-video batch).

Original core contracts; see BATCH_DEC17_TEN.md. Existing pill.py owns
action modes/confirm, safecore.py owns speed gates and Esc; this module
adds only the missing decision in front of them: does this job need the
user present at all? Background by default, live only for taste,
accessibility, a complex site, unfamiliar software, or teaching.
Nothing here acts, records, streams, or touches a device: native
overlay/dictation wiring is queued per app. Continuous cloud video of
the user's screen is rejected, not an option this router can return.
"""
import math
import re

MODES = ("delegate", "collaborate", "teach")
CHEAP = ("search", "summarise", "summarize", "read", "list", "compare",
         "extract", "transcribe", "classify")
LIVE_REASONS = ("taste", "accessibility", "complex_site",
                "unfamiliar_software", "sign_in", "payment")
STOP_WAYS = ("esc_key", "stop_button", "spoken_stop", "window_close")
QUESTION = ("Shall I do this in the background, do it live with you, "
            "or teach you while you click?")


def _txt(v, name, limit=300):
    if not isinstance(v, str) or not v.strip() or len(v) > limit:
        raise ValueError(f"{name} must be short non-empty text")
    return v.strip()


def _num(v, name, lo=0):
    if isinstance(v, bool) or not isinstance(v, (int, float)) \
            or not math.isfinite(v) or v < lo:
        raise ValueError(f"{name} must be a finite number >= {lo}")
    return v


def route_involvement(task, involvement=None, signals=(), private=True):
    """Delegate / collaborate / teach, asked not assumed.

    Cheap read work (search, summarise...) never takes live control,
    even if asked: a pointer is the most expensive, riskiest lane for
    a question an API or page read answers. Live needs a named reason.
    An explicit user choice otherwise wins; no choice + no live reason
    returns the intake question with a background recommendation and
    act=False, so silence never starts a live session.
    """
    task = _txt(task, "task")
    if not isinstance(signals, (list, tuple)) or not all(
            isinstance(s, str) for s in signals):
        raise ValueError("signals must be a list of strings")
    unknown = set(signals) - set(LIVE_REASONS) - {"teach_me", "learn"}
    if unknown:
        raise ValueError(f"unknown signals {sorted(unknown)}")
    if involvement is not None and involvement not in MODES:
        raise ValueError(f"involvement must be one of {MODES}")
    from .pill import classify_action
    approval = classify_action(task)
    approval = None if approval == "read" else approval
    cheap = approval is None and \
        task.lower().split()[0].strip(",:") in CHEAP
    live = [s for s in signals if s in LIVE_REASONS]
    if cheap and involvement != "teach":
        mode, why = "delegate", "cheap read lane: never live control"
    elif involvement:
        mode, why = involvement, "user chose"
    elif {"teach_me", "learn"} & set(signals):
        mode, why = "teach", "user wants to learn it"
    elif live:
        mode, why = "collaborate", "live reason: " + ", ".join(live)
    else:
        return {"mode": None, "recommended": "delegate", "act": False,
                "question": QUESTION, "why": "no live reason named",
                "lane": "background", "cloud_video": False,
                "tier": "local_or_A" if private else "any_labelled",
                "approval_class": approval,
                "needs_confirm": bool(approval)}
    return {"mode": mode, "recommended": mode, "act": False,
            "question": None, "why": why,
            "lane": "background" if mode == "delegate" else "live_local",
            "cloud_video": False,
            "tier": "local_or_A" if private else "any_labelled",
            "approval_class": approval, "needs_confirm": bool(approval),
            "stop_ways": list(STOP_WAYS) if mode != "delegate" else
            ["stop_button", "spoken_stop"]}


def teach_step(control, name, what_next, box):
    """Teach overlay contract: circle one control, name it, say what
    happens next -- and the user clicks. The agent never acts in teach
    mode, so learning cannot silently become driving."""
    if not isinstance(box, dict) or set(box) != {"x", "y", "w", "h"}:
        raise ValueError("box must be exactly x/y/w/h")
    box = {k: _num(v, f"box.{k}") for k, v in box.items()}
    if box["w"] == 0 or box["h"] == 0:
        raise ValueError("box must have area")
    return {"control": _txt(control, "control"), "name": _txt(name, "name"),
            "what_next": _txt(what_next, "what_next"), "box": box,
            "highlight": "circle", "user_clicks": True, "agent_acts": False}


def agent_speed(preference="balanced", action=""):
    """Slow/fast in user words, delegated to safecore so an approval
    class still drops to deliberate -- one gate, not a second copy."""
    from .safecore import action_speed
    key = {"slow": "deliberate", "deliberate": "deliberate",
           "balanced": "balanced", "fast": "fast"}.get(
               str(preference).lower())
    if key is None:
        raise ValueError("preference must be slow, balanced or fast")
    return action_speed(key, action)


def hard_stop(way, session_id):
    """Every stop way is equally hard: no 'are you sure', no finishing
    the current step first, grants revoked with the session."""
    if way not in STOP_WAYS:
        raise ValueError(f"way must be one of {STOP_WAYS}")
    return {"session": _txt(session_id, "session_id"), "stopped_by": way,
            "finish_current_step": False, "confirm_needed": False,
            "grants_revoked": True, "recap_owed": True}


def session_recap(steps):
    """What was done, in order, each with its undo path or an honest
    'cannot be undone'. A recap that hides an irreversible step fails."""
    if not isinstance(steps, list):
        raise ValueError("steps must be a list")
    out = []
    for i, s in enumerate(steps):
        if not isinstance(s, dict) or "did" not in s:
            raise ValueError(f"step {i} needs 'did'")
        undo = s.get("undo")
        if undo is not None:
            undo = _txt(undo, f"step {i} undo")
        out.append({"did": _txt(s["did"], f"step {i} did"),
                    "undo": undo, "reversible": undo is not None,
                    "label": undo or "cannot be undone"})
    return {"steps": out, "irreversible": sum(
        1 for s in out if not s["reversible"])}


def idle_meter(ram_gb, cost_per_hour=0.0, model_loaded=False,
               idle_minutes=0):
    """Idle is not free on an 8 GB machine: say what is held and offer
    unload. Numbers are caller-measured; none are invented here."""
    ram, cost = _num(ram_gb, "ram_gb"), _num(cost_per_hour, "cost")
    idle = _num(idle_minutes, "idle_minutes")
    return {"ram_gb": ram, "cost_per_hour": cost,
            "model_loaded": model_loaded is True, "idle_minutes": idle,
            "suggest_unload": model_loaded is True and idle >= 15,
            "label": f"{ram} GB held, {cost}/hour, idle {idle} min"}


def prefetch_plan(partial_text, plan):
    """Planning may start before the sentence ends; acting may not.
    A prefetched plan is inert until the full request is confirmed."""
    if not isinstance(plan, list) or not all(
            isinstance(p, str) and p.strip() for p in plan):
        raise ValueError("plan must be a list of step strings")
    return {"heard_so_far": _txt(partial_text, "partial_text"),
            "plan": list(plan), "act": False, "needs_full_request": True,
            "discard_if_request_changes": True}


def window_grant(window_id, app, actions=("read",)):
    """Per-window grant: seeing one window is not seeing the desktop,
    and read never implies click/type. Expires with the session."""
    allowed = {"read", "click", "type"}
    if not isinstance(actions, (list, tuple)) or not actions \
            or not set(actions) <= allowed:
        raise ValueError(f"actions must be a non-empty subset of {allowed}")
    return {"window": _txt(window_id, "window_id"), "app": _txt(app, "app"),
            "actions": sorted(set(actions)), "other_windows": False,
            "expires": "session_end"}


# -- dictation trio: three hotkeys, three meanings, never blurred --------

TRIO = ("dictation", "command", "translation")


def trio_hotkeys(bindings):
    """Dictation, command and translation need distinct hotkeys: the
    failure that matters is dictated text being obeyed as a command."""
    if not isinstance(bindings, dict) or set(bindings) != set(TRIO):
        raise ValueError(f"bindings must be exactly {TRIO}")
    keys = {k: _txt(v, k, 40).lower() for k, v in bindings.items()}
    if len(set(keys.values())) != 3:
        raise ValueError("hotkeys must be distinct")
    return {**keys, "dictation_never_commands": True}


def dictation_result(text, has_cursor, mode="dictation"):
    """No cursor is not lost text: floating panel + clipboard fallback,
    said out loud. Dictation output is data, never an instruction."""
    if mode not in TRIO:
        raise ValueError(f"mode must be one of {TRIO}")
    text = _txt(text, "text", 10000)
    if mode == "command":
        return {"mode": mode, "text": text, "is_instruction": True,
                "needs_confirm_for_approval_classes": True}
    return {"mode": mode, "text": text, "is_instruction": False,
            "delivery": "at_cursor" if has_cursor is True else
            "floating_panel_and_clipboard",
            "told_user": has_cursor is not True}


def custom_dictionary(entries):
    """Local personal words (names, places) applied on device only.
    Bounded, plain word -> spelling; nothing syncs or leaves."""
    if not isinstance(entries, dict) or len(entries) > 2000:
        raise ValueError("entries must be a dict of at most 2000 words")
    out = {}
    for k, v in entries.items():
        k, v = _txt(k, "word", 80), _txt(v, "spelling", 80)
        if re.search(r"\s{2,}|\n", k + v):
            raise ValueError("dictionary entries are single-line")
        out[k.lower()] = v
    return {"entries": out, "storage": "local_only", "synced": False}


def apply_dictionary(text, dictionary):
    entries = dictionary.get("entries") if isinstance(dictionary, dict) \
        else None
    if not isinstance(entries, dict):
        raise ValueError("pass custom_dictionary() output")
    return re.sub(r"[A-Za-zÀ-ÿ']+",
                  lambda m: entries.get(m.group(0).lower(), m.group(0)),
                  _txt(text, "text", 10000))


def screenshot_context(opted_in_this_use, purpose=""):
    """Screenshot context is opt-in per use, never a standing switch
    left on from last time."""
    if opted_in_this_use is not True:
        return {"capture": False, "why": "not opted in for this use"}
    return {"capture": True, "purpose": _txt(purpose, "purpose"),
            "scope": "this_use_only", "tier": "local_or_A",
            "retained": False}


def search_fallback(semantic_available, query):
    """Semantic search down -> keyword search, labelled as the weaker
    thing it is, never silently presented as the same results."""
    q = _txt(query, "query")
    if semantic_available is True:
        return {"mode": "semantic", "query": q, "label": "by meaning"}
    return {"mode": "keyword", "query": q,
            "label": "by exact words only (meaning search unavailable)"}
