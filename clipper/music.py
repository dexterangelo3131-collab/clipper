"""Background music library: ClipperApp/music/<mood>/*.mp3

Tracks come from the user's own files (drag in / folder) or Freesound (CC0, needs the free key).
At render time a track is picked by mood, looped/trimmed to the clip, faded, and ducked under the voice.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .config import ROOT
from . import sfx

MUSIC_DIR = ROOT / "music"
INDEX = MUSIC_DIR / "library.json"
MOODS = ["hype", "chill", "sad", "suspense", "funny", "motivational", "phonk", "epic"]
MOOD_HELP = {
    "hype": "energetic, big moments", "chill": "calm talking, lifestyle", "sad": "emotional stories",
    "suspense": "tension, mysteries, reveals", "funny": "goofy, comedic", "motivational": "advice, grind, money",
    "phonk": "edits, sigma / gym / car clips", "epic": "cinematic, wins",
}
# where to get free tracks to drop in (opened in the browser by the user)
FREE_SITES = [
    {"name": "TikTok trending sounds (Creative Center)", "url": "https://ads.tiktok.com/business/creativecenter/inspiration/popular/music/pc/en",
     "note": "copyrighted: add these inside TikTok / Reels when you post, don't bake them into the video"},
    {"name": "YouTube Audio Library", "url": "https://studio.youtube.com/channel/UC/music", "note": "free for YouTube, some need credit"},
    {"name": "Pixabay Music", "url": "https://pixabay.com/music/", "note": "free, no credit needed"},
    {"name": "Uppbeat", "url": "https://uppbeat.io/browse/music", "note": "free tier, creator-safe"},
    {"name": "Freesound (CC0)", "url": "https://freesound.org/browse/tags/music/", "note": "public domain"},
]
_KEYS = {
    "motivational": r"\b(grind|discipline|goal|dream|success|work|hustle|million|money|rich|trader|business|life)\b",
    "sad": r"\b(died|death|lost|cry|cried|sad|depress|alone|hurt|pain|miss)\b",
    "suspense": r"\b(secret|mystery|never told|truth|hidden|crazy story|what happened|found out|suddenly)\b",
    "funny": r"\b(haha|lol|funny|joke|hilarious|dumb|stupid|goofy|bruh)\b",
    "hype": r"\b(insane|crazy|let's go|lets go|win|won|hype|fire|massive|huge)\b",
}
AUDIO_EXT = sfx.AUDIO_EXT


def _meta() -> dict:
    return json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else {}


def _save_meta(m: dict) -> None:
    INDEX.write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")


def ensure_dirs() -> None:
    for m in MOODS:
        (MUSIC_DIR / m).mkdir(parents=True, exist_ok=True)


def library() -> list[dict]:
    ensure_dirs()
    meta = _meta()
    out = []
    for p in sorted(MUSIC_DIR.rglob("*")):
        if p.suffix.lower() not in AUDIO_EXT or not p.is_file():
            continue
        rel = p.relative_to(MUSIC_DIR).as_posix()
        m = meta.get(rel, {})
        out.append({"path": rel, "name": m.get("name") or p.stem.replace("_", " "), "mood": rel.split("/")[0],
                    "source": m.get("source", "your file"), "license": m.get("license", "yours"),
                    "credit": m.get("credit", ""), "page": m.get("page"), "enabled": m.get("enabled", True),
                    "content_id": m.get("content_id", False)})
    return out


def _safe(rel: str) -> Path:
    p = (MUSIC_DIR / rel).resolve()
    if MUSIC_DIR.resolve() not in p.parents or not p.is_file():
        raise ValueError("unknown track")
    return p


def set_enabled(rel: str, enabled: bool) -> None:
    m = _meta()
    m.setdefault(rel, {})["enabled"] = enabled
    _save_meta(m)


def delete(rel: str) -> None:
    _safe(rel).unlink()
    m = _meta()
    m.pop(rel, None)
    _save_meta(m)


def add_upload(filename: str, data: bytes, mood: str) -> str:
    if mood not in MOODS:
        raise ValueError("unknown mood")
    ext = Path(filename).suffix.lower()
    if ext not in AUDIO_EXT:
        raise ValueError("Use .mp3, .wav, .ogg, .m4a or .flac files.")
    name = re.sub(r"[^\w\-]+", "_", Path(filename).stem)[:60].strip("_") or "track"
    dest = MUSIC_DIR / mood / f"{name}{ext}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return dest.relative_to(MUSIC_DIR).as_posix()


def search(query: str) -> list[dict]:
    return sfx.freesound_search(query + " music", max_dur=300, min_dur=25, page_size=15)


def download(item: dict, mood: str) -> str:
    if mood not in MOODS:
        raise ValueError("unknown mood")
    url = item.get("preview", "")
    pixabay = item.get("source") == "pixabay"
    if pixabay:
        if not url.startswith("https://cdn.pixabay.com/audio/"):
            raise ValueError("unexpected download host")
    elif not url.startswith(("https://cdn.freesound.org/", "https://freesound.org/")):
        raise ValueError("unexpected download host")
    name = re.sub(r"[^\w\-]+", "_", item["name"])[:50].strip("_") or "track"
    dest = MUSIC_DIR / mood / f"{'px' if pixabay else 'fs'}_{name}{'_' + str(item.get('id')) if pixabay else ''}.mp3"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(sfx._get(url, 90))
    rel = dest.relative_to(MUSIC_DIR).as_posix()
    m = _meta()
    m[rel] = {"name": item["name"], "source": "pixabay.com" if pixabay else "freesound.org",
              "license": "Pixabay Content License" if pixabay else "CC0",
              "credit": f"{item['name']} by {item.get('user', '')}", "page": item.get("page"),
              "content_id": bool(item.get("content_id")), "added": time.time(), "enabled": True}
    _save_meta(m)
    return rel


def guess_mood(text: str) -> str:
    scores = {m: len(re.findall(rx, text, re.I)) for m, rx in _KEYS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] else "chill"


def pick(mood: str, text: str, seed: int) -> Path | None:
    """Pick an enabled track. mood='auto' guesses from the clip text; falls back to any mood that has tracks."""
    tracks = [t for t in library() if t["enabled"]]
    if not tracks:
        return None
    want = guess_mood(text) if mood in (None, "", "auto") else mood
    order = [want] + [m for m in ("chill", "motivational", "hype", "epic") if m != want] + MOODS
    for m in order:
        pool = [t for t in tracks if t["mood"] == m]
        if pool:
            return MUSIC_DIR / pool[seed % len(pool)]["path"]
    return None
