"""Style Lab: study top-performing short videos and turn them into a reusable style profile.

For every reference video we measure hard numbers (length, speech pace, cuts per
minute, the hook line, views/likes when the platform gives them) and grab a few
frames. Claude then looks at all of it together and writes a style profile:
what kind of moments win, how hooks are phrased, caption look, framing, length.
The profile maps straight onto Clip Engine settings.
"""
from __future__ import annotations

import base64
import json
import re
import shutil
import statistics
import time
import traceback
import uuid
from pathlib import Path

from . import edit_analysis, grade, guide, media
from .captions import PRESETS as CAPTION_PRESETS
from .config import FFMPEG, WORKSPACE
from .music import MOODS
from .sfx import CATEGORIES as SFX_KINDS
from .moments import has_ai
from .transcribe import transcribe

STYLES_DIR = WORKSPACE / "styles"
STYLES_DIR.mkdir(parents=True, exist_ok=True)
MAX_VIDEOS = 12
FRAMES_PER_VIDEO = 5


# ---------------------------------------------------------------- state ----

class Style:
    def __init__(self, sid: str):
        self.id = sid
        self.dir = STYLES_DIR / sid
        self.file = self.dir / "style.json"

    def load(self) -> dict:
        return json.loads(self.file.read_text(encoding="utf-8"))

    def save(self, **updates) -> dict:
        data = self.load() if self.file.exists() else {}
        data.update(updates)
        data["updated"] = time.time()
        self.file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return data

    def log(self, msg: str) -> None:
        data = self.load()
        data.setdefault("log", []).append(f"{time.strftime('%H:%M:%S')} {msg}")
        data["log"] = data["log"][-80:]
        self.save(log=data["log"])


def create(name: str, urls: list[str]) -> Style:
    st = Style(time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4])
    st.dir.mkdir(parents=True)
    videos = [{"n": i + 1, "url": u, "status": "queued"} for i, u in enumerate(urls[:MAX_VIDEOS])]
    st.save(id=st.id, name=name or "Untitled style", created=time.time(), status="running",
            stage="queued", progress=0.0, videos=videos, profile=None, log=[])
    return st


def add_file(st: Style, filename: str, src_path: Path) -> None:
    data = st.load()
    n = len(data["videos"]) + 1
    vdir = st.dir / f"v{n:02d}"
    vdir.mkdir()
    dest = vdir / ("source" + (Path(filename).suffix.lower() or ".mp4"))
    shutil.move(str(src_path), dest)
    data["videos"].append({"n": n, "url": None, "file": filename, "status": "queued"})
    st.save(videos=data["videos"])


def get(sid: str) -> Style:
    st = Style(sid)
    if not st.file.exists():
        raise KeyError(sid)
    return st


def list_styles() -> list[dict]:
    out = []
    for d in sorted(STYLES_DIR.iterdir(), reverse=True):
        f = d / "style.json"
        if f.exists():
            s = json.loads(f.read_text(encoding="utf-8"))
            out.append({"id": s["id"], "name": s["name"], "status": s["status"], "stage": s.get("stage"),
                        "videos": len(s["videos"]), "has_profile": bool(s.get("profile")),
                        "engine": s.get("engine")})
    return out


def delete(sid: str) -> None:
    st = get(sid)
    shutil.rmtree(st.dir, ignore_errors=True)


# ------------------------------------------------------------- measuring ----

def cut_times(src: Path) -> list[float]:
    """Hard cuts via ffmpeg scene score on a downscaled stream."""
    p = media.run([FFMPEG, "-hide_banner", "-i", str(src), "-an", "-vf",
                   "scale=320:-2,select='gt(scene,0.22)',showinfo", "-f", "null", "-"])
    cuts: list[float] = []
    for t in (float(m) for m in re.findall(r"pts_time:([\d.]+)", p.stderr)):
        if not cuts or t - cuts[-1] > 0.4:     # ignore flicker / double hits
            cuts.append(t)
    return cuts


