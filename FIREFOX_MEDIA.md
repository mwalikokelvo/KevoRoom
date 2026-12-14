# Firefox-media study — seamless songs, no trackers, honest VPN (Dec 13, 2026)

User wants: songs that flow like SmartTube/Brave feel, no trackers, VPN,
no ads. Original wording, ideas only. No Firefox code copied (MPL), no
SmartTube extraction, no YouTube ad-block/background bypass. Seamless
applies to media we may play: owned/licensed/CC files, local library,
legal catalogs, visible embeds with ads intact.

## What Firefox actually teaches (mechanisms, not code)

1. **MediaSession is the system-controls contract.** Since Firefox 82 the
   page can publish title/artist/album/artwork, register handlers
   (play/pause/previous/next/seek), report playback state and position
   state; the OS then drives media keys, lock-screen and headset controls.
   Lesson: one small adapter per player, metadata + handlers + position,
   cleaned up on stop so stale controls never linger.
2. **Picture-in-picture is a floating mini-player, not background audio.**
   A visible, movable, dismissible small window keeps video watchable
   while doing something else. For audio-only, the equivalent is a mini
   pill/island inside the app. PiP must stay visible and user-dismissible;
   hiding a player to fake background playback is the rejected pattern.
3. **Gapless is buffering discipline.** Media Source Extensions let a
   player append the next segment before the current one ends, with
   append windows / timestamp offsets trimming encoder padding so tracks
   join without a hole. WebAudio can schedule sample-accurate joins and
   crossfades, but decoding whole tracks into RAM is heavy on the user's
   8 GB laptop. Ponytail answer: dual-slot prebuffer — one element plays,
   a second quietly loads the next track; hand over on `ended`, or overlap
   briefly for an optional crossfade. No full decode, bounded memory.
4. **Tracker protection is layered.** Enhanced Tracking Protection blocks
   known trackers at the network layer; Total Cookie Protection partitions
   site storage so one site cannot read another's cookies; containers
   isolate identities. Our translation: our own playback ships zero
   third-party trackers/analytics, per-app/per-source partitioned storage,
   no cross-app identifiers, and any embedded third-party player is
   isolated (sandboxed frame, no storage access to our library).
5. **VPN is an OS/network fact, not an app feature we can fake.** Firefox's
   built-in VPN is a paid, region-rolled-out service. A free app claiming
   "VPN protection" without a real tunnel is dishonest. Our apps may only
   *detect and display* whether the user's own VPN appears active (system
   interface/route signals where the platform exposes them) and say
   plainly "your VPN" vs "no VPN detected" vs "cannot tell". Never claim
   protection we do not provide; never route media through mystery relays.
6. **Autoplay needs a gesture.** Browsers block sound before user
   interaction; restore-on-launch must come back paused, one tap to resume.
   Audio focus/ducking: when another app/call takes focus, pause or duck
   and resume only where the platform and user intent allow — never fight
   the OS, never double-play (one player wins, others suspend).
7. **Network resilience is retry + resume, not hope.** On stall/error:
   bounded retry with backoff, resume from saved position, range requests
   where the source supports them, honest buffering state in the UI, and
   a clear error after the budget is spent. Prefetch failure is silent
   (re-resolve on play); playing-track failure is visible.

## Audit of current playback (GitHub API, Dec 13, 2026; no clones)

### AnF — already most of the way there
- MediaSession: YES in Music Hub (`windows/src/workspace/music-hub.ts`)
  and Audio Studio (`audio-studio.ts`): metadata + artwork, handlers for
  play/pause/previous/next/seek-back/seek-forward/seek-to, playbackState,
  handlers cleared on stop/suspend. GAP: no `setPositionState`, so OS
  scrubbers lack duration/position/rate.
- Prebuffer next: YES — standby `Audio` element (`preload='auto'`) warms
  the next stream; freshness-checked before trust; silent failure.
- Gapless/crossfade: crossfade YES (standby starts under fade-out, hands
  over at reached position, abort/rewind on pause/skip/error; fade chips
  0/2/4/6/8/12s). At fade=0 the join is `ended` → step with prefetched
  source: near-gapless, but encoder padding is not trimmed and no MSE/
  WebAudio sample-accurate join. Do not claim true gapless yet.
- Resume: YES — current track + position + queue/shuffle/repeat/volume/
  speed persisted; per-track listening positions; reload restores paused
  (no autoplay). Podcast episode positions too.
- Media keys: via MediaSession handlers + in-app keyboard shortcuts.
  Native lock-screen/background behaviour UNVERIFIED on device
  (`docs/MUSIC-HUB.md` says so plainly).
- Mini-player/PiP: island mini pill outside the Music tab (hover/click
  expands, clear button) YES; true PiP floating window NO (Spotube
  adapter explicitly disables floating mini-player window).
