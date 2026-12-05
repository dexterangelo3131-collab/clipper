"""Analytics: track how your posted clips perform, like a social media manager would.

- Accounts: your YouTube channels and TikTok profiles. "Sync" lists their recent posts (public data via
  yt-dlp, no login, no API keys) and adds them.
- Posts: any public YouTube / TikTok link (others are tried with yt-dlp; Instagram / Facebook can be
  entered by hand). Every refresh stores a snapshot (views, likes, comments, shares) so growth is visible.
- Money: link an account or post to a Whop / Content Rewards campaign and Clipper estimates the payout
  (views / 1000 x CPM, capped at the campaign's max payout per clip).
- Insights: what works (length, platform, posting hour, hook style), a Claude-written manager report when
  the API key is set, and "replicate": send your best posts to the Style Lab.
"""
from __future__ import annotations

import json
import re
import statistics
import threading
import time
import traceback
from datetime import datetime

from .config import WORKSPACE, load_settings

AN_DIR = WORKSPACE / "analytics"
AN_DIR.mkdir(parents=True, exist_ok=True)
DB = AN_DIR / "data.json"
_lock = threading.Lock()
STATE = {"status": "idle", "stage": "", "progress": 0.0, "error": None, "last_refresh": None}
REFRESH_EVERY = 3 * 3600          # background refresh while the app is open
FRESH_DAYS, MAX_DAYS = 30, 120    # refresh young posts every time, older ones daily, stop after MAX_DAYS


# ---- storage -----------------------------------------------------------------------

def _load() -> dict:
    if DB.exists():
        return json.loads(DB.read_text(encoding="utf-8"))
    return {"accounts": [], "posts": [], "report": None}


def _save(d: dict) -> None:
    tmp = DB.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DB)


def platform_of(url: str) -> str:
    u = url.lower()
    for key, name in (("youtube.com", "youtube"), ("youtu.be", "youtube"), ("tiktok.com", "tiktok"),
                      ("instagram.com", "instagram"), ("facebook.com", "facebook"), ("fb.watch", "facebook"),
                      ("x.com", "x"), ("twitter.com", "x"), ("kick.com", "kick"), ("twitch.tv", "twitch")):
        if key in u:
            return name
    return "other"


def _norm(url: str) -> str:
    url = url.strip().split("?")[0].rstrip("/") if "youtube.com/watch" not in url else url.strip()
    m = re.search(r"(?:youtube\.com/(?:shorts/|watch\?v=)|youtu\.be/)([\w-]{11})", url)
    return f"https://www.youtube.com/shorts/{m.group(1)}" if m else url


# ---- yt-dlp ------------------------------------------------------------------------

def _ydl(url: str, flat: bool = False, n: int = 30) -> dict:
    import yt_dlp
    o = {"quiet": True, "no_warnings": True, "skip_download": True}
    if flat:
        o.update(extract_flat="in_playlist", playlistend=n)
    with yt_dlp.YoutubeDL(o) as y:
        return y.extract_info(url, download=False)


def _account_url(url: str) -> str:
    """Point a YouTube channel at its Shorts tab (that's where clips live)."""
    u = url.strip().rstrip("/")
    if platform_of(u) == "youtube" and re.search(r"youtube\.com/(@[^/]+|channel/[^/]+|c/[^/]+)$", u):
        return u + "/shorts"
    return u


# ---- campaigns / money -----------------------------------------------------------------

def campaigns() -> dict[str, dict]:
    try:
        from . import scout
        return {c["id"]: c for c in scout.load_latest().get("campaigns", [])}
    except Exception:
        return {}


def earnings(views: int | None, camp: dict | None) -> float | None:
    if not views or not camp or not camp.get("cpm"):
        return None
    est = views / 1000 * camp["cpm"]
    if camp.get("max_payout"):
        est = min(est, camp["max_payout"])
    return round(est, 2)


# ---- accounts and posts ------------------------------------------------------------------

