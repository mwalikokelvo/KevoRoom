# Blunt tone mode

Toggleable partner tone: `neutral` (default), `polite`, `blunt`.
Module: `kevoroom/blunt_tone.py`. Original implementation.

## Contract

Blunt = answer first, tell it straight:

- First line is the answer, verdict, or refusal itself.
- No filler, preamble, flattery, empty hedging, or closing offers.
- Disagreement, failure, and bad news are stated plainly.
- Blunt is not rude: no insults, mockery, or profanity required or wanted.
- Safety refusals are preserved exactly in every mode.
- Honest uncertainty is preserved: `unknown` / `not verified` when that
  is the truth. Brevity never buys fake certainty. Necessary caveats
  come after the answer.

## Use

```python
from kevoroom.blunt_tone import apply_instruction, toggle, lint_reply

mode = toggle("neutral")            # -> "blunt"; toggle again -> "neutral"
prompt = apply_instruction(base_prompt, mode)
issues = lint_reply(reply, mode)    # filler / empty_hedge / rude flags
```

```bash
python -m kevoroom.blunt_tone --mode blunt
python -m kevoroom.blunt_tone --lint "Great question! ..."   # exit 1 if flagged
python -m kevoroom.blunt_tone --ab --json
python -m kevoroom.blunt_tone --ab --html blunt-tone.html
```

## Synthetic A/B receipt

`run_ab()` scores polite vs blunt vs neutral on fixed invented prompts
(including an unknown-fact case and a refusal case) with a deterministic
offline responder, or any injected `responder(mode, case) -> str`.
Metrics per mode: accuracy (expected-term hit), answer-first rate,
average words, average/total estimated tokens (chars/4), filler count,
plus blunt-vs-polite token saving and accuracy delta.

No live or private data. The receipt proves the scoring and the shape
of the trade-off; it is not a real-model quality claim. Wiring a real
model responder and judging replies on device remain UNVERIFIED until
done and seen.
