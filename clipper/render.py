"""Cut, reframe, edit (jump cuts, zooms, shakes, flashes), caption, score (SFX + music) and encode one vertical clip."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import broll, captions, effects, grade, music, overlays, reframe, sfx
from .config import FFMPEG
from .media import run

_qsv_ok: bool | None = None
BAR_COLORS = {"yellow": "0xFFD60A", "white": "0xFFFFFF", "red": "0xFF3B3B", "green": "0x3BFF6A", "cyan": "0x2BE4FF"}


def _encoders() -> list[list[str]]:
    qsv = ["-c:v", "h264_qsv", "-global_quality", "22", "-preset", "medium", "-look_ahead", "0"]
    x264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"]
    if _qsv_ok is False:
        return [x264]
    return [qsv, x264]


def safe_name(text: str) -> str:
    s = re.sub(r"[^\w\- ]+", "", text).strip()[:60]
    return s or "clip"


def _plan(src, start, end, info, settings, clip_dir) -> dict:
    # face tracking is the slow part: reuse the plan when the same cut is rendered twice (normal + CapCut)
    key = {"start": start, "end": end, "layout": settings.get("layout", "auto")}
    cache = clip_dir / "plan.json"
    if cache.exists():
        saved = json.loads(cache.read_text(encoding="utf-8"))
        if saved.get("key") == key:
            return saved["plan"]
    p = reframe.plan(src, start, end, info, key["layout"], clip_dir)
    cache.write_text(json.dumps({"key": key, "plan": p}), encoding="utf-8")
    return p


def _grade(src, start, end, settings, clip_dir, reframe_vf) -> str:
    """Colour-match filter for this clip (cached: sampling the source takes a few seconds)."""
    tgt = settings.get("grade")
    strength = float(settings.get("grade_strength", 0.7))
    if not tgt or strength <= 0:
        return ""
    key = {"start": start, "end": end, "s": strength, "tgt": tgt, "vf": reframe_vf}
    cache = clip_dir / "grade.json"
    if cache.exists():
        saved = json.loads(cache.read_text(encoding="utf-8"))
        if saved.get("key") == key:
            return saved["vf"]
    vf = grade.match(src, start, end, tgt, strength, reframe_vf, cwd=clip_dir).get("vf", "")
    if vf:  # never cache a failed sample
        cache.write_text(json.dumps({"key": key, "vf": vf}), encoding="utf-8")
    return vf


def clip_cues(clip: dict, words: list[dict], has_title: bool, density: str = "normal") -> list[dict]:
    """SFX cues relative to clip start (original timeline): Claude's picks when present, else offline rules."""
    start, end = float(clip["start"]), float(clip["end"])
    if clip.get("sfx") is not None:
        cues = [{"t": 0.0, "kind": "whoosh"}] if has_title else []
        max_n = sfx.DENSITY.get(density, sfx.DENSITY["normal"])[0]
        for c in clip["sfx"][:max_n]:
            rel = float(c["t"]) - start
            if 0.5 <= rel < end - start - 0.5:
                cues.append({"t": round(rel, 2), "kind": c["kind"]})
        return cues
    return sfx.auto_cues(words, start, end, has_title, density)