def add_account(url: str, campaign: str | None = None) -> dict:
    url = url.strip()
    if url.startswith("@"):
        raise ValueError("Paste the full channel link, e.g. youtube.com/@name or tiktok.com/@name.")
    if not url.lower().startswith("http"):
        url = "https://" + url
    url = _account_url(url)
    plat = platform_of(url)
    if plat not in ("youtube", "tiktok"):
        raise ValueError("Channel linking works for YouTube and TikTok. "
                         "For Instagram / Facebook, add post links one by one under Single posts.")
    with _lock:
        d = _load()
        if any(a["url"] == url for a in d["accounts"]):
            raise ValueError("That channel is already linked.")
        acc = {"id": f"a{int(time.time() * 1000)}", "url": url, "platform": plat, "name": url.split("/")[3] if
               url.count("/") >= 3 else url, "campaign": campaign or None, "added": time.time(), "synced": None}
        d["accounts"].append(acc)
        _save(d)
    return acc


def remove_account(aid: str, drop_posts: bool = False) -> None:
    with _lock:
        d = _load()
        d["accounts"] = [a for a in d["accounts"] if a["id"] != aid]
        if drop_posts:
            d["posts"] = [p for p in d["posts"] if p.get("account") != aid]
        _save(d)


def add_posts(urls: list[str], campaign: str | None = None, account: str | None = None) -> int:
    n = 0
    with _lock:
        d = _load()
        have = {p["url"] for p in d["posts"]}
        for u in urls:
            u = u.strip()
            if not u.startswith("http"):
                continue
            u = _norm(u)
            if u in have:
                continue
            d["posts"].append({"id": f"p{int(time.time() * 1000)}{n}", "url": u, "platform": platform_of(u),
                               "title": "", "account": account, "campaign": campaign or None,
                               "added": time.time(), "snaps": [], "manual": False})
            have.add(u)
            n += 1
        _save(d)
    return n


def update_post(pid: str, **kw) -> None:
    with _lock:
        d = _load()
        for p in d["posts"]:
            if p["id"] == pid:
                if "manual_views" in kw:     # hand-entered numbers (Instagram / Facebook)
                    v = kw.pop("manual_views")
                    snap = [time.time(), int(v or 0), int(kw.pop("manual_likes", 0) or 0),
                            int(kw.pop("manual_comments", 0) or 0), None]
                    p["snaps"].append(snap)
                    p["manual"] = True
                p.update({k: v for k, v in kw.items() if k in ("campaign", "title", "notes")})
        _save(d)


def remove_post(pid: str) -> None:
    with _lock:
        d = _load()
        d["posts"] = [p for p in d["posts"] if p["id"] != pid]
        _save(d)


# ---- refresh -----------------------------------------------------------------------------

def _due(p: dict, now: float, force: bool) -> bool:
    if p.get("manual") and p.get("error_kind") == "unsupported":
        return False
    posted = p.get("posted") or p.get("added")
    age_days = (now - posted) / 86400
    if age_days > MAX_DAYS and p.get("snaps"):
        return False
    last = p["snaps"][-1][0] if p.get("snaps") else 0
    if force:
        return now - last > 600
    return now - last > (REFRESH_EVERY - 300 if age_days <= FRESH_DAYS else 86400)


