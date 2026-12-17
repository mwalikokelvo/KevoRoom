"""Local-first reel pipeline core (Dec 17, 2026 carousel study).

Extends reel_studio (style/storyboard/SRT-VTT/licence checklist) with
the talking-clip edit path: probe spec, local speech-to-text contract,
a plan-first cut list (EDL), word-by-word ASS captions, and a gated
FFmpeg export argv. Pure stdlib functions: this module NEVER executes
ffmpeg/ffprobe/Whisper, never touches the network, and never uploads
audio. Execution is a later, separately gated slice in the native app.

Invariants, enforced not promised:
- The source clip is untouched: outputs live under edit/, the source
  SHA-256 is recorded, and overwriting the source is refused.
- Nothing is cut silently. Pauses are proposed, fillers are only
  flagged (Spanish "pues"/"este" are often real words), retakes are
  proposed for review. A person approves the plan before any render.
- Transcription is local by default; cloud transcription is refused
  unless the user opts in for that one clip and acknowledges the
  privacy warning. It is never the default and never a fallback.
- Preview first: the final render argv exists only after the preview
  was approved ("render on yes"). Unlicensed music blocks export.

Trust boundary, stated plainly: these gates trust the caller. A plan
is a plain dict, so "status": "approved" is a claim by whoever built
the dict, not a signature, and the checks here validate shape and
paths, not provenance. The executing app (AnF) must therefore never
accept an EDL from the network, a room, or a file it did not produce
as approved: it must revalidate untrusted EDL by recomputing the plan
from the transcript, re-checking the source SHA-256 against the file
on disk, and getting the user's approval in its own UI before calling
export_plan. In-process, caller-built plans are the supported input.

Mechanisms learned from studying public tools; all code and text here
are original. See REEL_PIPELINE.md for tool verdicts and why none of
them is installed.
"""
import copy
import difflib
import math
import re
import unicodedata

from kevoroom.design_gate import contrast

# 1080x1920 safe-zone intersection across the major vertical players:
# keep text inside x 65..888, y 288..1248 (right rail and bottom UI
# chrome sit outside it). Captions sit low in that box, not at the
# frame bottom where platform captions/buttons cover them.
PLAY_RES = (1080, 1920)
SAFE_ZONE = {"x_min": 65, "x_max": 888, "y_min": 288, "y_max": 1248}
# Text geometry. Captions and the handle are centre-anchored
# (alignment 5 + \pos), the hook is top-anchored (\an8 + \pos) so a
# wrapped hook grows downwards into the frame, never up out of it.
# At a conservative 1.25em line height: a 2-line caption centred on
# 1090 spans ~1004..1176, a 1-line handle centred on 1212 spans
# ~1183..1241 (inside y_max 1248; the old 1240 centre crossed it),
# and a 3-line hook from 320 ends ~612. Every event's estimated box
# is computed and checked in ass_captions/self_eval, not assumed.
CAPTION_Y = 1090
HOOK_Y = 320              # top of the hook block, not its centre
LOWER_THIRD_Y = 1212
CAPTION_FONT, HOOK_FONT, HANDLE_FONT = 64, 76, 40
MAX_CAPTION_LINES, MAX_HOOK_LINES = 3, 3
LINE_HEIGHT_EM = 1.25     # DejaVu is ~1.16; 1.25 leaves headroom
TEXT_X = (SAFE_ZONE["x_min"] + SAFE_ZONE["x_max"]) // 2
LOUDNESS_I = -14.0        # integrated LUFS target for vertical social
LOUDNESS_TP = -1.5
LOUDNESS_LRA = 11.0
SAMPLE_RATE = 48000
MAX_REVISIONS = 3

# Flag-only filler lists. English hesitation sounds are fairly safe to
# flag; Spanish entries are frequently meaningful ("pues" = well/so,
# "este" = this), so they are flagged with lower confidence and are
# never removed without the user accepting that specific cut.
FILLERS = {
    "en": {"umm", "um", "uh", "uhh", "er", "erm", "ah", "hmm", "like",
           "you know"},
    "es": {"eh", "mmm", "este", "pues", "o sea", "bueno", "a ver"},
}
LOW_CONFIDENCE_FILLERS = {"este", "pues", "bueno", "like", "a ver"}

ENCODERS = {
    "libx264": "system FFmpeg subprocess; libx264 is GPL, so the "
               "FFmpeg build is GPL -- fine to call as a separate "
               "system tool, never bundle it without a licence check",
    "h264_nvenc": "NVIDIA hardware H.264; no libx264, quality per bit "
                  "is lower, driver/GPU dependent",
    "h264_qsv": "Intel Quick Sync hardware H.264; no libx264",
    "h264_videotoolbox": "Apple hardware H.264; no libx264",
    "libopenh264": "BSD OpenH264; slower/weaker than libx264",
}


def _num(v):
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and math.isfinite(v))


def _r(v):
    return round(float(v), 3)


def _has_control(text):
    return any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp")
               for c in str(text))


def _norm_path(p):
    """Collapse a path the way the filesystem will, before comparing.

    A string compare is not a file compare. Interior "." segments
    ("edit/./a.mp4"), repeated slashes and backslashes name the same
    file, and Windows additionally strips trailing dots and spaces
    from every component ("edit/a.mp4.", "edit /a.mp4") and treats
    a dots-and-spaces component with two dots as "..". All of that
    is collapsed here, on every platform, so the overwrite check
    cannot be walked around on the machine that renders. ".." itself
    is kept, so callers can refuse it outright. Comparison is then
    casefolded by the callers: Windows (and default macOS) filesystems
    are case-insensitive, and refusing a case-only-different output
    on Linux is the safe side of the trade.
    """
    p = str(p).replace("\\", "/")
    absolute = p.startswith("/")
    parts = []
    for part in p.split("/"):
        if not part:
            continue
        if not part.strip(" ."):       # dots/spaces only
            if part.count(".") == 2:
                parts.append("..")
            continue                   # ".", "...", spaces: here
        parts.append(part.rstrip(" ."))
    return ("/" if absolute else "") + "/".join(parts)


def output_path_problems(source, output):
    """Source-untouched invariant for any path this pipeline writes.

    Source and output must be expressed from the same base (both
    relative to the clip folder, or both absolute): without touching
    the filesystem this cannot know that a relative and an absolute
    path name the same file, so the executing app resolves both
    before calling. Symlinks are likewise the executor's check.
    """
    p, src, out = [], _norm_path(source), _norm_path(output)
    if not out:
        return ["output path required"]
    if _has_control(output):
        p.append("output path must not contain control characters")
    if ".." in out.split("/"):
        p.append("output path must not contain ..")
    if out.casefold() == src.casefold():
        p.append("refused: output would overwrite the source clip")
    parts = out.split("/")
    # A colon is legal only as a drive letter. Anywhere else it is a
    # Windows alternate data stream ("a.mp4:hidden") or a protocol.
    body = parts[1:] if re.fullmatch(r"[A-Za-z]:", parts[0]) else parts
    if any(":" in part for part in body):
        p.append("output path must not contain ':' outside a drive "
                 "letter (alternate data streams and protocols)")
    if "edit" not in [part.casefold() for part in parts[:-1]]:
        p.append("outputs must live under an edit/ folder, "
                 "the original folder stays untouched")
    return p


