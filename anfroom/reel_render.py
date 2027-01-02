"""Reel Studio render execution: actually runs FFmpeg, or says why not.

Dec 27, 2026 functioning-honesty slice. reel_studio.render_plan() and
reel_pipeline.export_plan() only describe/gate argv (execute: False);
this module is the executor. It renders a storyboard to a real .mp4
with sound, verifies the result with ffprobe + volumedetect, and
returns a receipt. Nothing here uploads: upload stays the owner's tap.

Scene shape (in project["scenes"], same dicts render_receipt gates):
  visual: label (required by storyboard gate)
  duration_s: positive seconds
  sound: dialogue|ambient|foley|music (silent is rejected by the gate)
  exactly one visual source:
    color: "#rrggbb" solid scene (synthetic, labelled in receipt)
    image: path to a still image file
    video: path to a video file (its own audio is NOT used)
  exactly one sound source (source preflight only; scene evidence
  reported separately in the output receipt):
    audio: path to an audio file (preflight: audio stream and
           non-silent whole-source peak)
    tone_hz: 40..12000 generated sine (synthetic, labelled; for
             fixtures/placeholders, never claimed as dialogue/music)
  caption: optional text, burned in when burn_captions=True

The full render_receipt gate must pass first (long-first, sound-always,
EN+ES declared tracks, preview approved, local tools, no owner
face/voice). Tracks are caller-declared gate metadata; this render
writes one audio stream and the receipt says so.
"""
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile

from .reel_studio import HEX, render_receipt

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm"}
AUDIO_EXT = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac"}
SILENT_DB = -50.0  # max_volume at/below this counts as silent


def _audio_receipt(scene_count, peak):
    """Whole-file peak is evidence only for the whole-file interval."""
    single = scene_count == 1
    status = ("PEAK_DETECTED" if _num(peak) and peak > SILENT_DB
              else "SILENT" if (_num(peak) and peak <= SILENT_DB) or peak == float("-inf")
              else "UNVERIFIED")
    return {
        "output_peak_status": status,
        "scene_audio": [
            {"scene": i + 1, "status": status if single else "UNVERIFIED",
             "max_volume_db": peak if single and _num(peak) else None}
            for i in range(scene_count)
        ],
        "scene_audio_note": (
            "One scene spans the whole file; peak is not continuous audibility."
            if single else
            "The concatenated output has no independently measured scene boundaries; whole-file peak cannot prove individual scenes."
        ),
        "sound_always": "UNVERIFIED",
    }


def _num(v):
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and math.isfinite(v))


def _run(argv, timeout, cwd=None):
    return subprocess.run(argv, shell=False, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=timeout,
                          cwd=cwd)


def _probe(ffprobe, path, timeout=60):
    r = _run([ffprobe, "-v", "error", "-show_streams", "-show_format",
              "-of", "json", str(path)], timeout)
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except ValueError:
        return None


def _max_volume_db(ffmpeg, path, timeout=120):
    """Peak volume via volumedetect; None if unmeasurable, -inf if silent."""
    r = _run([ffmpeg, "-nostdin", "-i", str(path), "-vn", "-af",
              "volumedetect", "-f", "null", "-"], timeout)
    if r.returncode != 0:
        return None
    m = re.search(r"max_volume:\s*(-?inf|-?[\d.]+) dB", r.stderr or "")
    if not m:
        return None
    return float("-inf") if "inf" in m.group(1) else float(m.group(1))


def _input_problems(kind, raw, exts, output_abs):
    """Validate one caller-supplied input path. Returns (abs, problems)."""
    if not isinstance(raw, str) or not raw.strip():
        return None, [f"{kind} path must be a non-empty string"]
    if any(ord(c) < 32 for c in raw):
        return None, [f"{kind} path contains control characters"]
    if "://" in raw or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", raw):
        return None, [f"{kind} must be a local file path, never a URL/protocol"]
    ap = os.path.realpath(os.path.abspath(raw))
    if os.path.splitext(ap)[1].lower() not in exts:
        return None, [f"{kind} extension must be one of {sorted(exts)}"]
    if not os.path.isfile(ap):
        return None, [f"{kind} file does not exist: {raw}"]
    if ap == output_abs:
        return None, [f"{kind} file must not be the output file"]
    return ap, []


