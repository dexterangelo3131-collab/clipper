"""Turn a horizontal clip into 9:16 by following the speaker's face.

Samples frames with OpenCV, detects faces, smooths the horizontal camera path
and writes it as an ffmpeg `sendcmd` script that moves a crop window.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

import subprocess

from .config import FFMPEG, ROOT

OUT_W, OUT_H = 1080, 1920
SAMPLE_STEP = 0.25          # seconds between face samples
DET_W = 640                 # detection width (source frames are downscaled to this)
YUNET = ROOT / "models" / "face_detection_yunet_2023mar.onnx"


def _frames(src: Path, start: float, end: float, src_w: int, src_h: int):
    """Yield downscaled BGR frames at 1/SAMPLE_STEP fps in one sequential ffmpeg pass."""
    h = int(round(src_h * DET_W / src_w / 2)) * 2
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}", "-to", f"{end:.3f}",
           "-i", str(src), "-vf", f"fps={1 / SAMPLE_STEP},scale={DET_W}:{h}", "-f", "rawvideo",
           "-pix_fmt", "bgr24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    size = DET_W * h * 3
    try:
        while True:
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            yield np.frombuffer(buf, np.uint8).reshape(h, DET_W, 3)
    finally:
        p.stdout.close()
        p.wait()


def face_track(src: Path, start: float, end: float, src_w: int, src_h: int = 1080, pairs: list | None = None
               ) -> tuple[list[float], list[float | None]]:
    """Returns sample times (relative to clip start) and face centre x (source pixels) or None.
    pairs (optional list) collects, per frame with two similar-size faces, ((x, y), (x, y)) left to right."""
    times, xs = [], []
    prev = None
    det = None
    scale = src_w / DET_W
    for i, frame in enumerate(_frames(src, start, end, src_w, src_h)):
        if det is None:
            det = cv2.FaceDetectorYN.create(str(YUNET), "", (frame.shape[1], frame.shape[0]), 0.6, 0.3, 50)
        _, faces = det.detect(frame)
        cx = None
        if pairs is not None and faces is not None and len(faces) >= 2:
            big = sorted(faces, key=lambda f: f[2] * f[3], reverse=True)[:2]
            # area ratio 0.15 ~ the smaller face is at least ~40% as wide (guest sitting further back)
            if big[1][2] * big[1][3] >= 0.15 * big[0][2] * big[0][3]:
                pts = sorted(((float((f[0] + f[2] / 2) * scale), float((f[1] + f[3] / 2) * scale)) for f in big))
                pairs.append(pts)
        if faces is not None and len(faces):
            # rank by size * confidence; stick with the previous subject when it's still big enough
            cands = sorted(faces, key=lambda f: f[2] * f[3] * f[14], reverse=True)
            best = cands[0]
            if prev is not None:
                for f in cands[:3]:
                    if f[2] * f[3] > 0.5 * best[2] * best[3] and abs((f[0] + f[2] / 2) * scale - prev) < src_w * 0.12:
                        best = f
                        break
            cx = float((best[0] + best[2] / 2) * scale)
            prev = cx
        times.append(i * SAMPLE_STEP)
        xs.append(cx)
    return times, xs


def smooth_path(times: list[float], xs: list[float | None], crop_w: int, src_w: int) -> list[tuple[float, int]]:
    arr = np.array([np.nan if x is None else x for x in xs], dtype=float)
    idx = np.arange(len(arr))
    good = ~np.isnan(arr)
    if not good.any():
        return [(0.0, (src_w - crop_w) // 2)]
    arr = np.interp(idx, idx[good], arr[good])
    # median filter kills one-off false detections, then an EMA with a dead-zone
    k = 5
    padded = np.pad(arr, (k // 2, k // 2), mode="edge")
    med = np.array([np.median(padded[i:i + k]) for i in range(len(arr))])
    out, cam = [], med[0]
    dead = crop_w * 0.12
    far = 0
    for t, x in zip(times, med):
        gap = abs(x - cam)
        far = far + 1 if gap > crop_w * 0.6 else 0
        if far >= 2:            # subject is somewhere else for 0.5s: a camera cut, so jump
            cam, far = x, 0
        elif gap > dead:
            cam += (x - cam) * 0.35
        left = int(np.clip(cam - crop_w / 2, 0, src_w - crop_w))
        out.append((t, left))
    return out


def _split_vf(pairs: list, n: int, sw: int, sh: int, crop_w: int, force: bool = False) -> str | None:
    """Two people side by side for most of the clip (podcast wide shot) -> stack them: left person on top.
    Static crops at each person's median position; each half is 1080x960."""
    if not pairs or (not force and len(pairs) < 0.45 * n):
        return None
    a = np.median([p[0] for p in pairs], axis=0)
    b = np.median([p[1] for p in pairs], axis=0)
    if b[0] - a[0] < crop_w * 0.9:  # too close together: one 9:16 crop already shows both
        return None
    mid = (a[0] + b[0]) / 2
    # each crop stays on its own side of the midpoint so the other person never bleeds into the half
    room = min(mid, sw - mid)
    ch = int(min(sh * 0.85, room / 1.125)) // 2 * 2  # crop height (each half is 1080:960)
    ch = max(ch, int(sh * 0.45) // 2 * 2)
    cw = int(ch * 1.125) // 2 * 2
    if cw > sw:
        return None

    def box(p, left_side):
        x = p[0] - cw / 2
        x = min(x, mid - cw) if left_side else max(x, mid)
        x = int(np.clip(x, 0, sw - cw)) // 2 * 2
        y = int(np.clip(p[1] - ch * 0.35, 0, sh - ch)) // 2 * 2
        return f"crop={cw}:{ch}:{x}:{y},scale={OUT_W}:{OUT_H // 2}"
    return f"split[sa][sb];[sa]{box(a, True)}[st];[sb]{box(b, False)}[sbt];[st][sbt]vstack"


def plan(src: Path, start: float, end: float, info: dict, layout: str, workdir: Path) -> dict:
    """Decide the layout and return the ffmpeg video filter for this clip."""
    sw, sh = info["width"], info["height"]
    aspect = sw / sh
    if aspect <= 0.6:  # already vertical
        return {"layout": "vertical", "vf": f"scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,crop={OUT_W}:{OUT_H}"}

    crop_w = int(round(sh * 9 / 16)) // 2 * 2
    # blur at quarter resolution, then upscale: same look, ~10x cheaper on CPU
    fit_vf = (f"split[a][b];[a]scale={OUT_W // 4}:{OUT_H // 4}:force_original_aspect_ratio=increase,"
              f"crop={OUT_W // 4}:{OUT_H // 4},boxblur=8:2,eq=brightness=-0.08,scale={OUT_W}:{OUT_H}[bg];"
              f"[b]scale={OUT_W}:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2")
    center_vf = f"crop={crop_w}:{sh}:{(sw - crop_w) // 2}:0,scale={OUT_W}:{OUT_H}"

    if layout == "fit":
        return {"layout": "fit", "vf": fit_vf}
    if layout == "center":
        return {"layout": "center", "vf": center_vf}

    pairs: list = []
    times, xs = face_track(src, start, end, sw, sh, pairs if layout in ("auto", "split") else None)
    hit = sum(x is not None for x in xs) / max(len(xs), 1)
    split = _split_vf(pairs, len(xs), sw, sh, crop_w, force=layout == "split")
    if split:
        return {"layout": "split", "vf": split, "face_hit": round(hit, 2)}
    if layout == "auto" and hit < 0.35:
        return {"layout": "fit", "vf": fit_vf, "face_hit": round(hit, 2)}

    path = smooth_path(times, xs, crop_w, sw)
    cmds = workdir / "crop_path.txt"
    lines = []
    for i, (t, left) in enumerate(path):
        # interpolate between samples so the pan is smooth (every 1/15 s)
        nt, nl = path[i + 1] if i + 1 < len(path) else (t + SAMPLE_STEP, left)
        steps = max(1, int((nt - t) * 15))
        for s in range(steps):
            tt = t + (nt - t) * s / steps
            xx = int(left + (nl - left) * s / steps) // 2 * 2
            lines.append(f"{tt:.3f} crop x {xx};")
    cmds.write_text("\n".join(lines), encoding="utf-8")
    first_x = path[0][1] // 2 * 2
    vf = f"sendcmd=f={cmds.name},crop={crop_w}:{sh}:{first_x}:0,scale={OUT_W}:{OUT_H}"
    return {"layout": "track", "vf": vf, "face_hit": round(hit, 2)}
