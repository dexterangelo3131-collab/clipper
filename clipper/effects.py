"""Editing effects for a rendered clip: jump cuts, punch-in zooms, shakes, flashes, progress bar.

All times here are clip-relative seconds. Jump cuts change the timeline, so words and cues are remapped
onto the new (cut) timeline before captions, SFX and video effects are placed.
"""
from __future__ import annotations

JUMPCUT = {  # min pause that gets cut, pause left behind (s)
    "off": None, "natural": (0.6, 0.22), "tight": (0.35, 0.1),
}
ZOOM = {  # alternate zoom level, punch amount, shake px
    "off": (1.0, 0.0, 0), "subtle": (1.05, 0.05, 0), "punchy": (1.1, 0.1, 12), "crazy": (1.16, 0.16, 22),
}
IMPACT = {"boom", "meme", "brainrot", "fail", "glitch", "scratch"}
FLASHY = {"transition", "glitch", "whoosh"}
MAX_EVENTS = 40


def keep_segments(words: list[dict], dur: float, mode: str) -> list[tuple[float, float]]:
    """words: clip-relative. Returns the ranges of the clip to keep (pauses removed)."""
    cfg = JUMPCUT.get(mode or "off")
    if not cfg or not words:
        return [(0.0, dur)]
    thr, leave = cfg
    segs, cur = [], 0.0
    ws = [w for w in words if 0 <= w["start"] < dur]
    if ws and ws[0]["start"] > thr:              # dead air before the first word
        cur = max(0.0, ws[0]["start"] - leave)
    for a, b in zip(ws, ws[1:]):
        gap = b["start"] - a["end"]
        if gap > thr:
            cut_from = a["end"] + leave / 2
            cut_to = b["start"] - leave / 2
            if cut_from - cur > 0.15:
                segs.append((round(cur, 3), round(cut_from, 3)))
            cur = cut_to
    tail = min(dur, (ws[-1]["end"] + 0.35) if ws else dur)
    if tail - cur > 0.15:
        segs.append((round(cur, 3), round(tail, 3)))
    return segs or [(0.0, dur)]


def remap(t: float, segs: list[tuple[float, float]]) -> float:
    """Original clip time -> time on the cut timeline (times inside a removed pause snap forward)."""
    out = 0.0
    for a, b in segs:
        if t < a:
            return out
        if t <= b:
            return out + (t - a)
        out += b - a
    return out


def new_duration(segs: list[tuple[float, float]]) -> float:
    return sum(b - a for a, b in segs)


def remap_words(words: list[dict], segs) -> list[dict]:
    return [{**w, "start": round(remap(w["start"], segs), 3), "end": round(remap(w["end"], segs), 3)} for w in words]


def select_expr(segs) -> str:
    return "+".join(f"between(t\\,{a:.3f}\\,{b:.3f})" for a, b in segs)


def _sentence_starts(words: list[dict], min_gap: float) -> list[float]:
    out, last = [], 0.0
    for prev, w in zip(words, words[1:]):
        if prev["word"].strip().endswith((".", "?", "!")) and w["start"] - last >= min_gap:
            out.append(w["start"])
            last = w["start"]
    return out


TRANSITION_TYPES = ("off", "cut", "flash", "whip", "blur", "glitch", "fade")
T_HALF = 0.12  # a transition effect spans +-0.12 s around its time


def transition_times(words: list[dict], segs: list[tuple[float, float]] | None, dur: float, rate: float) -> list[float]:
    """Where transitions go on the (cut) timeline: jump-cut joins and sentence changes, spaced to match the
    reference's transitions per minute (rate 0 = every sentence change, at least 1.5 s apart)."""
    cands = set()
    if segs and len(segs) > 1:
        acc = 0.0
        for a, b in segs[:-1]:
            acc += b - a
            cands.add(round(acc, 2))
    cands.update(round(t, 2) for t in _sentence_starts(words, 1.0))
    # phrase breaks: a word that starts after a short breath
    cands.update(round(b["start"], 2) for a, b in zip(words, words[1:]) if b["start"] - a["end"] >= 0.25)
    gap = 1.5 if not rate else min(max(60.0 / rate, 1.5), 10.0)
    out: list[float] = []
    for t in sorted(cands):
        if 0.8 <= t <= dur - 0.6 and (not out or t - out[-1] >= gap):
            out.append(t)
    if rate:
        # long talkers rarely pause: fill big holes on the word start closest to the even spacing
        starts = [w["start"] for w in words if 0.8 <= w["start"] <= dur - 0.6]
        filled, prev = [], 0.0
        for t in out + [dur]:
            while starts and t - prev > 1.8 * gap:
                want = prev + gap
                pick = min(starts, key=lambda s: abs(s - want))
                if pick <= prev + 0.8 * gap or pick >= t - 0.8 * gap:
                    break
                filled.append(round(pick, 2))
                prev = pick
            if t < dur:
                filled.append(t)
                prev = t
        out = sorted(set(filled))
    return out[:MAX_EVENTS]