def render_clip(src: Path, info: dict, words: list[dict], clip: dict, settings: dict,
                clip_dir: Path, out_file: Path, clean: bool = False) -> dict:
    """clean=True: reframed only (no captions, title, effects or SFX) - the base layer for a CapCut project."""
    clip_dir.mkdir(parents=True, exist_ok=True)
    start, end = float(clip["start"]), float(clip["end"])
    p = _plan(src, start, end, info, settings, clip_dir)
    result = {"layout": p["layout"], "face_hit": p.get("face_hit")}
    has_audio = info.get("has_audio", True)
    aenc = ["-c:a", "aac", "-b:a", "160k", "-ar", "48000"]
    try:
        gvf = _grade(src, start, end, settings, clip_dir, p["vf"])
    except Exception:  # noqa: BLE001 - a failed colour match must never block the clip
        gvf = ""
    base_vf = p["vf"] + ("," + gvf if gvf else "")
    result["graded"] = bool(gvf)

    if clean:
        audio = ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11", *aenc] if has_audio else ["-an"]
        _run([FFMPEG, "-hide_banner", "-y", "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", str(src),
              "-vf", base_vf + ",format=nv12", "-r", "30"], audio, out_file, clip_dir)
        return result

    # ---- timeline: jump cuts remove pauses; everything after this uses the cut timeline ----
    dur = end - start
    rel_words = [{**w, "start": w["start"] - start, "end": w["end"] - start}
                 for w in words if w["end"] > start and w["start"] < end]
    segs = effects.keep_segments(rel_words, dur, settings.get("jumpcut", "off"))
    cut = len(segs) > 1 or segs[0][0] > 0.05 or segs[0][1] < dur - 0.05
    D = effects.new_duration(segs) if cut else dur
    nwords = effects.remap_words(rel_words, segs) if cut else rel_words

    title = clip.get("title") if settings.get("show_title", True) and settings.get("title_style", "box") != "none" else None
    ttype = settings.get("transition", "off")
    trans = []
    if ttype not in (None, "", "off"):
        trans = effects.transition_times(nwords, segs if cut else None, D, float(settings.get("transition_rate") or 0))
    cues = []
    if has_audio and settings.get("sfx", True):
        raw = clip_cues(clip, words, bool(title), settings.get("sfx_density", "normal"))
        for c in raw:
            c["t"] = round(effects.remap(c["t"], segs), 2) if cut else c["t"]
        if trans and settings.get("transition_sfx", True):
            # the reference's sound lands on its transitions: a whoosh (or its kind) just before each one
            kind = settings.get("transition_sfx_kind") or "whoosh"
            for t in trans:
                if all(abs(c["t"] - t) > 0.4 for c in raw):
                    raw.append({"t": round(max(0.0, t - 0.08), 2), "kind": kind})
            raw.sort(key=lambda c: c["t"])
        cues = sfx.resolve(raw, int(clip.get("id", 0)))

    cap = settings.get("caption_style", "pop")
    captions.build_ass(nwords, 0.0, D, clip_dir / "captions.ass", style=cap,
                       upper=settings.get("caption_uppercase", True),
                       per=int(settings.get("words_per_caption", 3)), title=title,
                       color=settings.get("caption_color"),
                       # split-screen: captions sit on the seam between the two people, not on a face
                       position="center" if p["layout"] == "split" else settings.get("caption_position", "lower"),
                       title_style=settings.get("title_style", "box"),
                       title_seconds=float(settings.get("title_seconds", 4.0)))

    # ---- video graph ----
    v = f"[0:v]{base_vf},fps=30"
    if cut:
        v += f",select='{effects.select_expr(segs)}',setpts=N/30/TB"
    fx = effects.video_chain(nwords, cues, settings, D, trans)
    if fx:
        v += "," + fx
    graph = []
    extra_in, used_music = [], None
    n_in = [1]  # input 0 is the source

    def add_input(args: list[str]) -> int:
        extra_in.extend(args)
        n_in[0] += 1
        return n_in[0] - 1

    # B-roll cutaways: full-frame stock shots on matching words, under the captions (voice keeps playing)
    try:
        cuts_b = broll.plan(nwords, D, settings, int(clip.get("id", 0)))
    except Exception:  # noqa: BLE001 - B-roll is decoration; never block the clip
        cuts_b = []
    if cuts_b:
        graph.append(v + "[vb0]")
        lastb = "[vb0]"
        for k, b in enumerate(cuts_b):
            idx = add_input(["-ss", f"{b['ss']:.2f}", "-t", f"{b['len'] + 0.3:.2f}", "-i", b["file"]])
            a1, a2 = b["t"], b["t"] + b["len"]
            graph.append(f"[{idx}:v]scale={reframe.OUT_W}:{reframe.OUT_H}:force_original_aspect_ratio=increase,"
                         f"crop={reframe.OUT_W}:{reframe.OUT_H},setsar=1,fps=30,format=yuv420p,"
                         f"setpts=PTS-STARTPTS+{a1:.3f}/TB[br{k}]")
            graph.append(f"{lastb}[br{k}]overlay=0:0:enable='between(t,{a1:.2f},{a2:.2f})':eof_action=pass[vb{k + 1}]")
            lastb = f"[vb{k + 1}]"
        graph.append(f"{lastb}ass=captions.ass[v0]")
    else:
        graph.append(v + ",ass=captions.ass[v0]")

    # emoji pops on impact SFX (meme / brainrot style)
    emo = overlays.pops(cues, settings, D)
    last = "[v0]"
    for k, e in enumerate(emo):
        idx = add_input(["-loop", "1", "-t", f"{D:.3f}", "-i", e["png"]])
        a, b = e["t"], e["t"] + overlays.SHOW
        graph.append(f"{last}[{idx}:v]overlay=x={e['x']}:y={e['y']}:enable='between(t,{a:.2f},{b:.2f})':"
                     f"eof_action=pass[v{k + 1}]")
        last = f"[v{k + 1}]"
    if settings.get("progress_bar"):
        col = BAR_COLORS.get(settings.get("progress_color", "yellow"), BAR_COLORS["yellow"])
        graph.append(f"color=c={col}:s=1080x12:r=30[pb]")
        graph.append(f"{last}[pb]overlay=x='-w+w*t/{D:.3f}':y=H-12:shortest=1,format=nv12[vout]")
    else:
        graph.append(f"{last}format=nv12[vout]")

    # ---- audio graph ----
    if has_audio:
        a = "[0:a]"
        if cut:
            a += f"aselect='{effects.select_expr(segs)}',asetpts=N/SR/TB,"
        graph.append(a + "aresample=48000,aformat=channel_layouts=stereo[voice]")
        mix = []
        vol = float(settings.get("sfx_volume", 0.5))
        for c in cues:
            idx = add_input(["-i", c["file"]])
            ms = max(0, int(c["t"] * 1000))
            graph.append(f"[{idx}:a]atrim=0:3.5,afade=t=out:st=3.1:d=0.4,aresample=48000,"
                         f"aformat=channel_layouts=stereo,volume={vol:.2f},adelay={ms}|{ms}[s{idx}]")
            mix.append(f"[s{idx}]")
        voice = "[voice]"
        if settings.get("music", True):
            text = " ".join(w["word"] for w in nwords)
            mood = settings.get("music_mood", "auto")
            if mood in (None, "", "auto"):
                mood = clip.get("music_mood") or "auto"  # the moment picker's guess for this clip
            track = music.pick(mood, text, int(clip.get("id", 0)))
            if track:
                idx = add_input(["-stream_loop", "-1", "-i", str(track)])
                mv = float(settings.get("music_volume", 0.12))
                fade_at = max(0.0, D - 1.2)
                graph.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{D:.3f},"
                             f"volume={mv:.3f},afade=t=in:d=0.6,afade=t=out:st={fade_at:.2f}:d=1.2[mus]")
                graph.append("[voice]asplit=2[voice1][key]")
                graph.append("[mus][key]sidechaincompress=threshold=0.02:ratio=8:attack=15:release=400[duck]")
                voice = "[voice1]"
                mix.append("[duck]")
                used_music = track.relative_to(music.MUSIC_DIR).as_posix()
        if mix:
            graph.append(f"{voice}{''.join(mix)}amix=inputs={len(mix) + 1}:normalize=0:duration=first,"
                         f"loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
        else:
            graph.append(f"{voice}loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
        audio = ["-map", "[aout]", *aenc]
    else:
        audio = ["-an"]

    (clip_dir / "graph.txt").write_text(";\n".join(graph), encoding="utf-8")
    cmd = [FFMPEG, "-hide_banner", "-y", "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", str(src), *extra_in,
           "-/filter_complex", "graph.txt", "-map", "[vout]", "-r", "30"]
    _run(cmd, audio, out_file, clip_dir)
    return {**result, "sfx": [{"t": c["t"], "kind": c["kind"], "file": Path(c["file"]).name} for c in cues],
            "emoji": len(emo), "transitions": len(trans), "broll": [{"t": b["t"], "word": b["word"]} for b in cuts_b],
            "music": used_music, "duration": round(D, 2), "cuts": len(segs) - 1 if cut else 0}


def _run(cmd: list[str], audio: list[str], out_file: Path, cwd: Path) -> None:
    global _qsv_ok
    last_err = None
    for enc in _encoders():
        try:
            run([*cmd, *enc, *audio, "-movflags", "+faststart", str(out_file)], cwd=cwd)
            if "h264_qsv" in enc:
                _qsv_ok = True
            return
        except RuntimeError as e:
            last_err = e
            if "h264_qsv" in enc:
                _qsv_ok = False
    raise last_err