- Retry: partial — CORS-drop reload retry and remote-blob fallback on
  play failure, buffering/error states; NO bounded backoff, no mid-stream
  stall recovery, no range-resume. Radio (MSE) excluded from reload retry.
- Note: a SponsorBlock timestamp check exists in the timeupdate path.
  This study does not expand segment-skipping/ad bypass; queue below
  must not extend it. Flagged for the user's awareness only.

### AnFBooks — strong narration, thin system controls
- MediaSession (web): NO — none in `outputs/ThingsBook/app.js`,
  `reader.js`, `index.html`. Android: native `ListeningService` with
  MediaSession play/pause/stop + private notification (deliberately no
  book title/text), but position unknown, seek is a no-op, no
  previous/next passage actions.
- Prebuffer next: YES for narration — prepared queue for upcoming chunks
  plus Piper scheduler lookahead/cache, so chunk turns do not wait on
  synthesis. First audio waits for one synthesis, not three.
- Resume: YES — listening checkpoint (location/paragraph/chunk/character/
  audio seconds) and reading progress; resume maps offsets across
  cleaned/spoken text.
- Media keys: Android service handles media buttons for play/pause/stop;
  desktop/web none.
- Mini-player/PiP: none found in reader. The smaller/dismiss/auto-minimize
  island was requested separately — this queue references it, does not
  duplicate it.
- Gapless/crossfade: chunk-to-chunk prepared audio (seamless narration
  intent); sleep-timer fade only; no crossfade (not wanted for books).
- Retry: waiting/stalled surfaces "preparing" state, synthesis deadlines;
  mostly local TTS so network retry is a minor path (catalog/voice-pack
  downloads are the network surface).

## Allocation verdicts (smart allocation, every app judged)

- **Shared core (built once, slices shipped):** seamless-playback core —
  dual-slot prebuffer contract, MediaSession adapter (metadata/handlers/
  position state/cleanup), resume-position store shape, bounded
  retry/backoff + range-resume, one-player-wins focus rule.
- **AnF slice:** adopt core in Music Hub (add setPositionState, stall
  recovery with backoff + resume, honest gapless label until padding-trim
  proven), PiP only for visible own/licensed video, device proof of media
  keys/lock screen. Does not block 0.1.67 gate.
- **AnFBooks slice:** island mini-player per separate request (smaller,
  dismiss, auto-minimize) + privacy-safe web MediaSession (generic
  "AnF Books" metadata, no title/text leak, play/pause/prev/next passage)
  + Android position/next-prev where safe.
- **AnFSpanish:** reuse later for listening drills (prebuffer next clip,
  resume) — no queue now, harvest candidate recorded.
- **KevoRoom:** queue/registry only; no player in the coordination room.
- **Tracker-free own playback (shared rule):** zero third-party trackers/
  analytics in playback paths, partitioned storage per app/source,
  embedded players sandboxed away from library data, network calls in
  playback inventoried and justified (lyrics/catalog lookups opt-out
  already exists in AnF; keep it).
- **Honest VPN status (shared, AnF first):** detect-and-display only.
  States: "VPN detected (yours)", "No VPN detected", "Can't tell on this
  device". No tunnel, no relay, no protection claim, no paid upsell.

## Rejected, with reasons

- YouTube ad-blocking, background/audio-only extraction, SmartTube-style
  stream extraction: terms/bypass boundary, already rejected Dec 12–13.
  Visible embed lane with ads intact remains the YouTube answer.
- Copying Firefox (MPL) or Brave/SmartTube code: ideas only, original code.
- Fake/built-in "free VPN" in our apps: dishonest without a real tunnel;
  paid VPN = spending. Detection/display only.
- WebAudio full-decode gapless as default: RAM-heavy on 8 GB under real
  load (residency history); dual-slot prebuffer is the Ponytail core.
  MSE padding-trim is Later, only if a measured gap remains.

## Queued Ponytail slices (Prompt Pyramid gate in registry)

1. Shared seamless-playback core (dual-slot prebuffer, MediaSession +
   media keys, resume, retry/backoff/range-resume).
2. AnF slice (position state, stall recovery, honest gapless, PiP for
   visible own video, device proof).
3. AnFBooks island slice (references separate island request; privacy-safe
   MediaSession + passage prev/next).
4. Tracker-free own playback (inventory + partition + sandbox embeds).
5. Honest VPN status indicator (detect/display, never claim protection).

Interview questions for the user (not blocking queue): crossfade default
seconds? PiP wanted for AnF video or island enough? VPN indicator wanted
in AnF only or all apps? Book title on lock screen or keep private?
Until answered: defaults = fade as-is, island first, AnF first, private.
