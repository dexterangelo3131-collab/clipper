"""Animated word-by-word captions as an ASS subtitle file (burned in by ffmpeg).

Caption presets copy the common short-form looks; the hook title has its own styles.
All times passed in are clip-relative (or absolute with clip_start)."""
from __future__ import annotations

import re
from pathlib import Path

# ASS colours are &HAABBGGRR
WHITE, YELLOW, GREEN, BLACK = "&H00FFFFFF", "&H0000E5FF", "&H0055FF55", "&H00000000"
RED = "&H003C3CFF"
COLORS = {"yellow": YELLOW, "green": GREEN, "red": RED, "cyan": "&H00FFE000",
          "orange": "&H00008CFF", "purple": "&H00FF5AB4", "white": WHITE}
POSITIONS = {"upper": 560, "center": 960, "lower": 1290, "bottom": 1520}

# preset: font, size, default highlight, pop scale (0 = none), outline, shadow, extras
PRESETS = {
    "pop":     {"font": "Arial Black", "size": 92, "color": "yellow", "pop": 115, "outline": 7, "shadow": 3},
    "bold":    {"font": "Arial Black", "size": 106, "color": "green", "pop": 125, "outline": 9, "shadow": 0, "emph": True},
    "beast":   {"font": "Impact", "size": 122, "color": "yellow", "pop": 132, "outline": 10, "shadow": 4,
                "cycle": ["yellow", "green", "red"], "wiggle": True, "emph": True},
    "karaoke": {"font": "Arial Black", "size": 86, "color": "yellow", "pop": 0, "outline": 6, "shadow": 2, "karaoke": True},
    "boxed":   {"font": "Arial Black", "size": 80, "color": "yellow", "pop": 108, "outline": 0, "shadow": 0, "box": True},
    "minimal": {"font": "Segoe UI Semibold", "size": 68, "color": "white", "pop": 0, "outline": 4, "shadow": 1, "upper": False},
    "clean":   {"font": "Arial", "size": 80, "color": "green", "pop": 0, "outline": 6, "shadow": 2},
}
PRESET_LABELS = {
    "pop": "Pop – yellow word bounce", "bold": "Bold – big green pop (Hormozi style)",
    "beast": "Beast – Impact, colour cycle + wiggle", "karaoke": "Karaoke – words fill in as they're said",
    "boxed": "Boxed – text on a black box", "minimal": "Minimal – small, clean, sentence case",
    "clean": "Clean – green highlight, no bounce", "none": "No captions",
}
TITLE_STYLES = {"box": "White box", "tag": "Yellow tag", "outline": "Big outlined text", "none": "No title"}
_EMPH = re.compile(r"(\$|\d|%|\b(never|always|insane|crazy|million|billion|money|secret|worst|best|free|now|"
                   r"nobody|everyone|literally|actually|truth|rich|broke)\b)", re.I)


def _ts(t: float) -> str:
    t = max(t, 0)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _clean(word: str, upper: bool) -> str:
    w = word.replace("{", "").replace("}", "").replace("\\", "").strip()
    return w.upper() if upper else w


def _chunks(words: list[dict], per: int) -> list[list[dict]]:
    out, cur = [], []
    for w in words:
        cur.append(w)
        ends_sentence = re.search(r"[.!?,]$", w["word"].strip())
        too_long = cur[-1]["end"] - cur[0]["start"] > 1.4
        if len(cur) >= per or ends_sentence or too_long:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def _wrap_title(title: str, max_chars: int = 18) -> str:
    lines, cur = [], ""
    for word in title.split():
        if cur and len(cur) + 1 + len(word) > max_chars:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    if cur:
        lines.append(cur)
    return r"\N".join(lines[:3])


def _join(parts: list[str]) -> str:
    line = " ".join(parts)
    return re.sub(r" (?=(\{[^}]*\})?[,.!?%'\-])", "", line)   # "30 ,000" -> "30,000"


