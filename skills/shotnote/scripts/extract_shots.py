#!/usr/bin/env python3
"""Split a reference video into shots and write shots.json plus keyframes.

    extract_shots.py INPUT [-o OUTDIR] [--from {auto,video,reav,rea-video}] [--video PATH]

INPUT is a video file, an http(s) URL (downloaded with yt-dlp), or a folder that reav or
rea-video already wrote for a video; the folder's own timecodes are then used as they are.
The output format is specified in ../references/data-formats.md.
"""

from __future__ import annotations

import argparse
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from bisect import bisect_left
from collections import Counter, deque
from dataclasses import dataclass
from operator import add, mul, sub
from pathlib import Path
from typing import Any, BinaryIO, Callable, Sequence

import importers
from _common import (
    EXIT_INVALID,
    EXIT_USAGE,
    FAST_CUT_SECONDS,
    ShotnoteError,
    VideoInfo,
    find_ffmpeg,
    find_ffprobe,
    format_timecode,
    probe_video,
    run,
    write_json,
)
from validate_annotations import SCHEMA_VERSION, validate_shots

DEFAULT_OUT_ROOT = "shotnote-out"
DEFAULT_THRESHOLD = 1.2
DEFAULT_MIN_SHOT = 0.2
DEFAULT_KEYFRAME_WIDTH = 640

THUMB_SIDE = 36
THUMB_BYTES = THUMB_SIDE * THUMB_SIDE * 3
THUMB_PIXELS = THUMB_SIDE * THUMB_SIDE

# What speaks for and against a cut at a frame, in log odds. Fitted by logistic regression to four fast trailers
# (8,600 frames, 225 cuts) whose boundaries were set by hand. Fits that left one trailer out did about as well on it.
# Every quantity is 0 for the same picture and about 1 for unrelated ones.
CUT_BIAS = -5.1
CUT_STEP = 3.4  # composition change from the frame before
CUT_LASTING = 6.5  # the same between the most alike pictures shortly before and after; low in flashes and fast motion
CUT_COLORS = 5.1  # share of the pixels that changed to another color
CUT_RESTLESS_BEFORE = -3.7  # largest step shortly before: the picture was changing like this anyway
CUT_RESTLESS_AFTER = -4.8  # mean step shortly after
CUT_SCALE = 4.0  # log odds per factor e of the score that --threshold is compared with
NEARBY = 1 / 6  # seconds on each side that count as "shortly" before and after
NEARBY_MAX = 0.7  # seconds; with few frames per second, more would take in the neighbouring shots
LASTING_REACH = 1 / 9  # seconds
SAME_PICTURE = 0.1  # composition change; below this a picture is back, so what came between was a flash
FLAT_SHIFT = 60.0  # 0-255 levels between a frame of one color and an unrelated picture

# Soft transitions, tuned on synthetic dissolves and checked for false alarms on real footage.
SOFT_HALF_WINDOW = 0.25  # seconds before and after the frame under test
NEW_COMPOSITION = 0.35  # 1 - correlation; needed between the pictures on either side
DISSOLVE_CHANGE = 8.0  # 0-255 levels between the two pictures
DISSOLVE_STEP = 0.25  # share of the change one frame may carry; more is a cut or a jolt
DISSOLVE_UNEXPLAINED = 0.2  # movement leaves far more of the change unexplained by a mix
FLAT_RANGE = 24  # brightest minus darkest value of a black or white frame

SEEK_GAP = 4.0  # decoding on is cheaper than a new seek up to about two keyframe intervals
SEEK_BACK = 12.0  # x264 puts a keyframe at least every 250 frames, which is about 10 s
FRAMES_PER_SEEK = 60  # gives the ffmpeg processes even portions
FRAMES_PER_PASS = 400  # when reading from the start; Windows allows 32 KB on a command line
TIME_MARGIN = 0.001

PROGRESS_GAP = 5.0  # seconds between two progress lines, at least
PROGRESS_SILENCE = 30.0  # seconds without one, at most

EXIT_INTERRUPTED = 130  # what a shell reports for Ctrl-C and for SIGTERM
EXIT_TERMINATED = 143
IMPORT_INSET = 0.05  # imported timecodes are rounded; stay this far inside the shot

REMOVE_REACH = 0.5  # seconds between a --remove-cut time and the boundary it means
ASSUMED_FRAME = 1 / 24  # seconds; for an imported analysis without its video
ENTRY_HINTS = {"transition", "transition_in"}  # importer hints about the boundary a shot starts with

# The raw video and image outputs default to a constant frame rate, which duplicates or drops frames
# of variable-rate video. The option that turns this off changed its name between ffmpeg versions;
# giving the frames constant-rate timestamps works with all of them.
RENUMBER = "settb=1/25,setpts=N,fps=25"

# Prints one line per frame to stdout. metadata=print lists only frames that carry metadata.
PRINT_PTS = "settb=1/1000000,metadata=mode=add:key=shotnote:value=1,metadata=mode=print:file=-"
PTS_LINE = re.compile(r"^frame:\d+\s+pts:(-?\d+)", re.M)

# ffmpeg goes by content, not by name: a text file called video.mp4 can be a playlist that pulls in files
# from anywhere on the disk. What an analysis folder brings along may only be opened as one of these.
SELF_CONTAINED_VIDEO = ("-format_whitelist", "mov,matroska,webm,avi,flv,ogg,mpeg,mpegts,asf,mxf,dv,gif,h264,hevc")
SELF_CONTAINED_STILL = ("-format_whitelist", "png_pipe,webp_pipe,bmp_pipe,tiff_pipe,gif")

THRESHOLD_HELP = f"""\
cut sensitivity: lower finds more cuts, higher finds fewer (default {DEFAULT_THRESHOLD}).
A frame scores high when its composition and colors differ from the frame before, when no picture
shortly before resembles one shortly after (a flash or a fast move does not pass this), and when
the picture was not changing like that anyway. Clear cuts score 2 to 14. {DEFAULT_THRESHOLD} is where missed and
false cuts balanced on four hand-checked trailers full of fast action. Try 0.9 when subtle cuts
are missed, 2 when flashes or camera shake split shots. Dissolves and fades through black or
white are found separately and listed in shots.json as detection.soft_transitions."""

