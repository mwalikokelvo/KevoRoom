# Three-tier AI shared core — gated design

Status: QUEUED, gated. User direction Dec 15, 2026: keep in mind, bring
it up when ready and an amazing materialized idea. This doc records the
design and the trigger criteria for bringing it up — it is not a build
start, and no keys, installs, or signups are authorized by it.

## Why

Local 4B on an 8.3 GB laptop pages under real load (routine calls
230-566 s, Dec 13 retest); a 35B MoE does not fit at all (smallest
quant 21.27 GB, Dec 15 study). Free cloud tiers exist and the user
already runs FreeLLMAPI + provider keys on the laptop powering Claude
and the Mausbot app as a learning test bench. The opportunity: one
shared assistant core, each app shipping only its slice, cloud as
optional speed — never dependency, never bundled keys.

## The three tiers

1. **Local Kevo (always, free, offline).** Instant commands, wake,
   private data, second-brain. Works with no network and no keys.
   Private data never leaves the device on this tier.
2. **FreeLLMAPI BYO-key cloud (optional).** The user brings their own
   provider keys; each install brings its own or stays local-only.
   Keys are never bundled, committed, synced, or shipped. Bulk/smart
   tasks when the local brain is too slow.
   - **Tier A — private-ok:** Groq, Cerebras, OpenRouter with training
     opt-out ON (Dec 15 study: no training on prompts).
   - **Tier B — public-only:** Gemini free, Mistral free, NVIDIA
     (train on / human-review prompts, or eval-only terms).
   - **Failover never crosses Tier A -> Tier B.** A private prompt
     must never silently land on a training provider. If Tier A is
     exhausted, degrade to local or say so — never reroute across.
   - **Privacy label per provider, shown before first use:**
     "trains on prompts" vs "no training", plus what is sent
     (context chips, extending the queued BYOM honesty labels).
   - Loopback only where a local gateway runs (127.0.0.1, never LAN).
3. **Real Claude (hardest work).** The user's own profile, untouched
   by the free-tier routing. Free tiers never impersonate it; the
   routed-via provider is always named honestly.

Routing rule: deterministic/instant first, local model second, Tier A
cloud third, real Claude for the hardest. Tier by task, never by
tool — every tier keeps full tool reachability for its slice, and
confirm-before-send/order/delete applies on every tier.

## Assistant slices (shared core once, app slice only)

- **AnF:** companion voice/calendar/email actions, heavy reasoning
  handoff; local tier is the default, cloud is escalation.
- **AnFBooks:** ask about this book / passage, explain, summarize
  chapter, quiz from highlights. Book text is the user's private
  library — Tier A or local only, never Tier B.
- **AnFSpanish:** explain this sentence, why this conjugation,
  conversation practice, correct my writing. Learner text is private
  by default — Tier A or local only.
- **KevoRoom:** routing/queue surface — which tier served what, cost/
  latency evidence feeding `.learn`, partner handoff unchanged.

## Hard rules

- Never bundle keys; never ask the user to paste a key anywhere.
- Works fully without cloud; cloud is speed, not dependency.
- Privacy label before first use of any provider; label matches the
  actual payload (chips verified against request).
- No Tier A -> Tier B failover, ever; exhaustion degrades honestly.
- Provider terms are the gate: eval-only / no-production tiers never
  serve shipped-app traffic; terms re-checked at build time.
- Free-tier catalogs churn (models vanish); router treats providers
  as replaceable, pins nothing it cannot swap.
- Confirm-before-send/order/delete and audit log on every tier.

## Trigger criteria — bring it up when ALL hold

Bring this back to the user as a materialized proposal only when:

1. **Test-bench learnings recorded:** the laptop Claude/Mausbot +
   FreeLLMAPI setup has run long enough to name what works, what
   breaks, and which providers the user actually keeps using.
2. **Tier A chain proven:** Groq -> Cerebras -> OpenRouter-opt-out
   chain runs end-to-end on the laptop with failover inside Tier A
   only, loopback-bound, no key exposure.
3. **Latency/quality evidence:** measured numbers vs local 4B on real
   tasks (assistant questions, sentence explanation), not vendor
   claims — including exhaustion behaviour when caps run out.
4. **Terms re-verified** for every Tier A provider at proposal time
   (production use + no-training still true).
5. **A concrete first slice** with Prompt Pyramid gate (outcome,
   check, research, interview, examples) ready to build in one app,
   proving the shared core before spreading to the others.

Until then: queued, not built. Registry entries carry the gates.
