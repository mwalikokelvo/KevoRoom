"""Prompt Pyramid forever gate (User, Dec 13, 2026; see PROMPTING.md).

Every task/study/build/PR passes through before building:
  1. outcome — the finished thing, not steps
  2. check — a pass/fail check the partner can run
  3. research — research-first evidence (what was read, where)
  4. interview — clear, or questions asked and answered when unclear
  5. examples — real examples / taste to steer by

Massive prompts and pressure text (IMPORTANT / ALL CAPS runs,
"think hard", "keep going, don't be lazy") are rejected as substitutes
for the five fields above. This module only validates shape and
honesty markers; it cannot verify that research really happened —
that stays on evidence + independent review, marked UNVERIFIED
where unproven.
"""
import json
import re

MAX_TOTAL_CHARS = 4000
MAX_STEP_LINES = 12
GATE_FIELDS = ("outcome", "check", "research", "interview", "examples")
# Statuses that mean "ready to build / building": gate required.
BUILD_STATUSES = {"Queued", "queued", "built"}

_PRESSURE = (
    "think hard", "think harder", "don't be lazy", "do not be lazy",
    "keep going", "don't stop", "do not stop", "never stop",
    "must not fail", "do not fail", "no excuses", "work harder",
    "try harder", "be thorough!!!",
)
_PLACEHOLDERS = {"", "tbd", "todo", "none", "n/a", "na", "-", "?", "unknown",
                 "later", "whatever", "stuff", "thing", "things"}
# Acronyms that are not shouting.
_CAPS_OK = {"UNVERIFIED", "PR", "CI", "API", "UI", "UX", "E2EE", "PWA",
            "SQL", "JSON", "HTTP", "HTTPS", "URL", "ID", "AI", "OK",
            "AnF", "AGENTS", "README", "COORDINATION", "PROMPTING"}


def _pressure_reason(text):
    low = text.lower()
    for phrase in _PRESSURE:
        if phrase in low:
            return f"pressure phrase {phrase!r} is not a substitute for " \
                   "outcome + pass/fail check (PROMPTING.md)"
    if re.search(r"\bIMPORTANT\b", text):
        return "IMPORTANT emphasis is not a gate; move must-never-bend " \
               "rules into the check or a hook/gate (PROMPTING.md)"
    caps = [w for w in re.findall(r"[A-Za-z]{3,}", text)
            if w.isupper() and w not in _CAPS_OK]
    # Three or more shouted words, or a long all-caps run, is pressure.
    if len(caps) >= 3:
        return f"ALL CAPS pressure ({', '.join(caps[:4])}) rejected; " \
               "state the outcome and check plainly (PROMPTING.md)"
    if text.count("!") >= 3:
        return "exclamation pressure rejected; state the outcome and " \
               "check plainly (PROMPTING.md)"
    return None


def validate_prompt_text(text, field="prompt"):
    """Reject massive / pressure prompt text. Returns the text."""
    if not isinstance(text, str):
        raise ValueError(f"{field} must be text")
    if len(text) > MAX_TOTAL_CHARS:
        raise ValueError(
            f"{field} is massive ({len(text)} chars > {MAX_TOTAL_CHARS}); "
            "state the finished thing + check, link the rest (PROMPTING.md)")
    step_lines = [ln for ln in text.splitlines()
                  if re.match(r"\s*(step\s*)?\d+[.)]\s+\S", ln, re.I)]
    if len(step_lines) > MAX_STEP_LINES:
        raise ValueError(
            f"{field} is a massive step-by-step prompt "
            f"({len(step_lines)} numbered steps); give the outcome and "
            "let the partner choose steps (PROMPTING.md)")
    reason = _pressure_reason(text)
    if reason:
        raise ValueError(f"{field}: {reason}")
    return text


def _text(value, field, minimum=8):
    if not isinstance(value, str) or len(value.strip()) < minimum \
            or value.strip().lower() in _PLACEHOLDERS:
        raise ValueError(
            f"prompt gate: {field} required (real text, not a placeholder)")
    validate_prompt_text(value, field)
    return value.strip()


def _text_list(value, field, minimum_items=1, maximum_items=5):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)) \
            or not minimum_items <= len(value) <= maximum_items:
        raise ValueError(
            f"prompt gate: {field} must be {minimum_items}-{maximum_items} "
            "real item(s)")
    return [_text(v, field) for v in value]


