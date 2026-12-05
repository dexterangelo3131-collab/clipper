"""Inspiration: find short-form posts that are working in a niche, so their format can be copied.

Sources that work without logging in:
- YouTube Shorts by hashtag/topic   (youtube.com/hashtag/<tag>/shorts)
- a creator's top clips             (YouTube @channel/shorts, TikTok @user)
- pasted post links                 (TikTok, YouTube, Instagram Reels when public)
Every result gets an "outlier" multiplier = views / median views of the batch: 3x+ means it beat the niche.
"""
from __future__ import annotations

import json
import re
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

import yt_dlp

from .config import WORKSPACE

DIR = WORKSPACE / "inspire"
DIR.mkdir(parents=True, exist_ok=True)
BOARD = DIR / "board.json"
NICHES = ["podcast clips", "streamer clips", "motivation", "trading", "finance", "business", "fitness", "gaming",
          "comedy", "storytime", "sigma", "brainrot", "anime edits", "football", "basketball", "ai tools", "cars"]


def _ydl(n: int):
    return yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "extract_flat": True, "playlistend": n,
                             "skip_download": True, "socket_timeout": 20})


def _platform(url: str) -> str:
    u = url.lower()
    return ("tiktok" if "tiktok.com" in u else "instagram" if "instagram.com" in u
            else "youtube" if "youtu" in u else "other")


def _thumb(e: dict, platform: str) -> str | None:
    th = e.get("thumbnails") or []
    if platform == "youtube" and e.get("id"):
        # the vertical Shorts thumbnail when yt-dlp lists one, else the 4:3 one every video has
        tall = [t for t in th if (t.get("height") or 0) > (t.get("width") or 1)]
        return tall[-1]["url"] if tall else f"https://i.ytimg.com/vi/{e['id']}/hqdefault.jpg"
    if th:
        return sorted(th, key=lambda t: (t.get("width") or 0) * (t.get("height") or 0))[-1].get("url")
    return e.get("thumbnail")


def _item(e: dict, source: str) -> dict:
    url = e.get("webpage_url") or e.get("url") or ""
    if url and not url.startswith("http") and e.get("id"):
        url = f"https://www.youtube.com/shorts/{e['id']}"
    if "youtube.com/watch?v=" in url and (e.get("duration") or 0) <= 75:
        url = f"https://www.youtube.com/shorts/{e.get('id')}"
    pf = _platform(url)
    return {"id": f"{pf}:{e.get('id') or url}", "url": url, "platform": pf, "source": source,
            "title": (e.get("title") or e.get("description") or "").strip()[:140],
            "channel": e.get("uploader") or e.get("channel") or e.get("uploader_id") or "",
            "views": e.get("view_count"), "likes": e.get("like_count"), "duration": e.get("duration"),
            "posted": e.get("timestamp"), "thumb": _thumb(e, pf)}


def _rank(items: list[dict]) -> list[dict]:
    seen, out = set(), []
    for it in items:
        if it["id"] in seen or not it["url"]:
            continue
        seen.add(it["id"])
        out.append(it)
    views = [it["views"] for it in out if it.get("views")]
    med = statistics.median(views) if views else 0
    for it in out:
        it["outlier"] = round(it["views"] / med, 1) if med and it.get("views") else None
    out.sort(key=lambda x: x.get("views") or 0, reverse=True)
    return out


def hashtag(query: str, n: int = 48) -> list[dict]:
    """YouTube Shorts for a topic. Multi-word topics are tried as one hashtag and as separate hashtags."""
    words = re.findall(r"[a-z0-9]+", query.lower())
    if not words:
        raise ValueError("Type a topic or hashtag.")
    tags = ["".join(words)] + ([w for w in words if len(w) > 3][:2] if len(words) > 1 else [])
    items: list[dict] = []
    for tag in tags:
        try:
            with _ydl(n) as y:
                d = y.extract_info(f"https://www.youtube.com/hashtag/{tag}/shorts", download=False)
            items += [_item(e, f"#{tag}") for e in d.get("entries") or []]
        except Exception:  # noqa: BLE001 - a dead hashtag just returns nothing
            continue
        if len(items) >= n:
            break
    return _rank(items)


def creator(url_or_handle: str, n: int = 60) -> list[dict]:
    s = url_or_handle.strip()
    if s.startswith("@"):
        s = f"https://www.youtube.com/{s}"
    if not s.startswith("http"):
        s = "https://" + s
    pf = _platform(s)
    if pf == "youtube" and not re.search(r"/(shorts|videos)/?$", s):
        s = s.rstrip("/") + "/shorts"
    if pf == "instagram":
        raise ValueError("Instagram profiles need a login. Paste single Reel links instead.")
    with _ydl(n) as y:
        d = y.extract_info(s, download=False)
    name = d.get("uploader") or d.get("channel") or d.get("title") or ""
    items = [_item(e, name) for e in d.get("entries") or []]
    for it in items:
        it["channel"] = it["channel"] or name
    return _rank(items)


def links(text: str) -> list[dict]:
    urls = [u for u in re.findall(r"https?://\S+", text)][:30]
    if not urls:
        raise ValueError("Paste one or more post links.")

    def one(u: str) -> dict:
        try:
            with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True, "socket_timeout": 20}) as y:
                return _item(y.extract_info(u, download=False), "pasted")
        except Exception as e:  # noqa: BLE001
            return {"id": u, "url": u, "platform": _platform(u), "source": "pasted", "title": "", "channel": "",
                    "views": None, "duration": None, "thumb": None, "error": str(e)[:120]}
    with ThreadPoolExecutor(4) as ex:
        return _rank(list(ex.map(one, urls)))


def search(kind: str, q: str) -> list[dict]:
    if kind == "creator":
        return creator(q)
    if kind == "links":
        return links(q)
    return hashtag(q)


# ---------------------------------------------------------------- board ----

def board() -> list[dict]:
    return json.loads(BOARD.read_text(encoding="utf-8")) if BOARD.exists() else []


def save(items: list[dict]) -> list[dict]:
    b = board()
    have = {x["id"] for x in b}
    for it in items:
        if it.get("id") and it["id"] not in have:
            b.insert(0, {**it, "saved": time.time()})
            have.add(it["id"])
    BOARD.write_text(json.dumps(b[:500], indent=2, ensure_ascii=False), encoding="utf-8")
    return b


def unsave(item_id: str) -> list[dict]:
    b = [x for x in board() if x["id"] != item_id]
    BOARD.write_text(json.dumps(b, indent=2, ensure_ascii=False), encoding="utf-8")
    return b
