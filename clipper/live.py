"""Live Clipper: record a live stream into a rolling buffer and mark the moments worth clipping.

- Recorder: yt-dlp resolves the stream (Twitch, Kick, YouTube live...), ffmpeg copies it into 10 s
  segments (no re-encode, so it barely uses CPU). Segments older than the buffer are deleted.
- Detectors: Twitch chat (anonymous, read-only) message-rate spikes + hype words, and audio-loudness
  spikes from the stream itself (works on every platform). "Clip that" marks the last N seconds by hand.
- A mark becomes a short source file as soon as the buffer covers it; "Make clip" (or Auto mode)
  turns it into a normal Clip Engine job (transcribe -> hook title -> 9:16 render).
"""
from __future__ import annotations

import collections
import json
import re
import shutil
import socket
import statistics
import subprocess
import threading
import time
import traceback
import uuid
from pathlib import Path

import numpy as np

from .config import FFMPEG, WORKSPACE, load_settings
from .media import NO_WINDOW, run

LIVE_DIR = WORKSPACE / "live"
SEG_SECONDS = 10
CHAT_WINDOW = 5                      # seconds per chat-rate bucket
HYPE = {"lul", "lulw", "kekw", "omegalul", "lmao", "lmfao", "lol", "w", "ww", "www", "l", "clip", "pog",
        "poggers", "pogchamp", "pogu", "monkas", "holy", "wtf", "nah", "noway", "icant", "based", "kappa",
        "😂", "💀", "🤣", "😭", "🔥", "?", "??", "???", "omg", "bruh", "insane", "ayo", "sheesh", "goated"}
SENS = {  # chat ratio, min msgs per window, audio dB above baseline
    "low": (3.5, 15, 12.0), "normal": (2.5, 8, 9.0), "high": (1.8, 4, 6.0)}

_sessions: dict[str, "Session"] = {}
_reg_lock = threading.Lock()


def _now() -> float:
    return time.time()


def platform_of(url: str) -> tuple[str, str]:
    m = re.search(r"twitch\.tv/([A-Za-z0-9_]+)", url)
    if m:
        return "twitch", m.group(1).lower()
    m = re.search(r"kick\.com/([A-Za-z0-9_\-]+)", url)
    if m:
        return "kick", m.group(1).lower()
    if "youtu" in url:
        return "youtube", ""
    return "other", ""


class Session:
    def __init__(self, sid: str):
        self.id = sid
        self.dir = LIVE_DIR / sid
        self.file = self.dir / "session.json"
        self.lock = threading.Lock()
        self.stop_evt = threading.Event()
        self.proc: subprocess.Popen | None = None
        self.state: dict = {}
        self.chat_buckets: collections.deque = collections.deque(maxlen=240)   # (t, count, top words)
        self.audio_db: collections.deque = collections.deque(maxlen=900)       # (t, dBFS) per second
        self._last_save = 0.0

    # ---- state ------------------------------------------------------------------
    def load(self) -> dict:
        with self.lock:
            if not self.state and self.file.exists():
                self.state = json.loads(self.file.read_text(encoding="utf-8"))
            return json.loads(json.dumps(self.state))

    def update(self, force: bool = True, **kw) -> None:
        with self.lock:
            self.state.update(kw)
            if force or _now() - self._last_save > 3:
                self._write()

    def _write(self) -> None:
        self._last_save = _now()
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.file)

    def log(self, msg: str) -> None:
        with self.lock:
            lg = self.state.setdefault("log", [])
            lg.append(f"{time.strftime('%H:%M:%S')} {msg}")
            self.state["log"] = lg[-80:]
            self._write()

    def t(self) -> float:
        """Seconds since the session started (the clock marks and segments share)."""
        return _now() - self.state["started"]

    # ---- marks ------------------------------------------------------------------
    def add_mark(self, t: float, kind: str, score: float, label: str, pre: float, post: float) -> dict | None:
        with self.lock:
            marks = self.state.setdefault("marks", [])
            for m in marks:   # merge detections of the same moment
                if abs(m["t"] - t) < 25 and m["status"] in ("waiting", "ready"):
                    if kind not in m["kind"]:
                        m["kind"] = m["kind"] + "+" + kind
                    m["score"] = round(max(m["score"], score), 2)
                    m["start"] = min(m["start"], max(0.0, t - pre))
                    m["end"] = max(m["end"], t + post)
                    self._write()
                    return None
            m = {"id": max([x["id"] for x in marks], default=0) + 1, "t": round(t, 1), "kind": kind,
                 "score": round(score, 2), "label": label, "start": round(max(0.0, t - pre), 1),
                 "end": round(t + post, 1), "status": "waiting", "wall": _now()}
            marks.append(m)
            self._write()
        self.log(f"Marked #{m['id']} at {_hms(t)} ({kind}: {label})")
        return m

    def set_mark(self, mid: int, **kw) -> None:
        with self.lock:
            for m in self.state.get("marks", []):
                if m["id"] == mid:
                    m.update(kw)
            self._write()


