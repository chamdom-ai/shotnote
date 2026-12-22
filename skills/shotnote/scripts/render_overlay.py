#!/usr/bin/env python3
"""Burn the shotnote HUD into a video: annotated.mp4, or study.mp4 in study mode.

    render_overlay.py VIDEO ANNOTATIONS [-o OUT.mp4] [--mode {overlay,study}]

Modes:
  overlay  the video at its original speed with the HUD on top (default)
  study    the same, but every fast shot is held on its middle frame, the one saved as its
           keyframe, long enough to read the HUD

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
import bisect
import collections
import contextlib
import dataclasses
import functools
import itertools
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import IO, Iterator, Sequence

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
from hud import HOLD_LABEL, PROMPT_LABEL, TAG_SEPARATOR, FontChoice, HudCard, HudStyle, build_cards, make_style
from validate_annotations import shot_field, validate_annotations

RENDERERS = ("auto", "ass", "coretext", "pillow")
DEFAULT_CRF = 20
AUDIO_CHUNK = 64  # samples; study mode cuts the sound at multiples of this (about 1.3 ms)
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
    # Study mode: the frames, `last` style, that repeat the one after them, with the FREEZE badge.
    hold: tuple[int, int] | None = None


@dataclass(frozen=True)
class Timeline:
    time_base: Fraction
    ticks: Sequence[int]  # timestamp of every output frame, in time_base units
    spans: Sequence[Span]
    # Study mode: (slot of the held frame on the source's grid, frames added by it and every hold before it)
    holds: Sequence[tuple[int, int]] = ()
    lead: int = 0  # study mode: frames before the first source frame, when the video starts late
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


def _middle_frame(source: Source, card: HudCard, first: int, last: int) -> int:
    """The frame extract_shots.py saves as the shot's keyframe: the explanation describes that one."""
    middle = bisect.bisect_left(source.pts, ((card.start + card.end) / 2 - KEYFRAME_MARGIN) / source.time_base)
    return min(max(middle, first), last - 1)


def overlay_timeline(source: Source, cards: Sequence[HudCard]) -> Timeline:
    spans = [Span(card, first, last) for card, first, last in _shot_frames(source, cards) if first < last]
    last_length = source.end - source.pts[-1]
    if source.constant_rate and last_length == 1 / (source.rate * source.time_base):
        last_length = None
    return Timeline(source.time_base, source.pts, spans, last_length=last_length)


def study_timeline(source: Source, cards: Sequence[HudCard], threshold: float, duration: float) -> Timeline:
    rate = source.rate
    per_tick = source.time_base * rate
    slots = range(len(source.pts)) if source.constant_rate else _slots(source.pts, source.time_base, rate)
    finish = max(slots[-1] + 1, math.floor((source.end - source.pts[0]) * per_tick + Fraction(1, 2)))
    lead = max(0, math.floor(source.pts[0] * per_tick))
    spans, holds, added = [], [], 0
    for card, first, last in _shot_frames(source, cards):
        if first >= last:
            continue
        start, hold = lead + slots[first] + added, None
        if card.duration < threshold - 1e-6:
            middle = slots[_middle_frame(source, card, first, last)]
            # Rounding the running total, not each hold, keeps the whole video exact to the frame.
            total = math.floor((len(holds) + 1) * Fraction(str(duration)) * rate + Fraction(1, 2))
            hold = (lead + middle + added, lead + middle + total)
            added = total
            holds.append((middle, added))
        spans.append(Span(card, start, lead + (slots[last] if last < len(slots) else finish) + added, hold))
    return Timeline(1 / rate, range(lead + finish + added), spans, holds, lead)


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
    return [*chain, "format=yuv420p"]


