# Voice guide study (video, Dec 15 2026)

Mined: 47s video, hold-to-talk dictation ("Listening, release to
send", "Type: ..." prefix), voice app control (open/close tab,
close app, open browser + search), screen pointing guide ("how do I
click Don't save?" -> arrow + "Click Don't save, middle button"),
claims local/open-source/free, comment-keyword distribution.

Claims check: tool not identifiable to a public repo from the video;
no source link shown. Local/open/free therefore UNVERIFIED — do not
install or copy it. Same mechanisms were already queued Dec 11
(dictation, pointing guide, voice app-control with confirmation).

Allocation: shared deterministic core here (`kevoroom/voiceguide.py`,
intent parsing + destructive confirmation + guide labels, no OS
access). AnF = execution slice later (ears already local sherpa-onnx;
SendInput/overlay/screenshot-local-only). AnFSpanish = speak-to-type
answers slice. AnFBooks = voice notes/search slice. KevoRoom =
catalogue only.

Dictation execution stays QUEUED per user decision Dec 13
(leave dictation queued); parser marks it queued, never executes.
Destructive actions (Don't save/delete/close app) always need
explicit spoken "confirm"; ambiguous speech clarifies, never acts.
Screenshots, if ever used for pointing, stay on-device, never
uploaded/bundled. Device proof UNVERIFIED until laptop test.

Gate: outcome = safe intent core; check = tests/test_voiceguide.py;
research = video transcript/frames + Dec 11/13 queue entries;
interview = none needed for parser, execution interview at build;
examples = the video's own commands, as tests.
