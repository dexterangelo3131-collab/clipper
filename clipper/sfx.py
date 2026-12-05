"""Sound-effect library + automatic SFX cues.

Library lives in ClipperApp/sfx/<category>/ :
- a starter pack synthesized locally on first use (royalty-free, nothing downloaded)
- any .wav/.mp3/.ogg you drop into a category folder
- MyInstants (meme / brainrot soundboard, no key) search + one-click packs
- optional Freesound downloads (CC0 only) when FREESOUND_API_KEY is set in .env
"""
from __future__ import annotations

import html
import json
import os
import re
import time
import urllib.parse
import urllib.request
import wave
from pathlib import Path

import numpy as np

from .config import ROOT

SFX_DIR = ROOT / "sfx"
INDEX = SFX_DIR / "library.json"
SR = 48000
CATEGORIES = ["whoosh", "boom", "meme", "brainrot", "pop", "ding", "cash", "riser", "transition", "glitch",
              "laugh", "fail", "click", "scratch", "other"]
CATEGORY_HELP = {
    "whoosh": "hook title + fast moves", "boom": "impacts on shock lines", "meme": "vine boom, bruh, fahh…",
    "brainrot": "skibidi, sigma, rizz…", "pop": "quick reactions", "ding": "facts and numbers",
    "cash": "money talk", "riser": "build-up before a reveal", "transition": "between ideas",
    "glitch": "errors and plot twists", "laugh": "jokes", "fail": "losses and mistakes",
    "click": "UI / list beats", "scratch": "\"wait, what?\" turns", "other": "never auto-picked",
}
AUDIO_EXT = {".wav", ".mp3", ".ogg", ".m4a", ".flac"}


# ------------------------------------------------------------ synthesis ----

def _env(n, a=0.005, r=0.2):
    t = np.arange(n) / SR
    att = np.clip(t / max(a, 1e-4), 0, 1)
    rel = np.exp(-t / max(r, 1e-4))
    return att * rel


def _noise(n, seed=0):
    return np.random.default_rng(seed).standard_normal(n)


def _lowpass(x, cutoff):
    """One-pole low-pass; cutoff may be an array (time-varying)."""
    cutoff = np.broadcast_to(np.asarray(cutoff, dtype=float), x.shape)
    a = np.exp(-2 * np.pi * cutoff / SR)
    y = np.empty_like(x)
    prev = 0.0
    for i in range(len(x)):
        prev = (1 - a[i]) * x[i] + a[i] * prev
        y[i] = prev
    return y


def _whoosh(dur=0.7, up=True, seed=1):
    n = int(dur * SR)
    t = np.linspace(0, 1, n)
    sweep = 300 + 5000 * (np.sin(np.pi * t) ** 2 if up else (1 - t) ** 2)
    x = _lowpass(_noise(n, seed), sweep) - _lowpass(_noise(n, seed), sweep * 0.25)
    return x * np.sin(np.pi * t) ** 1.5


def _pop():
    n = int(0.12 * SR)
    t = np.arange(n) / SR
    f = 900 * np.exp(-t * 30) + 250
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, 0.001, 0.03)


def _ding():
    n = int(1.4 * SR)
    t = np.arange(n) / SR
    x = sum(a * np.sin(2 * np.pi * f * t) * np.exp(-t * d)
            for f, a, d in ((1318, 1, 3), (2637, .45, 5), (3951, .2, 8), (1975, .25, 4)))
    return x * _env(n, 0.002, 10)


def _boom():
    n = int(1.2 * SR)
    t = np.arange(n) / SR
    f = 120 * np.exp(-t * 6) + 38
    sub = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 3.2)
    hit = _lowpass(_noise(n, 3), 1800) * np.exp(-t * 25) * 0.8
    return np.tanh((sub + hit) * 1.6)


def _riser(dur=1.6):
    n = int(dur * SR)
    t = np.linspace(0, 1, n)
    tone = np.sin(2 * np.pi * np.cumsum(200 + 1400 * t ** 2) / SR)
    air = _lowpass(_noise(n, 5), 500 + 7000 * t) * 0.6
    return (tone * 0.5 + air) * t ** 2


def _click():
    n = int(0.04 * SR)
    return _noise(n, 7) * _env(n, 0.0005, 0.004) + np.sin(2 * np.pi * 2200 * np.arange(n) / SR) * _env(n, 0.0005, 0.01)


def _scratch():
    n = int(0.5 * SR)
    t = np.arange(n) / SR
    rate = 1 + 0.9 * np.sin(2 * np.pi * 7 * t)
    src = _lowpass(_noise(int(n * 2), 9), 2500)
    pos = np.clip(np.cumsum(rate), 0, len(src) - 1).astype(int)
    return src[pos] * np.sin(np.pi * t / t[-1]) * 1.5


