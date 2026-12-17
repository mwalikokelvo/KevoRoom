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
CAPTION_Y = 1120          # within ~1000..1240, inside the safe zone
HOOK_Y = 360
LOWER_THIRD_Y = 1240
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


def _norm_path(p):
    p = str(p).replace("\\", "/")
    p = re.sub(r"/+", "/", p)
    while p.startswith("./"):
        p = p[2:]
    return p.rstrip("/")


def output_path_problems(source, output):
    """Source-untouched invariant for any path this pipeline writes."""
    p, src, out = [], _norm_path(source), _norm_path(output)
    if not out:
        return ["output path required"]
    if ".." in out.split("/"):
        p.append("output path must not contain ..")
    if out.casefold() == src.casefold():
        p.append("refused: output would overwrite the source clip")
    parts = out.split("/")
    if "edit" not in parts[:-1]:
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


def stt_plan(audio_path, language="auto", engine="whisper.cpp",
             accuracy=False, model=None, output="edit/transcript",
             cloud_opt_in=False, privacy_ack=False):
    """Local STT spec/argv. Cloud is refused by default, always.

    Cloud transcription needs BOTH an explicit opt-in for this one
    clip and acknowledgement that the audio leaves the device. Even
    then this returns a spec, never a key and never an upload.
    """
    model = model or STT_MODELS["accuracy" if accuracy else "default"]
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
    if model.endswith(".en") and language not in ("en",):
        problems.append(
            f"English-only model {model} refused for language "
            f"{language!r}: use a multilingual model "
            f"({STT_MODELS['default']} or {STT_MODELS['accuracy']})")
    problems += output_path_problems(audio_path, output + ".json")
    if problems:
        return {"problems": problems, "argv": None, "execute": False}
    if engine == "whisper.cpp":
        argv = ["whisper-cli", "-m", f"models/ggml-{model}.bin",
                "-f", str(audio_path), "-l", language,
                "--output-json-full", "--word-thold", "0.01",
                "-of", output]
    else:
        argv = ["faster-whisper", str(audio_path), "--model", model,
                "--language", language, "--word-timestamps", "true",
                "--output-format", "json", "--output-dir", "edit"]
    return {"problems": [], "argv": argv, "execute": False,
            "engine": engine, "model": model, "language": language,
            "local": True,
            "note": "model download is a separate gated slice: pinned "
                    "version + SHA-256 verified before first use, "
                    "on the user's tap; word timestamps are estimates, "
                    "the transcript stays editable"}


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
                         "sample_rate": SAMPLE_RATE, "passes": 2}}


