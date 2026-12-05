"""Edit guide: break a reference video down on a timeline so a clipper can rebuild the edit by hand.

Lanes (all measured, times in seconds):
  shots   - every transition and how it's done (from edit_analysis.transitions)
  zooms   - punch-in times
  sfx     - sound-effect hits, named when they match a sound in the user's SFX library
  music   - background-music level over time (bass-band energy: voices have almost none below ~120 Hz,
            music beds almost always do), plus where the music kicks in / cuts out
  speech  - the spoken words
  frames  - a thumbnail every ~0.5-1 s (also what Claude looks at)
Claude then writes a step-by-step guide (beats with on-screen text, effects, sounds, music and how to do it).
"""
from __future__ import annotations

import base64
import json
import subprocess
from pathlib import Path

import numpy as np

from . import edit_analysis, sfx
from .config import FFMPEG

SR = 16000
FP_FILE = sfx.SFX_DIR / "fingerprints.json"
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ------------------------------------------------------------------ audio ----

def _decode(path: Path, seconds: float | None = None) -> np.ndarray:
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(path)]
    if seconds:
        cmd[4:4] = ["-t", f"{seconds:.2f}"]
    cmd += ["-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    raw = subprocess.run(cmd, capture_output=True, creationflags=_NOWIN).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0


_BANDS = np.geomspace(60, 7600, 21)


def _fingerprint(x: np.ndarray) -> np.ndarray | None:
    """Shape of a sound's first 0.45 s: 20 log-spaced band energies x 3 time slices, level-normalised."""
    n = int(SR * 0.45)
    if len(x) < SR * 0.08:
        return None
    x = np.pad(x[:n], (0, max(0, n - len(x))))
    feats = []
    freqs = np.fft.rfftfreq(n // 3, 1 / SR)
    for part in np.array_split(x, 3):
        spec = np.abs(np.fft.rfft(part[: n // 3] * np.hanning(n // 3))) ** 2
        feats += [10 * np.log10(spec[(freqs >= a) & (freqs < b)].sum() + 1e-9) for a, b in zip(_BANDS, _BANDS[1:])]
    v = np.array(feats, np.float32)
    v -= v.mean()
    nv = np.linalg.norm(v)
    return v / nv if nv > 0 else None


def _library_prints() -> list[dict]:
    """Fingerprints of every library sound, cached by path + modification time."""
    cache = json.loads(FP_FILE.read_text(encoding="utf-8")) if FP_FILE.exists() else {}
    out, changed = [], False
    for item in sfx.library():
        p = sfx.SFX_DIR / item["path"]
        key = f"{item['path']}|{int(p.stat().st_mtime)}"
        if key not in cache:
            # skip leading silence so the fingerprint starts where the sound does
            x = _decode(p, 3.0)
            if len(x):
                e = np.abs(x)
                start = int(np.argmax(e > max(0.02, e.max() * 0.1)))
                fp = _fingerprint(x[start:])
                cache[key] = fp.tolist() if fp is not None else None
            else:
                cache[key] = None
            changed = True
        if cache.get(key):
            out.append({"path": item["path"], "name": item["name"], "category": item["category"],
                        "fp": np.array(cache[key], np.float32)})
    if changed:
        FP_FILE.write_text(json.dumps(cache), encoding="utf-8")
    return out


def sound_hits(x: np.ndarray, words: list[dict]) -> list[dict]:
    """Sharp onsets that are not just a word starting. Each gets a kind (boom / whoosh / pop) and, when it
    sounds like one of the user's library sounds, that sound's name."""
    hop = int(SR * 0.01)
    n = len(x) // hop
    if n < 20:
        return []
    db = 20 * np.log10(np.sqrt(np.mean(x[: n * hop].reshape(n, hop) ** 2, axis=1) + 1e-10))
    loud = float(np.percentile(db, 85))
    word_starts = np.array([w["start"] for w in words]) if words else np.array([])
    lib = _library_prints()
    out, last = [], -1.0
    for k in range(10, n):
        rise = float(db[k] - np.mean(db[k - 10:k - 1]))
        t = k * 0.01
        if rise < 9 or db[k] < loud - 14 or t - last < 0.25:
            continue
        # a syllable also makes an onset: only keep those right on a word start if they're much sharper
        if len(word_starts) and np.min(np.abs(word_starts - t)) < 0.09 and rise < 15:
            continue
        seg = x[k * hop: k * hop + int(SR * 0.25)]
        if len(seg) < 512:
            continue
        spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
        freqs = np.fft.rfftfreq(len(seg), 1 / SR)
        cen = float((spec * freqs).sum() / max(spec.sum(), 1e-9))
        kind = "boom / impact" if cen < 700 else "pop / ding" if cen > 3200 else "whoosh / swoosh"
        hit = {"t": round(t, 2), "kind": kind, "strength": round(rise, 1)}
        fp = _fingerprint(x[k * hop:])
        if fp is not None and lib:
            sims = sorted(((float(fp @ s["fp"]), s) for s in lib), key=lambda z: -z[0])
            best, s = sims[0]
            second = sims[1][0] if len(sims) > 1 else 0.0
            if best >= 0.8 and best - second >= 0.03:
                hit.update(match=s["name"], match_path=s["path"], match_category=s["category"],
                           similarity=round(best, 2))
        out.append(hit)
        last = t
    return out[:80]


def beat_grid(x: np.ndarray) -> dict | None:
    """Tempo + beat times from the low-band (kick / bass) onset envelope. None when there's no steady beat."""
    hop = int(SR * 0.01)
    win = 1024
    n = (len(x) - win) // hop
    if n < 400:  # under ~4 s
        return None
    freqs = np.fft.rfftfreq(win, 1 / SR)
    band = (freqs >= 40) & (freqs <= 200)
    hann = np.hanning(win)
    env = np.empty(n, np.float32)
    for i in range(n):
        env[i] = np.log1p(np.abs(np.fft.rfft(x[i * hop:i * hop + win] * hann))[band].sum())
    flux = np.maximum(np.diff(env, prepend=env[0]), 0)
    flux -= flux.mean()
    ac = np.correlate(flux, flux, "full")[n - 1:]
    lo, hi = 30, 100  # lags 0.30-1.00 s = 60-200 BPM
    if ac[0] <= 0:
        return None
    lag = int(np.argmax(ac[lo:hi])) + lo
    strength = float(ac[lag] / ac[0])
    if strength < 0.15:
        return None
    # the autocorrelation lag is whole 10 ms hops, which drifts over a clip: refine period + phase finely
    sm = np.convolve(flux, np.ones(3), "same")  # tolerate +-1 hop jitter
    best = (-1e9, float(lag), 0.0)
    for period in np.arange(lag - 2.0, lag + 2.0, 0.05):
        for phase in np.arange(0, period, 1.0):
            idx = np.round(np.arange(phase, n, period)).astype(int)
            score = float(sm[idx[idx < n]].mean())
            if score > best[0]:
                best = (score, float(period), float(phase))
    _, period, phase = best
    beats = [round((phase + k * period) * 0.01, 2) for k in range(int((n - phase) / period) + 1)]
    return {"bpm": round(60.0 / (period * 0.01), 1), "beats": beats, "confidence": round(strength, 2)}


def music_lane(x: np.ndarray) -> dict:
    """Background-music level every 0.5 s from the bass band (40-140 Hz), 0..1, plus change points."""
    win = int(SR * 0.5)
    n = len(x) // win
    if n < 2:
        return {"step": 0.5, "level": [], "events": []}
    freqs = np.fft.rfftfreq(win, 1 / SR)
    band = (freqs >= 40) & (freqs <= 140)
    full = (freqs >= 40) & (freqs <= 7000)
    bass, tot = [], []
    for i in range(n):
        spec = np.abs(np.fft.rfft(x[i * win:(i + 1) * win] * np.hanning(win))) ** 2
        bass.append(10 * np.log10(spec[band].sum() + 1e-9))
        tot.append(10 * np.log10(spec[full].sum() + 1e-9))
    b = np.array(bass)
    lo, hi = float(np.percentile(b, 5)), float(np.percentile(b, 95))
    level = np.clip((b - lo) / max(hi - lo, 6.0), 0, 1)
    sm = np.convolve(level, np.ones(3) / 3, mode="same")
    events = []
    for i in range(2, n - 2):
        before, after = sm[max(0, i - 3):i].mean(), sm[i:i + 3].mean()
        if after - before > 0.4 and (not events or i * 0.5 - events[-1]["t"] > 2):
            events.append({"t": round(i * 0.5, 1), "what": "music kicks in / gets louder"})
        elif before - after > 0.4 and (not events or i * 0.5 - events[-1]["t"] > 2):
            events.append({"t": round(i * 0.5, 1), "what": "music drops out / gets quieter"})
    return {"step": 0.5, "level": [round(float(v), 2) for v in sm], "events": events}


# ----------------------------------------------------------------- frames ----

def frames(src: Path, vdir: Path, dur: float) -> list[dict]:
    step = 0.5 if dur <= 20 else 1.0 if dur <= 45 else round(dur / 45, 2)
    gdir = vdir / "guide"
    gdir.mkdir(exist_ok=True)
    for old in gdir.glob("g_*.jpg"):
        old.unlink()
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-t", f"{min(dur, 150):.2f}",
                    "-vf", f"fps=1/{step},scale=300:-2", "-q:v", "6", str(gdir / "g_%03d.jpg")],
                   capture_output=True, creationflags=_NOWIN)
    files = sorted(gdir.glob("g_*.jpg"))
    # fps filter puts frame k at about (k + 0.5) * step
    return [{"t": round(min((i + 0.5) * step, dur), 2), "file": f"guide/{f.name}"} for i, f in enumerate(files)]


# ------------------------------------------------------------------ build ----

def lanes(src: Path, vdir: Path, info: dict, words: list[dict], wav: Path | None,
          shots: list[dict] | None = None, zooms: list[float] | None = None) -> dict:
    """shots / zooms: pass them when already measured (Style Lab does) to skip a second video pass."""
    dur = min(float(info.get("duration") or 0), 150)
    out: dict = {"duration": round(dur, 2), "frames": frames(src, vdir, dur),
                 "speech": [{"t": round(w["start"], 2), "end": round(w["end"], 2), "w": w["word"].strip()} for w in words]}
    if shots is None:
        try:
            shots = edit_analysis.transitions(src).get("transitions", [])
        except Exception:  # noqa: BLE001 - every lane is best-effort
            shots = []
    out["shots"] = [dict(s) for s in shots]
    if zooms is None:
        try:
            zooms = edit_analysis.video_motion(src, info["width"], info["height"]).get("zoom_times", [])
        except Exception:  # noqa: BLE001
            zooms = []
    out["zooms"] = zooms
    if wav and wav.exists():
        x = _decode(wav)
        hits = sound_hits(x, words)
        out["music"] = music_lane(x)
        grid = beat_grid(x)
        if grid and len(hits) >= 4:
            # line the grid up with the sharp attacks (a kick's click comes a little before its bass peak)
            period = 60.0 / grid["bpm"]
            ts = np.array([h["t"] for h in hits])

            def fit(ph):
                d = np.abs(((ts - ph + period / 2) % period) - period / 2)
                return int((d <= 0.06).sum())
            ph = max((t % period for t in ts), key=fit)
            if fit(ph) >= 3:
                grid["beats"] = [round(float(ph + k * period), 2) for k in range(int((out["duration"] - ph) / period) + 1)]
        if grid:
            b = np.array(grid["beats"])
            strong = float(np.median([h["strength"] for h in hits])) if hits else 0
            # a hit on the beat grid is the music's kick drum unless it's clearly louder than the kicks
            hits = [h for h in hits if np.min(np.abs(b - h["t"])) > 0.07 or h["strength"] > strong + 6]
            on_beat = [s for s in out["shots"] if np.min(np.abs(b - s["t"])) <= 0.08]
            grid["cuts_on_beat"] = f"{len(on_beat)} of {len(out['shots'])}"
            out["music"]["beat"] = grid
        out["sfx"] = hits
        for s in out["shots"]:  # which sound lands on each transition
            near = [h for h in out["sfx"] if abs(h["t"] - s["t"]) <= 0.2]
            s["sfx"] = (near[0].get("match") or near[0]["kind"]) if near else None
    else:
        out["sfx"], out["music"] = [], {"step": 0.5, "level": [], "events": []}
    return out


GUIDE_SCHEMA = {
    "type": "object",
    "properties": {
        "overview": {"type": "string", "description": "2-3 sentences: the edit's formula in plain words"},
        "music": {"type": "object", "properties": {
            "description": {"type": "string", "description": "what the background music is like (genre, mood, tempo) and the song if the title/description names it"},
            "how_to": {"type": "string", "description": "how to set it up in CapCut: where it starts, volume vs voice, cuts on beat or not"}},
            "required": ["description", "how_to"], "additionalProperties": False},
        "text_style": {"type": "string", "description": "font look, colours, size, position, animation of on-screen text and captions"},
        "beats": {"type": "array", "description": "the edit in order, one entry per shot/beat, covering the whole video", "items": {
            "type": "object", "properties": {
                "start": {"type": "number"}, "end": {"type": "number"},
                "title": {"type": "string", "description": "3-6 words: what this beat is (hook, setup, reaction, payoff...)"},
                "visual": {"type": "string", "description": "what's on screen and how it's framed"},
                "on_screen_text": {"type": "string", "description": "exact text on screen in this beat and its colours, or ''"},
                "transition_in": {"type": "string", "description": "how this beat starts: cut, white flash, whip pan, zoom, blur... or ''"},
                "effects": {"type": "array", "items": {"type": "string"}, "description": "zoom punch-in, shake, slow-mo, freeze, colour change, sticker/emoji, speed ramp..."},
                "sounds": {"type": "array", "items": {"type": "string"}, "description": "sound effects in this beat with the second they hit, e.g. '4.0s whoosh on the flash'"},
                "how_to": {"type": "string", "description": "one or two concrete CapCut steps to recreate this beat"}},
            "required": ["start", "end", "title", "visual", "on_screen_text", "transition_in", "effects", "sounds", "how_to"],
            "additionalProperties": False}},
        "checklist": {"type": "array", "items": {"type": "string"}, "description": "6-10 short steps to make a clip in this format from any footage"},
    },
    "required": ["overview", "music", "text_style", "beats", "checklist"],
    "additionalProperties": False,
}

SYSTEM = """You are a senior short-form video editor teaching a clipper how a specific video was edited, so they can rebuild the same edit by hand in CapCut with their own footage.
You get thumbnails of the video at regular timestamps plus measured lanes: transitions (cut / flash / whip / blur / glitch / fade and the sound on them), zoom punch-ins, sound-effect hits (named when they matched a sound in the clipper's library, otherwise a rough kind), the background-music level and the spoken words with times.
Write the edit as beats in time order that cover the whole video. Read the on-screen text from the thumbnails exactly. Use the measured times; when you see something the lanes missed (a sticker, slow-mo, a colour change, a freeze frame, a meme insert), add it with your best time.
Sound effects: you cannot hear the audio, so describe a hit by the measured kind/match and what it lines up with on screen; don't invent a famous meme sound unless the match says so.
Be concrete and practical: exact seconds, colours, sizes and CapCut tools (Split, Speed > Curve, Animation > In, Effects > Body/Video effects, Adjust, Keyframes, Text > Animation)."""


def _summary(lanes_: dict, meta: dict) -> str:
    sp = lanes_.get("speech", [])
    lines, cur, t0 = [], [], None
    for w in sp:  # words grouped into ~3 s lines
        if t0 is None:
            t0 = w["t"]
        cur.append(w["w"])
        if w["t"] - t0 > 3:
            lines.append(f"{t0:.1f}s: {' '.join(cur)}")
            cur, t0 = [], None
    if cur:
        lines.append(f"{t0:.1f}s: {' '.join(cur)}")
    mus = lanes_.get("music", {})
    lv = mus.get("level", [])
    music_txt = ("level every 0.5 s (0-1): " + " ".join(f"{v:.1f}" for v in lv[:300])) if lv else "no audio"
    return "\n".join([
        f"Title: {meta.get('title') or ''}\nDescription: {(meta.get('description') or '')[:300]}",
        f"Duration: {lanes_['duration']}s",
        "Transitions: " + (", ".join(f"{s['t']}s {s['type']}{' + ' + s['sfx'] if s.get('sfx') else ''}" for s in lanes_.get("shots", [])) or "none found"),
        "Zoom punch-ins: " + (", ".join(f"{z}s" for z in lanes_.get("zooms", [])) or "none"),
        "Sound hits: " + (", ".join(f"{h['t']}s {h.get('match') or h['kind']}" for h in lanes_.get("sfx", [])) or "none found"),
        "Music: " + music_txt + (" | changes: " + ", ".join(f"{e['t']}s {e['what']}" for e in mus.get("events", [])) if mus.get("events") else ""),
        (f"Beat: about {mus['beat']['bpm']} BPM, first beats at {', '.join(str(t) for t in mus['beat']['beats'][:4])}s; "
         f"transitions on the beat: {mus['beat']['cuts_on_beat']}") if mus.get("beat") else "Beat: no steady beat found",
        "Speech:\n" + ("\n".join(lines) or "(no speech)"),
    ])


def build_guide(vdir: Path, lanes_: dict, meta: dict) -> dict:
    from . import llm
    frs = lanes_.get("frames", [])
    if len(frs) > 40:  # keep the request light: evenly thin out long videos
        idx = np.linspace(0, len(frs) - 1, 40).astype(int)
        frs = [frs[i] for i in idx]
    content: list[dict] = [{"type": "text", "text": _summary(lanes_, meta)}]
    for f in frs:
        content.append({"type": "text", "text": f"Thumbnail at {f['t']}s"})
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                    "data": base64.standard_b64encode((vdir / f["file"]).read_bytes()).decode()}})
    content.append({"type": "text", "text": "Write the edit guide."})
    return llm.ask(SYSTEM, content, GUIDE_SCHEMA, effort="medium", max_tokens=12000)