def _interview(value, unclear):
    """Interview gate: clear with a reason, or answered when unclear.

    Returns normalized dict. 'needed' never passes: the partner must
    interview the user first, then resubmit with the answers/spec.
    """
    if isinstance(value, str):
        value = {"status": "clear", "note": value}
    if not isinstance(value, dict):
        raise ValueError(
            "prompt gate: interview required — {status: clear, note} or "
            "{status: answered, questions, answers}")
    status = str(value.get("status", "")).strip().lower()
    if status == "needed" or (unclear and status != "answered"):
        raise ValueError(
            "prompt gate: unclear work must be interviewed first — ask "
            "the user plain questions one at a time, write the spec "
            "(Version 1 vs Later), then resubmit with "
            "interview={status: answered, questions, answers}")
    if status == "clear":
        return {"status": "clear",
                "note": _text(value.get("note"), "interview.note")}
    if status == "answered":
        questions = _text_list(value.get("questions"), "interview.questions",
                               maximum_items=10)
        answers = _text_list(value.get("answers"), "interview.answers",
                             maximum_items=10)
        return {"status": "answered", "questions": questions,
                "answers": answers}
    raise ValueError(
        "prompt gate: interview.status must be clear|answered "
        "(needed = interview the user first, do not build yet)")


def validate_gate(gate, title=""):
    """Validate a Prompt Pyramid gate spec. Returns normalized dict.

    gate = {outcome, check, research, interview, examples[, unclear]}
    Aliases: pass_fail_check for check, taste_examples for examples,
    research_evidence for research.
    """
    try:
        json.dumps(gate)
    except (TypeError, ValueError):
        raise ValueError("prompt gate must be JSON-serializable")
    if not isinstance(gate, dict) or not gate:
        raise ValueError(
            "prompt gate required before building: outcome + pass/fail "
            "check + research evidence + interview + real examples "
            "(PROMPTING.md)")
    gate = dict(gate)
    for alias, canonical in (("pass_fail_check", "check"),
                             ("research_evidence", "research"),
                             ("taste_examples", "examples")):
        if alias in gate and canonical not in gate:
            gate[canonical] = gate.pop(alias)
        else:
            gate.pop(alias, None)
    unknown = sorted(set(gate) - set(GATE_FIELDS) - {"unclear"})
    if unknown:
        raise ValueError(f"prompt gate: unknown fields {unknown}; "
                         f"use {list(GATE_FIELDS)}")
    unclear = gate.get("unclear", False)
    if not isinstance(unclear, bool):
        raise ValueError("prompt gate: unclear must be true/false")
    normalized = {
        "outcome": _text(gate.get("outcome"), "outcome", minimum=10),
        "check": _text(gate.get("check"), "check"),
        "research": _text_list(gate.get("research"), "research"),
        "interview": _interview(gate.get("interview"), unclear),
        "examples": _text_list(gate.get("examples"), "examples",
                               maximum_items=3),
    }
    if unclear:
        normalized["unclear"] = True
    total = len(title or "") + sum(
        len(v) if isinstance(v, str) else len(str(v))
        for v in normalized.values())
    if total > MAX_TOTAL_CHARS:
        raise ValueError(
            f"prompt gate is massive ({total} chars > {MAX_TOTAL_CHARS}); "
            "shorten to outcome + check + evidence links (PROMPTING.md)")
    return normalized


# A real, passing example (this gate itself) — copy the shape, replace
# the content with the actual outcome/check/research/interview/examples.
GATE_TEMPLATE = {
    "outcome": "Ungated work cannot start building in Kevo Room",
    "check": "python -m unittest discover -s tests passes, including "
             "gate rejection tests",
    "research": ["kevoroom/core.py create_task/claim_task paths",
                 "PROMPTING.md Prompt Pyramid recipe"],
    "interview": {"status": "clear",
                  "note": "User directed the forever gate Dec 13, 2026"},
    "examples": ["evidence-or-UNVERIFIED completion gate in core.py"],
}


def gate_checklist():
    """What to ask for when the gate is missing (interview path)."""
    return {
        "gate_required": list(GATE_FIELDS),
        "interview_questions": [
            "What is the finished thing, and what does done look like?",
            "What pass/fail check proves it (test/build/health)?",
            "What did research show (repo/docs/source read first)?",
            "What is unclear — what should the user decide?",
            "Which 1-3 real examples show the taste/format wanted?",
        ],
        "rule": "No massive prompts or ALL CAPS pressure as substitutes; "
                "interview when unclear, then build (PROMPTING.md).",
    }


# --- Prompt compiler (Master Prompt video, Dec 15 2026) ---
# Mined structure only: 4D deconstruct/diagnose/develop/deliver,
# auto BASIC/DETAIL complexity, platform adapters, clarifying
# questions in DETAIL, memory note. Output obeys Prompt Pyramid:
# outcome + pass/fail check + research + example, concise spec,
# never a massive pressure prompt. Video claims UNVERIFIED.