def _hms(t: float) -> str:
    t = int(max(t, 0))
    return f"{t // 3600}:{t // 60 % 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


# ---- public API -------------------------------------------------------------------

def start(url: str, mode: str = "manual", buffer_minutes: int = 60, sensitivity: str = "normal",
          chat: bool = True, audio: bool | None = None, quality: str = "720") -> Session:
    plat, channel = platform_of(url)
    sid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    s = Session(sid)
    s.dir.mkdir(parents=True)
    (s.dir / "seg").mkdir()
    s.state = {"id": sid, "url": url, "platform": plat, "channel": channel or url, "title": "",
               "mode": mode, "buffer_minutes": int(buffer_minutes), "sensitivity": sensitivity,
               "chat": bool(chat and plat == "twitch"), "audio": (plat != "twitch") if audio is None else bool(audio),
               "quality": quality, "status": "starting", "started": _now(), "recorded": 0.0, "covered": 0.0,
               "buffer_from": 0.0, "segments": [], "marks": [], "log": [], "chat_rate": [], "chat_total": 0}
    s._write()
    with _reg_lock:
        _sessions[sid] = s
    threading.Thread(target=_recorder, args=(s,), daemon=True).start()
    if s.state["chat"]:
        threading.Thread(target=_twitch_chat, args=(s,), daemon=True).start()
    threading.Thread(target=_mark_worker, args=(s,), daemon=True).start()
    return s


def get(sid: str) -> Session:
    with _reg_lock:
        if sid in _sessions:
            return _sessions[sid]
    s = Session(sid)
    if not s.file.exists():
        raise KeyError(sid)
    s.load()
    if s.state.get("status") not in ("stopped", "ended", "error"):
        s.state["status"] = "stopped"          # the app restarted: nothing is recording it any more
        s._write()
    with _reg_lock:
        _sessions[sid] = s
    return s


def list_sessions() -> list[dict]:
    if not LIVE_DIR.exists():
        return []
    out = []
    for d in sorted(LIVE_DIR.iterdir(), reverse=True):
        if (d / "session.json").exists():
            try:
                st = get(d.name).load()
            except (KeyError, ValueError):
                continue
            out.append({k: st.get(k) for k in ("id", "channel", "platform", "title", "status", "mode", "started",
                                                "recorded")} | {"marks": len(st.get("marks", []))})
    return out


def stop(sid: str) -> None:
    s = get(sid)
    s.stop_evt.set()
    p = s.proc
    if p and p.poll() is None:
        try:
            p.stdin.write(b"q")
            p.stdin.flush()
            p.wait(8)
        except Exception:
            p.kill()
    s.update(status="stopped")
    s.log("Stopped recording")


def delete(sid: str) -> None:
    s = get(sid)
    if s.load().get("status") not in ("stopped", "ended", "error"):
        raise RuntimeError("Stop the session first.")
    with _reg_lock:
        _sessions.pop(sid, None)
    shutil.rmtree(s.dir, ignore_errors=True)


def clip_that(sid: str, seconds: float = 30.0, after: float = 4.0) -> dict | None:
    s = get(sid)
    t = s.t()
    return s.add_mark(t - 3, "manual", 10.0, f"Clip that (last {int(seconds)} s)", seconds - 3, after + 3)


# ---- recorder ---------------------------------------------------------------------

def _resolve(s: Session) -> str:
    import yt_dlp
    q = s.state.get("quality", "720")
    fmt = "best" if q == "best" else f"best[height<={q}]/best"
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "format": fmt, "noplaylist": True}) as y:
        info = y.extract_info(s.state["url"], download=False)
    if info.get("is_live") is False:
        raise RuntimeError("not currently live")
    title = info.get("description") if s.state["platform"] == "twitch" else info.get("title")
    s.update(title=(title or info.get("title") or "")[:140], channel=info.get("uploader") or s.state["channel"])
    return info["url"]


