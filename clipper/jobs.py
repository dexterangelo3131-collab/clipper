"""Job pipeline: source -> transcript -> moments -> rendered clips.

Each job lives in workspace/<job_id>/ with job.json holding its state, so the
dashboard survives restarts.
"""
from __future__ import annotations

import json
import shutil
import threading
import time
import traceback
import uuid
from pathlib import Path

from . import capcut, media, moments, render
from .config import EXPORT_DIR, WORKSPACE, load_settings
from .transcribe import all_words, transcribe


def _capcut_finish(job) -> None:
    """List new CapCut projects. An open CapCut usually finds them by itself within a few seconds."""
    for _ in range(8):
        if capcut.register_pending(job.log):
            return
        time.sleep(1)
    job.log("CapCut hasn't listed the new project yet: close CapCut, then press 'Add to CapCut'.")

_lock = threading.Lock()
_queue_lock = threading.Lock()   # one heavy job at a time: this laptop has 2 cores
_raw_lock = threading.Lock()     # raw cuts (light) run beside renders, one at a time


class Job:
    def __init__(self, job_id: str):
        self.id = job_id
        self.dir = WORKSPACE / job_id
        self.file = self.dir / "job.json"

    # ---- state -------------------------------------------------------------
    def load(self) -> dict:
        return json.loads(self.file.read_text(encoding="utf-8"))

    def save(self, **updates) -> dict:
        with _lock:
            data = self.load() if self.file.exists() else {}
            data.update(updates)
            data["updated"] = time.time()
            self.file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            return data

    def log(self, msg: str) -> None:
        with _lock:
            data = self.load()
            data.setdefault("log", []).append(f"{time.strftime('%H:%M:%S')} {msg}")
            data["log"] = data["log"][-60:]
            self.file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def stage(self, stage: str, progress: float = 0.0) -> None:
        self.save(stage=stage, progress=round(progress, 3))

    @property
    def source(self) -> Path | None:
        d = self.load()
        return self.dir / d["source"] if d.get("source") else None


def create(url: str | None = None, upload_name: str | None = None, settings: dict | None = None) -> Job:
    job = Job(time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4])
    job.dir.mkdir(parents=True)
    job.save(id=job.id, created=time.time(), url=url, title=upload_name or url or "video",
             stage="queued", progress=0.0, status="running", settings=settings or load_settings(),
             moments=[], log=[])
    return job


def list_jobs() -> list[dict]:
    out = []
    for d in sorted(WORKSPACE.iterdir(), reverse=True):
        f = d / "job.json"
        if f.exists():
            j = json.loads(f.read_text(encoding="utf-8"))
            out.append({k: j.get(k) for k in ("id", "title", "stage", "status", "progress", "created", "engine")}
                       | {"clips": len(j.get("moments", [])),
                          "rendered": sum(1 for m in j.get("moments", []) if m.get("file"))})
    return out


def get(job_id: str) -> Job:
    job = Job(job_id)
    if not job.file.exists():
        raise KeyError(job_id)
    return job


# ---- pipeline ---------------------------------------------------------------

def analyze(job: Job, local_file: Path | None = None, then_render: bool = False) -> None:
    """Download/import, transcribe and pick moments (then render them if asked). Background thread."""
    _analyze(job, local_file)
    if then_render and job.load().get("status") == "ready" and job.load().get("moments"):
        render_moments(job)


