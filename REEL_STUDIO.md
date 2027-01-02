# Reel Studio

Outcome: original short-form reel workflow — workspace folders
(raw/style/export), master style sheet, storyboard, captions,
export metadata with synthetic disclosure and licence checklist.
Check: `python -m unittest tests.test_reel_studio -v`.
Research: Dec 15 video harvest; HyperFrames Apache-2.0, Whisper MIT,
FFmpeg licence depends on build (LGPL vs GPL/libx264). Edge-TTS
excluded: library licence is not Microsoft voice/service rights.
Interview: user approved build Dec 15; original style only.
Examples: style sheet, storyboard, SRT/VTT in tests.

Allocation: AnFRoom catalogue/core now; AnF primary later
(preview UI); AnFBooks/AnFSpanish reject.
No network, no cloning another creator's style or content.
Device UNVERIFIED; render execution verified Dec 27 (below).

Dec 25 delta (Antigravity video-engine reel, mechanisms only):
`style_rule_pack()` renders an original style sheet as an always-on
style.md rule (cuts/motion/sound); cloned/incomplete sheets refused.
`validate_workspace_contract()` enforces raw/style-reference/export.
`render_receipt()` gates long-first (Shorts name source long + range),
sound-always (dialogue, else ambient/foley + mouth closed + no invented
narration; silent rejected), EN+ES tracks, neither owner's face nor
voice, Flow <=50 credits/day, upload only on owner's tap. Local lane
Piper/Whisper/FFmpeg; Edge-TTS refused (cloud, commercial rights not
cleared); HyperFrames (Apache-2.0) only local with telemetry disabled.
No agent-vendor dependence.

Dec 27 render execution (`anfroom/reel_render.py`): the gates above
now execute; the in-app invocation remains UNVERIFIED.
`render_project(project, output.mp4)` refuses unless
`render_receipt` passes (long-first, sound-always, preview approved),
then runs FFmpeg (argv list, no shell, local files only) over the
storyboard scenes — each scene needs one visual source (color / image
/ video file) and one declared sound source (audio file with source preflight peak, or a labelled synthetic tone_hz); the source test is not output scene evidence. Optional caption burn-in from
scene caption text. The written file is verified with ffprobe
(duration, video+audio streams) and volumedetect (whole-file non-silent peak) before the standalone receipt claims `executed: True` with sha256/bytes/duration; per-scene sound and continuous audibility stay UNVERIFIED absent measured output boundaries.
Failures remove the generated partial and name the problem. Missing ffmpeg is
a named blocker, never a faked success. Upload: never — receipt
`upload: False`, owner's tap only. EN+ES tracks remain
caller-declared gate metadata; one audio stream is written and the
receipt says so. `synthetic_project()` is the labelled fixture
(colour + tone scenes) proving the path end to end.
Check: `python -m unittest tests.test_reel_render -v`
(skips honestly where ffmpeg/ffprobe are absent).