def grab_frames(src: Path, duration: float, out_dir: Path) -> list[str]:
    # hook-heavy sampling: two frames in the first 2 seconds, the rest spread out
    times = [0.4, 1.6] + [duration * f for f in (0.35, 0.6, 0.85)]
    names = []
    for i, t in enumerate(times[:FRAMES_PER_VIDEO]):
        name = f"frame_{i}.jpg"
        try:
            media.run([FFMPEG, "-hide_banner", "-y", "-ss", f"{min(t, max(duration - 0.1, 0)):.2f}", "-i", str(src),
                       "-frames:v", "1", "-vf", "scale=432:-2", "-q:v", "5", str(out_dir / name)])
            names.append(name)
        except RuntimeError:
            pass
    return names


def measure(vdir: Path, settings: dict) -> dict:
    src = next(p for p in vdir.glob("source.*") if p.suffix not in (".json", ".txt"))
    info = media.probe(src)
    meta = {}
    if (vdir / "source_info.json").exists():
        meta = json.loads((vdir / "source_info.json").read_text(encoding="utf-8"))
    dur = info["duration"] or 1
    words, hook, text = 0, "", ""
    layers: dict = {}
    if info["has_audio"]:
        wav = vdir / "audio.wav"
        if not wav.exists():
            media.extract_audio(src, wav, max_seconds=150)   # shorts are short; cap long ones
        tr = transcribe(wav, vdir / "transcript.json", settings.get("whisper_model", "base"))
        allw = [w for s in tr["segments"] for w in s["words"]]
        words = len(allw) * (dur / min(dur, 150))         # extrapolate pace for capped videos
        hook = " ".join(w["word"] for w in allw if w["start"] < 3.0)
        text = " ".join(s["text"] for s in tr["segments"])
        try:
            layers = edit_analysis.audio_layers(wav, allw)
        except Exception:  # noqa: BLE001 - measuring is best-effort
            layers = {}
    try:
        motion = edit_analysis.video_motion(src, info["width"], info["height"])
    except Exception:  # noqa: BLE001
        motion = {}
    try:
        trans = edit_analysis.transitions(src, vdir / "audio.wav" if info["has_audio"] else None)
    except Exception:  # noqa: BLE001
        trans = {}
    try:  # the timeline guide lanes (frames, sound hits, music level, beat)
        allw = [w for s in json.loads((vdir / "transcript.json").read_text(encoding="utf-8"))["segments"]
                for w in s["words"]] if (vdir / "transcript.json").exists() else []
        ln = guide.lanes(src, vdir, info, allw, vdir / "audio.wav" if info["has_audio"] else None,
                         shots=trans.get("transitions"), zooms=motion.get("zoom_times"))
        (vdir / "lanes.json").write_text(json.dumps(ln, ensure_ascii=False), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        (vdir / "lanes_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        print("lanes failed:", e)
    (vdir / "audio.wav").unlink(missing_ok=True)
    try:
        look = grade.sample_look(src, 0, min(dur, 150), 16)
    except Exception:  # noqa: BLE001
        look = None
    cuts = cut_times(src)
    frames = grab_frames(src, dur, vdir)
    views, likes = meta.get("view_count"), meta.get("like_count")
    return {
        "title": meta.get("title"), "uploader": meta.get("uploader") or meta.get("channel"),
        "platform": meta.get("extractor_key"), "views": views, "likes": likes,
        "comments": meta.get("comment_count"), "upload_date": meta.get("upload_date"),
        "description": (meta.get("description") or "")[:400], "tags": (meta.get("tags") or [])[:15],
        "duration": round(dur, 1), "width": info["width"], "height": info["height"],
        "words_per_sec": round(words / dur, 2), "cuts": len(cuts),
        "cuts_per_min": round(len(cuts) / dur * 60, 1),
        "first_cut": round(cuts[0], 2) if cuts else None,
        "hook": re.sub(r"\s+([,.!?%'\-])", r"\1", hook).strip(), "transcript": text[:2500], "frames": frames,
        "engagement": round(likes / views * 100, 2) if views and likes else None,
        **{k: motion.get(k) for k in ("zooms_per_min", "shakes_per_min", "flashes_per_min", "slow_zoom")},
        **{k: layers.get(k) for k in ("music", "music_level", "sfx_per_min", "median_pause", "long_pauses")},
        **{k: trans.get(k) for k in ("transitions", "transition_counts", "transitions_per_min", "styled_per_min",
                                     "transition_style", "transition_sfx_share", "transition_sfx_kind")},
        "zoom_times": motion.get("zoom_times"),
        "look": look, "look_text": grade.describe(look), "capcut": grade.capcut_values(look),
        "aspect": f"{info['width']}x{info['height']}",
    }


def make_guide(vdir: Path, v: dict, log=print) -> dict | None:
    """Step-by-step edit guide for one reference video (Claude when signed in, else from the measured lanes)."""
    lf = vdir / "lanes.json"
    if not lf.exists():
        return None
    ln = json.loads(lf.read_text(encoding="utf-8"))
    meta = {"title": v.get("title"), "description": v.get("description")}
    if has_ai():
        try:
            g = guide.build_guide(vdir, ln, meta)
            g["engine"] = "claude"
            return g
        except Exception as e:  # noqa: BLE001
            log(f"AI guide failed ({str(e)[:160]}); showing the measured timeline only.")
    g = guide.offline_guide(ln)
    g["engine"] = "offline"
    return g


def replicate_settings(videos: list[dict]) -> dict:
    """The measured parts of the edit that Clipper copies exactly: colour grade and transitions."""
    out: dict = {}
    # a 3:4 / 4:5 reference fills the phone screen: copy that with a full-frame crop, not a letterboxed "fit"
    shapes = [v.get("height", 0) / max(v.get("width", 1), 1) for v in videos if v.get("width")]
    if shapes and all(1.0 < r < 1.6 for r in shapes):
        out["layout"] = "auto"
    look = grade.average([v.get("look") for v in videos])
    if look:
        out["grade"] = look
        out["grade_strength"] = 0.7
    styled = [v for v in videos if (v.get("styled_per_min") or 0) >= 2 and v.get("transition_style") not in (None, "cut")]
    if styled:
        styles = [v["transition_style"] for v in styled]
        out["transition"] = max(set(styles), key=styles.count)
        out["transition_rate"] = round(float(min(max(statistics.median(v["styled_per_min"] for v in styled), 4), 40)), 1)
    else:
        out["transition"] = "off"
        out["transition_rate"] = 0
    shares = [v["transition_sfx_share"] for v in videos if v.get("transition_sfx_share") is not None]
    out["transition_sfx"] = bool(shares) and statistics.median(shares) >= 0.35
    kinds = [v["transition_sfx_kind"] for v in videos if v.get("transition_sfx_kind")]
    out["transition_sfx_kind"] = max(set(kinds), key=kinds.count) if kinds else "whoosh"
    return out


# ------------------------------------------------------------ synthesis ----

PROFILE_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "3-4 sentences: what these videos have in common and why they work"},
        "moment_types": {"type": "array", "items": {"type": "string"}, "description": "kinds of moments to clip from long videos to match this style"},
        "hook_patterns": {"type": "array", "items": {"type": "string"}, "description": "how the first 1-3 seconds grab attention"},
        "title_examples": {"type": "array", "items": {"type": "string"}, "description": "6-10 example on-screen hook titles written in this style"},
        "pacing": {"type": "string"},
        "audio_notes": {"type": "string", "description": "music, sound effects, voice level"},
        "visual_notes": {"type": "string", "description": "framing, zooms, overlays, emojis, b-roll"},
        "caption_case": {"type": "string", "enum": ["upper", "sentence"]},
        "caption_color": {"type": "string", "enum": ["yellow", "green", "red", "cyan", "orange", "purple", "white"]},
        "caption_position": {"type": "string", "enum": ["upper", "center", "lower", "bottom"]},
        "words_per_caption": {"type": "integer", "description": "1-6"},
        "has_captions": {"type": "boolean"},
        "hook_title_on_screen": {"type": "boolean", "description": "is there a headline/title text box at the top"},
        "layout": {"type": "string", "enum": ["track", "fit", "center"], "description": "track = tight face crop, fit = full frame over blurred background"},
        "min_seconds": {"type": "integer"},
        "max_seconds": {"type": "integer"},
        "post_caption_template": {"type": "string", "description": "template for the post description"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "do": {"type": "array", "items": {"type": "string"}},
        "dont": {"type": "array", "items": {"type": "string"}},
        "edit": {
            "type": "object",
            "description": "the editing recipe Clipper will apply to copy this format",
            "properties": {
                "caption_preset": {"type": "string", "enum": [*CAPTION_PRESETS, "none"],
                                   "description": "pop=yellow word bounce, bold=big green Hormozi pop, beast=Impact colour-cycling wiggle, karaoke=words fill as spoken, boxed=text on black box, minimal=small sentence case, clean=plain highlight"},
                "title_style": {"type": "string", "enum": ["box", "tag", "outline", "none"],
                                "description": "box=white box black text, tag=yellow box, outline=big white outlined text, none"},
                "title_seconds": {"type": "number", "description": "how long the headline stays on screen (whole video = clip length)"},
                "zoom": {"type": "string", "enum": ["off", "subtle", "punchy", "crazy"]},
                "jumpcut": {"type": "string", "enum": ["off", "natural", "tight"]},
                "flash": {"type": "boolean"},
                "progress_bar": {"type": "boolean"},
                "sfx_density": {"type": "string", "enum": ["light", "normal", "heavy", "brainrot"]},
                "sfx_kinds": {"type": "array", "items": {"type": "string", "enum": SFX_KINDS},
                              "description": "kinds of sound effects this format uses most"},
                "music": {"type": "boolean"},
                "music_mood": {"type": "string", "enum": ["auto", *MOODS]},
                "notes": {"type": "string", "description": "anything about the edit Clipper can't do automatically (b-roll, memes, emojis, split screen) so the editor adds it in CapCut"},
            },
            "required": ["caption_preset", "title_style", "title_seconds", "zoom", "jumpcut", "flash", "progress_bar",
                         "sfx_density", "sfx_kinds", "music", "music_mood", "notes"],
            "additionalProperties": False,
        },
    },
    "required": ["summary", "moment_types", "hook_patterns", "title_examples", "pacing", "audio_notes",
                 "visual_notes", "caption_case", "caption_color", "caption_position", "words_per_caption",
                 "has_captions", "hook_title_on_screen", "layout", "min_seconds", "max_seconds",
                 "post_caption_template", "hashtags", "do", "dont", "edit"],
    "additionalProperties": False,
}