def _scene_problems(scenes, output_abs):
    """Render-specific validation. Returns (problems, normalized scenes)."""
    p, norm = [], []
    if not isinstance(scenes, list) or not scenes:
        return ["storyboard needs at least one scene"], []
    if len(scenes) > 64:
        p.append("storyboard over 64 scenes; split the render")
    total = 0.0
    for i, s in enumerate(scenes):
        if not isinstance(s, dict):
            p.append(f"scene {i}: must be an object")
            continue
        d = s.get("duration_s")
        if not _num(d) or not (0.1 <= d <= 600):
            p.append(f"scene {i}: duration_s must be 0.1..600 for render")
            d = 0.0
        total += float(d)
        vis = [k for k in ("color", "image", "video") if s.get(k) is not None]
        snd = [k for k in ("audio", "tone_hz") if s.get(k) is not None]
        entry = {"duration_s": float(d), "sound": s.get("sound"),
                 "caption": s.get("caption"), "synthetic": False}
        if len(vis) != 1:
            p.append(f"scene {i}: exactly one visual source "
                     "(color, image or video) required to render")
        elif vis[0] == "color":
            if not isinstance(s["color"], str) or not HEX.match(s["color"]):
                p.append(f"scene {i}: color must be #rrggbb")
            entry.update(visual_kind="color", color=s.get("color"),
                         synthetic=True)
        else:
            exts = IMAGE_EXT if vis[0] == "image" else VIDEO_EXT
            ap, probs = _input_problems(f"scene {i} {vis[0]}",
                                        s[vis[0]], exts, output_abs)
            p += probs
            entry.update(visual_kind=vis[0], visual_path=ap)
        if len(snd) != 1:
            p.append(f"scene {i}: sound-always gate — exactly one real "
                     "sound source (audio file or tone_hz) required; "
                     "a declared sound kind alone renders silent")
        elif snd[0] == "tone_hz":
            hz = s["tone_hz"]
            if not _num(hz) or not (40 <= hz <= 12000):
                p.append(f"scene {i}: tone_hz must be 40..12000")
            entry.update(sound_kind="tone", tone_hz=hz, synthetic=True)
        else:
            ap, probs = _input_problems(f"scene {i} audio", s["audio"],
                                        AUDIO_EXT, output_abs)
            p += probs
            entry.update(sound_kind="audio", audio_path=ap)
        cap = s.get("caption")
        if cap is not None and (not isinstance(cap, str) or len(cap) > 300):
            p.append(f"scene {i}: caption must be text of at most 300 chars")
        norm.append(entry)
    if total > 3600:
        p.append("render over 3600s total; split the render")
    return p, norm


def _srt(scenes):
    """Scene captions as SRT. Newlines/control chars stripped so caption
    text can never inject extra cues or timestamps."""
    out, t, n = [], 0.0, 0
    for s in scenes:
        d = s["duration_s"]
        text = re.sub(r"\s+", " ", str(s.get("caption") or "")).strip()
        text = "".join(c for c in text if ord(c) >= 32)
        if text:
            n += 1

            def ts(sec):
                ms = int(round(sec * 1000))
                h, ms = divmod(ms, 3600000)
                m, ms = divmod(ms, 60000)
                sec2, ms = divmod(ms, 1000)
                return f"{h:02d}:{m:02d}:{sec2:02d},{ms:03d}"

            out += [str(n), f"{ts(t)} --> {ts(t + d)}", text, ""]
        t += d
    return "\n".join(out), n