STARTER = {
    "whoosh/whoosh_in.wav": lambda: _whoosh(0.7, True, 1),
    "whoosh/swoosh_fast.wav": lambda: _whoosh(0.35, True, 2),
    "whoosh/whoosh_out.wav": lambda: _whoosh(0.8, False, 4),
    "pop/pop.wav": _pop,
    "ding/ding.wav": _ding,
    "boom/boom.wav": _boom,
    "riser/riser.wav": _riser,
    "click/click.wav": _click,
    "scratch/record_scratch.wav": _scratch,
}


def _write_wav(path: Path, x: np.ndarray) -> None:
    x = x / (np.max(np.abs(x)) + 1e-9) * 0.89            # peak about -1 dBFS
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    stereo = np.repeat(pcm[:, None], 2, axis=1)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(stereo.tobytes())


def ensure_starter_pack() -> None:
    for rel, fn in STARTER.items():
        p = SFX_DIR / rel
        if not p.exists():
            _write_wav(p, fn())
    for c in CATEGORIES:
        (SFX_DIR / c).mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------- index ----

def _meta() -> dict:
    return json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else {}


def _save_meta(meta: dict) -> None:
    INDEX.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")


def library() -> list[dict]:
    """All sounds on disk, grouped by folder (= category)."""
    ensure_starter_pack()
    meta = _meta()
    out = []
    for p in sorted(SFX_DIR.rglob("*")):
        if p.suffix.lower() not in AUDIO_EXT or not p.is_file():
            continue
        rel = p.relative_to(SFX_DIR).as_posix()
        cat = rel.split("/")[0] if "/" in rel else "other"
        m = meta.get(rel, {})
        out.append({"path": rel, "name": m.get("name") or p.stem.replace("_", " "), "category": cat,
                    "source": m.get("source", "starter pack" if rel in STARTER else "your file"),
                    "license": m.get("license", "royalty-free (generated)" if rel in STARTER else "yours"),
                    "credit": m.get("credit", ""), "page": m.get("page"), "enabled": m.get("enabled", True)})
    return out


def set_enabled(rel: str, enabled: bool) -> None:
    meta = _meta()
    meta.setdefault(rel, {})["enabled"] = enabled
    _save_meta(meta)


def _safe_rel(rel: str) -> Path:
    p = (SFX_DIR / rel).resolve()
    if SFX_DIR.resolve() not in p.parents or not p.is_file():
        raise ValueError("unknown sound")
    return p


def delete(rel: str) -> None:
    p = _safe_rel(rel)
    p.unlink()
    meta = _meta()
    meta.pop(rel, None)
    _save_meta(meta)


def move(rel: str, category: str) -> str:
    if category not in CATEGORIES:
        raise ValueError("unknown category")
    p = _safe_rel(rel)
    dest = SFX_DIR / category / p.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    p.replace(dest)
    new = dest.relative_to(SFX_DIR).as_posix()
    meta = _meta()
    if rel in meta:
        meta[new] = meta.pop(rel)
    _save_meta(meta)
    return new


def add_upload(filename: str, data: bytes, category: str) -> str:
    if category not in CATEGORIES:
        raise ValueError("unknown category")
    ext = Path(filename).suffix.lower()
    if ext not in AUDIO_EXT:
        raise ValueError("Use .mp3, .wav, .ogg, .m4a or .flac files.")
    name = re.sub(r"[^\w\-]+", "_", Path(filename).stem)[:50].strip("_") or "sound"
    dest = SFX_DIR / category / f"{name}{ext}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return dest.relative_to(SFX_DIR).as_posix()


def pick(category: str, seed: int = 0) -> Path | None:
    """Choose an enabled sound from a category (rotates by seed so clips vary)."""
    items = [s for s in library() if s["category"] == category and s["enabled"]]
    if not items:
        return None
    return SFX_DIR / items[seed % len(items)]["path"]


# --------------------------------------------------------------- sources ----

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ClipperApp/2.0"}
FS_API = "https://freesound.org/apiv2/search/text/"
MI_BASE = "https://www.myinstants.com"


def _get(url: str, timeout: int = 20) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def has_freesound() -> bool:
    return bool(os.environ.get("FREESOUND_API_KEY"))


def freesound_search(query: str, max_dur: float = 6.0, min_dur: float = 0.0, page_size: int = 20) -> list[dict]:
    key = os.environ.get("FREESOUND_API_KEY")
    if not key:
        raise RuntimeError("Freesound needs a free key: add it in Settings → Keys (get one at freesound.org/apiv2/apply).")
    params = {"query": query, "filter": f'license:"Creative Commons 0" duration:[{min_dur} TO {max_dur}]',
              "sort": "rating_desc", "fields": "id,name,duration,username,license,previews,url",
              "page_size": page_size, "token": key}
    data = json.loads(_get(FS_API + "?" + urllib.parse.urlencode(params)).decode())
    return [{"source": "freesound", "id": str(x["id"]), "name": x["name"], "duration": round(x["duration"], 1),
             "user": x["username"], "license": "CC0", "page": x["url"], "preview": x["previews"]["preview-hq-mp3"]}
            for x in data.get("results", [])]


