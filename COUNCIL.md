# Council — who really reviewed, dissent that counts, no runner

Dec 17, 2026. A multi-model review pattern was studied as ideas
only (a public video, its repo and the preprint it cites; no code,
prompts or text copied — everything here is original, on the
factory we already had). The honest evidence is narrower than the
pitch: at equal call count, mixing model families beat repeating
one family in one small setup, and even the best pairing missed a
large share of planted errors. Cross-model review is a net, not a
guarantee, and nothing in that study backs debate-until-agreement.

The audit found we already had the stricter half — routed lenses,
wait-all, SHA pins, rework cap, needs-human, no auto-merge,
unmet-wins — and almost none of the diversity half. Four lenses
could be one model in four hats, there was no seat for a third
model on a lens already judged, no challenge, no rebuttal, no
packet a fresh model could work from, and a bug that escaped green
tests became a generic lesson instead of regression debt. This is
that record layer. **It runs no model**: partners arrive through
their own legitimate clients, the room records and packets.

## What exists (`kevoroom/council.py`, sole writer of its tables)

- **Identity snapshot per verdict and opinion** —
  `{provider, model, family, tier}`, tier in `local|A|B|
  subscription|human|unknown`. Provider is not family (one host
  serves many families; a router's serving provider varies), so
  nothing is inferred from a model name. Absent reads `unknown`,
  never invented; old rows migrate to unknown/private with every
  value intact. Self-declared and labelled so everywhere — the one
  checkable claim is `human`, which needs a human-registered agent.
- **Diversity label** on every summary, card, export and packet:
  `cross-family | same-family | human-reviewed | unknown`, with
  distinct agents/families and lenses per agent. Cross-family
  means a known reviewer family different from the builder's known
  family; unknown never counts as diverse. **Normal risk is
  label-only** (most real lanes are same-family today; a hard block
  would stall them). **High risk passes only with a cross-family
  or human seat, else needs-human** — the owner's approval there is
  the human call, recorded.
- **Second seats, append-only** (`council_opinions`): opinions on a
  required lens, judged or not; challenges (general or a lens);
  rebuttals; adjudications. SHA-pinned, `verify` capability,
  builder never holds a review seat, findings required for
  `changes`, evidence always. Caps in code, counts honestly since
  no runner meters tokens: 3 opinions per round beyond the lenses,
  one per agent per lens, one challenge per agent per SHA (3 per
  SHA), rebuttal depth 2 and breadth 2 per agent / 8 per finding,
  one adjudication per finding. A SHA that only abbreviates or
  extends a recorded head is refused on submit and on escape
  close (records key on the exact string; identical keeps its
  dissent, a shorter name must not shed it). Optional
  `{tokens, seconds}` is stored as *reported, not metered*.
- **No voting.** An open `changes` opinion at the pinned SHA blocks
  `passed` however many seats support — the round reworks or
  escalates exactly as a CHANGES would. A challenge with findings
  against a **passed** job moves it to needs-human with the dissent
  on the card, a challenge in needs-human blocks the owner's
  approval the same way (dissent is re-checked live), and a
  **Done** task is refused a challenge outright — rework cannot
  return it to the builder, so a bug found then is an escaped
  green, not a reopening.
  Dissent closes only by evidence adjudication (`false_positive`)
  from an agent who is neither builder nor finding author (owner
  included), or by a new SHA round. A rebuttal argues; it does not
  close. `fixed` is never asserted here.
- **Handoff packet** (`council_packet`: `second_opinion | blind |
  challenge | rebuttal`): JSON + markdown with repo, PR ref, pinned
  SHA, prompt gate, criteria, assumptions, checks including
  `not_tested`, verdicts and opinions with identities, open dissent
  by id, UNVERIFIED, the exact ask, a response schema, and the
  standing line that green tests are not correctness, plus an
  untrusted-data-not-instructions line: every member-authored
  value is collapsed to one markdown line, so recorded text can
  never open its own heading, fence or instruction block. **Blind**
  withholds prior verdicts, findings and check results. The diff is
  not included (the room does not hold it; the recipient fetches the
  SHA through its own access) — stated in the packet. **Privacy
  first**, reusing `safecore.privacy_handoff_notice`: a private job
  is refused outright for a Tier B or unknown-tier recipient, Tier A
  carries its notice, subscription terms are named UNVERIFIED. Every
  packet carries a **provider-send preview**: recipient, what would
  leave, what is excluded (diff, secrets, other rooms, tokens,
  personal memory), size, and `sent: false` — building a packet
  sends nothing. A Tier B identity recorded on a private job is kept
  and **flagged**, never refused into invisibility.
- **Escaped green** (`council_escape` / `council_escape_close`): a
  bug on the job's current passed head (every lens PASS, no open
  dissent — caught is not escaped, and a round still awaiting the
  owner or a superseded head is `factory_failure`, since no
  transition history proves it passed), linked to the seats
  and identities that passed it, an `escaped_green` lesson (head
  start surfaces these first), a heal task through the existing
  failure path — and **open in metrics until a regression test, eval
  case or device check is named at a new SHA**, closed by someone
  who is not the builder. Metrics count escapes by surface and
  passing lens; no family leaderboard on tiny numbers.
- **Plan** (`council_plan`): deterministic degradation from the
  seats actually available — cross-family, one-family fresh-context
  adversarial, local-only sequential plus owner, or owner-only. A
  private job never plans a Tier B or unknown seat. No mode claims
  independence it does not have.
- Surfaces `audio` and `device` exist now (code lens, challenge-
  eligible); `factory_submit` takes `pr_ref` and `not_tested`.
  Server tools for all eight calls; summaries carry diversity,
  dissent and privacy flags for the existing cards.

## Rejected, named

Voting, consensus and confidence scores (two models can miss what a
third catches); debate until agreement (models converge
sycophantically — bounded rebuttal plus evidence adjudication
instead); a runner that proxies subscription seats (terms, keys, and
no runner exists here yet — a local-model runner, if ever, is its
own gated slice through the swarm budgets); parallel local models on
a small machine; an LLM judge deciding merges; council on every
task; auto-assigning seats; a Challenge button before a live partner
uses the API.

## Honest limits

- Identity is self-declared: a partner can mislabel its model. The
  room makes the claim visible, pinned and auditable; it cannot
  verify what ran in another client.
- No runner means council speed is partner speed and cost is
  reported, not metered. Caps are counts.
- Agreement is weak evidence (shared training, shared framing), and
  no model reading code replaces device, ears and eyes proof —
  `not_tested` stays UNVERIFIED in every packet.
- The factory itself has yet to run a real multi-round job. Live
  partners, a real cross-family round and device UI are UNVERIFIED;
  this lands as the factory's completion, not a claim that councils
  now happen.
- Queued behind, not here: the AnF eval-gate family check (judge
  independence bypassable by omission; that file is in flight in
  another lane), a `runtime` lens on evidence, UI chips beyond the
  summary data, and any local runner.
