"""Pick the best short-form moments from a transcript.

Uses Claude when ANTHROPIC_API_KEY is set; otherwise falls back to a simple
local heuristic so the app still works offline.
"""
from __future__ import annotations

import re
import wave
from pathlib import Path

import numpy as np

from . import llm
from .music import MOODS, guess_mood
from .sfx import CATEGORIES as SFX_KINDS
from .transcribe import all_words

CUE_KINDS = [k for k in SFX_KINDS if k not in ("other", "whoosh")]

MOMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "clips": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start": {"type": "number", "description": "start time in seconds"},
                    "end": {"type": "number", "description": "end time in seconds"},
                    "title": {"type": "string", "description": "short on-screen hook headline, max 8 words"},
                    "score": {"type": "integer", "description": "predicted virality 1-100"},
                    "reason": {"type": "string", "description": "one sentence: why this works as a short"},
                    "sfx": {
                        "type": "array",
                        "description": "sparse sound-effect accents on punchlines, reveals or reactions",
                        "items": {
                            "type": "object",
                            "properties": {
                                "t": {"type": "number", "description": "absolute time in seconds"},
                                "kind": {"type": "string", "enum": CUE_KINDS},
                            },
                            "required": ["t", "kind"],
                            "additionalProperties": False,
                        },
                    },
                    "music_mood": {"type": "string", "enum": MOODS, "description": "background music mood that fits"},
                },
                "required": ["start", "end", "title", "score", "reason", "sfx", "music_mood"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["clips"],
    "additionalProperties": False,
}

SYSTEM = """You are an expert short-form video editor who finds viral clips for TikTok, YouTube Shorts and Instagram Reels from long videos (podcasts, streams, interviews, vlogs).

A great clip:
- opens with a strong hook in the first 1-3 seconds (a bold claim, a question, conflict, a surprising line, a funny reaction) - never starts mid-thought or on filler
- is self-contained: a viewer with zero context understands it
- has a payoff: punchline, reveal, strong opinion, emotional peak or useful insight
- ends cleanly right after the payoff, not mid-sentence

Rules:
- Use the timestamps given. start must be the start of a line where the hook begins; end must be the end of a line.
- Respect the requested min/max duration.
- Clips must not overlap.
- Order clips from highest to lowest score. Be honest with scores.
- title is the on-screen hook text: punchy, curiosity-driven, max 8 words, no hashtags, no emojis.
- Lines marked (LOUD) are where the speaker's energy spikes (shouting, laughing, hype); (pause) means a dramatic
  silence before the line. These are strong hints for hooks and payoffs, but the words still matter most.
- sfx: accents only where a real beat lands, at most about one per 8 seconds:
  boom = shock/punchline, ding = key fact or number, pop = quick reaction, cash = money talk,
  meme = funny/absurd moment, brainrot = unhinged chaotic moment, laugh = a joke lands, fail = someone messes up,
  scratch = sudden "wait, what?" turn, riser = build-up just before a reveal, glitch/transition = topic switch,
  click = list item or step. Use an empty list when nothing deserves one. A whoosh on the title is added
  automatically - do not include it.
- music_mood: the background music that fits the clip (hype, chill, sad, suspense, funny, motivational, phonk, epic)."""


def _fmt(t: float) -> str:
    m, s = divmod(t, 60)
    return f"{int(m):02d}:{s:05.2f}"