def loudnorm_measure_argv(path):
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
        m = {k: float(measured[k]) for k in need}
    except (KeyError, TypeError, ValueError):
        return {"problems": [f"measured loudnorm JSON needs {need}"],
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

def caption_cues(words, max_words=4, max_chars=28):
    cues, cur = [], []
    for w in words:
        text = " ".join(x["word"] for x in cur + [w])
        if cur and (len(cur) >= max_words or len(text) > max_chars
                    or w["start"] - cur[-1]["end"] > 0.6):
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


def _ass_text(text):
    # Escape ASS override syntax; never touch the letters themselves,
    # so accents, n-tilde and inverted punctuation survive verbatim.
    return (str(text).replace("\\", "\\\\").replace("{", "(")
            .replace("}", ")").replace("\n", " ").strip())


def ass_captions(words, hook=None, handle=None, fg="#FFFFFF",
                 outline="#000000", highlight="#FFD54A"):
    """Word-by-word karaoke ASS at 1080x1920, inside the safe zone.

    Hook title for the first 3 seconds (the scroll-or-stay window),
    lower-third handle after it, captions low in the safe box.
    """
    problems = validate_words(words)
    try:
        ratio = contrast(fg, outline)
        if ratio < 4.5:
            problems.append(f"caption contrast {ratio:.1f}:1 against its "
                            "outline is under 4.5:1")
    except ValueError as e:
        problems.append(str(e))
        ratio = None
    if problems:
        return {"problems": problems, "ass": None}

    def colour(hexv):
        h = hexv.lstrip("#")
        return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}".upper()

    lines = [
        "[Script Info]", "ScriptType: v4.00+",
        f"PlayResX: {PLAY_RES[0]}", f"PlayResY: {PLAY_RES[1]}",
        "WrapStyle: 2", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, "
        "SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
        "MarginV, Encoding",
        # Primary = spoken (karaoke fill), Secondary = not yet spoken.
        f"Style: Caption,DejaVu Sans,64,{colour(highlight)},"
        f"{colour(fg)},{colour(outline)},&H64000000,-1,0,0,0,100,100,0,0,"
        f"1,4,2,5,{SAFE_ZONE['x_min']},"
        f"{PLAY_RES[0] - SAFE_ZONE['x_max']},40,1",
        f"Style: Hook,DejaVu Sans,76,{colour(fg)},{colour(fg)},"
        f"{colour(outline)},&H64000000,-1,0,0,0,100,100,0,0,1,5,2,5,"
        f"{SAFE_ZONE['x_min']},{PLAY_RES[0] - SAFE_ZONE['x_max']},40,1",
        f"Style: Handle,DejaVu Sans,40,{colour(fg)},{colour(fg)},"
        f"{colour(outline)},&H64000000,0,0,0,0,100,100,0,0,1,3,1,5,"
        f"{SAFE_ZONE['x_min']},{PLAY_RES[0] - SAFE_ZONE['x_max']},40,1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, "
        "MarginV, Effect, Text",
    ]
    cues = caption_cues(words)
    if hook:
        lines.append(f"Dialogue: 2,{_ass_time(0)},{_ass_time(3.0)},Hook,,"
                     f"0,0,0,,{{\\pos({TEXT_X},{HOOK_Y})}}"
                     f"{_ass_text(hook)}")
    if handle:
        lines.append(f"Dialogue: 1,{_ass_time(3.0)},{_ass_time(6.0)},"
                     f"Handle,,0,0,0,,{{\\pos({TEXT_X},{LOWER_THIRD_Y})}}"
                     f"{_ass_text(handle)}")
    for cue in cues:
        parts = []
        ws = cue["words"]
        for i, w in enumerate(ws):
            nxt = ws[i + 1]["start"] if i + 1 < len(ws) else w["end"]
            cs = max(1, int(round((nxt - w["start"]) * 100)))
            parts.append(f"{{\\kf{cs}}}{_ass_text(w['word'])}")
        lines.append(f"Dialogue: 0,{_ass_time(cue['start'])},"
                     f"{_ass_time(cue['end'])},Caption,,0,0,0,,"
                     f"{{\\pos({TEXT_X},{CAPTION_Y})}}"
                     + " ".join(parts))
    return {"problems": [], "ass": "\n".join(lines) + "\n", "cues": cues,
            "safe_zone": SAFE_ZONE, "caption_y": CAPTION_Y,
            "contrast": ratio}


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
    return (str(path).replace("\\", "/").replace(":", "\\:")
            .replace("'", "\\'"))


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
    problems = list(output_path_problems(plan.get("source", ""), output))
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
    if music and not (music.get("licence") and music.get("source")
                      and music.get("path")):
        problems.append("music blocked: path + licence + source are "
                        "required at export; 'found online' is not a "
                        "licence")
    loud = None
    if measured is not None:
        loud = loudnorm_filter(measured)
        problems += loud["problems"]
    segs = plan.get("keep_segments") or []
    if not segs:
        problems.append("no keep segments to render")
    if problems:
        return {"problems": problems, "argv": None, "execute": False}

    w, h = (540, 960) if kind == "preview" else PLAY_RES
    graph, labels = [], []
    for i, s in enumerate(segs):
        graph.append(f"[0:v]trim=start={s['start']}:end={s['end']},"
                     f"setpts=PTS-STARTPTS[v{i}]")
        graph.append(f"[0:a]atrim=start={s['start']}:end={s['end']},"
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
               ["no measured loudnorm supplied: run "
                "loudnorm_measure_argv first, one-pass guessing is "
                "not -14 LUFS"]),
            "music": ({"licence": music["licence"],
                       "source": music["source"], "ducked": True}
                      if music else None),
            "next": "user watches the preview; final only on yes"
                    if kind == "preview" else
                    "self_eval, then the user posts it -- nothing here "
                    "posts anywhere"}


def self_eval(plan, probe=None, measured_i=None, caption_coverage=None):
    """Honest post-render checklist; stops looping after 3 revisions."""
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
    add("loudness", None if measured_i is None else
        abs(measured_i - LOUDNESS_I) <= 1.0,
        f"target {LOUDNESS_I} LUFS, measured {measured_i}")
    add("caption coverage", None if caption_coverage is None else
        caption_coverage >= 0.99, f"coverage {caption_coverage}")
    add("safe areas", True,
        f"text inside x{SAFE_ZONE['x_min']}-{SAFE_ZONE['x_max']} "
        f"y{SAFE_ZONE['y_min']}-{SAFE_ZONE['y_max']} by construction; "
        "a person still watches the preview")
    add("source untouched", True,
        f"source SHA-256 recorded ({plan.get('source_sha256', '')[:12]}…), "
        "outputs under edit/ only")
    revisions = plan.get("revisions", 0)
    return {"checks": checks,
            "ready": all(c["state"] == "pass" for c in checks),
            "revisions": revisions, "max_revisions": MAX_REVISIONS,
            "stop": ("revision limit reached; ask the user instead of "
                     "looping" if revisions >= MAX_REVISIONS else None)}