def offline_guide(lanes_: dict) -> dict:
    """Without AI: one beat per shot, with the measured sounds and zooms in it."""
    dur = lanes_["duration"]
    cuts = [0.0] + [s["t"] for s in lanes_.get("shots", [])] + [dur]
    beats = []
    for i, (a, b) in enumerate(zip(cuts, cuts[1:])):
        if b - a < 0.2:
            continue
        shot = lanes_["shots"][i - 1] if i else None
        snd = [f"{h['t']}s {h.get('match') or h['kind']}" for h in lanes_.get("sfx", []) if a <= h["t"] < b]
        zm = [f"zoom punch-in at {z}s" for z in lanes_.get("zooms", []) if a <= z < b]
        words = " ".join(w["w"] for w in lanes_.get("speech", []) if a <= w["t"] < b)
        beats.append({"start": round(a, 2), "end": round(b, 2), "title": f"Shot {len(beats) + 1}",
                      "visual": words[:160], "on_screen_text": "",
                      "transition_in": shot["type"] if shot else "start", "effects": zm, "sounds": snd,
                      "how_to": ""})
    return {"overview": "Measured timeline (sign in to Claude in Settings for the full written guide).",
            "music": {"description": "", "how_to": ""}, "text_style": "", "beats": beats, "checklist": []}
