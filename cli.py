"""Command-line version of the Clip Engine.

  .venv\\Scripts\\python cli.py "C:\\path\\video.mp4"          # analyze + render all
  .venv\\Scripts\\python cli.py https://youtu.be/...  --clips 4
  .venv\\Scripts\\python cli.py video.mp4 --analyze-only
"""
from __future__ import annotations

import argparse
import shutil
import time
from pathlib import Path

from clipper import jobs
from clipper.config import load_settings


def main() -> None:
    ap = argparse.ArgumentParser(description="Turn a long video into vertical captioned clips.")
    ap.add_argument("source", help="video file path or URL")
    ap.add_argument("--clips", type=int, help="number of clips")
    ap.add_argument("--min", type=int, dest="min_seconds")
    ap.add_argument("--max", type=int, dest="max_seconds")
    ap.add_argument("--layout", choices=["auto", "track", "fit", "center"])
    ap.add_argument("--analyze-only", action="store_true")
    a = ap.parse_args()

    s = load_settings()
    if a.clips:
        s["num_clips"] = a.clips
    for k in ("min_seconds", "max_seconds", "layout"):
        if getattr(a, k):
            s[k] = getattr(a, k)

    p = Path(a.source)
    if p.exists():
        job = jobs.create(upload_name=p.stem, settings=s)
        local = job.dir / ("source" + p.suffix.lower())
        shutil.copy2(p, local)
    else:
        job = jobs.create(url=a.source, settings=s)
        local = None
    print("Job", job.id)
    t0 = time.time()
    jobs.analyze(job, local)
    d = job.load()
    if d["status"] == "error":
        raise SystemExit(d["error"])
    print(f"Analyzed in {time.time() - t0:.0f}s with the {d['engine']} picker:")
    for m in d["moments"]:
        print(f"  #{m['id']} [{m['start']:.1f}-{m['end']:.1f}] score={m.get('score')} {m['title']}")
    if a.analyze_only:
        return
    jobs.render_moments(job)
    d = job.load()
    if d["status"] == "error":
        raise SystemExit(d["error"])
    print("\n".join(d["log"][-len(d["moments"]) - 1:]))


if __name__ == "__main__":
    main()
