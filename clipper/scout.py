"""Whop Scout: find and rank clipping campaigns on Content Rewards (Whop's clipping marketplace).

How it gets data
- It opens the public Discover pages in your own Microsoft Edge (via Playwright) like a person
  would, scrolls them at a human pace, and reads the campaign cards plus the campaign data those
  pages load themselves. It never calls the site's /api/ endpoints on its own (robots.txt asks
  bots not to), and it never submits, joins or posts anything.
- "Sign in" opens a visible Edge window with a private Clipper profile where YOU log in
  (Content Rewards / Whop). The session is kept in ClipperApp/browser_profile so the Scout can
  read the rules and reference files of campaigns you have joined. Your password never touches
  Clipper.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import statistics
import subprocess
import threading
import time
import traceback
from pathlib import Path

from .config import ROOT, WORKSPACE

SITE = "https://contentrewards.com"
DISCOVER = {"clipping": f"{SITE}/c/discover/clipping", "featured": f"{SITE}/c/discover",
            "ugc": f"{SITE}/c/discover/ugc"}


def _profile_dir():
    """Where the Scout's own browser profile (your Content Rewards login) lives.

    Normally ClipperApp/browser_profile. When Clipper sits in a OneDrive-synced folder (Documents and
    Desktop often are), OneDrive locks the browser's database files while syncing, which makes the
    browser crash on start - so new installs there keep the profile in %LOCALAPPDATA%\\Clipper instead.
    """
    here = ROOT / "browser_profile"
    if here.exists() or "onedrive" not in str(ROOT).lower() or not os.environ.get("LOCALAPPDATA"):
        return here
    tag = hashlib.sha1(str(ROOT).lower().encode("utf-8")).hexdigest()[:8]   # one profile per Clipper copy
    return Path(os.environ["LOCALAPPDATA"]) / "Clipper" / f"browser_profile_{tag}"


PROFILE_DIR = _profile_dir()
SCOUT_DIR = WORKSPACE / "scout"
(SCOUT_DIR / "campaigns").mkdir(parents=True, exist_ok=True)

_browser_lock = threading.Lock()     # one Edge session on the profile at a time
STATE = {"status": "idle", "stage": "", "progress": 0.0, "error": None, "log": []}


def _log(msg: str) -> None:
    STATE["log"] = (STATE["log"] + [f"{time.strftime('%H:%M:%S')} {msg}"])[-60:]


CHANNELS = ("msedge", "chrome", None)   # Edge (every Windows PC has it), then Chrome, then Playwright's own


def launch_browser(pw, headless: bool = True, **kw):
    """Non-persistent browser with the same Edge -> Chrome -> bundled fallback (used by stock search)."""
    errors = []
    for ch in CHANNELS:
        try:
            return pw.chromium.launch(channel=ch, headless=headless, **kw) if ch else \
                pw.chromium.launch(headless=headless, **kw)
        except Exception as e:
            errors.append(f"{ch or 'chromium'}: {str(e).splitlines()[0][:160]}")
    raise RuntimeError("Couldn't open a browser (Microsoft Edge or Chrome). " + " | ".join(errors))


def _kill_leftovers() -> None:
    """Close browser processes still holding the Scout profile (left over after a crash) so it can reopen."""
    if os.name != "nt":
        return
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine.Contains('"
          + str(PROFILE_DIR).replace("'", "''") + "') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], timeout=20, capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        pass


def _launch(pw, headless: bool):
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    opts = dict(headless=headless, viewport={"width": 1280, "height": 900}, locale="en-US",
                args=["--disable-blink-features=AutomationControlled", "--no-first-run",
                      "--no-default-browser-check"])
    errors = []
    for attempt in range(2):
        for ch in CHANNELS:
            try:
                return pw.chromium.launch_persistent_context(str(PROFILE_DIR), **({"channel": ch} if ch else {}), **opts)
            except Exception as e:
                errors.append(f"{ch or 'chromium'}: {str(e).splitlines()[0][:160]}")
        if attempt == 0:          # most often: a leftover browser still has the profile open
            _kill_leftovers()
            time.sleep(2)
    raise RuntimeError("Couldn't open the Scout browser (Microsoft Edge or Chrome). Close any Clipper "
                       "Edge windows and try again. Details: " + " | ".join(errors[-3:]))


# ------------------------------------------------------------------ login ----

def login_window(url: str | None = None) -> None:
    """Open a visible Edge window (your saved Clipper profile) on the login page or a campaign page.

    You do everything in that window yourself (sign in, join, submit). Returns when you close it.
    """
    from playwright.sync_api import sync_playwright

    url = url or f"{SITE}/login?role=creator"
    if not url.startswith(SITE + "/"):
        raise ValueError("Only Content Rewards pages can be opened here.")
    if not _browser_lock.acquire(blocking=False):
        raise RuntimeError("The Scout browser is busy. Close the open Edge window or wait for the scan.")
    try:
        STATE.update(status="login", stage="Browser window open (close it when you're done)", error=None)
        with sync_playwright() as pw:
            ctx = _launch(pw, headless=False)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=60000)
                except Exception as e:     # slow internet: leave the window open, the person can reload
                    _log("Login page slow to load: " + str(e).splitlines()[0][:120])
                # Wait for the window to close. In Playwright's sync API events (like "close") are only
                # processed inside Playwright calls, so wait with wait_for_event - never time.sleep, which
                # would leave the Scout stuck "busy" forever after the window is closed.
                deadline = time.time() + 3 * 3600
                while time.time() < deadline:
                    try:
                        ctx.wait_for_event("close", timeout=1500)
                        break
                    except Exception as e:
                        if "Timeout" not in type(e).__name__ and "imeout" not in str(e):
                            break          # browser gone / crashed / disconnected
                        if not ctx.pages:
                            break
            finally:
                try:
                    ctx.close()
                except Exception:
                    pass
        _log("Login window closed")
    finally:
        STATE.update(status="idle", stage="")
        _browser_lock.release()


def is_logged_in() -> bool | None:
    """Cheap check: does the saved profile hold a session cookie for the site?"""
    cookies = PROFILE_DIR / "Default" / "Network" / "Cookies"
    if not cookies.exists():
        return False
    return None  # cookie DB exists; real status is confirmed during the next scan


# ------------------------------------------------------------------- scan ----

_money_re = re.compile(r"\$?\s*([\d.,]+)\s*([KkMm]?)")


def _money(s: str | None) -> float | None:
    if not s:
        return None
    m = _money_re.search(s.replace("⁦", "").replace("⁩", ""))
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    return v * {"k": 1e3, "m": 1e6}.get(m.group(2).lower(), 1)


def _count(s: str) -> int | None:
    m = re.fullmatch(r"([\d.,]+)\s*([KkMm]?)", s.strip())
    if not m:
        return None
    return int(float(m.group(1).replace(",", "")) * {"k": 1e3, "m": 1e6}.get(m.group(2).lower(), 1))


def parse_card(href: str, lines: list[str]) -> dict:
    """Turn a Discover card's text lines into fields (fallback when no JSON was seen)."""
    raw = [l.replace("⁦", "").replace("⁩", "").strip() for l in lines if l.strip()]
    cid = href.split("/c/campaigns/")[-1].split("?")[0]
    # the stats block starts at the first money / count line; the campaign name is the line before it
    is_stat = lambda s: bool(re.fullmatch(r"/?\$[\d.,]+[KkMm]?", s)) or _count(s) is not None \
        or s.endswith("/1K") or s.endswith(" pool")
    first_stat = next((i for i, l in enumerate(raw) if i > 0 and is_stat(l) and not re.fullmatch(r"\d+[hdwmoy]+", l)), len(raw))
    head, rest = raw[:first_stat], raw[first_stat:]
    age = next((head[i + 1] for i, l in enumerate(head[:-1]) if l == "·"), "")
    org_parts = [l for l in head[:-1] if l not in ("·", "×", "with") and l != age]
    c = {"id": cid, "url": SITE + href.split("?")[0], "org": " × ".join(org_parts[:2]), "age": age,
         "name": head[-1] if head else ""}
    for i, l in enumerate(rest):
        if l.startswith("/$"):
            c["budget"] = _money(l)
            c["paid"] = _money(rest[i - 1]) if i else None
        elif l.endswith("/1K") or "/1K" in l:
            nums = [float(x) for x in re.findall(r"([\d.]+)", l.split("/1K")[0])]
            if nums:
                c["cpm_min"], c["cpm"] = min(nums), max(nums)
        elif l.endswith("pool"):
            c["budget"] = _money(l)
            c["payout_type"] = "pool"
        elif _count(l) is not None and "creators" not in c:
            c["creators"] = _count(l)
    return c


