"""Reverse-engineer how a short was edited: zoom punch-ins, shakes, flashes, sound hits, music bed, pauses.

Video: frames at 10 fps (small, grey). Between frames we estimate a similarity transform from ORB feature
matches: a sudden scale jump = punch-in zoom, rapid back-and-forth translation = shake, a brightness spike
that comes straight back = flash. Hard cuts (scene changes) are excluded.
Audio: 16 kHz mono. Energy in the gaps between words says whether there's a music bed (and how loud);
sharp energy onsets that aren't speech starts are counted as sound-effect hits.
"""
from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import cv2
import numpy as np

from .config import FFMPEG

FPS = 10
W = 270


def _gray_frames(src: Path, max_seconds: float):
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-t", f"{max_seconds:.1f}", "-i", str(src),
           "-vf", f"fps={FPS},scale={W}:-2,format=gray", "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return p


def video_motion(src: Path, width: int, height: int, max_seconds: float = 150) -> dict:
    h = int(round(height * W / width / 2)) * 2
    size = W * h
    p = _gray_frames(src, max_seconds)
    orb = cv2.ORB_create(400)
    bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
    prev = prev_kp = prev_des = None
    scales, shifts, lum, cut_at = [], [], [], []
    i = 0
    try:
        while True:
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            f = np.frombuffer(buf, np.uint8).reshape(h, W)
            lum.append(float(f.mean()))
            kp, des = orb.detectAndCompute(f, None)
            s, dx, dy, cut = 1.0, 0.0, 0.0, False
            if prev is not None:
                diff = float(np.mean(cv2.absdiff(f, prev)))
                if diff > 38:
                    cut = True
                elif des is not None and prev_des is not None and len(kp) > 12 and len(prev_kp) > 12:
                    m = bf.match(prev_des, des)
                    if len(m) >= 10:
                        a = np.float32([prev_kp[x.queryIdx].pt for x in m])
                        b = np.float32([kp[x.trainIdx].pt for x in m])
                        M, inl = cv2.estimateAffinePartial2D(a, b, method=cv2.RANSAC, ransacReprojThreshold=2.0)
                        if M is not None and inl is not None and inl.sum() >= 8:
                            s = float(np.hypot(M[0, 0], M[1, 0]))
                            dx, dy = float(M[0, 2]), float(M[1, 2])
            scales.append(s)
            shifts.append((dx, dy))
            if cut:
                cut_at.append(i)
            prev, prev_kp, prev_des = f, kp, des
            i += 1
    finally:
        p.stdout.close()
        p.wait()
    n = len(scales)
    dur = max(n / FPS, 0.1)
    cuts = set(cut_at)
    # punch-in / punch-out: a single-step scale change of 4%+ (smooth slow zooms are ~0.2%/frame)
    zooms = [k for k in range(n) if k not in cuts and abs(np.log(max(scales[k], 1e-3))) > 0.04]
    zooms = [k for j, k in enumerate(zooms) if j == 0 or k - zooms[j - 1] > 3]
    slow_zoom = n > 20 and float(np.median([abs(np.log(max(s, 1e-3))) for s in scales])) > 0.0015
    # shake: within 0.5 s the camera moves >2.5% of the width back and forth at least 3 times
    shakes, k = 0, 0
    xs = np.array([d[0] for d in shifts])
    while k < n - 5:
        win = xs[k:k + 5]
        flips = np.sum(np.diff(np.sign(win[np.abs(win) > W * 0.025])) != 0) if np.any(np.abs(win) > W * 0.025) else 0
        if flips >= 2 and not any(c in cuts for c in range(k, k + 5)):
            shakes += 1
            k += 8
        else:
            k += 1
    # flash: brightness jumps 30+ and is back within 0.4 s
    L = np.array(lum)
    flashes, k = 0, 1
    while k < n - 4:
        if L[k] - L[k - 1] > 30 and abs(L[min(k + 4, n - 1)] - L[k - 1]) < 15:
            flashes += 1
            k += 5
        else:
            k += 1
    per_min = 60.0 / dur
    return {"zooms": len(zooms), "zooms_per_min": round(len(zooms) * per_min, 1), "slow_zoom": bool(slow_zoom),
            "shakes": shakes, "shakes_per_min": round(shakes * per_min, 1),
            "flashes": flashes, "flashes_per_min": round(flashes * per_min, 1),
            "zoom_times": [round(z / FPS, 1) for z in zooms[:30]]}