SYSTEM = """You are a short-form video strategist who reverse-engineers why clips go viral on TikTok, YouTube Shorts, Instagram Reels and in Whop clipping campaigns.
You get several reference videos (numbers, transcript, and frames - the first two frames are from the first 2 seconds). Find the patterns that the best-performing ones share and write a style profile another editor can copy exactly.
Weight videos with more views more heavily. Be concrete and specific (\"opens on a yelled one-liner mid-argument\"), never generic advice (\"use a strong hook\").
Read the caption look from the frames: position, case, highlight colour, how many words show at once. If there are no burned-in captions, say so.
Then write the edit recipe that copies the EDITING, not just the captions. Measured numbers per video help you:
zooms_per_min (sudden punch-ins), cuts_per_min, shakes_per_min, flashes_per_min, sfx_per_min (sound-effect hits),
music (true when a music bed sits under the voice) and music_level, median_pause (seconds of silence between phrases; under 0.2 means jump-cut tight),
transition_timeline (each scene change and how it happens: cut, flash = white flash, whip = fast whip-pan/shake, blur, glitch, fade, plus the sound on it),
look_text (the colour grade) and aspect (frame size).
Clipper copies the colour grade and the transitions automatically from these measurements. In edit.notes, list concretely what the editor must add by hand in CapCut to finish the copy (meme overlays, emoji/sticker pops, slow-motion or freeze frames, a different grade on one section, speed ramps, text animation) - with timestamps from the reference when you can see them.
Measurements are approximate - combine them with what you see in the frames."""