# ---------------------------------------------------------------- probe

def ffprobe_argv(path):
    """Argv for the caller to run; this library executes nothing."""
    return ["ffprobe", "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", str(path)]


def _fps(rate):
    try:
        a, _, b = str(rate).partition("/")
        b = float(b or 1)
        return round(float(a) / b, 3) if b else None
    except (TypeError, ValueError):
        return None


def parse_ffprobe(data):
    """ffprobe JSON -> the facts the pipeline needs, plus problems.

    Rotation matters: phone clips are often stored landscape with a
    rotation flag, and ignoring it crops the wrong axis.
    """
    problems = []
    if not isinstance(data, dict):
        return {"problems": ["ffprobe output must be an object"]}
    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    video = next((s for s in streams if s.get("codec_type") == "video"),
                 None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"),
                 None)
    if video is None:
        problems.append("no video stream")
        video = {}
    if audio is None:
        problems.append("no audio stream; captions and loudnorm need one")
        audio = {}
    try:
        duration = float(fmt.get("duration", video.get("duration")))
    except (TypeError, ValueError):
        duration = None
        problems.append("duration missing from ffprobe output")
    rotation = 0
    for side in video.get("side_data_list") or []:
        if _num(side.get("rotation")):
            rotation = int(side["rotation"]) % 360
    if not rotation:
        try:
            rotation = int((video.get("tags") or {}).get("rotate", 0)) % 360
        except (TypeError, ValueError):
            rotation = 0
    w, h = video.get("width"), video.get("height")
    display = (h, w) if rotation in (90, 270) else (w, h)
    return {
        "problems": problems,
        "duration_s": duration,
        "video": {"codec": video.get("codec_name"), "width": w,
                  "height": h, "rotation": rotation,
                  "display_width": display[0], "display_height": display[1],
                  "fps": _fps(video.get("avg_frame_rate")
                              or video.get("r_frame_rate"))},
        "audio": {"codec": audio.get("codec_name"),
                  "sample_rate": int(audio["sample_rate"])
                  if str(audio.get("sample_rate", "")).isdigit() else None,
                  "channels": audio.get("channels")},
        "vertical": bool(display[0] and display[1]
                         and display[1] > display[0]),
    }


# ------------------------------------------------- local speech to text

# Multilingual models only by default. An English-only (.en) model on
# Spanish speech does not fail loudly -- it invents English-sounding
# text -- so that pairing is refused, not warned about.
STT_MODELS = {"default": "small", "accuracy": "large-v3-turbo-q5_0"}
# Model names are engine-specific: the ggml quantisation suffix means
# nothing to faster-whisper's CTranslate2 aliases.
_STT_DEFAULTS = {"whisper.cpp": STT_MODELS,
                 "faster-whisper": {"default": "small",
                                    "accuracy": "large-v3-turbo"}}


def stt_plan(audio_path, language="auto", engine="whisper.cpp",
             accuracy=False, model=None, output="edit/transcript",
             cloud_opt_in=False, privacy_ack=False):
    """Local STT spec/argv. Cloud is refused by default, always.

    Cloud transcription needs BOTH an explicit opt-in for this one
    clip and acknowledgement that the audio leaves the device. Even
    then this returns a spec, never a key and never an upload.
    """
    defaults = _STT_DEFAULTS.get(engine, STT_MODELS)
    model = str(model or defaults["accuracy" if accuracy else "default"])
    language = str(language).strip().lower()
    if engine == "cloud":
        if not (cloud_opt_in and privacy_ack):
            return {"problems": [
                "cloud transcription refused by default: it needs an "
                "explicit opt-in for this clip plus acknowledgement "
                "that the audio leaves the device; local Whisper is "
                "the default and cloud is never a silent fallback"],
                "argv": None, "execute": False}
        return {"problems": [], "argv": None, "execute": False,
                "engine": "cloud", "scope": "this clip only",
                "warning": "audio leaves the device; opt-in does not "
                           "carry to the next clip",
                "needs": "word-level timestamps in the validate_words "
                         "schema, provider chosen by the user"}
    problems = []
    if engine not in ("whisper.cpp", "faster-whisper"):
        problems.append(f"unknown local STT engine {engine!r}")
    # Model and language end up inside an argv / a model path, so they
    # are names, never paths or flags: no "../", no leading "-", no
    # separators or control characters.
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", model)
            or ".." in model):
        problems.append(f"model {model!r} refused: a plain model name "
                         "only, no path, '..' or leading '-'")
    if language != "auto" and not re.fullmatch(r"[a-z]{2,3}", language):
        problems.append(f"language {language!r} refused: 'auto' or a "
                         "2-3 letter Whisper language code")
    if str(audio_path).startswith("-") or _has_control(audio_path):
        problems.append("audio path must not start with '-' or contain "
                         "control characters")
    if model.endswith(".en") and language not in ("en",):
        problems.append(
            f"English-only model {model} refused for language "
            f"{language!r}: use a multilingual model "
            f"({defaults['default']} or {defaults['accuracy']})")
    problems += output_path_problems(audio_path, str(output) + ".json")
    if problems:
        return {"problems": problems, "argv": None, "execute": False}
    result = {"problems": [], "argv": None, "execute": False,
              "engine": engine, "model": model, "language": language,
              "local": True,
              "note": "model download is a separate gated slice: pinned "
                      "version + SHA-256 verified before first use, "
                      "on the user's tap; word timestamps are estimates, "
                      "the transcript stays editable"}
    if engine == "whisper.cpp":
        result["argv"] = ["whisper-cli", "-m", f"models/ggml-{model}.bin",
                          "-f", str(audio_path), "-l", language,
                          "--output-json-full", "--word-thold", "0.01",
                          "-of", str(output)]
    else:
        # Verified Dec 17, 2026 against the project docs: faster-whisper
        # is a Python library and ships no first-party CLI (the CLI is
        # a separate project, whisper-ctranslate2, which we do not
        # install either). So this is a library spec, never an
        # invented argv. language None is its auto-detect.
        result["library"] = {
            "import": "from faster_whisper import WhisperModel",
            "model": {"model_size_or_path": model, "device": "cpu",
                      "compute_type": "int8"},
            "transcribe": {"audio": str(audio_path),
                           "language": None if language == "auto"
                           else language,
                           "word_timestamps": True},
            "output": str(output) + ".json",
            "schema": "segments[].words[] -> [{word,start,end}], then "
                      "validate_words"}
    return result


def validate_words(words):
    """Word-timestamp schema: [{word,start,end}], ordered, sane."""
    p = []
    if not isinstance(words, list) or not words:
        return ["words must be a non-empty list"]
    prev = 0.0
    for i, w in enumerate(words):
        if not isinstance(w, dict) or not str(w.get("word", "")).strip():
            p.append(f"word {i}: text required")
            continue
        s, e = w.get("start"), w.get("end")
        if not (_num(s) and _num(e)) or s < 0 or e <= s:
            p.append(f"word {i} ({w.get('word')!r}): need 0 <= start < end")
            continue
        if s < prev - 0.001:
            p.append(f"word {i} ({w['word']!r}): starts before the "
                     "previous word ended (overlap/out of order)")
        prev = max(prev, e)
    return p


