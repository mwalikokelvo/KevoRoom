# Skydive vision harvest (Dec 15, 2026)

User vision, in their words: "This has been my vision" — voice-first
computer control. Video: always-listening indicator, calendar by voice,
move events, camera recipe to ingredient list/order, playlist, email
prioritize/open/click link/scroll/map overlay/screenshot attach reply,
snap-to-send, shader code by voice, screen recording attach.
Mechanisms only; original implementation; no code/assets copied.

## Skydive verified live (Dec 15, 2026)

OpenAI Skydive, launched Dec 14, 2026 inside ChatGPT desktop app for
macOS only. Windows "coming soon", no date. Gradual rollout to Pro
100/200/500 ($100/$200/$500/mo) outside EEA/UK/Switzerland and Business
Premium seats ($100/mo annual, $125 monthly) globally. Free/Go/Plus:
no access. No separate fee, but listening and acting spend the shared
weekly allowance with Work/Codex: ~5h/wk Pro 100/Business Premium,
10h Pro 200, 25h Default / 2.7h Fastest Pro 500.
Permissions: Screen Recording (sees whole desktop), Accessibility /
Device Control (click/type), Microphone optional for voice. Control+
Space starts, Cmd+D voice/text, Esc twice or Stop ends. Pauses for
review before sending messages / permanently deleting files.
Privacy: desktop video + mic audio streamed to cloud model during
session; OpenAI says screen images/video/audio not retained, excluded
from training; safety-flagged sessions may retain transcript, text
screen summary and action record. Real limits vs ad: paid tier +
weekly hours cap, Mac only, cloud streaming of everything visible,
ambiguous UI/pop-ups can be misread, watch-it-work supervision advised.
Sources: OpenAI announcement/help via Dec 14-15 coverage checked live.

## Gap map vs AnF Kevo today

Have: instant commands 44/44 routine traces, tool registry with
pruning + prompt cache, wake/leave-by slice (deterministic, device
UNVERIFIED), music/YouTube lane, OCR (eng/spa/swa), second-brain
compile/cited answers, KevoRoom handoff to Muse-Kevo, local-first
privacy, free/ad-free.
Gap: no always-available listening pill/status with consent states;
calendar/email voice actions not end-to-end with confirm-before-send;
no driving mode (short spoken replies, decisions only); screenshot/
record attach into reply/task not one gesture; camera-to-list not
built; general app control beyond own tools not built (allowlist
needed); confirm gesture not built. Generation paging on 8.3 GB is
the hard constraint: deterministic/instant first, local model second,
KevoRoom handoff for heavy work — never cloud-stream the desktop.

## Queued gated slices, in order (8.3 GB Windows laptop)

1. Listening pill/status: idle/listening/acting/confirm states,
   visible privacy indicator, one-tap stop/kill switch, push-to-talk
   default; always-listen only with explicit consent, local wake word.
2. Voice calendar/email: read/prioritize/draft/move by voice;
   confirm-before-send/move/delete, spoken summary of exact action.
3. Hands-free driving mode: short replies, decisions only, queue
   heavy work to Muse-Kevo via KevoRoom, spoken report on return;
   releases/spending still wait for user's word.
4. Screenshot/record attach: capture region/screen/clip, attach to
   reply or task, on-device only until user confirms send.
5. Camera-to-list: photo recipe/fridge to ingredient/shopping list
   via local OCR/vision; confirm before any order, no auto-buy.
6. App-control allowlist: per-app opt-in UI automation, audit log,
   confirm destructive/irreversible, instant stop; own tools first.
7. Gesture/confirm: explicit confirm (voice/button/gesture) as the
   snap-to-send equivalent; accidental-send proof required.

## Rejected

Always-streaming desktop/mic to cloud; $100+/mo quota that burns
while listening; Mac-only lock-in; acting without confirm on sends,
orders, deletes; always-record without consent.
Registry 100 -> 108.

## Primary-source deep study (OpenAI itself, Dec 15, 2026)

Sources: openai.com/index/meet-skydive announcement; Help Center
"Using Skydive on your Mac" (help.openai.com/articles/20001745);
GPT-6.1 Terra system-card addendum incl. Skydive appendix
(deploymentsafety.openai.com/gpt-6-1-terra); OpenAI pricing/help for
Pro tiers and Business Premium seats; developer docs for gpt-6.1-terra
model/API. Secondary coverage used only to locate primaries.

