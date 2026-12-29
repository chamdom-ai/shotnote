#!/usr/bin/env python3
"""Burn the shotnote HUD into a video: annotated.mp4, or study.mp4 in study mode.

    render_overlay.py VIDEO ANNOTATIONS [-o OUT.mp4] [--mode {overlay,study}]

Modes:
  overlay  the video at its original speed with the HUD on top (default)
  study    the same, but made to be read: a shot can be held on one frame or played in slow
           motion, with a badge that says so. Holds last until the text can be read; a slowed
           shot that is over sooner is held as well

In study mode the annotations decide for each shot (study_mode, slow_factor,
freeze_duration). A hold shows the frame at the shot's freeze_at, a time in the source
video, or else the middle frame, the one saved as the keyframe. --study-auto decides for
shots without a study_mode that are shorter than --fast-threshold:
  motion   slow motion if a tag names a camera movement, a hold otherwise (default)
  freeze   always a hold
  slow     always slow motion
  off      neither

Renderers:
  ass       an ASS subtitle file drawn by libass (needs an ffmpeg built with libass)
  coretext  HUD images drawn by macOS, overlaid by any ffmpeg
  pillow    HUD images drawn by Pillow, overlaid by any ffmpeg
  auto      the first of these that works on this machine; when libass cannot draw the
            font or a character (an emoji, say), the HUD is drawn as images instead (default)

Exit status: 0 done; 1 the annotations are invalid, or some characters could not be drawn;
2 usage, environment or I/O problem; 130 stopped with Ctrl-C; 143 stopped by SIGTERM or SIGHUP.
"""

from __future__ import annotations

import argparse
import array
import bisect
import collections
import contextlib
import dataclasses
import functools
import itertools
import json
import math
import mmap
import operator
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import IO, Callable, Iterator, Mapping, Sequence

import hud_ass
import hud_png
from _common import (
    EXIT_INVALID,
    EXIT_USAGE,
    FAST_CUT_SECONDS,
    OUTPUT_NAMES,
    ShotnoteError,
    VideoInfo,
    ffmpeg_encoders,
    find_ffmpeg,
    find_ffprobe,
    load_json,
    load_taxonomy,
    probe_video,
    run,
)
from fonts import resolve_font
from hud import (
    FREEZE_BADGE,
    Badge,
    FontChoice,
    HudCard,
    HudStyle,
    build_cards,
    make_style,
    shown_text,
    slow_badge,
)
from study import (
    AUTO_RULES,
    DEFAULT_FREEZE_SECONDS,
    DEFAULT_READ_SPEED,
    DEFAULT_SLOW_FACTOR,
    FREEZE_SECONDS_MAX,
    MIN_READ_SECONDS,
    SLOW_FACTOR_MIN,
    SLOW_LADDER,
    StudyStep,
    plan_study,
    reading_seconds,
)
from validate_annotations import shot_field, validate_annotations

STUDY_OPTIONS = {  # option -> argument of plan_study or, the last one, of reading_seconds; they have the defaults
    "--study-auto": "auto",
    "--fast-threshold": "fast_threshold",
    "--freeze-duration": "freeze_duration",
    "--slow-factor": "slow_factor",
    "--read-speed": "speed",
}
RENDERERS = ("auto", "ass", "coretext", "pillow")
DEFAULT_CRF = 20
SOUND_FADE = 0.005  # seconds over which the sound fades where a hold cuts it
STRETCH_HOP = 0.02  # seconds; slowed sound is put together from overlapping pieces twice this long...
STRETCH_REACH = 0.01  # ...each taken up to this far from its place, wherever it continues the last one best
# Channels cancel out if their sum keeps less than this share of their energy; unrelated ones keep all of it.
OPPOSITE_SHARE = 0.5
OPPOSITE_WINDOW = 0.2  # seconds of sound to judge that by: for a moment, any stereo sound does it
_OTHER_H264 = ("h264_videotoolbox", "h264_nvenc", "h264_qsv", "h264_amf", "h264_mf", "libopenh264", "h264_v4l2m2m")
_STANDARD_RATES = (24, 25, 30, 50, 60, 100, 120, 240)
KEYFRAME_MARGIN = 0.001  # seconds; extract_shots.TIME_MARGIN
# Seconds between two pictures that mean a reset clock. ffmpeg goes by the same limits, so converting mends the file.
CLOCK_BACK, CLOCK_AHEAD = Fraction(1, 10), 10
# Broadcasts and joined files keep the clocks they came with. Elsewhere a long gap is a picture that stands still.
CLOCKED_CONTAINERS = {"mpegts", "mpeg"}
# ffprobe's names for YUV matrices, and what the scale filter calls the same one.
_SCALE_MATRICES = {
    "bt709": "bt709", "fcc": "fcc", "bt470bg": "bt470", "smpte170m": "smpte170m", "smpte240m": "smpte240m",
    "bt2020nc": "bt2020", "bt2020c": "bt2020",
}
_PQ, _HLG = "smpte2084", "arib-std-b67"


# --- the source video ---------------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    path: Path
    info: VideoInfo
    width: int  # output size: the display size, made even for yuv420p
    height: int
    fit: str  # the filter that brings decoded frames to that size, if they need one
    video_index: int
    audio_index: int | None
    audio_copy: bool  # the audio stream can go into the MP4 as it is
    audio_bitrate: int  # for when it cannot
    audio_end: Fraction | None  # seconds from the start of the file, when the container says
    is_rgb: bool
    color_space: str  # what the decoded frames say their YUV matrix is, in ffprobe's words
    known_space: str  # the same, or the best stand-in when it is not said or ffmpeg cannot convert to it
    transfer: str
    full_range: bool
    start: Fraction  # the file's own time of its first moment, which shot times count from
    time_base: Fraction
    pts: Sequence[int]  # frame timestamps in time_base units from the start of the file, ascending
    end: int  # when the last frame ends
    rate: Fraction
    constant_rate: bool

    @property
    def matrix(self) -> str:
        return _SCALE_MATRICES[self.known_space]

    @property
    def input(self) -> list[str]:
        """ffmpeg arguments that read the file with times that count from its first moment."""
        # Which stream ffmpeg counts from depends on the container and on its version, so tell it.
        return ["-copyts", "-itsoffset", f"{float(-self.start):.6f}", "-i", str(self.path)]


def _slots(pts: Sequence[int], time_base: Fraction, rate: Fraction) -> list[int]:
    """Where each frame goes on a grid of `rate`: the nearest slot, or the one after if that is taken."""
    unit = time_base * rate
    over, under = unit.numerator, unit.denominator
    slots, previous = [], -1
    for tick in pts:
        nearest = (2 * (tick - pts[0]) * over + under) // (2 * under)
        previous = min(max(nearest, previous + 1), nearest + 1)
        slots.append(previous)
    return slots


def _frame_rate(pts: Sequence[int], time_base: Fraction, stream: dict) -> tuple[Fraction, bool]:
    """(frame rate, whether frames follow each other at exactly that rate).

    For uneven timing it is the lowest usual rate at which study mode can show every frame, close to
    its time. The average would drop frames wherever they come faster than that.
    """
    rates = []
    for key in ("r_frame_rate", "avg_frame_rate"):
        try:
            rates.append(Fraction(stream.get(key, "0")))
        except (ValueError, ZeroDivisionError):
            continue
    rates = [rate for rate in rates if rate > 0]
    # Containers round timestamps to their time base, often to a millisecond.
    slack = float(max(time_base, Fraction(1, 1000)) * Fraction(11, 10) / time_base)
    steps = [(rate, float(1 / (rate * time_base))) for rate in rates]
    for rate, step in steps:
        tolerance = min(slack, step / 4)
        if all(abs(tick - pts[0] - n * step) <= tolerance for n, tick in enumerate(pts)):
            return rate, True
    if len(pts) < 2:
        return Fraction(30), True
    # A recorder that only leaves frames out still keeps to its nominal rate.
    for rate, step in steps:
        tolerance = min(slack, step / 4)
        if rate <= _STANDARD_RATES[-1] and all(
            abs(tick - pts[0] - round((tick - pts[0]) / step) * step) <= tolerance for tick in pts
        ):
            return rate, False
    for rate in map(Fraction, _STANDARD_RATES):
        slots, unit = _slots(pts, time_base, rate), float(rate * time_base)
        apart = all(before < after for before, after in zip(slots, slots[1:]))
        if apart and all(abs(slot - (tick - pts[0]) * unit) <= 0.75 for slot, tick in zip(slots, pts)):
            return rate, False
    return Fraction(_STANDARD_RATES[-1]), False


