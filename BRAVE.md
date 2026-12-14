# Brave study — Shields, farbling, Playlist, Speedreader, Leo (Dec 13, 2026)

Kelvin: study brave/brave-browser extensively. Mechanisms only, original
implementation, no Brave/Chromium code copied. Rejected up front: YouTube
ad-block/background bypass, stream extraction, crypto/Rewards/BAT, fake or
paid VPN, copied filter-list scriptlets aimed at defeating a service's ads.

## What Brave actually teaches

1. **Shields = layered blocking in the network stack, not an extension.**
   Native Rust engine (adblock-rust) matches every request against filter
   lists (EasyList/EasyPrivacy/uBO/Brave lists): network rules block the
   request, cosmetic rules hide leftover page elements, scriptlets
   neutralize page scripts, CNAME decloaking unmasks trackers hiding behind
   first-party subdomains, `$removeparam` strips tracking parameters.
   Standard vs Aggressive trades compatibility vs first-party blocking;
   per-site panel shows counts and lets the user override. Lesson for us:
   our webviews/embeds get (a) a small, curated, versioned blocklist of
   tracker domains applied at request level where the platform allows,
   (b) tracking-parameter stripping on links we open/share, (c) per-source
   counts shown honestly ("3 trackers blocked"), (d) one-tap per-site
   override when something breaks. NOT: shipping EasyList to strip ads from
   YouTube or any service we embed — that is the bypass line. Blocking
   trackers around our own content and in general browsing surfaces we
   control is legitimate; defeating an embedded player's ads is not.
2. **Farbling: randomize, don't just block.** Fingerprint signals (canvas,
   WebGL, Web Audio, fonts, language list, hardware hints) get tiny
   deterministic noise seeded per-session + per-site, so the same site sees
   a consistent value within a session but different sites/sessions cannot
   link. Names that can't be noised (GPU strings) are made generic.
   Honest limit: best-effort, raises tracker cost, IP/login still identify.
   Lesson: our apps should expose the minimum device signals to any
   embedded third party, partition storage per source, and never send
   stable device IDs in requests/analytics (we ship none). Full farbling
   needs browser-engine control we don't have in WebView2/Android WebView —
   queue only the parts we control: generic UA where allowed, no canvas/
   font probing by our own code, partitioned embed storage.
3. **Private windows + Tor: honest tiers.** Private = no local history/
   storage after close, network still sees you. Tor window = IP hidden via
   3 relays, slow, sites may block, explicitly NOT Tor Browser (missing
   most of its protections), desktop only. Lesson: label privacy modes by
   what they actually do. Our equivalent: private reading/listening session
   (no history, no resume point, no sync) in AnFBooks/AnFSpanish, clearly
   "on this device only" — never marketed as anonymity.
4. **VPN is a paid product, not a toggle.** Brave Firewall + VPN is
   $9.99/mo, system-wide, audited no-logs, partner-run. Free browser ≠ free
   VPN. Confirms Firefox-study verdict: detect/display Kelvin's own VPN,
   never fake, never upsell. No change to queue.
5. **Playlist: queue + background + lockscreen, with a catch.** iOS
   Playlist collects media from pages into one queue, background/lockscreen/
   PiP playback, speed, sleep timer, reorder. Catch: it works by caching/
   downloading the media file itself, ad-free — for YouTube that is exactly
   the extraction/background bypass we reject, and Brave itself removed
   user-controlled offline saving on iOS in 2026 (cache only). Take the
   UX, not the mechanism: one queue across sources we may play (owned/CC/
   local/legal catalog), reorder, sleep timer, speed, resume, lockscreen
   via MediaSession (already queued from Firefox study). YouTube items stay
   visible embeds in queue order, ads intact, no background.
6. **Speedreader: clean before render.** Classifier decides a page is an
   article, then extracts readable subset BEFORE fetching scripts/CSS/
   non-core images — saves bandwidth/RAM, removes trackers by never
   loading them. Lesson for AnFBooks: import-from-URL should fetch HTML
   once, extract article text/images locally, never execute page JS, show
   source + date, keep original link. Same for AnFSpanish graded reading
   from credible sources (licence-checked, not scraped wholesale).