def _read_wav(wav: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(wav), "rb") as w:
        sr = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768.0
    return x, sr


def _peakiness(x: np.ndarray, sr: int, db: np.ndarray) -> float:
    """How much the averaged spectrum of the quietest 30% of the clip sticks out in sharp peaks (dB).
    Held notes of a music bed stack up into peaks; room tone and wind average out flat. A rough guess only."""
    from numpy.lib.stride_tricks import sliding_window_view
    idx = np.flatnonzero(db <= np.percentile(db, 30))
    if len(idx) < 10:
        return 0.0
    idx = idx[np.linspace(0, len(idx) - 1, min(150, len(idx))).astype(int)]
    win, hop = 4096, int(sr * 0.01)
    band = slice(int(60 * win / sr), int(4000 * win / sr))
    acc, n = None, 0
    for k in idx:
        a = k * hop
        if a + win > len(x):
            continue
        p = np.abs(np.fft.rfft(x[a:a + win] * np.hanning(win)))[band] ** 2
        acc = p if acc is None else acc + p
        n += 1
    if not n:
        return 0.0
    L = 10 * np.log10(acc / n + 1e-12)
    med = np.median(sliding_window_view(np.pad(L, 25, mode="edge"), 51), axis=1)
    return float(np.sort(L - med)[-3:].mean())


def audio_layers(wav: Path, words: list[dict]) -> dict:
    x, sr = _read_wav(wav)
    if not len(x):
        return {}
    hop = int(sr * 0.01)
    frames = len(x) // hop
    e = np.sqrt(np.mean(x[: frames * hop].reshape(frames, hop) ** 2, axis=1) + 1e-10)
    db = 20 * np.log10(e)
    t = np.arange(frames) * 0.01
    speech = np.zeros(frames, bool)
    for w in words:
        a, b = int(w["start"] / 0.01), int(w["end"] / 0.01)
        speech[max(0, a):min(frames, b + 1)] = True
    gaps = ~speech
    # ignore the edges of words (breaths, reverb tails)
    core_gap = gaps & (np.convolve(gaps.astype(int), np.ones(9, int), "same") >= 9)
    sp_db = float(np.median(db[speech])) if speech.any() else -20.0
    # word timings often cover short pauses, so also look at the quietest 10% of the whole clip:
    # a talking-head with no music drops to near silence there, a music bed never does
    floor_db = float(np.percentile(db, 10))
    gap_db = float(np.percentile(db[core_gap], 50)) if core_gap.sum() > 50 else floor_db
    bed_db = max(min(gap_db, floor_db + 6), floor_db)
    peaks = _peakiness(x, sr, db)
    music = bed_db > -50 and (sp_db - bed_db) < 28 and peaks >= 8.5
    gap_db = bed_db
    rel = 10 ** ((gap_db - sp_db) / 20) if music else 0.0
    # sound hits: a sharp +10 dB onset that lands clear of speech (word timings are fuzzy, so keep 150 ms away);
    # hits on top of speech can't be told apart from syllables, so this undercounts rather than overcounts
    clear = ~(np.convolve(speech.astype(int), np.ones(31, int), "same") > 0)
    hits, last = [], -1.0
    for k in range(15, frames):
        if clear[k] and db[k] - np.mean(db[k - 15:k - 1]) > 10 and db[k] > sp_db - 15:
            tk = t[k]
            if tk - last < 0.35:
                continue
            hits.append(round(float(tk), 2))
            last = tk
    dur = frames * 0.01
    # pauses between sentences (how tight the edit is)
    pauses = [b["start"] - a["end"] for a, b in zip(words, words[1:]) if b["start"] - a["end"] > 0.05]
    return {"music": bool(music), "music_level": round(float(rel), 3), "music_peaks": round(peaks, 1),
            "speech_db": round(sp_db, 1),
            "gap_db": round(gap_db, 1), "sfx_hits": len(hits), "sfx_per_min": round(len(hits) * 60 / max(dur, 1), 1),
            "hit_times": hits[:40], "median_pause": round(float(np.median(pauses)), 2) if pauses else None,
            "long_pauses": sum(1 for p in pauses if p > 0.6)}


# ------------------------------------------------------------- transitions ----