def render_project(project, output_path, width=1080, height=1920, fps=30,
                   burn_captions=False, overwrite=False,
                   ffmpeg_bin=None, ffprobe_bin=None):
    """Render a gated project to output_path (.mp4). Never uploads.

    Returns a receipt dict. executed is True only after FFmpeg ran and
    ffprobe + volumedetect verified duration, video+audio streams and
    a non-silent whole-file peak. Per-scene audio and continuous
    audibility are not inferred from that peak. Any failure removes only
    the generated partial and names the problem; nothing is faked.
    """
    receipt = {"executed": False, "upload": False,
               "upload_note": "never uploads; upload is the owner's tap",
               "output": None, "problems": [],
               "execution_scope": "standalone renderer helper; in-app execution UNVERIFIED",
               "sound_always": "UNVERIFIED"}
    ffmpeg = ffmpeg_bin or shutil.which("ffmpeg")
    ffprobe = ffprobe_bin or shutil.which("ffprobe")
    if not ffmpeg or not os.path.isfile(str(ffmpeg)):
        receipt["problems"].append(
            "blocker: ffmpeg not found on PATH; render cannot execute "
            "(install ffmpeg, then retry — no substitute render faked)")
        return receipt
    if not ffprobe or not os.path.isfile(str(ffprobe)):
        receipt["problems"].append(
            "blocker: ffprobe not found on PATH; render cannot be verified")
        return receipt

    gate = render_receipt(project)
    if not gate["ready_to_render"]:
        receipt["problems"] += [f"gate: {x}" for x in gate["problems"]]
        return receipt

    if not isinstance(output_path, str) or not output_path.strip():
        receipt["problems"].append("output_path must be a non-empty string")
        return receipt
    if any(ord(c) < 32 for c in output_path):
        receipt["problems"].append("output_path contains control characters")
        return receipt
    out_abs = os.path.abspath(output_path)
    if not out_abs.lower().endswith(".mp4"):
        receipt["problems"].append("output must end in .mp4")
        return receipt
    if os.path.islink(out_abs):
        receipt["problems"].append("output must not be a symlink")
        return receipt
    # Resolve symlinked parents so output==input cannot hide behind one.
    out_abs = os.path.join(os.path.realpath(os.path.dirname(out_abs)),
                           os.path.basename(out_abs))
    if os.path.exists(out_abs) and not overwrite:
        receipt["problems"].append(
            "output already exists; pass overwrite=True to replace it")
        return receipt
    if not os.path.isdir(os.path.dirname(out_abs) or "."):
        receipt["problems"].append("output folder does not exist")
        return receipt
    for name, v, lo, hi in (("width", width, 16, 3840),
                            ("height", height, 16, 3840),
                            ("fps", fps, 1, 60)):
        if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
            receipt["problems"].append(f"{name} must be an int {lo}..{hi}")
    if isinstance(width, int) and isinstance(height, int):
        if width % 2 or height % 2:
            receipt["problems"].append("width/height must be even (yuv420p)")
        if width * height > 3840 * 2160:
            receipt["problems"].append("frame area over 3840x2160 cap")
    if receipt["problems"]:
        return receipt

    problems, scenes = _scene_problems(project.get("scenes"), out_abs)
    receipt["problems"] += problems
    if burn_captions and not any(
            isinstance(s.get("caption"), str) and s["caption"].strip()
            for s in scenes):
        receipt["problems"].append(
            "burn_captions=True but no scene has caption text; "
            "refusing to claim burned captions that do not exist")
    if receipt["problems"]:
        return receipt

    # Source preflight only; not evidence of sound in the rendered scene.
    for i, s in enumerate(scenes):
        if s["sound_kind"] != "audio":
            continue
        probe = _probe(ffprobe, s["audio_path"])
        streams = (probe or {}).get("streams", [])
        if not any(st.get("codec_type") == "audio" for st in streams):
            receipt["problems"].append(
                f"scene {i}: audio file has no audio stream")
            continue
        peak = _max_volume_db(ffmpeg, s["audio_path"])
        status = _audio_receipt(1, peak)["output_peak_status"]
        if status == "SILENT":
            receipt["problems"].append(
                f"scene {i}: audio file is silent "
                f"(max_volume {peak} dB); silent is rejected")
        elif status != "PEAK_DETECTED":
            receipt["problems"].append(f"scene {i}: source audio peak UNVERIFIED")
    if receipt["problems"]:
        return receipt

    total = sum(s["duration_s"] for s in scenes)
    inputs, graph, labels = [], [], []
    idx = 0
    for i, s in enumerate(scenes):
        d = s["duration_s"]
        if s["visual_kind"] == "color":
            inputs += ["-f", "lavfi", "-i",
                       f"color=c=0x{s['color'][1:]}:s={width}x{height}"
                       f":r={fps}:d={d}"]
        elif s["visual_kind"] == "image":
            inputs += ["-loop", "1", "-framerate", str(fps), "-t", str(d),
                       "-i", s["visual_path"]]
        else:
            inputs += ["-t", str(d), "-i", s["visual_path"]]
        v_idx = idx
        idx += 1
        if s["sound_kind"] == "tone":
            inputs += ["-f", "lavfi", "-i",
                       f"sine=frequency={float(s['tone_hz'])}:duration={d}"
                       ":sample_rate=48000"]
        else:
            inputs += ["-t", str(d), "-i", s["audio_path"]]
        a_idx = idx
        idx += 1
        graph.append(
            f"[{v_idx}:v]scale={width}:{height}"
            ":force_original_aspect_ratio=increase,"
            f"crop={width}:{height},fps={fps},setsar=1,format=yuv420p,"
            # A video shorter than its scene holds its last frame
            # instead of stalling concat; trim caps every source.
            f"tpad=stop_mode=clone:stop_duration={d},trim=0:{d},"
            f"setpts=PTS-STARTPTS[v{i}]")
        vol = ",volume=-18dB" if s["sound_kind"] == "tone" else ""
        graph.append(
            f"[{a_idx}:a]aresample=48000{vol},apad,atrim=0:{d},"
            f"asetpts=PTS-STARTPTS[a{i}]")
        labels.append(f"[v{i}][a{i}]")
    graph.append("".join(labels) +
                 f"concat=n={len(scenes)}:v=1:a=1[vcat][acat]")
    v_label = "[vcat]"
    if burn_captions:
        # Fixed relative filename inside a temp cwd: caption path can
        # never inject filtergraph syntax (see reel_pipeline notes).
        graph.append("[vcat]subtitles=filename='captions.srt'[vout]")
        v_label = "[vout]"

    tmp_fd, tmp_path = tempfile.mkstemp(
        dir=os.path.dirname(out_abs), prefix=".reel-render-", suffix=".mp4")
    os.close(tmp_fd)
    argv = [ffmpeg, "-nostdin", "-y", *inputs,
            "-filter_complex", ";".join(graph),
            "-map", v_label, "-map", "[acat]",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-b:a", "160k",
            "-t", str(total), "-movflags", "+faststart", tmp_path]
    timeout = int(min(1800, 120 + total * 10))
    try:
        with tempfile.TemporaryDirectory(
                prefix=".reel-captions-",
                dir=os.path.dirname(out_abs)) as td:
            if burn_captions:
                srt, _ = _srt(scenes)
                with open(os.path.join(td, "captions.srt"), "w",
                          encoding="utf-8") as fh:
                    fh.write(srt)
            try:
                run = _run(argv, timeout, cwd=td)
            except subprocess.TimeoutExpired:
                receipt["problems"].append(
                    f"ffmpeg timed out after {timeout}s; partial deleted")
                return receipt
        if run.returncode != 0:
            tail = (run.stderr or "").strip().splitlines()[-3:]
            receipt["problems"].append(
                "ffmpeg failed: " + " | ".join(tail))
            return receipt

        probe = _probe(ffprobe, tmp_path)
        streams = (probe or {}).get("streams", [])
        kinds = sorted(st.get("codec_type") for st in streams)
        try:
            probed = float(probe["format"]["duration"])
        except (TypeError, KeyError, ValueError):
            probed = None
        if "video" not in kinds or "audio" not in kinds:
            receipt["problems"].append(
                f"verification failed: output streams {kinds}, "
                "need video+audio")
            return receipt
        if probed is None or abs(probed - total) > max(0.6, total * 0.05):
            receipt["problems"].append(
                f"verification failed: probed duration {probed}s vs "
                f"storyboard {total}s")
            return receipt
        peak = _max_volume_db(ffmpeg, tmp_path)
        receipt.update(_audio_receipt(len(scenes), peak))
        if receipt["output_peak_status"] != "PEAK_DETECTED":
            if receipt["output_peak_status"] == "SILENT":
                receipt["problems"].append(
                    f"verification failed: rendered audio is silent "
                    f"(max_volume {peak} dB)")
            else:
                receipt["problems"].append("verification failed: rendered audio peak UNVERIFIED")
            return receipt

        os.replace(tmp_path, out_abs)
        tmp_path = None
        digest = hashlib.sha256()
        with open(out_abs, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
        receipt.update({
            "executed": True,
            "output": out_abs,
            "bytes": os.path.getsize(out_abs),
            "sha256": digest.hexdigest(),
            "duration_s": probed,
            "storyboard_s": total,
            "streams": kinds,
            "audio_max_volume_db": peak,
            "captions_burned": bool(burn_captions),
            "synthetic_scenes": sum(1 for s in scenes if s["synthetic"]),
            "scenes": len(scenes),
            "format": project.get("format"),
            "renderer": "system ffmpeg subprocess, libx264 (GPL; "
                        "see REEL_PIPELINE.md licence note)",
            "tracks_note": "EN+ES are caller-declared gate metadata; "
                           "this render writes one audio stream",
            "gate_receipt": gate["receipt"],
        })
        return receipt
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)