def build_ass(words: list[dict], clip_start: float, clip_end: float, out: Path,
              style: str = "pop", upper: bool | None = True, per: int = 3, title: str | None = None,
              color: str | None = None, position: str = "lower", title_style: str = "box",
              title_seconds: float = 4.0) -> None:
    pr = PRESETS.get(style, PRESETS["pop"])
    active = COLORS.get(color or pr["color"], COLORS[pr["color"]])
    if style == "minimal" and not color:
        active = WHITE
    upper = pr.get("upper", True) if upper is None else (upper and pr.get("upper", True))
    y = POSITIONS.get(position, POSITIONS["lower"])
    border = 3 if pr.get("box") else 1
    back = "&H30000000" if pr.get("box") else "&H80000000"
    outline_col = "&H30000000" if pr.get("box") else BLACK
    title_line = {
        "box": f"Style: Title,Arial Black,78,{BLACK},{WHITE},{WHITE},&H00FFFFFF,-1,0,0,0,100,100,0,0,3,18,0,8,80,80,230,1",
        "tag": f"Style: Title,Arial Black,78,{BLACK},{WHITE},{YELLOW},&H0000E5FF,-1,0,0,0,100,100,0,0,3,18,0,8,80,80,230,1",
        "outline": f"Style: Title,Impact,104,{WHITE},{WHITE},{BLACK},&H80000000,0,0,0,0,100,100,1,0,1,9,4,8,70,70,220,1",
    }.get(title_style, "")
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{pr['font']},{pr['size']},{WHITE},{WHITE},{outline_col},{back},-1,0,0,0,100,100,0,0,{border},{pr['outline'] if not pr.get('box') else 14},{pr['shadow']},5,60,60,0,1
{title_line}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    dur = clip_end - clip_start
    if title and title_line:
        t = _clean(title, True)
        wrap = 16 if title_style == "outline" else 18
        events.append(f"Dialogue: 1,{_ts(0)},{_ts(min(dur, title_seconds))},Title,,0,0,0,,"
                      r"{\fad(150,250)}" + _wrap_title(t, wrap))

    clip_words = [w for w in words if w["end"] > clip_start and w["start"] < clip_end]
    if style != "none" and clip_words:
        pos = r"{\pos(540," + str(y) + ")}"
        chunks = _chunks(clip_words, per)
        cycle = [COLORS[c] for c in pr.get("cycle", [])]
        for ci, chunk in enumerate(chunks):
            chunk_end = chunks[ci + 1][0]["start"] if ci + 1 < len(chunks) else chunk[-1]["end"] + 0.3
            chunk_end = min(chunk_end, chunk[-1]["end"] + 0.6)
            hi = cycle[ci % len(cycle)] if cycle else active
            if pr.get("karaoke"):
                # one event per chunk; each word fills with the highlight colour as it's spoken
                parts = []
                for wi, w in enumerate(chunk):
                    nxt = chunk[wi + 1]["start"] if wi + 1 < len(chunk) else w["end"]
                    cs = max(1, int(round((nxt - w["start"]) * 100)))
                    parts.append(r"{\kf" + str(cs) + "}" + _clean(w["word"], upper))
                txt = r"{\1c" + hi + r"\2c" + WHITE + "}" + _join(parts)
                events.append(f"Dialogue: 0,{_ts(chunk[0]['start'] - clip_start)},{_ts(chunk_end - clip_start)},Cap,,0,0,0,,{pos}{txt}")
                continue
            for wi, w in enumerate(chunk):
                st = w["start"] - clip_start
                en = (chunk[wi + 1]["start"] if wi + 1 < len(chunk) else chunk_end) - clip_start
                if en <= st:
                    continue
                parts = []
                for k, x in enumerate(chunk):
                    txt = _clean(x["word"], upper)
                    if k == wi:
                        scale = pr["pop"]
                        col = hi
                        if pr.get("emph") and _EMPH.search(x["word"]):
                            scale = int((scale or 100) * 1.12)
                            col = RED if col != RED else YELLOW
                        anim = (r"\fscx" + str(scale) + r"\fscy" + str(scale) + r"\t(0,90,\fscx100\fscy100)") if scale else ""
                        if pr.get("wiggle"):
                            anim += r"\frz" + ("-4" if (ci + wi) % 2 else "4") + r"\t(0,120,\frz0)"
                        parts.append(r"{\c" + col + anim + "}" + txt + r"{\c" + WHITE + r"\fscx100\fscy100\frz0}")
                    else:
                        parts.append(txt)
                events.append(f"Dialogue: 0,{_ts(st)},{_ts(en)},Cap,,0,0,0,,{pos}" + _join(parts))
    out.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
