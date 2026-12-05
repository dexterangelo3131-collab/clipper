"""Paths, tool discovery and user settings for ClipperApp."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT / "workspace"
SETTINGS_FILE = ROOT / "settings.json"
EXPORT_DIR = Path.home() / "Videos" / "Clipper Exports"

DEFAULT_SETTINGS = {
    "whisper_model": "base",        # tiny / base / small / medium
    "language": None,               # None = auto-detect, or "en", "tl", ...
    "num_clips": 6,
    "min_seconds": 20,
    "max_seconds": 60,
    "layout": "auto",               # auto | track | split | fit | center
    "caption_style": "pop",         # pop | clean | none
    "caption_uppercase": True,
    "caption_color": "yellow",      # yellow green red cyan orange purple white
    "caption_position": "lower",    # upper center lower bottom
    "words_per_caption": 3,
    "show_title": True,             # hook headline at the top of the clip
    "title_style": "box",           # box | tag | outline | none
    "title_seconds": 4.0,           # how long the hook title stays up
    "sfx": True,                    # whoosh on the hook + accents
    "sfx_volume": 0.5,              # SFX level relative to the voice
    "sfx_density": "normal",        # light | normal | heavy | brainrot
    "music": True,                  # background music when the music library has tracks
    "music_mood": "auto",           # auto | hype | chill | sad | suspense | funny | motivational | phonk | epic
    "music_volume": 0.12,           # music level before ducking under the voice
    "jumpcut": "off",               # off | natural | tight  (removes pauses)
    "zoom": "subtle",               # off | subtle | punchy | crazy  (punch-ins on sentence changes + impacts)
    "flash": False,                 # white flash on transitions / impacts
    "broll": "off",                 # off | light | normal | heavy: cut away to matching B-roll library shots
    "broll_seconds": 1.6,           # length of each B-roll cutaway
    "progress_bar": False,         # thin bar along the bottom
    "emoji_pops": "auto",           # auto (on for heavy/brainrot SFX) | off | impact | all
    "daily_goal": 5,                # clips to post per day (Today tab)
    "auto_every_hours": 3,          # Auto-Clipper: how often to check watched channels
    "transition": "off",            # off | cut | flash | whip | blur | glitch | fade  (copied from a reference)
    "transition_rate": 0,           # transitions per minute to aim for (0 = every sentence change)
    "transition_sfx": True,         # a sound on every transition, like the reference
    "transition_sfx_kind": "whoosh",
    "grade": None,                  # colour look copied from reference videos (Style Lab)
    "grade_strength": 0.7,          # 0 = original colours, 1 = full match
    "progress_color": "yellow",
    "capcut_export": False,         # also write an editable CapCut project per clip
    "style_notes": "",              # free text: what kind of moments to look for
    "claude_model": "claude-opus-5-5",
}


def load_env_file() -> None:
    """Load KEY=VALUE lines from ClipperApp/.env into the environment (if present)."""
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def load_settings() -> dict:
    s = dict(DEFAULT_SETTINGS)
    if SETTINGS_FILE.exists():
        try:
            s.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            pass
    return s


def save_settings(s: dict) -> dict:
    merged = load_settings()
    merged.update({k: v for k, v in s.items() if k in DEFAULT_SETTINGS})
    SETTINGS_FILE.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    return merged


def _find_tool(name: str) -> str:
    own = ROOT / "ffmpeg" / "bin" / f"{name}.exe"        # the installer's fallback download
    if own.exists():
        return str(own)
    found = shutil.which(name)
    if found:
        return found
    # winget installs Gyan.FFmpeg here; PATH may not be refreshed in a window opened before the install
    la = Path(os.environ.get("LOCALAPPDATA", ""))
    link = la / "Microsoft" / "WinGet" / "Links" / f"{name}.exe"
    if link.exists():
        return str(link)
    for pkgs in (la / "Microsoft" / "WinGet" / "Packages",
                 Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "WinGet" / "Packages"):
        if pkgs.exists():
            for p in pkgs.glob(f"*FFmpeg*/**/bin/{name}.exe"):
                return str(p)
    raise RuntimeError(f"{name} (the video engine) wasn't found. Run \"Install Clipper.bat\" again to install it.")


FFMPEG = _find_tool("ffmpeg")
FFPROBE = _find_tool("ffprobe")

WORKSPACE.mkdir(exist_ok=True)
EXPORT_DIR.mkdir(parents=True, exist_ok=True)
load_env_file()