def _video_block(v: dict, vdir: Path) -> list[dict]:
    stats = {k: v.get(k) for k in ("title", "uploader", "platform", "views", "likes", "engagement", "duration",
                                     "words_per_sec", "cuts_per_min", "first_cut", "hook", "description", "tags",
                                     "zooms_per_min", "shakes_per_min", "flashes_per_min", "slow_zoom", "music",
                                     "music_level", "sfx_per_min", "median_pause", "transitions_per_min",
                                     "transition_counts", "transition_sfx_share", "look_text", "aspect")}
    stats["transition_timeline"] = [f"{e['t']}s {e['type']}{' + ' + e['sfx'] + ' sound' if e.get('sfx') else ''}"
                                    for e in (v.get("transitions") or [])[:25]]
    blocks = [{"type": "text", "text": f"## Video {v['n']}\n{json.dumps(stats, ensure_ascii=False)}\nTranscript: {v.get('transcript') or '(no speech)'}"}]
    for f in v.get("frames", []):
        data = base64.standard_b64encode((vdir / f).read_bytes()).decode()
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}})
    return blocks


def synthesize_claude(st: Style, videos: list[dict]) -> dict:
    content: list[dict] = [{"type": "text", "text": f"Style profile name: {st.load()['name']}. {len(videos)} reference videos follow."}]
    for v in videos:
        content += _video_block(v, st.dir / f"v{v['n']:02d}")
    content.append({"type": "text", "text": "Write the style profile."})
    from . import llm
    return llm.ask(SYSTEM, content, PROFILE_SCHEMA, effort="medium", max_tokens=16000)