def _hold_chain(source: Source, timeline: Timeline) -> list[str]:
    """Freeze frames without buffering: move later frames back in time and let `fps` repeat the last one."""
    steps = [(str(frame + 1), str(timeline.lead + added)) for frame, added in timeline.holds]
    total = len(timeline.ticks)
    return [
        f"setpts=PTS-{source.pts[0]}",
        f"settb={1 / source.rate}",
        # The same rule as _slots.
        "setpts='if(eq(N,0),PTS,clip(PREV_OUTPTS+1,PTS,PTS+1))'",
        f"setpts='PTS+{_lookup('PTS', steps, str(timeline.lead))}'",
        f"fps={source.rate}:start_time=0",
        # A hold at the very end has no later frame to stretch towards.
        f"tpad=stop={total}:stop_mode=clone",
        f"trim=end_frame={total}",
    ]


def _hold_sound(source: Source, timeline: Timeline) -> str:
    """Move the sound from each held frame on back by the length of the hold and fill the gaps with silence."""
    rate, first = source.rate, source.pts[0] * source.time_base
    shift = timeline.lead / rate - first
    steps = [
        (f"{float(first + frame / rate) - 1e-5:.6f}", f"{float(shift + added / rate):.9f}")
        for frame, added in timeline.holds
    ]
    chain = (
        f"asetnsamples=n={AUDIO_CHUNK}:p=0,"
        f"asetpts='PTS+({_lookup('T', steps, f'{float(shift):.9f}')})/TB',"
        "aresample=async=1:min_hard_comp=0.01:first_pts=0"
    )
    if source.audio_end is not None:
        # Drop the padding some decoders leave after the last sample.
        moved = [added for frame, added in timeline.holds if first + frame / rate < source.audio_end]
        chain += f",atrim=end={float(source.audio_end + shift + (moved[-1] if moved else 0) / rate):.6f}"
    return chain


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


def ass_hud(timeline: Timeline, style: HudStyle, font: FontChoice, source: Source, ffmpeg: str, work: Path) -> Hud:
    if source.transfer in (_PQ, _HLG):
        style = _hdr_style(style, source.transfer)
    frames = {f for span in timeline.spans for f in (span.first, span.last, *(span.hold or ()))}
    for stretch in (1, 10, 100, 1000):
        times = _centiseconds(timeline, frames, stretch)
        if times is not None:
            break
    else:
        raise hud_ass.CannotDraw("the frames are too close together for ASS timestamps")

    hud_ass.install_font(font, work)
    text = "".join(_card_text(span.card) for span in timeline.spans)
    missing = hud_ass.find_undrawable(ffmpeg, text, style, font, work)
    timings = [
        hud_ass.CardTiming(
            span.card, times[span.first], times[span.last], span.hold and (times[span.hold[0]], times[span.hold[1]])
        )
        for span in timeline.spans
    ]
    path = work / "hud.ass"
    path.write_text(hud_ass.build_ass(timings, style, font, frozenset(missing)), encoding="utf-8")
    if timings:
        hud_ass.check_drawn(ffmpeg, path.name, (timings[0].start + timings[0].end) / 200, style, font, work)
    burn = hud_ass.ass_filter(path.name)
    if stretch != 1:
        # Frames closer than 10 ms do not fit ASS timestamps: draw in slow motion.
        burn = f"setpts=PTS*{stretch},{burn},setpts=PTS/{stretch}"
    if source.color_space != source.known_space:
        burn = f"setparams=colorspace={source.known_space},{burn},setparams=colorspace={source.color_space}"
    return Hud([], f"[base]{burn}[v]", missing, [path])


def png_hud(timeline: Timeline, style: HudStyle, font: FontChoice, source: Source, backend: str, work: Path) -> Hud:
    """One input that shows each HUD image in turn, retimed to the frames where the HUD changes."""
    folder = work / "png"
    held = [span.card.number for span in timeline.spans if span.hold]
    images = hud_png.render_cards([s.card for s in timeline.spans], style, font, folder, backend=backend, hold_for=held)

    changes: list[tuple[int, Path]] = [(0, images["blank"])]
    for span in timeline.spans:
        card = images["cards"][span.card.number]
        changes.append((span.first, card))
        if span.hold:
            changes += [(span.hold[0], images["holds"][span.card.number]), (span.hold[1], card)]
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
    return Hud(inputs, graph, images["missing"], sorted(folder.iterdir()))