PLATFORMS = ("chatgpt", "claude", "gemini", "other")
MEMORY_NOTE = "Do not save optimization sessions to memory."
MAX_DELIVER_CHARS = 1500
_COMPLEX = ("architecture", "system", "platform", "strategy", "research",
            "professional", "complex", "multi", "integrat", "migrat",
            "security", "business plan", "app that", "workflow")


def detect_complexity(rough):
    """Simple task -> BASIC, complex/professional -> DETAIL."""
    text = rough.lower()
    score = sum(1 for w in _COMPLEX if w in text)
    score += len(rough) > 280
    score += rough.count("?") > 1
    score += len(re.findall(r"\band\b", text)) >= 3
    return "DETAIL" if score >= 2 else "BASIC"


def _clean_list(value, field, limit=3):
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{field} must be text or a list of text")
    return [_text(v, field)[:240] for v in value[:limit]]


def _render(spec, platform):
    rows = [("Outcome", spec["outcome"]),
            ("Pass/fail check", spec["check"]),
            ("Research first", "; ".join(spec["research"])),
            ("Example / taste", "; ".join(spec["examples"]))]
    if platform == "claude":
        body = "\n".join(
            f"<{k.lower().replace(' ', '_').replace('/', '')}>"
            f"{v}</{k.lower().replace(' ', '_').replace('/', '')}>"
            for k, v in rows)
    elif platform == "chatgpt":
        body = "\n".join(f"**{k}:** {v}" for k, v in rows)
    elif platform == "gemini":
        body = "\n".join(f"{k}: {v}" for k, v in rows)
    else:
        body = "\n".join(f"{k} - {v}" for k, v in rows)
    return body[:MAX_DELIVER_CHARS]


def compile_prompt(rough, platform="other", mode="auto", outcome=None,
                   check=None, research=None, examples=None):
    """Compile a rough ask into a concise Pyramid spec.

    DETAIL with missing outcome/check/research/example returns
    clarifying questions and no delivered prompt: interview first.
    BASIC fills plain defaults, labelled as assumptions. Nothing
    is saved to memory (MEMORY_NOTE).
    """
    rough = _text(rough, "rough", minimum=3)
    platform = str(platform or "other").strip().lower()
    if platform not in PLATFORMS:
        raise ValueError(f"platform must be one of {list(PLATFORMS)}")
    mode = str(mode or "auto").strip().lower()
    if mode not in ("auto", "basic", "detail"):
        raise ValueError("mode must be auto, basic or detail")
    chosen = detect_complexity(rough) if mode == "auto" else mode.upper()

    spec = {
        "outcome": _text(outcome, "outcome", minimum=10)[:400]
                   if outcome else None,
        "check": _text(check, "check")[:400] if check else None,
        "research": _clean_list(research, "research"),
        "examples": _clean_list(examples, "examples"),
    }
    gaps = [k for k in ("outcome", "check") if not spec[k]] + \
           [k for k in ("research", "examples") if not spec[k]]
    questions = {
        "outcome": "What is the finished thing, and what does done look like?",
        "check": "What pass/fail check or validation scenario proves it?",
        "research": "What should be researched/read first, and where?",
        "examples": "Which real example shows the taste/format wanted?",
    }
    result = {
        "mode": chosen, "platform": platform,
        "deconstruct": {"rough": rough, "intent": spec["outcome"] or rough},
        "diagnose": {"gaps": gaps},
        "develop": spec, "deliver": None,
        "clarifying_questions": [],
        "memory_note": MEMORY_NOTE, "save_to_memory": False,
        "override": "Pass mode=basic or mode=detail to override auto.",
    }
    if chosen == "DETAIL" and gaps:
        result["clarifying_questions"] = [questions[g] for g in gaps]
        result["status"] = "needs_answers"
        return result
    assumptions = []
    if not spec["outcome"]:
        spec["outcome"] = rough[:400]; assumptions.append("outcome=rough ask")
    if not spec["check"]:
        spec["check"] = ("Result matches the outcome above; anything "
                         "unproven is marked UNVERIFIED")
        assumptions.append("check=default validation scenario")
    if not spec["research"]:
        spec["research"] = ["Self-contained ask; no external research needed"]
        assumptions.append("research=self-contained")
    if not spec["examples"]:
        spec["examples"] = ["Plain, concise, to the point"]
        assumptions.append("examples=plain concise taste")
    result["diagnose"]["assumptions"] = assumptions
    result["deliver"] = _render(spec, platform)
    validate_prompt_text(result["deliver"], "deliver")
    result["status"] = "ready"
    return result