def apply_transcript_edits(words, edits):
    """User corrections by index; timings preserved, accents kept.

    ASR mishears names and Spanish accents; the fix is editing text,
    never re-uploading audio somewhere 'smarter' by default.
    """
    out = copy.deepcopy(words)
    problems = []
    for i, text in (edits or {}).items():
        i = int(i) if str(i).lstrip("-").isdigit() else -1
        if not 0 <= i < len(out) or not str(text).strip():
            problems.append(f"edit {i}: out of range or empty")
            continue
        out[i]["word"] = str(text).strip()
        out[i]["edited"] = True
    return {"words": out, "problems": problems}


# ------------------------------------------------------------ cut plan

def _fold(text):
    """Lowercase, strip punctuation/accents -- for MATCHING only.

    Display text is never folded: Spanish accents are meaning.
    """
    t = unicodedata.normalize("NFKD", str(text).lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9ñ ]", "", t).strip()


def _segments(duration, cuts):
    segs, cur = [], 0.0
    for c in sorted(cuts, key=lambda c: c["start"]):
        if c["start"] > cur:
            segs.append({"start": _r(cur), "end": _r(min(c["start"],
                                                         duration))})
        cur = max(cur, c["end"])
    if cur < duration:
        segs.append({"start": _r(cur), "end": _r(duration)})
    return [s for s in segs if s["end"] - s["start"] > 0.01]


def _active(plan):
    return [c for c in plan["cuts"] if c["decision"] == "accepted"
            or (plan["status"] != "approved"
                and c["decision"] == "proposed"
                and c["kind"] == "pause")]


def _refresh(plan):
    plan["keep_segments"] = _segments(plan["duration_s"], _active(plan))
    plan["edited_duration_s"] = _r(sum(s["end"] - s["start"]
                                       for s in plan["keep_segments"]))
    return plan


def _retakes(words, min_words=4, threshold=0.8):
    """Repeated-phrase takes: chunks split on pauses/punctuation.

    Similarity only -- this cannot hear which take is better, so the
    earlier take is PROPOSED for review and the later kept by default
    (people usually re-record because the first was wrong). Never
    auto-dropped.
    """
    chunks, cur = [], []
    for w in words:
        if cur and w["start"] - cur[-1]["end"] > 0.5:
            chunks.append(cur)
            cur = []
        cur.append(w)
        if str(w["word"]).rstrip().endswith((".", "!", "?", "…")):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    chunks = [c for c in chunks if len(c) >= min_words]
    out = []
    for i, a in enumerate(chunks):
        for b in chunks[i + 1:]:
            ta = " ".join(_fold(w["word"]) for w in a)
            tb = " ".join(_fold(w["word"]) for w in b)
            sim = difflib.SequenceMatcher(None, ta, tb).ratio()
            if sim >= threshold:
                out.append({"kind": "retake", "start": _r(a[0]["start"]),
                            "end": _r(a[-1]["end"]),
                            "decision": "review",
                            "reason": f"repeated phrase ({sim:.0%} similar "
                                      f"to the take at {b[0]['start']:.1f}s); "
                                      "later take kept by default, but only "
                                      "ears can judge the better take",
                            "text": " ".join(w["word"] for w in a)})
                break
    return out


def propose_cut_plan(source, source_sha256, words, duration_s=None,
                     silences=None, language="en", pause_threshold=0.8,
                     pad=0.07):
    """Plan-first EDL (JSON-serializable). Status: proposed.

    Pause cuts keep 60-80ms of air on each side so speech does not
    clip or sound spliced. Fillers are flagged, retakes are review
    items; neither changes the provisional timeline.
    """
    problems = validate_words(words)
    if not re.fullmatch(r"[0-9a-fA-F]{64}", str(source_sha256 or "")):
        problems.append("source SHA-256 required, so the plan can prove "
                        "which untouched original it refers to")
    if not _num(pad) or not 0.06 <= pad <= 0.08:
        problems.append("pad must be 0.06-0.08s (60-80ms of air)")
    if problems:
        return {"problems": problems, "status": "invalid", "cuts": []}
    duration = float(duration_s) if _num(duration_s) else words[-1]["end"]

    gaps = [(a["end"], b["start"]) for a, b in zip(words, words[1:])]
    gaps += [(s["start"], s["end"]) for s in silences or []
             if _num(s.get("start")) and _num(s.get("end"))]
    raw = []
    for s, e in gaps:
        if e - s > pause_threshold:
            raw.append((s + pad, e - pad, e - s))
    raw.sort()
    pauses = []
    for s, e, gap in raw:  # merge overlapping gap/silence evidence
        if pauses and s <= pauses[-1][1]:
            o = pauses[-1]
            pauses[-1] = (o[0], max(o[1], e), max(o[2], gap))
        else:
            pauses.append((s, e, gap))
    cuts = [{"kind": "pause", "start": _r(s), "end": _r(e),
             "decision": "proposed",
             "reason": f"{gap:.2f}s pause over {pause_threshold}s "
                       f"threshold, {int(pad * 1000)}ms air kept each side"}
            for s, e, gap in pauses if e > s]

    fillers = FILLERS.get(language, FILLERS["en"])
    i = 0
    while i < len(words):
        two = " ".join(_fold(words[j]["word"]) for j in (i, i + 1)) \
            if i + 1 < len(words) else ""
        one = _fold(words[i]["word"])
        hit, n = (two, 2) if two in fillers else \
            (one, 1) if one in fillers else (None, 1)
        if hit:
            low = hit in LOW_CONFIDENCE_FILLERS
            cuts.append({
                "kind": "filler", "start": _r(words[i]["start"]),
                "end": _r(words[i + n - 1]["end"]), "decision": "flagged",
                "text": " ".join(words[j]["word"] for j in range(i, i + n)),
                "confidence": "low" if low else "high",
                "reason": "possible filler, flagged only"
                          + ("; often a real word in context, so it stays "
                             "unless this exact cut is accepted" if low
                             else "; stays unless this exact cut is "
                                  "accepted")})
            i += n
        else:
            i += 1
    cuts += _retakes(words)
    cuts.sort(key=lambda c: (c["start"], c["kind"]))
    for n, c in enumerate(cuts, 1):
        c["id"] = f"c{n}"
    plan = {"problems": [], "status": "proposed", "source": str(source),
            "source_sha256": str(source_sha256).lower(),
            "duration_s": _r(duration), "language": language,
            "words": copy.deepcopy(words), "cuts": cuts, "revisions": 0,
            "original_untouched": "outputs under edit/ only; source is "
                                  "read, never written",
            "next": "user approves, or replies with a revision "
                    "('keep 0:12-0:20', 'keep the part about ...')"}
    return _refresh(plan)


def _parse_time(t):
    parts = str(t).split(":")
    try:
        v = 0.0
        for part in parts:
            v = v * 60 + float(part)
        return v
    except ValueError:
        return None


