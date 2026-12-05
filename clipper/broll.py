"""B-roll library: ClipperApp/broll/<topic>/*.mp4 + library.json (tags, duration, source, licence).

Clips come from Pixabay (free stock video, no credit needed) via stock.video_search, or your own files.
At render time (setting "broll"), Clipper cuts away to a matching B-roll shot for ~1.5 s when the speaker says a
word that matches a clip's tags ("money" -> a money shot), under the captions, with the voice still playing.
"""
from __future__ import annotations

import json
import random
import re
import time
from pathlib import Path

from .config import FFMPEG, ROOT
from .media import probe, run
from . import sfx

BROLL_DIR = ROOT / "broll"
INDEX = BROLL_DIR / "library.json"
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
STOP = set("""the and for that this with you your are was were have has had not but from they them then than what
when where which who will would can could just like really very about into over more most some much many make made
get got going know think want need said say says thing things time year years people one two out all its it's
yeah okay right well also because there their here been being did does doing""".split())
# how many cutaways per minute of clip, and the minimum gap between them
DENSITY = {"light": (4, 7.0), "normal": (7, 4.5), "heavy": (11, 3.0)}


def _meta() -> dict:
    return json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else {}


def _save_meta(m: dict) -> None:
    BROLL_DIR.mkdir(parents=True, exist_ok=True)
    INDEX.write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")


def _topic(s: str) -> str:
    return re.sub(r"[^\w\-]+", "_", s.strip().lower())[:30].strip("_") or "misc"


