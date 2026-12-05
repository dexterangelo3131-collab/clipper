"""CapCut Bridge: write each clip as an editable CapCut desktop project.

Safety rules:
- only ever creates NEW project folders (named "Clipper - ..."); existing drafts are never touched
- root_meta_info.json (CapCut's project index) is backed up before Clipper adds an entry,
  and only while CapCut is closed; otherwise the project waits in a pending list
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

from .config import ROOT, FFMPEG, FFPROBE
from .media import run, probe

DRAFT_ROOT = Path(os.environ.get("LOCALAPPDATA", "")) / "CapCut" / "User Data" / "Projects" / "com.lveditor.draft"
TPL_DIR = ROOT / "capcut_template"
PENDING = ROOT / "workspace" / "capcut_pending.json"
US = 1_000_000

# caption colours as CapCut RGB floats
RGB = {"yellow": (1, 0.9, 0), "green": (0.33, 1, 0.33), "red": (1, 0.24, 0.24), "cyan": (0, 0.88, 1),
       "orange": (1, 0.55, 0), "purple": (0.71, 0.35, 1), "white": (1, 1, 1)}
# vertical position, CapCut transform y (-1 bottom .. 1 top)
POS_Y = {"upper": 0.42, "center": 0.0, "lower": -0.35, "bottom": -0.58}


def available() -> bool:
    return DRAFT_ROOT.is_dir() and (TPL_DIR / "samples.json").exists()


def capcut_running() -> bool:
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq CapCut.exe", "/NH"], capture_output=True,
                             text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return "CapCut.exe" in out
    except OSError:
        return False


def _id() -> str:
    u = uuid.uuid4().hex.upper()
    return f"{u[:8]}-{u[8:12]}-{u[12:16].lower()}-{u[16:20]}-{u[20:]}"


def _posix(p: Path) -> str:
    return str(p).replace("\\", "/")


def _fit_title(title: str, max_chars: int = 18, max_lines: int = 3) -> tuple[str, float]:
    """Wrap the hook title so it stays inside the 9:16 frame (size 11 fits ~28 chars per line)."""
    import textwrap
    lines = textwrap.wrap(title, max_chars) or [title]
    if len(lines) > max_lines:
        lines = textwrap.wrap(title, -(-len(title) // max_lines) + 4)
    size = min(11.0, 11.0 * 26 / max(len(l) for l in lines))
    return "\n".join(lines), round(size, 1)


def _known_folders() -> set[str]:
    """Project folders already in CapCut's list (CapCut also picks up new folders by itself)."""
    try:
        idx = json.loads((DRAFT_ROOT / "root_meta_info.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {_posix(Path(e.get("draft_fold_path", ""))).lower() for e in idx.get("all_draft_store", [])}


class _Builder:
    def __init__(self, samples: dict):
        self.s = samples
        self.materials: dict[str, list] = {}
        self.tracks: list[dict] = []

    def _add(self, kind: str, obj: dict) -> str:
        self.materials.setdefault(kind, []).append(obj)
        return obj["id"]

    def _refs(self, sample_key: str, overrides: dict | None = None) -> list[str]:
        ids = []
        for _, (kind, obj) in self.s[sample_key]["refs"].items():
            o = copy.deepcopy(obj)
            o["id"] = _id()
            if overrides and kind in overrides:
                o.update(overrides[kind])
            ids.append(self._add(kind, o))
        return ids

    def track(self, kind: str, sample_key: str) -> dict:
        t = copy.deepcopy(self.s[sample_key]["track"])
        t.update(id=_id(), type=kind, flag=0, segments=[])
        self.tracks.append(t)
        return t

    def _segment(self, sample_key: str, mat_id: str, start: int, dur: int, refs: list[str], **kw) -> dict:
        seg = copy.deepcopy(self.s[sample_key]["segment"])
        seg.update(id=_id(), material_id=mat_id, extra_material_refs=refs, speed=1.0, volume=1.0,
                   last_nonzero_volume=1.0, target_timerange={"start": start, "duration": dur},
                   track_render_index=len(self.tracks) - 1)
        seg.update(kw)
        return seg

    def video(self, track: dict, path: Path, dur: int, w: int, h: int, has_audio: bool) -> None:
        m = copy.deepcopy(self.s["video_videos"]["material"])
        m.update(id=_id(), unique_id=uuid.uuid4().hex, path=_posix(path), material_name=path.name,
                 duration=dur, width=w, height=h, has_audio=has_audio)
        refs = self._refs("video_videos", {"speeds": {"speed": 1.0}})
        seg = self._segment("video_videos", self._add("videos", m), 0, dur, refs,
                            source_timerange={"start": 0, "duration": dur}, render_index=0)
        seg["clip"]["transform"] = {"x": 0.0, "y": 0.0}
        seg["clip"]["scale"] = {"x": 1.0, "y": 1.0}
        track["segments"].append(seg)

    def text(self, track: dict, text: str, start: int, dur: int, y: float, size: float,
             highlight: tuple[int, int] | None, color, scale: float = 1.0, idx: int = 0) -> None:
        font = self.s["text_texts"]["material"]
        # the template was captured on one PC: point its CapCut font cache at this user's own LocalAppData
        rel = re.sub(r"(?i)^.*?/AppData/Local/", "", font["font_path"].replace("\\", "/"))
        mine = Path(os.environ.get("LOCALAPPDATA", "")) / rel
        font_path = _posix(mine) if mine.exists() else "C:/Windows/Fonts/arialbd.ttf"
        stroke = [{"content": {"solid": {"alpha": 1.0, "color": [0, 0, 0]}}, "width": 0.08}]

        def style(a, b, rgb):
            return {"fill": {"content": {"render_type": "solid", "solid": {"alpha": 1.0, "color": list(rgb)}}},
                    "font": {"path": font_path, "id": font["font_resource_id"]},
                    "strokes": stroke, "size": size, "range": [a, b]}
        styles = []
        if highlight:
            a, b = highlight
            if a > 0:
                styles.append(style(0, a, (1, 1, 1)))
            styles.append(style(a, b, color))
            if b < len(text):
                styles.append(style(b, len(text), (1, 1, 1)))
        else:
            styles.append(style(0, len(text), color))
        m = copy.deepcopy(font)
        m.update(id=_id(), content=json.dumps({"text": text, "styles": styles}, ensure_ascii=False),
                 font_path=font_path, font_size=size, text_color="#FFFFFF", global_alpha=1.0,
                 border_color="#000000", border_width=0.08, border_alpha=1.0, alignment=1,
                 line_max_width=0.82, words={"start_time": [], "end_time": [], "text": []},
                 current_words={"start_time": [], "end_time": [], "text": []})
        for f in m.get("fonts", []):
            f["id"] = _id()
            f["path"] = font_path
        refs = self._refs("text_texts")
        seg = self._segment("text_texts", self._add("texts", m), start, dur, refs,
                            source_timerange=None, render_index=14000 + idx)
        seg["clip"]["transform"] = {"x": 0.0, "y": y}
        seg["clip"]["scale"] = {"x": scale, "y": scale}
        track["segments"].append(seg)

    def audio(self, track: dict, path: Path, start: int, dur: int, volume: float) -> None:
        m = copy.deepcopy(self.s["audio_audios"]["material"])
        m.update(id=_id(), type="extract_music", name=path.stem, path=_posix(path), duration=dur,
                 category_name="local", effect_id="", app_id=0, music_id="", check_flag=1)
        refs = self._refs("audio_audios", {"beats": {"ai_beats": {"melody_url": "", "melody_path": "", "beats_url": "",
                                                                  "beats_path": "", "melody_percents": [0.0],
                                                                  "beat_speed_infos": []}}})
        seg = self._segment("audio_audios", self._add("audios", m), start, dur, refs,
                            source_timerange={"start": 0, "duration": dur}, render_index=0,
                            volume=volume, last_nonzero_volume=volume)
        track["segments"].append(seg)


def _caption_segments(words, clip_start, clip_end, per, upper):
    """(text, start_us, dur_us, (hl_a, hl_b)) per spoken word: the chunk with the active word highlighted."""
    from .captions import _chunks, _clean
    clip_words = [w for w in words if w["start"] >= clip_start - 0.05 and w["end"] <= clip_end + 0.05]
    out = []
    for chunk in _chunks(clip_words, per):
        toks = [_clean(w["word"].strip(), upper) for w in chunk]
        text = " ".join(toks)
        pos, offs = 0, []
        for t in toks:
            offs.append((pos, pos + len(t)))
            pos += len(t) + 1
        for i, w in enumerate(chunk):
            a = max(0.0, w["start"] - clip_start)
            nxt = chunk[i + 1]["start"] if i + 1 < len(chunk) else w["end"] + 0.15
            b = min(clip_end - clip_start, max(nxt - clip_start, a + 0.08))
            out.append((text, int(a * US), max(int((b - a) * US), 40_000), offs[i]))
    return out


def _audio_seconds(p: Path) -> float:
    out = run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)]).stdout
    return float(out.strip() or 1.0)


