#!/usr/bin/env python3
"""Generate the synthetic test clip: eight shots with hard cuts, four of them faster than 1.2 s.

    make_sample_video.py OUT.mp4 [--size 1280x720] [--fps 30] [--no-audio]

Writes OUT.mp4 and OUT.cuts.json (the exact shot boundaries the clip was built with).
Needs only ffmpeg's lavfi test sources, so no media files are checked into the repository.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

# (lavfi source, seconds). Neighbours differ strongly so every join is an unambiguous hard cut.
SEGMENTS = (
    ("testsrc2", 2.0),
    ("color=c=0x1b3a5c", 1.5),
    ("smptebars", 0.5),
    ("mandelbrot", 0.4),
    ("rgbtestsrc", 0.6),
    ("color=c=0xd9a441", 2.0),
    ("yuvtestsrc", 0.8),
    ("testsrc", 2.2),
)
FAST_CUT_SECONDS = 1.2


def shot_boundaries() -> list[dict[str, float]]:
    shots, start = [], 0.0
    for _, seconds in SEGMENTS:
        end = round(start + seconds, 3)
        shots.append({"start": start, "end": end})
        start = end
    return shots


def build(out: Path, size: str = "1280x720", fps: int = 30, audio: bool = True, ffmpeg: str | None = None) -> Path:
    ffmpeg = ffmpeg or os.environ.get("SHOTNOTE_FFMPEG") or shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("ffmpeg not found")
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    for source, seconds in SEGMENTS:
        sep = ":" if "=" in source else "="
        cmd += ["-f", "lavfi", "-t", f"{seconds}", "-i", f"{source}{sep}size={size}:rate={fps}"]
    total = sum(seconds for _, seconds in SEGMENTS)
    labels = "".join(f"[{i}:v]" for i in range(len(SEGMENTS)))
    graph = f"{labels}concat=n={len(SEGMENTS)}:v=1:a=0,format=yuv420p[v]"
    if audio:
        cmd += ["-f", "lavfi", "-t", f"{total}", "-i", "sine=frequency=440:sample_rate=48000"]
    cmd += ["-filter_complex", graph, "-map", "[v]"]
    if audio:
        cmd += ["-map", f"{len(SEGMENTS)}:a", "-c:a", "aac", "-b:a", "96k"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-g", str(fps), "-movflags", "+faststart", str(out)]
    out.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise SystemExit(f"ffmpeg failed:\n{proc.stderr[-2000:]}")
    width, height = (int(n) for n in size.split("x"))
    out.with_suffix(".cuts.json").write_text(
        json.dumps(
            {"duration": total, "fps": fps, "width": width, "height": height, "has_audio": audio,
             "fast_cut_seconds": FAST_CUT_SECONDS, "shots": shot_boundaries()},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--size", default="1280x720", help="WIDTHxHEIGHT (default 1280x720; try 720x1280 for portrait)")
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--no-audio", action="store_true")
    args = parser.parse_args(argv)
    print(build(args.out, args.size, args.fps, not args.no_audio))
    return 0


if __name__ == "__main__":
    sys.exit(main())