_MI_ITEM = re.compile(r"play\('(/media/sounds/[^']+?\.mp3)'[^)]*\)\"[^>]*title=\"Play ([^\"]*?) sound\".*?"
                      r"href=\"(/[a-z]{2}/instant/[^\"]+)\"", re.S)


def myinstants_search(query: str, limit: int = 24) -> list[dict]:
    """Search the MyInstants soundboard (meme / brainrot sounds). No key needed."""
    html_text = _get(f"{MI_BASE}/en/search/?name={urllib.parse.quote_plus(query)}").decode("utf-8", "replace")
    out, seen = [], set()
    for path, name, page in _MI_ITEM.findall(html_text):
        if path in seen:
            continue
        seen.add(path)
        name = html.unescape(name).strip()
        out.append({"source": "myinstants", "id": Path(path).stem, "name": name, "duration": None,
                    "user": "", "license": "meme sound (check before monetizing)",
                    "page": MI_BASE + page, "preview": MI_BASE + path})
        if len(out) >= limit:
            break
    return out


def search(query: str, source: str = "myinstants") -> list[dict]:
    return freesound_search(query) if source == "freesound" else myinstants_search(query)


_ALLOWED = ("https://cdn.freesound.org/", "https://freesound.org/", MI_BASE + "/media/sounds/")


def download(item: dict, category: str) -> str:
    if category not in CATEGORIES:
        raise ValueError("unknown category")
    url = item.get("preview", "")
    if not url.startswith(_ALLOWED):
        raise ValueError("unexpected download host")
    name = re.sub(r"[^\w\-]+", "_", item.get("name", ""))[:40].strip("_") or "sound"
    prefix = "fs" if item.get("source") == "freesound" else "mi"
    dest = SFX_DIR / category / f"{prefix}_{name}.mp3"
    dest.parent.mkdir(parents=True, exist_ok=True)
    data = _get(url, 30)
    if len(data) > 6_000_000:
        raise ValueError("That sound is too big (over 6 MB).")
    dest.write_bytes(data)
    rel = dest.relative_to(SFX_DIR).as_posix()
    meta = _meta()
    meta[rel] = {"name": item.get("name"), "source": "freesound.org" if prefix == "fs" else "myinstants.com",
                 "license": item.get("license", ""), "credit": f"{item.get('name')} by {item['user']}" if item.get("user") else "",
                 "page": item.get("page"), "added": time.time(), "enabled": True}
    _save_meta(meta)
    return rel


# one-click packs: (category, MyInstants search) - the top (most played) result of each search is added
PACKS = {
    "meme": {"label": "Meme essentials", "items": [
        ("meme", "vine boom"), ("meme", "bruh"), ("meme", "fahhh"), ("meme", "emotional damage"),
        ("meme", "metal pipe"), ("meme", "taco bell bong"), ("meme", "huh cat"), ("meme", "oh no no no"),
        ("meme", "anime wow"), ("meme", "among us"), ("meme", "what the hell"), ("meme", "dun dun dun"),
        ("laugh", "sitcom laugh"), ("fail", "sad trombone"), ("fail", "spongebob fail"),
        ("scratch", "record scratch")]},
    "brainrot": {"label": "Brainrot pack", "items": [
        ("brainrot", "skibidi"), ("brainrot", "sigma"), ("brainrot", "rizz"), ("brainrot", "giga chad"),
        ("brainrot", "ohio"), ("brainrot", "mewing"), ("brainrot", "fanum tax"), ("brainrot", "erm what the sigma"),
        ("brainrot", "phonk"), ("brainrot", "sus"), ("glitch", "windows error"), ("brainrot", "goofy ahh")]},
    "editing": {"label": "Editing basics (whoosh, impacts…)", "items": [
        ("whoosh", "whoosh"), ("whoosh", "swoosh"), ("transition", "transition"), ("boom", "boom"),
        ("boom", "bass drop"), ("ding", "ding"), ("ding", "correct answer"), ("cash", "cash register"),
        ("riser", "suspense"), ("glitch", "glitch"), ("pop", "pop"), ("click", "camera shutter")]},
}


def install_pack(name: str, log=print) -> dict:
    pack = PACKS[name]
    have = {s.get("page") for s in library()}
    added, failed = [], []
    for cat, q in pack["items"]:
        try:
            res = myinstants_search(q, limit=3)
            item = next((r for r in res if r["page"] not in have), None)
            if not item:
                continue
            added.append(download(item, cat))
            have.add(item["page"])
            time.sleep(0.4)  # be polite to the site
        except Exception as e:  # noqa: BLE001 - one bad sound shouldn't stop the pack
            failed.append(f"{q}: {str(e)[:80]}")
            log(f"pack {name}: {q} failed ({e})")
    return {"added": added, "failed": failed}