ADD_CUT_HELP = """\
start a new shot at the frame nearest to this time; repeatable. Fix single boundaries with this and
--remove-cut; use --threshold only when cuts are missed or invented all over the video"""
REMOVE_CUT_HELP = f"""\
join the two shots at the boundary nearest to this time, at most {REMOVE_REACH} s away; repeatable.
Every run starts from the detected boundaries, so repeat all the repairs you want to keep"""


class Progress:
    """Prints a line for about every tenth of a long job. Short jobs stay silent."""

    def __init__(self, label: str, total: float):
        self._label, self._total = label, total
        self._shown, self._tenth = time.monotonic(), 0

    def __call__(self, done: float) -> None:
        now, share = time.monotonic(), min(1.0, done / self._total) if self._total > 0 else 0.0
        if now - self._shown >= (PROGRESS_GAP if int(share * 10) > self._tenth else PROGRESS_SILENCE):
            print(f"{self._label}: {share:.0%}", flush=True)
            self._shown, self._tenth = now, int(share * 10)


# --- shot detection -------------------------------------------------------------------------


def _change(a: bytes, b: bytes) -> float:
    """Mean absolute difference, 0-255."""
    return sum(map(abs, map(sub, a, b))) / len(a)


def _moments(a: bytes, b: bytes) -> tuple[float, float, float, float, float]:
    """Means of a and b, their variances and their covariance."""
    n = len(a)
    mean_a, mean_b = sum(a) / n, sum(b) / n
    var_a = sum(map(mul, a, a)) / n - mean_a * mean_a
    var_b = sum(map(mul, b, b)) / n - mean_b * mean_b
    return mean_a, mean_b, var_a, var_b, sum(map(mul, a, b)) / n - mean_a * mean_b


def _composition_change(a: bytes, b: bytes, *, both_plain: float = 1.0) -> float:
    """1 - correlation of the shapes: a picture and its darker, brighter or tinted version count as the same.

    both_plain: the answer for two pictures without any shapes, such as two solid colors.
    """
    var_a = var_b = cov = 0.0
    for channel in range(3):  # separately, or a shared color cast would pass for a shared composition
        _, _, channel_a, channel_b, both = _moments(a[channel::3], b[channel::3])
        var_a, var_b, cov = var_a + channel_a, var_b + channel_b, cov + both
    if var_a > 1 and var_b > 1:
        return 1 - cov / math.sqrt(var_a * var_b)
    return 1.0 if var_a > 1 or var_b > 1 else both_plain


def _byte_table(value: Callable[[int], int]) -> bytes:
    return bytes(map(value, range(256)))


# Four levels per channel, packed into one number per pixel.
RED, GREEN, BLUE = (_byte_table(lambda level, place=place: (level >> 6) * place) for place in (16, 4, 1))


def _palette(thumb: bytes) -> Counter[int]:
    """How many pixels have each of 64 colors."""
    red, green, blue = thumb[0::3].translate(RED), thumb[1::3].translate(GREEN), thumb[2::3].translate(BLUE)
    return Counter(map(add, map(add, red, green), blue))


def _is_flat(thumb: bytes) -> bool:
    return max(thumb) - min(thumb) <= FLAT_RANGE


class Scan:
    """Every frame of a video as a tiny RGB thumbnail, with its timestamp."""

    def __init__(self, thumbs: BinaryIO, times: Sequence[float]):
        self._file = thumbs
        self.times = list(times)
        self._stats: list[tuple[list[float], float]] = []  # channel means and variance of every frame, by measure()
        self.steps: list[float] = []  # composition change of every frame from the one before
        self.recolored: list[float] = []  # share of the pixels whose color changed

    def __len__(self) -> int:
        return len(self.times)

    def thumb(self, index: int) -> bytes:
        self._file.seek(index * THUMB_BYTES)
        return self._file.read(THUMB_BYTES)

    def composition_change(self, first: int, second: int) -> float:
        """1 - correlation of two frames, out-of-range numbers meaning the first or last one."""
        first, second = max(first, 0), min(second, len(self) - 1)
        return self._compare(first, second, self.thumb(first), self.thumb(second))

    def _compare(self, first: int, second: int, a: bytes, b: bytes) -> float:
        (means_a, var_a), (means_b, var_b) = self._stats[first], self._stats[second]
        if var_a > 3 and var_b > 3:
            return 1 - (sum(map(mul, a, b)) / THUMB_PIXELS - sum(map(mul, means_a, means_b))) / math.sqrt(var_a * var_b)
        # A frame of one color has no composition; how far the other one is from it counts instead.
        shift = max(map(abs, map(sub, means_a, means_b))) + abs(math.sqrt(max(var_a, 0)) - math.sqrt(max(var_b, 0)))
        return min(1.0, shift / FLAT_SHIFT)

    def measure(self) -> tuple[list[float], list[int]]:
        """Returns (how much each frame differs from the one before, indices of black or white frames)."""
        changes: list[float] = []
        flat: list[int] = []
        progress = Progress("Comparing frames", len(self))
        previous, colors = b"", Counter[int]()
        for index in range(len(self)):
            progress(index)
            current = self.thumb(index)
            if current == previous:
                self._stats.append(self._stats[-1])
                step, recolored, change = 0.0, 0.0, 0.0
            else:
                means = [sum(current[channel::3]) / THUMB_PIXELS for channel in range(3)]
                self._stats.append((means, sum(map(mul, current, current)) / THUMB_PIXELS - sum(map(mul, means, means))))
                before, colors = colors, _palette(current)
                recolored = 1 - sum((before & colors).values()) / THUMB_PIXELS if index else 0.0
                step = self._compare(index - 1, index, previous, current) if index else 0.0
                change = _change(previous, current) if index else 0.0
            self.steps.append(step)
            self.recolored.append(recolored)
            changes.append(change)
            if _is_flat(current):
                flat.append(index)
            previous = current
        return changes, flat


@dataclass(frozen=True)
class Footage:
    ffmpeg: str
    ffprobe: str
    path: Path
    options: tuple[str, ...]  # for every ffmpeg and ffprobe call that opens the file
    info: VideoInfo
    origin: float  # the timestamp ffmpeg and players treat as second 0 of the file


def open_footage(video: Path, ffmpeg: str, ffprobe: str, options: tuple[str, ...] = ()) -> Footage:
    try:
        info = probe_video(video, ffprobe, input_options=options)
    except ShotnoteError as exc:
        raise ShotnoteError(f"{video} is not a video ffmpeg can read.\n{exc}") from exc
    start = run([ffprobe, "-v", "error", *options, "-show_entries", "format=start_time", "-of", "csv=p=0", str(video)]).stdout
    try:
        origin = float(start)
    except ValueError:
        origin = 0.0
    return Footage(ffmpeg, ffprobe, video, options, info, origin)