def _card_text(card: HudCard) -> str:
    return "".join((card.shot_label, card.time_label, *card.tags, card.explanation, card.prompt_keywords))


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
    """Make signals wait until the block is done, where the system can."""
    if not hasattr(signal, "pthread_sigmask"):
        yield
        return
    before = signal.pthread_sigmask(signal.SIG_BLOCK, _STOP_SIGNALS)
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, before)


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
        with _signals_held():
            scratch.clear()
            for number in handlers:
                signal.signal(number, signal.SIG_IGN)  # forgets a second signal that came meanwhile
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


def _timestamp_options(ffmpeg: str, time_base: Fraction) -> list[str]:
    """Hand every frame to the encoder at its own time. By default ffmpeg rounds times to the frame rate."""
    mode = "-fps_mode" if "\n-fps_mode" in _options(ffmpeg) else "-vsync"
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

    try:
        process = subprocess.Popen(
            command, cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace",
        )
    except OSError as exc:
        raise ShotnoteError(f"could not run {command[0]}: {exc}") from exc
    with process:
        reader = threading.Thread(target=read_log, args=(process.stderr,), daemon=True)
        reader.start()
        try:
            reported = 0
            for line in process.stdout:
                key, _, value = line.strip().partition("=")
                if key == "frame" and value.isdigit():
                    quarter = int(value) * 4 // frames
                    if reported < quarter < 4:
                        reported = quarter
                        print(f"  {quarter * 25}% ({value} of {frames} frames)", flush=True)
            process.wait()
        except BaseException:
            process.kill()  # leaving the `with` block waits for it
            reader.join(5)
            raise
        reader.join()
    if process.returncode != 0:
        raise ShotnoteError(_failure(process.returncode, [*first, *recent]))
    return "".join(missing)


