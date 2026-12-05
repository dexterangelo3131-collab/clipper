"""Emoji pops: a big colour emoji that pops on screen with an impact sound effect (meme / brainrot edit style).

Emoji are drawn from Windows' own colour emoji font (Segoe UI Emoji) into cached PNGs, so nothing is downloaded.
"""
from __future__ import annotations

from pathlib import Path

from .config import ROOT

CACHE = ROOT / "emoji"
FONT = Path(r"C:\Windows\Fonts\seguiemj.ttf")
EMOJI = {"meme": "😂", "brainrot": "💀", "boom": "🤯", "cash": "💰", "fail": "😬", "laugh": "🤣",
         "scratch": "😳", "riser": "👀", "glitch": "⚡", "ding": "💡", "pop": "✨", "click": "👉"}
IMPACT = {"meme", "brainrot", "boom", "cash", "fail", "laugh", "scratch"}
SIZE = 300
SHOW = 0.85  # seconds on screen


def emoji_png(ch: str) -> Path | None:
    out = CACHE / f"{'-'.join(f'{ord(c):x}' for c in ch)}_{SIZE}.png"
    if out.exists():
        return out
    if not FONT.exists():
        return None
    from PIL import Image, ImageDraw, ImageFont

    CACHE.mkdir(exist_ok=True)
    font = ImageFont.truetype(str(FONT), int(SIZE * 0.68))
    im = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((SIZE / 2, SIZE / 2), ch, font=font, embedded_color=True, anchor="mm")
    im.save(out)
    return out


def enabled(settings: dict) -> str:
    """'off' | 'impact' | 'all'. 'auto' turns on for heavy / brainrot sound-effect density."""
    mode = settings.get("emoji_pops", "auto")
    if mode == "auto":
        return "impact" if settings.get("sfx_density") in ("heavy", "brainrot") else "off"
    return mode if mode in ("off", "impact", "all") else "off"


def pops(cues: list[dict], settings: dict, duration: float) -> list[dict]:
    """[{t, png, x, y}] for the cues that get an emoji (timeline = rendered clip)."""
    mode = enabled(settings)
    if mode == "off":
        return []
    out, last = [], -9.0
    for c in cues:
        kind, t = c.get("kind"), float(c["t"])
        if kind not in EMOJI or (mode == "impact" and kind not in IMPACT):
            continue
        if t < 0.3 or t > duration - 0.4 or t - last < 1.2:
            continue
        png = emoji_png(EMOJI[kind])
        if png:
            side = len(out) % 2  # alternate left / right so they don't stack
            out.append({"t": t, "png": str(png), "x": 120 if side == 0 else 1080 - SIZE - 120, "y": 470})
            last = t
    return out