def scan_video(footage: Footage, thumbs: Path | None = None) -> list[float]:
    """Decode the whole video. Returns the time of every frame in seconds, and writes raw thumbnails to `thumbs`.

    Timestamps are read with -copyts and shifted by the origin here: left alone, ffmpeg starts an
    MPEG-TS file at the first video frame when only the video is mapped, even if the audio began earlier.
    """
    video = footage.path
    graph, output = f"{PRINT_PTS},{RENUMBER}", ["-f", "null", "-"]
    if thumbs:
        graph, output = f"scale={THUMB_SIDE}:{THUMB_SIDE}:flags=area,format=rgb24,{graph}", ["-f", "rawvideo", str(thumbs)]
    # A mid-file size change would restart the graph and its frame counter without -reinit_filter 0.
    command = [footage.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-copyts", "-reinit_filter", "0",
               *footage.options, "-i", str(video), "-map", "0:V:0", "-vf", graph, *output]
    times: list[float] = []
    progress = Progress("Scanning", footage.info.duration)
    with tempfile.TemporaryFile() as log, subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf-8", errors="replace"
    ) as proc:
        try:
            for line in proc.stdout or ():
                if match := PTS_LINE.match(line):
                    times.append(int(match[1]) / 1_000_000 - footage.origin)
                    progress(times[-1])
        except BaseException:
            proc.kill()
            raise
        if proc.wait() != 0:
            log.seek(0)
            tail = "\n".join(log.read().decode("utf-8", "replace").strip().splitlines()[-15:])
            raise ShotnoteError(f"ffmpeg could not decode {video} (exit {proc.returncode}):\n{tail}")
    if not times:
        raise ShotnoteError(f"no frame of {video} could be decoded")
    if thumbs and thumbs.stat().st_size != len(times) * THUMB_BYTES:
        raise ShotnoteError(f"ffmpeg returned {thumbs.stat().st_size // THUMB_BYTES} pictures for {len(times)} frames of {video}")
    if any(later < earlier for earlier, later in zip(times, times[1:])):
        raise ShotnoteError(f"the timestamps in {video} jump backwards; convert it to MP4 first and use that file")
    return times


def hard_cuts(scan: Scan, rate: float, threshold: float) -> dict[int, float]:
    """Frames that start a new shot, with their score."""
    needed = CUT_SCALE * math.log(threshold / DEFAULT_THRESHOLD)
    # 0 in a slideshow with a picture every second or more: its neighbours say nothing about this moment.
    reach = min(max(4, round(rate * NEARBY)), int(rate * NEARBY_MAX))
    offsets = [round(rate * LASTING_REACH * part / 3) for part in (1, 2, 3)]
    befores, afters = sorted({1, *offsets} - {0}), sorted({0, *offsets})
    scores = {}

    def is_flash_edge(index: int) -> bool:
        if not reach:
            return False
        spans = [*((index - 1, index + on) for on in range(1, reach + 2)), *((index - back, index) for back in range(2, reach + 3))]
        return any(scan.composition_change(first, last) < SAME_PICTURE for first, last in spans)

    for index in range(1, len(scan)):
        step = scan.steps[index]
        before, after = scan.steps[max(1, index - reach) : index], scan.steps[index + 1 : index + 1 + reach]
        odds = (
            CUT_BIAS + CUT_STEP * step + CUT_COLORS * scan.recolored[index]
            + CUT_RESTLESS_BEFORE * max(before, default=0.0) + CUT_RESTLESS_AFTER * sum(after) / max(1, len(after))
        )
        if odds + CUT_LASTING * step < needed:  # the lasting change is never more than the step
            continue
        lasting = min(scan.composition_change(index - back, index + on) for back in befores for on in afters)
        odds += CUT_LASTING * lasting
        if odds >= needed and not is_flash_edge(index):
            scores[index] = DEFAULT_THRESHOLD * math.exp(odds / CUT_SCALE)
    return scores


def _blend(a: bytes, middle: bytes, b: bytes) -> tuple[float, float]:
    """Best mix of a and b that explains `middle`: (share of b, unexplained part relative to the change a-b)."""
    step = list(map(sub, b, a))
    share = sum(map(mul, map(sub, middle, a), step)) / (sum(map(mul, step, step)) or 1)
    rest = sum(abs(m - x - share * d) for m, x, d in zip(middle, a, step))
    return share, rest / (sum(map(abs, step)) or 1)


def _any_between(indices: Sequence[int], low: int, high: int) -> bool:
    """Whether the ascending `indices` hold one in [low, high]."""
    at = bisect_left(indices, low)
    return at < len(indices) and indices[at] <= high