def _unique_folder(name: str) -> Path:
    base = re.sub(r'[<>:"/\\|?*]+', "", f"Clipper - {name}").strip()[:70] or "Clipper clip"
    p, n = DRAFT_ROOT / base, 2
    while p.exists():
        p, n = DRAFT_ROOT / f"{base} ({n})", n + 1
    return p


def export_clip(clean_mp4: Path, words: list[dict], clip: dict, settings: dict, sfx_cues: list[dict],
                log=print) -> dict:
    """Create a CapCut project for one clip. clean_mp4 = reframed clip without burned captions."""
    if not available():
        raise RuntimeError("CapCut desktop drafts folder or Clipper's CapCut template not found.")
    folder = _unique_folder(clip.get("title") or "clip")
    # Build outside CapCut's folder, then move it in at once: CapCut indexes new folders as soon as they appear.
    stage = DRAFT_ROOT.parent / "clipper-staging" / folder.name
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    try:
        out = _export(folder, stage, clean_mp4, words, clip, settings, sfx_cues, log)
        os.replace(stage, folder)
        return out
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)      # only ever our own staging folder
        raise


def _export(folder: Path, fs: Path, clean_mp4: Path, words: list[dict], clip: dict, settings: dict,
            sfx_cues: list[dict], log) -> dict:
    """folder = final project path (written into the JSON); fs = staging folder the files are written to."""
    from . import sfx as sfxlib
    samples = json.loads((TPL_DIR / "samples.json").read_text(encoding="utf-8"))
    old = samples["ids"]
    draft_id, tl_id, proj_id = _id(), _id(), _id()
    fold_posix = _posix(folder)

    # 1. clone the empty project, swapping every id and path
    swaps = {old["draft_id"]: draft_id, old["timeline_id"]: tl_id, old["project_id"]: proj_id,
             f"com.lveditor.draft/{old['name']}": f"com.lveditor.draft/{folder.name}"}
    sk = TPL_DIR / "skeleton"
    for p in sk.rglob("*"):
        if not p.is_file():
            continue
        rel = str(p.relative_to(sk)).replace(old["timeline_id"], tl_id)
        q = fs / rel
        q.parent.mkdir(parents=True, exist_ok=True)
        txt = p.read_text(encoding="utf-8", errors="surrogateescape")
        for a, b in swaps.items():
            txt = txt.replace(a, b)
        q.write_text(txt, encoding="utf-8", errors="surrogateescape")

    # 2. media inside the project folder so it survives moving exports around
    res = fs / "Resources"
    res.mkdir(exist_ok=True)
    vid = res / "clip.mp4"
    shutil.copy2(clean_mp4, vid)
    info = probe(vid)
    dur = int(info["duration"] * US)
    clip_start, clip_end = float(clip["start"]), float(clip["end"])

    b = _Builder(samples)
    b.video(b.track("video", "video_videos"), folder / "Resources" / vid.name, dur, info["width"], info["height"], info.get("has_audio", True))

    # 3. captions: one text segment per spoken word, active word in the caption colour
    color = RGB.get(settings.get("caption_color") or "yellow", RGB["yellow"])
    y = POS_Y.get(settings.get("caption_position", "lower"), -0.35)
    cap_track = b.track("text", "text_texts")
    for i, (text, st, d, hl) in enumerate(_caption_segments(words, clip_start, clip_end,
                                                            int(settings.get("words_per_caption", 3)),
                                                            settings.get("caption_uppercase", True))):
        if st >= dur:
            break
        b.text(cap_track, text, st, min(d, dur - st), y, 13.0, hl, color, idx=i)
    if settings.get("show_title", True) and clip.get("title"):
        title, tsize = _fit_title(clip["title"].upper())
        b.text(b.track("text", "text_texts"), title, 0, min(dur, 3 * US), 0.72, tsize, None,
               (1, 1, 1), idx=900)

    # 4. sound effects on their own track (easy to move / mute in CapCut)
    if sfx_cues:
        at = b.track("audio", "audio_audios")
        for i, c in enumerate(sfx_cues):
            src = sfxlib.pick(c["kind"], int(clip.get("id", 0)) + i)
            if not src:
                continue
            local = res / f"sfx{i}_{src.name}"
            shutil.copy2(src, local)
            ad = int(_audio_seconds(local) * US)
            st = int(c["t"] * US)
            if st < dur:
                b.audio(at, folder / "Resources" / local.name, st, min(ad, dur - st), float(settings.get("sfx_volume", 0.5)))

    # 5. background music on its own track (same pick as the rendered clip), looped to the clip length
    if settings.get("music", True):
        try:
            from . import music as musiclib
            mood = settings.get("music_mood", "auto")
            if mood in (None, "", "auto"):
                mood = clip.get("music_mood") or "auto"
            text = " ".join(w["word"] for w in words if clip_start <= w["start"] < clip_end)
            track = musiclib.pick(mood, text, int(clip.get("id", 0)))
            if track:
                local = res / f"music_{track.name}"
                shutil.copy2(track, local)
                md = int(_audio_seconds(local) * US)
                mt, st = b.track("audio", "audio_audios"), 0
                while md > US and st < dur:
                    b.audio(mt, folder / "Resources" / local.name, st, min(md, dur - st),
                            float(settings.get("music_volume", 0.12)))
                    st += md
        except Exception as e:  # noqa: BLE001 - music is optional
            log(f"CapCut: music skipped ({e})")

    # 6. draft_content.json (root + timeline copy)
    content_path = fs / "draft_content.json"
    content = json.loads(content_path.read_text(encoding="utf-8"))
    content.update(id=tl_id, duration=dur, fps=30.0, tracks=b.tracks,
                   canvas_config={"ratio": "9:16", "width": 1080, "height": 1920, "background": None})
    for kind, objs in b.materials.items():
        content["materials"].setdefault(kind, []).extend(objs)
    data = json.dumps(content, ensure_ascii=False, separators=(",", ":"))
    content_path.write_text(data, encoding="utf-8")
    (fs / "Timelines" / tl_id / "draft_content.json").write_text(data, encoding="utf-8")

    # 7. cover + meta
    try:
        run([FFMPEG, "-hide_banner", "-y", "-ss", "0.5", "-i", str(vid), "-frames:v", "1", "-vf", "scale=360:-2",
             str(fs / "draft_cover.jpg")])
    except RuntimeError:
        pass
    now = int(time.time() * US)
    meta_p = fs / "draft_meta_info.json"
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    meta.update(draft_id=draft_id, draft_name=folder.name, draft_fold_path=fold_posix,
                draft_root_path=str(DRAFT_ROOT), tm_draft_create=now, tm_draft_modified=now, tm_duration=dur,
                draft_timeline_materials_size_=len(data))
    meta_p.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    entry = copy.deepcopy(samples["root_entry"])
    entry.update(draft_cover=fold_posix + "\\draft_cover.jpg", draft_fold_path=fold_posix, draft_id=draft_id,
                 draft_json_file=fold_posix + "\\draft_content.json", draft_name=folder.name,
                 draft_root_path=_posix(DRAFT_ROOT), draft_timeline_materials_size=len(data),
                 tm_draft_create=now, tm_draft_modified=now, tm_duration=dur)
    pend = _pending()
    pend.append(entry)
    _save_pending(pend)
    log(f"CapCut project '{folder.name}' written")
    return {"name": folder.name, "folder": str(folder)}