def synthetic_project():
    """Labelled synthetic fixture project: colour scenes + generated
    tones + captions. Proof/demo only — never claimed as real content,
    dialogue or music. Long format, preview approved, no owner tap."""
    sheet = {"name": "Synthetic fixture", "palette": {"bg": "#123456"},
             "type": {"font": "sans"}, "transitions": ["cut"],
             "caption_style": {"size": 42}, "cuts": "hard cuts",
             "motion": "static", "sound": "ambient tone",
             "provenance": "original style, mechanisms only, not a clone"}
    return {
        "folders": ["raw", "style-reference", "export"],
        "style_sheet": sheet, "format": "long",
        "scenes": [
            {"visual": "synthetic scene one", "duration_s": 1.0,
             "sound": "ambient", "mouth_closed": True,
             "color": "#123456", "tone_hz": 440,
             "caption": "Synthetic scene one"},
            {"visual": "synthetic scene two", "duration_s": 1.5,
             "sound": "ambient", "mouth_closed": True,
             "color": "#654321", "tone_hz": 660,
             "caption": "Synthetic scene two"},
        ],
        "tracks": {"en": True, "es": True}, "tools": ["ffmpeg"],
        "owner_face": False, "owner_voice": False,
        "preview_approved": True, "owner_tap": False,
        "flow_credits_today": 0,
    }
