"""Submission kits: everything needed to post a clip for a campaign, prepared but never sent.

For each rendered clip of a job that is linked to a campaign we write a post caption and
hashtags per platform. You post the clip from your own accounts and paste the link into the
campaign page yourself (Clipper only opens that page for you).
"""
from __future__ import annotations

import re

from . import llm
from .moments import has_ai
from .transcribe import all_words

KIT_SCHEMA = {
    "type": "object",
    "properties": {
        "kits": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "caption": {"type": "string", "description": "post description, 1-2 short sentences, curiosity-driven"},
                    "hashtags": {"type": "array", "items": {"type": "string"}, "description": "3-5 hashtags without #"},
                    "youtube_title": {"type": "string", "description": "max 90 chars, for YouTube Shorts"},
                },
                "required": ["id", "caption", "hashtags", "youtube_title"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["kits"],
    "additionalProperties": False,
}


def _clip_text(words: list[dict], m: dict) -> str:
    return " ".join(w["word"] for w in words if m["start"] <= w["start"] < m["end"])[:1200]


def build_kits(job_data: dict, transcript: dict, campaign: dict | None, details: dict | None,
               style_profile: dict | None = None) -> list[dict]:
    words = all_words(transcript)
    clips = [m for m in job_data.get("moments", []) if m.get("file")]
    if not clips:
        return []
    kits = None
    if has_ai():
        try:
            kits = _kits_claude(clips, words, campaign, details, style_profile, job_data.get("settings", {}))
        except Exception:
            kits = None
    if kits is None:
        kits = _kits_offline(clips, campaign, style_profile)
    by_id = {k["id"]: k for k in kits}
    out = []
    for m in clips:
        k = by_id.get(m["id"]) or _kits_offline([m], campaign, style_profile)[0]
        tags = [t.lstrip("#").replace(" ", "") for t in k["hashtags"] if t.strip()][:5]
        out.append({"id": m["id"], "title": m.get("title"), "file": m["file"], "caption": k["caption"].strip(),
                    "hashtags": tags, "youtube_title": k.get("youtube_title") or m.get("title"),
                    "platforms": (campaign or {}).get("platforms") or ["tiktok", "instagram", "youtube"],
                    "post_text": k["caption"].strip() + "\n\n" + " ".join("#" + t for t in tags)})
    return out


def _kits_claude(clips, words, campaign, details, profile, settings) -> list[dict]:
    ctx = []
    if campaign:
        ctx.append(f"Campaign: {campaign.get('name')} by {campaign.get('org')}. {campaign.get('description') or ''}")
    if details and not details.get("locked"):
        ctx.append("Campaign rules and requirements (follow them exactly, e.g. required tags or mentions):\n"
                   + details.get("text", "")[:4000])
    if profile:
        ctx.append("Post style that works in this niche: " + (profile.get("post_caption_template") or "")
                   + " Hashtags seen: " + " ".join(profile.get("hashtags") or []))
    clip_lines = "\n".join(f"Clip {m['id']}: hook title \"{m.get('title')}\". Says: {_clip_text(words, m)}" for m in clips)
    return llm.ask(
        "You write short-form post captions for clippers. Captions are short, natural, curiosity-driven, "
        "never clickbait lies, no emojis unless they fit naturally. If the campaign rules require a mention, "
        "tag, link or disclosure, include it in every caption.",
        "\n\n".join(ctx) + f"\n\nWrite a post kit for each clip:\n{clip_lines}",
        KIT_SCHEMA, effort="low", model=settings.get("claude_model"))["kits"]


def _kits_offline(clips, campaign, profile) -> list[dict]:
    base = [h.lstrip("#") for h in (profile or {}).get("hashtags") or []]
    if campaign:
        org = re.sub(r"[^A-Za-z0-9]", "", (campaign.get("org") or ""))
        if org:
            base.append(org.lower())
    base += ["fyp", "viral", "clips"]
    seen, tags = set(), []
    for t in base:
        if t.lower() not in seen:
            seen.add(t.lower())
            tags.append(t)
    return [{"id": m["id"], "caption": (m.get("title") or "Wait for it").rstrip("."),
             "hashtags": tags[:5], "youtube_title": m.get("title") or "Clip"} for m in clips]