def _pending() -> list[dict]:
    return json.loads(PENDING.read_text(encoding="utf-8")) if PENDING.exists() else []


def _save_pending(items: list[dict]) -> None:
    PENDING.parent.mkdir(parents=True, exist_ok=True)
    PENDING.write_text(json.dumps(items, indent=1), encoding="utf-8")


def _still_pending() -> list[dict]:
    """Waiting projects whose folder exists and that CapCut hasn't already listed on its own."""
    known = _known_folders()
    items = [e for e in _pending() if Path(e["draft_fold_path"]).exists()
             and _posix(Path(e["draft_fold_path"])).lower() not in known]
    if len(items) != len(_pending()):
        _save_pending(items)
    return items


def _tidy(entries: list[dict]) -> list[dict]:
    """Drop duplicate or dead entries for Clipper's own projects (never touches other projects)."""
    seen, out = set(), []
    for e in entries:
        p = _posix(Path(e.get("draft_fold_path", ""))).lower()
        if Path(e.get("draft_fold_path", "")).name.startswith("Clipper - "):
            if p in seen or not Path(e["draft_fold_path"]).exists():
                continue
        seen.add(p)
        out.append(e)
    return out


def pending_count() -> int:
    return len(_still_pending())


def register_pending(log=print) -> bool:
    """Add waiting projects to CapCut's index. Only runs while CapCut is closed."""
    items = _still_pending()
    if capcut_running():
        return not items
    idx_p = DRAFT_ROOT / "root_meta_info.json"
    idx = json.loads(idx_p.read_text(encoding="utf-8"))
    tidied = _tidy(idx.get("all_draft_store", []))
    if not items and len(tidied) == len(idx.get("all_draft_store", [])):
        return True
    idx["all_draft_store"] = tidied
    first = DRAFT_ROOT / "root_meta_info.clipper-original.json"
    if not first.exists():
        shutil.copy2(idx_p, first)                          # never overwritten: the pre-Clipper index
    shutil.copy2(idx_p, DRAFT_ROOT / "root_meta_info.clipper-backup.json")
    known = {e.get("draft_id") for e in idx.get("all_draft_store", [])}
    added = [e for e in items if e["draft_id"] not in known]
    idx.setdefault("all_draft_store", [])
    idx["all_draft_store"] = added[::-1] + idx["all_draft_store"]   # newest first, like CapCut
    if isinstance(idx.get("draft_ids"), int):
        idx["draft_ids"] += len(added)
    tmp = idx_p.with_suffix(".clipper-tmp")
    tmp.write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, idx_p)
    _save_pending([])
    if added:
        log(f"Added {len(added)} project(s) to CapCut's project list.")
    return True