def _sized(url: str, width: int) -> str:
    """Content Rewards serves images through a resizing CDN (…/cdn-cgi/image/width=N,…/path)."""
    return re.sub(r"/cdn-cgi/image/width=\d+", f"/cdn-cgi/image/width={width}", url)


def _json_image(d: dict, *words: str) -> str | None:
    """First http(s) image URL in the campaign JSON whose key mentions one of the words."""
    for k, v in d.items():
        if isinstance(v, str) and v.startswith("http") and any(w in k.lower() for w in words):
            return v
    return None


def from_json(d: dict) -> dict:
    m = d.get("metrics") or {}
    budget = (d.get("budgetCents") or 0) / 100
    spent = (m.get("budgetSpentCents") or m.get("paidOutCents") or 0) / 100
    approved = m.get("approvedSubmissionCount") or 0
    views = m.get("totalViews") or 0
    pays = d.get("payouts") or []
    return {
        "id": d["id"], "url": f"{SITE}/c/campaigns/{d['id']}", "name": (d.get("name") or "").strip(),
        "org": d.get("organizationName"), "verified": d.get("organizationVerified"),
        "budget": budget or None, "paid": spent,
        "cpm": (d.get("cpmMaxRateCents") or d.get("primaryPayoutCents") or 0) / 100 or None,
        "cpm_min": (d.get("cpmMinRateCents") or 0) / 100 or None,
        "payout_type": d.get("payoutType"), "geo_priced": d.get("geoPriced"),
        "creators": m.get("creatorCount"), "approved_clips": approved, "total_views": views,
        "views_per_clip": round(views / approved) if approved else None,
        "platforms": d.get("platforms") or [], "categories": [c.get("name") for c in d.get("categories") or []],
        "requires_application": d.get("requiresApplication"), "launched": d.get("launchDate") or d.get("createdAt"),
        "description": (d.get("description") or "")[:600],
        "min_payout": min((p.get("minPayoutCents") or 0) for p in pays) / 100 if pays else None,
        "max_payout": max((p.get("maxPayoutCents") or 0) for p in pays) / 100 if pays else None,
        "status": d.get("status"),
        "thumb": _json_image(d, "thumbnail", "banner", "cover"),
        "logo": _json_image(d, "logo", "avatar", "organizationimage"),
    }