def dissolves(
    scan: Scan, changes: Sequence[float], flat: Sequence[int], half: int, cuts: Sequence[int]
) -> list[int]:
    """Middle frames of dissolves: places where the picture is a mix of what came before and what follows.

    Camera and subject movement also turn one picture into another, but never through their average.
    """
    hits: list[int] = []
    stride = max(1, half // 3)
    for index in range(half, len(scan) - half, stride):
        window = changes[index - half + 1 : index + half + 1]
        total = sum(window)
        if total < DISSOLVE_CHANGE or max(window) > DISSOLVE_STEP * total:
            continue
        if _any_between(cuts, index - half + 1, index + half) or _any_between(flat, index - 4 * half, index + 4 * half):
            continue
        a, middle, b = scan.thumb(index - half), scan.thumb(index), scan.thumb(index + half)
        if _change(a, b) < DISSOLVE_CHANGE or _composition_change(a, b, both_plain=0.0) < NEW_COMPOSITION:
            continue
        share, unexplained = _blend(a, middle, b)
        if 0.25 <= share <= 0.75 and unexplained <= DISSOLVE_UNEXPLAINED:
            hits.append(index)
    groups: list[list[int]] = []
    for index in hits:
        if groups and index - groups[-1][-1] <= half:
            groups[-1].append(index)
        else:
            groups.append([index])
    return [(group[0] + group[-1]) // 2 for group in groups]


def fades_through_flat(scan: Scan, flat: Sequence[int], half: int, cuts: Sequence[int]) -> list[int]:
    """Middle frames of dips to black or white between two different pictures."""
    runs: list[list[int]] = []
    for index in flat:
        if runs and index == runs[-1][1] + 1:
            runs[-1][1] = index
        else:
            runs.append([index, index])
    found = []
    for first, last in runs:
        before, after = first - 2 * half, last + 2 * half
        if first == 0 or last == len(scan) - 1 or _any_between(cuts, first - half, last + half):
            continue
        if _composition_change(scan.thumb(max(0, before)), scan.thumb(min(len(scan) - 1, after))) >= NEW_COMPOSITION:
            found.append((first + last + 1) // 2)
    return found


def find_boundaries(scan: Scan, threshold: float, min_shot: float, duration: float) -> tuple[list[int], list[int]]:
    """Frames that start a new shot, without frame 0. Returns (all of them, the ones that are soft transitions)."""
    changes, flat = scan.measure()
    rate = len(scan) / max(duration, 0.001)
    scores = hard_cuts(scan, rate, threshold)
    cuts = sorted(scores)
    half = max(2, round(rate * SOFT_HALF_WINDOW))
    soft = {*dissolves(scan, changes, flat, half, cuts), *fades_through_flat(scan, flat, half, cuts)}
    scores.update(dict.fromkeys(soft, 0.0))

    # Fold fragments shorter than min_shot into a neighbour, shortest first and left to right (hence
    # the rounding), so strobing collapses completely. When the picture after the fragment is the
    # picture before it, the fragment was a flash: neither edge is a cut.
    cuts = sorted(scores)
    while cuts:
        edges = [0.0, *(scan.times[c] for c in cuts), duration]
        length, position = min((round(edges[i + 1] - edges[i], 3), i) for i in range(len(edges) - 1))
        if length >= min_shot - TIME_MARGIN:
            break
        if position == 0:
            del cuts[0]
        elif position == len(cuts):
            del cuts[-1]
        else:
            left, right = cuts[position - 1], cuts[position]
            if scan.composition_change(left - 1, right) < NEW_COMPOSITION:
                del cuts[position - 1 : position + 1]
            else:
                cuts.remove(min(left, right, key=scores.__getitem__))
    return cuts, [cut for cut in cuts if cut in soft]


# --- keyframes ------------------------------------------------------------------------------


@dataclass
class Shot:
    start: float
    end: float
    hints: dict[str, str]
    image: Path | None = None  # a still that came with an imported analysis
    keyframe: str | None = None
    strip: str | None = None


def merge_shots(parts: Sequence[Shot]) -> Shot:
    hints: dict[str, str] = {}
    for part in parts:
        for label, text in part.hints.items():
            if label in ENTRY_HINTS and part is not parts[0]:
                continue
            known = hints.setdefault(label, text)
            if text not in known:
                hints[label] = f"{known} | {text}"
    longest = max((part for part in parts if part.image), key=lambda part: part.end - part.start, default=None)
    return Shot(parts[0].start, parts[-1].end, hints, longest.image if longest else None)


def picture_end(times: Sequence[float], duration: float) -> float:
    """When the last frame stops showing; the file can go on with sound alone."""
    return min(duration, 2 * times[-1] - times[-2]) if len(times) > 1 else duration


def repair_shots(
    shots: Sequence[Shot], add: Sequence[float], remove: Sequence[float], times: Sequence[float] | None, end: float
) -> tuple[list[Shot], dict[str, list[float]]]:
    """Apply --remove-cut and --add-cut. Returns (shots, what to record in `detection`).

    Removals are looked up among the boundaries as they were found, additions are checked against
    the ones left over. So a cut can be moved, and the order of the options makes no difference.

    times: start of every frame, or None when there is no video to snap to.
    end: where the picture ends, in seconds.
    """
    boundaries = [shot.start for shot in shots[1:]]
    removed: dict[float, float] = {}  # boundary: the time asked for
    for wanted in sorted(set(remove)):
        option = f"--remove-cut {wanted:.3f}"
        if not boundaries:
            raise ShotnoteError(f"{option}: there is only one shot, so no boundary to remove")
        nearest = sorted(boundaries, key=lambda boundary: (round(abs(boundary - wanted), 3), boundary))[:2]
        found = nearest[0]
        if round(abs(found - wanted), 3) > REMOVE_REACH:
            listed = " and ".join(f"{boundary:.3f}" for boundary in nearest)
            raise ShotnoteError(f"{option}: no boundary within {REMOVE_REACH} s; nearest: {listed}")
        if found in removed:
            raise ShotnoteError(f"{option} and --remove-cut {removed[found]:.3f} both mean the boundary at {found:.3f}")
        removed[found] = wanted

    groups: list[list[Shot]] = []
    for shot in shots:
        if groups and shot.start in removed:
            groups[-1].append(shot)
        else:
            groups.append([shot])
    result = [merge_shots(group) if len(group) > 1 else group[0] for group in groups]

    def frame_number(seconds: float) -> float:
        return bisect_left(times, seconds - TIME_MARGIN) if times else seconds / ASSUMED_FRAME

    added: list[float] = []
    for wanted in sorted(set(add)):
        option = f"--add-cut {wanted:.3f}"
        if not 0 <= wanted < end:
            raise ShotnoteError(f"{option} is outside the video, which runs from 0 to {end:.3f} s")
        cut = wanted
        if times:
            at = bisect_left(times, wanted)
            cut = min(times[max(0, at - 1) : at + 1], key=lambda start: abs(start - wanted))
        cut = round(cut, 3)
        if cut != round(wanted, 3):
            option += f" (frame at {cut:.3f})"
        if cut in removed:
            raise ShotnoteError(f"{option} puts back the boundary that --remove-cut {removed[cut]:.3f} removes")
        edge = min((edge for shot in result for edge in (shot.start, shot.end)), key=lambda edge: abs(edge - cut))
        if abs(frame_number(cut) - frame_number(edge)) < 1:
            place = f"the boundary at {edge:.3f}"
            if edge == 0 or edge >= round(end, 3):
                place = f"the {'end' if edge else 'start'} of the video"
            raise ShotnoteError(f"{option} falls on the same frame as {place}")
        position = next((n for n, shot in enumerate(result) if shot.start < cut < shot.end), None)
        if position is None:
            raise ShotnoteError(f"{option} is not inside any shot of the imported analysis; nearest shot edge: {edge:.3f}")
        whole = result[position]
        carried = {label: text for label, text in whole.hints.items() if label not in ENTRY_HINTS}
        # An imported still shows only one of the halves, and nothing says which, so neither keeps it.
        result[position : position + 1] = Shot(whole.start, cut, whole.hints), Shot(cut, whole.end, carried)
        added.append(cut)

    for cut in sorted(removed):
        print(f"removed cut at {cut:.3f}")
    for cut in added:
        print(f"added cut at {cut:.3f}")
    return result, {"added_cuts": added, "removed_cuts": sorted(removed)}


def packet_times(footage: Footage) -> list[float]:
    """Presentation times of the video frames, read without decoding. Empty when the file does not store them all."""
    out = run([footage.ffprobe, "-v", "error", *footage.options, "-select_streams", "V:0",
               "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", str(footage.path)]).stdout
    times = []
    for line in out.splitlines():
        pts, _, flags = line.partition(",")
        if "D" in flags:  # discarded by an edit list, never shown
            continue
        if pts == "N/A":
            return []
        times.append(float(pts) - footage.origin)
    return sorted(times)


def pick_frames(times: Sequence[float], start: float, end: float, inset: float = 0.0) -> tuple[float, float, float]:
    """Times of the first, middle and last frame shown in [start, end)."""
    inset = min(inset, (end - start) * 0.1)

    def at_or_after(seconds: float) -> int:
        return min(bisect_left(times, seconds - TIME_MARGIN), len(times) - 1)

    first = at_or_after(start + inset)
    last = max(first, bisect_left(times, end - inset - TIME_MARGIN) - 1)
    middle = min(max(at_or_after((start + end) / 2), first), last)
    return times[first], times[middle], times[last]


def run_side_by_side(commands: Sequence[Sequence[str]], progress: Progress) -> list[tuple[str, str]]:
    """Run the commands a few at a time. Returns the stdout and stderr of each.

    Worker threads would keep a signal from ending the script until their ffmpeg is done.
    """
    results: list[tuple[str, str]] = []
    waiting = deque(commands)
    running: deque[tuple[subprocess.Popen[bytes], BinaryIO, BinaryIO]] = deque()
    try:
        while waiting or running:
            while waiting and len(running) < min(4, os.cpu_count() or 1):
                out, log = tempfile.TemporaryFile(), tempfile.TemporaryFile()
                running.append((subprocess.Popen(waiting.popleft(), stdin=subprocess.DEVNULL, stdout=out, stderr=log), out, log))
            running[0][0].wait()
            texts = []
            for stream in running.popleft()[1:]:
                with stream:
                    stream.seek(0)
                    texts.append(stream.read().decode("utf-8", "replace"))
            results.append((texts[0], texts[1]))
            progress(len(results))
    finally:
        for proc, out, log in running:
            proc.kill()
            proc.wait()
            out.close()
            log.close()
    return results


def nth_selected(values: Sequence[float], first: int = 0) -> str:
    """An ffmpeg expression for values[selected_n - first]. Nested by halves: ffmpeg refuses a sum of 100 terms."""
    if len(values) == 1:
        return f"{values[0]:.6f}"
    half = len(values) // 2
    return f"if(lt(selected_n,{first + half}),{nth_selected(values[:half], first)},{nth_selected(values[half:], first + half)})"


def grab_frames(footage: Footage, wanted: Sequence[float], width: int, workdir: Path) -> tuple[dict[float, Path], str]:
    """Save the frames shown at the given times (ascending, unique) as JPEGs.

    Returns (file per time, last error of ffmpeg); a frame that could not be read is left out.
    Neighbouring frames share one seek and one decoding run, so the cost follows the footage
    between keyframes, not the position in the file.
    """
    found: dict[float, Path] = {}
    problem = ""
    # Containers without an index (MPEG-TS, MPEG-PS, FLV, some fragmented MP4) seek by guessing and
    # can start behind the wanted frame. Its timestamp tells; another try then starts further back,
    # and the last one, None, reads the file from its start, as the scan did.
    for step_back in (0.0, SEEK_BACK, None):
        missing = [at for at in wanted if at not in found]
        if not missing:
            break
        folder = Path(tempfile.mkdtemp(dir=workdir))
        batches: list[list[float]] = []
        for at in missing:
            if batches and (
                len(batches[-1]) < FRAMES_PER_PASS
                if step_back is None
                else len(batches[-1]) < FRAMES_PER_SEEK and at - batches[-1][-1] <= SEEK_GAP
            ):
                batches[-1].append(at)
            else:
                batches.append([at])

        commands = []
        for number, batch in enumerate(batches):
            seek = 0.0 if step_back is None else batch[0] - TIME_MARGIN - step_back
            # The 0 at the end lets one more frame pass. The fps filter in RENUMBER holds each frame until the
            # next one arrives; without the extra frame ffmpeg would decode to the end.
            due = nth_selected([*(footage.origin + at - TIME_MARGIN for at in batch), 0.0])
            graph = (
                f"select='gte(t,{due})',{PRINT_PTS},"
                f"scale=w={width}:h='max(2,2*round({width}/dar/2))':flags=area,setsar=1,{RENUMBER}"
            )
            commands.append([
                footage.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-copyts",
                # Seeking to the very start is not only useless: FLV and AVI files land somewhere else.
                *(["-ss", f"{seek:.6f}"] if seek > SEEK_GAP else []),
                "-reinit_filter", "0", *footage.options, "-i", str(footage.path), "-map", "0:V:0", "-vf", graph,
                "-frames:v", str(len(batch)), "-q:v", "2", str(folder / f"{number:04d}_").replace("%", "%%") + "%05d.jpg",
            ])
        results = run_side_by_side(commands, Progress("Extracting stills", len(commands)))
        for number, (batch, (printed, log)) in enumerate(zip(batches, results)):
            problem = log.strip().rpartition("\n")[2] or problem
            for position, (at, pts) in enumerate(zip(batch, PTS_LINE.findall(printed)), start=1):
                image = folder / f"{number:04d}_{position:05d}.jpg"
                if abs(int(pts) / 1_000_000 - footage.origin - at) <= TIME_MARGIN and image.is_file():
                    found[at] = image
    return found, problem


def make_strips(ffmpeg: str, triples: Sequence[Sequence[Path]], workdir: Path) -> list[Path]:
    """One image per triple: the three frames side by side."""
    position = 0
    for triple in triples:
        for frame in triple:
            position += 1
            shutil.copyfile(frame, workdir / f"cell_{position:06d}.jpg")
    base = str(workdir).replace("%", "%%")
    run([ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
         "-framerate", "25", "-start_number", "1", "-i", os.path.join(base, "cell_%06d.jpg"),
         "-vf", f"tile=layout=3x1:padding=6:color=white,{RENUMBER}",
         "-q:v", "3", os.path.join(base, "strip_%06d.jpg")])
    return [workdir / f"strip_{n:06d}.jpg" for n in range(1, len(triples) + 1)]


class KeyframeFolder:
    """OUTDIR/keyframes, cleared of what an earlier run left there."""

    def __init__(self, outdir: Path):
        self.path = outdir / "keyframes"
        self.path.mkdir(parents=True, exist_ok=True)
        for old in self.path.iterdir():
            if re.fullmatch(r"shot_\d{3,}(_strip)?\.jpg", old.name):
                old.unlink()

    def add(self, source: Path, number: int, suffix: str = "") -> str:
        name = f"shot_{number:03d}{suffix}.jpg"
        shutil.copyfile(source, self.path / name)
        return f"{self.path.name}/{name}"


def extract_keyframes(
    footage: Footage, shots: Sequence[Shot], times: Sequence[float], outdir: Path, width: int, strips: bool, inset: float = 0.0
) -> None:
    width = max(2, min(width, footage.info.width) // 2 * 2)

    def grab() -> tuple[list[tuple[float, float, float]], dict[float, Path], str, bool]:
        picks = [pick_frames(times, shot.start, shot.end, inset) for shot in shots]
        wanted = sorted({t for pick in picks for t in (pick if strips else pick[1:2])})
        frames, problem = grab_frames(footage, wanted, width, workdir)
        return picks, frames, problem, len(frames) == len(wanted)

    with tempfile.TemporaryDirectory(prefix="shotnote-") as tmp:
        workdir = Path(tmp)
        picks, frames, problem, all_read = grab()
        if not all_read:
            # `times` came from an index that lists frames which do not decode: the file was cut off, or recorded
            # from the middle of a stream. Choose again among the frames that do.
            times = scan_video(footage)
            picks, frames, problem, _ = grab()
        if not frames:
            raise ShotnoteError(f"no frame could be read from {footage.path}" + (f": {problem}" if problem else ""))

        def can_show(shot: Shot, *wanted: float) -> bool:
            # Before the first frame that decodes, the nearest one belongs to a later shot.
            return all(t in frames and t < shot.end for t in wanted)

        complete = [n for n, (shot, pick) in enumerate(zip(shots, picks)) if strips and can_show(shot, *pick)]
        made = make_strips(footage.ffmpeg, [[frames[t] for t in picks[n]] for n in complete], workdir) if complete else []
        folder = KeyframeFolder(outdir)
        for number, (shot, pick) in enumerate(zip(shots, picks), start=1):
            if can_show(shot, pick[1]):
                shot.keyframe = folder.add(frames[pick[1]], number)
        for n, strip in zip(complete, made):
            shots[n].strip = folder.add(strip, n + 1, "_strip")
        for number, shot in enumerate(shots, start=1):
            lost = [name for name, image in (("keyframe", shot.keyframe), ("strip", shot.strip or not strips)) if not image]
            if lost:
                print(f"warning: shot {number} ({shot.start:.3f}-{shot.end:.3f} s) has no {' and no '.join(lost)}: "
                      f"{footage.path.name} has frames there that cannot be read")


def copy_upstream_images(ffmpeg: str | None, shots: Sequence[Shot], outdir: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="shotnote-") as tmp:
        ready: dict[int, Path] = {}
        for number, shot in enumerate(shots, start=1):
            if shot.image is None:
                continue
            try:
                with open(shot.image, "rb") as handle:
                    is_jpeg = handle.read(3) == b"\xff\xd8\xff"
                # Under a plain name: ffmpeg takes a %d anywhere in an image path for a sequence and opens another file.
                still, target = Path(tmp) / f"{number}.still", Path(tmp) / f"{number}.jpg"
                shutil.copyfile(shot.image, still)
                if not is_jpeg:
                    run([find_ffmpeg(ffmpeg), "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
                         *SELF_CONTAINED_STILL, "-i", str(still), "-frames:v", "1", "-update", "1", "-q:v", "2", str(target)])
                ready[number] = still if is_jpeg else target
            except (OSError, ShotnoteError) as exc:
                print(f"warning: could not copy the still of shot {number}: {exc}")
        if ready or (outdir / "keyframes").is_dir():
            folder = KeyframeFolder(outdir)
            for number, image in ready.items():
                shots[number - 1].keyframe = folder.add(image, number)


# --- input modes ----------------------------------------------------------------------------


def is_url(text: str) -> bool:
    return re.match(r"https?://", text, re.I) is not None


def download(url: str, outdir: Path | None, ffmpeg: str) -> Path:
    """Fetch a URL with yt-dlp to OUTDIR/source.<ext> and return the file."""
    tool = shutil.which("yt-dlp")
    if tool is None:
        raise ShotnoteError(
            "yt-dlp is needed to download a URL and is not installed.\n"
            "  macOS: brew install yt-dlp    Windows: winget install yt-dlp    any system: pipx install yt-dlp\n"
            "Or download the video yourself and pass the file."
        )
    if outdir is None:
        cwd, template = Path.cwd(), f"{DEFAULT_OUT_ROOT}/%(id)s/source.%(ext)s"
    else:
        outdir.mkdir(parents=True, exist_ok=True)
        cwd, template = outdir, "source.%(ext)s"
    print(f"Downloading {url}", flush=True)
    # The user's yt-dlp configuration is read as well, for cookies and proxies. These options switch off
    # what else it may ask for: skipping the video, fetching others, cutting it, moving it, printing more.
    # Paths stay relative to cwd: yt-dlp expands %, ~ and $ inside a template.
    command = [tool, "--encoding", "utf-8", "--no-simulate", "--no-progress", "--no-exec", "--no-batch-file",
               "--no-download-archive", "--no-match-filter", "--max-downloads", "2", "--no-wait-for-video",
               "--no-split-chapters", "--no-remove-chapters", "--no-sponsorblock",
               "--no-playlist", "--playlist-items", "1", "--force-overwrites", "--restrict-filenames",
               "--format", "bestvideo*+bestaudio/best", "--format-sort", "res:1080,vcodec:h264",
               "--merge-output-format", "mp4/mkv", "--ffmpeg-location", ffmpeg,
               "--paths", "home:.", "--output", template, "--print", "after_move:filepath", "--", url]
    try:
        proc = subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ShotnoteError(f"could not run yt-dlp: {exc}") from exc
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if proc.returncode != 0 or not lines:
        said = [line for line in proc.stderr.splitlines() if line.strip()]
        said.sort(key=lambda line: not line.startswith("ERROR:"))
        if not lines and not any(line.startswith("ERROR:") for line in said):
            said.insert(0, "it reported no file; an option in your yt-dlp configuration may have made it skip the video")
        raise ShotnoteError(f"yt-dlp could not download {url}:\n" + "\n".join(said[:8] or [f"it exited with {proc.returncode}"]))
    video = cwd / lines[-1]
    if not video.is_file():
        raise ShotnoteError(f"yt-dlp reported {video}, but the file is not there")
    return video


def path_in_document(path: Path, outdir: Path) -> str:
    """Relative when the file lives in the output folder, so that the folder can be moved."""
    try:
        return path.relative_to(outdir).as_posix()
    except ValueError:
        return str(path)


def video_fields(info: VideoInfo) -> dict[str, Any]:
    return {
        "duration": round(info.duration, 3),
        "width": info.width,
        "height": info.height,
        "fps": round(float(info.fps), 3),
        "has_audio": info.has_audio,
    }


def build_document(
    source: dict[str, Any], video: dict[str, Any], detection: dict[str, Any], shots: Sequence[Shot]
) -> dict[str, Any]:
    entries = []
    for number, shot in enumerate(shots, start=1):
        entry: dict[str, Any] = {
            "shot_id": number,
            "start": shot.start,
            "end": shot.end,
            "duration": round(shot.end - shot.start, 3),
            "keyframe": shot.keyframe,
            "strip": shot.strip,
        }
        if shot.hints:
            entry["hints"] = shot.hints
        entries.append(entry)
    return {"schema_version": SCHEMA_VERSION, "source": source, "video": video, "detection": detection, "shots": entries}


def from_video(video: Path, url: str | None, outdir: Path, ffmpeg: str, args: argparse.Namespace) -> dict[str, Any]:
    footage = open_footage(video, ffmpeg, find_ffprobe(ffmpeg))
    info = footage.info
    print(f"Scanning {format_timecode(info.duration)} of video for cuts", flush=True)
    with tempfile.TemporaryDirectory(prefix="shotnote-") as tmp:
        thumbs = Path(tmp) / "thumbs.rgb"
        times = scan_video(footage, thumbs)
        with open(thumbs, "rb") as handle:
            cuts, soft = find_boundaries(Scan(handle, times), args.threshold, args.min_shot, info.duration)
    if info.duration - times[-1] > 1 + 2 / float(info.fps):
        print(f"warning: the picture ends at {times[-1]:.1f} s but the file lasts {info.duration:.1f} s "
              "(longer audio, or a damaged file); the last shot covers the rest")
    edges = [0.0, *(round(times[cut], 3) for cut in cuts), round(info.duration, 3)]
    shots, repairs = repair_shots(
        [Shot(start, end, {}) for start, end in zip(edges, edges[1:])],
        args.add_cut, args.remove_cut, times, picture_end(times, info.duration),
    )
    starts = {shot.start for shot in shots}
    extract_keyframes(footage, shots, times, outdir, args.keyframe_width, not args.no_strip)
    return build_document(
        {"mode": "standalone", "video": path_in_document(video, outdir), "url": url, "import_path": None},
        video_fields(info),
        {
            "method": "relative-change",
            "threshold": args.threshold,
            "min_shot": args.min_shot,
            "soft_transitions": [start for start in (round(times[cut], 3) for cut in soft) if start in starts],
            **repairs,
        },
        shots,
    )


def from_analysis(folder: Path, kind: str, outdir: Path, args: argparse.Namespace) -> dict[str, Any]:
    imported = importers.convert(folder, kind)
    shots = [
        Shot(float(s["start"]), float(s["end"]), s.get("hints") or {}, Path(s["keyframe"]) if s.get("keyframe") else None)
        for s in sorted(imported["shots"], key=lambda s: s["start"])
    ]
    if not shots:
        raise ShotnoteError(f"{folder} holds no shots")
    named = args.video or imported.get("video")
    video = Path(os.path.abspath(named)) if named else None
    footage = None
    if video is None:
        print(f"No source video is known for {folder}; pass --video PATH to extract keyframes from it")
    else:
        ffmpeg = find_ffmpeg(args.ffmpeg)
        ffprobe = find_ffprobe(ffmpeg)
        try:
            footage = open_footage(video, ffmpeg, ffprobe, () if args.video else SELF_CONTAINED_VIDEO)
        except ShotnoteError:
            if args.video:
                raise
            print(f"warning: ignored {video}, which the analysis names as its video: it is not a plain video file. "
                  "If it is the right one, pass it with --video")
            video = None

    if footage is None:
        for shot in shots:
            shot.start, shot.end = round(shot.start, 3), round(shot.end, 3)
        # Analyses often record a rounded length; it never ends before the last shot does.
        duration = max(imported.get("duration") or 0, shots[-1].end)
        shots, repairs = repair_shots(shots, args.add_cut, args.remove_cut, None, duration)
        if repairs["added_cuts"]:
            print("warning: without the video there is no still for the shots on either side of an added cut")
        copy_upstream_images(args.ffmpeg, shots, outdir)
        fields: dict[str, Any] = {
            "duration": round(duration, 3) if imported.get("duration") else None,
            "width": None, "height": None, "fps": None, "has_audio": None,
        }
    else:
        info = footage.info
        inside = [shot for shot in shots if shot.start < info.duration - TIME_MARGIN]
        if not inside:
            raise ShotnoteError(f"every shot in {folder} starts after the end of {video}; is it the right video?")
        if len(inside) < len(shots):
            print(f"warning: left out {len(shots) - len(inside)} shot(s) that start after the end of {video}")
        shots = inside
        for shot in shots:
            shot.start, shot.end = round(shot.start, 3), round(min(shot.end, info.duration), 3)
        times = packet_times(footage) or scan_video(footage)
        shots, repairs = repair_shots(shots, args.add_cut, args.remove_cut, times, picture_end(times, info.duration))
        extract_keyframes(footage, shots, times, outdir, args.keyframe_width, not args.no_strip, IMPORT_INSET)
        fields = video_fields(info)

    return build_document(
        {
            "mode": kind,
            "video": path_in_document(video, outdir) if video else None,
            "url": imported.get("url"),
            "import_path": str(folder),
        },
        fields,
        {"method": "imported", "tool": kind, **repairs},
        shots,
    )


# --- command line ---------------------------------------------------------------------------


def _number(minimum: float, *, exclusive: bool = False) -> Any:
    def parse(text: str) -> float:
        value = float(text)
        if not math.isfinite(value) or value < minimum or (exclusive and value == minimum):
            raise argparse.ArgumentTypeError(f"must be {'more than' if exclusive else 'at least'} {minimum:g}, got {text}")
        return value

    parse.__name__ = "number"
    return parse


def _seconds(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise argparse.ArgumentTypeError(f"must be a time in seconds, got {text}")
    return value


_seconds.__name__ = "time in seconds"


def _width(text: str) -> int:
    value = int(text)
    if value < 16:
        raise argparse.ArgumentTypeError(f"must be at least 16 pixels, got {text}")
    return value


_width.__name__ = "whole number"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("input", metavar="INPUT", help="video file, http(s) URL, or a reav / rea-video output folder")
    parser.add_argument("-o", "--output", metavar="OUTDIR", type=Path,
                        help=f"where shots.json and keyframes/ go (default: {DEFAULT_OUT_ROOT}/<name>/)")
    parser.add_argument("--from", dest="kind", choices=("auto", "video", *importers.KINDS), default="auto",
                        help="what INPUT is (default: auto, recognized from the file, URL or folder)")
    parser.add_argument("--video", metavar="PATH", type=Path,
                        help="the source video of an imported folder, when it is not inside the folder")
    parser.add_argument("--threshold", metavar="FLOAT", type=_number(0, exclusive=True), default=DEFAULT_THRESHOLD,
                        help=THRESHOLD_HELP)
    parser.add_argument("--min-shot", metavar="SECONDS", type=_number(0), default=DEFAULT_MIN_SHOT,
                        help="shorter fragments join a neighboring shot, so flashes and strobing\n"
                             f"do not become shots (default {DEFAULT_MIN_SHOT})")
    parser.add_argument("--add-cut", metavar="SECONDS", type=_seconds, action="append", default=[], help=ADD_CUT_HELP)
    parser.add_argument("--remove-cut", metavar="SECONDS", type=_seconds, action="append", default=[], help=REMOVE_CUT_HELP)
    parser.add_argument("--keyframe-width", metavar="PX", type=_width, default=DEFAULT_KEYFRAME_WIDTH,
                        help=f"keyframe width; smaller videos keep their size (default {DEFAULT_KEYFRAME_WIDTH})")
    parser.add_argument("--no-strip", action="store_true",
                        help="skip the first/middle/last frame strips that show camera movement")
    parser.add_argument("--ffmpeg", metavar="PATH", help="ffmpeg to use (default: $SHOTNOTE_FFMPEG, then PATH)")
    return parser


def resolve_folder_kind(folder: Path, kind: str) -> str:
    if kind == "video":
        raise ShotnoteError(f"{folder} is a folder; --from video needs a video file or URL")
    if kind != "auto":
        return kind
    detected = importers.detect(folder)
    if detected is None:
        raise ShotnoteError(
            f"{folder} is not a recognized analysis folder. Supported are the output folders of "
            "reav (manifest.json, measures/) and rea-video (VIDEO.md). For a plain video, pass the video file itself."
        )
    return detected


def extract(args: argparse.Namespace) -> tuple[dict[str, Any], Path]:
    if args.video and (is_url(args.input) or Path(args.input).is_file()):
        raise ShotnoteError("--video only goes with an analysis folder; INPUT is already a video")

    if is_url(args.input):
        if args.kind not in ("auto", "video"):
            raise ShotnoteError(f"--from {args.kind} needs a folder, got the URL {args.input}")
        ffmpeg = find_ffmpeg(args.ffmpeg)
        outdir = Path(os.path.abspath(args.output)) if args.output else None
        video = download(args.input, outdir, ffmpeg)
        outdir = outdir or video.parent
        return from_video(video, args.input, outdir, ffmpeg, args), outdir

    source = Path(os.path.abspath(args.input))
    if not source.exists():
        raise ShotnoteError(f"input not found: {source}")
    name = source.name if source.is_dir() else source.stem
    outdir = Path(os.path.abspath(args.output or Path(DEFAULT_OUT_ROOT) / name))
    if source.is_dir():
        kind = resolve_folder_kind(source, args.kind)
        if outdir.exists() and os.path.samefile(outdir, source):
            raise ShotnoteError("the output folder must not be the analysis folder itself; pass another -o OUTDIR")
        return from_analysis(source, kind, outdir, args), outdir
    if args.kind not in ("auto", "video"):
        raise ShotnoteError(f"--from {args.kind} needs the folder {args.kind} wrote, got the file {source}")
    return from_video(source, None, outdir, find_ffmpeg(args.ffmpeg), args), outdir


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        document, outdir = extract(args)
        errors, warnings = validate_shots(document)
        for message in warnings:
            print(f"warning: {message}")
        if errors:
            for message in errors:
                print(f"error: {message}")
            return EXIT_INVALID
        target = outdir / "shots.json"
        write_json(target, document)
    except (ShotnoteError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except KeyboardInterrupt:
        print("error: interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED

    shots = document["shots"]
    fast = sum(shot["duration"] < FAST_CUT_SECONDS for shot in shots)
    stills = sum(shot["keyframe"] is not None for shot in shots)
    strips = sum(shot["strip"] is not None for shot in shots)
    print(f"{len(shots)} shot(s); {fast} shorter than {FAST_CUT_SECONDS} s (a study video holds or slows these)")
    if stills:
        print(f"{stills} keyframe(s) and {strips} strip(s) in {outdir / 'keyframes'}")
    else:
        print("no keyframes (the analysis came without a video or stills)")
    print(f"shots.json: {target}")
    return 0


if __name__ == "__main__":
    # As an exception, SIGTERM runs the same cleanup as any error: child processes end, temporary files go.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(EXIT_TERMINATED))
    raise SystemExit(main())