def parse_revision(text, words):
    """Deterministic revise-by-reply for simple instructions.

    Understands 'keep 0:12-0:20', 'keep 12-20s', 'keep the part about
    X', 'drop 0:05-0:08'. Anything else fails honestly instead of
    guessing what the user meant.
    """
    t = str(text).strip()
    m = re.search(r"\b(keep|drop|remove|cut)\b[^0-9]*"
                  r"(\d+(?::\d{1,2})?(?:\.\d+)?)\s*(?:s|sec)?\s*[-–to]+\s*"
                  r"(\d+(?::\d{1,2})?(?:\.\d+)?)", t, re.I)
    if m:
        s, e = _parse_time(m.group(2)), _parse_time(m.group(3))
        if s is None or e is None or e <= s:
            return {"ok": False, "reason": "that time range does not parse"}
        return {"ok": True,
                "action": "keep" if m.group(1).lower() == "keep" else "drop",
                "start": _r(s), "end": _r(e)}
    m = re.search(r"\bkeep\s+(?:the\s+part\s+)?about\s+(.+?)[.!]?$", t, re.I)
    if m:
        want = _fold(m.group(1)).split()
        folded = [_fold(w["word"]) for w in words]
        for i in range(len(words) - len(want) + 1):
            if folded[i:i + len(want)] == want:
                return {"ok": True, "action": "keep",
                        "start": _r(words[i]["start"]),
                        "end": _r(words[i + len(want) - 1]["end"]),
                        "matched": m.group(1).strip()}
        return {"ok": False,
                "reason": f"could not find {m.group(1).strip()!r} in the "
                          "transcript; nothing changed -- give a time "
                          "range like 'keep 0:12-0:20'"}
    return {"ok": False,
            "reason": "not understood deterministically; try "
                      "'keep 0:12-0:20', 'drop 0:05-0:08' or "
                      "'keep the part about <words from the transcript>'"}


def revise_plan(plan, instruction):
    """proposed/revised -> revised. Approved plans are not edited."""
    if plan.get("status") not in ("proposed", "revised"):
        return {"problems": [f"a {plan.get('status')} plan cannot be "
                             "revised; propose a new plan instead"],
                "plan": plan}
    r = parse_revision(instruction, plan["words"])
    if not r["ok"]:
        return {"problems": [r["reason"]], "plan": plan}
    plan = copy.deepcopy(plan)
    if r["action"] == "keep":
        # Reject any cut touching the kept range: keeping a little
        # extra air is safe, shaving speech the user asked for is not.
        for c in plan["cuts"]:
            if c["start"] < r["end"] and c["end"] > r["start"]:
                c["decision"] = "rejected"
                c["reason"] += f"; user said keep {r['start']}-{r['end']}s"
    else:
        plan["cuts"].append({
            "id": f"c{len(plan['cuts']) + 1}", "kind": "user",
            "start": r["start"], "end": r["end"], "decision": "accepted",
            "reason": f"user asked to drop {r['start']}-{r['end']}s"})
    plan["status"] = "revised"
    plan["revisions"] = plan.get("revisions", 0) + 1
    return {"problems": [], "plan": _refresh(plan), "revision": r}


def approve_plan(plan, accept_cut_ids=(), reject_cut_ids=()):
    """proposed/revised -> approved. The only road to a render.

    Pause cuts are accepted by the approval itself; flagged fillers
    and retake reviews are cut ONLY if their id is named here.
    """
    if plan.get("status") not in ("proposed", "revised"):
        return {"problems": [f"a {plan.get('status')} plan cannot be "
                             "approved"], "plan": plan}
    plan = copy.deepcopy(plan)
    known = {c["id"] for c in plan["cuts"]}
    unknown = (set(accept_cut_ids) | set(reject_cut_ids)) - known
    if unknown:
        return {"problems": [f"unknown cut ids: {sorted(unknown)}"],
                "plan": plan}
    for c in plan["cuts"]:
        if c["id"] in reject_cut_ids:
            c["decision"] = "rejected"
        elif c["id"] in accept_cut_ids:
            c["decision"] = "accepted"
        elif c["kind"] == "pause" and c["decision"] == "proposed":
            c["decision"] = "accepted"
        elif c["decision"] in ("flagged", "review"):
            c["decision"] = "kept"   # not named, so it stays in
    plan["status"] = "approved"
    return {"problems": [], "plan": _refresh(plan)}


def edited_words(plan):
    """Transcript remapped onto the edited timeline.

    Captions built from source timings drift by every cut before
    them -- the classic silent failure. Words inside accepted cuts
    disappear; the rest shift by the kept time before them. Always
    caption from this, never from the raw transcript.
    """
    out, offset = [], 0.0
    for seg in plan.get("keep_segments") or []:
        for w in plan.get("words") or []:
            if seg["start"] - 0.001 <= w["start"] < seg["end"]:
                out.append({**w,
                            "start": _r(offset + w["start"] - seg["start"]),
                            "end": _r(offset + min(w["end"], seg["end"])
                                      - seg["start"])})
        offset += seg["end"] - seg["start"]
    return [w for w in out if w["end"] > w["start"]]


# ---------------------------------------------------------------- audio

def audio_plan(plan):
    """Cut joins + two-pass loudnorm spec (I=-14, linear, 48kHz).

    Timeline-exact joins: a short fade at each segment edge removes
    clicks without shortening the timeline. A true overlapping
    crossfade consumes handles and drifts audio against video unless
    the video is crossfaded by the same amount, so if execution ever
    offers it, it must use the 60-80ms pads as handles and move both
    streams together -- recorded here so nobody ships drift as polish.
    """
    joins = max(0, len(plan.get("keep_segments") or []) - 1)
    return {"joins": joins, "edge_fade_s": 0.03,
            "crossfade": {"duration_s": 0.06, "curve": "equal-power",
                          "handles": "the 60-80ms pause pads",
                          "warning": "overlapping crossfade must move "
                                     "video and audio together or it "
                                     "drifts; default is edge fades"},
            "loudnorm": {"I": LOUDNESS_I, "TP": LOUDNESS_TP,
                         "LRA": LOUDNESS_LRA, "linear": True,
                         "sample_rate": SAMPLE_RATE, "passes": 2,
                         "measure": "the edited voice-only timeline, "
                                    "never the raw source; a music bed "
                                    "mixed after loudnorm shifts the "
                                    "final LUFS, so the final file is "
                                    "re-measured in self_eval"}}


def loudnorm_measure_argv(path):
    """Measure the EDITED, voice-only timeline -- never the raw source.

    Integrated loudness is a property of the timeline that ships:
    measuring before the cuts (long pauses included) or with a music
    bed already mixed in gives numbers for a different programme, and
    the second pass then lands off target by however much the cuts
    and the bed changed. Render or stream the approved voice-only
    edit first, measure that, then export with the result.
    """
    return ["ffmpeg", "-i", str(path), "-vn", "-af",
            f"loudnorm=I={LOUDNESS_I}:TP={LOUDNESS_TP}:LRA={LOUDNESS_LRA}"
            ":print_format=json", "-f", "null", "-"]