T_FPS = 30
T_W = 96
TRANSITIONS = ["cut", "flash", "blur", "whip", "glitch", "fade"]


def _onsets(wav: Path) -> list[dict]:
    """Every sharp sound onset (+9 dB within 100 ms), with a rough kind from the spectrum of the next 200 ms:
    low = boom, bright = pop, everything in between = whoosh. Unlike audio_layers' hit count this also keeps
    onsets on top of speech, because transition sounds usually are."""
    x, sr = _read_wav(wav)
    if not len(x):
        return []
    hop = int(sr * 0.01)
    n = len(x) // hop
    db = 20 * np.log10(np.sqrt(np.mean(x[: n * hop].reshape(n, hop) ** 2, axis=1) + 1e-10))
    loud = float(np.percentile(db, 80))
    out, last = [], -1.0
    for k in range(10, n):
        if db[k] - float(np.mean(db[k - 10:k - 1])) > 9 and db[k] > loud - 12 and k * 0.01 - last > 0.25:
            seg = x[k * hop: k * hop + int(sr * 0.2)]
            if len(seg) < 512:
                continue
            spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
            freqs = np.fft.rfftfreq(len(seg), 1 / sr)
            cen = float((spec * freqs).sum() / max(spec.sum(), 1e-9))
            kind = "boom" if cen < 700 else "pop" if cen > 3200 else "whoosh"
            out.append({"t": round(k * 0.01, 2), "kind": kind, "centroid": int(cen)})
            last = k * 0.01
    return out


def transitions(src: Path, wav: Path | None = None, max_seconds: float = 150) -> dict:
    """Find scene changes and say HOW each one happens: hard cut, white flash, motion/zoom blur, RGB glitch or
    fade through black, plus the sound that lands on it. Also catches flashes / blurs inside one shot."""
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-t", f"{max_seconds:.1f}", "-i", str(src), "-an",
           "-vf", f"fps={T_FPS},scale={T_W}:{T_W * 2}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    raw = subprocess.run(cmd, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    size = T_W * T_W * 2 * 3
    frames = [np.frombuffer(raw[i:i + size], np.uint8).reshape(T_W * 2, T_W, 3)
              for i in range(0, len(raw) - size + 1, size)]
    n = len(frames)
    if n < 10:
        return {}
    lum, sharp, adiff, chroma_split = [], [], [0.0], []
    prev = None
    for f in frames:
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32)
        lum.append(float(g.mean()))
        sharp.append(float(cv2.Laplacian(g, cv2.CV_32F).var()))
        if prev is not None:
            adiff.append(float(np.mean(np.abs(g - prev))))
        prev = g
        # RGB split glitch: red and blue edges far apart horizontally
        b, _, r = cv2.split(f.astype(np.int16))
        chroma_split.append(float(np.mean(np.abs(np.diff(r, axis=1)[:, :-2] - np.diff(b, axis=1)[:, 2:]))))
    L, Sh, A, C = map(np.array, (lum, sharp, adiff, chroma_split))

    def local(arr, k, r):
        a, b = max(0, k - r), min(n, k + r + 1)
        return arr[a:b]

    # frame-difference events: a 1-2 frame spike is a cut; a run of 3+ violent frames is a whip pan / shake
    # transition (fast-moving edits use these instead of cuts). The threshold follows the clip's own motion.
    hot = np.array([A[k] > max(28.0, 2.0 * float(np.median(local(A, k, 2 * T_FPS)))) for k in range(n)])
    runs, k = [], 1
    while k < n:
        if hot[k]:
            j = k
            while j + 1 < n and (hot[j + 1] or (j + 2 < n and hot[j + 2])):
                j += 1
            runs.append((k, j))
            k = j + 1
        else:
            k += 1
    merged: list[tuple[int, int]] = []
    for a, b in runs:
        if merged and a - merged[-1][1] < T_FPS * 0.3:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))

    def classify(a: int, b: int) -> str:
        k = int(np.argmax(A[a:b + 1])) + a
        pre = float(np.median(local(L, max(0, a - 12), 5)))
        if local(L, k, 6).max() > max(200, pre + 35):
            return "flash"
        if local(L, k, 6).min() < 18 and pre > 40:
            return "fade"
        if b - a + 1 >= 3:
            return "whip"
        s_ctx = float(np.median(local(Sh, k, 30))) or 1.0
        if local(Sh, k, 3).min() < 0.3 * s_ctx:
            return "blur"
        if local(C, k, 3).max() > max(3 * float(np.median(C)), 12):
            return "glitch"
        return "cut"

    events = [{"t": round(a / T_FPS, 2), "type": classify(a, b), "scene_change": b - a + 1 < 3} for a, b in merged]
    # in-shot effects that act as transitions: a white flash or a blur dip with no scene change
    taken = {round(e["t"] * T_FPS) for e in events}  # noqa: C401
    s_med = float(np.median(Sh)) or 1.0
    k = 3
    while k < n - 3:
        near = any(abs(k - c) < T_FPS * 0.4 for c in taken)
        base = float(np.median(local(L, k, 20)))
        if not near and L[k] > max(205, base + 45):
            events.append({"t": round(k / T_FPS, 2), "type": "flash", "scene_change": False})
            k += T_FPS // 2
            continue
        if not near and Sh[k] < 0.25 * s_med and Sh[k - 3] > 0.6 * s_med:
            events.append({"t": round(k / T_FPS, 2), "type": "blur", "scene_change": False})
            k += T_FPS // 2
            continue
        k += 1
    events = sorted((e for e in events if e["t"] >= 0.2), key=lambda e: e["t"])  # first frames = decoder noise
    onsets = _onsets(wav) if wav and Path(wav).exists() else []
    for e in events:
        hit = min(onsets, key=lambda o: abs(o["t"] - e["t"]), default=None)
        e["sfx"] = hit["kind"] if hit and abs(hit["t"] - e["t"]) <= 0.2 else None
    dur = n / T_FPS
    styled = [e for e in events if e["type"] != "cut"]
    counts = {t: sum(1 for e in events if e["type"] == t) for t in TRANSITIONS}
    main = max((t for t in TRANSITIONS if t != "cut"), key=lambda t: counts[t]) if styled else "cut"
    with_sfx = [e for e in events if e["sfx"]]
    kinds = [e["sfx"] for e in with_sfx]
    return {
        "transitions": events[:60], "transition_counts": counts,
        "transitions_per_min": round(len(events) * 60 / dur, 1),
        "styled_per_min": round(len(styled) * 60 / dur, 1),
        "transition_style": main,
        "transition_sfx_share": round(len(with_sfx) / len(events), 2) if events else 0.0,
        "transition_sfx_kind": max(set(kinds), key=kinds.count) if kinds else None,
        "sound_hits": onsets[:60],
    }