def _days_since(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        t = time.mktime(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S")) - time.timezone
        return max((time.time() - t) / 86400, 0.1)
    except ValueError:
        return None


def _pct_rank(values: list[float]) -> dict[int, float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    n = max(len(values) - 1, 1)
    return {i: r / n for r, i in enumerate(order)}


def rank(camps: list[dict]) -> list[dict]:
    """Add derived numbers and a 0-100 opportunity score."""
    for c in camps:
        b, p = c.get("budget"), c.get("paid") or 0
        c["remaining"] = round(b - p, 2) if b else None
        c["spent_pct"] = round(p / b * 100, 1) if b else None
        days = _days_since(c.get("launched"))
        c["days_live"] = round(days, 1) if days else None
        if days and p and c["remaining"] is not None:
            burn = p / days
            c["burn_per_day"] = round(burn, 2)
            c["days_left"] = round(c["remaining"] / burn, 1) if burn > 0 else None
        if c.get("views_per_clip") and c.get("cpm") and c.get("payout_type") != "pool":
            est = c["views_per_clip"] / 1000 * c["cpm"]
            if c.get("max_payout"):
                est = min(est, c["max_payout"])
            c["est_per_clip"] = round(est, 2)
        cr = c.get("creators") or 0
        c["remaining_per_creator"] = round(c["remaining"] / max(cr, 1), 2) if c.get("remaining") is not None else None

    live = [c for c in camps if (c.get("remaining") or 0) > 0]
    if not live:
        return camps
    med = lambda k, d: statistics.median([c[k] for c in live if c.get(k)] or [d])
    cpm_med, vpc_med = med("cpm", 1.0), med("views_per_clip", 5000)
    feats = {
        "cpm": [c.get("cpm") or cpm_med for c in live],
        "remaining": [math.log1p(c.get("remaining") or 0) for c in live],
        "per_creator": [math.log1p(c.get("remaining_per_creator") or 0) for c in live],
        "virality": [math.log1p(c.get("views_per_clip") or vpc_med) for c in live],
        "fresh": [-(c.get("days_live") or 30) for c in live],
    }
    weights = {"cpm": .30, "remaining": .20, "per_creator": .20, "virality": .20, "fresh": .10}
    ranks = {k: _pct_rank(v) for k, v in feats.items()}
    for i, c in enumerate(live):
        s = sum(weights[k] * ranks[k][i] for k in weights)
        flags = []
        if c.get("requires_application"):
            flags.append("apply first")
        if (c.get("remaining") or 0) < 100:
            flags.append("almost out of budget")
            s *= 0.5
        if c.get("days_left") is not None and c["days_left"] < 3:
            flags.append(f"~{c['days_left']:.0f} days of budget left")
            s *= 0.75
        if (c.get("creators") or 0) > 300:
            flags.append("crowded")
        if c.get("payout_type") == "pool":
            flags.append("prize pool (not per-view)")
        c["flags"] = flags
        c["score"] = round(s * 100)
    for c in camps:
        c.setdefault("score", 0)
        c.setdefault("flags", ["no budget left"] if c.get("remaining") == 0 else [])
    camps.sort(key=lambda c: c["score"], reverse=True)
    return camps


def scan(kinds: tuple[str, ...] = ("clipping", "featured"), max_campaigns: int = 300) -> dict:
    """Open the Discover page(s) in Edge, collect every campaign, rank, save."""
    from playwright.sync_api import sync_playwright

    if not _browser_lock.acquire(blocking=False):
        raise RuntimeError("The Scout browser is busy (login window open or a scan running).")
    try:
        STATE.update(status="scanning", stage="opening Edge", progress=0.0, error=None)
        seen_json: dict[str, dict] = {}
        cards: dict[str, dict] = {}
        logged_in = None
        with sync_playwright() as pw:
            ctx = _launch(pw, headless=True)
            page = ctx.new_page()

            def on_response(resp):
                if "/api/campaign/campaigns/discover" in resp.url and resp.status == 200:
                    try:
                        for d in resp.json().get("data", []):
                            if d.get("id"):
                                seen_json[d["id"]] = d
                    except Exception:
                        pass

            page.on("response", on_response)
            for k_i, kind in enumerate(kinds):
                STATE.update(stage=f"reading {kind} campaigns")
                page.goto(DISCOVER[kind], wait_until="domcontentloaded", timeout=60000)
                try:
                    page.wait_for_selector('a[href^="/c/campaigns/"]', timeout=45000)
                except Exception:
                    raise RuntimeError(
                        "Content Rewards didn't show the campaign list (page: " + page.url[:80] + "). If you just "
                        "signed up, click 'Sign in' and finish setting up your account in that window first, "
                        "then scan again. Slow internet can also cause this - just try again.") from None
                stable, last = 0, 0
                while stable < 3:
                    page.mouse.wheel(0, 4000)
                    page.wait_for_timeout(random.randint(1200, 2200))   # human pace
                    n = page.locator('a[href^="/c/campaigns/"]').count()
                    stable = stable + 1 if n == last else 0
                    last = n
                    STATE.update(progress=min(0.9, (k_i + min(n / max_campaigns, 1)) / len(kinds)),
                                 stage=f"reading {kind} campaigns ({n} found)")
                    if n >= max_campaigns:
                        break
                raw = page.evaluate("""() => [...document.querySelectorAll('a[href^="/c/campaigns/"]')]
                    .map(a => {
                      const srcs = [...a.querySelectorAll('img')].map(i => i.currentSrc || i.src || '')
                        .concat([...a.querySelectorAll('*')].map(e => (getComputedStyle(e).backgroundImage.match(/url\\("?(https:[^")]+)/) || [])[1] || ''));
                      return {href: a.getAttribute('href'), lines: a.innerText.split('\\n'),
                              thumb: srcs.find(s => s.includes('/thumbnails/')) || '',
                              logo: srcs.find(s => s.includes('/logo/')) || ''};
                    })""")
                for r in raw:
                    c = parse_card(r["href"], r["lines"])
                    c["kind"] = kind
                    if r.get("thumb"):
                        c["thumb"] = _sized(r["thumb"], 640)
                    if r.get("logo"):
                        c["logo"] = _sized(r["logo"], 64)
                    cards.setdefault(c["id"], c)
                logged_in = page.locator('a[href*="/login"]').count() == 0
            ctx.close()

        if "ugc" not in kinds:   # the featured page mixes in UGC campaigns
            cards = {k: v for k, v in cards.items()
                     if not (v.get("kind") == "featured" and re.search(r"\bUGC\b", v.get("name", ""), re.I))}
        camps = []
        for cid, card in cards.items():
            c = {**card, **{k: v for k, v in from_json(seen_json[cid]).items() if v not in (None, "", [])}} \
                if cid in seen_json else card
            camps.append(c)
        camps = rank(camps)
        prev = load_latest()
        prev_ids = {c["id"] for c in prev.get("campaigns", [])} if prev else set()
        for c in camps:
            c["new"] = bool(prev_ids) and c["id"] not in prev_ids
        result = {"scanned_at": time.time(), "kinds": list(kinds), "count": len(camps),
                  "detailed": sum(1 for c in camps if c["id"] in seen_json), "logged_in": logged_in,
                  "campaigns": camps}
        stamp = time.strftime("%Y%m%d-%H%M%S")
        (SCOUT_DIR / f"scan_{stamp}.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        (SCOUT_DIR / "latest.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        STATE.update(status="idle", stage="", progress=1.0)
        _log(f"Scan done: {len(camps)} campaigns ({result['detailed']} with full stats)")
        return result
    except Exception as e:
        STATE.update(status="error", stage="", error=str(e)[:300])
        _log("Scan failed: " + str(e)[:200])
        (SCOUT_DIR / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise
    finally:
        _browser_lock.release()


def load_latest() -> dict:
    f = SCOUT_DIR / "latest.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


# ------------------------------------------------------ campaign details ----

def campaign_details(cid: str) -> dict:
    """Read a campaign page (rules, requirements, reference links). Full details need you to have joined."""
    from playwright.sync_api import sync_playwright

    if not re.fullmatch(r"[0-9a-f\-]{36}", cid):
        raise ValueError("bad campaign id")
    if not _browser_lock.acquire(blocking=False):
        raise RuntimeError("The Scout browser is busy.")
    try:
        with sync_playwright() as pw:
            ctx = _launch(pw, headless=True)
            page = ctx.new_page()
            page.goto(f"{SITE}/c/campaigns/{cid}", wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(2500)
            text = page.locator("main").first.inner_text(timeout=15000)
            links = page.evaluate("""() => [...document.querySelectorAll('main a[href^="http"]')]
                .map(a => ({text: a.innerText.trim().slice(0, 80), href: a.href}))""")
            ctx.close()
        links = [l for l in links if "contentrewards.com" not in l["href"]]
        url_re = re.compile(r"https?://[^\s)\"'>]+")
        for u in url_re.findall(text):
            if "contentrewards.com" not in u and all(l["href"] != u for l in links):
                links.append({"text": "", "href": u})
        locked = "Visible once you join" in text or "Join to unlock" in text
        d = {"id": cid, "fetched_at": time.time(), "text": text[:8000], "links": links[:40], "locked": locked,
             "video_links": [l["href"] for l in links if re.search(
                 r"youtube\.com|youtu\.be|tiktok\.com|instagram\.com|twitch\.tv|kick\.com|drive\.google\.com|dropbox\.com",
                 l["href"])]}
        (SCOUT_DIR / "campaigns" / f"{cid}.json").write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        return d
    finally:
        _browser_lock.release()


def cached_details(cid: str) -> dict | None:
    f = SCOUT_DIR / "campaigns" / f"{cid}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


# -------------------------------------------------------------- watchlist ----

WATCH = SCOUT_DIR / "watchlist.json"


def watchlist() -> dict:
    return json.loads(WATCH.read_text(encoding="utf-8")) if WATCH.exists() else {}


def set_watch(cid: str, data: dict | None) -> dict:
    w = watchlist()
    if data is None:
        w.pop(cid, None)
    else:
        w[cid] = {**w.get(cid, {}), **data, "updated": time.time()}
    WATCH.write_text(json.dumps(w, ensure_ascii=False, indent=2), encoding="utf-8")
    return w