7. **Leo + BYOM: bring your own model, direct connection.** Leo chats with
   page/PDF context; BYOM points it at a local endpoint (Ollama
   localhost:11434, OpenAI-compatible) — requests go device→endpoint,
   bypassing Brave, no account, history on-device only. Remote BYOM loses
   Brave's privacy guarantees, disclosed. This is AnF's shape already
   (local brain, page/book context). Take: explicit endpoint settings with
   honest labels (Local = never leaves device / Remote = that provider's
   policy), context chips showing exactly what text is sent to the model,
   zero-retention copy only where true. Reject: hosted "free AI" with
   hidden retention, API keys pasted into chat/code (secure entry, BYOK).
8. **Rewards/BAT/crypto: rejected.** Opt-in private ads paying BAT,
   wallet, tipping. Kelvin's model is Ko-fi voluntary tips, ad-free, no
   premium upsell, no spending. Crypto adds volatility, KYC, tax, support
   burden for near-zero gain. Do not queue.
9. **Small things worth stealing (ideas):** per-site Shields panel →
   per-source privacy panel in AnF (what was blocked, what storage, clear
   site data "Shred"); cookie-banner dismissal in own webviews; debounce/
   redirect tracking URLs to canonical; "copy clean link" (strip params);
   vertical tabs/split view → KevoRoom board density, not now; Brave Search
   independent index → no, use existing search, no crawler.

## Allocation (smart, shared core once)

- **Shared core:** tracker-parameter stripper + clean-link, per-source
  storage partition + clear-data, private-session flag, article extractor
  (no-JS), model-endpoint honesty labels + context chips.
- **AnF:** Shields-style panel for embeds/web, BYOM endpoint settings,
  Playlist UX for owned/CC queue. Does not block 0.1.67.
- **AnFBooks:** Speedreader-style import-from-URL, private reading session,
  per-source clear data.
- **AnFSpanish:** private practice session (no history), clean-link share,
  article extractor for licence-checked graded texts only.
- **KevoRoom:** queue/registry only; per-partner data clear ("Shred" a
  partner's stored data) as marketplace/public-rooms hygiene.

## Prompt Pyramid gates (queued slices)

1. Clean-link + tracking-param stripper (shared)
   Outcome: links opened/shared from our apps carry no utm/fbclid/gclid-style
   trackers. Pass/fail: unit tests strip known params, keep functional
   params (video id, page), never break signed/needed params list.
   Research: Brave $removeparam, Firefox query stripping. Interview: none
   needed, default on. Examples: youtube watch?v= kept, &si= dropped.
2. Per-source privacy panel + clear data (AnF first)
   Outcome: Kelvin sees per embed/source: trackers blocked count (where
   measurable, else "not measurable here" honestly), storage used, Clear.
   Pass/fail: screenshot proof desktop+mobile, clear actually empties
   partition, counts never fabricated. Research: Shields panel/Shred.
   Interview: panel placement. Examples: lion panel counts.
3. Private session (AnFBooks + AnFSpanish)
   Outcome: read/practice with no history/resume/sync written. Pass/fail:
   session leaves zero history rows, label says device-only not anonymous,
   exit discards. Research: private window tiers. Interview: none.
   Examples: Brave private window copy honesty.
4. Article import, Speedreader-style (AnFBooks)
   Outcome: paste URL → clean article in library, no page JS executed,
   source/date/link kept. Pass/fail: fixture pages extract title/body/
   images, scripts never run (test), paywalled pages fail honestly not
   bypassed. Research: Speedreader pre-render extraction. Interview:
   keep images? default yes core only. Examples: reader mode.
5. BYOM endpoint honesty + context chips (AnF, post-0.1.67)
   Outcome: model endpoint settings labelled Local/Remote with true
   privacy copy; chat shows context chips of what's sent. Pass/fail:
   local endpoint traffic loopback only (test), remote shows provider
   warning, chips match payload. Research: Leo BYOM. Interview: which
   endpoints Kelvin uses. Examples: Ollama localhost.
6. Playlist UX for owned/CC queue (AnF, builds on Firefox queue)
   Outcome: one reorderable queue, sleep timer, speed, resume across
   owned/CC/local items; YouTube items visible embed only. Pass/fail:
   queue persists, timer stops, no background YouTube. Research: Brave
   Playlist UX minus extraction. Interview: sleep timer defaults.
   Examples: Playlist reorder/lockscreen.

Rejected: YouTube ad-block/background/extraction, Rewards/BAT/crypto
wallet, paid/fake VPN, Tor window clone, farbling engine (no engine
control), copied Brave code/filter scriptlets.