def synthesize_offline(videos: list[dict]) -> dict:
    durs = sorted(v["duration"] for v in videos)
    wps = statistics.median([v["words_per_sec"] for v in videos]) if videos else 2.5
    cpm = statistics.median([v["cuts_per_min"] for v in videos]) if videos else 0
    med = statistics.median(durs) if durs else 40
    lo = int(min(max(8, med * 0.6), 60))          # median-based so one long outlier can't skew it
    hi = int(min(max(lo + 10, med * 1.3), 90))
    return {
        "summary": f"Measured from {len(videos)} videos: {lo}-{hi}s long, about {wps:.1f} words/sec, "
                   f"{cpm:.0f} cuts per minute. Add an API key for a full AI breakdown of hooks and captions.",
        "moment_types": [], "hook_patterns": [v["hook"] for v in videos
                                              if len(re.findall(r"[^\W\d_]{2,}", v.get("hook") or "")) >= 3][:6],
        "title_examples": [], "pacing": f"{cpm:.0f} cuts/min, {wps:.1f} words/sec",
        "audio_notes": "", "visual_notes": "",
        "caption_case": "upper", "caption_color": "yellow", "caption_position": "lower",
        "words_per_caption": 2 if wps > 3 else 3, "has_captions": True, "hook_title_on_screen": True,
        "layout": "track", "min_seconds": lo, "max_seconds": hi,
        "post_caption_template": "", "hashtags": [], "do": [], "dont": [],
        "edit": _offline_edit(videos),
    }


def _offline_edit(videos: list[dict]) -> dict:
    r = edit_analysis.recipe_from_measure(videos)
    return {"caption_preset": "bold" if r["zoom"] in ("punchy", "crazy") else "pop", "title_style": "box",
            "title_seconds": 4.0, "zoom": r["zoom"], "jumpcut": r["jumpcut"], "flash": r["flash"],
            "progress_bar": False, "sfx_density": r["sfx_density"], "sfx_kinds": [], "music": r["music"],
            "music_mood": "auto", "music_volume": r["music_volume"], "measured": r["measured"],
            "notes": "Measured automatically (no API key): caption look and title style are guesses."}


