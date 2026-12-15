# CONTEXT — tests/

Parent: `../CONTEXT.md`. Run: `python -m unittest discover -s tests`.
Tests use temp dirs and fake fixtures only — never real secrets, real
names, or the user's data. Negative tests may name forbidden values
(e.g. wildcard bind) to prove rejection; guard exempts tests/ for
that rule only. A test that cannot run says UNVERIFIED, never passes
by silence.