def _windows(ts: list[float], half: float = T_HALF) -> str:
    return "+".join(f"between(t\\,{t - half:.2f}\\,{t + half:.2f})" for t in ts)


def video_chain(words: list[dict], cues: list[dict], settings: dict, dur: float,
                trans: list[float] | None = None) -> str:
    """ffmpeg filters (comma-joined, no labels) applied to the 1080x1920 30 fps cut timeline.
    trans: transition times; the look comes from settings['transition']."""
    zoom = settings.get("zoom", "off")
    ttype = settings.get("transition", "off") if trans else "off"
    alt, punch, shake = ZOOM.get(zoom, ZOOM["off"])
    if ttype == "whip" and zoom == "off":
        zoom, (alt, punch, shake) = "whip", (1.0, 0.0, 0)  # zoompan only for the whip punch
    parts = []
    if zoom != "off":
        z_terms, x_terms, y_terms = ["1"], [], []
        if alt > 1.0:
            # alternate between wide and close on sentence changes = the "jump cut" look on a single camera
            starts = _sentence_starts(words, 2.4)[:MAX_EVENTS]
            sign = 1
            for t in starts:
                z_terms.append(f"{sign * (alt - 1):.3f}*gte(it\\,{t:.2f})")
                sign = -sign
        if ttype == "whip":  # whip pan: a fast punch-in that snaps back across the cut
            for t in trans:
                z_terms.append(f"0.14*max(0\\,1-abs(it-{t:.2f})/{T_HALF * 1.5:.2f})")
        hits = [c["t"] for c in cues if c["kind"] in IMPACT and c["t"] > 0.3][:MAX_EVENTS // 2]
        for t in hits:
            z_terms.append(f"{punch:.3f}*max(0\\,1-(it-{t:.2f})/0.35)*gte(it\\,{t:.2f})")
            if shake:
                x_terms.append(f"{shake}*sin(it*93)*between(it\\,{t:.2f}\\,{t + 0.32:.2f})")
                y_terms.append(f"{shake * 0.7:.0f}*cos(it*71)*between(it\\,{t:.2f}\\,{t + 0.32:.2f})")
        # keep a little zoom headroom while shaking so the frame never shows edges
        z = "+".join(z_terms)
        if shake and hits:
            z = f"max({z}\\,1+{shake / 540 + 0.02:.3f}*({'+'.join(f'between(it\\,{t:.2f}\\,{t + 0.32:.2f})' for t in hits)}))"
        x = "iw/2-(iw/zoom/2)" + ("+" + "+".join(x_terms) if x_terms else "")
        y = "ih/2-(ih/zoom/2)" + ("+" + "+".join(y_terms) if y_terms else "")
        parts.append(f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s=1080x1920:fps=30")
    bright = []
    if settings.get("flash"):
        fl = [c["t"] for c in cues if (c["kind"] in FLASHY and c["t"] > 0.3) or c["kind"] in ("boom", "glitch")][:MAX_EVENTS // 2]
        bright += [f"0.45*max(0\\,1-(t-{t:.2f})/0.14)*gte(t\\,{t:.2f})" for t in fl]
    if ttype == "flash":    # white flash that fades out over ~0.3 s (overexposure transition)
        bright += [f"0.7*max(0\\,1-abs(t-{t:.2f})/0.3)" for t in trans]
    elif ttype == "fade":   # quick dip through black
        bright += [f"-0.9*max(0\\,1-abs(t-{t:.2f})/0.18)" for t in trans]
    if bright:
        parts.append(f"eq=brightness='{'+'.join(bright)}':eval=frame")
    if ttype == "whip":     # horizontal motion streaks
        parts.append(f"gblur=sigma=28:sigmaV=0.6:enable='{_windows(trans)}'")
    elif ttype == "blur":
        parts.append(f"gblur=sigma=22:enable='{_windows(trans)}'")
    elif ttype == "glitch":
        parts.append(f"rgbashift=rh=-16:bh=16:gv=6:enable='{_windows(trans, 0.09)}'")
    return ",".join(parts)