def recipe_from_measure(videos: list[dict]) -> dict:
    """Offline edit recipe from the measured numbers (medians across reference videos)."""
    def med(key, default=0.0):
        vals = [v[key] for v in videos if v.get(key) is not None]
        return float(np.median(vals)) if vals else default
    zpm, cpm = med("zooms_per_min"), med("cuts_per_min")
    sfx_pm, flashes = med("sfx_per_min"), med("flashes_per_min")
    shakes = med("shakes_per_min")
    pause = med("median_pause", 0.3)
    music_share = np.mean([1.0 if v.get("music") else 0.0 for v in videos]) if videos else 0
    punch = zpm + cpm * 0.5            # single-camera sources: cuts are recreated as punch-ins
    zoom = "off" if punch < 1 else "subtle" if punch < 4 else "punchy" if punch < 12 else "crazy"
    if shakes >= 1 and zoom in ("off", "subtle"):
        zoom = "punchy"
    density = "light" if sfx_pm < 1.5 else "normal" if sfx_pm < 5 else "heavy" if sfx_pm < 10 else "brainrot"
    levels = [v["music_level"] for v in videos if v.get("music")]
    return {
        "zoom": zoom, "jumpcut": "tight" if pause < 0.18 else "natural" if pause < 0.35 else "off",
        "flash": bool(flashes >= 0.8), "sfx_density": density, "music": bool(music_share >= 0.5),
        "music_volume": round(float(np.clip(np.median(levels) * 1.6, 0.06, 0.25)), 2) if levels else 0.12,
        "measured": {"zooms_per_min": round(zpm, 1), "cuts_per_min": round(cpm, 1), "sfx_per_min": round(sfx_pm, 1),
                     "flashes_per_min": round(flashes, 1), "shakes_per_min": round(shakes, 1),
                     "median_pause": round(pause, 2), "music_in": f"{int(float(music_share) * 100)}% of videos"},
    }
