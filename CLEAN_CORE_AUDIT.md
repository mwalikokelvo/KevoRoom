# Clean-core / strangler audit — gated, not started

User direction Dec 15, 2026: keep in mind, tell me when in the best position
to do this for all apps. Do NOT start a rewrite yet. Full rewrite rejected:
hidden behaviours tests do not cover would be lost. Strangler slice-by-slice
behind pass/fail checks; old code deleted only when new passes same checks.

## Audit scope (when triggered)
For each of AnF, AnFBooks, AnFSpanish, KevoRoom:
1. Module map: real modules vs feature pile-ups in shared files.
2. Duplication across apps: tier router, privacy labels, toolbox, OCR,
   dictation, playback, UI tokens — shared core built once, app ships slice.
3. Sprawl hotspots: largest files, most-churned files, dead code,
   duplicate lessons/content generators, stale queue text.
4. Spec pass/fail: vision behaviours as checks (Skydive-like Kevo lanes,
   three tiers, wake, music, ask-book, explain-sentence, hands-free loop)
   before any module moves.
5. Slice order: leaf modules first, core (lanes/tier/tools/memory/UI shell)
   last; one module at a time, green CI + independent review per slice.
6. Least-code deletions: Ponytail — every slice names lines deleted;
   no feature without gate; net code should shrink.

## Trigger criteria — best position (ALL must hold, then tell user)
- Landing current: no staging batch older than a day unlanded in any repo.
- Tests/spec coverage: behaviour checks exist for the module being moved.
- Vision slices stable: Skydive slices 1-3 + three tiers merged, not churning.
- Device proof baseline: current builds verified on real device/laptop,
  so regressions are detectable.
- No release pending: no release tap outstanding / in-flight release PR.
- Queue not exploding: registry queued count stable or falling for a week.

## Until then
Keep building features in clean modules, name duplication when seen,
harvest it here. Audit itself is read-only first: report + slice order
for user approval before any code moves.
