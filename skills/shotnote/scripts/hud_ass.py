"""The HUD as an ASS subtitle file, for an ffmpeg with libass.

The layout is hud_png's, measured with the same font file libass loads, and every piece of text is
placed at an explicit position. libass only draws: it never wraps, aligns or resizes anything.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Collection, Iterable, NamedTuple, Sequence

from _common import ShotnoteError
from fonts import FontMetrics, is_invisible, load_metrics
from hud import RGB, Badge, FontChoice, HudCard, HudStyle
from hud_png import Polygon, Rect, Run, layout_card

FONTS_DIR = "fonts"

_WORD_JOINER = "\u2060"
_MISSING_GLYPH = re.compile(r"(?:any fallback with glyph|glyph) 0x([0-9A-Fa-f]+)", re.IGNORECASE)

_HEADER = """\
[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: None

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, \
Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, \
MarginL, MarginR, MarginV, Encoding
Style: HUD,Sans,{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,-1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


class CannotDraw(ShotnoteError):
    """libass cannot draw this HUD, but an image renderer may."""


class CardTiming(NamedTuple):
    """When a card shows, in centiseconds: the resolution of ASS timestamps."""

    card: HudCard
    start: int
    end: int
    badges: tuple[tuple[Badge, int, int], ...] = ()  # each with its start and end


def escape_text(text: str) -> str:
    """Make `text` literal: no override blocks, no \\N, \\n or \\h."""
    # libass knows \{ and \} but has no escape for the backslash itself; an invisible word joiner
    # after it keeps the next character from completing an escape.
    return text.replace("\\", "\\" + _WORD_JOINER).replace("{", "\\{").replace("}", "\\}")


def _timestamp(centiseconds: int) -> str:
    seconds, cs = divmod(centiseconds, 100)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{cs:02d}"


def _color(color: RGB) -> str:
    red, green, blue = color
    return f"&H{blue:02X}{green:02X}{red:02X}&"


class _Writer:
    def __init__(self, metrics: FontMetrics, family: str):
        self._metrics = metrics
        # Not in the Style line, where a comma in the name would end it.
        self._font = f"\\fn{family}\\b{metrics.weight}"
        self._line_height = metrics.win_ascent + metrics.win_descent
        self.lines: list[str] = []

    def _event(self, layer: int, start: int, end: int, text: str) -> None:
        if end > start:
            self.lines.append(f"Dialogue: {layer},{_timestamp(start)},{_timestamp(end)},HUD,,0,0,0,,{text}")

    def polygon(self, layer: int, start: int, end: int, shape: Polygon) -> None:
        # libass places a drawing by its bounding box, so its own coordinates start at 0.
        left, top = (min(axis) for axis in zip(*shape.points))
        first, *others = (f"{x - left} {y - top}" for x, y in shape.points)
        alpha = round((1 - shape.opacity) * 255)
        self._event(
            layer, start, end,
            f"{{\\an7\\pos({left},{top})\\1c{_color(shape.color)}\\1a&H{alpha:02X}&\\p1}}"
            f"m {first} l {' '.join(others)}{{\\p0}}",
        )

    def rect(self, layer: int, start: int, end: int, rect: Rect) -> None:
        right, bottom = rect.x + rect.w, rect.y + rect.h
        corners = ((rect.x, rect.y), (right, rect.y), (right, bottom), (rect.x, bottom))
        self.polygon(layer, start, end, Polygon(corners, rect.color, rect.opacity))

    def text(self, layer: int, start: int, end: int, run: Run) -> None:
        y = run.baseline - self._metrics.win_ascent * run.size
        self._event(
            layer, start, end,
            f"{{\\an7\\pos({run.x},{y:.2f}){self._font}\\fs{self._line_height * run.size:.3f}"
            f"\\1c{_color(run.color)}}}{escape_text(run.text)}",
        )


def _document(style: HudStyle, lines: Iterable[str]) -> str:
    header = _HEADER.format(width=style.width, height=style.height, size=style.size_body)
    return header + "\n".join(lines) + "\n"


def build_ass(
    timings: Sequence[CardTiming],
    style: HudStyle,
    font: FontChoice,
    *,
    show_prompt: bool = False,
    undrawable: Collection[str] = frozenset(),
) -> str:
    """The subtitle document showing each card for its time. `undrawable` characters are left out."""
    metrics = load_metrics(font.path, font.index)
    writer = _Writer(metrics, font.family)
    for card, start, end, badges in timings:
        layouts = {
            badge: layout_card(
                card, style, metrics.measure, metrics.ascent, metrics.descent,
                badge=badge, show_prompt=show_prompt, undrawable=undrawable,
            )
            for badge in [badge for badge, _, _ in badges] or [None]
        }
        layout = next(iter(layouts.values()))  # apart from the badge they are all the same
        for rect in layout.rects:
            writer.rect(0, start, end, rect)
        for item in layout.runs:
            writer.text(1, start, end, item)
        for badge, *times in badges:
            for rect in layouts[badge].badge_rects:
                writer.rect(1, *times, rect)
            for shape in layouts[badge].badge_polygons:
                writer.polygon(1, *times, shape)
            for item in layouts[badge].badge_runs:
                writer.text(1, *times, item)
    return _document(style, writer.lines)


def install_font(font: FontChoice, work: Path) -> None:
    """Put the font file, alone, in work/fonts: libass loads every file of its `fontsdir`."""
    if re.search(r"[\\{}\x00-\x1f]|^@", font.family):
        raise CannotDraw(f"libass cannot use a font named {font.family!r}")
    if load_metrics(font.path, font.index).needs_instance:
        raise CannotDraw(f"libass cannot set the weight of a variable font, and {font.family} would come out hairline thin")
    folder = work / FONTS_DIR
    folder.mkdir()
    target = folder / f"hud{font.path.suffix.lower()}"
    try:
        os.symlink(font.path.resolve(), target)
    except OSError:  # Windows allows symbolic links to administrators only
        shutil.copyfile(font.path, target)


def ass_filter(name: str) -> str:
    """The filter that burns work/<name>. Relative names keep the user's paths out of the filter graph."""
    return f"ass=filename={name}:fontsdir={FONTS_DIR}"


def missing_in_log(line: str) -> str:
    """The character a libass log line says no font has, or an empty string."""
    if "failed to find any fallback" in line or "not found in font" in line:
        match = _MISSING_GLYPH.search(line)
        if match:
            char = chr(int(match.group(1), 16))
            return "" if is_invisible(char) else char
    return ""


def _draw(ffmpeg: str, name: str, seconds: float, size: str, work: Path) -> subprocess.CompletedProcess[bytes]:
    """Draw work/<name> as it is at `seconds` on black. stdout is the picture, one byte per pixel."""
    try:
        return subprocess.run(
            [ffmpeg, "-hide_banner", "-nostdin", "-nostats", "-loglevel", "info",
             "-f", "lavfi", "-i", f"color=c=black:s={size}:r=10:d=0.1",
             "-vf", f"setpts=PTS+{seconds:.3f}/TB,{ass_filter(name)},format=gray", "-frames:v", "1", "-f", "rawvideo", "-"],
            cwd=work, stdin=subprocess.DEVNULL, capture_output=True,
        )
    except OSError as exc:
        raise ShotnoteError(f"could not run {ffmpeg}: {exc}") from exc


def check_drawn(ffmpeg: str, name: str, seconds: float, style: HudStyle, font: FontChoice, work: Path) -> None:
    """Raise CannotDraw unless text appears at `seconds`. libass reports success for a HUD it draws nothing of."""
    picture = _draw(ffmpeg, name, seconds, f"{style.width}x{style.height}", work).stdout
    if max(picture, default=0) < min(max(style.text_color), max(style.accent_color)) / 2:
        raise CannotDraw(f"libass draws no text with the font {font.family}")


def find_undrawable(ffmpeg: str, text: str, style: HudStyle, font: FontChoice, work: Path) -> str:
    """Characters of `text` that libass finds in no font: neither the chosen one nor its fallbacks."""
    metrics = load_metrics(font.path, font.index)
    doubtful = [ch for ch in dict.fromkeys(text) if not metrics.covers(ch) and not is_invisible(ch)]
    if not doubtful:
        return ""
    writer = _Writer(metrics, font.family)
    for char in doubtful:
        writer.text(0, 0, 100, Run(char, 0, style.size_body, style.size_body, style.text_color))
    (work / "probe.ass").write_text(_document(style, writer.lines), encoding="utf-8")
    log = _draw(ffmpeg, "probe.ass", 0, "64x64", work).stderr.decode("utf-8", errors="replace")
    found = {missing_in_log(line) for line in log.splitlines()}
    return "".join(ch for ch in doubtful if ch in found)
