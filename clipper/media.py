"""Downloading, probing and small ffmpeg helpers."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .config import FFMPEG, FFPROBE

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if p.returncode != 0:
        tail = "\n".join(p.stderr.strip().splitlines()[-15:])
        raise RuntimeError(f"{Path(cmd[0]).name} failed:\n{tail}")
    return p


def probe(path: Path) -> dict:
    out = run([FFPROBE, "-v", "error", "-print_format", "json", "-show_format",
               "-show_streams", str(path)]).stdout
    info = json.loads(out)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    if v is None:
        raise RuntimeError("No video stream found in the file.")
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = abs(int(sd["rotation"]))
    if rot in (90, 270):
        w, h = h, w
    num, den = (v.get("avg_frame_rate") or "30/1").split("/")
    fps = float(num) / float(den) if float(den) else 30.0
    return {
        "width": w,
        "height": h,
        "fps": fps or 30.0,
        "duration": float(info["format"].get("duration") or v.get("duration") or 0),
        "has_audio": any(s["codec_type"] == "audio" for s in info["streams"]),
    }


def download(url: str, dest_dir: Path, progress=None) -> Path:
    """Download a video URL with yt-dlp as source.mp4 (max 1080p)."""
    import yt_dlp

    def hook(d):
        if progress and d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if total:
                progress(d.get("downloaded_bytes", 0) / total)

    opts = {
        "outtmpl": str(dest_dir / "source.%(ext)s"),
        "format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/bv*[height<=1080]+ba/b",
        "merge_output_format": "mp4",
        "ffmpeg_location": str(Path(FFMPEG).parent),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "progress_hooks": [hook],
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if info.get("entries"):           # search / playlist wrapper: use the first video
            info = next(e for e in info["entries"] if e)
        title = info.get("title") or "video"
    keep = ("title", "uploader", "channel", "view_count", "like_count", "comment_count", "repost_count",
            "upload_date", "duration", "description", "tags", "webpage_url", "extractor_key")
    meta = {k: info.get(k) for k in keep}
    (dest_dir / "source_info.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    files = sorted(dest_dir.glob("source.*"), key=lambda p: p.stat().st_size, reverse=True)
    if not files:
        raise RuntimeError("Download finished but no file was found.")
    (dest_dir / "source_title.txt").write_text(title, encoding="utf-8")
    return files[0]


def extract_audio(src: Path, wav: Path, max_seconds: float | None = None) -> None:
    limit = ["-t", str(max_seconds)] if max_seconds else []
    run([FFMPEG, "-hide_banner", "-y", "-i", str(src), *limit, "-vn", "-ac", "1", "-ar", "16000",
         "-c:a", "pcm_s16le", str(wav)])


def thumbnail(src: Path, t: float, out: Path) -> None:
    run([FFMPEG, "-hide_banner", "-y", "-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1",
         "-vf", "scale=360:-2", "-q:v", "4", str(out)])