def loudnorm_filter(measured):
    """Second pass from measured JSON; linear only when it can be.

    FFmpeg silently falls back to dynamic when linear would clip;
    we surface that instead of claiming linear happened.
    """
    need = ("input_i", "input_tp", "input_lra", "input_thresh",
            "target_offset")
    try:
        m = {k: float(measured[k]) for k in need
             if not isinstance(measured[k], bool)}
    except (KeyError, TypeError, ValueError):
        m = {}
    if set(m) != set(need):
        return {"problems": [f"measured loudnorm JSON needs {need}"],
                "filter": None}
    # Silence measures as -inf and a broken measurement as NaN; either
    # would sail into the filter string as text FFmpeg misreads, and
    # NaN comparisons would even claim the linear pass was safe.
    if not all(math.isfinite(v) for v in m.values()):
        return {"problems": ["measured loudnorm values must be finite: "
                             "NaN/inf means silence or a failed "
                             "measurement, not a quiet clip"],
                "filter": None}
    linear_ok = m["input_tp"] + (LOUDNESS_I - m["input_i"]) <= LOUDNESS_TP
    f = (f"loudnorm=I={LOUDNESS_I}:TP={LOUDNESS_TP}:LRA={LOUDNESS_LRA}"
         f":measured_I={m['input_i']}:measured_TP={m['input_tp']}"
         f":measured_LRA={m['input_lra']}"
         f":measured_thresh={m['input_thresh']}"
         f":offset={m['target_offset']}:linear="
         f"{'true' if linear_ok else 'false'}")
    return {"problems": [], "filter": f, "linear": linear_ok,
            "note": None if linear_ok else
            "linear would clip the true-peak ceiling, so this pass is "
            "dynamic; said plainly, not hidden"}


# ------------------------------------------------------------- captions

def _ass_text(text):
    """One ASS event's text, and only ever text.

    Every control/format/line-separator character becomes a space --
    a word carrying a carriage return plus "Dialogue:" must not
    become a second event, and bidi overrides have no business in a
    caption either. Backslash becomes "/" and braces become
    parentheses, so override syntax (\\pos, \\N, {\\kf}) cannot be
    smuggled in through a transcript. The letters themselves are
    never touched: accents, n-tilde and inverted punctuation survive
    verbatim.
    """
    cleaned = "".join(
        " " if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp")
        else c for c in str(text))
    return " ".join(cleaned.replace("\\", "/").replace("{", "(")
                    .replace("}", ")").split())


# Conservative text measurement. libass does the real shaping at
# render time, and the font on the rendering machine may be a
# substitute, so this estimates from above: per-character advances
# are DejaVu Sans Bold's (a wide face; measured from the font itself,
# Dec 17, 2026) rounded up by class, then a 6% margin, then the
# outline and shadow are added to every box. Unknown scripts and
# emoji are charged 1.15em each. The estimate decides line breaks
# and is reported as an estimate -- the preview a person watches is
# still the verdict, and WrapStyle 0 lets libass re-wrap inside the
# same margins if a substitute font is wider than all of this.
_CHAR_EM = {}
for _chars, _em in (("W", 1.11), ("m", 1.05), ("%@…—M", 1.01),
                    ("w", 0.93), ("&", 0.88), ("OQ#+=<>^~HNDG", 0.86),
                    ("csz", 0.60), ("?¿", 0.59), ("«»“”", 0.67),
                    ("r", 0.50), ("t", 0.49), ("f!¡()[]", 0.47),
                    ("-", 0.43), (":;.,IJ|/‘’", 0.41), ("ilj ", 0.36),
                    ("'", 0.32), ('"*–_`°', 0.54), ("$€£", 0.71)):
    _CHAR_EM.update({c: _em for c in _chars})
# kind -> (fontsize, outline, shadow), shared by styles and geometry
_TEXT_STYLE = {"caption": (CAPTION_FONT, 4, 2),
               "hook": (HOOK_FONT, 5, 2),
               "handle": (HANDLE_FONT, 3, 1)}


def _char_em(c):
    if c in _CHAR_EM:
        return _CHAR_EM[c]
    base = "".join(x for x in unicodedata.normalize("NFKD", c)
                   if not unicodedata.combining(x))
    c = base[0] if base else c          # á measures as a, ñ as n
    if c in _CHAR_EM:
        return _CHAR_EM[c]
    if c.isupper():
        return 0.82
    if c.isdigit():
        return 0.70
    if c.islower():
        return 0.72
    return 1.15 if ord(c) > 0x24F else 0.76


def estimate_text_width(text, fontsize):
    """Estimated rendered width in PlayRes pixels, from above."""
    return round(sum(_char_em(c) for c in str(text)) * fontsize * 1.06, 1)


def _text_budget(kind):
    _, outline, shadow = _TEXT_STYLE[kind]
    return (SAFE_ZONE["x_max"] - SAFE_ZONE["x_min"]
            - 2 * (outline + shadow) - 4)


def _hard_split(token, fontsize, budget):
    """A single token wider than the safe zone, split to fit it."""
    pieces, cur = [], ""
    for c in token:
        if cur and estimate_text_width(cur + c, fontsize) > budget:
            pieces.append(cur)
            cur = ""
        cur += c
    return pieces + [cur] if cur else pieces


def _wrap(tokens, kind):
    """Tokens -> lines of (token index, piece, is first piece).

    Greedy by estimated width, explicit breaks only: no line this
    returns estimates wider than the safe zone. A token too wide on
    its own is hard-split across lines rather than allowed off-frame.
    """
    fontsize = _TEXT_STYLE[kind][0]
    budget = _text_budget(kind)
    lines = [[]]
    for i, token in enumerate(tokens):
        if not token:
            continue
        for j, piece in enumerate(_hard_split(token, fontsize, budget)):
            if j and lines[-1]:
                lines.append([])
            cur = " ".join(p for _, p, _ in lines[-1])
            if lines[-1] and estimate_text_width(
                    f"{cur} {piece}", fontsize) > budget:
                lines.append([])
            lines[-1].append((i, piece, j == 0))
    return [line for line in lines if line]


def _line_texts(lines):
    return [" ".join(p for _, p, _ in line) for line in lines]


def _text_box(kind, lines, y, anchor="center"):
    fontsize, outline, shadow = _TEXT_STYLE[kind]
    pad = outline + shadow
    texts = _line_texts(lines)
    width = max(estimate_text_width(t, fontsize) for t in texts) + 2 * pad
    height = len(lines) * fontsize * LINE_HEIGHT_EM + 2 * pad
    y_min = y - pad if anchor == "top" else y - height / 2
    return {"kind": kind, "lines": texts, "fontsize": fontsize,
            "box": {"x_min": round(TEXT_X - width / 2, 1),
                    "x_max": round(TEXT_X + width / 2, 1),
                    "y_min": round(y_min, 1),
                    "y_max": round(y_min + height, 1)}}


def _box_inside(box):
    return (isinstance(box, dict)
            and all(_num(box.get(k)) for k in SAFE_ZONE)
            and box["x_min"] >= SAFE_ZONE["x_min"]
            and box["x_max"] <= SAFE_ZONE["x_max"]
            and box["y_min"] >= SAFE_ZONE["y_min"]
            and box["y_max"] <= SAFE_ZONE["y_max"])