def _even_grid(rate: Fraction) -> Fraction:
    """A time base that holds the frame interval of `rate` exactly and is fine enough for any start time."""
    scale = rate.numerator
    while scale < 10000:
        scale *= 2
    return Fraction(1, scale)


def _check_clock(path: Path, ffprobe: str, ticks: Sequence[int], time_base: Fraction, containers: set[str]) -> None:
    """Refuse a file whose clock was reset along the way. `ticks`: decoding times of the pictures, in file order."""
    steps = [later - earlier for earlier, later in zip(ticks, ticks[1:])]
    fault = ""
    if min(steps, default=0) * time_base < -CLOCK_BACK:
        fault = "jump backwards"
    elif containers & CLOCKED_CONTAINERS and max(steps, default=0) * time_base > CLOCK_AHEAD:
        # A still picture leaves such a gap too, but then the sound goes on through it.
        out = run([ffprobe, "-v", "error", "-show_entries", "packet=dts_time", "-of", "csv=p=0", str(path)]).stdout
        times = sorted(float(text) for text in out.replace(",", " ").split() if text != "N/A")
        leap = max(later - earlier for earlier, later in zip(times, times[1:]))
        if leap > CLOCK_AHEAD:
            fault = f"leap ahead by {leap:.0f} s"
    if fault:
        raise ShotnoteError(f"the timestamps in {path} {fault}; convert it to MP4 first and use that file")


def _frame_times(
    path: Path, ffprobe: str, index: int, time_base: Fraction, containers: set[str]
) -> tuple[list[int], int]:
    """(presentation timestamps, end of the last frame) from the packets, or by decoding if they lack them."""
    def listing(entries: str) -> list[list[str]]:
        out = run([ffprobe, "-v", "error", "-select_streams", str(index), "-show_entries", entries,
                   "-of", "csv=p=0", str(path)]).stdout
        return [line.split(",") for line in out.splitlines() if line]

    # Packets flagged D lie outside the container's edit list and never become frames.
    packets = [row for row in listing("packet=pts,dts,duration,flags") if len(row) >= 4 and "D" not in row[3]]
    _check_clock(path, ffprobe, [int(row[1]) for row in packets if row[1] != "N/A"], time_base, containers)
    rows = [[row[0], row[2]] for row in packets]
    if not rows or any(row[0] == "N/A" for row in rows):
        rows = [row for row in listing("frame=best_effort_timestamp") if row[0] != "N/A"]
    if not rows:
        raise ShotnoteError(f"no video frames could be read from {path}")
    pts = sorted({int(row[0]) for row in rows})
    last = next((row[1] for row in rows if int(row[0]) == pts[-1] and len(row) > 1), "N/A")
    step = round((pts[-1] - pts[0]) / (len(pts) - 1)) if len(pts) > 1 else round(1 / (30 * time_base))
    return pts, pts[-1] + (int(last) if last.isdigit() and int(last) > 0 else max(step, 1))


