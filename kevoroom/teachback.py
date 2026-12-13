"""Teach-back mode: user teaches, the app is the student.

Fluency illusion (Kelvin video, Dec 13 2026): AI practice tests feel
familiar, but recognition is not production. So the user explains the
material in their own words; we keep asking about what is vague,
incomplete or missing until the explanation is clear, then list the
gaps honestly. Deterministic and local: no model, no upload, works
offline on the source text the user pasted from their own notes,
chapter or reading. Shared core; each app ships only its slice
(AnF study notes, AnFBooks after a chapter, AnFSpanish in Spanish).
"""
import re
from collections import Counter

STOP = set("""the a an and or but if then else of at by for with about into
through after over between out against during without before under around
among is are was were be been being have has had do does did will would
shall should can could may might must this that these those i you he she
it we they them his her its our their my your me him us as to in on not
no so very just also than too more most other some such only own same
el la los las un una unos unas de del al en y o pero si con por para que
es son era fue ser estar como más muy ya no se su sus mi tu lo le les
""".split())

VAGUE = ("stuff", "things", "something", "somehow", "etc", "basically",
         "kind of", "sort of", "you know", "whatever", "cosas", "algo así")
HOMEWORK = re.compile(
    r"\b(write|do|finish|complete|answer|draft|solve|compose|haz|escribe|"
    r"resuelve)\b.{0,40}\b(essay|homework|assignment|paper|exam|"
    r"test answers?|tarea|ensayo|examen)\b|"
    r"\b(write|haz|escribe)\b.{0,30}\b(for me|por mí)\b", re.I | re.S)
SPANISH = set("el la los las de en y que es un una con por para como más "
              "pero se su al del lo también porque cuando muy".split())
MODES = ("anf", "anfbooks", "anfspanish")
MAX_SOURCE = 20000


def _words(text):
    return re.findall(r"[a-záéíóúñü][a-záéíóúñü'-]{2,}", (text or "").lower())


def concepts(source, limit=8):
    """Key terms of the source: frequent content words, order-stable."""
    counts = Counter(w for w in _words(source) if w not in STOP)
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [w for w, _ in ranked[:limit]]


def _check_source(source):
    if not isinstance(source, str) or not source.strip():
        raise ValueError("paste your notes/chapter text first")
    if len(source) > MAX_SOURCE:
        raise ValueError("source too long; paste one section at a time")


def start(source, mode="anf"):
    _check_source(source)
    if mode not in MODES:
        raise ValueError("mode must be one of " + ", ".join(MODES))
    found = concepts(source)
    if len(found) < 3:
        raise ValueError("not enough material to teach back yet")
    if mode == "anfspanish":
        prompt = ("Enséñame este material en español, con tus propias "
                  "palabras. Si algo queda vago o incompleto, te seguiré "
                  "preguntando hasta que lo expliques claramente.")
    elif mode == "anfbooks":
        prompt = ("Teach me this chapter as if I have not read it. If "
                  "anything is vague or missing, I will keep asking "
                  "until you can explain it clearly.")
    else:
        prompt = ("Teach me this material in your own words. If anything "
                  "is vague, incomplete or wrong, I will keep asking "
                  "until you explain it clearly.")
    return {"mode": mode, "prompt": prompt, "concepts": found,
            "role": "you teach, I am the student"}


def check(source, explanation, mode="anf"):
    """Score one explanation round. Honest: coverage, not correctness."""
    _check_source(source)
    if mode not in MODES:
        raise ValueError("mode must be one of " + ", ".join(MODES))
    text = explanation.strip() if isinstance(explanation, str) else ""
    if HOMEWORK.search(text):
        return {"refused_homework": True, "done": False,
                "reply": "I won't write it for you — teach it to me "
                         "instead, and the gaps will show themselves.",
                "gaps": [], "questions": ["What is the first idea, in "
                                           "your own words?"],
                "confidence": 0,
                "confidence_note": "no teaching yet"}
    wanted = concepts(source)
    if len(wanted) < 3:
        raise ValueError("not enough material to teach back yet")
    said = set(_words(text))
    covered = [c for c in wanted if c in said]
    missing = [c for c in wanted if c not in said]
    vague = [v for v in VAGUE if re.search(r"\b" + re.escape(v) + r"\b", text.lower())]
    words = len(_words(text))
    questions = []
    for c in missing[:3]:
        questions.append(("¿Y qué pasa con «%s»? Explícamelo." % c)
                         if mode == "anfspanish" else
                         "What about '%s'? Explain that part to me." % c)
    if vague:
        questions.append("You said '%s' — say it plainly, no filler."
                         % vague[0])
    if words < 25:
        questions.append("That was short. Teach it like I know nothing: "
                         "what, why, and an example.")
    spanish_ratio = None
    if mode == "anfspanish":
        allw = re.findall(r"[a-záéíóúñü]+", text.lower())
        hits = sum(1 for w in allw if w in SPANISH)
        spanish_ratio = round(hits / max(len(allw), 1), 2)
        if spanish_ratio < 0.25:
            questions.append("En español, por favor — inténtalo otra vez.")
    def grams(t):
        w = _words(t)
        return set(zip(w, w[1:], w[2:], w[3:]))
    eg, sg = grams(text), grams(source)
    overlap = len(eg & sg) / len(eg) if eg else 0
    copied = overlap > 0.35
    if copied:
        questions.insert(0, "That is the material copied back, not "
                            "taught. Close it and explain in your own words.")
    allw2 = re.findall(r"[a-záéíóúñü]+", text.lower())
    stop_share = (sum(1 for w in allw2 if w in STOP) / len(allw2)
                  if allw2 else 0)
    uniq = len(set(allw2)) / len(allw2) if allw2 else 0
    salad = stop_share < 0.15 or uniq < 0.5
    if salad and not copied:
        questions.insert(0, "That is a list of words, not teaching. "
                            "Explain it in full sentences, like I know "
                            "nothing.")
    coverage = len(covered) / len(wanted) if wanted else 0
    done = coverage >= 0.75 and not vague and not copied and not salad and words >= 25 and (
        spanish_ratio is None or spanish_ratio >= 0.25)
    return {
        "refused_homework": False, "done": done,
        "covered": covered, "gaps": missing, "vague": vague,
        "questions": [] if done else questions,
        # Honest confidence: how much of the material you produced,
        # not a grade and not proof it is correct.
        "confidence": round(coverage, 2),
        "confidence_note": "share of key ideas you explained unaided; "
                           "recognition is not production",
        "spanish_ratio": spanish_ratio, "copied_overlap": round(overlap, 2),
        "reply": ("Clear coverage in your own words. Correctness is "
                  "still yours to check against the material."
                  if done else "Keep teaching — I still have questions."),
    }
