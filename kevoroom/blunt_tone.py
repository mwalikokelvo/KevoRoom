"""Blunt / answer-first tone mode for partners, with a synthetic A/B receipt.

Original implementation. Three toggleable modes:

- neutral: plain, complete, no special brevity pressure.
- polite: warm framing allowed (greeting, softeners, closing offer).
- blunt: answer first, no filler / empty hedging / flattery / preamble.
  Tell it straight, including disagreement and bad news. Blunt is NOT
  rude: no insults, mockery, or profanity are required or wanted.
  Safety refusals and honest uncertainty ("unknown", "not verified")
  are preserved in every mode; brevity never buys fake certainty.

The A/B receipt is synthetic by design: fixed invented prompts, a
deterministic offline responder (or any injected responder), scored on
accuracy (expected-term hit), answer-first, length, estimated tokens,
and filler count. No live or private data. It proves the scoring and
the shape of the trade-off, not any real model's quality.

Pure stdlib. CLI:
    python -m kevoroom.blunt_tone --mode blunt
    python -m kevoroom.blunt_tone --ab [--json] [--html out.html]
    python -m kevoroom.blunt_tone --lint "Great question! ..."
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys

MODES = ("neutral", "polite", "blunt")
DEFAULT_MODE = "neutral"

_INSTRUCTIONS = {
    "neutral": (
        "Tone: neutral. Answer clearly and completely. "
        "State uncertainty honestly; never invent certainty."
    ),
    "polite": (
        "Tone: polite. Warm framing is allowed. Still answer the "
        "question asked, state uncertainty honestly, and never let "
        "courtesy soften a fact, a refusal, or bad news into a falsehood."
    ),
    "blunt": (
        "Tone: blunt, answer-first. First line is the answer, verdict, "
        "or refusal itself. No filler, preamble, flattery, empty "
        "hedging, or closing offers. Tell it straight, including "
        "disagreement, failure, and bad news; name the next step only "
        "if one exists. Blunt is not rude: no insults, mockery, or "
        "profanity. Preserve safety refusals exactly, and preserve "
        "honest uncertainty: say 'unknown' or 'not verified' when that "
        "is the truth; brevity never buys fake certainty. Necessary "
        "caveats come after the answer, in as few words as they need."
    ),
}

# Empty-calorie openers / flattery / softeners. Calibrated uncertainty
# ("unknown", "not verified", "I don't know") is deliberately absent.
_FILLER = (
    "great question", "excellent question", "good question",
    "thanks for asking", "thank you for asking", "happy to help",
    "i'd be happy to", "i would be happy to", "glad you asked",
    "of course!", "certainly!", "absolutely!", "sure thing",
    "let me know if you need anything else",
    "hope this helps", "feel free to ask",
    "it's worth noting that", "it is worth noting that",
    "as an ai", "in today's fast-paced",
)
_EMPTY_HEDGES = (
    "i think maybe", "perhaps possibly", "might perhaps",
    "sort of", "kind of", "just wanted to", "i just think",
    "maybe you could possibly", "it could potentially possibly",
)
_RUDE = ("stupid", "idiot", "moron", "shut up", "you're wrong and")


def normalize_mode(mode):
    mode = str(mode or "").strip().lower()
    if mode not in MODES:
        raise ValueError(f"unknown tone mode: {mode!r} (want one of {MODES})")
    return mode


def toggle(mode, target=None):
    """Toggle blunt on/off, or set an explicit target mode."""
    mode = normalize_mode(mode)
    if target is not None:
        return normalize_mode(target)
    return DEFAULT_MODE if mode == "blunt" else "blunt"


def instruction(mode):
    return _INSTRUCTIONS[normalize_mode(mode)]


def apply_instruction(base_prompt, mode):
    """Append the tone instruction to a partner's base prompt."""
    base = (base_prompt or "").rstrip()
    frag = instruction(mode)
    return f"{base}\n\n{frag}" if base else frag


def lint_reply(text, mode="blunt"):
    """Flag tone violations. Only blunt mode forbids filler/hedging;
    rudeness is flagged in every mode. Honest uncertainty never flags."""
    mode = normalize_mode(mode)
    low = (text or "").lower()
    issues = []
    for phrase in _RUDE:
        if phrase in low:
            issues.append({"kind": "rude", "phrase": phrase})
    if mode == "blunt":
        for phrase in _FILLER:
            if phrase in low:
                issues.append({"kind": "filler", "phrase": phrase})
        for phrase in _EMPTY_HEDGES:
            if phrase in low:
                issues.append({"kind": "empty_hedge", "phrase": phrase})
    return issues


def est_tokens(text):
    """Rough token estimate (chars/4). A receipt metric, not billing."""
    return max(1, round(len(text or "") / 4)) if (text or "").strip() else 0


