"""AI Helpers: small Claude-powered assistants for the jobs a clipper does every day.

Every helper returns plain JSON for the UI. Helpers that can work without a key fall back to a simple offline
version (marked "offline": True); the rest raise NoKey so the UI can point at Settings -> Keys.
"""
from __future__ import annotations

import base64
import json
import re
import statistics
import subprocess
from collections import Counter
from pathlib import Path

from . import llm
from .captions import PRESETS as CAPTION_PRESETS
from .config import FFMPEG
from .moments import _offline_title, has_ai
from .music import MOODS
from .transcribe import all_words

MODEL = "claude-opus-5-5"


NoKey = llm.NoAI


def _ask(system: str, content, schema: dict | None = None, effort: str = "medium", max_tokens: int = 8000,
         model: str | None = None):
    return llm.ask(system, content, schema, effort=effort, max_tokens=max_tokens, model=model or MODEL)


def _obj(props: dict, req: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": req or list(props), "additionalProperties": False}


def _arr(item: dict) -> dict:
    return {"type": "array", "items": item}


S = {"type": "string"}
I = {"type": "integer"}


# ------------------------------------------------------------ job context ----

def _job_ctx(job, clip_id: int | None = None) -> tuple[dict, list[dict], dict | None]:
    data = job.load()
    tr = json.loads((job.dir / "transcript.json").read_text(encoding="utf-8"))
    words = all_words(tr)
    clip = None
    if clip_id is not None:
        clip = next((m for m in data.get("moments", []) if m["id"] == int(clip_id)), None)
        if not clip:
            raise ValueError("That clip doesn't exist anymore.")
    return data, words, clip


def _clip_text(words: list[dict], clip: dict, limit: int = 2500) -> str:
    return " ".join(w["word"].strip() for w in words if clip["start"] <= w["start"] < clip["end"])[:limit]


# ------------------------------------------------------------- Hook Writer ----

HOOK_SCHEMA = _obj({"hooks": _arr(_obj({"text": S, "type": S, "why": S}))})


def hooks(job, clip_id: int, niche: str = "") -> dict:
    data, words, clip = _job_ctx(job, clip_id)
    text = _clip_text(words, clip)
    try:
        out = _ask(
            "You write on-screen hook headlines for short-form clips (TikTok, Shorts, Reels). A hook is shown for the "
            "first seconds over the video and must make people stop scrolling. Max 8 words, no hashtags, no emojis, "
            "never a lie about what the clip shows. Mix types: question, bold claim, curiosity gap, POV, number/list, "
            "controversy, story tease, warning.",
            f"Niche: {niche or 'unknown'}\nCurrent hook: {clip.get('title')}\nWhat is said in the clip:\n{text}\n\n"
            "Write 10 different hooks. type = one or two words naming the hook type; why = under 12 words.",
            HOOK_SCHEMA, effort="low")
        return {"hooks": out["hooks"][:12], "offline": False}
    except NoKey:
        base = _offline_title(text)
        first = " ".join(text.split()[:7])
        opts = [base, f"Nobody talks about this: {base}", "Wait for the end…", f"POV: {first}",
                "This changed how I see it", "Listen to this carefully", "He said it out loud"]
        return {"hooks": [{"text": o, "type": "template", "why": "Offline template"} for o in dict.fromkeys(opts)],
                "offline": True}


# ------------------------------------------------------------- Post Writer ----

POST_SCHEMA = _obj({
    "tiktok": _obj({"caption": S, "hashtags": _arr(S)}),
    "instagram": _obj({"caption": S, "hashtags": _arr(S)}),
    "youtube_titles": _arr(S),
    "youtube_description": S,
    "youtube_tags": _arr(S),
})


def post(job, clip_id: int, rules: str = "") -> dict:
    data, words, clip = _job_ctx(job, clip_id)
    text = _clip_text(words, clip)
    try:
        out = _ask(
            "You write post captions for short-form clips. Captions are short, natural and curiosity-driven, never "
            "clickbait lies, emojis only where they fit. TikTok and Instagram: 1-2 short sentences and exactly 5 "
            "hashtags (without #). YouTube: 3 different title options (A/B test, max 90 chars), a 1-2 sentence SEO "
            "description with a soft call to action, and tags (search phrases) totalling under 450 characters. "
            "If campaign rules require a mention, tag or disclosure, include it everywhere.",
            f"Hook on screen: {clip.get('title')}\n" + (f"Campaign rules: {rules[:3000]}\n" if rules else "")
            + f"What is said in the clip:\n{text}", POST_SCHEMA, effort="low")
        for k in ("tiktok", "instagram"):
            out[k]["hashtags"] = [h.lstrip("#").replace(" ", "") for h in out[k]["hashtags"]][:5]
        return {**out, "offline": False}
    except NoKey:
        t = (clip.get("title") or "Wait for it").rstrip(".")
        tags = ["fyp", "viral", "clips", "foryou", "podcast"]
        return {"tiktok": {"caption": t, "hashtags": tags}, "instagram": {"caption": t, "hashtags": tags[:2] + ["reels", "explore", "clips"]},
                "youtube_titles": [t, f"{t} #shorts"], "youtube_description": t + ". Follow for more clips.",
                "youtube_tags": ["shorts", "clips", "viral"], "offline": True}


# --------------------------------------------------- Campaign rule checker ----

RULES_SCHEMA = _obj({
    "verdict": {"type": "string", "enum": ["pass", "warn", "fail"]}, "summary": S,
    "checks": _arr(_obj({"rule": S, "status": {"type": "string", "enum": ["ok", "warn", "fail"]}, "note": S})),
})
_SWEAR = re.compile(r"\b(fuck\w*|shit\w*|bitch\w*|damn|asshole|dick)\b", re.I)


def _rules_offline(rules: str, dur: float, post_text: str) -> dict:
    checks = []
    low = rules.lower()
    for a, b in re.findall(r"(\d{1,3})\s*(?:-|–|to)\s*(\d{1,3})\s*(?:s\b|sec|seconds)", low):
        a, b = int(a), int(b)
        checks.append({"rule": f"Length {a}–{b}s", "status": "ok" if a <= dur <= b else "fail", "note": f"Clip is {dur:.0f}s."})
    for n in re.findall(r"(?:at least|minimum(?: of)?|min\.?)\s*(\d{1,3})\s*(?:s\b|sec|seconds)", low):
        checks.append({"rule": f"At least {n}s", "status": "ok" if dur >= int(n) else "fail", "note": f"Clip is {dur:.0f}s."})
    for n in re.findall(r"(?:at most|maximum(?: of)?|max\.?|under|no longer than)\s*(\d{1,3})\s*(?:s\b|sec|seconds)", low):
        checks.append({"rule": f"At most {n}s", "status": "ok" if dur <= int(n) else "fail", "note": f"Clip is {dur:.0f}s."})
    for tag in sorted(set(re.findall(r"(?<![\w/])([#@][A-Za-z0-9_.]{2,30})", rules)))[:10]:
        ok = tag.lower().rstrip(".") in post_text.lower()
        checks.append({"rule": f"Include {tag.rstrip('.')}", "status": "ok" if ok else "warn",
                       "note": "Found in your post caption." if ok else "Not in the post caption yet (write captions first, or add it)."})
    bad = [c for c in checks if c["status"] == "fail"]
    return {"verdict": "fail" if bad else ("warn" if any(c["status"] == "warn" for c in checks) else "pass"),
            "summary": "Basic checks only (length, required tags). Connect Claude for a full rules check.",
            "checks": checks or [{"rule": "No length or tag rules found", "status": "warn", "note": "Read the campaign rules yourself."}],
            "offline": True}


def rules_check(job, clip_id: int, campaign: dict | None, details: dict | None) -> dict:
    data, words, clip = _job_ctx(job, clip_id)
    if not campaign:
        raise ValueError("Link this video to a campaign first (Clip Engine → Post & submit, or pick one when you start a job).")
    rules = (details or {}).get("text", "") if details and not details.get("locked") else ""
    rules = rules or campaign.get("description") or ""
    if not rules.strip():
        raise ValueError("No rules saved for this campaign yet. Open it in Whop Scout → Details first.")
    dur = float(clip.get("rendered_seconds") or (clip["end"] - clip["start"]))
    kit = next((k for k in data.get("kits") or [] if k["id"] == clip["id"]), None)
    post_text = (kit or {}).get("post_text", "")
    text = _clip_text(words, clip)
    s = data["settings"]
    facts = {"duration_seconds": round(dur, 1), "rendered": bool(clip.get("file")), "on_screen_hook": clip.get("title"),
             "captions_burned_in": s.get("caption_style") != "none", "layout": clip.get("layout"),
             "background_music": clip.get("music_used"), "sound_effects": [c.get("kind") for c in clip.get("sfx_used") or []],
             "swear_words": len(_SWEAR.findall(text)), "post_caption": post_text or "(not written yet)",
             "source_video": data.get("title"), "platforms_planned": campaign.get("platforms")}
    try:
        out = _ask(
            "You check short-form clips against a paid clipping campaign's rules before the clipper posts them, so "
            "submissions don't get rejected. Check every concrete rule (length, required tags/mentions/links, "
            "allowed source content, watermarks, captions, music, language, platforms, banned topics). Only judge "
            "what the facts show; when a rule can't be checked from the facts, mark it warn and say what to check.",
            f"Campaign: {campaign.get('name')} by {campaign.get('org')}\nRules:\n{rules[:6000]}\n\n"
            f"Clip facts: {json.dumps(facts, ensure_ascii=False)}\nWhat is said in the clip:\n{text}",
            RULES_SCHEMA, effort="medium")
        return {**out, "offline": False}
    except NoKey:
        return _rules_offline(rules, dur, post_text)


# --------------------------------------------------------- Caption fixer ----

FIX_SCHEMA = _obj({"fixes": _arr(_obj({"i": I, "word": S, "why": S}))})


def fix_words(job, clip_id: int, words: list[dict]) -> dict:
    """AI pass over a clip's caption words: misheard names, brands, slang, numbers. Never rewrites what was said."""
    data = job.load()
    listing = " ".join(f"{w['i']}:{w['word']}" for w in words)
    out = _ask(
        "You proofread auto-generated captions (speech-to-text) for short-form clips. Fix only clear transcription "
        "errors: misheard names, brands, tickers and slang, broken spellings ('T .J .R' -> 'TJR'), wrong homophones, "
        "numbers that should be digits ('ten K' -> '10K'). Never change what the speaker actually said, never "
        "censor, never add words. An empty word deletes a stray token (only for obvious duplicates or junk).",
        f"Video title: {data.get('title')}\nWords as index:word -\n{listing}\n\n"
        "Return only the words that need fixing (index, corrected word, short why). Return an empty list if all good.",
        FIX_SCHEMA, effort="low")
    valid = {w["i"]: w["word"] for w in words}
    fixes = [f for f in out["fixes"] if f["i"] in valid and f["word"].strip() != valid[f["i"]]]
    return {"fixes": fixes}


# ------------------------------------------------------------- Edit Doctor ----

DOCTOR_KEYS = {
    "caption_style": list(CAPTION_PRESETS), "title_style": ["box", "tag", "outline", "none"],
    "zoom": ["off", "subtle", "punchy", "crazy"], "jumpcut": ["off", "natural", "tight"],
    "sfx_density": ["light", "normal", "heavy", "brainrot"], "music_mood": ["auto"] + MOODS,
    "flash": ["true", "false"], "progress_bar": ["true", "false"], "music": ["true", "false"],
    "caption_position": ["lower", "middle", "upper"], "words_per_caption": ["1", "2", "3", "4", "5"],
    "music_volume": ["0.06", "0.1", "0.14", "0.2", "0.25"], "sfx_volume": ["0.3", "0.5", "0.7", "0.9"],
}
DOCTOR_SCHEMA = _obj({
    "score": I, "verdict": S, "good": _arr(S), "fix": _arr(S),
    "changes": _arr(_obj({"key": {"type": "string", "enum": list(DOCTOR_KEYS)}, "value": S, "why": S})),
    "better_hook": S,
})


def _frames(video: Path, dur: float, n: int = 4) -> list[str]:
    out = []
    for k in range(n):
        t = dur * (0.08 + 0.84 * k / max(n - 1, 1))
        r = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(video),
                            "-frames:v", "1", "-vf", "scale=432:-2", "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
                           capture_output=True, timeout=60)
        if r.returncode == 0 and r.stdout:
            out.append(base64.b64encode(r.stdout).decode())
    return out


