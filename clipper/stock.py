"""Free stock finder: music and B-roll from Pixabay (Pixabay Content License: free for videos, no credit needed).

It opens Pixabay's public search pages in a headless Edge window (no login, nothing of yours) once per search,
like a person browsing, and reads the results the page itself loads. Only the search-path pages are used
(robots.txt allows /music/search/<words>/ and /videos/search/<words>/; it disallows filter / order parameters,
so the "trending" ranking is computed here from each track's own numbers: downloads per day since upload).
"""
from __future__ import annotations

import datetime as dt
import re
import threading
import urllib.parse

SITE = "https://pixabay.com"
CDN_AUDIO = "https://cdn.pixabay.com/audio/"
CDN_VIDEO = "https://cdn.pixabay.com/video/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0")
_lock = threading.Lock()

# searches behind each "trending" mood button (2-3 pages each, merged and ranked)
MUSIC_PRESETS = {
    "motivational": ["motivational", "inspiring", "motivation epic"],
    "phonk": ["phonk", "gym phonk"],
    "epic": ["epic cinematic", "epic trailer"],
    "hype": ["energetic", "hype"],
    "chill": ["lofi", "chill background"],
    "sad": ["sad piano", "emotional"],
    "suspense": ["suspense", "dark tension"],
    "funny": ["funny", "quirky comedy"],
}
BROLL_PRESETS = ["money", "luxury car", "gym workout", "city night", "success", "stock market", "private jet",
                 "studying", "sunrise", "ocean waves", "crowd cheering", "laptop work"]


def _path_query(q: str) -> str:
    q = re.sub(r"[^\w\s\-]", " ", q).strip().lower()
    q = re.sub(r"\s+", " ", q)
    if not q:
        raise ValueError("Type something to search for.")
    return urllib.parse.quote(q)


