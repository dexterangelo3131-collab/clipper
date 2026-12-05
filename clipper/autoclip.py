"""Auto-Clipper + Today dashboard.

Auto-Clipper: watch creators' channels (the ones whose campaigns you joined). Every few hours Clipper checks for new
uploads and runs the whole pipeline on them (download -> transcribe -> moments -> render, with the watch's style and
campaign), so finished clips wait in your Today inbox. Clips are only made, never posted.

Today: daily posting goal, streak, estimated earnings and the inbox of new auto-made clips.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import date, datetime, timedelta

import yt_dlp

from . import analytics, jobs, style_lab
from .config import WORKSPACE, load_settings

DIR = WORKSPACE / "auto"
DIR.mkdir(parents=True, exist_ok=True)
WATCH = DIR / "watch.json"
_lock = threading.Lock()
STATE = {"checking": False, "last": None, "log": []}
MIN_SECONDS = 180          # skip shorts/teasers: nothing to clip
MAX_NEW_PER_CHECK = 2      # this laptop renders one video at a time


def _log(msg: str) -> None:
    STATE["log"] = (STATE["log"] + [f"{time.strftime('%H:%M')} {msg}"])[-40:]


def watches() -> list[dict]:
    return json.loads(WATCH.read_text(encoding="utf-8")) if WATCH.exists() else []


def _save(ws: list[dict]) -> None:
    WATCH.write_text(json.dumps(ws, indent=2, ensure_ascii=False), encoding="utf-8")


def _feed_url(url: str) -> str:
    u = url.strip()
    if u.startswith("@"):
        u = "https://www.youtube.com/" + u
    if not u.startswith("http"):
        u = "https://" + u
    if "youtube.com/" in u and "/watch" not in u and "/playlist" not in u:
        u = u.rstrip("/")
        for tab in ("/videos", "/streams", "/shorts", "/featured"):
            if u.endswith(tab):
                u = u[: -len(tab)]
        u += "/videos"
    if "twitch.tv/" in u and "/videos" not in u:
        u = u.rstrip("/") + "/videos?filter=archives"
    return u


def _latest(url: str, n: int = 6) -> tuple[str, list[dict]]:
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "extract_flat": True, "playlistend": n,
                           "skip_download": True, "socket_timeout": 20}) as y:
        d = y.extract_info(_feed_url(url), download=False)
    name = d.get("uploader") or d.get("channel") or d.get("title") or url
    vids = []
    for e in d.get("entries") or []:
        vid = e.get("id")
        link = e.get("url") or e.get("webpage_url") or ""
        if vid and not link.startswith("http"):
            link = f"https://www.youtube.com/watch?v={vid}"
        if vid and e.get("live_status") not in ("is_live", "is_upcoming"):
            vids.append({"id": vid, "url": link, "title": e.get("title"), "duration": e.get("duration")})
    return name, vids


def add(url: str, style_id: str = "", campaign_id: str = "", hunt: str = "", render: bool = True) -> dict:
    """Start watching. Existing uploads count as seen, except the newest one, which is clipped on the first check."""
    name, vids = _latest(url)
    if not vids:
        raise ValueError("Couldn't find any videos there. Paste the channel link (youtube.com/@name or twitch.tv/name).")
    w = {"id": uuid.uuid4().hex[:8], "url": url.strip(), "name": name, "style_id": style_id, "campaign_id": campaign_id,
         "hunt": hunt.strip()[:300], "render": bool(render), "added": time.time(), "last_check": None,
         "seen": [v["id"] for v in vids[1:]], "made": []}
    with _lock:
        ws = watches()
        ws.append(w)
        _save(ws)
    return w


def remove(wid: str) -> list[dict]:
    with _lock:
        ws = [w for w in watches() if w["id"] != wid]
        _save(ws)
    return ws


def _start_job(w: dict, v: dict, campaign_cb) -> str:
    settings = load_settings()
    if w.get("style_id"):
        try:
            sd = style_lab.get(w["style_id"]).load()
            if sd.get("settings"):
                settings.update(sd["settings"])
                settings["style_name"], settings["style_id"] = sd["name"], w["style_id"]
        except KeyError:
            pass
    if w.get("hunt"):
        settings["hunt"] = w["hunt"]
    job = jobs.create(url=v["url"], settings=settings)
    job.save(auto={"watch": w["id"], "name": w["name"]}, title=v.get("title") or v["url"])
    if w.get("campaign_id") and campaign_cb:
        try:
            campaign_cb(job.id, w["campaign_id"])
        except Exception:  # noqa: BLE001
            pass
    jobs.start_thread(jobs.analyze, job, None, bool(w.get("render", True)))
    return job.id


def check(wid: str | None = None, campaign_cb=None) -> int:
    """Look for new uploads on all (or one) watched channels and start jobs for them. Returns jobs started."""
    if STATE["checking"]:
        return 0
    STATE["checking"] = True
    started = 0
    try:
        for w in [w for w in watches() if wid in (None, w["id"])]:
            try:
                name, vids = _latest(w["url"])
            except Exception as e:  # noqa: BLE001
                _log(f"{w['name']}: couldn't check ({str(e)[:80]})")
                continue
            new = [v for v in vids if v["id"] not in w["seen"]]
            todo = [v for v in new if (v.get("duration") or MIN_SECONDS) >= MIN_SECONDS][:MAX_NEW_PER_CHECK]
            made = []
            for v in todo:
                made.append({"video": v["id"], "job": _start_job(w, v, campaign_cb), "title": v.get("title"), "at": time.time()})
                _log(f"{name}: new video “{v.get('title')}” → clipping")
            with _lock:
                ws = watches()
                for x in ws:
                    if x["id"] == w["id"]:
                        x["seen"] = list(dict.fromkeys(x["seen"] + [v["id"] for v in new]))[-300:]
                        x["made"] = (x.get("made", []) + made)[-50:]
                        x["last_check"] = time.time()
                        x["name"] = name
                _save(ws)
            if not new:
                _log(f"{name}: nothing new")
            started += len(made)
        STATE["last"] = time.time()
    finally:
        STATE["checking"] = False
    return started


def scheduler(campaign_cb=None) -> None:
    time.sleep(90)
    while True:
        try:
            hours = float(load_settings().get("auto_every_hours", 3) or 3)
            if watches() and (STATE["last"] is None or time.time() - STATE["last"] > hours * 3600):
                check(campaign_cb=campaign_cb)
        except Exception as e:  # noqa: BLE001
            _log(f"check failed: {e}")
        time.sleep(300)


# ------------------------------------------------------------------ Today ----

def _day(ts: float | None) -> date | None:
    return datetime.fromtimestamp(ts).date() if ts else None


def today() -> dict:
    s = load_settings()
    goal = int(s.get("daily_goal") or 5)
    marked: list[float] = []
    inbox = []
    for j in jobs.list_jobs():
        try:
            d = jobs.get(j["id"]).load()
        except KeyError:
            continue
        for m in d.get("moments", []):
            if m.get("posted_at"):
                marked.append(m["posted_at"])
        clips_ready = [m for m in d.get("moments", []) if m.get("file") and not m.get("posted_at")]
        if d.get("auto") and d.get("created", 0) > time.time() - 7 * 86400:
            inbox.append({"job": d["id"], "title": d.get("title"), "channel": d["auto"].get("name"),
                          "status": d.get("status"), "stage": d.get("stage"), "ready": len(clips_ready),
                          "created": d.get("created")})
    ov = analytics.overview()
    an_days = [_day(p.get("posted")) for p in ov["posts"]]
    days = [_day(t) for t in marked] + [x for x in an_days if x]
    today_n = sum(1 for x in days if x == date.today())
    streak, d0 = 0, date.today()
    if today_n == 0:
        d0 -= timedelta(days=1)  # today isn't over yet: the streak counts up to yesterday
    have = set(days)
    while d0 in have:
        streak += 1
        d0 -= timedelta(days=1)
    week = [date.today() - timedelta(days=i) for i in range(6, -1, -1)]
    tot = ov["totals"]
    return {"goal": goal, "posted_today": today_n, "streak": streak,
            "week": [{"day": d.strftime("%a"), "posts": sum(1 for x in days if x == d)} for d in week],
            "earnings": tot.get("earnings", 0), "views": tot.get("views", 0), "tracked": tot.get("tracked", 0),
            "inbox": sorted(inbox, key=lambda x: -(x["created"] or 0)), "watches": watches(),
            "auto": {"checking": STATE["checking"], "last": STATE["last"], "log": STATE["log"][-12:],
                     "every_hours": float(s.get("auto_every_hours", 3) or 3)}}