def caption_cues(words, max_words=4, max_chars=28):
    """Cues by count, characters, pauses -- and by rendered size.

    Character counts do not keep text on screen: a 25-character cue
    at 64px measures ~926px in DejaVu Bold against an 823px safe
    width. So a cue also ends when the next word would push it past
    two wrapped lines; only a single very long word may take three.
    """
    def lines(ws):
        return len(_wrap([_ass_text(x["word"]) for x in ws], "caption"))
    cues, cur = [], []
    for w in words:
        text = " ".join(x["word"] for x in cur + [w])
        if cur and (len(cur) >= max_words or len(text) > max_chars
                    or w["start"] - cur[-1]["end"] > 0.6
                    or lines(cur + [w]) > 2):
            cues.append(cur)
            cur = []
        cur.append(w)
        if str(w["word"]).rstrip().endswith((".", "!", "?", "…")):
            cues.append(cur)
            cur = []
    if cur:
        cues.append(cur)
    return [{"start": _r(c[0]["start"]), "end": _r(c[-1]["end"]),
             "words": c, "text": " ".join(w["word"] for w in c)}
            for c in cues]


def _ass_time(sec):
    cs = int(round(max(0.0, sec) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _hex_colour(value):
    """'#RGB'/'#RRGGBB' -> '#RRGGBB', else None. Nothing else may
    reach an ASS style line, where a comma or newline in a 'colour'
    would rewrite the style."""
    m = re.fullmatch(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})",
                     str(value).strip())
    if not m:
        return None
    h = m.group(0)[1:]
    return "#" + ("".join(c * 2 for c in h) if len(h) == 3 else h).upper()


def ass_captions(words, hook=None, handle=None, fg="#FFFFFF",
                 outline="#000000", highlight="#FFD54A"):
    """Word-by-word karaoke ASS at 1080x1920, wrapped to the safe zone.

    Hook title for the first 3 seconds (the scroll-or-stay window),
    lower-third handle after it, captions low in the safe box.

    Wrapping is real, in two layers. Every event is broken here with
    explicit \\N breaks by conservative estimated width (a token too
    wide on its own is hard-split), because \\pos placement with
    WrapStyle 2 -- the first version of this -- wraps nothing at all
    and a 30-character hook rendered off-frame. WrapStyle is now 0
    with the safe zone as the style margins, so libass itself re-wraps
    if the rendering machine's font is wider than the estimate
    (verified on FFmpeg 8.1.2/libass: WrapStyle 0 wraps inside the
    margins even with \\pos). Text that still cannot fit -- a hook
    past three lines, a handle past one, a word past three -- is a
    problem to shorten, never silently truncated or shipped off-frame.

    The returned "layout" carries every event's estimated box, so
    self_eval computes the safe-area check from numbers instead of
    asserting it. It stays an estimate until a person watches the
    preview on the rendering machine's font.
    """
    word_problems = validate_words(words)
    problems = list(word_problems)
    colours = {}
    for name, value in (("fg", fg), ("outline", outline),
                        ("highlight", highlight)):
        colours[name] = _hex_colour(value)
        if colours[name] is None:
            problems.append(f"{name} colour {value!r} refused: "
                            "'#RGB' or '#RRGGBB' hex only")
    ratio = None
    if all(colours.values()):
        ratio = contrast(colours["fg"], colours["outline"])
        for name in ("fg", "highlight"):
            r = contrast(colours[name], colours["outline"])
            if r < 4.5:
                problems.append(f"{name} contrast {r:.1f}:1 against "
                                "its outline is under 4.5:1")
    cues = [] if word_problems else caption_cues(words)
    layout, events = [], []

    def plain_event(text, kind, y, anchor, max_lines, label):
        tokens = _ass_text(text).split()
        if not tokens:
            return None
        wrapped = _wrap(tokens, kind)
        if len(wrapped) > max_lines:
            problems.append(
                f"{label} needs {len(wrapped)} lines at "
                f"{_TEXT_STYLE[kind][0]}px and the safe zone holds "
                f"{max_lines}: shorten it, it will not be truncated "
                "or rendered off-frame")
            return None
        layout.append(_text_box(kind, wrapped, y, anchor))
        return "\\N".join(_line_texts(wrapped))

    hook_text = plain_event(hook, "hook", HOOK_Y, "top",
                            MAX_HOOK_LINES, "hook") if hook else None
    handle_text = plain_event(handle, "handle", LOWER_THIRD_Y, "center",
                              1, "handle") if handle else None
    for cue in cues:
        ws = cue["words"]
        wrapped = _wrap([_ass_text(w["word"]) for w in ws], "caption")
        if len(wrapped) > MAX_CAPTION_LINES:
            problems.append(
                f"caption at {cue['start']}s needs {len(wrapped)} "
                f"lines and the safe zone holds {MAX_CAPTION_LINES} "
                f"({cue['text'][:40]!r}...): edit the transcript "
                "word, it will not be rendered off-frame")
            continue
        layout.append(_text_box("caption", wrapped, CAPTION_Y))
        rendered = []
        for line in wrapped:
            parts = []
            for i, piece, first in line:
                if first:
                    nxt = (ws[i + 1]["start"] if i + 1 < len(ws)
                           else ws[i]["end"])
                    cs = max(1, int(round((nxt - ws[i]["start"]) * 100)))
                    parts.append(f"{{\\kf{cs}}}{piece}")
                else:
                    # Hard-split continuation: still the same karaoke
                    # syllable, so no new \\kf tag.
                    parts.append(piece)
            rendered.append(" ".join(parts))
        events.append((cue, "\\N".join(rendered)))
    outside = [e["kind"] for e in layout if not _box_inside(e["box"])]
    if outside:
        problems.append(f"estimated {outside} box outside the safe "
                        "zone; refusing to claim it fits")
    if problems:
        return {"problems": problems, "ass": None, "layout": layout}

    def colour(hexv):
        h = hexv[1:]
        return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}"

    def style(name, kind, primary, bold):
        fontsize, outline_w, shadow = _TEXT_STYLE[kind]
        return (f"Style: {name},DejaVu Sans,{fontsize},{primary},"
                f"{colour(colours['fg'])},{colour(colours['outline'])},"
                f"&H64000000,{bold},0,0,0,100,100,0,0,1,{outline_w},"
                f"{shadow},5,{SAFE_ZONE['x_min']},"
                f"{PLAY_RES[0] - SAFE_ZONE['x_max']},40,1")

    lines = [
        "[Script Info]", "ScriptType: v4.00+",
        f"PlayResX: {PLAY_RES[0]}", f"PlayResY: {PLAY_RES[1]}",
        "WrapStyle: 0", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, "
        "SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
        "MarginV, Encoding",
        # Primary = spoken (karaoke fill), Secondary = not yet spoken.
        style("Caption", "caption", colour(colours["highlight"]), -1),
        style("Hook", "hook", colour(colours["fg"]), -1),
        style("Handle", "handle", colour(colours["fg"]), 0),
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, "
        "MarginV, Effect, Text",
    ]
    if hook_text:
        lines.append(f"Dialogue: 2,{_ass_time(0)},{_ass_time(3.0)},Hook,,"
                     f"0,0,0,,{{\\an8\\pos({TEXT_X},{HOOK_Y})}}"
                     f"{hook_text}")
    if handle_text:
        lines.append(f"Dialogue: 1,{_ass_time(3.0)},{_ass_time(6.0)},"
                     f"Handle,,0,0,0,,{{\\pos({TEXT_X},{LOWER_THIRD_Y})}}"
                     f"{handle_text}")
    for cue, text in events:
        lines.append(f"Dialogue: 0,{_ass_time(cue['start'])},"
                     f"{_ass_time(cue['end'])},Caption,,0,0,0,,"
                     f"{{\\pos({TEXT_X},{CAPTION_Y})}}" + text)
    return {"problems": [], "ass": "\n".join(lines) + "\n", "cues": cues,
            "safe_zone": SAFE_ZONE, "caption_y": CAPTION_Y,
            "contrast": ratio, "layout": layout,
            "safe_area_estimate": {
                "inside": all(_box_inside(e["box"]) for e in layout),
                "events": len(layout),
                "basis": "conservative estimated boxes (wide-face "
                         "advances + 6% + outline/shadow); a person "
                         "watching the preview is the verdict"}}