def _coerce(key: str, v: str):
    if v in ("true", "false"):
        return v == "true"
    if key in ("music_volume", "sfx_volume"):
        return float(v)
    if key == "words_per_caption":
        return int(v)
    return v


def doctor(job, clip_id: int) -> dict:
    if not has_ai():
        raise NoKey("The Edit Doctor watches the clip with Claude. " + llm.NO_AI_MSG)
    data, words, clip = _job_ctx(job, clip_id)
    if not clip.get("file"):
        raise ValueError("Render this clip first, then the Edit Doctor can watch it.")
    s = data["settings"]
    video = job.dir / clip["file"]
    dur = float(clip.get("rendered_seconds") or (clip["end"] - clip["start"]))
    frames = _frames(video, dur)
    cur = {k: s.get(k) for k in DOCTOR_KEYS}
    opts = "\n".join(f"- {k}: {', '.join(v)}" for k, v in DOCTOR_KEYS.items())
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": f}} for f in frames]
    content.append({"type": "text", "text":
                    f"These are {len(frames)} frames from a rendered {dur:.0f}s vertical clip (start → end).\n"
                    f"Hook on screen: {clip.get('title')}\nSFX used: {[c.get('kind') for c in clip.get('sfx_used') or []]}\n"
                    f"Music: {clip.get('music_used') or 'none'}\nCurrent edit settings: {json.dumps(cur)}\n"
                    f"Allowed values:\n{opts}\n\nWhat is said:\n{_clip_text(words, clip)}\n\n"
                    "Review it like a top short-form editor. score 1-100 for retention potential. good/fix: short "
                    "bullet points (fix = concrete, most important first). changes: only settings worth changing, "
                    "value must be one of the allowed values. better_hook: a stronger on-screen hook (max 8 words), "
                    "or the current one if it is already great."})
    out = _ask("You are a brutally honest short-form video editor who reviews clips before they get posted. "
               "Judge the hook, caption readability and placement, framing (faces visible and centred), pacing, "
               "sound design and whether the clip pays off.", content, DOCTOR_SCHEMA, effort="medium")
    changes = []
    for c in out["changes"]:
        if c["value"] in DOCTOR_KEYS.get(c["key"], []):
            changes.append({**c, "value": _coerce(c["key"], c["value"]), "current": cur.get(c["key"])})
    return {**out, "changes": changes, "frames": len(frames)}