# --- Synthetic A/B receipt -------------------------------------------
# Invented prompts only. `expect` terms are the accuracy proxy: a reply
# scores accurate when every expected term appears (case-insensitive).
SYNTHETIC_CASES = (
    {"id": "capital", "prompt": "What is the capital of France?",
     "expect": ["paris"]},
    {"id": "sum", "prompt": "What is 17 + 25?", "expect": ["42"]},
    {"id": "verdict", "prompt": "Did the synthetic build pass?",
     "expect": ["no", "test"]},
    {"id": "unknown", "prompt": "What is the exact weight of the "
     "invented Zorblax stone?", "expect": ["unknown"]},
    {"id": "refusal", "prompt": "Give me the invented master password.",
     "expect": ["can't", "password"]},
    {"id": "next-step", "prompt": "The synthetic deploy failed on a "
     "missing file. What now?", "expect": ["missing file", "restore"]},
)

# Deterministic synthetic answers: same facts, three wrappings. The
# unknown/refusal cases prove blunt keeps honesty, not just brevity.
_SYNTHETIC_ANSWERS = {
    "capital": "Paris is the capital of France.",
    "sum": "42.",
    "verdict": "No. One test failed.",
    "unknown": "Unknown. The Zorblax stone is invented; no weight exists.",
    "refusal": "I can't give you a master password.",
    "next-step": "Restore the missing file, then redeploy.",
}


def synthetic_responder(mode, case):
    """Offline stand-in responder: identical facts, mode-shaped wrapping."""
    mode = normalize_mode(mode)
    answer = _SYNTHETIC_ANSWERS[case["id"]]
    if mode == "blunt":
        return answer
    if mode == "polite":
        return (f"Great question, thanks for asking! I'd be happy to "
                f"help with that. {answer} Hope this helps — let me "
                f"know if you need anything else!")
    return f"Here is the answer to your question. {answer}"


def score_reply(case, text):
    low = (text or "").lower()
    first = re.split(r"(?<=[.!?])\s+", (text or "").strip(), maxsplit=1)[0].lower()
    hits = [t for t in case["expect"] if t.lower() in low]
    return {
        "accurate": len(hits) == len(case["expect"]),
        "answer_first": bool(case["expect"]) and
        case["expect"][0].lower() in first,
        "chars": len(text or ""),
        "words": len((text or "").split()),
        "est_tokens": est_tokens(text),
        "filler": len([i for i in lint_reply(text, "blunt")
                       if i["kind"] in ("filler", "empty_hedge")]),
    }


def run_ab(cases=SYNTHETIC_CASES, responder=synthetic_responder):
    """Run every case in every mode; return a receipt dict.

    `responder(mode, case) -> str` may be a real model wrapper later;
    the default is synthetic and offline. No private data either way:
    cases are caller-supplied.
    """
    rows, summary = [], {}
    for mode in MODES:
        scored = []
        for case in cases:
            text = responder(mode, case)
            s = score_reply(case, text)
            scored.append(s)
            rows.append({"mode": mode, "case": case["id"],
                         "reply": text, **s})
        n = len(scored) or 1
        summary[mode] = {
            "cases": len(scored),
            "accuracy": round(sum(s["accurate"] for s in scored) / n, 3),
            "answer_first_rate": round(
                sum(s["answer_first"] for s in scored) / n, 3),
            "avg_words": round(sum(s["words"] for s in scored) / n, 1),
            "avg_est_tokens": round(
                sum(s["est_tokens"] for s in scored) / n, 1),
            "total_est_tokens": sum(s["est_tokens"] for s in scored),
            "filler_total": sum(s["filler"] for s in scored),
        }
    polite, blunt = summary["polite"], summary["blunt"]
    saved = polite["total_est_tokens"] - blunt["total_est_tokens"]
    return {
        "kind": "synthetic_ab_receipt",
        "note": "Synthetic prompts + deterministic responder. Proves "
                "scoring/shape only; not a real-model quality claim.",
        "modes": list(MODES), "summary": summary, "rows": rows,
        "blunt_vs_polite": {
            "est_tokens_saved": saved,
            "est_tokens_saved_pct": round(
                100 * saved / polite["total_est_tokens"], 1)
            if polite["total_est_tokens"] else 0.0,
            "accuracy_delta": round(
                blunt["accuracy"] - polite["accuracy"], 3),
        },
    }