def render(
    source: Source, timeline: Timeline, hud: Hud, out: Path, ffmpeg: str, work: Path, *, study: bool, crf: int
) -> str:
    """Encode `out`. Returns the characters libass could not draw."""
    picture = _picture_chain(source) + (_hold_chain(source, timeline) if study else [])
    graph = [f"[0:{source.video_index}]{','.join(picture)}[base]", hud.graph]
    audio: list[str] = []
    if source.audio_index is not None:
        if study:
            graph.append(f"[0:{source.audio_index}]{_hold_sound(source, timeline)}[a]")
            audio = ["-map", "[a]", *_audio_encoder(ffmpeg, source.audio_bitrate)]
        elif source.audio_copy:
            audio = ["-map", f"0:{source.audio_index}", "-c:a", "copy"]
        else:
            audio = ["-map", f"0:{source.audio_index}", *_audio_encoder(ffmpeg, source.audio_bitrate)]
    (work / "graph.txt").write_text(";\n".join(graph), encoding="utf-8")
    return _run_ffmpeg([
        ffmpeg, "-hide_banner", "-nostdin", "-y", "-nostats", "-loglevel", "level+info", "-progress", "pipe:1",
        # Which stream ffmpeg counts from depends on the container and on its version, so tell it.
        "-copyts", "-itsoffset", f"{float(-source.start):.6f}", "-i", str(source.path), *hud.inputs,
        _graph_option(ffmpeg), "graph.txt",
        "-map", "[v]", *_video_encoder(ffmpeg, source, crf), "-pix_fmt", "yuv420p",
        *_timestamp_options(ffmpeg, timeline.time_base), *_last_frame_options(ffmpeg, timeline), *audio,
        # Chapter marks would point at the wrong places once frames are held.
        *(["-map_chapters", "-1"] if study else []),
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


def _seconds(text: str) -> float:
    value = float(text)
    if not (math.isfinite(value) and value >= 0):
        raise argparse.ArgumentTypeError(f"expected a number of seconds, 0 or more, got {text}")
    return value


def _crf(text: str) -> int:
    value = int(text)
    if not 0 <= value <= 51:
        raise argparse.ArgumentTypeError(f"expected 0 (lossless) to 51 (worst), got {text}")
    return value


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
                        help="overlay: original speed; study: fast shots are held on their middle frame so the HUD "
                             "can be read (default: overlay)")
    parser.add_argument("--renderer", choices=RENDERERS, default="auto", help="what draws the HUD (default: auto)")
    parser.add_argument("--font", metavar="NAME_OR_PATH",
                        help="an installed font family or a .ttf/.otf/.ttc file (default: a system Sans for the language)")
    parser.add_argument("--freeze-threshold", type=_seconds, default=FAST_CUT_SECONDS, metavar="SECONDS",
                        help=f"study mode: hold shots shorter than this (default: {FAST_CUT_SECONDS})")
    parser.add_argument("--freeze-duration", type=_seconds, default=1.5, metavar="SECONDS",
                        help="study mode: how long to hold them (default: 1.5)")
    parser.add_argument("--ffmpeg", metavar="PATH", help="the ffmpeg to use (default: $SHOTNOTE_FFMPEG, then PATH)")
    parser.add_argument("--keep-hud", type=Path, metavar="DIR", help="save the .ass file or the HUD images here")
    parser.add_argument("--crf", type=_crf, default=DEFAULT_CRF, metavar="N",
                        help=f"libx264 quality, lower is better and larger (default: {DEFAULT_CRF})")
    return parser


def _listed(characters: str) -> str:
    return " ".join(f"{ch} (U+{ord(ch):04X})" for ch in characters)


def _render_annotated(args: argparse.Namespace, scratch: Scratch) -> int:
    annotations = load_json(args.annotations)
    errors, _ = validate_annotations(annotations, taxonomy=load_taxonomy())
    if errors:
        for message in errors:
            print(f"error: {message}")
        return EXIT_INVALID

    renderer, ffmpeg = choose_renderer(args.renderer, args.ffmpeg)
    source = read_source(args.video, find_ffprobe(ffmpeg))
    out = _prepare_output(args.output or args.annotations.with_name(OUTPUT_NAMES[args.mode]), args.video)
    cards = build_cards(annotations)
    errors, warnings = _check_times(source, cards, annotations)
    for message in warnings:
        print(f"warning: {message}")
    if errors:
        for message in errors:
            print(f"error: {message}")
        return EXIT_INVALID

    text = "".join(map(_card_text, cards)) + PROMPT_LABEL + HOLD_LABEL + TAG_SEPARATOR
    font = resolve_font(args.font, text, annotations.get("language", "en"))
    print(f"renderer: {renderer} ({ffmpeg})")
    print(f"font: {font.family} ({font.path}; {font.source})")

    study = args.mode == "study"
    timeline = (study_timeline(source, cards, args.freeze_threshold, args.freeze_duration) if study
                else overlay_timeline(source, cards))
    last_length = timeline.last_length * timeline.time_base if timeline.last_length else 1 / source.rate
    seconds = float(timeline.ticks[-1] * timeline.time_base + last_length)
    held = f", {len(timeline.holds)} of them held" if study else ""
    size = f"{source.width}x{source.height}"
    print(f"rendering {args.mode}: {len(timeline.spans)} shots{held}, {size}, {seconds:.1f} s", flush=True)

    style = make_style(source.width, source.height)
    partial = scratch.partial(out)

    def draw(renderer: str, *, final: bool) -> str:
        """Render with one renderer. Returns the characters it could not draw; unless `final`, any ends the attempt."""
        work = scratch.folder()
        if renderer == "ass":
            hud = ass_hud(timeline, style, font, source, ffmpeg, work)
        else:
            hud = png_hud(timeline, style, font, source, renderer, work)
        if hud.missing and not final:
            return hud.missing
        if args.keep_hud:
            _save_hud(hud.keep, args.keep_hud)
            print(f"HUD files: {args.keep_hud}")
        missing = render(source, timeline, hud, partial, ffmpeg, work, study=study, crf=args.crf)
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