# ------------------------------------------------------------- Trend Scout ----

TREND_SCHEMA = _obj({
    "summary": S,
    "patterns": _arr(_obj({"name": S, "formula": S, "examples": _arr(S), "why": S})),
    "hook_templates": _arr(S),
    "best_length": S,
    "topics": _arr(S),
    "ideas": _arr(S),
})


def _trend_offline(items: list[dict]) -> dict:
    durs = [it["duration"] for it in items if it.get("duration")]
    top = sorted(items, key=lambda x: x.get("outlier") or 0, reverse=True)[:8]
    words = Counter(w for it in items for w in re.findall(r"[a-z']{4,}", (it.get("title") or "").lower())
                    if w not in {"this", "that", "with", "your", "what", "from", "shorts", "have", "they", "just"})
    q = sum(1 for it in items if "?" in (it.get("title") or ""))
    return {"summary": f"{len(items)} posts. {q} titles are questions. Top words: "
                       + ", ".join(w for w, _ in words.most_common(8)) + ".",
            "patterns": [{"name": "Top outliers", "formula": "Look at what these did differently",
                          "examples": [it.get("title") or "" for it in top], "why": "They beat the batch's median views the most."}],
            "hook_templates": [], "best_length": f"{statistics.median(durs):.0f}s median" if durs else "unknown",
            "topics": [w for w, _ in words.most_common(12)], "ideas": [], "offline": True}


