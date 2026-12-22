"""Shared test helpers: repo paths, a script runner, the synthetic clip and frame grabs."""

from __future__ import annotations

import atexit
import functools
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "skills" / "shotnote" / "scripts"
FIXTURES = REPO / "tests" / "fixtures"

# A libass-enabled ffmpeg placed at .tools/ffmpeg/ffmpeg is used when SHOTNOTE_FFMPEG is unset.
_LOCAL_FFMPEG = REPO / ".tools" / "ffmpeg" / "ffmpeg"
if "SHOTNOTE_FFMPEG" not in os.environ and _LOCAL_FFMPEG.is_file():
    os.environ["SHOTNOTE_FFMPEG"] = str(_LOCAL_FFMPEG)

for _path in (SCRIPTS, REPO / "tests"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import _common  # noqa: E402
import make_sample_video  # noqa: E402


def run_script(name: str, *args: object, check: bool = True, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """Run skills/shotnote/scripts/<name> as a user would. With check, a non-zero exit fails the test."""
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / name), *map(str, args)],
        capture_output=True, text=True, encoding="utf-8", env={**os.environ, **(env or {})},
    )
    if check and proc.returncode != 0:
        raise AssertionError(f"{name} exited {proc.returncode}\n--- stdout\n{proc.stdout}\n--- stderr\n{proc.stderr}")
    return proc


@functools.lru_cache(maxsize=None)
def session_dir() -> Path:
    """A directory that lives for the whole test run. SHOTNOTE_TEST_OUT keeps it for inspection."""
    keep = os.environ.get("SHOTNOTE_TEST_OUT")
    if keep:
        path = Path(keep).resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path
    path = Path(tempfile.mkdtemp(prefix="shotnote-test-"))
    atexit.register(shutil.rmtree, path, ignore_errors=True)
    return path


@functools.lru_cache(maxsize=None)
def sample_video(size: str = "1280x720", audio: bool = True) -> Path:
    """The synthetic clip from make_sample_video.py, built once per test run."""
    name = f"sample_{size}{'' if audio else '_silent'}.mp4"
    return make_sample_video.build(session_dir() / name, size=size, audio=audio)


def sample_cuts() -> list[dict[str, float]]:
    return make_sample_video.shot_boundaries()


@functools.lru_cache(maxsize=None)
def libass_ffmpeg() -> str | None:
    try:
        return _common.find_ffmpeg(require_filters=("ass",))
    except _common.ShotnoteError:
        return None


requires_libass = unittest.skipUnless(
    libass_ffmpeg(), "no libass-enabled ffmpeg found (set SHOTNOTE_FFMPEG or add .tools/ffmpeg/ffmpeg)"
)


def gray_frame(video: Path, seconds: float, crop: str | None = None) -> bytes:
    """The frame shown at `seconds` (optionally cropped), 320 px wide, as 8-bit gray bytes."""
    chain = ",".join(filter(None, [crop, "scale=320:-2", "format=gray"]))
    proc = subprocess.run(
        [_common.find_ffmpeg(), "-hide_banner", "-loglevel", "error", "-ss", f"{seconds:.3f}",
         "-i", str(video), "-frames:v", "1", "-vf", chain, "-f", "rawvideo", "-"],
        capture_output=True,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise AssertionError(f"could not read a frame at {seconds}s from {video}: {proc.stderr.decode(errors='replace')}")
    return proc.stdout


def mean_abs_diff(a: bytes, b: bytes) -> float:
    """Average per-pixel difference of two gray frames, 0 (identical) to 255."""
    if len(a) != len(b) or not a:
        raise AssertionError(f"frames differ in size: {len(a)} vs {len(b)}")
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def grab_frame(video: Path, seconds: float, out: Path) -> Path:
    """Save the frame shown at `seconds` as an image."""
    out.parent.mkdir(parents=True, exist_ok=True)
    _common.run([_common.find_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
                 "-ss", f"{seconds:.3f}", "-i", str(video), "-frames:v", "1", "-q:v", "2", str(out)])
    return out