def _recorder(s: Session) -> None:
    seg_dir = s.dir / "seg"
    run_no = 0
    try:
        while not s.stop_evt.is_set():
            try:
                hls = _resolve(s)
            except Exception as e:
                offline = "not currently live" in str(e).lower() or "offline" in str(e).lower()
                s.update(status="offline" if offline else "retrying")
                s.log("Stream is offline, checking again in 60 s" if offline else f"Can't open stream: {str(e)[:160]}")
                s.stop_evt.wait(60 if offline else 20)
                continue
            run_no += 1
            seglist = s.dir / f"seglist_{run_no:03d}.csv"
            err = open(s.dir / "ffmpeg.log", "ab")
            # Twitch stitches ads in with their own timestamps (they jump forwards and backwards), so segments
            # are cut by the wall clock and named after it; that clock is the session timeline.
            # (no -reconnect flags: they make ffmpeg hang on HLS; this loop reconnects instead)
            src = subprocess.Popen([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", hls, "-map", "0:v:0?",
                                    "-map", "0:a:0?", "-c", "copy", "-f", "mpegts", "pipe:1"],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, creationflags=NO_WINDOW)
            seg = subprocess.Popen([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "mpegts", "-i", "pipe:0",
                                    "-map", "0", "-c", "copy", "-f", "segment", "-segment_time", str(SEG_SECONDS),
                                    "-segment_atclocktime", "1", "-strftime", "1", "-reset_timestamps", "1",
                                    "-segment_list", str(seglist), "-segment_list_type", "csv",
                                    "-segment_list_flags", "+live", str(seg_dir / f"r{run_no}_%Y%m%d-%H%M%S.ts")],
                                   stdin=src.stdout, stdout=subprocess.DEVNULL, stderr=err, creationflags=NO_WINDOW)
            src.stdout.close()
            s.proc = src
            s.update(status="recording")
            s.log("Recording started")
            seen = 0
            while True:
                done = seg.poll() is not None
                rows = _read_csv(seglist)
                for i, (name, a, b) in enumerate(rows[seen:], start=seen):
                    t0 = _wall_of(name) - s.state["started"]
                    d = b - a
                    if not 0 < d <= SEG_SECONDS * 1.6:      # ad segment with broken timestamps
                        d = SEG_SECONDS
                    _on_segment(s, {"file": name, "t0": round(t0, 2), "dur": round(d, 2)})
                seen = len(rows)
                if done or s.stop_evt.is_set():
                    break
                time.sleep(2)
            if s.stop_evt.is_set():
                try:
                    seg.wait(15)
                    for name, a, b in _read_csv(seglist)[seen:]:
                        _on_segment(s, {"file": name, "t0": round(_wall_of(name) - s.state["started"], 2),
                                        "dur": round(min(max(b - a, 0.1), SEG_SECONDS * 1.6), 2)})
                except subprocess.TimeoutExpired:
                    seg.kill()
            if src.poll() is None:
                src.kill()
            err.close()
            if s.stop_evt.is_set():
                break
            s.log("Stream connection closed, reconnecting…")
            s.stop_evt.wait(5)
    except Exception as e:
        s.update(status="error", error=str(e))
        s.log("ERROR: " + str(e))
        (s.dir / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        return
    if s.load().get("status") != "error":
        s.update(status="stopped")


def _wall_of(name: str) -> float:
    """Wall-clock start of a segment from its name (r1_20261203-150931.ts)."""
    return time.mktime(time.strptime(re.search(r"(\d{8}-\d{6})", name).group(1), "%Y%m%d-%H%M%S"))


def _read_csv(p: Path) -> list[tuple[str, float, float]]:
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.strip().split(",")
        if len(parts) >= 3:
            try:
                out.append((parts[0], float(parts[1]), float(parts[2])))
            except ValueError:
                pass
    return out


def _on_segment(s: Session, seg: dict) -> None:
    st = s.state
    segs = st["segments"]
    segs.append(seg)
    keep_from = seg["t0"] + seg["dur"] - st["buffer_minutes"] * 60
    # never drop a segment a waiting mark still needs
    need = min([m["start"] for m in st.get("marks", []) if m["status"] == "waiting"], default=1e18)
    while segs and segs[0]["t0"] + segs[0]["dur"] < min(keep_from, need):
        old = segs.pop(0)
        try:
            (s.dir / "seg" / old["file"]).unlink()
        except OSError:
            pass
    s.update(force=False, segments=segs, covered=round(seg["t0"] + seg["dur"], 2),
             buffer_from=segs[0]["t0"] if segs else 0.0, recorded=round(st.get("recorded", 0) + seg["dur"], 1))
    if st.get("audio"):
        try:
            _audio_detect(s, seg)
        except Exception as e:  # detection must never stop recording
            s.log(f"Audio check failed: {str(e)[:120]}")


# ---- audio detector ----------------------------------------------------------------

def _audio_detect(s: Session, seg: dict) -> None:
    p = subprocess.run([FFMPEG, "-v", "error", "-i", str(s.dir / "seg" / seg["file"]), "-vn", "-ac", "1",
                        "-ar", "8000", "-f", "s16le", "-"], capture_output=True, creationflags=NO_WINDOW)
    a = np.frombuffer(p.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    if a.size < 8000:
        return
    n = a.size // 8000
    rms = np.sqrt(np.mean(a[: n * 8000].reshape(n, 8000) ** 2, axis=1) + 1e-10)
    db = 20 * np.log10(rms)
    hist = [d for _, d in s.audio_db]
    for i, d in enumerate(db):
        s.audio_db.append((seg["t0"] + i, float(d)))
    if len(hist) < 60:          # need a minute of "normal" first
        return
    base = statistics.median(hist[-300:])
    thr = SENS.get(s.state.get("sensitivity", "normal"), SENS["normal"])[2]
    for i in range(1, len(db) - 1):
        peak = float(db[i])
        if peak >= base + thr and peak > -28 and float(np.mean(db[i - 1:i + 2])) >= base + thr - 3:
            t = seg["t0"] + i
            if _cooldown_ok(s, t, 40):
                s.add_mark(t, "audio", round(peak - base, 1), f"Loud moment (+{peak - base:.0f} dB)", 22, 10)
            break


def _cooldown_ok(s: Session, t: float, gap: float) -> bool:
    return all(abs(m["t"] - t) >= gap for m in s.state.get("marks", []) if m["kind"] != "manual")


# ---- Twitch chat detector -----------------------------------------------------------

def _twitch_chat(s: Session) -> None:
    ch = s.state["channel"].lower()
    while not s.stop_evt.is_set():
        try:
            sock = socket.create_connection(("irc.chat.twitch.tv", 6667), timeout=5)
            sock.sendall(f"NICK justinfan{uuid.uuid4().int % 90000 + 10000}\r\nJOIN #{ch}\r\n".encode())
            s.log(f"Reading #{ch} chat (read-only)")
            buf, bucket_t, count, words = b"", _now(), 0, collections.Counter()
            while not s.stop_evt.is_set():
                try:
                    data = sock.recv(8192)
                    if not data:
                        raise ConnectionError("chat closed")
                    buf += data
                except socket.timeout:
                    data = b""
                *lines, buf = buf.split(b"\r\n")
                for line in lines:
                    if line.startswith(b"PING"):
                        sock.sendall(b"PONG :tmi.twitch.tv\r\n")
                    elif b" PRIVMSG " in line:
                        count += 1
                        msg = line.decode("utf-8", "replace").split(" :", 1)[-1].lower()
                        for w in set(re.findall(r"[\w?]+|[\U0001F300-\U0001FAFF]", msg)):
                            if w in HYPE:
                                words[w] += 1
                if _now() - bucket_t >= CHAT_WINDOW:
                    _chat_bucket(s, bucket_t, count, words)
                    bucket_t, count, words = _now(), 0, collections.Counter()
            sock.close()
        except Exception as e:
            if s.stop_evt.is_set():
                break
            s.log(f"Chat disconnected ({str(e)[:80]}), reconnecting in 10 s")
            s.stop_evt.wait(10)


def _chat_bucket(s: Session, wall0: float, count: int, words: collections.Counter) -> None:
    hist = [c for _, c, _ in s.chat_buckets]
    t = wall0 + CHAT_WINDOW - s.state["started"]
    s.chat_buckets.append((t, count, words.most_common(3)))
    rate = [[round(tt, 1), c] for tt, c, _ in list(s.chat_buckets)[-120:]]
    s.update(force=False, chat_rate=rate, chat_total=s.state.get("chat_total", 0) + count)
    if len(hist) < 12:          # a minute of baseline first
        return
    base = max(statistics.median(hist[-36:]), 1.0)
    ratio, min_msgs, _ = SENS.get(s.state.get("sensitivity", "normal"), SENS["normal"])
    hype = sum(words.values()) / max(count, 1)
    score = count / base * (1 + hype)
    if count >= min_msgs and count >= base * ratio and _cooldown_ok(s, t, 45):
        top = " ".join(w for w, _ in words.most_common(3)) or "chat spike"
        # viewers react a few seconds after the moment: look back further than forward
        s.add_mark(t - CHAT_WINDOW, "chat", round(score, 1), f"Chat ×{count / base:.1f} · {top}", 25, 8)


# ---- turning marks into clips ---------------------------------------------------------

def _mark_worker(s: Session) -> None:
    """Cut each mark out of the buffer once it is recorded; in Auto mode, send it to the Clip Engine."""
    while True:
        st = s.load()
        for m in st.get("marks", []):
            if m["status"] == "waiting" and st.get("covered", 0) >= m["end"]:
                try:
                    f = cut(s, m)
                    s.set_mark(m["id"], status="ready", file=f.name)
                    if st.get("mode") == "auto":
                        make_clip(s.id, m["id"])
                except Exception as e:
                    s.set_mark(m["id"], status="failed", error=str(e)[:200])
                    s.log(f"Couldn't cut #{m['id']}: {str(e)[:160]}")
        if s.stop_evt.is_set() and not any(m["status"] == "waiting" for m in st.get("marks", [])):
            time.sleep(3)   # let the recorder finish its last segment
            shutil.rmtree(s.dir / "seg", ignore_errors=True)       # the buffer is only useful while live
            s.update(segments=[], buffer_from=s.state.get("covered", 0))
            return
        if s.stop_evt.is_set():   # stopped: cut what is recorded, drop the rest
            for m in st.get("marks", []):
                if m["status"] == "waiting" and st.get("covered", 0) < m["end"]:
                    m_end = st.get("covered", 0)
                    if m_end - m["start"] >= 8:
                        s.set_mark(m["id"], end=m_end)
                    else:
                        s.set_mark(m["id"], status="failed", error="stream stopped before this was recorded")
        time.sleep(2)


def cut(s: Session, m: dict) -> Path:
    st = s.load()
    segs = [g for g in st["segments"] if g["t0"] + g["dur"] > m["start"] and g["t0"] < m["end"]]
    if not segs:
        raise RuntimeError("that part of the stream is no longer in the buffer")
    lst = s.dir / f"mark_{m['id']}.txt"
    lst.write_text("".join(f"file '{(s.dir / 'seg' / g['file']).as_posix()}'\n" for g in segs), encoding="utf-8")
    out = s.dir / f"mark_{m['id']}.mp4"
    off = max(0.0, m["start"] - segs[0]["t0"])
    run([FFMPEG, "-hide_banner", "-y", "-f", "concat", "-safe", "0", "-ss", f"{off:.2f}", "-i", str(lst),
         "-t", f"{m['end'] - m['start']:.2f}", "-c", "copy", "-movflags", "+faststart", str(out)])
    lst.unlink(missing_ok=True)
    try:
        run([FFMPEG, "-hide_banner", "-y", "-ss", f"{min(m['t'] - m['start'], 5):.1f}", "-i", str(out),
             "-frames:v", "1", "-vf", "scale=320:-2", str(s.dir / f"mark_{m['id']}.jpg")])
    except RuntimeError:
        pass
    return out


def make_clip(sid: str, mid: int) -> str:
    """Send a recorded mark to the Clip Engine: transcribe, hook title, 9:16 render."""
    from . import jobs
    s = get(sid)
    st = s.load()
    m = next(x for x in st["marks"] if x["id"] == mid)
    if m.get("job"):
        return m["job"]
    if m["status"] != "ready":
        raise RuntimeError("This moment isn't recorded yet.")
    dur = m["end"] - m["start"]
    settings = load_settings() | {"num_clips": 1, "min_seconds": max(8, min(20, int(dur * 0.5))),
                                  "max_seconds": max(15, int(dur))}
    title = f"{st['channel']} live · {time.strftime('%H:%M', time.localtime(m['wall']))} · {m['label']}"
    job = jobs.create(url=st["url"], upload_name=title, settings=settings)
    dest = job.dir / "source.mp4"
    shutil.copy2(s.dir / m["file"], dest)
    job.save(live={"session": sid, "mark": mid})
    s.set_mark(mid, status="clipping", job=job.id)
    jobs.start_thread(jobs.analyze, job, dest, True)
    s.log(f"#{mid} sent to the Clip Engine")
    return job.id