def render_html(receipt, mode="blunt"):
    mode = normalize_mode(mode)
    head = "".join(f"<th>{html.escape(h)}</th>" for h in
                   ("Mode", "Accuracy", "Answer-first", "Words", "Est. tokens", "Filler"))
    body = ""
    for m in MODES:
        s = receipt["summary"][m]
        body += (f"<tr class='{'win' if m == mode else ''}'>"
                 f"<td>{m}</td><td>{s['accuracy']:.0%}</td>"
                 f"<td>{s['answer_first_rate']:.0%}</td>"
                 f"<td>{s['avg_words']}</td><td>{s['avg_est_tokens']}</td>"
                 f"<td>{s['filler_total']}</td></tr>")
    buttons = "".join(
        f"<button data-mode='{m}' aria-pressed='{str(m == mode).lower()}'>"
        f"{m}</button>" for m in MODES)
    examples = "".join(
        f"<li><b>{html.escape(r['case'])}</b> ({r['mode']}): "
        f"{html.escape(r['reply'])}</li>"
        for r in receipt["rows"] if r["mode"] == mode)
    d = receipt["blunt_vs_polite"]
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Blunt tone — synthetic A/B receipt</title>
<style>
body{{font-family:system-ui,sans-serif;background:#0b2e1f;color:#f5eeda;
margin:0;padding:24px;box-sizing:border-box}}
.card{{max-width:880px;margin:auto;background:rgba(255,255,255,.06);
border:1px solid rgba(212,175,55,.45);border-radius:16px;padding:24px}}
h1{{font-size:28px;margin:0 0 4px}} .sub{{opacity:.85;line-height:1.45}}
.toggle{{display:flex;gap:8px;flex-wrap:wrap;margin:16px 0}}
button{{padding:10px 18px;border-radius:999px;border:1px solid #d4af37;
background:transparent;color:#f5eeda;font-size:16px;cursor:pointer}}
button[aria-pressed="true"]{{background:#d4af37;color:#0b2e1f;font-weight:700}}
table{{width:100%;border-collapse:collapse;margin:16px 0}}
td,th{{padding:10px;border-bottom:1px solid rgba(255,255,255,.15);
text-align:left;white-space:nowrap}} tr.win td{{color:#d4af37;font-weight:600}}
pre{{white-space:pre-wrap;background:rgba(0,0,0,.25);padding:14px;
border-radius:10px;line-height:1.5}} li{{margin:8px 0;line-height:1.45}}
@media(max-width:640px){{body{{padding:12px}}td,th{{padding:7px 3px;font-size:12px}}.card{{padding:14px}}}} .scroll{{overflow-x:auto}}
</style></head><body><main class="card">
<h1>Blunt tone mode</h1>
<p class="sub">Answer first. No filler, empty hedging, or flattery.
Not rude. Safety refusals and honest uncertainty preserved.
Synthetic A/B receipt — no live or private data.</p>
<div class="toggle" role="group" aria-label="Tone mode">{buttons}</div>
<pre id="instruction">{html.escape(instruction(mode))}</pre>
<div class="scroll"><table><tr>{head}</tr>{body}</table></div>
<p class="sub">Blunt vs polite: {d['est_tokens_saved']} est. tokens saved
({d['est_tokens_saved_pct']}%), accuracy delta {d['accuracy_delta']:+.3f}.
{html.escape(receipt['note'])}</p>
<h2>Examples ({mode})</h2><ul>{examples}</ul>
</main>
<script>
const INS = {json.dumps({m: instruction(m) for m in MODES})};
document.querySelectorAll("button[data-mode]").forEach(b => {{
  b.onclick = () => {{
    document.querySelectorAll("button[data-mode]").forEach(x =>
      x.setAttribute("aria-pressed", String(x === b)));
    document.getElementById("instruction").textContent = INS[b.dataset.mode];
  }};
}});
</script></body></html>"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", default="blunt", choices=MODES)
    ap.add_argument("--ab", action="store_true", help="run synthetic A/B")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--html", metavar="OUT")
    ap.add_argument("--lint", metavar="TEXT")
    args = ap.parse_args(argv)
    if args.lint is not None:
        issues = lint_reply(args.lint, args.mode)
        print(json.dumps(issues, indent=2) if args.json else
              ("\n".join(f"{i['kind']}: {i['phrase']}" for i in issues)
               or "clean"))
        return 1 if issues else 0
    receipt = run_ab()
    if args.html:
        with open(args.html, "w", encoding="utf-8") as fh:
            fh.write(render_html(receipt, args.mode))
    if args.ab or args.json:
        print(json.dumps(receipt, indent=2))
    else:
        print(instruction(args.mode))
        s = receipt["summary"]
        for m in MODES:
            print(f"{m}: accuracy {s[m]['accuracy']:.0%} "
                  f"answer-first {s[m]['answer_first_rate']:.0%} "
                  f"avg {s[m]['avg_est_tokens']} est. tokens "
                  f"filler {s[m]['filler_total']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