def _stem(w: str) -> str:
    w = w.lower().strip(".,!?\"'()")
    for suf in ("ing", "ies", "es", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def library() -> list[dict]:
    BROLL_DIR.mkdir(parents=True, exist_ok=True)
    meta = _meta()
    out = []
    for p in sorted(BROLL_DIR.rglob("*")):
        if p.suffix.lower() not in VIDEO_EXT or not p.is_file():
            continue
        rel = p.relative_to(BROLL_DIR).as_posix()
        m = meta.get(rel, {})
        topic = rel.split("/")[0] if "/" in rel else "misc"
        out.append({"path": rel, "topic": topic, "name": m.get("name") or p.stem.replace("_", " "),
                    "tags": m.get("tags") or [topic.replace("_", " ")], "duration": m.get("duration"),
                    "source": m.get("source", "your file"), "license": m.get("license", "yours"),
                    "page": m.get("page"), "enabled": m.get("enabled", True),
                    "thumb": m.get("thumb") if m.get("thumb") and (BROLL_DIR / m["thumb"]).exists() else None})
    return out


def _safe(rel: str) -> Path:
    p = (BROLL_DIR / rel).resolve()
    if BROLL_DIR.resolve() not in p.parents or not p.is_file():
        raise ValueError("unknown clip")
    return p


def _finish(dest: Path, info: dict) -> str:
    """Probe the file, make a thumbnail, store metadata."""
    rel = dest.relative_to(BROLL_DIR).as_posix()
    try:
        dur = round(probe(dest)["duration"], 2)
    except Exception:
        dur = None
    thumb = dest.with_suffix(".jpg")
    try:
        run([FFMPEG, "-hide_banner", "-y", "-ss", f"{min(1.0, (dur or 2) / 3):.2f}", "-i", str(dest),
             "-frames:v", "1", "-vf", "scale=320:-2", str(thumb)])
    except Exception:
        thumb = None
    m = _meta()
    m[rel] = {**info, "duration": dur, "thumb": thumb.relative_to(BROLL_DIR).as_posix() if thumb else None,
              "added": time.time(), "enabled": True}
    _save_meta(m)
    return rel


def download(item: dict, topic: str, quality: str = "medium") -> str:
    """Save a Pixabay video. quality: tiny (~540p) / small / medium (~1080p) / large."""
    base = item.get("base") or ""
    if not base.startswith("https://cdn.pixabay.com/video/"):
        raise ValueError("unexpected download host")
    topic = _topic(topic)
    name = re.sub(r"[^\w\-]+", "_", item.get("name") or "clip")[:40].strip("_") or "clip"
    dest = BROLL_DIR / topic / f"px_{name}_{item.get('id')}.mp4"
    dest.parent.mkdir(parents=True, exist_ok=True)
    order = ["medium", "small", "large", "tiny"] if quality == "medium" else [quality, "medium", "small", "tiny"]
    last = None
    for q in dict.fromkeys(order):
        try:
            dest.write_bytes(sfx._get(f"{base}_{q}.mp4", 120))
            break
        except Exception as e:  # noqa: BLE001 - try the next size
            last = e
    else:
        raise RuntimeError(f"Download failed: {last}")
    tags = sorted({*[t.lower() for t in item.get("tags") or []], *topic.replace("_", " ").split()})
    return _finish(dest, {"name": item.get("name"), "tags": tags, "source": "pixabay.com",
                          "license": "Pixabay Content License", "page": item.get("page")})


def add_upload(filename: str, data: bytes, topic: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in VIDEO_EXT:
        raise ValueError("Use .mp4, .mov, .m4v, .webm or .mkv files.")
    topic = _topic(topic)
    name = re.sub(r"[^\w\-]+", "_", Path(filename).stem)[:60].strip("_") or "clip"
    dest = BROLL_DIR / topic / f"{name}{ext}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    words = {w for w in re.split(r"[_\-\s]+", Path(filename).stem.lower()) if len(w) > 2 and not w.isdigit()}
    return _finish(dest, {"name": Path(filename).stem, "tags": sorted(words | set(topic.split("_"))),
                          "source": "your file", "license": "yours"})


def set_enabled(rel: str, enabled: bool) -> None:
    m = _meta()
    m.setdefault(rel, {})["enabled"] = enabled
    _save_meta(m)


def set_tags(rel: str, tags: list[str]) -> None:
    _safe(rel)
    m = _meta()
    m.setdefault(rel, {})["tags"] = sorted({t.strip().lower() for t in tags if t.strip()})
    _save_meta(m)


def delete(rel: str) -> None:
    p = _safe(rel)
    m = _meta()
    info = m.pop(rel, {})
    p.unlink()
    if info.get("thumb"):
        (BROLL_DIR / info["thumb"]).unlink(missing_ok=True)
    _save_meta(m)


# ---------------------------------------------------------------- render ----

def plan(words: list[dict], dur: float, settings: dict, seed: int = 0) -> list[dict]:
    """Pick cutaway moments: a spoken word that matches a clip's tags. Times are on the clip's own timeline.

    Returns [{"t", "len", "file", "ss", "word"}]. Never in the first 2 s (the hook face) or last 1 s.
    """
    mode = settings.get("broll", "off")
    if mode in (None, "", "off"):
        return []
    clips = [c for c in library() if c["enabled"] and (c.get("duration") or 0) >= 1.0]
    if not clips:
        return []
    per_min, gap = DENSITY.get(mode, DENSITY["normal"])
    seconds = float(settings.get("broll_seconds") or 1.6)
    limit = max(1, round(dur / 60 * per_min))
    index: dict[str, list[dict]] = {}
    for c in clips:
        for t in c["tags"]:
            for w in t.split():
                if len(w) > 2 and w not in STOP:
                    index.setdefault(_stem(w), []).append(c)
    rng = random.Random(seed)
    picks, used, last_t = [], set(), -99.0
    # keep the speaker's face on screen while the hook title is up (max 4 s)
    first = 2.0
    if settings.get("show_title", True) and settings.get("title_style", "box") != "none":
        first = max(first, min(float(settings.get("title_seconds") or 4.0), 4.0))
    for w in words:
        t = float(w["start"])
        if t < first or t + seconds > dur - 1.0 or t - last_t < gap:
            continue
        key = _stem(w["word"])
        if len(key) < 3 or key in STOP or key not in index:
            continue
        pool = [c for c in index[key] if c["path"] not in used] or index[key]
        c = rng.choice(pool)
        used.add(c["path"])
        span = max(0.0, (c["duration"] or seconds) - seconds - 0.2)
        picks.append({"t": round(t, 2), "len": seconds, "file": str(BROLL_DIR / c["path"]),
                      "ss": round(rng.uniform(0, span), 2) if span > 0 else 0.0, "word": w["word"]})
        last_t = t
        if len(picks) >= limit:
            break
    return picks