def caption_qa(words, cues=None, max_cps=21):
    """Overlaps, dead gaps, reading speed, missing words, pre-post."""
    cues = caption_cues(words) if cues is None else cues
    problems, warnings = [], []
    for a, b in zip(cues, cues[1:]):
        if b["start"] < a["end"] - 0.001:
            problems.append(f"cues overlap at {b['start']}s")
        elif b["start"] - a["end"] > 2.0:
            warnings.append(f"{b['start'] - a['end']:.1f}s with no "
                            f"caption from {a['end']}s; intentional?")
    for c in cues:
        dur = c["end"] - c["start"]
        if dur > 0 and len(c["text"]) / dur > max_cps:
            warnings.append(f"cue at {c['start']}s reads at "
                            f"{len(c['text']) / dur:.0f} chars/s "
                            f"(over {max_cps}); too fast to read")
    shown = [w["word"] for c in cues for w in c["words"]]
    if shown != [w["word"] for w in words]:
        problems.append("caption words differ from the transcript "
                        "(missing, reordered or altered words)")
    return {"problems": problems, "warnings": warnings,
            "coverage": _r(len(shown) / len(words)) if words else 0,
            "check_before_post": [
                "names, numbers and Spanish accents read by a person "
                "(ASR gets these wrong quietly)",
                "hook says the real point in the first 3 seconds, "
                "no clickbait the clip does not deliver",
                "handle/lower third correct",
                "music licence + source recorded; synthetic media "
                "disclosed where used",
                "privacy share_check passed for what is on screen",
                "watched once with sound off, captions alone"]}


# --------------------------------------------------------------- export

def _filter_path(path):
    # Only ever called on a path _ass_path_problems accepted, so there
    # is nothing left to escape: the single quotes around it in the
    # filtergraph protect spaces, commas and brackets (verified on
    # FFmpeg 8.1.2), and the characters quotes cannot protect were
    # refused. Backslash is a Windows separator here, not an escape.
    return _norm_path(path)


def _ass_path_problems(path):
    """The one path that goes inside a filtergraph, kept on a leash.

    FFmpeg filter quoting has no escape for a single quote inside a
    single-quoted value: "\\'" ends the quote, so a path like
    "edit/x',negate" injects filters and ";movie=..." pulls in
    arbitrary sources (proved on FFmpeg 8.1.2 in review), while an
    innocent "edit/it's.ass" simply breaks. Refusing the quote is
    the honest fix; inventing escaping FFmpeg does not have is how
    the hole happened. Colon (option separator / protocol / drive),
    control characters and ".." go the same way, and the file must
    be a relative .ass under edit/ -- run FFmpeg from the clip folder.
    """
    p, raw = [], str(path)
    if "'" in raw:
        p.append("caption path must not contain a single quote: "
                 "FFmpeg filter quoting cannot escape one, so rename "
                 "the file (edit/captions.ass)")
    if _has_control(raw):
        p.append("caption path must not contain control characters")
    norm = _norm_path(raw)
    parts = norm.split("/")
    if ":" in norm:
        p.append("caption path must be relative, with no ':' "
                 "(no drive, protocol or filter option)")
    if norm.startswith("/") or ".." in parts:
        p.append("caption path must be relative and contain no ..")
    if not parts or parts[0].casefold() != "edit" or len(parts) < 2:
        p.append("captions must live under edit/, relative to the "
                 "clip folder FFmpeg runs in")
    if not norm.casefold().endswith(".ass"):
        p.append("caption path must end in .ass")
    return p


def _segment_problems(segs):
    """Keep segments as data, checked -- they are interpolated into a
    filtergraph, so a string segment must be a problem, never a
    TypeError and never filter text."""
    if not isinstance(segs, list) or not segs:
        return ["no keep segments to render"]
    p, prev_end = [], 0.0
    for i, s in enumerate(segs):
        if (not isinstance(s, dict) or not _num(s.get("start"))
                or not _num(s.get("end")) or s["start"] < 0
                or s["end"] <= s["start"]):
            p.append(f"keep segment {i}: need numbers, 0 <= start < end")
            continue
        if s["start"] < prev_end - 0.001:
            p.append(f"keep segment {i}: overlaps or out of order")
        prev_end = max(prev_end, s["end"])
    return p