def segment_energy(wav: Path | None, segs: list[dict]) -> list[float]:
    """Loudness of each transcript line relative to the video's median line (dB; +6 = clearly louder)."""
    if not wav or not Path(wav).exists() or not segs:
        return [0.0] * len(segs)
    try:
        with wave.open(str(wav), "rb") as w:
            sr = w.getframerate()
            x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768.0
            if w.getnchannels() > 1:
                x = x.reshape(-1, w.getnchannels()).mean(axis=1)
    except Exception:  # noqa: BLE001 - energy is only a hint
        return [0.0] * len(segs)
    out = []
    for s in segs:
        a, b = int(s["start"] * sr), int(s["end"] * sr)
        chunk = x[a:b]
        out.append(float(20 * np.log10(np.sqrt(np.mean(chunk ** 2)) + 1e-6)) if len(chunk) > sr // 10 else -90.0)
    med = float(np.median([e for e in out if e > -80] or [-30.0]))
    return [round(e - med, 1) if e > -80 else 0.0 for e in out]


def _transcript_lines(transcript: dict, energy: list[float] | None = None) -> str:
    segs = transcript["segments"]
    energy = energy or [0.0] * len(segs)
    lines = []
    for i, s in enumerate(segs):
        tag = " (LOUD)" if energy[i] >= 5 else ""
        if i and s["start"] - segs[i - 1]["end"] >= 1.2:
            tag += " (pause)"
        lines.append(f"[{s['start']:.2f}-{s['end']:.2f}]{tag} {s['text']}")
    return "\n".join(lines)


def has_ai() -> bool:
    """An API key, or Claude Code signed in with a Claude plan (see llm.py)."""
    return llm.available()


def pick_with_claude(transcript: dict, settings: dict, energy: list[float] | None = None,
                     hunt: str | None = None) -> list[dict]:
    user = (
        f"Find the {settings['num_clips']} best clips in this video.\n"
        f"Each clip must be between {settings['min_seconds']} and {settings['max_seconds']} seconds long.\n"
        + (f"Style guide to match (from videos that already went viral in this niche):\n{settings['style_notes']}\n"
           if settings.get("style_notes") else "")
        + (f"What the clipper is looking for (follow this closely): {hunt}\n" if hunt else "")
        + f"Video duration: {transcript['duration']:.0f}s. Language: {transcript['language']}.\n\n"
        f"Transcript (seconds):\n{_transcript_lines(transcript, energy)}"
    )
    return llm.ask(SYSTEM, user, MOMENT_SCHEMA, effort="medium", max_tokens=16000,
                   model=settings.get("claude_model"))["clips"]


HYPE = re.compile(r"\b(crazy|insane|never|always|secret|wow|what|why|how|wait|literally|honestly|"
                  r"dude|bro|no way|oh my god|omg|money|best|worst|actually|truth|nobody|everyone)\b", re.I)


_ENDS = (".", "?", "!")


def _sentence_start(segs: list[dict], i: int) -> bool:
    """True when segment i begins a sentence (not a continuation of the previous line)."""
    head = segs[i]["text"].lstrip()[:1]
    if not (head.isupper() or head.isdigit()):  # "mindset, but..." is a continuation
        return False
    if i == 0:
        return True
    prev = segs[i - 1]
    return prev["text"].rstrip().endswith(_ENDS) or segs[i]["start"] - prev["end"] > 0.8


def _offline_title(text: str) -> str:
    """Best on-screen hook from the clip text: a punchy question, else the most energetic short sentence."""
    sents = [s.strip() for s in re.split(r"(?<=[.?!])\s+", text) if s.strip()]
    ok = [s for s in sents if 4 <= len(s.split()) <= 12]
    pick = next((s for s in ok if s.endswith("?")), None)
    if not pick and ok:
        pick = max(ok, key=lambda s: len(HYPE.findall(s)))
    if not pick:
        longer = [s for s in sents if len(s.split()) >= 4]
        pick = " ".join(max(longer, key=lambda s: len(HYPE.findall(s))).split()[:9]) if longer else " ".join(text.split()[:8])
    pick = pick.rstrip(",.;: ")
    return pick[:1].upper() + pick[1:]


_STOP = set("the a an and or but of to in on for with about that this what when where who how clip clips find "
             "moments moment me some any best good part parts where he she they it is are was".split())


def pick_heuristic(transcript: dict, settings: dict, energy: list[float] | None = None,
                   hunt: str | None = None) -> list[dict]:
    """Offline fallback: score windows by speech density, emotion words, punctuation, loudness spikes and the
    clipper's own keywords. Windows start at the beginning of a sentence and end at the end of one."""
    segs = transcript["segments"]
    energy = energy or [0.0] * len(segs)
    keys = [w for w in re.findall(r"[a-z0-9']+", (hunt or "").lower()) if len(w) > 2 and w not in _STOP]
    lo, hi = settings["min_seconds"], settings["max_seconds"]
    target = (lo + hi) / 2
    starts = [i for i in range(len(segs)) if _sentence_start(segs, i)]
    if len(starts) < max(3, len(segs) // 10):  # transcript without punctuation: allow any start
        starts = list(range(len(segs)))
    candidates = []
    for i in starts:
        s = segs[i]
        j, end = i, s["end"]
        while j + 1 < len(segs) and segs[j + 1]["end"] - s["start"] <= target:
            j += 1
            end = segs[j]["end"]
        # finish the sentence if it fits under the max length
        k = j
        while not segs[k]["text"].rstrip().endswith(_ENDS) and k + 1 < len(segs) and segs[k + 1]["end"] - s["start"] <= hi:
            k += 1
        if segs[k]["text"].rstrip().endswith(_ENDS):
            j, end = k, segs[k]["end"]
        else:  # no sentence end before the max: cut back to the last one that keeps it above the min
            back = [m for m in range(j, i - 1, -1)
                    if segs[m]["text"].rstrip().endswith(_ENDS) and segs[m]["end"] - s["start"] >= lo]
            if back:
                j, end = back[0], segs[back[0]]["end"]
        dur = end - s["start"]
        if dur < lo:
            continue
        text = " ".join(x["text"].strip() for x in segs[i:j + 1])
        words = len(text.split())
        score = (words / dur) * 10 + len(HYPE.findall(text)) * 4 + text.count("!") * 3 + text.count("?") * 2
        first = s["text"]
        score += 6 if ("?" in first or "!" in first) else 0
        en = energy[i:j + 1]
        score += max(0.0, max(en) - 3) * 1.5 + max(0.0, sum(en) / len(en)) * 2  # louder = more energy
        score += max(0.0, energy[i] - 2) * 2  # a loud opening line is a natural hook
        low = text.lower()
        score += sum(8 for k in keys if k in low)
        candidates.append({"start": s["start"], "end": end, "raw": score, "text": text})
    candidates.sort(key=lambda c: c["raw"], reverse=True)
    chosen: list[dict] = []
    for c in candidates:
        if all(c["end"] <= o["start"] or c["start"] >= o["end"] for o in chosen):
            chosen.append(c)
        if len(chosen) >= settings["num_clips"]:
            break
    top = chosen[0]["raw"] if chosen else 1
    out = []
    for c in chosen:
        out.append({"start": c["start"], "end": c["end"], "title": _offline_title(c["text"]),
                    "score": int(40 + 50 * c["raw"] / top), "music_mood": guess_mood(c["text"]),
                    "reason": "Offline pick: dense, high-energy speech" + (" matching your request." if keys else ".")})
    return out


def snap(clips: list[dict], transcript: dict, settings: dict) -> list[dict]:
    """Snap clip edges to word boundaries and clamp durations."""
    words = all_words(transcript)
    dur = transcript["duration"]
    result = []
    for c in clips:
        s, e = float(c["start"]), float(c["end"])
        if words:
            ends_s = lambda w: w["word"].strip().endswith(_ENDS)  # noqa: E731
            si = next((k for k, w in enumerate(words) if w["start"] >= s - 0.6), None)
            if si is not None:
                # drop the tail of the previous sentence ("trader. When you...")
                for k in range(si, min(si + 3, len(words) - 1)):
                    if ends_s(words[k]) and words[k]["end"] <= s + 1.0:
                        si = k + 1
                s = words[si]["start"]
            ei = max((k for k, w in enumerate(words) if w["end"] <= e + 0.6), default=None)
            if ei is not None:
                # drop the first words of the next sentence ("...lesson. So that's")
                for k in range(ei, max(ei - 5, -1), -1):
                    if ends_s(words[k]):
                        if words[k]["end"] >= e - 1.5:
                            ei = k
                        break
                e = words[ei]["end"]
        # breathing room around the speech, but never into the neighbouring words
        prev_end = max((w["end"] for w in words if w["end"] <= s + 0.01), default=0.0)
        next_start = min((w["start"] for w in words if w["start"] >= e - 0.01), default=dur)
        s = max(0.0, s - 0.15, min(s, prev_end + 0.03))
        e = min(dur, e + 0.35, max(e, next_start - 0.03))
        if e - s > settings["max_seconds"] + 5:
            e = s + settings["max_seconds"]
        if e - s < 3:
            continue
        result.append({**c, "start": round(s, 2), "end": round(e, 2)})
    return result


def find_moments(transcript: dict, settings: dict, log=print, wav: Path | None = None,
                 hunt: str | None = None) -> tuple[list[dict], str]:
    """hunt: optional free-text instruction from the clipper ("the funniest roasts", "anything about crypto")."""
    if not transcript["segments"]:
        return [], "none"
    energy = segment_energy(wav, transcript["segments"])
    engine = "heuristic"
    clips = None
    if has_ai():
        try:
            clips = pick_with_claude(transcript, settings, energy, hunt)
            engine = "claude"
        except Exception as e:  # network, auth, refusal...
            log(f"AI picker failed ({e}); using offline picker.")
    if clips is None:
        clips = pick_heuristic(transcript, settings, energy, hunt)
    clips = snap(clips, transcript, settings)
    clips.sort(key=lambda c: c.get("score", 0), reverse=True)
    for i, c in enumerate(clips):
        c["id"] = i + 1
    return clips, engine