def _analyze(job: Job, local_file: Path | None = None) -> None:
    try:
        with _queue_lock:
            data = job.load()
            s = data["settings"]
            if local_file is None:
                job.stage("downloading")
                job.log(f"Downloading {data['url']}")
                src = media.download(data["url"], job.dir, progress=lambda p: job.stage("downloading", p))
                t = job.dir / "source_title.txt"
                if t.exists():
                    job.save(title=t.read_text(encoding="utf-8"))
            else:
                src = local_file
            info = media.probe(src)
            job.save(source=src.name, info=info)
            job.log(f"Source: {info['width']}x{info['height']}, {info['duration']:.0f}s")

            job.stage("transcribing")
            t0 = time.time()
            wav = job.dir / "audio.wav"
            if not wav.exists():
                media.extract_audio(src, wav)
            tr = transcribe(wav, job.dir / "transcript.json", s["whisper_model"], s.get("language"),
                            progress=lambda p: job.stage("transcribing", p))
            job.log(f"Transcribed {len(tr['segments'])} lines ({tr['language']}) in {time.time() - t0:.0f}s")

            job.stage("finding moments")
            clips, engine = moments.find_moments(tr, s, log=job.log, wav=wav, hunt=s.get("hunt"))
            for c in clips:
                thumb = job.dir / f"thumb_{c['id']}.jpg"
                try:
                    media.thumbnail(src, c["start"] + 1.0, thumb)
                    c["thumb"] = thumb.name
                except RuntimeError:
                    pass
            job.save(moments=clips, engine=engine, stage="ready", progress=1.0, status="ready")
            job.log(f"Found {len(clips)} moments using the {'AI' if engine == 'claude' else 'offline'} picker")
    except Exception as e:
        job.save(status="error", stage="error", error=str(e))
        job.log("ERROR: " + str(e))
        (job.dir / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")


def render_moments(job: Job, ids: list[int] | None = None, capcut_export: bool | None = None) -> None:
    """Render selected moments (all if ids is None). Runs in a background thread."""
    try:
        with _queue_lock:
            data = job.load()
            s = data["settings"]
            want_capcut = s.get("capcut_export", False) if capcut_export is None else capcut_export
            src = job.dir / data["source"]
            info = data["info"]
            words = all_words(json.loads((job.dir / "transcript.json").read_text(encoding="utf-8")))
            todo = [m for m in data["moments"] if ids is None or m["id"] in ids]
            job.save(status="rendering")
            export = EXPORT_DIR / render.safe_name(data.get("title") or job.id)
            export.mkdir(parents=True, exist_ok=True)
            for n, m in enumerate(todo):
                job.stage(f"rendering clip {n + 1}/{len(todo)}", n / max(len(todo), 1))
                name = f"{m['id']:02d} - {render.safe_name(m.get('title', 'clip'))}.mp4"
                out = job.dir / "clips" / name
                out.parent.mkdir(exist_ok=True)
                t0 = time.time()
                work = job.dir / "clips" / f"work_{m['id']}"
                meta = render.render_clip(src, info, words, m, s, work, out)
                shutil.copy2(out, export / name)
                _update_moment(job, m["id"], file=f"clips/{name}", layout=meta["layout"], sfx_used=meta.get("sfx", []),
                               music_used=meta.get("music"), rendered_seconds=meta.get("duration"))
                job.log(f"Rendered #{m['id']} ({meta['layout']}) in {time.time() - t0:.0f}s"
                        + (f", {len(meta['sfx'])} SFX" if meta.get("sfx") else "")
                        + (f", music: {meta['music']}" if meta.get("music") else "")
                        + (f", {meta['cuts']} jump cuts" if meta.get("cuts") else ""))
                if want_capcut:
                    _capcut_one(job, src, info, words, m, s, work)
            if want_capcut:
                _capcut_finish(job)
            job.save(status="ready", stage="done", progress=1.0, export_dir=str(export))
            job.log(f"Saved to {export}")
    except Exception as e:
        job.save(status="error", stage="error", error=str(e))
        job.log("ERROR: " + str(e))
        (job.dir / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")


def _capcut_one(job: Job, src: Path, info: dict, words: list[dict], m: dict, s: dict, work: Path) -> None:
    try:
        clean = work / "clean.mp4"
        render.render_clip(src, info, words, m, s, work, clean, clean=True)
        cues = render.clip_cues(m, words, bool(s.get("show_title", True) and m.get("title")),
                                s.get("sfx_density", "normal")) if s.get("sfx", True) else []
        res = capcut.export_clip(clean, words, m, s, cues, job.log)
        _update_moment(job, m["id"], capcut=res["name"])
    except Exception as e:  # never fail the normal render because of CapCut
        job.log(f"CapCut export for #{m['id']} failed: {e}")


def recover_interrupted() -> list[str]:
    """At startup: a job still marked running/rendering was cut off when Clipper closed. Make it usable again."""
    fixed = []
    for f in WORKSPACE.glob("*/job.json"):
        try:
            job = Job(f.parent.name)
            data = job.load()
            if data.get("status") not in ("running", "rendering"):
                continue
            ok = bool(data.get("moments"))
            job.save(status="ready" if ok else "error", stage="interrupted", progress=0,
                     **({} if ok else {"error": "Clipper was closed while this was running. Start it again."}))
            job.log("Interrupted: Clipper was closed or restarted while this was running. "
                    + ("Clips not rendered yet can be rendered again." if ok else ""))
            fixed.append(job.id)
        except Exception:  # noqa: BLE001 - one bad job file must not stop startup
            continue
    return fixed


def export_source_clip(job: Job, mid: int, kind: str = "raw", pad: float = 0.0) -> Path:
    """Unedited files for editing by hand.

    kind="raw":   the moment cut straight from the source (original size, framing and sound), with `pad` extra
                  seconds before/after as editing handles.
    kind="clean": the 9:16 reframe only (face tracking / layout + colour match), no captions, title, effects,
                  SFX or music.
    Saved next to the clip and in the export folder's "raw" subfolder; reused while the times don't change.
    """
    from .config import FFMPEG
    # a raw cut is a quick copy, so it doesn't wait behind a running render; a clean 9:16 is a full render and queues
    with (_raw_lock if kind == "raw" else _queue_lock):
        data = job.load()
        m = next((x for x in data["moments"] if x["id"] == mid), None)
        if m is None:
            raise ValueError("unknown moment")
        src = job.dir / data["source"]
        info = data["info"]
        dur = float(info.get("duration") or 0) or 1e9
        pad = max(0.0, min(float(pad or 0), 10.0)) if kind == "raw" else 0.0
        a, b = max(0.0, float(m["start"]) - pad), min(dur, float(m["end"]) + pad)
        tag = "RAW" if kind == "raw" else "CLEAN 9x16"
        name = (f"{m['id']:02d} - {render.safe_name(m.get('title', 'clip'))} - {tag}"
                f"{f' +{pad:g}s' if pad else ''}.mp4")
        folder = job.dir / "clips" / "raw"
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / name
        key = f"{kind}:{a:.2f}-{b:.2f}"
        stamp = out.with_suffix(".key")
        slot = "clean" if kind == "clean" else ("raw_pad" if pad else "raw")

        def remember() -> None:   # lets the moment card show which raw files exist for its current times
            raws = dict(m.get("raw_files") or {})
            raws[slot] = {"file": out.relative_to(job.dir).as_posix(), "start": float(m["start"]),
                          "end": float(m["end"]), "pad": pad, "at": time.time()}
            _update_moment(job, mid, raw_files=raws)

        if out.exists() and stamp.exists() and stamp.read_text(encoding="utf-8") == key:
            remember()
            return out
        job.log(f"Exporting {tag.lower()} file for #{mid}…")
        if kind == "raw":
            audio = ["-c:a", "aac", "-b:a", "192k"] if info.get("has_audio", True) else ["-an"]
            render._run([FFMPEG, "-hide_banner", "-y", "-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i", str(src),
                         "-map", "0:v:0", "-map", "0:a:0?"], audio, out, folder)
        else:
            words = all_words(json.loads((job.dir / "transcript.json").read_text(encoding="utf-8")))
            render.render_clip(src, info, words, m, data["settings"], job.dir / "clips" / f"work_{mid}", out, clean=True)
        stamp.write_text(key, encoding="utf-8")
        remember()
        try:
            export = EXPORT_DIR / render.safe_name(data.get("title") or job.id) / "raw"
            export.mkdir(parents=True, exist_ok=True)
            shutil.copy2(out, export / name)
        except OSError:
            pass
        job.log(f"Saved {name}")
        return out


def capcut_moments(job: Job, ids: list[int] | None = None) -> None:
    """Build CapCut projects for moments (background thread)."""
    try:
        with _queue_lock:
            data = job.load()
            s = data["settings"]
            src = job.dir / data["source"]
            words = all_words(json.loads((job.dir / "transcript.json").read_text(encoding="utf-8")))
            todo = [m for m in data["moments"] if ids is None or m["id"] in ids]
            for n, m in enumerate(todo):
                job.stage(f"CapCut project {n + 1}/{len(todo)}", n / max(len(todo), 1))
                _capcut_one(job, src, data["info"], words, m, s, job.dir / "clips" / f"work_{m['id']}")
            _capcut_finish(job)
            job.save(status="ready", stage="done", progress=1.0)
    except Exception as e:
        job.save(status="error", stage="error", error=str(e))
        job.log("ERROR: " + str(e))


def render_variants(job: Job, mid: int, titles: list[str]) -> None:
    """A/B hooks: render the same clip once per hook title (A, B, C…), to post on different accounts.
    Background thread. The reframe plan is cached, so each extra version only costs the encode."""
    try:
        with _queue_lock:
            data = job.load()
            s = data["settings"]
            m = next(x for x in data["moments"] if x["id"] == mid)
            src = job.dir / data["source"]
            words = all_words(_transcript(job))
            export = EXPORT_DIR / render.safe_name(data.get("title") or job.id)
            export.mkdir(parents=True, exist_ok=True)
            out_list = []
            for n, title in enumerate(titles[:4]):
                letter = "ABCD"[n]
                job.stage(f"A/B version {letter} of clip #{mid}", n / len(titles))
                name = f"{mid:02d}{letter} - {render.safe_name(title)}.mp4"
                out = job.dir / "clips" / name
                out.parent.mkdir(exist_ok=True)
                render.render_clip(src, data["info"], words, {**m, "title": title}, s,
                                   job.dir / "clips" / f"work_{mid}", out)
                shutil.copy2(out, export / name)
                out_list.append({"letter": letter, "title": title, "file": f"clips/{name}"})
                job.log(f"Rendered #{mid} version {letter}: “{title}”")
            _update_moment(job, mid, variants=out_list)
            job.save(status="ready", stage="done", progress=1.0, export_dir=str(export))
    except Exception as e:
        job.save(status="error", stage="error", error=str(e))
        job.log("ERROR: " + str(e))


# ---- caption fixer: edit the transcript words a clip's captions are built from ----

def _transcript(job: Job) -> dict:
    return json.loads((job.dir / "transcript.json").read_text(encoding="utf-8"))


def clip_words(job: Job, mid: int) -> list[dict]:
    """Words inside a clip with their global index (position in the whole transcript)."""
    m = next((x for x in job.load()["moments"] if x["id"] == mid), None)
    if not m:
        raise KeyError(mid)
    return [{"i": i, "word": w["word"].strip(), "start": round(w["start"], 2), "end": round(w["end"], 2)}
            for i, w in enumerate(all_words(_transcript(job))) if m["start"] <= w["start"] < m["end"]]


def edit_words(job: Job, edits: dict) -> int:
    """edits: {global_index: new text}. Empty text deletes the word. Returns how many words changed."""
    with _lock:
        tr = _transcript(job)
        i, changed = 0, 0
        for seg in tr["segments"]:
            keep = []
            for w in seg["words"]:
                new = edits.get(str(i), edits.get(i))
                i += 1
                if new is None:
                    keep.append(w)
                    continue
                new = str(new).strip()
                changed += 1
                if new:
                    lead = " " if w["word"].startswith(" ") else ""
                    keep.append({**w, "word": lead + new})
            seg["words"] = keep
            seg["text"] = "".join(w["word"] for w in keep).strip()
        (job.dir / "transcript.json").write_text(json.dumps(tr, ensure_ascii=False), encoding="utf-8")
    return changed


def hunt_moments(job: Job, hunt: str, count: int = 5) -> None:
    """Moment Hunter: find more clips that match an instruction ("the funniest roasts") and add them to the job.
    Existing clips are kept; new ones that mostly overlap an existing clip are skipped. Background thread."""
    try:
        with _queue_lock:
            data = job.load()
            job.save(status="running")
            job.stage("hunting moments")
            job.log(f"Moment Hunter: “{hunt}”")
            tr = json.loads((job.dir / "transcript.json").read_text(encoding="utf-8"))
            ms = data["moments"]
            # ask for extra candidates: the ones that land on clips you already have get skipped below
            s = {**data["settings"], "num_clips": count + len(ms)}
            clips, engine = moments.find_moments(tr, s, log=job.log, wav=job.dir / "audio.wav", hunt=hunt)
            src = job.dir / data["source"]
            nid = max([m["id"] for m in ms], default=0)
            added = 0
            for c in clips:
                if added >= count:
                    break
                overlap = max((min(c["end"], m["end"]) - max(c["start"], m["start"]) for m in ms), default=0)
                if overlap > 0.5 * (c["end"] - c["start"]):
                    continue
                nid += 1
                c.update(id=nid, hunt=hunt)
                try:
                    media.thumbnail(src, c["start"] + 1.0, job.dir / f"thumb_{nid}.jpg")
                    c["thumb"] = f"thumb_{nid}.jpg"
                except RuntimeError:
                    pass
                ms.append(c)
                added += 1
            job.save(moments=ms, status="ready", stage="ready", progress=1.0)
            job.log(f"Moment Hunter added {added} new clip(s) using the {'AI' if engine == 'claude' else 'offline'} picker")
    except Exception as e:
        job.save(status="error", stage="error", error=str(e))
        job.log("ERROR: " + str(e))


def _update_moment(job: Job, mid: int, **fields) -> None:
    data = job.load()
    for m in data["moments"]:
        if m["id"] == mid:
            m.update(fields)
    job.save(moments=data["moments"])


def upsert_moment(job: Job, moment: dict) -> dict:
    """Add a manual clip or edit an existing one (start/end/title)."""
    data = job.load()
    ms = data["moments"]
    if moment.get("id"):
        for m in ms:
            if m["id"] == moment["id"]:
                for k in ("start", "end", "title"):
                    if k in moment:
                        m[k] = float(moment[k]) if k != "title" else str(moment[k])
                m.pop("file", None)
                job.save(moments=ms)
                return m
    new = {"id": max([m["id"] for m in ms], default=0) + 1, "start": float(moment["start"]),
           "end": float(moment["end"]), "title": moment.get("title") or "Manual clip",
           "score": None, "reason": "Manual clip", "manual": True}
    ms.append(new)
    job.save(moments=ms)
    return new


def delete_moment(job: Job, mid: int) -> None:
    data = job.load()
    job.save(moments=[m for m in data["moments"] if m["id"] != mid])


def start_thread(fn, *args) -> None:
    threading.Thread(target=fn, args=args, daemon=True).start()
