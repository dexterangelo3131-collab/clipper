"""Colour grade: measure a reference video's look and make any clip match it.

A "look" is the colour statistics of a video: per-channel mean and spread (RGB), saturation, warmth and the
black / white points. To copy a look we sample the source clip the same way and build a per-channel linear
transfer (Reinhard-style: shift the mean, scale the spread), apply it to the sampled pixels in numpy, and fix
whatever saturation gap is left with eq. The result is one lutrgb (+ eq) filter for the render graph.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from .config import FFMPEG

MAX_LUMA_MOVE = 35  # most the average brightness may move (0-255)
S = 128  # frames are squashed to S x S: colour statistics don't care about the aspect ratio


def _pixels(src: Path, start: float, end: float, n: int, vf: str = "", cwd: Path | None = None) -> np.ndarray:
    """cwd: where vf's relative files live (the face-track crop path sits in the clip's work folder)."""
    dur = max(end - start, 0.1)
    chain = (vf + "," if vf else "") + f"fps={max(n / dur, 0.05):.4f},scale={S}:{S}"
    out = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}", "-to", f"{end:.3f}",
                          "-i", str(src), "-an", "-vf", chain, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, cwd=cwd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    size = S * S * 3
    frames = [np.frombuffer(out[i:i + size], np.uint8).reshape(-1, 3) for i in range(0, len(out) - size + 1, size)]
    # black frames and white flash frames are transitions, not the grade
    keep = [f for f in frames if 12 < float(f.mean()) < 235] or frames
    return np.concatenate(keep).astype(np.float32) if keep else np.zeros((0, 3), np.float32)


def _sat(px: np.ndarray) -> float:
    mx, mn = px.max(axis=-1), px.min(axis=-1)
    return float(np.mean((mx - mn) / np.maximum(mx, 1.0)))


LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)


def _cast(px: np.ndarray) -> list[float]:
    """Colour cast measured on near-neutral pixels only (pavement, walls, sky, white shirts), so a red
    jersey or green grass in the shot doesn't read as a 'warm' or 'green' grade. [R-G, B-G]."""
    mx, mn = px.max(axis=-1), px.min(axis=-1)
    y = px @ LUMA
    neutral = ((mx - mn) / np.maximum(mx, 1.0) < 0.12) & (y > 35) & (y < 240)
    if neutral.sum() < 300:
        return [0.0, 0.0]
    n = px[neutral]
    return [round(float((n[:, 0] - n[:, 1]).mean()), 2), round(float((n[:, 2] - n[:, 1]).mean()), 2)]


def _stats(px: np.ndarray) -> dict:
    y = px @ LUMA
    cast = _cast(px)
    return {
        "mean": [round(float(v), 2) for v in px.mean(axis=0)],
        "std": [round(float(v), 2) for v in px.std(axis=0)],
        "luma": round(float(y.mean()), 2),
        "contrast": round(float(y.std()), 2),
        "black": round(float(np.percentile(y, 3)), 2),
        "white": round(float(np.percentile(y, 97)), 2),
        "sat": round(_sat(px), 4),
        "cast": cast,
        "warmth": round(cast[0] - cast[1], 2),
    }


def sample_look(src: Path, start: float, end: float, n: int = 12, vf: str = "") -> dict | None:
    px = _pixels(src, start, end, n, vf)
    return _stats(px) if len(px) >= 100 else None


def describe(look: dict | None) -> str:
    if not look:
        return ""
    w = ["bright" if look["luma"] > 140 else "dark" if look["luma"] < 85 else "normal exposure",
         "punchy contrast" if look["contrast"] > 62 else "soft contrast" if look["contrast"] < 42 else "medium contrast",
         "very saturated" if look["sat"] > 0.42 else "muted colours" if look["sat"] < 0.22 else "natural saturation",
         "warm / orange" if look["warmth"] > 14 else "cool / blue" if look["warmth"] < -8 else "neutral white balance"]
    if look["black"] > 28:
        w.append("lifted (faded) blacks")
    return ", ".join(w)


def capcut_values(look: dict | None) -> dict:
    """Rough CapCut Adjust sliders (-50..50) that move typical phone footage towards this look."""
    if not look:
        return {}
    base = {"luma": 118, "contrast": 52, "sat": 0.3, "warmth": 6, "black": 14}

    def c(v):
        return int(np.clip(round(v), -50, 50))
    return {"brightness": c((look["luma"] - base["luma"]) * 0.6),
            "contrast": c((look["contrast"] - base["contrast"]) * 1.2),
            "saturation": c((look["sat"] - base["sat"]) * 150),
            "temperature": c((look["warmth"] - base["warmth"]) * 1.5),
            "shadows": c((look["black"] - base["black"]) * 1.2)}


def average(looks: list[dict | None]) -> dict | None:
    looks = [lk for lk in looks if lk]
    if not looks:
        return None
    out: dict = {k: round(float(np.median([lk[k] for lk in looks])), 4 if k == "sat" else 2)
                 for k in ("luma", "contrast", "black", "white", "sat", "warmth")}
    for k in ("mean", "std"):
        out[k] = [round(float(np.median([lk[k][i] for lk in looks])), 2) for i in range(3)]
    out["cast"] = [round(float(np.median([lk.get("cast", [0, 0])[i] for lk in looks])), 2) for i in range(2)]
    return out