def _open_pages(urls: list[str], on_response=None, evaluate: str | None = None) -> list:
    """Visit each URL in one headless Edge session; return evaluate() results per page."""
    from playwright.sync_api import sync_playwright

    if not _lock.acquire(timeout=90):
        raise RuntimeError("Another stock search is still running. Try again in a moment.")
    try:
        out = []
        with sync_playwright() as pw:
            from .scout import launch_browser
            b = launch_browser(pw, headless=True, args=["--disable-blink-features=AutomationControlled"])
            ctx = b.new_context(viewport={"width": 1280, "height": 900}, locale="en-US", user_agent=UA)
            page = ctx.new_page()
            if on_response:
                page.on("response", on_response)
            for i, u in enumerate(urls):
                page.goto(u, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(3500)
                out.append(page.evaluate(evaluate) if evaluate else None)
                if i < len(urls) - 1:
                    page.wait_for_timeout(1500)   # human pace between pages
            b.close()
        return out
    finally:
        _lock.release()


# ------------------------------------------------------------------ music ----

def _music_item(r: dict) -> dict | None:
    src = (r.get("sources") or {}).get("src") or ""
    if not src.startswith(CDN_AUDIO):
        return None
    user = r.get("user") or {}
    # the JSON's uploadDate is the page's render time; the real upload day is in the file path (/audio/YYYY/MM/DD/)
    m = re.search(r"/audio/(\d{4})/(\d{2})/(\d{2})/", src)
    up = f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else ""
    try:
        days = max((dt.datetime.now() - dt.datetime.fromisoformat(up)).total_seconds() / 86400, 3.0)
    except ValueError:
        days = 365.0
    dl = int(r.get("downloadCount") or 0)
    return {
        "source": "pixabay", "id": str(r.get("id")), "name": (r.get("name") or "").strip() or "Untitled",
        "user": user.get("username") or "", "duration": int(r.get("duration") or 0), "preview": src,
        "page": SITE + (r.get("href") or ""), "thumb": (r.get("sources") or {}).get("thumbnailUrl"),
        "downloads": dl, "views": int(r.get("viewCount") or 0), "likes": int(r.get("likeCount") or 0),
        "uploaded": up[:10], "days": round(days), "per_day": round(dl / days, 1),
        # tracks registered with YouTube Content ID can get a (usually harmless) claim on YouTube uploads
        "content_id": bool(r.get("hasYoutubeContentId")),
        "tags": [t[0] for t in (r.get("tagList") or []) if t] + ([r["primaryTag"][0]] if r.get("primaryTag") else []),
    }


def music_search(queries: list[str] | str, pages: int = 1) -> list[dict]:
    """Search Pixabay Music; results ranked by downloads per day (what's trending right now)."""
    if isinstance(queries, str):
        queries = [queries]
    urls = []
    for q in queries[:4]:
        base = f"{SITE}/music/search/{_path_query(q)}/"
        urls += [base] + [f"{base}?pagi={p}" for p in range(2, pages + 1)]
    found: dict[str, dict] = {}

    def on(resp):
        if "/bootstrap/" in resp.url and resp.status == 200:
            try:
                for r in ((resp.json().get("page") or {}).get("results") or []):
                    it = _music_item(r)
                    if it:
                        found.setdefault(it["id"], it)
            except Exception:
                pass

    _open_pages(urls, on_response=on)
    items = list(found.values())
    items.sort(key=lambda x: x["per_day"], reverse=True)
    return items


def trending_music(mood: str) -> list[dict]:
    qs = MUSIC_PRESETS.get(mood) or [mood]
    items = music_search(qs, pages=1)
    for it in items:
        it["mood"] = mood if mood in MUSIC_PRESETS else None
    return items[:40]


# ------------------------------------------------------------------ video ----

_VIDEO_JS = r"""() => {
  const seen = new Set(), out = [];
  for (const a of document.querySelectorAll('a[href*="/videos/"]')) {
    const h = a.getAttribute('href') || '';
    if (!/^\/videos\/[a-z0-9-]+-\d+\/$/.test(h) || seen.has(h)) continue;
    const box = a.closest('[class*="container"]') || a.parentElement;
    const img = box && box.querySelector('img[src*="cdn.pixabay.com/video/"]');
    if (!img) continue;
    seen.add(h);
    out.push({href: h, img: img.currentSrc || img.src, alt: img.alt || '', text: (box.innerText || '').slice(0, 120)});
  }
  return out;
}"""


def _video_item(r: dict) -> dict | None:
    m = re.match(r"(https://cdn\.pixabay\.com/video/.+?)_tiny\.(?:jpg|webp)", r.get("img") or "")
    if not m:
        return None
    base = m.group(1)
    lines = [l.strip() for l in (r.get("text") or "").split("\n") if l.strip()]
    dur = next((l for l in lines if re.fullmatch(r"\d+:\d\d", l)), "")
    q = next((l for l in lines if l in ("SD", "HD", "4K", "8K")), "")
    secs = int(dur.split(":")[0]) * 60 + int(dur.split(":")[1]) if dur else 0
    vid = r["href"].rstrip("/").rsplit("-", 1)[-1]
    alt = r.get("alt") or ""
    if "http" in alt or len(alt) > 90:      # some uploaders put links in the alt text
        alt = ""
    slug_words = r["href"].strip("/").split("/")[-1].rsplit("-", 1)[0].replace("-", " ")
    return {"source": "pixabay", "id": vid, "name": alt or slug_words.title(), "page": SITE + r["href"],
            "thumb": base + "_tiny.jpg", "preview": base + "_tiny.mp4", "base": base,
            "duration": secs, "quality": q, "tags": sorted({w.lower() for w in re.split(r"[,\s]+", alt or slug_words) if len(w) > 2})}


def video_search(query: str, pages: int = 1) -> list[dict]:
    base = f"{SITE}/videos/search/{_path_query(query)}/"
    urls = [base] + [f"{base}?pagi={p}" for p in range(2, pages + 1)]
    out, seen = [], set()
    for page in _open_pages(urls, evaluate=_VIDEO_JS):
        for r in page or []:
            it = _video_item(r)
            if it and it["id"] not in seen:
                seen.add(it["id"])
                out.append(it)
    return out