# ----------------------------------------------------------------- cues ----

DENSITY = {  # max cues, min gap between cues (s), use meme sounds
    "light": (2, 6.0, False), "normal": (4, 4.5, False), "heavy": (8, 2.8, True), "brainrot": (14, 1.8, True),
}
_SHOCK = re.compile(r"\b(crazy|insane|no way|what|wow|bro|literally|never|boom|wait|oh my god|omg|bang|"
                    r"unbelievable|shocking|impossible|holy)\b", re.I)
_MONEY = re.compile(r"(\$|dollars?|money|rich|million|billion|paid|profit|cash|income)", re.I)
_NUM = re.compile(r"(\d|thousand|percent|%)", re.I)
_FUNNY = re.compile(r"\b(haha|lol|funny|joke|hilarious|laugh|dumb|stupid|goofy)\b", re.I)
_FAIL = re.compile(r"\b(lost|lose|failed|fail|broke|wrong|mistake|worst|blew|crashed|died|fired)\b", re.I)
_TWIST = re.compile(r"\b(but|actually|turns out|plot twist|until|suddenly)\b", re.I)


def available_kinds() -> set[str]:
    return {s["category"] for s in library() if s["enabled"]}


def auto_cues(words: list[dict], start: float, end: float, has_title: bool, density: str = "normal") -> list[dict]:
    """Offline cue rules. words use clip-relative times when start=0.
    Returns [{t, kind}] relative to clip start. Kinds without sounds in the library are skipped later."""
    max_n, gap, memes = DENSITY.get(density, DENSITY["normal"])
    have = available_kinds()
    cues = [{"t": 0.0, "kind": "whoosh"}] if has_title else []
    clip = [w for w in words if start + 1.2 <= w["start"] < end - 0.8]
    last = 0.0
    per_kind: dict[str, int] = {}
    cap = 1 if density == "light" else 2
    for i, w in enumerate(clip):
        rel = w["start"] - start
        if rel - last < gap:
            continue
        txt = w["word"].strip()
        end_s = txt.endswith(("!", "?", "."))
        kind = None
        if _MONEY.search(txt):
            kind = "cash" if "cash" in have else "ding"
        elif _SHOCK.search(txt) and end_s:
            kind = "meme" if memes and "meme" in have and i % 2 else "boom"
        elif _FAIL.search(txt):
            kind = "fail" if "fail" in have else ("meme" if memes else "boom")
        elif _FUNNY.search(txt):
            kind = "laugh" if "laugh" in have else ("meme" if memes else "pop")
        elif _NUM.search(txt):
            kind = "ding"
        elif _TWIST.search(txt) and i and clip[i - 1]["word"].strip().endswith((".", "?", "!")):
            kind = "scratch" if density in ("heavy", "brainrot") else "transition"
        elif memes and end_s and txt.endswith("!"):
            kind = "brainrot" if density == "brainrot" and "brainrot" in have else "meme"
        elif density == "brainrot" and end_s and rel - last > gap * 2:
            kind = "brainrot" if "brainrot" in have else "pop"
        if kind and per_kind.get(kind, 0) >= cap:   # variety: don't spam one kind of sound
            alt = "brainrot" if density == "brainrot" else "meme"
            kind = alt if memes and alt != kind and per_kind.get(alt, 0) < cap * 2 else None
        if kind:
            per_kind[kind] = per_kind.get(kind, 0) + 1
            # land impacts on the end of the word, everything else on its start
            t = w["end"] - start if kind in ("boom", "meme", "brainrot", "fail") else rel
            cues.append({"t": round(max(0.0, t), 2), "kind": kind})
            last = rel
        if len(cues) >= max_n + (1 if has_title else 0):
            break
    return cues


def resolve(cues: list[dict], seed: int) -> list[dict]:
    """Attach a sound file to each cue (falling back to a close category), dropping cues with no sound."""
    fallback = {"meme": "boom", "brainrot": "meme", "cash": "ding", "fail": "boom", "laugh": "pop",
                "transition": "whoosh", "glitch": "scratch", "riser": "whoosh", "scratch": "pop", "click": "pop"}
    out, used = [], {}
    for c in cues:
        kind = c["kind"]
        p = pick(kind, seed + used.get(kind, 0))
        while p is None and kind in fallback:
            kind = fallback[kind]
            p = pick(kind, seed + used.get(kind, 0))
        used[kind] = used.get(kind, 0) + 1   # the next cue of the same kind gets the next sound
        if p:
            out.append({**c, "kind": kind, "file": str(p)})
    return out