def refresh(force: bool = True, log=None) -> dict:
    """Sync accounts, then snapshot every post that is due. Runs in a background thread."""
    if STATE["status"] == "refreshing":
        return STATE
    STATE.update(status="refreshing", stage="Syncing accounts", progress=0.0, error=None)
    try:
        d = _load()
        for a in d["accounts"]:
            STATE["stage"] = f"Reading {a['name']}"
            try:
                info = _ydl(a["url"], flat=True, n=30)
                urls = [e.get("url") or e.get("webpage_url") for e in info.get("entries") or []]
                add_posts([u for u in urls if u], a.get("campaign"), a["id"])
                with _lock:
                    dd = _load()
                    for x in dd["accounts"]:
                        if x["id"] == a["id"]:
                            x.update(synced=time.time(), name=info.get("uploader") or info.get("channel")
                                     or x["name"], error=None)
                    _save(dd)
            except Exception as e:
                _set_account(a["id"], error=str(e)[:200])
            time.sleep(1.5)
        d = _load()
        now = time.time()
        todo = [p for p in d["posts"] if _due(p, now, force)]
        for i, p in enumerate(todo):
            STATE.update(stage=f"Checking post {i + 1}/{len(todo)}", progress=i / max(len(todo), 1))
            try:
                info = _ydl(p["url"])
                snap = [time.time(), info.get("view_count"), info.get("like_count"), info.get("comment_count"),
                        info.get("repost_count")]
                posted = info.get("timestamp") or (time.mktime(time.strptime(info["upload_date"], "%Y%m%d"))
                                                   if info.get("upload_date") else None)
                _set_post(p["id"], snap=snap, title=info.get("title") or p.get("title") or "",
                          duration=info.get("duration"), posted=posted,
                          uploader=info.get("uploader") or info.get("channel"), error=None, error_kind=None)
            except Exception as e:
                msg = str(e)
                kind = "unsupported" if ("Unsupported URL" in msg or "login" in msg.lower()
                                         or "cookies" in msg.lower()) else "error"
                _set_post(p["id"], error=("Can't read this platform without a login — enter the numbers by hand."
                                          if kind == "unsupported" else msg[:200]), error_kind=kind)
            time.sleep(1.2)            # be gentle with the sites
        STATE.update(status="idle", stage=f"Updated {len(todo)} posts", progress=1.0, last_refresh=time.time())
    except Exception as e:
        STATE.update(status="error", error=str(e))
        (AN_DIR / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
    return STATE


def _set_account(aid: str, **kw) -> None:
    with _lock:
        d = _load()
        for a in d["accounts"]:
            if a["id"] == aid:
                a.update(kw)
        _save(d)


def _set_post(pid: str, snap: list | None = None, **kw) -> None:
    with _lock:
        d = _load()
        for p in d["posts"]:
            if p["id"] == pid:
                if snap and snap[1] is not None:
                    p["snaps"].append(snap)
                    p["snaps"] = _thin(p["snaps"])
                p.update({k: v for k, v in kw.items() if v is not None or k in ("error", "error_kind")})
        _save(d)


def _thin(snaps: list) -> list:
    """Keep every snapshot from the last 3 days, then one per day."""
    cutoff = time.time() - 3 * 86400
    out, seen = [], set()
    for s in snaps:
        day = int(s[0] // 86400)
        if s[0] >= cutoff or day not in seen:
            out.append(s)
            seen.add(day)
    return out


def scheduler() -> None:
    """Background loop: refresh every few hours while the dashboard is running."""
    time.sleep(60)
    while True:
        try:
            if _load()["posts"] or _load()["accounts"]:
                refresh(force=False)
        except Exception:
            pass
        time.sleep(REFRESH_EVERY)


# ---- views for the dashboard -----------------------------------------------------------------

def _stats(p: dict, camps: dict, now: float) -> dict:
    s = p.get("snaps") or []
    last = s[-1] if s else None
    views = last[1] if last else None
    likes, comments, shares = (last[2], last[3], last[4]) if last else (None, None, None)
    posted = p.get("posted") or p.get("added")
    age_h = max((now - posted) / 3600, 0.1)
    # growth over ~the last day
    gain_24h = None
    if len(s) >= 2:
        ref = next((x for x in s if x[0] >= last[0] - 26 * 3600), s[0])
        if ref is not last and ref[1] is not None and views is not None:
            gain_24h = max(views - ref[1], 0) * (24 * 3600 / max(last[0] - ref[0], 3600))
    eng = round(((likes or 0) + (comments or 0) + (shares or 0)) / views * 100, 2) if views else None
    camp = camps.get(p.get("campaign")) if p.get("campaign") else None
    return {**{k: p.get(k) for k in ("id", "url", "platform", "title", "account", "campaign", "duration",
                                     "uploader", "error", "manual")},
            "posted": posted, "views": views, "likes": likes, "comments": comments, "shares": shares,
            "engagement": eng, "views_per_day": round(views / (age_h / 24)) if views else None,
            "gain_24h": round(gain_24h) if gain_24h is not None else None,
            "earnings": earnings(views, camp), "campaign_name": camp["name"] if camp else None,
            "cpm": camp.get("cpm") if camp else None,
            "spark": [[round(x[0]), x[1]] for x in s if x[1] is not None][-30:]}


def overview() -> dict:
    d = _load()
    camps = campaigns()
    now = time.time()
    posts = [_stats(p, camps, now) for p in d["posts"]]
    posts.sort(key=lambda x: x["posted"] or 0, reverse=True)
    withv = [p for p in posts if p["views"] is not None]
    week = [p for p in withv if p["posted"] and now - p["posted"] < 7 * 86400]
    totals = {"posts": len(posts), "tracked": len(withv),
              "views": sum(p["views"] for p in withv),
              "likes": sum(p["likes"] or 0 for p in withv),
              "earnings": round(sum(p["earnings"] or 0 for p in withv), 2),
              "views_7d_posts": sum(p["views"] for p in week),
              "gain_24h": sum(p["gain_24h"] or 0 for p in withv),
              "median_views": int(statistics.median([p["views"] for p in withv])) if withv else None}
    by_camp = {}
    for p in withv:
        if p["campaign"]:
            c = by_camp.setdefault(p["campaign"], {"name": p["campaign_name"] or p["campaign"], "posts": 0,
                                                   "views": 0, "earnings": 0.0, "cpm": p["cpm"]})
            c["posts"] += 1
            c["views"] += p["views"]
            c["earnings"] = round(c["earnings"] + (p["earnings"] or 0), 2)
    return {"accounts": d["accounts"], "posts": posts, "totals": totals, "by_campaign": list(by_camp.values()),
            "insights": insights(withv), "report": d.get("report"), "state": STATE,
            "campaigns": [{"id": c["id"], "name": c["name"], "cpm": c.get("cpm")} for c in
                          sorted(camps.values(), key=lambda c: -(c.get("score") or 0))][:80]}


def _bucket_median(posts: list[dict], key, order: list[str] | None = None) -> list[dict]:
    groups: dict[str, list[int]] = {}
    for p in posts:
        k = key(p)
        if k is not None:
            groups.setdefault(k, []).append(p["views"])
    rows = [{"group": k, "posts": len(v), "median_views": int(statistics.median(v))} for k, v in groups.items()]
    if order:
        rows.sort(key=lambda r: order.index(r["group"]) if r["group"] in order else 99)
    else:
        rows.sort(key=lambda r: -r["median_views"])
    return rows


def _len_bucket(p: dict) -> str | None:
    d = p.get("duration")
    if not d:
        return None
    return "< 20 s" if d < 20 else "20–35 s" if d < 35 else "35–60 s" if d < 60 else "60 s +"


def _hook_kind(p: dict) -> str | None:
    t = (p.get("title") or "").strip()
    if not t:
        return None
    if "?" in t:
        return "question"
    if re.search(r"\d", t):
        return "number"
    if re.search(r"\b(he|she|they|this guy|this girl|when)\b", t.lower()):
        return "story (he/she/when…)"
    if t.upper() == t and len(t) > 6:
        return "all caps"
    return "statement"


def insights(posts: list[dict]) -> dict:
    """Plain statistics: which lengths, platforms, hours and hook styles get more views (medians)."""
    if len(posts) < 3:
        return {"enough": False}
    def hour_block(p):
        if not p.get("posted"):
            return None
        h = datetime.fromtimestamp(p["posted"]).hour // 3 * 3
        return f"{h:02d}–{h + 3:02d} h"
    ranked = sorted(posts, key=lambda p: -p["views"])
    q = max(1, len(ranked) // 4)
    return {"enough": True,
            "by_platform": _bucket_median(posts, lambda p: p["platform"]),
            "by_length": _bucket_median(posts, _len_bucket, ["< 20 s", "20–35 s", "35–60 s", "60 s +"]),
            "by_hour": _bucket_median(posts, hour_block),
            "by_hook": _bucket_median(posts, _hook_kind),
            "top": [{k: p[k] for k in ("id", "title", "url", "views", "platform", "engagement")} for p in ranked[:q]],
            "bottom": [{k: p[k] for k in ("id", "title", "url", "views", "platform")} for p in ranked[-q:]]}


# ---- Claude report ---------------------------------------------------------------------------

REPORT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["headline", "working", "not_working", "replicate", "next_clips", "schedule", "actions"],
    "properties": {
        "headline": {"type": "string", "description": "One-sentence summary of how the account is doing"},
        "working": {"type": "array", "items": {"type": "string"}},
        "not_working": {"type": "array", "items": {"type": "string"}},
        "replicate": {"type": "array", "items": {"type": "string"},
                      "description": "Concrete concepts / formats from the top posts to repeat"},
        "next_clips": {"type": "array", "items": {"type": "string"},
                       "description": "5 specific clip ideas or hook titles to make next"},
        "schedule": {"type": "string", "description": "When and how often to post, based on the data"},
        "actions": {"type": "array", "items": {"type": "string"},
                    "description": "3-5 prioritized next steps, most valuable first"},
    },
}

REPORT_SYSTEM = (
    "You are a sharp short-form social media manager for a clipper: someone who cuts clips of streamers and "
    "podcasts into 9:16 videos and gets paid per 1,000 views through Whop / Content Rewards campaigns. "
    "Read their post data and say plainly what is working, what isn't, what to replicate and what to do next. "
    "Base every claim on the numbers given; when the sample is small, say so instead of overclaiming. "
    "Be specific (quote hook titles, lengths, platforms, hours). Keep each bullet under 30 words."
)


def make_report() -> dict:
    from .moments import has_ai
    if not has_ai():
        raise RuntimeError("Connect Claude (Settings → AI) for the AI report. The statistics above work without it.")
    ov = overview()
    posts = [p for p in ov["posts"] if p["views"] is not None]
    if len(posts) < 3:
        raise RuntimeError("Track at least 3 posts with views first.")
    rows = "\n".join(
        f"- [{p['platform']}] \"{(p['title'] or '')[:90]}\" | {p['duration'] or '?'} s | posted "
        f"{datetime.fromtimestamp(p['posted']).strftime('%a %H:%M') if p['posted'] else '?'} | views {p['views']} | "
        f"views/day {p['views_per_day']} | engagement {p['engagement']}% | campaign {p['campaign_name'] or '-'} "
        f"(CPM {p['cpm'] or '-'}) | est. ${p['earnings'] or 0}"
        for p in sorted(posts, key=lambda p: -p["views"])[:120])
    ins = ov["insights"]
    user = (f"Totals: {json.dumps(ov['totals'])}\nBy campaign: {json.dumps(ov['by_campaign'])}\n"
            f"Median views by length: {json.dumps(ins.get('by_length'))}\nBy platform: {json.dumps(ins.get('by_platform'))}\n"
            f"By posting time (local): {json.dumps(ins.get('by_hour'))}\nBy hook style: {json.dumps(ins.get('by_hook'))}\n\n"
            f"Posts (best first):\n{rows}")
    from . import llm
    rep = llm.ask(REPORT_SYSTEM, user, REPORT_SCHEMA, effort="medium", model=load_settings().get("claude_model"))
    rep["made"] = time.time()
    rep["posts"] = len(posts)
    with _lock:
        d = _load()
        d["report"] = rep
        _save(d)
    return rep


def top_urls(n: int = 8) -> list[str]:
    """Best posts that the Style Lab can download (YouTube / TikTok)."""
    posts = [p for p in overview()["posts"] if p["views"] and p["platform"] in ("youtube", "tiktok")]
    return [p["url"] for p in sorted(posts, key=lambda p: -p["views"])[:n]]
