"""Speech-to-text with word timestamps (faster-whisper, runs on CPU)."""
from __future__ import annotations

import json
from pathlib import Path

_models: dict = {}


def _model(name: str):
    if name not in _models:
        from faster_whisper import WhisperModel
        _models[name] = WhisperModel(name, device="cpu", compute_type="int8")
    return _models[name]


def transcribe(wav: Path, out_json: Path, model_name: str = "base",
               language: str | None = None, progress=None) -> dict:
    """Returns {"language", "duration", "segments": [{start,end,text,words:[{start,end,word}]}]}"""
    if out_json.exists():
        return json.loads(out_json.read_text(encoding="utf-8"))
    # read the 16 kHz mono PCM ourselves (avoids PyAV version issues)
    import wave
    import numpy as np
    with wave.open(str(wav), "rb") as wf:
        audio = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    segments, info = _model(model_name).transcribe(
        audio, language=language, word_timestamps=True, vad_filter=True,
        beam_size=1, condition_on_previous_text=False,
    )
    result = {"language": info.language, "duration": info.duration, "segments": []}
    for seg in segments:
        words = [{"start": round(w.start, 3), "end": round(w.end, 3), "word": w.word.strip()}
                 for w in (seg.words or []) if w.word.strip()]
        result["segments"].append({
            "start": round(seg.start, 3), "end": round(seg.end, 3),
            "text": seg.text.strip(), "words": words,
        })
        if progress and info.duration:
            progress(min(seg.end / info.duration, 1.0))
    out_json.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


def all_words(transcript: dict) -> list[dict]:
    return [w for s in transcript["segments"] for w in s["words"]]