def _curve(src: dict, tgt: dict, strength: float) -> tuple[list[float], list[float], list[float]]:
    """Tone: a 3-point curve on luma (black point, mid, white point) applied equally to every channel, so
    subject colours don't skew it. White balance: shift R and B against G by the neutral-pixel cast gap.
    Returns source points, target points, per-channel offsets."""
    def lerp(a, b, cap):  # a grade nudges footage towards the look; huge moves wash it out or crush it
        return float(a) + float(np.clip((float(b) - float(a)) * strength, -cap, cap))
    xs = [float(src["black"]), float(src["luma"]), float(src["white"])]
    ys = [lerp(src["black"], tgt["black"], 22), lerp(src["luma"], tgt["luma"], MAX_LUMA_MOVE),
          lerp(src["white"], tgt["white"], 30)]
    # keep the curve monotonic and avoid crazy slopes on very flat sources
    xs = [xs[0], max(xs[1], xs[0] + 8), max(xs[2], xs[1] + 8)]
    xs[1] = max(xs[1], xs[0] + 8)
    xs[2] = max(xs[2], xs[1] + 8)
    ys = [ys[0], max(ys[1], ys[0] + 4), max(ys[2], ys[1] + 4)]
    _limit_slopes(xs, ys)
    cs, ct = src.get("cast", [0, 0]), tgt.get("cast", [0, 0])
    dr = float(np.clip(ct[0] - cs[0], -30, 30)) * strength
    db = float(np.clip(ct[1] - cs[1], -30, 30)) * strength
    offs = [dr * 2 / 3 - db / 3, -(dr + db) / 3, db * 2 / 3 - dr / 3]  # R-G and B-G move, luma stays put
    return xs, ys, offs


MAX_SLOPE, MIN_SLOPE = 1.25, 0.6


def _limit_slopes(xs: list[float], ys: list[float]) -> None:
    """Steep curve segments stretch 8-bit compression noise into colour blotches (white walls, sky):
    keep every segment's slope in [MIN_SLOPE, MAX_SLOPE] by moving the end points, not the mid point."""
    s1 = (ys[1] - ys[0]) / (xs[1] - xs[0])
    if not MIN_SLOPE <= s1 <= MAX_SLOPE:
        ys[0] = ys[1] - float(np.clip(s1, MIN_SLOPE, MAX_SLOPE)) * (xs[1] - xs[0])
    s2 = (ys[2] - ys[1]) / (xs[2] - xs[1])
    if not MIN_SLOPE <= s2 <= MAX_SLOPE:
        ys[2] = ys[1] + float(np.clip(s2, MIN_SLOPE, MAX_SLOPE)) * (xs[2] - xs[1])


def _curve_np(px: np.ndarray, xs, ys, offs) -> np.ndarray:
    lo = ys[0] + (px - xs[0]) * (ys[1] - ys[0]) / (xs[1] - xs[0])
    hi = ys[1] + (px - xs[1]) * (ys[2] - ys[1]) / (xs[2] - xs[1])
    return np.clip(np.where(px < xs[1], lo, hi) + np.array(offs, np.float32), 0, 255)


def _curve_expr(xs, ys, off: float) -> str:
    s1 = (ys[1] - ys[0]) / (xs[1] - xs[0])
    s2 = (ys[2] - ys[1]) / (xs[2] - xs[1])
    return (f"clip(if(lt(val\\,{xs[1]:.2f})\\,{ys[0]:.2f}+(val-{xs[0]:.2f})*{s1:.4f}\\,"
            f"{ys[1]:.2f}+(val-{xs[1]:.2f})*{s2:.4f})+{off:.2f}\\,0\\,255)")


def match(src: Path, start: float, end: float, tgt: dict | None, strength: float = 0.7, vf: str = "",
          cwd: Path | None = None) -> dict:
    """Sample the source clip (after the reframe filter vf), build the grade filter. Returns
    {"vf": filter or "", "before": look, "after": predicted look}."""
    if not tgt or strength <= 0:
        return {"vf": ""}
    px = _pixels(src, start, end, 10, vf, cwd)
    if len(px) < 100:
        return {"vf": ""}
    strength = float(np.clip(strength, 0, 1))
    before = _stats(px)
    xs, ys, offs = _curve(before, tgt, strength)
    want_luma = before["luma"] + float(np.clip((tgt["luma"] - before["luma"]) * strength, -MAX_LUMA_MOVE, MAX_LUMA_MOVE))
    for _ in range(4):  # a knot at the mean doesn't land the mean exactly: nudge the mid point until it does
        after_px = _curve_np(px, xs, ys, offs)
        err = want_luma - float((after_px @ LUMA).mean())
        if abs(err) < 1.0:
            break
        ys[1] = float(np.clip(ys[1] + err * 1.3, ys[0] + 4, ys[2] - 4))
        _limit_slopes(xs, ys)
    after_px = _curve_np(px, xs, ys, offs)
    out = "lutrgb=" + ":".join(f"{ch}='{_curve_expr(xs, ys, o)}'" for ch, o in zip("rgb", offs))
    want = before["sat"] + (tgt["sat"] - before["sat"]) * strength
    now = _sat(after_px)
    # big saturation boosts turn compression noise on white walls into colour blotches: keep it gentle
    ratio = float(np.clip(want / max(now, 1e-3), 0.65, 1.35))
    if abs(ratio - 1) > 0.03:
        out += f",eq=saturation={ratio:.3f}"
        # eq saturation scales chroma around grey: apply the same to the prediction
        y = (after_px @ np.array([0.2126, 0.7152, 0.0722], np.float32))[:, None]
        after_px = np.clip(y + (after_px - y) * ratio, 0, 255)
    return {"vf": out, "before": before, "after": _stats(after_px)}