def export_plan(plan, output, ass_path=None, music=None, fit="pad",
                encoder="libx264", kind="preview", preview_approved=False,
                measured=None):
    """FFmpeg argv, gated: approved plan, preview before final.

    fit='pad' is the default because a silent centre crop can cut a
    face out of a landscape clip; 'crop' must be asked for and carries
    that warning. Stretching is refused. Music needs licence+source
    (the reel_studio checklist, enforced here at export) and is ducked
    under speech, never laid over it at full level.
    """
    if not isinstance(plan, dict):
        return {"problems": ["plan must be a cut-plan object"],
                "argv": None, "execute": False}
    problems = list(output_path_problems(plan.get("source", ""), output))
    if not str(plan.get("source", "")).strip() \
            or str(plan.get("source", "")).startswith("-") \
            or _has_control(plan.get("source", "")):
        problems.append("source path required, and must not start "
                        "with '-' or contain control characters")
    if ass_path is not None:
        problems += _ass_path_problems(ass_path)
    if plan.get("status") != "approved":
        problems.append("render refused: the cut plan is "
                        f"{plan.get('status')}, not approved")
    if kind not in ("preview", "final"):
        problems.append("kind must be preview or final")
    if kind == "final" and not preview_approved:
        problems.append("final render refused: preview first, render "
                        "the final only on the user's yes")
    if fit not in ("pad", "crop"):
        problems.append("fit must be pad or crop; stretching people "
                        "to 9:16 is refused")
    if encoder not in ENCODERS:
        problems.append(f"encoder must be one of {sorted(ENCODERS)}")
    if music is not None and not isinstance(music, dict):
        problems.append("music must be an object with path, licence "
                        "and source")
        music = None
    if music and not all(str(music.get(k, "")).strip()
                         for k in ("licence", "source", "path")):
        problems.append("music blocked: path + licence + source are "
                        "required at export, and whitespace is not a "
                        "licence; 'found online' is not one either")
    if music and (str(music.get("path", "")).startswith("-")
                  or _has_control(music.get("path", ""))):
        problems.append("music path must not start with '-' or "
                        "contain control characters")
    loud = None
    if measured is not None:
        loud = loudnorm_filter(measured)
        problems += loud["problems"]
    segs = plan.get("keep_segments")
    problems += _segment_problems(segs)
    if problems:
        return {"problems": problems, "argv": None, "execute": False}

    w, h = (540, 960) if kind == "preview" else PLAY_RES
    graph, labels = [], []
    for i, s in enumerate(segs):
        graph.append(f"[0:v]trim=start={_r(s['start'])}:end={_r(s['end'])},"
                     f"setpts=PTS-STARTPTS[v{i}]")
        graph.append(f"[0:a]atrim=start={_r(s['start'])}:end={_r(s['end'])},"
                     f"asetpts=PTS-STARTPTS,afade=t=in:d=0.03,"
                     f"afade=t=out:st={_r(max(0.0, s['end'] - s['start'] - 0.03))}"
                     f":d=0.03[a{i}]")
        labels.append(f"[v{i}][a{i}]")
    graph.append("".join(labels)
                 + f"concat=n={len(segs)}:v=1:a=1[vc][ac]")
    if fit == "pad":
        frame = (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                 f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30")
    else:
        frame = (f"scale={w}:{h}:force_original_aspect_ratio=increase,"
                 f"crop={w}:{h},setsar=1,fps=30")
    if ass_path:
        frame += f",subtitles='{_filter_path(ass_path)}'"
    graph.append(f"[vc]{frame}[vout]")
    voice = "[ac]"
    if loud and loud["filter"]:
        graph.append(f"[ac]{loud['filter']}[aloud]")
        voice = "[aloud]"
    if music:
        # Duck the bed under speech instead of guessing a fixed level.
        graph.append(f"{voice}asplit=2[avoice][akey]")
        graph.append("[1:a]aloop=loop=-1:size=2147483647,volume=0.35[abed]")
        graph.append("[abed][akey]sidechaincompress=threshold=0.03:"
                     "ratio=8:attack=20:release=300[aduck]")
        graph.append("[avoice][aduck]amix=inputs=2:duration=first:"
                     "normalize=0[aout]")
    else:
        graph.append(f"{voice}anull[aout]")
    argv = ["ffmpeg", "-y", "-i", str(plan["source"])]
    if music:
        argv += ["-i", str(music["path"])]
    argv += ["-filter_complex", ";".join(graph),
             "-map", "[vout]", "-map", "[aout]",
             "-c:v", encoder, "-pix_fmt", "yuv420p", "-r", "30"]
    if encoder == "libx264":
        argv += ["-preset", "veryfast" if kind == "preview" else "medium",
                 "-crf", "28" if kind == "preview" else "20"]
    argv += ["-c:a", "aac", "-ar", str(SAMPLE_RATE), "-b:a", "192k",
             "-movflags", "+faststart", str(output)]
    return {"problems": [], "argv": argv, "execute": False, "kind": kind,
            "size": [w, h], "fps": 30,
            "encoder_licence": ENCODERS[encoder],
            "warnings": (["centre crop can cut faces/edges out of a "
                          "landscape clip; check the preview frame by "
                          "frame"] if fit == "crop" else [])
            + ([] if measured else
               ["no measured loudnorm supplied: measure the edited "
                "voice-only timeline with loudnorm_measure_argv "
                "first (never the raw source), one-pass guessing is "
                "not -14 LUFS"])
            + (["the ducked music bed is mixed after loudnorm, so the "
                "final file will sit above the voice-only -14 LUFS "
                "by however much the bed adds; re-measure the final "
                "file and feed that number to self_eval"]
               if music and measured else []),
            "music": ({"licence": music["licence"],
                       "source": music["source"], "ducked": True}
                      if music else None),
            "next": "user watches the preview; final only on yes"
                    if kind == "preview" else
                    "self_eval, then the user posts it -- nothing here "
                    "posts anywhere"}


def self_eval(plan, probe=None, measured_i=None, caption_coverage=None,
              captions=None, source_sha256_now=None):
    """Honest post-render checklist; stops looping after 3 revisions.

    Nothing here passes by construction. Safe areas are computed from
    the caption layout's estimated boxes (pass the ass_captions
    result as captions=), and the source is "untouched" only when a
    fresh hash of the file matches the plan's. Without those inputs
    both are UNVERIFIED, and UNVERIFIED is never ready. measured_i
    must be measured on the final file: a music bed mixed after
    loudnorm shifts it above the voice-only number.
    """
    plan = plan if isinstance(plan, dict) else {}
    checks = []
    def add(name, ok, detail):
        checks.append({"check": name,
                       "state": "UNVERIFIED" if ok is None
                       else "pass" if ok else "fail", "detail": detail})
    add("duration", None if not probe else
        abs((probe.get("duration_s") or 0)
            - plan.get("edited_duration_s", 0)) <= 0.5,
        f"edited plan {plan.get('edited_duration_s')}s vs rendered "
        f"{(probe or {}).get('duration_s')}")
    add("loudness", None if not _num(measured_i) else
        abs(measured_i - LOUDNESS_I) <= 1.0,
        f"target {LOUDNESS_I} LUFS, measured on the final file: "
        f"{measured_i}")
    add("caption coverage", None if not _num(caption_coverage) else
        caption_coverage >= 0.99, f"coverage {caption_coverage}")
    layout = (captions or {}).get("layout") \
        if isinstance(captions, dict) else None
    if not isinstance(layout, list) or not layout or not all(
            isinstance(e, dict) and isinstance(e.get("box"), dict)
            for e in layout):
        add("safe areas", None,
            "no caption layout supplied, so nothing was measured; "
            "pass the ass_captions result, and a person still "
            "watches the preview")
    else:
        outside = [e.get("kind") for e in layout
                   if not _box_inside(e["box"])]
        add("safe areas", not outside,
            f"{len(layout)} estimated text boxes against "
            f"x{SAFE_ZONE['x_min']}-{SAFE_ZONE['x_max']} "
            f"y{SAFE_ZONE['y_min']}-{SAFE_ZONE['y_max']}"
            + (f"; outside: {outside}" if outside else
               "; conservative estimate, a person watching the "
               "preview on the real font is the verdict"))
    recorded = str(plan.get("source_sha256", "")).lower()
    add("source untouched",
        None if not source_sha256_now or not recorded
        else str(source_sha256_now).lower() == recorded,
        f"source SHA-256 recorded ({recorded[:12]}…), outputs under "
        "edit/ only; " + ("re-hash the source file to prove it"
                          if not source_sha256_now else
                          "compared with a fresh hash of the file"))
    revisions = plan.get("revisions", 0)
    return {"checks": checks,
            "ready": all(c["state"] == "pass" for c in checks),
            "revisions": revisions, "max_revisions": MAX_REVISIONS,
            "stop": ("revision limit reached; ask the user instead of "
                     "looping" if revisions >= MAX_REVISIONS else None)}