def read_source(path: Path, ffprobe: str) -> Source:
    info = probe_video(path, ffprobe)
    path = Path(os.path.abspath(path))
    data = json.loads(run([ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]).stdout)
    streams = data["streams"]
    video = next(s for s in streams
                 if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic"))
    # Recent phones add a second audio track in a codec ffmpeg cannot name, let alone decode.
    audio = [s for s in streams if s.get("codec_type") == "audio" and s.get("codec_name") not in (None, "none", "unknown")]
    sound = next((s for s in audio if s.get("disposition", {}).get("default")), audio[0] if audio else None)
    containers = set(data["format"].get("format_name", "").split(","))

    time_base = Fraction(video["time_base"])
    pts, end = _frame_times(path, ffprobe, video["index"], time_base, containers)
    # Shot times count from the start of the file, which another stream may have to itself.
    file_start = Fraction(data["format"].get("start_time") or "0")
    offset = round(file_start / time_base)
    pts, end = [tick - offset for tick in pts], end - offset
    rate, constant = _frame_rate(pts, time_base, video)
    if not constant and "duration" in video and "start_time" in video:
        # The container knows how long the last frame stays; its packet may not.
        stated = Fraction(video["start_time"]) + Fraction(video["duration"]) - file_start
        end = max(end, round(stated / time_base))
    if constant:
        # Undo the rounding of the container's timestamps.
        grid = _even_grid(rate)
        first, step = round(pts[0] * time_base / grid), round(1 / (rate * grid))
        length = max(len(pts), round((end - pts[0]) * time_base * rate))
        time_base, pts, end = grid, range(first, first + len(pts) * step, step), first + length * step
    audio_end = None
    if sound and "duration" in sound and "start_time" in sound:
        audio_end = Fraction(sound["start_time"]) + Fraction(sound["duration"]) - file_start

    width, height = info.width // 2 * 2, info.height // 2 * 2
    decoded = (video["width"], video["height"]) if info.rotation % 180 == 0 else (video["height"], video["width"])
    if decoded != (info.width, info.height):
        fit = f"scale={width}:{height},setsar=1"  # the pixels are not square
    else:
        fit = "" if decoded == (width, height) else f"crop={width}:{height}:0:0"

    pixels = video.get("pix_fmt", "")
    is_rgb = pixels.startswith(("rgb", "bgr", "gbr", "argb", "abgr", "0rgb", "0bgr", "pal8"))
    space = video.get("color_space", "unknown")
    # Players guess like this too when a file names no matrix, or one they do not know.
    if space in _SCALE_MATRICES:
        known = space
    elif space == "ictcp" or video.get("color_primaries") == "bt2020":
        known = "bt2020nc"
    else:
        known = "bt709" if min(width, height) >= 720 else "smpte170m"
    return Source(
        path=path,
        info=info,
        width=width,
        height=height,
        fit=fit,
        video_index=video["index"],
        audio_index=sound["index"] if sound else None,
        audio_copy=bool(sound) and sound["codec_name"] == "aac" and bool(containers & {"mp4", "matroska"}),
        # Two bits per sample are plenty. With four, the AAC encoder of ffmpeg 9 can loop forever.
        audio_bitrate=min(192_000, 2 * int(sound["sample_rate"]) * sound["channels"]) if sound else 0,
        audio_end=audio_end,
        is_rgb=is_rgb,
        color_space=known if is_rgb else "unknown" if space == "reserved" else space,
        known_space=known,
        transfer=video.get("color_transfer", "unknown"),
        full_range=video.get("color_range") == "pc" or pixels.startswith("yuvj"),
        start=file_start,
        time_base=time_base,
        pts=pts,
        end=end,
        rate=rate,
        constant_rate=constant,
    )


# --- which card is on screen at which frame -----------------------------------------------


@dataclass(frozen=True)
class Span:
    """A card on screen, in output frames: from `first` up to but not including `last`."""

    card: HudCard
    first: int
    last: int
    badges: tuple[tuple[Badge, int, int], ...] = ()  # study mode: (what it says, first, last) of each


@dataclass(frozen=True)
class Slowdown:
    """Where the frames of a slowed shot go: output frame `first + k` shows slot `start + floor(k * factor)`.

    So slot n of the shot comes first at frame ceil(n / factor), or sooner if that is past the end:
    the shot lasts only `extra` frames longer than it has slots.
    """

    factor: Fraction
    start: int
    first: int
    extra: int

    def frame(self, slot: int) -> int:
        n = slot - self.start
        return self.first + min(math.ceil(n / self.factor), n + self.extra)

    @property
    def expression(self) -> str:
        """The same for ffmpeg, with the slot in PTS."""
        n = f"(PTS-{self.start})"
        return f"{self.first}+min(ceil({n}*{self.factor.denominator}/{self.factor.numerator}),{n}+{self.extra})"


@dataclass(frozen=True)
class Piece:
    """Study mode: output frames `first` to `last` show slots `start` to `stop` of the source's own frame grid.

    More frames than slots is slow motion. No slots at all is a hold on the frame at `start`.
    """

    start: int
    stop: int
    first: int
    last: int
    slowdown: Slowdown | None = None

    @property
    def held(self) -> bool:
        return self.start == self.stop

    @property
    def slowed(self) -> bool:
        return not self.held and self.last - self.first > self.stop - self.start

    @property
    def plain(self) -> bool:
        return not self.held and not self.slowed


@dataclass(frozen=True)
class Timeline:
    time_base: Fraction
    ticks: Sequence[int]  # timestamp of every output frame, in time_base units
    spans: Sequence[Span]
    # Study mode: the whole output in order. The first piece starts before slot 0 when the video starts late.
    pieces: Sequence[Piece] = ()
    # Overlay mode: how long the last frame stays, when an encoder could not tell from the frame rate.
    last_length: int | None = None


def _frame_at(source: Source, seconds: float) -> int:
    """Index of the first frame of a shot that starts at `seconds`; len(pts) past the last frame.

    Shot times are rounded, so a frame up to half a frame earlier counts when it is the nearer one.
    """
    pts, tick = source.pts, seconds / source.time_base
    index = bisect.bisect_left(pts, tick)
    half = 1 / (2 * source.rate * source.time_base)
    if index and tick - pts[index - 1] <= half:
        following = pts[index] if index < len(pts) else source.end
        if tick - pts[index - 1] < following - tick:
            return index - 1
    return index


def _shot_frames(source: Source, cards: Sequence[HudCard]) -> list[tuple[HudCard, int, int]]:
    shots = [(card, _frame_at(source, card.start), _frame_at(source, card.end)) for card in cards]
    # Shots may overlap by a rounding error; the later one wins.
    following = [first for _, first, _ in shots[1:]] + [len(source.pts)]
    return [(card, first, min(last, after)) for (card, first, last), after in zip(shots, following)]


def _held_frame(source: Source, card: HudCard, first: int, last: int, at: float | None) -> int:
    """The frame of a shot that is on screen `at` a time, or its middle one, which extract_shots.py saves as the keyframe."""
    if at is None:
        frame = bisect.bisect_left(source.pts, ((card.start + card.end) / 2 - KEYFRAME_MARGIN) / source.time_base)
    else:
        frame = bisect.bisect_right(source.pts, (at + KEYFRAME_MARGIN) / source.time_base) - 1
    return min(max(frame, first), last - 1)


def overlay_timeline(source: Source, cards: Sequence[HudCard]) -> Timeline:
    spans = [Span(card, first, last) for card, first, last in _shot_frames(source, cards) if first < last]
    last_length = source.end - source.pts[-1]
    if source.constant_rate and last_length == 1 / (source.rate * source.time_base):
        last_length = None
    return Timeline(source.time_base, source.pts, spans, last_length=last_length)


def study_timeline(source: Source, cards: Sequence[HudCard], steps: Mapping[int, StudyStep]) -> Timeline:
    rate = source.rate
    per_tick = source.time_base * rate
    slots = range(len(source.pts)) if source.constant_rate else _slots(source.pts, source.time_base, rate)
    finish = max(slots[-1] + 1, math.floor((source.end - source.pts[0]) * per_tick + Fraction(1, 2)))
    lead = max(0, math.floor(source.pts[0] * per_tick))
    spans: list[Span] = []
    pieces: list[Piece] = []
    slot, frame = -lead, 0  # how far the source and the output have come
    held, held_frames = Fraction(0), 0

    def go(stop: int, last: int, slowdown: Slowdown | None = None) -> tuple[int, int]:
        """Go on to slot `stop`, which comes at output frame `last`. Returns the frames from here to there."""
        nonlocal slot, frame
        piece = Piece(slot, stop, frame, last, slowdown)
        slot, frame = stop, last
        if pieces and pieces[-1].plain and piece.plain:
            pieces[-1] = dataclasses.replace(pieces[-1], stop=stop, last=last)
        elif piece.first < piece.last:
            pieces.append(piece)
        return piece.first, piece.last

    def play(stop: int) -> tuple[int, int]:
        return go(stop, frame + stop - slot)

    def hold(seconds: float) -> tuple[int, int]:
        nonlocal held, held_frames
        # Rounding the running total, not each hold, keeps the whole video exact to the frame.
        held += Fraction(str(seconds))
        before, held_frames = held_frames, math.floor(held * rate + Fraction(1, 2))
        return go(slot, frame + held_frames - before)

    for card, first, last in _shot_frames(source, cards):
        if first >= last:
            continue
        step = steps[card.number]
        begin, end = slots[first], slots[last] if last < len(slots) else finish
        still = slots[_held_frame(source, card, first, last, step.at)]
        play(begin)
        shown, badges = frame, []
        if step.mode == "slow":
            factor, badge = Fraction(str(step.factor)), slow_badge(step.factor)
            slowdown = Slowdown(factor, begin, frame, round((end - begin) / factor) - (end - begin))
            if step.hold:
                badges.append((badge, *go(still, slowdown.frame(still), slowdown)))
                pause = hold(step.hold)
                badges.append((FREEZE_BADGE, *pause))
                slowdown = dataclasses.replace(slowdown, first=slowdown.first + pause[1] - pause[0])
            badges.append((badge, *go(end, slowdown.frame(end), slowdown)))
        elif step.mode == "freeze":
            play(still)
            badges.append((FREEZE_BADGE, *hold(step.hold)))
        play(end)
        spans.append(Span(card, shown, frame, tuple(badge for badge in badges if badge[1] < badge[2])))
    play(finish)
    return Timeline(1 / rate, range(frame), spans, pieces)


# --- ffmpeg filter graphs -----------------------------------------------------------------


def _lookup(variable: str, steps: Sequence[tuple[str, str]], before: str) -> str:
    """An ffmpeg expression for a step function: the value of the last (threshold, value) reached.

    Balanced, because ffmpeg limits how deep an expression may nest.
    """
    if not steps:
        return before
    middle = len(steps) // 2
    threshold, value = steps[middle]
    left = _lookup(variable, steps[:middle], before)
    right = _lookup(variable, steps[middle + 1 :], value)
    return f"if(lt({variable},{threshold}),{left},{right})"


def _picture_chain(source: Source) -> list[str]:
    chain = [f"settb={source.time_base}"]
    if source.constant_rate:
        first, step = source.pts[0], 1 / (source.rate * source.time_base)
        chain.append(f"setpts='round((PTS-{first})/{step})*{step}+{first}'")
    if source.fit:
        chain.append(source.fit)
    if source.is_rgb:
        chain.append(f"scale=out_color_matrix={source.matrix}:out_range=tv")
    elif source.full_range and source.color_space in _SCALE_MATRICES:
        # Preserve the matrix and range when FFmpeg converts yuvj formats to yuv420p.
        chain.append(f"scale=in_range=pc:out_range=pc,setparams=colorspace={source.color_space}:range=full")
    return [*chain, "format=yuv420p"]


def _study_chain(source: Source, timeline: Timeline) -> list[str]:
    """Hold and slow frames without buffering: move them apart in time and let `fps` repeat each up to the next."""
    steps = []
    after_hold = False
    for piece in timeline.pieces:
        if not piece.held:
            place = piece.slowdown.expression if piece.slowed else f"PTS+{piece.first - piece.start}"
            # The held frame itself is already out, at the start of its hold.
            steps.append((str(piece.start + after_hold), place))
        after_hold = piece.held
    total = len(timeline.ticks)
    return [
        f"setpts=PTS-{source.pts[0]}",
        f"settb={1 / source.rate}",
        # The same rule as _slots.
        "setpts='if(eq(N,0),PTS,clip(PREV_OUTPTS+1,PTS,PTS+1))'",
        f"setpts='{_lookup('PTS', steps, f'PTS-{timeline.pieces[0].start}')}'",
        f"fps={source.rate}:start_time=0",
        # A hold at the very end has no later frame to stretch towards.
        f"tpad=stop={total}:stop_mode=clone",
        f"trim=end_frame={total}",
    ]


# --- the sound of a study video -----------------------------------------------------------


class Track:
    """The samples of a 16-bit WAV file. Outside of them it is silent."""

    def __init__(self, path: Path):
        with open(path, "rb") as file:
            self._data = mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ)
        at = 12
        while (tag := self._data[at : at + 4]) != b"data":
            size = struct.unpack("<I", self._data[at + 4 : at + 8])[0]
            if tag == b"fmt ":
                self.channels, self.rate = struct.unpack("<HI", self._data[at + 10 : at + 16])
            at += 8 + size
        self._start = at + 8
        self.length = (len(self._data) - self._start) // (2 * self.channels)

    @property
    def header(self) -> bytes:
        """What a file of the same format starts with. It leaves the length open: that field ends at 4 GB."""
        return self._data[: self._start - 4] + b"\xff" * 4

    def silence(self, count: int) -> array.array:
        return array.array("h", bytes(2 * self.channels * count))

    def read(self, start: int, count: int) -> array.array:
        """`count` samples of every channel, interleaved."""
        begin, end = (min(max(at, 0), self.length) for at in (start, start + count))
        samples = self.silence(min(max(-start, 0), count))
        width = 2 * self.channels
        samples.frombytes(self._data[self._start + begin * width : self._start + end * width])
        samples.extend(self.silence(count - len(samples) // self.channels))
        return samples

    def close(self) -> None:
        self._data.close()


def _mix(samples: array.array, channels: int) -> list[int]:
    """The channels added together."""
    return samples.tolist() if channels == 1 else list(map(sum, zip(*[iter(samples)] * channels)))


def _loudest_of_opposites(samples: array.array, channels: int) -> int | None:
    """The loudest channel, if the channels cancel each other out when they are added together."""
    parts = [samples[n :: 8 * channels].tolist() for n in range(channels)]  # every eighth sample will do
    mix = list(map(sum, zip(*parts)))
    loudness = [sum(map(operator.mul, part, part)) for part in parts]
    if sum(map(operator.mul, mix, mix)) >= OPPOSITE_SHARE * sum(loudness):
        return None
    return loudness.index(max(loudness))


def _best_match(pattern: Sequence[int], samples: Sequence[int], home: int, reach: int) -> tuple[int, float]:
    """Where in `samples`, up to `reach` around `home`, something like `pattern` starts, and how alike it is (0 to 1).

    Of places that are about as good, the one closer to home wins.
    """
    size = len(pattern)
    energy = [0, *itertools.accumulate(map(operator.mul, samples, samples))]
    own = math.sqrt(sum(map(operator.mul, pattern, pattern)))
    best, found, likeness = 0.0, home, 0.0
    for at in range(max(0, home - reach), min(len(samples) - size, home + reach) + 1):
        product = sum(map(operator.mul, pattern, samples[at : at + size]))
        if product > 0:
            alike = product / own / math.sqrt(energy[at + size] - energy[at])
            score = alike * (1 - 0.1 * abs(at - home) / max(1, reach))
            if score > best:
                best, found, likeness = score, at, alike
    return found, likeness


@functools.lru_cache(maxsize=64)
def _crossfade(count: int, channels: int, likeness: float) -> tuple[list[float], list[float]]:
    """Gains that lead from one sound to another at a steady loudness, which depends on how alike the two are."""
    falling, rising = [], []
    for n in range(count):
        new = 0.5 - 0.5 * math.cos(math.pi * (n + 0.5) / count)
        old = 1 - new
        level = math.sqrt(old * old + new * new + 2 * likeness * old * new)
        falling += [old / level] * channels
        rising += [new / level] * channels
    return falling, rising


def _stretched(track: Track, start: int, taken: int, count: int) -> Iterator[array.array]:
    """`taken` samples from `start` on, made to last `count` at the same pitch.

    Pieces of the sound overlap, further apart than they were. Each is moved a little to where it
    continues the one before it; the first and the last stay in place, so the result joins the
    sound around it without a break. ffmpeg's atempo would not do: after a silence it is early by
    40 ms at half speed and by 90 ms at a quarter, and its output is shorter than asked for.
    """
    parts = max(1, round(count / (STRETCH_HOP * track.rate)))
    coarse = max(1, track.rate // 6000)
    window = round(OPPOSITE_WINDOW * track.rate)

    def thin(samples: list[int]) -> list[int]:
        return list(map(sum, zip(*[iter(samples)] * coarse)))

    position = start
    for part in range(1, parts + 1):
        size = part * count // parts - (part - 1) * count // parts
        following = start + part * taken // parts - size
        reach = round(STRETCH_REACH * track.rate) if part < parts else 0
        loudest = _loudest_of_opposites(track.read(position - window // 2, window), track.channels)
        old, around = track.read(position, size), track.read(following - reach, size + 2 * reach)
        # All channels move together, to where their sum fits best, or else the loudest of them.
        pattern, around = (
            _mix(samples, track.channels) if loudest is None else samples[loudest :: track.channels].tolist()
            for samples in (old, around)
        )
        place = reach
        if reach:
            place = coarse * _best_match(thin(pattern), thin(around), reach // coarse, reach // coarse)[0]
        place, likeness = _best_match(pattern, around, place, min(coarse, reach))
        following += place - reach
        falling, rising = _crossfade(size, track.channels, round(likeness, 1))
        mixed = map(operator.add, map(operator.mul, old, falling),
                    map(operator.mul, track.read(following, size), rising))
        yield array.array("h", [max(-32768, min(32767, int(value))) for value in mixed])
        position = following + size


def _faded(
    blocks: Iterator[array.array], channels: int, count: int, fade: int, at_start: bool, at_end: bool
) -> Iterator[array.array]:
    """`count` samples in blocks, rising from silence at the start or falling to it at the end."""
    fade, done = min(fade, count // 2), 0
    for block in blocks:
        size = len(block) // channels
        near = set()
        if at_start:
            near.update(range(done, min(fade, done + size)))
        if at_end:
            near.update(range(max(done, count - fade), done + size))
        for n in near:
            gain = min((n + 0.5) / fade if at_start else 1, (count - n - 0.5) / fade if at_end else 1)
            for index in range((n - done) * channels, (n - done + 1) * channels):
                block[index] = int(block[index] * gain)
        done += size
        yield block


def study_sound(source: Source, timeline: Timeline, ffmpeg: str, work: Path) -> Path:
    """Write the sound that goes with the pieces of the timeline: as it was, slowed at its own pitch, or silent.

    Every piece is placed by its own frame numbers, so nothing adds up over the length of a video.
    """
    decoded, result = work / "sound.wav", work / "study.wav"
    # Fill gaps between packets, and start at the start of the file.
    filters = "aresample=async=1:min_hard_comp=0.01:first_pts=0"
    if source.audio_end is not None:
        # Drop the padding some decoders leave after the last sample.
        filters += f",atrim=end={float(source.audio_end):.6f}"
    run([ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", *source.input, "-map", f"0:{source.audio_index}",
         "-af", filters, "-c:a", "pcm_s16le", "-bitexact", "-map_metadata", "-1", "-f", "wav", str(decoded)])
    with contextlib.closing(Track(decoded)) as track, open(result, "wb") as file:
        opening = source.pts[0] * source.time_base  # when slot 0 shows
        fade = round(SOUND_FADE * track.rate)
        # Only slowed shots take any time worth mentioning.
        progress = _Progress("slowed sound: ", sum(piece.last - piece.first for piece in timeline.pieces if piece.slowed))
        slowed = 0  # samples so far
        file.write(track.header)
        for before, piece, after in zip((None, *timeline.pieces), timeline.pieces, (*timeline.pieces[1:], None)):
            begin, end = (round(frame / source.rate * track.rate) for frame in (piece.first, piece.last))
            start, stop = (round((opening + slot / source.rate) * track.rate) for slot in (piece.start, piece.stop))
            count, step = end - begin, 1 << 16
            if piece.held:
                blocks = (track.silence(min(step, count - at)) for at in range(0, count, step))
            elif piece.slowed:
                blocks = _stretched(track, start, stop - start, count)
            else:
                blocks = (track.read(start + at, min(step, count - at)) for at in range(0, count, step))
            rises, falls = before is not None and before.held, after is None or after.held
            for block in blocks if piece.held else _faded(blocks, track.channels, count, fade, rises, falls):
                file.write(block)
                if piece.slowed:
                    slowed += len(block) // track.channels
                    progress(int(slowed / track.rate * source.rate))
    decoded.unlink()
    return result


# --- the two ways to draw the HUD ---------------------------------------------------------


@dataclass(frozen=True)
class Hud:
    """What a renderer adds to the ffmpeg command."""

    inputs: list[str]  # extra input arguments
    graph: str  # from [base] to [v]
    missing: str  # characters no font could draw
    keep: list[Path]  # files --keep-hud saves


def _centiseconds(timeline: Timeline, frames: set[int], stretch: int) -> dict[int, int] | None:
    """A timestamp for each frame that lies after the previous frame and before this one, if ASS can express it."""
    ticks, unit = timeline.ticks, timeline.time_base * stretch * 100
    times = {}
    for frame in frames:
        if frame <= 0:
            times[frame] = 0
        elif frame >= len(ticks):
            times[frame] = math.ceil(ticks[-1] * unit) + 100
        else:
            before, at = ticks[frame - 1] * unit, ticks[frame] * unit
            # libass sees frame times cut down to whole milliseconds, hence the 0.1 cs.
            latest = math.floor(at - Fraction(1, 10))
            times[frame] = min(latest, round((before + at) / 2))
            if times[frame] <= before:
                return None
    return times


def _hdr_code(code: int, transfer: str) -> int:
    """An 8-bit sRGB value as the PQ or HLG value that shows it at SDR brightness: white at 203 nits (BT.2408)."""
    value = code / 255
    light = value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
    if transfer == _PQ:
        power = (light * 203 / 10000) ** (2610 / 16384)
        signal_level = ((3424 / 4096 + 2413 / 128 * power) / (1 + 2392 / 128 * power)) ** (2523 / 32)
    else:
        a, b, c = 0.17883277, 0.28466892, 0.55991073
        scene = light * (math.exp((0.75 - c) / a) + b) / 12  # HLG puts that white at 75% signal
        signal_level = math.sqrt(3 * scene) if scene <= 1 / 12 else a * math.log(12 * scene - b) + c
    return round(signal_level * 255)


def _hdr_style(style: HudStyle, transfer: str) -> HudStyle:
    colors = {
        field.name: tuple(_hdr_code(code, transfer) for code in getattr(style, field.name))
        for field in dataclasses.fields(style) if field.name.endswith("_color")
    }
    return dataclasses.replace(style, **colors)


def ass_hud(
    timeline: Timeline, style: HudStyle, font: FontChoice, source: Source, ffmpeg: str, work: Path, *, show_prompt: bool
) -> Hud:
    if source.transfer in (_PQ, _HLG):
        style = _hdr_style(style, source.transfer)
    frames = {f for span in timeline.spans for f in (span.first, span.last)}
    frames |= {f for span in timeline.spans for _, *ends in span.badges for f in ends}
    for stretch in (1, 10, 100, 1000):
        times = _centiseconds(timeline, frames, stretch)
        if times is not None:
            break
    else:
        raise hud_ass.CannotDraw("the frames are too close together for ASS timestamps")

    hud_ass.install_font(font, work)
    text = "".join(
        shown_text(span.card, badge, show_prompt=show_prompt)
        for span in timeline.spans for badge in [badge for badge, _, _ in span.badges] or [None]
    )
    # The layout has to know about the ellipsis, but it is only missing where the text itself has one.
    undrawable = hud_ass.find_undrawable(ffmpeg, text + hud_png.ELLIPSIS, style, font, work)
    missing = "".join(char for char in undrawable if char in text)
    timings = [
        hud_ass.CardTiming(
            span.card, times[span.first], times[span.last],
            tuple((badge, times[first], times[last]) for badge, first, last in span.badges),
        )
        for span in timeline.spans
    ]
    path = work / "hud.ass"
    document = hud_ass.build_ass(timings, style, font, show_prompt=show_prompt, undrawable=frozenset(undrawable))
    path.write_text(document, encoding="utf-8")
    if timings:
        hud_ass.check_drawn(ffmpeg, path.name, (timings[0].start + timings[0].end) / 200, style, font, work)
    burn = hud_ass.ass_filter(path.name)
    if stretch != 1:
        # Frames closer than 10 ms do not fit ASS timestamps: draw in slow motion.
        burn = f"setpts=PTS*{stretch},{burn},setpts=PTS/{stretch}"
    if source.color_space != source.known_space:
        burn = f"setparams=colorspace={source.known_space},{burn},setparams=colorspace={source.color_space}"
    return Hud([], f"[base]{burn}[v]", missing, [path])


def png_hud(
    timeline: Timeline, style: HudStyle, font: FontChoice, source: Source, backend: str, work: Path, *, show_prompt: bool
) -> Hud:
    """One input that shows each HUD image in turn, retimed to the frames where the HUD changes."""
    folder = work / "png"
    said = {span.card.number: list(dict.fromkeys(badge for badge, _, _ in span.badges)) for span in timeline.spans}
    drawn = []
    # render_cards takes one badge per card, so shots that are both slowed and held go through it twice.
    for turn in range(max(1, *map(len, said.values()))):
        badges = {number: some[turn] for number, some in said.items() if turn < len(some)}
        cards = [span.card for span in timeline.spans if turn == 0 or span.card.number in badges]
        drawn.append(hud_png.render_cards(
            cards, style, font, folder, backend=backend, badges=badges, show_prompt=show_prompt))
    images = drawn[0]

    changes: list[tuple[int, Path]] = [(0, images["blank"])]
    for span in timeline.spans:
        card = images["cards"][span.card.number]
        changes.append((span.first, card))
        for badge, first, last in span.badges:
            turn = said[span.card.number].index(badge)
            changes += [(first, drawn[turn]["badged"][span.card.number]), (last, card)]
        changes.append((span.last, images["blank"]))
    # Of several changes on one frame only the last is seen.
    changes = [change for change, after in itertools.zip_longest(changes, changes[1:]) if not after or after[0] != change[0]]

    ticks = timeline.ticks
    # Halfway between two frames, so that rounding on either side cannot move a change to another frame.
    steps = [
        (str(n), str((ticks[frame - 1] + ticks[frame] + 1) // 2))
        for n, (frame, _) in enumerate(changes) if 0 < frame < len(ticks)
    ]
    images_shown = [path for frame, path in changes if frame < len(ticks)]
    listing = "".join(f"file 'png/{path.name}'\nduration 1\n" for path in images_shown)
    (work / "hud.ffconcat").write_text("ffconcat version 1.0\n" + listing, encoding="utf-8")
    dim = ""
    if source.transfer in (_PQ, _HLG):
        # On the finished images, so that emoji are dimmed as well.
        codes = [(str(code), str(_hdr_code(code, source.transfer))) for code in range(1, 256)]
        table = _lookup("val", codes, "0")
        dim = f"format=rgba,lutrgb=r='{table}':g='{table}':b='{table}',"
    graph = (
        f"[1:v]settb={timeline.time_base},setpts='{_lookup('N', steps, str(min(0, ticks[0])))}',{dim}"
        f"scale=out_color_matrix={source.matrix}:out_range={'pc' if source.full_range else 'tv'},format=yuva420p,"
        # Labelled like the picture itself, or ffmpeg would look for a conversion between the two.
        f"setparams=colorspace={source.color_space}:range={'full' if source.full_range else 'limited'}[hud];"
        "[base][hud]overlay=format=yuv420:eof_action=repeat[v]"
    )
    inputs = ["-f", "concat", "-safe", "0", "-threads", "1", "-i", "hud.ffconcat"]
    missing = "".join(dict.fromkeys(char for turn in drawn for char in turn["missing"]))
    return Hud(inputs, graph, missing, sorted(folder.iterdir()))


# --- stopping and cleaning up -------------------------------------------------------------

_STOP_SIGNALS = [getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]


class Stopped(BaseException):
    """A signal asked the run to end. Not an Exception, so that nothing takes it for a failure and carries on."""

    def __init__(self, number: int):
        super().__init__(number)
        self.number = number


def _stop(number: int, frame: object) -> None:
    raise Stopped(number)


@contextlib.contextmanager
def _signals_held() -> Iterator[None]:
    """Make signals wait until the block is done. A program started in it, unlike with a signal mask, still gets its own."""
    held: list[int] = []
    numbers = [number for number in _STOP_SIGNALS if signal.getsignal(number) is _stop]
    for number in numbers:
        signal.signal(number, lambda received, frame: held.append(received))
    try:
        yield
    finally:
        for number in numbers:
            signal.signal(number, _stop)
        if held:
            raise Stopped(held[0])


class Scratch:
    """The temporary files of one run. Remembers what it created and removes only that."""

    def __init__(self) -> None:
        self._folders: list[Path] = []
        self._partials: list[Path] = []

    def folder(self) -> Path:
        with _signals_held():
            path = Path(tempfile.mkdtemp(prefix="shotnote-"))
            self._folders.append(path)
        return path

    def partial(self, out: Path) -> Path:
        """A new empty file next to `out`, to be moved there once it is complete."""
        with _signals_held():
            try:
                handle, name = tempfile.mkstemp(prefix="shotnote-", suffix=f".part{out.suffix}", dir=out.parent)
            except OSError as exc:
                raise ShotnoteError(f"cannot write to the folder {out.parent}: {exc.strerror or exc}") from exc
            os.close(handle)
            self._partials.append(Path(name))
        return Path(name)

    def publish(self, partial: Path, out: Path) -> None:
        with _signals_held():
            # Temporary files are private to their owner; the result gets the permissions of any new file.
            mask = os.umask(0)
            os.umask(mask)
            with contextlib.suppress(OSError):  # some mounted volumes have no permissions to change
                partial.chmod(0o666 & ~mask)
            try:
                os.replace(partial, out)
            except OSError as exc:
                raise ShotnoteError(f"cannot write {out}: {exc.strerror or exc}") from exc
            self._partials.remove(partial)

    def clear(self) -> None:
        for partial in self._partials:
            with contextlib.suppress(OSError):
                partial.unlink(missing_ok=True)
        for folder in self._folders:
            shutil.rmtree(folder, ignore_errors=True)


@contextlib.contextmanager
def _scratch() -> Iterator[Scratch]:
    """Scratch space that is gone afterwards, also when a signal ends the block, which then raises Stopped."""
    scratch = Scratch()
    # Whoever started the script may have chosen to ignore a signal, as nohup does.
    handlers = {number: signal.getsignal(number) for number in _STOP_SIGNALS}
    handlers = {number: handler for number, handler in handlers.items() if handler != signal.SIG_IGN}
    try:
        for number in handlers:
            signal.signal(number, _stop)
        yield scratch
    finally:
        for number in handlers:
            signal.signal(number, signal.SIG_IGN)  # a second signal must not interrupt this
        scratch.clear()
        for number, handler in handlers.items():
            signal.signal(number, handler)


# --- running ffmpeg -----------------------------------------------------------------------


def _video_encoder(ffmpeg: str, source: Source, crf: int) -> list[str]:
    encoders = ffmpeg_encoders(ffmpeg)
    if "libx264" in encoders:
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf)]
    # Hardware encoders are often compiled in without the hardware being there, so try each one.
    bitrate = max(1_000_000, round(source.width * source.height * min(float(source.rate), 60) * 0.12))
    for name in [*_OTHER_H264, *sorted(e for e in encoders if e.startswith("h264_") and e not in _OTHER_H264)]:
        if name not in encoders:
            continue
        options = ["-c:v", name, "-b:v", str(bitrate)]
        trial = run([ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-f", "lavfi",
                     "-i", f"color=s={source.width}x{source.height}:r=30:d=0.2,format=yuv420p",
                     *options, "-f", "null", "-"], check=False)
        if trial.returncode == 0:
            return options
    raise ShotnoteError(f"{ffmpeg} has no working H.264 encoder; use a build with libx264 (--ffmpeg PATH)")


def _audio_encoder(ffmpeg: str, bitrate: int) -> list[str]:
    encoders = ffmpeg_encoders(ffmpeg)
    for name in ("aac", "aac_at", "libfdk_aac", "aac_mf"):
        if name in encoders:
            return ["-c:a", name, "-b:a", str(bitrate)]
    raise ShotnoteError(f"{ffmpeg} has no AAC encoder; use another build (--ffmpeg PATH)")


@functools.lru_cache(maxsize=None)
def _options(ffmpeg: str) -> str:
    return run([ffmpeg, "-hide_banner", "-h", "long"]).stdout


def _graph_option(ffmpeg: str) -> str:
    """The option that reads a filter graph from a file: too long for a Windows command line otherwise."""
    return "-filter_complex_script" if "\n-filter_complex_script" in _options(ffmpeg) else "-/filter_complex"


def _timestamp_options(ffmpeg: str, time_base: Fraction, rate: Fraction | None = None) -> list[str]:
    """Hand every frame to the encoder at its own time. By default ffmpeg rounds times to the frame rate."""
    mode = "-fps_mode" if "\n-fps_mode" in _options(ffmpeg) else "-vsync"
    if rate is not None:
        return [mode, "cfr", "-r:v", str(rate)]
    return [mode, "vfr", "-enc_time_base:v", f"{time_base.numerator}:{time_base.denominator}"]


def _last_frame_options(ffmpeg: str, timeline: Timeline) -> list[str]:
    """Make the last frame stay as long as in the source: seconds, often, in GIFs and screen recordings."""
    if timeline.last_length is None or "setts" not in run([ffmpeg, "-hide_banner", "-bsfs"]).stdout.split():
        return []
    after = float((timeline.ticks[-1] - Fraction(1, 2)) * timeline.time_base)
    length = float(timeline.last_length * timeline.time_base)
    # MP4 measures a track in decoding order: a B-frame after the last picture would cut it short.
    return ["-bf", "0", "-bsf:v", f"setts=duration='if(gt(PTS*TB,{after:.9f}),{length:.9f}/TB,DURATION)'"]


_LOG_LINE = re.compile(r"(?:\[[^\]]* @ [^\]]*\] )*\[(\w+)\] (.*)")


def _failure(code: int, problems: Sequence[str]) -> str:
    if code < 0:
        with contextlib.suppress(ValueError):
            return f"ffmpeg was stopped by {signal.Signals(-code).name}"
    return "ffmpeg failed: " + ("\n  ".join(problems) or f"exit {code}")


class _Progress:
    """Prints a line at every quarter of a step."""

    def __init__(self, label: str, frames: int):
        self._label, self._frames, self._reported = label, frames, 0

    def __call__(self, done: int) -> None:
        quarter = done * 4 // self._frames
        if self._reported < quarter < 4:
            self._reported = quarter
            print(f"  {self._label}{quarter * 25}% ({done} of {self._frames} frames)", flush=True)


def _run_ffmpeg(command: list[str], work: Path, frames: int) -> str:
    """Run the render, reporting progress. Returns the characters libass could not draw."""
    # The first complaints name the cause, unless they are about a damaged source; then it is the last ones.
    first: list[str] = []
    recent: collections.deque[str] = collections.deque(maxlen=4)
    missing: dict[str, None] = {}

    def read_log(stream: IO[str]) -> None:
        # Line by line: libass repeats its complaints on every frame.
        for line in stream:
            char = hud_ass.missing_in_log(line)
            if char:
                missing[char] = None
                continue
            entry = _LOG_LINE.match(line)
            if entry and entry[1] in ("error", "fatal", "panic") and entry[2] not in (*first, *recent):
                (first if len(first) < 4 else recent).append(entry[2])

    process = None
    try:
        with _signals_held():  # until there is something for `finally` to end
            try:
                process = subprocess.Popen(
                    command, cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True, encoding="utf-8", errors="replace",
                )
            except OSError as exc:
                raise ShotnoteError(f"could not run {command[0]}: {exc}") from exc
            reader = threading.Thread(target=read_log, args=(process.stderr,), daemon=True)
            reader.start()
        progress = _Progress("", frames)
        for line in process.stdout:
            key, _, value = line.strip().partition("=")
            if key == "frame" and value.isdigit():
                progress(int(value))
        process.wait()
        reader.join()
    finally:
        if process:
            with process:  # closes the pipes and waits for the end
                process.kill()  # does nothing to a process that has ended
                reader.join(5)
    if process.returncode != 0:
        raise ShotnoteError(_failure(process.returncode, [*first, *recent]))
    return "".join(missing)


def render(
    source: Source, timeline: Timeline, hud: Hud, sound: Path | None, out: Path, ffmpeg: str, work: Path, *, crf: int
) -> str:
    """Encode `out`, with `sound` in place of the source's own. Returns the characters libass could not draw."""
    picture = _picture_chain(source) + (_study_chain(source, timeline) if timeline.pieces else [])
    graph = [f"[0:{source.video_index}]{','.join(picture)}[base]", hud.graph]
    inputs, audio = [*source.input, *hud.inputs], []
    if source.audio_index is not None:
        if sound:
            audio = ["-map", str(inputs.count("-i")), *_audio_encoder(ffmpeg, source.audio_bitrate)]
            inputs += ["-ignore_length", "1", "-i", str(sound)]
        elif source.audio_copy:
            audio = ["-map", f"0:{source.audio_index}", "-c:a", "copy"]
        else:
            audio = ["-map", f"0:{source.audio_index}", *_audio_encoder(ffmpeg, source.audio_bitrate)]
    # FFmpeg 7 can write a zero-duration final packet in VFR mode. Use CFR only
    # for regular, zero-based overlays with no extended final frame.
    rate = None
    if source.constant_rate and not timeline.pieces and timeline.ticks[0] == 0 and timeline.last_length is None:
        rate = source.rate
    (work / "graph.txt").write_text(";\n".join(graph), encoding="utf-8")
    return _run_ffmpeg([
        ffmpeg, "-hide_banner", "-nostdin", "-y", "-nostats", "-loglevel", "level+info", "-progress", "pipe:1",
        *inputs, _graph_option(ffmpeg), "graph.txt",
        "-map", "[v]", *_video_encoder(ffmpeg, source, crf), "-pix_fmt", "yuv420p",
        *_timestamp_options(ffmpeg, timeline.time_base, rate), *_last_frame_options(ffmpeg, timeline), *audio,
        # Chapter marks would point at the wrong places once shots last longer.
        *(["-map_chapters", "-1"] if timeline.pieces else []),
        "-max_muxing_queue_size", "4096", "-movflags", "+faststart", "-f", "mp4", str(out),
    ], work, len(timeline.ticks))


# --- command line -------------------------------------------------------------------------


def choose_renderer(requested: str, ffmpeg: str | None) -> tuple[str, str]:
    """(renderer, ffmpeg) for this machine. Raises ShotnoteError saying what is missing."""
    plain = os.path.abspath(find_ffmpeg(ffmpeg, require_filters=("overlay",)))
    if requested in ("auto", "ass"):
        try:
            return "ass", os.path.abspath(find_ffmpeg(ffmpeg, require_filters=("ass",)))
        except ShotnoteError:
            if requested == "ass":
                raise
    backends = hud_png.available_backends()
    if requested == "auto":
        if not backends:
            raise ShotnoteError(
                f"nothing on this machine can draw the HUD: {plain} was built without libass, "
                "and there is no image renderer. Do one of these:\n"
                "  - use an ffmpeg with libass: --ffmpeg PATH or SHOTNOTE_FFMPEG "
                "(macOS: brew install ffmpeg-full; Debian/Ubuntu: sudo apt install ffmpeg; "
                "Windows: winget install Gyan.FFmpeg)\n"
                "  - install Pillow: python3 -m pip install pillow"
            )
        return backends[0], plain
    if requested not in backends:
        reason = {
            "coretext": "it draws with macOS system frameworks, which this machine does not have",
            "pillow": "Pillow is not installed for this Python; run: python3 -m pip install pillow",
        }[requested]
        raise ShotnoteError(f"--renderer {requested} is not available: {reason}")
    return requested, plain


def _check_times(source: Source, cards: Sequence[HudCard], annotations: dict) -> tuple[list[str], list[str]]:
    """(errors, warnings) about shots that do not fit this video."""
    end, last_frame = (float(tick * source.time_base) for tick in (source.end, source.pts[-1]))
    errors, warnings = [], []
    positions = {shot["shot_id"]: index for index, shot in enumerate(annotations["shots"])}
    for card, first, last in _shot_frames(source, cards):
        where = functools.partial(shot_field, positions[card.number], card.number)
        if first >= len(source.pts):
            errors.append(f"{where('.start')}: {card.start} is after the last frame of the video ({last_frame:.3f} s)")
        elif card.end > end + 0.5:
            warnings.append(f"{where('.end')}: {card.end} is past the end of the video ({end:.3f} s)")
        elif first >= last:
            warnings.append(f"{where()}: shorter than one frame, so its HUD never shows")
    return errors, warnings


def _save_hud(files: Sequence[Path], folder: Path) -> None:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for path in files:
            shutil.copyfile(path, folder / path.name)
    except OSError as exc:
        raise ShotnoteError(f"cannot write the HUD files to {folder}: {exc.strerror or exc}") from exc


def _prepare_output(out: Path, video: Path) -> Path:
    if out.suffix.lower() not in (".mp4", ".m4v", ".mov"):
        raise ShotnoteError(f"the output is an MP4 file; name it something.mp4 instead of {out.name!r}")
    if out.is_dir():
        raise ShotnoteError(f"{out} is a folder")
    if out.exists() and out.samefile(video):
        raise ShotnoteError("the output would overwrite the source video; choose another name with -o")
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ShotnoteError(f"cannot create {out.parent}: {exc.strerror or exc}") from exc
    return Path(os.path.abspath(out))


def _number(text: str, expected: str, valid: Callable[[float], bool]) -> float:
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not valid(value):
        raise argparse.ArgumentTypeError(f"expected {expected}, got {text}")
    return value


def _threshold(text: str) -> float:
    return _number(text, "a number of seconds, 0 or more", lambda value: 0 <= value < math.inf)


def _hold_seconds(text: str) -> float:
    expected = f"a number of seconds above 0 and up to {FREEZE_SECONDS_MAX:g}"
    return _number(text, expected, lambda value: 0 < value <= FREEZE_SECONDS_MAX)


def _read_speed(text: str) -> float:
    return _number(text, "a number of columns per second, 0 or more", lambda value: 0 <= value < math.inf)


def _slow_factor(text: str) -> float:
    expected = f"a playback speed from {SLOW_FACTOR_MIN:g} up to but not including 1 (0.5 is half speed)"
    return _number(text, expected, lambda value: SLOW_FACTOR_MIN <= value < 1)


def _crf(text: str) -> int:
    return int(_number(text, "a whole number from 0 (lossless) to 51 (worst)", lambda value: value in range(52)))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0],
        epilog=__doc__.split("\n\n", 2)[2],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("video", type=Path, help="the source video")
    parser.add_argument("annotations", type=Path, help="annotations.json for that video")
    parser.add_argument("-o", "--output", type=Path, metavar="OUT.mp4",
                        help="where to write the result (default: annotated.mp4 beside ANNOTATIONS, "
                             "study.mp4 in study mode)")
    parser.add_argument("--mode", choices=("overlay", "study"), default="overlay",
                        help="overlay: original speed; study: shots are held or slowed so that the HUD can be read "
                             "(default: overlay)")
    parser.add_argument("--renderer", choices=RENDERERS, default="auto", help="what draws the HUD (default: auto)")
    parser.add_argument("--font", metavar="NAME_OR_PATH",
                        help="an installed font family or a .ttf/.otf/.ttc file (default: a system Sans for the language)")
    parser.add_argument("--taxonomy", metavar="MD",
                        help="taxonomy file with terms and definitions (default: the bundled one)")
    parser.add_argument("--show-prompt", action="store_true",
                        help="add the prompt keywords as a last line of the HUD")
    parser.add_argument("--study-auto", choices=AUTO_RULES,
                        help="study mode: what to do with a fast shot whose annotations give no study_mode, see below "
                             "(default: motion)")
    parser.add_argument("--fast-threshold", type=_threshold, metavar="SECONDS",
                        help=f"study mode: a shot shorter than this is fast (default: {FAST_CUT_SECONDS})")
    parser.add_argument("--freeze-duration", type=_hold_seconds, metavar="SECONDS",
                        help="study mode: the least a held shot is held when its annotations give no freeze_duration; "
                             f"see --read-speed (default: {DEFAULT_FREEZE_SECONDS})")
    parser.add_argument("--slow-factor", type=_slow_factor, metavar="FACTOR",
                        help="study mode: the highest speed for a slowed shot whose annotations give no slow_factor; one "
                             f"that would still last under {MIN_READ_SECONDS} s plays slower, down to {SLOW_LADDER[-1]} "
                             f"(default: {DEFAULT_SLOW_FACTOR})")
    parser.add_argument("--read-speed", type=_read_speed, metavar="COLUMNS",
                        help="study mode: how much HUD text a viewer reads per second, in display columns: 30 are 15 "
                             "Korean characters or 30 Latin letters. Held and slowed shots stay until their text can "
                             "be read. 0 turns this off: holds last --freeze-duration, and slowed shots are not held "
                             f"(default: {DEFAULT_READ_SPEED:g})")
    parser.add_argument("--ffmpeg", metavar="PATH", help="the ffmpeg to use (default: $SHOTNOTE_FFMPEG, then PATH)")
    parser.add_argument("--keep-hud", type=Path, metavar="DIR", help="save the .ass file or the HUD images here")
    parser.add_argument("--crf", type=_crf, default=DEFAULT_CRF, metavar="N",
                        help=f"libx264 quality, lower is better and larger (default: {DEFAULT_CRF})")
    return parser


def _listed(characters: str) -> str:
    return " ".join(f"{ch} (U+{ord(ch):04X})" for ch in characters)


def _render_annotated(args: argparse.Namespace, scratch: Scratch) -> int:
    annotations = load_json(args.annotations)
    taxonomy = load_taxonomy(args.taxonomy)
    errors, _ = validate_annotations(annotations, taxonomy=taxonomy)
    if errors:
        for message in errors:
            print(f"error: {message}")
        return EXIT_INVALID

    renderer, ffmpeg = choose_renderer(args.renderer, args.ffmpeg)
    source = read_source(args.video, find_ffprobe(ffmpeg))
    out = _prepare_output(args.output or args.annotations.with_name(OUTPUT_NAMES[args.mode]), args.video)
    cards = build_cards(annotations, taxonomy)
    errors, warnings = _check_times(source, cards, annotations)
    for message in warnings:
        print(f"warning: {message}")
    if errors:
        for message in errors:
            print(f"error: {message}")
        return EXIT_INVALID

    text = "".join(shown_text(card, show_prompt=args.show_prompt) for card in cards)
    font = resolve_font(args.font, text, annotations.get("language", "en"))
    print(f"renderer: {renderer} ({ffmpeg})")
    print(f"font: {font.family} ({font.path}; {font.source})")

    given = {name: value for name in STUDY_OPTIONS if (value := getattr(args, name[2:].replace("-", "_"))) is not None}
    if args.mode == "study":
        chosen = {STUDY_OPTIONS[name]: value for name, value in given.items()}
        needed = reading_seconds(annotations, taxonomy, chosen.pop("speed", DEFAULT_READ_SPEED))
        steps = plan_study(annotations["shots"], taxonomy, **chosen, read_seconds=needed)
        timeline = study_timeline(source, cards, steps)
    else:
        if given:
            print(f"warning: only --mode study uses {', '.join(given)}; this is an overlay video")
        timeline = overlay_timeline(source, cards)
    last_length = timeline.last_length * timeline.time_base if timeline.last_length else 1 / source.rate
    seconds = float(timeline.ticks[-1] * timeline.time_base + last_length)
    if timeline.pieces:
        kinds = collections.Counter(frozenset(badge.kind for badge, _, _ in span.badges) for span in timeline.spans)
        held, slowed, both = (kinds[frozenset(some)] for some in (["freeze"], ["slow"], ["freeze", "slow"]))
        print(f"study: {held} shot(s) held, {slowed + both} slowed{f' ({both} of them also held)' if both else ''}; "
              f"{float(source.end * source.time_base):.2f} s becomes {seconds:.2f} s")
    size = f"{source.width}x{source.height}"
    print(f"rendering {args.mode}: {len(timeline.spans)} shots, {size}, {seconds:.1f} s", flush=True)

    style = make_style(source.width, source.height)
    partial = scratch.partial(out)
    sound = None
    if timeline.pieces and source.audio_index is not None:
        sound = study_sound(source, timeline, ffmpeg, scratch.folder())

    def draw(renderer: str, *, final: bool) -> str:
        """Render with one renderer. Returns the characters it could not draw; unless `final`, any ends the attempt."""
        work = scratch.folder()
        if renderer == "ass":
            hud = ass_hud(timeline, style, font, source, ffmpeg, work, show_prompt=args.show_prompt)
        else:
            hud = png_hud(timeline, style, font, source, renderer, work, show_prompt=args.show_prompt)
        if hud.missing and not final:
            return hud.missing
        if args.keep_hud:
            _save_hud(hud.keep, args.keep_hud)
            print(f"HUD files: {args.keep_hud}")
        missing = render(source, timeline, hud, sound, partial, ffmpeg, work, crf=args.crf)
        return "".join(dict.fromkeys(hud.missing + missing))

    others = hud_png.available_backends() if renderer == "ass" else []
    if others and args.renderer == "auto":
        # libass cannot use colour fonts, for one, so an emoji it lacks may well work in an image renderer.
        try:
            missing = draw(renderer, final=False)
            problem = f"libass could not draw {_listed(missing)}" if missing else ""
        except hud_ass.CannotDraw as exc:
            problem = str(exc)
        if problem:
            renderer, others = others[0], []
            print(f"{problem}; drawing the HUD as images instead", flush=True)
            print(f"renderer: {renderer} ({ffmpeg})", flush=True)
            missing = draw(renderer, final=True)
    else:
        try:
            missing = draw(renderer, final=True)
        except hud_ass.CannotDraw as exc:
            other = f" or --renderer {others[0]}" if others else ", or install Pillow (python3 -m pip install pillow)"
            raise ShotnoteError(f"{exc}; use another --font{other}") from exc
    scratch.publish(partial, out)
    if missing:
        remedies = ["pass --font with a font that has them", *(f"try --renderer {name}" for name in others[:1])]
        print(f"wrote, with characters missing: {out}", flush=True)
        print(
            f"error: no font could draw {_listed(missing)}; they are left out of {out}. The font was {font.family}. "
            f"To fix it, {', '.join(remedies)}, or take them out of the annotations.",
            file=sys.stderr,
        )
        return EXIT_INVALID
    print(f"wrote {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        with _scratch() as scratch:
            return _render_annotated(args, scratch)
    except ShotnoteError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except OSError as exc:  # a full or read-only temporary folder, or nobody left to read the output
        print(f"error: {exc.strerror or exc}" + (f": {exc.filename}" if exc.filename else ""), file=sys.stderr)
        return EXIT_USAGE
    except Stopped as exc:
        print("stopped: no video was written", file=sys.stderr)
        return 130 if exc.number == signal.SIGINT else 143


if __name__ == "__main__":
    raise SystemExit(main())
