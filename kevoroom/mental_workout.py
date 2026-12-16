"""Original daily mental-workout core (Dec 16, 2026 video harvest).

Mechanisms learned, wording original: one question a day, handwriting,
reading, gradual difficulty, a media diet, and rest. This is a habit
planner, not medical advice; it makes no health claims.
"""
import math
from datetime import date, datetime, timedelta

DISCLAIMER = ("A personal habit planner only. It does not diagnose, treat, "
              "or promise any health or intelligence outcome.")

# Original prompts, rotated deterministically so every device agrees.
PROMPTS = (
    "Write by hand: what is one thing you believed last year that you no "
    "longer believe, and what changed your mind?",
    "Read a hard page slowly, then write its argument in your own words.",
    "Pick one question you keep avoiding. Write the smallest next step.",
    "Copy a paragraph you admire by hand, then note what makes it clear.",
    "Explain today's reading to an imaginary twelve-year-old, on paper.",
    "List three views on one topic, then write the strongest case for each.",
    "Write what your North Star asks of you this week, in one sentence.",
    "Read outside your usual shelf for fifteen minutes; note one surprise.",
    "Turn one vague worry into a question that can actually be answered.",
    "Write a letter to yourself a year from now about what to keep doing.",
    "Summarise a chapter from memory, then check what you missed.",
    "Make something small with your hands and write what it taught you.",
)
SPANISH_PROMPTS = (
    "Escribe a mano: ¿qué aprendiste ayer y por qué importa?",
    "Lee una página y resume su idea principal con tus palabras.",
    "Escribe una pregunta difícil y el primer paso para responderla.",
)
MAX_MINUTES = 30


def daily_prompt(day, lang="en"):
    """Same prompt all day, on every device; no randomness, no network."""
    if not isinstance(day, date):
        raise ValueError("day must be a date")
    pool = SPANISH_PROMPTS if lang == "es" else PROMPTS
    return pool[day.toordinal() % len(pool)]


def level(completed_sessions):
    """Progressive overload, gently: +1 level per 7 sessions, capped at 5.

    Reported in the plan so apps can deepen prompts; minutes stay
    user-chosen, never punishment.
    """
    if not isinstance(completed_sessions, int) or isinstance(
            completed_sessions, bool) or completed_sessions < 0:
        raise ValueError("completed_sessions must be a non-negative int")
    return min(5, 1 + completed_sessions // 7)


def session_plan(completed_sessions=0, minutes=MAX_MINUTES, north_star=""):
    """One session: handwriting, reading, one question. Rest is planned."""
    if not isinstance(minutes, int) or isinstance(minutes, bool) \
            or not 5 <= minutes <= MAX_MINUTES:
        raise ValueError("minutes must be an int between 5 and 30")
    lv = level(completed_sessions)
    write = max(1, minutes // 3)
    read = max(1, minutes // 3)
    question = minutes - write - read
    return {
        "level": lv,
        "minutes": minutes,
        "blocks": [
            {"kind": "handwriting", "minutes": write,
             "note": "Pen and paper; slow is the point."},
            {"kind": "reading", "minutes": read,
             "note": "One hard thing, finished beats skimmed."},
            {"kind": "one_question", "minutes": question,
             "note": "Stay with a single question; depth over breadth."},
        ],
        "north_star": ("" if north_star is None else str(north_star)).strip()[:200],
        "flow_guard": "Phone away, one tab, timer visible.",
        "craftsman_note": "Make or mend one small thing with your hands.",
        "fuel_note": "Use your own routine for food and drink; "
                     "this planner gives no nutrition advice.",
        "disclaimer": DISCLAIMER,
    }


def timer_state(started_epoch, now_epoch, minutes=MAX_MINUTES):
    """Pure timer math; the app renders it, no polling loop lives here."""
    for v in (started_epoch, now_epoch):
        if not isinstance(v, (int, float)) or isinstance(v, bool) \
                or not math.isfinite(v):
            raise ValueError("epochs must be finite numbers")
    if not isinstance(minutes, int) or not 5 <= minutes <= MAX_MINUTES:
        raise ValueError("minutes must be an int between 5 and 30")
    elapsed = max(0.0, float(now_epoch) - float(started_epoch))
    total = minutes * 60
    return {"elapsed_s": int(elapsed), "remaining_s": max(0, total - int(elapsed)),
            "done": elapsed >= total,
            "fraction": min(1.0, elapsed / total)}


def streak(completed_days, today):
    """Consecutive days ending today or yesterday (today may be pending)."""
    if completed_days is not None and not hasattr(completed_days, "__iter__"):
        raise ValueError("completed_days must be iterable")
    days = set()
    for d in completed_days or []:
        if isinstance(d, datetime):
            days.add(d.date())
        elif isinstance(d, date):
            days.add(d)
    if not isinstance(today, date):
        raise ValueError("today must be a date")
    cursor = today if today in days else today - timedelta(days=1)
    count = 0
    while cursor in days:
        count += 1
        cursor -= timedelta(days=1)
    return count


def media_diet(feed_minutes, budget_minutes=30):
    """Compare self-reported feed time with the user's own budget."""
    for v in (feed_minutes, budget_minutes):
        if not isinstance(v, (int, float)) or isinstance(v, bool) \
                or not math.isfinite(v) or v < 0:
            raise ValueError("minutes must be finite non-negative numbers")
    over = max(0, feed_minutes - budget_minutes)
    return {"within_budget": over == 0, "over_by": over,
            "swap": "Trade the overage for reading or handwriting."
                    if over else "Within your own budget."}


def rest_guard(hour, consecutive_days, slept_hours=None):
    """Suggest rest instead of a session when the day says so.

    A nudge, never a diagnosis: late hour, a long unbroken run, or a
    short night the user logged themselves.
    """
    if not isinstance(hour, int) or isinstance(hour, bool) \
            or not 0 <= hour <= 23:
        raise ValueError("hour must be an int 0-23")
    if not isinstance(consecutive_days, int) \
            or isinstance(consecutive_days, bool) or consecutive_days < 0:
        raise ValueError("consecutive_days must be a non-negative int")
    reasons = []
    if hour >= 22 or hour < 5:
        reasons.append("late hour: sleep protects tomorrow's session")
    if consecutive_days >= 6:
        reasons.append("six days in a row: plan a rest day")
    if slept_hours is not None:
        if not isinstance(slept_hours, (int, float)) \
                or isinstance(slept_hours, bool) \
                or not math.isfinite(slept_hours) or slept_hours < 0:
            raise ValueError("slept_hours must be a non-negative number")
        if slept_hours < 6:
            reasons.append("short night logged: keep today light")
    return {"rest": bool(reasons), "reasons": reasons,
            "disclaimer": DISCLAIMER}