CONFIRMED SHIPPED: macOS 26+ ChatGPT desktop app, Pro outside
EEA/UK/Switzerland + Business Premium globally, gradual rollout.
Voice or text, switch mid-session (Cmd+D), Control+Space default,
overlay text/drawings/annotations, own cursor, interrupt/redirect,
Stop / Esc-twice, mouse move pauses (may retake pointer after),
custom instructions, action speed Deliberate/Balanced/Fast separate
from model speed Default/Fastest (Pro 500 only).
Architecture: GPT-6.1 Terra cloud model; live video feed of entire
desktop (not screenshot loop) + voice as audio-token stream; rebuilt
inference + client; starts acting while user still speaking; sense
of passage of time. Latency claims (OpenAI-measured): see-and-click
response 17x Default / 26x Fastest vs same model in prior computer
use; OSWorld 2.1 ~2 min/task vs 11 min, similar accuracy, human
median 1.6h. No absolute ms latency published.
Permissions: Screen Recording; Accessibility/Device Control for
click/type; Microphone optional (typing needs none); revocable in
Privacy & Security. Privacy: screen images/video/mic audio never
stored/retained, no training on Skydive app data; safety-flagged may
retain transcript + text screen summary + action record; chats opened
in ChatGPT/Codex follow regular training settings. Safety: real-time
safeguards can block/stop before action; pause+review before sending
message / permanently deleting files; system-card Skydive appendix
evaluates alignment/monitorability on Skydive harness (terminal +
Chromium), no CoT-monitor evasion in sneaky-sandbox test; deployment
simulation eval not run (insufficient traffic). Pricing/access: Pro
100/200/500 = $100/$200/$500/mo; Business Premium $100 annual /
$125 monthly per seat; Plus/Business Standard excluded; shared
Work/Codex allowance, listening counts even silent, 50% pause-to-
continue, credits after included usage. Hours if all allowance on
Skydive: 5/10/25 Default, 2.7 Fastest, Business Premium 5.
Developer: gpt-6.1-terra in API (computer use tool supported,
$1/$5 per 1M in/out) but no Skydive developer API announced;
Skydive itself is a ChatGPT-app surface, not an embeddable SDK.
DEMO/CONCEPT (video, not shipped guarantees): calendar move, recipe
to grocery order, playlist, inbox prioritize/click/scroll, map
overlay, screenshot attach, snap-to-send gesture, shader by voice,
screen-record attach — illustrative tasks via general computer
control, no per-feature product commitment. Gesture snap and
camera ordering are demo choreography, not documented features.
RUMOUR/UNCONFIRMED: Windows date, Linux/mobile, Plus access,
standalone pricing, Intel/older-macOS support — "soon" only for
Windows + excluded Pro regions.

AnF mapping sharpened: copy the interaction contract (interruptible,
overlay annotation, confirm pause, stop always, custom instructions,
action-speed control), not the architecture (cloud video stream).
Local equivalent: instant commands + pruned tools + overlay pointing
already queued; annotation/pointing slice belongs with listening
pill; usage-meter honesty (our cost: RAM/latency, show it) belongs
with driving mode. Demo-only items stay gated slices, not promises.

## Hands-on evidence addendum (Fact-or-Hype video, Dec 15, 2026)

User-supplied hands-on video (144s): a real user voice-controls a Mac —
flight search Madrid–London, YouTube transcript retrieval, playing
2048 / Pac-Man / Snake, Amazon toilet paper added to basket, floating
pill UI ("Talk or type"), interruptible mid-task. Edited video, not a
benchmark: latency *feel* and task success are shown, absolute timings
and failure/retry counts are not. Treat as interaction evidence, not
performance proof.

Lessons vs queued slices (no new registry item; evidence sharpens
existing gates):

1. Pill states (slice 1): idle pill reads "Talk or type" — voice and
   text are one surface, mode switch without restarting the session.
   Our pill must show idle/listening/acting/confirm distinctly and
   accept typed fallback in the same control, not a separate window.
2. Interruptibility (slices 1+6): redirecting mid-action is the core
   feel, not raw speed. Acceptance test: barge-in during a multi-step
   task stops the current action before the next click/type, and the
   new instruction replaces, not queues behind, the old plan.
3. Multi-step browser forms (slice 6): flight search = form state
   (route, dates, filters) held across steps with results read back.
   Our allowlist slice needs a visible task-state summary the user can
   correct by voice ("change return to Friday") without restarting,
   and read-back of exact values before any submit.
4. Game-speed loop (slices 1+6): 2048/Pac-Man/Snake prove a continuous
   perceive-act loop fast enough for directional play. For AnF this is
   not a feature to copy; it sets the latency bar for instant commands
   and stop/redirect. Deterministic local control first — a paged
   local model cannot hold this loop on 8.3 GB, so continuous control
   stays instant-command territory, heavy reasoning hands off.
5. Cart stop (slices 5+7): basket-add succeeds, checkout does not
   happen on voice alone. Confirm boundary sits between reversible
   (add to basket/list) and irreversible (pay/send/delete). Our
   confirm gate must name item, quantity, price and seller before any
   purchase step, and default to stopping at the basket.
6. Transcript retrieval (existing lanes): pulling a YouTube transcript
   by voice is read-only extraction — already covered by music/YouTube
   lane + second-brain; no new slice. Lesson: read-only tasks need no
   confirm, only a spoken source/title so the user knows what was read.

Verdict: registry stays 108. Slices 1, 5, 6, 7 acceptance criteria
sharpened above; slice order unchanged. Rejected still: cloud desktop
stream, paid listening quota, checkout/send without explicit confirm.

## Multitask addendum (video, Dec 15, 2026)

Parallel lanes in one session: music playing, app building in the
background, email, photo and game in the foreground. Pill reads
"Still building..." while the background build continues; each action
shows a checking-for-safety state; "approve for me" is offered per
action. Lessons vs slices: (1) visible parallel lanes with per-lane
status, background never hidden behind foreground (sharpens slice 1
pill + slice 3 driving); (2) safety-check indicator is a named state
before acting, not a spinner (slice 6); (3) approve-for-me is a
per-lane revocable grant and never covers send/pay/delete/release/
spend (slice 7 confirm). Built thin core kevoroom/lanes.py + tests;
UI wiring and live lanes UNVERIFIED.

## Slice 1 + lanes UI wiring (Dec 15, 2026)

Built in KevoRoom: `kevoroom/pill.py` state machine
(idle/listening/safety-check/acting/confirm) over `lanes.py`, owner-only
room actions `pill_snapshot/listen/stop_listening/submit/safety_check/
confirm/finish_lane/stop_lane/kill`, fixed pill UI with talk-or-type in
one surface, per-lane status with Done/Stop, confirm/reject only in
confirm state, Stop kill switch always visible. Push-to-talk default;
always-listen needs explicit consent; nothing recorded in idle;
approval class parks in confirm; barge-in stops foreground, background
keeps running. Browser mic uses SpeechRecognition where available with
typed fallback; real-device mic + AnF pill reuse UNVERIFIED.
