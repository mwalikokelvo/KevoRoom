"""Original reel studio core (Dec 15, 2026 video harvest).

Mechanisms learned, style/content not cloned: workspace folders,
master style sheet, storyboard, captions, export metadata.
Render-plan only: no execution, no network, no Edge-TTS (voice/service
rights not cleared). Use own voice or licensed local TTS.
"""
import re

ALLOWED_TTS = {"own_voice", "kokoro", "piper", "chatterbox"}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def validate_style_sheet(sheet):
    """Return list of problems; empty means valid original style sheet."""
    p = []
    if not isinstance(sheet, dict):
        return ["style sheet must be an object"]
    for k in ("name", "palette", "type", "transitions", "caption_style",
              "provenance"):
        if not sheet.get(k):
            p.append(f"missing {k}")
    pal = sheet.get("palette") or {}
    for k, v in pal.items():
        if not HEX.match(str(v)):
            p.append(f"palette.{k} must be #rrggbb")
    prov = str(sheet.get("provenance", "")).lower()
    if "original" not in prov:
        p.append("provenance must state original style, mechanisms only")
    if "clone" in prov and not any(x in prov for x in
            ("not a clone", "no clone", "not cloning", "never clone")):
        p.append("cloning another creator's style is refused")
    return p


def validate_storyboard(scenes):
    p, t = [], 0.0
    if not scenes:
        return ["storyboard needs at least one scene"]
    for i, s in enumerate(scenes):
        if not s.get("visual"):
            p.append(f"scene {i}: missing visual")
        d = s.get("duration_s", 0)
        if isinstance(d, bool) or not isinstance(d, (int, float)) or not (d == d) or d in (float("inf"), float("-inf")) or d <= 0:
            p.append(f"scene {i}: duration_s must be positive")
        else:
            t += d
        if s.get("tts") and s["tts"] not in ALLOWED_TTS:
            p.append(f"scene {i}: tts {s['tts']} not cleared; use own voice "
                     "or licensed local TTS, never Edge-TTS")
    if t > 180:
        p.append("reel over 180s; split or shorten")
    return p


def _ts(sec, vtt=False):
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    sep = "." if vtt else ","
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def captions(words, fmt="srt", max_chars=42, max_dur=4.0):
    """Chunk Whisper-style word timestamps [{word,start,end}] to SRT/VTT."""
    words = [w for w in words if w.get("start", -1) >= 0 and w.get("end", -1) >= w.get("start", 0)]
    cues, cur = [], []
    for w in words:
        if cur and (len(" ".join(x["word"] for x in cur)) + 1 + len(w["word"])
                    > max_chars or w["end"] - cur[0]["start"] > max_dur):
            cues.append(cur)
            cur = []
        cur.append(w)
    if cur:
        cues.append(cur)
    vtt = fmt == "vtt"
    out = ["WEBVTT", ""] if vtt else []
    for i, c in enumerate(cues, 1):
        if not vtt:
            out.append(str(i))
        out.append(f"{_ts(c[0]['start'], vtt)} --> {_ts(c[-1]['end'], vtt)}")
        out.append(" ".join(x["word"] for x in c))
        out.append("")
    return "\n".join(out)


def export_metadata(title, description, tags, assets):
    """Metadata + disclosure + per-asset licence checklist."""
    problems = []
    for a in assets:
        if not a.get("licence") or not a.get("source"):
            problems.append(f"asset {a.get('name','?')}: licence+source required")
        tool = re.sub(r"[^a-z]", "", str(a.get("tool", "")).lower())
        if "edgetts" in tool or "microsoftedge" in tool:
            problems.append("Edge-TTS not cleared for narration")
    return {
        "title": title.strip(), "description": description.strip(),
        "tags": sorted({t.strip().lower().lstrip("#") for t in tags if t.strip()}),
        "disclosure": "Original creation. AI/synthetic media disclosed where "
                      "used; style is original, mechanisms learned only.",
        "licence_checklist": assets, "problems": problems,
        "ready": not problems and bool(title.strip()),
    }


def validate_workspace(folders):
    need = {"raw", "style", "export"}
    have = {str(f).strip().lower() for f in folders}
    return [f"missing folder: {n}" for n in sorted(need - have)]


def render_plan(scenes, style_sheet):
    """Describe FFmpeg/HyperFrames steps; never execute here."""
    problems = validate_style_sheet(style_sheet) + validate_storyboard(scenes)
    return {
        "problems": problems,
        "steps": [
            "HyperFrames (Apache-2.0): HTML motion graphics per scene",
            "FFmpeg: cuts/concat; check build licence (LGPL vs GPL/libx264)",
            "Whisper (MIT): word timestamps -> captions() SRT/VTT",
            "Voice: own voice or licensed local TTS; Edge-TTS excluded",
            "Export metadata + synthetic disclosure + licence checklist",
        ],
        "total_s": sum(s["duration_s"] for s in scenes
                       if isinstance(s.get("duration_s"), (int, float))
                       and not isinstance(s.get("duration_s"), bool)),
        "execute": False,
    }