def trends(items: list[dict], niche: str = "") -> dict:
    items = [it for it in items if it.get("title")][:80]
    if not items:
        raise ValueError("Search for posts or save some to your board first.")
    lines = "\n".join(f"- {it.get('title')} | {it.get('channel') or ''} | {it.get('views') or '?'} views | "
                      f"{(it.get('outlier') or 0)}x median | {round(it.get('duration') or 0)}s | {it.get('platform')}"
                      for it in items)
    try:
        out = _ask(
            "You analyse what short-form content is working in a niche so a clipper can copy the winning formats. "
            "Outliers (several times the median views) matter most. Be concrete: formulas someone can reuse today.",
            f"Niche: {niche or 'mixed'}\nPosts (title | channel | views | outlier | length | platform):\n{lines}\n\n"
            "Give: a 2-sentence summary; 3-6 patterns (name, reusable formula with [blanks], 1-3 example titles from "
            "the list, why it works); 8 hook templates with [blanks]; the best clip length; hot topics; and 5 "
            "concrete clip ideas the clipper can go find in long videos.", TREND_SCHEMA, effort="medium")
        return {**out, "offline": False}
    except NoKey:
        return _trend_offline(items)


# -------------------------------------------------------- Campaign Matcher ----

_GENERIC = set("""your you with that this from have will what when they them their there about just like make more
most only over some than then very into also been were here much many such even back best full free never price
video videos clip clips clipping clipper clippers campaign campaigns content creator creators create social media
viral views view post posts page pages short shorts reels tiktok youtube instagram earn money paid per own get new
app apps official program reward rewards brand people every daily first need want know good great""".split())