def profile_settings(p: dict) -> dict:
    """Map a style profile onto Clip Engine settings."""
    lines = []
    if p.get("moment_types"):
        lines.append("Look for: " + "; ".join(p["moment_types"]))
    if p.get("hook_patterns"):
        lines.append("Winning hooks: " + "; ".join(p["hook_patterns"]))
    if p.get("title_examples"):
        lines.append("Write hook titles in this style: " + " | ".join(p["title_examples"]))
    if p.get("dont"):
        lines.append("Avoid: " + "; ".join(p["dont"]))
    lo = max(5, int(p.get("min_seconds") or 20))
    hi = max(lo + 5, int(p.get("max_seconds") or 60))
    ed = p.get("edit") or {}
    if ed.get("notes"):
        lines.append("Edit notes: " + ed["notes"])
    edit = {k: ed[k] for k in ("title_style", "zoom", "jumpcut", "flash", "progress_bar", "sfx_density", "music",
                               "music_mood", "music_volume") if k in ed}
    if ed.get("title_seconds"):
        edit["title_seconds"] = float(min(max(ed["title_seconds"], 1.5), 90))
    preset = ed.get("caption_preset") or "pop"
    return {
        **edit,
        "min_seconds": lo, "max_seconds": hi,
        "layout": "auto" if p.get("layout") == "track" else p.get("layout", "auto"),
        "caption_style": preset if p.get("has_captions", True) else "none",
        "caption_uppercase": p.get("caption_case", "upper") == "upper",
        "caption_color": p.get("caption_color", "yellow"),
        "caption_position": p.get("caption_position", "lower"),
        "words_per_caption": min(6, max(1, int(p.get("words_per_caption") or 3))),
        "show_title": bool(p.get("hook_title_on_screen", True)),
        "style_notes": "\n".join(lines),
    }


# ------------------------------------------------------------- pipeline ----

def analyze(st: Style, settings: dict) -> None:
    from .jobs import _queue_lock
    try:
        with _queue_lock:
            data = st.load()
            vids = data["videos"]
            for i, v in enumerate(vids):
                if v["status"] == "done":
                    continue
                st.save(stage=f"video {i + 1}/{len(vids)}", progress=i / (len(vids) + 1))
                vdir = st.dir / f"v{v['n']:02d}"
                vdir.mkdir(exist_ok=True)
                try:
                    if v.get("url") and not any(vdir.glob("source.*")):
                        st.log(f"Downloading video {v['n']}")
                        media.download(v["url"], vdir)
                    m = measure(vdir, settings)
                    v.update(m, status="done")
                    st.log(f"Video {v['n']}: {m['duration']}s, {m['cuts_per_min']} cuts/min, views={m['views']}")
                    st.save(videos=vids, stage=f"video {i + 1}/{len(vids)}: writing the edit guide")
                    v["guide"] = make_guide(vdir, v, st.log)
                except Exception as e:
                    v.update(status="error", error=str(e)[:300])
                    st.log(f"Video {v['n']} failed: {str(e)[:200]}")
                st.save(videos=vids)

            ok = [v for v in vids if v["status"] == "done"]
            if not ok:
                raise RuntimeError("None of the videos could be analyzed.")
            ok.sort(key=lambda v: v.get("views") or 0, reverse=True)
            st.save(stage="building style profile", progress=0.92)
            engine = "offline"
            profile = None
            if has_ai():
                try:
                    profile = synthesize_claude(st, ok)
                    engine = "claude"
                except Exception as e:
                    st.log(f"AI analysis failed ({str(e)[:200]}); using measured stats only.")
            if profile is None:
                profile = synthesize_offline(ok)
            settings_out = {**profile_settings(profile), **replicate_settings(ok)}
            st.save(profile=profile, settings=settings_out, engine=engine,
                    status="ready", stage="done", progress=1.0)
            st.log(f"Style profile ready ({'AI' if engine == 'claude' else 'stats only'})")
    except Exception as e:
        st.save(status="error", stage="error", error=str(e))
        st.log("ERROR: " + str(e))
        (st.dir / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
