"""ClipperApp local dashboard. Run: start.bat  (or  .venv\\Scripts\\python app.py)"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
import uuid
import webbrowser
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from clipper import analytics, autoclip, broll, capcut, inspire, jobs, live, music, scout, sfx, stock, style_lab
from clipper.config import EXPORT_DIR, ROOT, WORKSPACE, load_settings, save_settings
from clipper.moments import has_ai

app = FastAPI(title="ClipperApp")


@app.middleware("http")
async def no_stale_ui(request, call_next):
    """Make the browser re-check the UI files on every load so updates show up without a hard refresh."""
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp

app.mount("/ws", StaticFiles(directory=WORKSPACE), name="workspace")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/status")
def status():
    from clipper import llm
    return {"ai": has_ai(), "ai_backend": llm.backend(), "export_dir": str(EXPORT_DIR), "settings": load_settings()}


@app.post("/api/settings")
def set_settings(body: dict):
    return save_settings(body)


@app.get("/api/jobs")
def list_jobs():
    return jobs.list_jobs()


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    try:
        return jobs.get(job_id).load()
    except KeyError:
        raise HTTPException(404, "job not found")


@app.post("/api/jobs")
async def new_job(url: str = Form(""), style_id: str = Form(""), campaign_id: str = Form(""),
                  hunt: str = Form(""), file: UploadFile | None = File(None)):
    settings = load_settings()
    if hunt.strip():
        settings["hunt"] = hunt.strip()[:300]
    if style_id:
        try:
            sd = style_lab.get(style_id).load()
        except KeyError:
            raise HTTPException(404, "style not found")
        if sd.get("settings"):
            settings.update(sd["settings"])
            settings["style_name"] = sd["name"]
            settings["style_id"] = style_id
    if file is not None and file.filename:
        job = jobs.create(upload_name=Path(file.filename).stem, settings=settings)
        dest = job.dir / ("source" + (Path(file.filename).suffix.lower() or ".mp4"))
        with dest.open("wb") as f:
            shutil.copyfileobj(file.file, f, length=4 << 20)
        jobs.start_thread(jobs.analyze, job, dest)
    elif url.strip():
        job = jobs.create(url=url.strip(), settings=settings)
        jobs.start_thread(jobs.analyze, job, None)
    else:
        raise HTTPException(400, "Give a link or a video file.")
    if campaign_id:
        job_campaign(job.id, {"campaign_id": campaign_id})
    return {"id": job.id}


class RenderReq(BaseModel):
    ids: list[int] | None = None


@app.post("/api/jobs/{job_id}/render")
def render(job_id: str, req: RenderReq):
    job = jobs.get(job_id)
    if job.load().get("status") in ("running", "rendering"):
        raise HTTPException(409, "This job is busy.")
    job.save(status="rendering", stage="queued for render", progress=0)
    jobs.start_thread(jobs.render_moments, job, req.ids)
    return {"ok": True}


class MomentReq(BaseModel):
    id: int | None = None
    start: float | None = None
    end: float | None = None
    title: str | None = None


@app.post("/api/jobs/{job_id}/moments")
def upsert(job_id: str, m: MomentReq):
    data = {k: v for k, v in m.model_dump().items() if v is not None}
    if not data.get("id") and ("start" not in data or "end" not in data):
        raise HTTPException(400, "start and end are required")
    if "start" in data and "end" in data and data["end"] - data["start"] < 2:
        raise HTTPException(400, "Clip must be at least 2 seconds long.")
    return jobs.upsert_moment(jobs.get(job_id), data)


@app.delete("/api/jobs/{job_id}/moments/{mid}")
def delete(job_id: str, mid: int):
    jobs.delete_moment(jobs.get(job_id), mid)
    return {"ok": True}


@app.post("/api/jobs/{job_id}/capcut")
def job_capcut(job_id: str, req: RenderReq):
    if not capcut.available():
        raise HTTPException(400, "CapCut desktop isn't installed (no drafts folder found).")
    job = jobs.get(job_id)
    if job.load().get("status") in ("running", "rendering"):
        raise HTTPException(409, "This job is busy.")
    job.save(status="rendering", stage="queued for CapCut", progress=0)
    jobs.start_thread(jobs.capcut_moments, job, req.ids)
    return {"ok": True}


# ---------------- CapCut + SFX ----------------

@app.get("/api/capcut")
def capcut_status():
    return {"available": capcut.available(), "running": capcut.capcut_running(),
            "pending": capcut.pending_count()}


@app.post("/api/capcut/register")
def capcut_register():
    if capcut.capcut_running():
        raise HTTPException(409, "Close CapCut first (Clipper only edits its project list while it's closed).")
    capcut.register_pending()
    return capcut_status()


# ---------------- Sounds: SFX + music libraries ----------------

def _bad(e: Exception):
    raise HTTPException(400, str(e))


@app.get("/api/sfx")
def sfx_list():
    return {"sounds": sfx.library(), "categories": sfx.CATEGORIES, "help": sfx.CATEGORY_HELP,
            "packs": {k: {"label": v["label"], "count": len(v["items"])} for k, v in sfx.PACKS.items()},
            "freesound": sfx.has_freesound()}


@app.get("/api/sfx/file/{path:path}")
def sfx_file(path: str):
    p = (sfx.SFX_DIR / path).resolve()
    if sfx.SFX_DIR.resolve() not in p.parents or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p)


@app.post("/api/sfx/toggle")
def sfx_toggle(body: dict):
    sfx.set_enabled(body["path"], bool(body.get("enabled", True)))
    return {"ok": True}


@app.post("/api/sfx/delete")
def sfx_delete(body: dict):
    try:
        sfx.delete(body["path"])
    except (ValueError, KeyError) as e:
        _bad(e)
    return {"ok": True}


@app.post("/api/sfx/move")
def sfx_move(body: dict):
    try:
        return {"path": sfx.move(body["path"], body["category"])}
    except (ValueError, KeyError) as e:
        _bad(e)


@app.get("/api/sfx/search")
def sfx_search(q: str, source: str = "myinstants"):
    try:
        return sfx.search(q, source)
    except Exception as e:  # network errors, missing key
        _bad(e)


@app.post("/api/sfx/download")
def sfx_download(body: dict):
    try:
        return {"path": sfx.download(body["item"], body.get("category", "other"))}
    except Exception as e:
        _bad(e)


@app.post("/api/sfx/pack")
def sfx_pack(body: dict):
    if body.get("name") not in sfx.PACKS:
        raise HTTPException(404, "unknown pack")
    return sfx.install_pack(body["name"])


@app.post("/api/sfx/upload")
async def sfx_upload(category: str = Form("other"), files: list[UploadFile] = File(...)):
    added = []
    for f in files:
        try:
            added.append(sfx.add_upload(f.filename, await f.read(), category))
        except ValueError as e:
            _bad(e)
    return {"added": added}


@app.get("/api/music")
def music_list():
    return {"tracks": music.library(), "moods": music.MOODS, "help": music.MOOD_HELP, "sites": music.FREE_SITES,
            "freesound": sfx.has_freesound()}


@app.get("/api/music/file/{path:path}")
def music_file(path: str):
    p = (music.MUSIC_DIR / path).resolve()
    if music.MUSIC_DIR.resolve() not in p.parents or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p)


@app.post("/api/music/toggle")
def music_toggle(body: dict):
    music.set_enabled(body["path"], bool(body.get("enabled", True)))
    return {"ok": True}


@app.post("/api/music/delete")
def music_delete(body: dict):
    try:
        music.delete(body["path"])
    except (ValueError, KeyError) as e:
        _bad(e)
    return {"ok": True}


@app.get("/api/music/search")
def music_search(q: str):
    try:
        return music.search(q)
    except Exception as e:
        _bad(e)


@app.post("/api/music/download")
def music_download(body: dict):
    try:
        return {"path": music.download(body["item"], body.get("mood", "chill"))}
    except Exception as e:
        _bad(e)


@app.get("/api/music/trending")
def music_trending(mood: str = "motivational", q: str = ""):
    """Pixabay Music ranked by downloads per day (free for videos, no credit needed)."""
    try:
        return {"items": stock.music_search(q, pages=2) if q.strip() else stock.trending_music(mood),
                "presets": list(stock.MUSIC_PRESETS)}
    except Exception as e:
        _bad(e)


# ---------------- B-roll library ----------------

@app.get("/api/broll")
def broll_list():
    return {"clips": broll.library(), "presets": stock.BROLL_PRESETS}


@app.get("/api/broll/file/{path:path}")
def broll_file(path: str):
    p = (broll.BROLL_DIR / path).resolve()
    if broll.BROLL_DIR.resolve() not in p.parents or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p)


@app.get("/api/broll/search")
def broll_search(q: str, pages: int = 1):
    try:
        return stock.video_search(q, pages=max(1, min(pages, 3)))
    except Exception as e:
        _bad(e)


@app.post("/api/broll/download")
def broll_download(body: dict):
    try:
        return {"path": broll.download(body["item"], body.get("topic") or "misc", body.get("quality", "medium"))}
    except Exception as e:
        _bad(e)


@app.post("/api/broll/upload")
async def broll_upload(topic: str = Form("misc"), files: list[UploadFile] = File(...)):
    added = []
    for f in files:
        try:
            added.append(broll.add_upload(f.filename, await f.read(), topic))
        except ValueError as e:
            _bad(e)
    return {"added": added}


@app.post("/api/broll/toggle")
def broll_toggle(body: dict):
    broll.set_enabled(body["path"], bool(body.get("enabled", True)))
    return {"ok": True}


@app.post("/api/broll/tags")
def broll_tags(body: dict):
    try:
        broll.set_tags(body["path"], body.get("tags") or [])
    except (ValueError, KeyError) as e:
        _bad(e)
    return {"ok": True}


@app.post("/api/broll/delete")
def broll_delete(body: dict):
    try:
        broll.delete(body["path"])
    except (ValueError, KeyError) as e:
        _bad(e)
    return {"ok": True}


@app.post("/api/music/upload")
async def music_upload(mood: str = Form("chill"), files: list[UploadFile] = File(...)):
    added = []
    for f in files:
        try:
            added.append(music.add_upload(f.filename, await f.read(), mood))
        except ValueError as e:
            _bad(e)
    return {"added": added}


# ---------------- Inspiration ----------------

@app.get("/api/inspire/search")
def inspire_search(kind: str = "hashtag", q: str = ""):
    try:
        return inspire.search(kind, q)
    except Exception as e:
        _bad(e)


@app.get("/api/inspire/board")
def inspire_board():
    return {"board": inspire.board(), "niches": inspire.NICHES}


@app.post("/api/inspire/board")
def inspire_save(body: dict):
    return inspire.save(body.get("items") or [])


@app.post("/api/inspire/unsave")
def inspire_unsave(body: dict):
    return inspire.unsave(body.get("id", ""))


# ---------------- API keys (.env) ----------------

KEY_NAMES = {"anthropic": "ANTHROPIC_API_KEY", "freesound": "FREESOUND_API_KEY"}


@app.get("/api/ai")
def ai_status(refresh: bool = False):
    from clipper import llm
    cs = llm.cli_status(refresh)
    return {"backend": llm.backend(), "key": llm.has_key(), "cli": bool(cs["path"]), "cli_logged_in": cs["logged_in"]}


@app.post("/api/ai/login")
def ai_login():
    from clipper import llm
    try:
        llm.login()
    except RuntimeError as e:
        _bad(e)
    return {"ok": True}


@app.get("/api/keys")
def keys_status():
    return {k: bool(os.environ.get(v)) for k, v in KEY_NAMES.items()}


@app.post("/api/keys")
def keys_save(body: dict):
    """Write keys into ClipperApp/.env (never sent anywhere else, never returned)."""
    env = ROOT / ".env"
    lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    for k, var in KEY_NAMES.items():
        if k not in body:
            continue
        val = str(body[k] or "").strip()
        if any(c in val for c in "\r\n\"'"):
            raise HTTPException(400, "That key has characters keys never have.")
        lines = [ln for ln in lines if not ln.strip().startswith(var + "=")]
        if val:
            lines.append(f"{var}={val}")
            os.environ[var] = val
        else:
            os.environ.pop(var, None)
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return keys_status()


@app.post("/api/jobs/{job_id}/settings")
def job_settings(job_id: str, body: dict):
    job = jobs.get(job_id)
    s = job.load()["settings"]
    s.update(body)
    job.save(settings=s)
    return s


# ---------------- Style Lab ----------------

@app.get("/api/styles")
def styles():
    return style_lab.list_styles()


@app.get("/api/styles/{sid}")
def style(sid: str):
    try:
        return style_lab.get(sid).load()
    except KeyError:
        raise HTTPException(404, "style not found")


@app.post("/api/styles")
async def new_style(name: str = Form(""), urls: str = Form(""), files: list[UploadFile] = File(default=[])):
    url_list = [u.strip() for u in urls.splitlines() if u.strip().startswith("http")]
    files = [f for f in files if f and f.filename]
    if not url_list and not files:
        raise HTTPException(400, "Paste at least one link or add video files.")
    if len(url_list) + len(files) > style_lab.MAX_VIDEOS:
        raise HTTPException(400, f"Use at most {style_lab.MAX_VIDEOS} reference videos.")
    st = style_lab.create(name.strip(), url_list)
    for f in files:
        tmp = st.dir / f"upload_{uuid.uuid4().hex}"
        with tmp.open("wb") as out:
            shutil.copyfileobj(f.file, out, length=4 << 20)
        style_lab.add_file(st, f.filename, tmp)
    jobs.start_thread(style_lab.analyze, st, load_settings())
    return {"id": st.id}


@app.post("/api/styles/{sid}/retry")
def retry_style(sid: str):
    st = style_lab.get(sid)
    st.save(status="running", stage="queued", error=None)
    jobs.start_thread(style_lab.analyze, st, load_settings())
    return {"ok": True}


RECIPE_KEYS = {"caption_style", "title_style", "title_seconds", "zoom", "jumpcut", "flash", "progress_bar", "sfx",
               "sfx_density", "music", "music_mood", "music_volume", "caption_color", "caption_position",
               "words_per_caption", "caption_uppercase", "show_title", "min_seconds", "max_seconds", "layout",
               "transition", "transition_rate", "transition_sfx", "grade_strength"}


@app.post("/api/styles/{sid}/settings")
def style_settings(sid: str, body: dict):
    """Edit the recipe a format applies (e.g. fix a wrong guess before clipping with it)."""
    st = style_lab.get(sid)
    s = st.load().get("settings") or {}
    s.update({k: v for k, v in body.items() if k in RECIPE_KEYS})
    st.save(settings=s)
    return s


@app.post("/api/styles/{sid}/remeasure")
def style_remeasure(sid: str):
    """Measure the reference videos again (keeps the downloads) - picks up the newer edit analysis."""
    st = style_lab.get(sid)
    vids = st.load()["videos"]
    for v in vids:
        v["status"] = "queued"
    st.save(videos=vids, status="running", stage="queued", error=None)
    jobs.start_thread(style_lab.analyze, st, load_settings())
    return {"ok": True}


@app.post("/api/styles/{sid}/guide/{n}")
def style_guide(sid: str, n: int):
    """Write (or rewrite) the step-by-step edit guide for one reference video."""
    st = style_lab.get(sid)
    vids = st.load()["videos"]
    v = next((x for x in vids if x["n"] == n), None)
    if not v or v.get("status") != "done":
        raise HTTPException(404, "video not measured yet")

    def work():
        vdir = st.dir / f"v{n:02d}"
        v["guide"] = style_lab.make_guide(vdir, v, st.log)
        data = st.load()
        for x in data["videos"]:
            if x["n"] == n:
                x["guide"] = v["guide"]
                x.pop("guide_busy", None)
        st.save(videos=data["videos"])
    v["guide_busy"] = True
    st.save(videos=vids)
    jobs.start_thread(work)
    return {"ok": True}


@app.post("/api/styles/{sid}/default")
def style_default(sid: str):
    sd = style_lab.get(sid).load()
    if not sd.get("settings"):
        raise HTTPException(400, "This style has no profile yet.")
    return save_settings(sd["settings"])


@app.delete("/api/styles/{sid}")
def delete_style(sid: str):
    style_lab.delete(sid)
    return {"ok": True}


# ---------------- Whop Scout ----------------

def _campaign(cid: str) -> dict | None:
    return next((c for c in scout.load_latest().get("campaigns", []) if c["id"] == cid), None)


@app.get("/api/scout")
def scout_state():
    latest = scout.load_latest()
    return {"state": scout.STATE, "scanned_at": latest.get("scanned_at"), "logged_in": latest.get("logged_in"),
            "count": latest.get("count", 0), "detailed": latest.get("detailed", 0),
            "campaigns": latest.get("campaigns", []), "watchlist": scout.watchlist()}


class ScanReq(BaseModel):
    kinds: list[str] = ["clipping", "featured"]


@app.post("/api/scout/scan")
def scout_scan(req: ScanReq):
    kinds = tuple(k for k in req.kinds if k in scout.DISCOVER) or ("clipping",)
    if scout.STATE["status"] in ("scanning", "login"):
        raise HTTPException(409, "The Scout browser is busy.")
    scout.STATE.update(status="scanning", stage="starting", error=None)

    def run():
        try:
            scout.scan(kinds)
        except Exception:
            pass   # state + log already hold the error
    jobs.start_thread(run)
    return {"ok": True}


@app.post("/api/scout/browser")
def scout_browser(body: dict):
    """Open the visible Edge window: login page, or a campaign page to join / submit yourself."""
    cid = body.get("campaign_id")
    url = f"{scout.SITE}/c/campaigns/{cid}" if cid else None
    if scout.STATE["status"] in ("scanning", "login"):
        raise HTTPException(409, "The Scout browser is busy.")

    def run():
        try:
            scout.login_window(url)
        except Exception as e:
            scout.STATE.update(status="idle", stage="", error=str(e)[:300])
    jobs.start_thread(run)
    return {"ok": True}


@app.get("/api/scout/details/{cid}")
def scout_details(cid: str, refresh: bool = False):
    d = None if refresh else scout.cached_details(cid)
    if d is None:
        try:
            d = scout.campaign_details(cid)
        except (RuntimeError, ValueError) as e:
            raise HTTPException(409, str(e))
    return d


@app.post("/api/scout/watch/{cid}")
def scout_watch(cid: str, body: dict):
    status = body.get("status")
    if status is None:
        return scout.set_watch(cid, None)
    c = _campaign(cid) or {}
    return scout.set_watch(cid, {"status": status, "name": c.get("name"), "org": c.get("org"),
                                 "notes": body.get("notes", "")})


@app.post("/api/jobs/{job_id}/campaign")
def job_campaign(job_id: str, body: dict):
    job = jobs.get(job_id)
    cid = body.get("campaign_id")
    c = _campaign(cid) if cid else None
    job.save(campaign=c and {k: c.get(k) for k in ("id", "name", "org", "url", "platforms", "cpm", "description")})
    return job.load().get("campaign")


@app.post("/api/jobs/{job_id}/kits")
def job_kits(job_id: str):
    import json as _json
    from clipper import submit

    job = jobs.get(job_id)
    data = job.load()
    tr = _json.loads((job.dir / "transcript.json").read_text(encoding="utf-8"))
    camp = data.get("campaign")
    details = scout.cached_details(camp["id"]) if camp else None
    profile = None
    sid = data.get("settings", {}).get("style_id")
    if sid:
        try:
            profile = style_lab.get(sid).load().get("profile")
        except KeyError:
            pass
    kits = submit.build_kits(data, tr, camp, details, profile)
    if not kits:
        raise HTTPException(400, "Render some clips first.")
    job.save(kits=kits)
    return kits


# ---- AI Helpers -------------------------------------------------------------------

def _helper(fn, *args):
    from clipper import helpers

    try:
        return fn(*args)
    except helpers.NoKey as e:
        raise HTTPException(402, str(e))
    except KeyError:
        raise HTTPException(404, "job not found")
    except (ValueError, RuntimeError) as e:
        _bad(e)


def _job_or_404(job_id: str):
    try:
        return jobs.get(job_id)
    except KeyError:
        raise HTTPException(404, "job not found")


@app.post("/api/helpers/hooks")
def h_hooks(body: dict):
    from clipper import helpers
    return _helper(helpers.hooks, _job_or_404(body.get("job", "")), int(body.get("clip", 0)), body.get("niche", ""))


@app.post("/api/helpers/post")
def h_post(body: dict):
    from clipper import helpers
    job = _job_or_404(body.get("job", ""))
    camp = job.load().get("campaign")
    det = scout.cached_details(camp["id"]) if camp else None
    rules = (det or {}).get("text", "") if det and not det.get("locked") else ""
    return _helper(helpers.post, job, int(body.get("clip", 0)), rules)


@app.post("/api/helpers/doctor")
def h_doctor(body: dict):
    from clipper import helpers
    return _helper(helpers.doctor, _job_or_404(body.get("job", "")), int(body.get("clip", 0)))


@app.post("/api/helpers/trends")
def h_trends(body: dict):
    from clipper import helpers
    items = body.get("items") or inspire.board()
    return _helper(helpers.trends, items, body.get("niche", ""))


@app.post("/api/helpers/campaigns")
def h_campaigns(body: dict):
    from clipper import helpers
    return _helper(helpers.campaigns, _job_or_404(body.get("job", "")), scout.load_latest().get("campaigns", []))


@app.post("/api/helpers/coach")
def h_coach(body: dict):
    from clipper import helpers
    return _helper(helpers.coach, body.get("history") or [])


@app.post("/api/helpers/hunt")
def h_hunt(body: dict):
    job = _job_or_404(body.get("job", ""))
    q = (body.get("hunt") or "").strip()
    if not q:
        raise HTTPException(400, "Say what kind of moments to look for.")
    if job.load().get("status") in ("running", "rendering"):
        raise HTTPException(409, "This job is busy.")
    if not (job.dir / "transcript.json").exists():
        raise HTTPException(400, "This job hasn't been transcribed yet.")
    job.save(status="running", stage="hunting moments", progress=0)
    jobs.start_thread(jobs.hunt_moments, job, q[:300], max(1, min(int(body.get("count", 5)), 10)))
    return {"ok": True}


@app.get("/api/jobs/{job_id}/clips/{mid}/words")
def clip_words(job_id: str, mid: int):
    try:
        return jobs.clip_words(_job_or_404(job_id), mid)
    except KeyError:
        raise HTTPException(404, "clip not found")


@app.post("/api/jobs/{job_id}/words")
def edit_words(job_id: str, body: dict):
    job = _job_or_404(job_id)
    if job.load().get("status") in ("running", "rendering"):
        raise HTTPException(409, "This job is busy.")
    return {"changed": jobs.edit_words(job, body.get("edits") or {})}


@app.post("/api/helpers/fixwords")
def h_fixwords(body: dict):
    from clipper import helpers
    job = _job_or_404(body.get("job", ""))
    words = jobs.clip_words(job, int(body.get("clip", 0)))
    return _helper(helpers.fix_words, job, int(body.get("clip", 0)), words)


@app.post("/api/helpers/rules")
def h_rules(body: dict):
    from clipper import helpers
    job = _job_or_404(body.get("job", ""))
    camp = job.load().get("campaign")
    det = scout.cached_details(camp["id"]) if camp else None
    return _helper(helpers.rules_check, job, int(body.get("clip", 0)), camp, det)


@app.post("/api/jobs/{job_id}/variants")
def variants(job_id: str, body: dict):
    job = _job_or_404(job_id)
    titles = [str(t).strip()[:120] for t in body.get("titles") or [] if str(t).strip()][:4]
    if len(titles) < 2:
        raise HTTPException(400, "Pick at least 2 hooks for A/B versions.")
    if job.load().get("status") in ("running", "rendering"):
        raise HTTPException(409, "This job is busy.")
    job.save(status="rendering", stage="queued: A/B versions", progress=0)
    jobs.start_thread(jobs.render_variants, job, int(body.get("clip", 0)), titles)
    return {"ok": True}


# ---- Today + Auto-Clipper -------------------------------------------------------------

def _link_campaign(job_id: str, cid: str):
    job_campaign(job_id, {"campaign_id": cid})


@app.get("/api/today")
def today():
    return autoclip.today()


@app.post("/api/auto")
def auto_add(body: dict):
    if not (body.get("url") or "").strip():
        raise HTTPException(400, "Paste a channel link.")
    try:
        return autoclip.add(body["url"], body.get("style_id", ""), body.get("campaign_id", ""),
                            body.get("hunt", ""), body.get("render", True))
    except Exception as e:  # noqa: BLE001 - yt-dlp errors are user-facing here
        _bad(e)


@app.delete("/api/auto/{wid}")
def auto_remove(wid: str):
    return autoclip.remove(wid)


@app.post("/api/auto/check")
def auto_check(body: dict | None = None):
    jobs.start_thread(autoclip.check, (body or {}).get("id"), _link_campaign)
    return {"ok": True}


@app.post("/api/jobs/{job_id}/moments/{mid}/source")
def moment_source(job_id: str, mid: int, body: dict):
    """Make the unedited file for a moment (raw cut or clean 9:16) and return its download link."""
    job = _job_or_404(job_id)
    kind = body.get("kind", "raw")
    if kind not in ("raw", "clean"):
        raise HTTPException(400, "kind must be raw or clean")
    try:
        p = jobs.export_source_clip(job, mid, kind, float(body.get("pad") or 0))
    except ValueError as e:
        _bad(e)
    rel = p.relative_to(job.dir).as_posix()
    return {"url": f"/ws/{job.id}/{rel}", "name": p.name, "file": rel, "mb": round(p.stat().st_size / 1e6, 1)}


@app.post("/api/jobs/{job_id}/moments/{mid}/source/reveal")
def moment_source_reveal(job_id: str, mid: int, body: dict):
    """Show a raw / clean file in Explorer."""
    job = _job_or_404(job_id)
    p = (job.dir / (body.get("file") or "")).resolve()
    raw_dir = (job.dir / "clips" / "raw").resolve()
    if raw_dir not in p.parents or not p.is_file():
        raise HTTPException(404, "file not found")
    subprocess.Popen(["explorer", "/select,", str(p)])
    return {"ok": True}


@app.post("/api/jobs/{job_id}/moments/{mid}/posted")
def mark_posted(job_id: str, mid: int, body: dict):
    job = _job_or_404(job_id)
    data = job.load()
    for m in data["moments"]:
        if m["id"] == mid:
            if body.get("posted", True):
                m["posted_at"] = time.time()
            else:
                m.pop("posted_at", None)
    job.save(moments=data["moments"])
    return {"ok": True}


# ---- Analytics (Phase 6) ----------------------------------------------------------

@app.get("/api/analytics")
def an_overview():
    return analytics.overview()


@app.post("/api/analytics/accounts")
def an_add_account(body: dict):
    try:
        acc = analytics.add_account(body.get("url", ""), body.get("campaign"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    jobs.start_thread(analytics.refresh)
    return acc


@app.delete("/api/analytics/accounts/{aid}")
def an_del_account(aid: str, drop_posts: bool = False):
    analytics.remove_account(aid, drop_posts)
    return {"ok": True}


@app.post("/api/analytics/posts")
def an_add_posts(body: dict):
    urls = [u for u in str(body.get("urls", "")).split() if u.startswith("http")]
    if not urls:
        raise HTTPException(400, "Paste at least one post link.")
    n = analytics.add_posts(urls, body.get("campaign"))
    jobs.start_thread(analytics.refresh)
    return {"added": n}


@app.post("/api/analytics/posts/{pid}")
def an_update_post(pid: str, body: dict):
    analytics.update_post(pid, **{k: v for k, v in body.items()
                                  if k in ("campaign", "title", "notes", "manual_views", "manual_likes", "manual_comments")})
    return {"ok": True}


@app.delete("/api/analytics/posts/{pid}")
def an_del_post(pid: str):
    analytics.remove_post(pid)
    return {"ok": True}


@app.post("/api/analytics/refresh")
def an_refresh():
    jobs.start_thread(analytics.refresh)
    return {"ok": True}


@app.post("/api/analytics/report")
def an_report():
    try:
        return analytics.make_report()
    except RuntimeError as e:
        raise HTTPException(400, str(e))


@app.post("/api/analytics/replicate")
def an_replicate():
    urls = analytics.top_urls(min(8, style_lab.MAX_VIDEOS))
    if len(urls) < 2:
        raise HTTPException(400, "Need at least 2 tracked YouTube / TikTok posts with views.")
    st = style_lab.create("My top posts – " + time.strftime("%b %d"), urls)
    jobs.start_thread(style_lab.analyze, st, load_settings())
    return {"id": st.id, "count": len(urls)}


# ---- Live Clipper (Phase 5) -------------------------------------------------------

class LiveReq(BaseModel):
    url: str
    mode: str = "manual"
    buffer_minutes: int = 60
    sensitivity: str = "normal"
    chat: bool = True
    audio: bool | None = None
    quality: str = "720"


@app.get("/api/live")
def live_list():
    return live.list_sessions()


@app.post("/api/live")
def live_start(req: LiveReq):
    if not req.url.strip().startswith("http"):
        raise HTTPException(400, "Paste the channel link, e.g. https://www.twitch.tv/name")
    busy = [x for x in live.list_sessions() if x["status"] in ("starting", "recording", "offline", "retrying")]
    if len(busy) >= 2:
        raise HTTPException(409, "Two streams are already being recorded. Stop one first (this laptop is slow).")
    s = live.start(req.url.strip(), req.mode, max(5, min(req.buffer_minutes, 240)), req.sensitivity,
                   req.chat, req.audio, req.quality)
    return {"id": s.id}


def _live(sid: str):
    try:
        return live.get(sid)
    except KeyError:
        raise HTTPException(404, "session not found")


@app.get("/api/live/{sid}")
def live_get(sid: str):
    s = _live(sid)
    st = s.load()
    st.pop("segments", None)
    st["now"] = round(s.t(), 1) if st.get("status") not in ("stopped", "ended", "error") else st.get("covered", 0)
    for m in st.get("marks", []):
        if m.get("job"):
            try:
                j = jobs.get(m["job"]).load()
                m["job_status"], m["job_stage"] = j.get("status"), j.get("stage")
                m["clip_file"] = next((x.get("file") for x in j.get("moments", []) if x.get("file")), None)
                if m["status"] == "clipping" and j.get("status") in ("ready", "error") and \
                        (m["clip_file"] or j.get("status") == "error"):
                    m["status"] = "done" if m["clip_file"] else "failed"
                    s.set_mark(m["id"], status=m["status"])
            except KeyError:
                pass
    return st


@app.post("/api/live/{sid}/stop")
def live_stop(sid: str):
    live.stop(_live(sid).id)
    return {"ok": True}


@app.delete("/api/live/{sid}")
def live_delete(sid: str):
    try:
        live.delete(_live(sid).id)
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@app.post("/api/live/{sid}/mark")
def live_mark(sid: str, body: dict):
    s = _live(sid)
    if s.load().get("status") not in ("recording", "starting", "retrying"):
        raise HTTPException(409, "Not recording right now.")
    m = live.clip_that(sid, float(body.get("seconds") or 30))
    return m or {"merged": True}


@app.post("/api/live/{sid}/marks/{mid}/clip")
def live_make_clip(sid: str, mid: int):
    try:
        return {"job": live.make_clip(_live(sid).id, mid)}
    except (RuntimeError, StopIteration) as e:
        raise HTTPException(409, str(e) or "unknown moment")


@app.post("/api/live/{sid}/marks/{mid}/ignore")
def live_ignore(sid: str, mid: int):
    _live(sid).set_mark(mid, status="ignored")
    return {"ok": True}


@app.post("/api/live/{sid}/settings")
def live_settings(sid: str, body: dict):
    s = _live(sid)
    upd = {k: body[k] for k in ("mode", "sensitivity") if k in body}
    s.update(**upd)
    return {"ok": True}


LIB_DIRS = {"sfx": sfx.SFX_DIR, "music": music.MUSIC_DIR, "broll": broll.BROLL_DIR}


def _lib_file(body: dict) -> Path:
    root = LIB_DIRS.get(body.get("kind"))
    if root is None:
        raise HTTPException(400, "unknown library")
    p = (root / (body.get("path") or "")).resolve()
    if root.resolve() not in p.parents or not p.is_file():
        raise HTTPException(404, "file not found")
    return p


@app.post("/api/lib/copy")
def lib_copy(body: dict):
    """Put the file itself on the Windows clipboard (like Ctrl+C in Explorer) so it can be pasted into CapCut."""
    p = _lib_file(body)
    lit = str(p).replace("'", "''")
    r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", f"Set-Clipboard -LiteralPath '{lit}'"],
                       capture_output=True, text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise HTTPException(500, "Couldn't copy to the clipboard: " + (r.stderr or "")[-200:])
    return {"ok": True, "file": p.name}


@app.post("/api/lib/reveal")
def lib_reveal(body: dict):
    """Open Explorer with the file selected (drag it from there into CapCut)."""
    p = _lib_file(body)
    subprocess.Popen(["explorer", "/select,", str(p)])
    return {"ok": True}


@app.post("/api/open-folder")
def open_folder(body: dict):
    broll.BROLL_DIR.mkdir(parents=True, exist_ok=True)
    special = {"__sfx__": sfx.SFX_DIR, "__music__": music.MUSIC_DIR, "__broll__": broll.BROLL_DIR}
    p = special.get(body.get("path")) or Path(body.get("path") or EXPORT_DIR)
    if not p.exists() or not (p.is_relative_to(EXPORT_DIR) or p.is_relative_to(WORKSPACE)
                            or p.is_relative_to(sfx.SFX_DIR) or p.is_relative_to(music.MUSIC_DIR)
                            or p.is_relative_to(broll.BROLL_DIR)):
        raise HTTPException(400, "bad path")
    subprocess.Popen(["explorer", str(p)])
    return {"ok": True}


if __name__ == "__main__":
    import socket

    port = int(os.environ.get("CLIPPER_PORT", "8765"))
    for p in range(port, port + 10):        # skip ports already in use (e.g. a second copy running)
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                port = p
                break
    for jid in jobs.recover_interrupted():       # jobs cut off by the last close / restart
        print(f"Job {jid} was interrupted last time; marked ready again")
    jobs.start_thread(analytics.scheduler)       # refresh post stats every few hours while running
    jobs.start_thread(autoclip.scheduler, _link_campaign)  # Auto-Clipper: check watched channels
    print(f"Clipper running at http://127.0.0.1:{port}")
    if not os.environ.get("CLIPPER_NO_BROWSER"):
        webbrowser.open(f"http://127.0.0.1:{port}")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