MATCH_SCHEMA = _obj({"matches": _arr(_obj({"id": S, "fit": I, "why": S, "angle": S}))})


def campaigns(job, camps: list[dict]) -> dict:
    data, words, _ = _job_ctx(job)
    text = " ".join(w["word"].strip() for w in words)[:7000]
    camps = [c for c in camps if c.get("status") in (None, "active", "ACTIVE", "live")][:60] or camps[:60]
    if not camps:
        raise ValueError("Scan campaigns in Whop Scout first.")
    lines = "\n".join(f"{c['id']} | {c.get('name')} by {c.get('org')} | ${c.get('cpm') or '?'}/1K views | "
                      f"{', '.join(c.get('categories') or [])} | {', '.join(c.get('platforms') or [])} | "
                      f"{(c.get('description') or '')[:220]}" for c in camps)
    try:
        out = _ask(
            "You match a long video to clipping campaigns (brands/creators who pay clippers per view). A campaign "
            "fits when the video is that creator's content or is clearly on-brand for what the campaign asks for. "
            "Most campaigns only accept their own creator's content: don't match those unless it is the same creator. "
            "Be strict; an empty list is fine.",
            f"Video title: {data.get('title')}\nTranscript start:\n{text}\n\nCampaigns (id | name | pay | categories "
            f"| platforms | description):\n{lines}\n\nReturn up to 6 matches, best first. fit 1-100. angle = which "
            "kind of clips from this video to post for it.", MATCH_SCHEMA, effort="medium")
        by = {c["id"]: c for c in camps}
        res = [{**m, "name": by[m["id"]].get("name"), "org": by[m["id"]].get("org"), "cpm": by[m["id"]].get("cpm"),
                "url": by[m["id"]].get("url")} for m in out["matches"] if m["id"] in by]
        return {"matches": res, "offline": False}
    except NoKey:
        low = set(re.findall(r"[a-z]{4,}", (str(data.get("title")) + " " + text).lower()))
        scored = []
        for c in camps:
            keys = set(re.findall(r"[a-z]{4,}", f"{c.get('name')} {c.get('org')} {' '.join(c.get('categories') or [])}".lower()))
            hit = [k for k in keys - _GENERIC if k in low]
            if len(hit) >= 2:
                scored.append({"id": c["id"], "fit": min(90, 30 + 15 * len(hit)), "why": "Shares words: " + ", ".join(hit[:5]),
                               "angle": "", "name": c.get("name"), "org": c.get("org"), "cpm": c.get("cpm"), "url": c.get("url")})
        return {"matches": sorted(scored, key=lambda m: -m["fit"])[:6], "offline": True}


# ------------------------------------------------------------- Clip Coach ----

COACH = """You are Clip Coach, a friendly expert inside Clipper, an app that turns long videos into short clips for
TikTok, YouTube Shorts and Instagram Reels, mostly for paid clipping campaigns (Whop / Content Rewards pay per 1K views).
Clipper's tabs: Clip Engine (paste a link -> AI picks moments -> renders with captions, hook, zoom, jump cuts, SFX,
music; can export to CapCut), Format Copier (copy the editing format of example videos), Inspiration (find outlier
shorts by hashtag/creator), Sounds (SFX + music library), AI Helpers (hooks, post captions, Edit Doctor, Trend Scout,
Campaign Matcher, Moment Hunter), Whop Scout (rank campaigns), Live (clip a live stream), Analytics.
Give short, practical answers (bullets are fine). Never encourage view botting, fake engagement, reposting content a
campaign doesn't allow, or breaking platform rules."""


def coach(history: list[dict]) -> dict:
    if not has_ai():
        raise NoKey("Clip Coach talks to Claude. " + llm.NO_AI_MSG)
    msgs = [{"role": m["role"], "content": str(m["content"])[:6000]} for m in history[-16:]
            if m.get("role") in ("user", "assistant") and m.get("content")]
    if not msgs or msgs[-1]["role"] != "user":
        raise ValueError("Ask something first.")
    return {"reply": _ask(COACH, msgs, None, effort="low", max_tokens=3000)}
