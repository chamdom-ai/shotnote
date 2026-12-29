"""Lay the HUD out and draw it as transparent PNGs, for an ffmpeg that has no libass.

`layout_card` turns a card into rectangles and text runs with exact positions. It needs only a
function that measures text, so both HUD renderers share it. `render_cards` draws those layouts
with whatever this machine has: CoreText on macOS (system frameworks, nothing to install) or
Pillow anywhere else.
"""

from __future__ import annotations

import ctypes
import functools
import math
import os
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Collection, Mapping, NamedTuple, Sequence

from _common import ShotnoteError
from hud import (
    FREEZE_BADGE,
    PROMPT_LABEL,
    RGB,
    TERM_SEPARATOR,
    Badge,
    FontChoice,
    HudCard,
    HudStyle,
    HudTerm,
    shown_text,
    slow_badge,
)

Measure = Callable[[str, int], float]
Settle = Callable[[str, "list[str]", int, float, Measure], "list[str]"]  # adjusts the breaks of wrapped text

ELLIPSIS = "…"

# Sizes in the bars, in units of the label size.
_COLUMN_GAP = 0.8  # between shot label, timecode and badge
_LABEL_GAP = 0.55  # after the TERMS and PROMPT labels, and between a badge's icon and its text
_ICON_HEIGHT = 0.72
_PAUSE_BAR = 0.2
_PLAY_WIDTH = 0.62

# The top bar keeps room for the wider of these, so its text stays put when a badge appears.
_WIDEST_BADGES = (FREEZE_BADGE, slow_badge(0.88))

# --- Layout -----------------------------------------------------------------------------------


class Rect(NamedTuple):
    x: int
    y: int  # from the top of the frame
    w: int
    h: int
    color: RGB
    opacity: float


class Polygon(NamedTuple):
    points: tuple[tuple[int, int], ...]  # pixel edges, from the top left of the frame
    color: RGB
    opacity: float


class Run(NamedTuple):
    text: str  # never starts or ends with a space
    x: int
    baseline: int  # from the top of the frame
    size: int  # em size in pixels
    color: RGB


@dataclass(frozen=True)
class Layout:
    rects: tuple[Rect, ...]
    runs: tuple[Run, ...]
    # Painted over the rest while a study video holds or slows the shot. Empty without a badge.
    badge_rects: tuple[Rect, ...] = ()
    badge_polygons: tuple[Polygon, ...] = ()
    badge_runs: tuple[Run, ...] = ()


# Characters that may not begin or end a line when CJK text breaks between characters.
_NO_LINE_START = frozenset(
    ")]}〉》」』】〕〗〙〟’”»）］｝｠"
    ",.:;!?%‰/、。，．：；！？‥…・·ー〜～~–—‐-゠々〻ヽヾゝゞ°′″℃"
    "ぁぃぅぇぉっゃゅょゎゕゖァィゥェォッャュョヮヵヶㇰㇱㇲㇳㇴㇵㇶㇷㇸㇹㇺㇻㇼㇽㇾㇿ"
    "'\""
)
_NO_LINE_END = frozenset("([{〈《「『【〔〖〘〝‘“«（［｛｟$₩¥£€#@'\"")
_BREAKING_SPACES = frozenset(" \u3000\u200b")


def _extends(cluster: str, ch: str) -> bool:
    code, last = ord(ch), ord(cluster[-1])
    return (
        unicodedata.category(ch)[0] == "M"  # combining marks and variation selectors
        or ch in "\u200c\u200d\uff9e\uff9f"
        or last == 0x200D
        or 0x1F3FB <= code <= 0x1F3FF  # emoji skin tones
        or 0xE0020 <= code <= 0xE007F  # emoji tag sequences
        or (0x1F1E6 <= code <= 0x1F1FF and len(cluster) == 1 and 0x1F1E6 <= last <= 0x1F1FF)  # flags
        or (0x1160 <= code <= 0x11FF and 0x1100 <= last <= 0x11FF)  # conjoining Hangul jamo
    )


def _clusters(text: str) -> list[str]:
    """Split text into pieces a line break must not tear apart."""
    out: list[str] = []
    for ch in text:
        if out and _extends(out[-1], ch):
            out[-1] += ch
        else:
            out.append(ch)
    return out


_NEVER, _INSIDE_WORD, _FREELY = range(3)


def _break(before: str, after: str) -> int:
    """Whether a line may end between two clusters. Inside a Korean word it may, but a space is better."""
    if before in _BREAKING_SPACES:
        return _NEVER if after[0] in "!?:;»" else _FREELY  # French sets a space before these
    if after.isspace() or before[0] in _NO_LINE_END or after[0] in _NO_LINE_START:
        return _NEVER
    wide = [c[0] for c in (before, after) if unicodedata.east_asian_width(c[0]) in ("W", "F", "H")]
    if not wide:
        return _NEVER
    return _INSIDE_WORD if all("\uac00" <= ch <= "\ud7a3" for ch in wide) else _FREELY


def _without(text: str, undrawable: Collection[str]) -> str:
    # A mark or joiner whose base character is dropped goes with it.
    kept = (c for c in _clusters(text) if c[0] not in undrawable)
    return "".join(ch for cluster in kept for ch in cluster if ch not in undrawable)


def _clean(text: str, undrawable: Collection[str] = ()) -> str:
    text = re.sub(r"[ \t-\r\x1c-\x1f\x85\u2028\u2029]+", " ", text)
    text = "".join(ch for ch in text if unicodedata.category(ch) not in ("Cc", "Cs"))
    text = _without(unicodedata.normalize("NFC", text), undrawable)
    return re.sub(" {2,}", " ", text).strip()


def _largest(low: int, high: int, fits: Callable[[int], bool]) -> int:
    """The largest count in low..high that fits. `low` is taken for granted."""
    if fits(high):
        return high
    while high - low > 1:
        middle = (low + high) // 2
        if fits(middle):
            low = middle
        else:
            high = middle
    return low


def _wrap(text: str, size: int, width: float, max_lines: int, measure: Measure) -> tuple[list[str], str]:
    """Fill at most max_lines lines, breaking at spaces and between CJK characters.

    Also returns the text from the start of the last line onwards when some of it did not fit, else "".
    """
    clusters = _clusters(text)

    def fits(start: int, end: int) -> bool:
        return measure("".join(clusters[start:end]).rstrip(), size) <= width

    lines: list[str] = []
    start = previous = 0
    while start < len(clusters):
        if len(lines) == max_lines:
            return lines, "".join(clusters[previous:])
        end = _largest(start + 1, len(clusters), lambda e: fits(start, e))
        if end < len(clusters):
            stop = end
            while stop > start and not _break(clusters[stop - 1], clusters[stop]):
                stop -= 1
            following = end + 1
            while following < len(clusters) and not _break(clusters[following - 1], clusters[following]):
                following += 1
            # A word longer than a whole line gets broken anyway, so let it start on this one.
            if stop > start and fits(stop, following):
                end = stop
        lines.append("".join(clusters[start:end]).rstrip())
        previous, start = start, end
    return lines, ""


def _balance(
    text: str, lines: list[str], size: int, width: float, measure: Measure, names: Collection[str] = ()
) -> list[str]:
    """Move the breaks of a wrapped paragraph so that its lines come out similar in length.

    The number of lines stays the same. Korean words are split only where that number requires it.
    What stands in parentheses and the given names are kept whole unless the lines would get too uneven.
    """
    if len(lines) < 2:
        return lines
    inside_names: set[int] = set()  # offsets in the text
    for name in names:
        for found in re.finditer(re.escape(name), text, re.IGNORECASE):
            inside_names.update(range(found.start() + 1, found.end()))
    split_word = (len(lines) + 1) * width**2  # outweighs any difference in line lengths
    # Weighed so that keeping terms whole never leaves a line shorter than about 55% of the longest.
    split_term = (0.4 * measure(text, size) / len(lines)) ** 2

    pieces: list[str] = []
    costs = [0.0]  # of ending a line after that many pieces
    starts, ends = [0.0], []  # where each piece begins, and where its ink ends

    def add(piece: str, cost: float) -> None:
        ink = piece.rstrip()
        pieces.append(piece)
        costs.append(cost)
        ends.append(starts[-1] + measure(ink, size))
        starts.append(ends[-1] if ink == piece else starts[-1] + measure(piece, size))

    clusters = _clusters(text)
    start = depth = offset = 0
    for end in range(1, len(clusters) + 1):
        offset += len(clusters[end - 1])
        kind = _break(clusters[end - 1], clusters[end]) if end < len(clusters) else _FREELY
        if kind == _NEVER:
            continue
        word, start = clusters[start:end], end
        if len(word) > 1 and measure("".join(word).rstrip(), size) > width:
            for cluster in word[:-1]:
                add(cluster, split_word)
            word = word[-1:]
        depth += sum((c in "(（") - (c in ")）") for c in word)
        inside_term = depth > 0 or offset in inside_names
        add("".join(word), split_word if kind == _INSIDE_WORD else split_term if inside_term else 0.0)

    # The cheapest way to put the first n pieces on the lines so far: {n: (cost, where the lines end)}
    layouts: dict[int, tuple[float, tuple[int, ...]]] = {0: (0.0, ())}
    for lines_left in range(len(lines) - 1, -1, -1):
        longer: dict[int, tuple[float, tuple[int, ...]]] = {}
        for first, (cost, breaks) in layouts.items():
            for last in range(first + 1, len(pieces) + 1):
                length = ends[last - 1] - starts[first]
                if length > width:
                    break
                if starts[-1] - starts[last] > lines_left * width:
                    continue
                # For a given total, the sum of squares is smallest when all lines are equal.
                total = cost + length**2 + (costs[last] if lines_left else 0.0)
                if last not in longer or total < longer[last][0]:
                    longer[last] = (total, (*breaks, last))
        layouts = longer
    if len(pieces) not in layouts:
        return lines
    breaks = layouts[len(pieces)][1]
    balanced = ["".join(pieces[a:b]).rstrip() for a, b in zip((0, *breaks), breaks)]
    # Pieces measured one by one can miss kerning between them.
    return balanced if all(measure(line, size) <= width for line in balanced) else lines


def _keep_company(text: str, lines: list[str], size: int, width: float, measure: Measure) -> list[str]:
    """Move the last break of a keyword list back to a comma if it leaves a short keyword, or the end of one, alone."""

    def lonely(line: str) -> bool:
        return "," not in line.rstrip(",") and measure(line, size) <= width / 3

    if len(lines) < 2 or not lonely(lines[-1]):
        return lines
    both = f"{lines[-2]} {lines[-1]}"
    if not text.endswith(both):  # a word longer than the line was broken
        return lines
    comma = len(lines[-2])
    while (comma := both.rfind(", ", 0, comma)) >= 0:
        above, last = both[: comma + 1], both[comma + 2 :]
        if lonely(above) or measure(last, size) > width:
            break
        lines = [*lines[:-2], above, last]
        if not lonely(last):
            break
    return lines


def _shorten(text: str, size: int, width: float, measure: Measure, ellipsis: str) -> str:
    clusters = _clusters(text)

    def cut(count: int) -> str:
        return "".join(clusters[:count]).rstrip(" ,;") + ellipsis

    return cut(_largest(0, len(clusters), lambda count: measure(cut(count), size) <= width))


class _Segment(NamedTuple):
    text: str
    color: RGB


class _Type:
    """Measures and fits text for one style and font."""

    def __init__(self, style: HudStyle, measure: Measure, ascent: float, descent: float, ellipsis: str):
        self.measure = measure
        self._scale, self._ascent, self._descent, self._ellipsis = style.min_text_scale, ascent, descent, ellipsis

    def sizes(self, size: int) -> range:
        """The sizes text may shrink through, largest first."""
        return range(size, math.ceil(size * self._scale) - 1, -1)

    def advance(self, text: str, size: int) -> int:
        return math.ceil(self.measure(text, size))

    def above(self, size: int) -> int:
        return math.ceil(self._ascent * size - 0.05)  # font metrics carry rounding noise

    def below(self, size: int) -> int:
        return math.ceil(self._descent * size - 0.05)

    def height(self, size: int) -> int:
        return self.above(size) + self.below(size)

    def shorten(self, text: str, size: int, room: float) -> str:
        return _shorten(text, size, room, self.measure, self._ellipsis)

    def paragraph(self, text: str, size: int, room: int, max_lines: int, settle: Settle) -> tuple[list[str], int]:
        """Lines and size of a text that shrinks, and is cut in the end, to stay within max_lines."""
        for smaller in self.sizes(size):
            lines, tail = _wrap(text, smaller, room, max_lines, self.measure)
            if not tail:
                return settle(text, lines, smaller, room, self.measure), smaller
        return [*lines[:-1], self.shorten(tail, smaller, room)], smaller

    def place(self, segments: Sequence[_Segment], x: int, baseline: int, size: int) -> list[Run]:
        """Set differently coloured pieces of one line side by side."""
        runs = []
        for text, color in segments:
            if ink := text.strip():
                indent = text[: text.index(ink)]
                runs.append(Run(ink, x + int(self.measure(indent, size)), baseline, size, color))
            x += self.advance(text, size)
        return runs


def _fit_terms(
    terms: Sequence[HudTerm], separator: str, room: int, max_lines: int, style: HudStyle, type_: _Type
) -> tuple[list[list[_Segment]], int]:
    """Lines and size of as many of the terms as fit. The first one is always there.

    Lines end between terms. Shrinking comes before breaking a term over two lines, and that comes
    before leaving out the last one.
    """

    def width(line: Sequence[_Segment], size: int) -> int:
        return sum(type_.advance(segment.text, size) for segment in line)

    def broken(term: HudTerm, size: int) -> tuple[list[list[_Segment]], bool]:
        """One term over several lines, and whether all of it is there."""
        text = term.text
        lines, tail = _wrap(text, size, room, max_lines, type_.measure)
        if not tail:
            lines = _balance(text, lines, size, room, type_.measure)
        out, start = [], 0
        for number, line in enumerate(lines, 1):
            start = text.index(line, start)
            shown = type_.shorten(tail, size, room) if tail and number == len(lines) else line
            named = max(0, len(term.head) - start)
            parts = (_Segment(shown[:named], style.term_color), _Segment(shown[named:], style.muted_color))
            out.append([part for part in parts if part.text])
            start += len(line)
        return out, not tail

    def flow(shown: Sequence[HudTerm], size: int, may_break: bool) -> list[list[_Segment]] | None:
        lines: list[list[_Segment]] = []
        for term in shown:
            whole = [_Segment(term.head, style.term_color)]
            if term.detail:
                whole.append(_Segment(term.detail, style.muted_color))
            joined = [*lines[-1], _Segment(separator, style.muted_color), *whole] if lines else whole
            if width(joined, size) <= room:
                lines[-1:] = [joined]
            elif width(whole, size) <= room:
                lines.append(whole)
            else:
                pieces, complete = broken(term, size) if may_break else ([], False)
                if not complete:
                    return None
                lines += pieces
            if len(lines) > max_lines:
                return None
        return lines

    sizes = type_.sizes(style.size_term)
    for count in range(len(terms), 0, -1):
        for may_break in (False, True):
            for size in sizes:
                lines = flow(terms[:count], size, may_break)
                if lines is not None:
                    return lines, size
    return broken(terms[0], sizes[-1])[0], sizes[-1]


def _badge_width(badge: Badge, size: int, type_: _Type) -> int:
    icon = 3 * round(size * _PAUSE_BAR) if badge.kind == "freeze" else round(size * _PLAY_WIDTH)
    return icon + round(size * _LABEL_GAP) + type_.advance(badge.label, size)


def _draw_badge(
    badge: Badge, right: int, baseline: int, size: int, color: RGB, type_: _Type
) -> tuple[tuple[Rect, ...], tuple[Polygon, ...], tuple[Run, ...]]:
    x = right - _badge_width(badge, size, type_)
    half = round(size * _ICON_HEIGHT / 2)
    top = baseline - 2 * half
    rects: tuple[Rect, ...] = ()
    polygons: tuple[Polygon, ...] = ()
    if badge.kind == "freeze":
        bar = round(size * _PAUSE_BAR)
        rects = tuple(Rect(at, top, bar, 2 * half, color, 1.0) for at in (x, x + 2 * bar))
    else:
        tip = (x + round(size * _PLAY_WIDTH), top + half)
        polygons = (Polygon(((x, top), tip, (x, baseline)), color, 1.0),)
    return rects, polygons, (Run(badge.label, right - type_.advance(badge.label, size), baseline, size, color),)


def layout_card(
    card: HudCard,
    style: HudStyle,
    measure: Measure,
    ascent: float,
    descent: float,
    *,
    badge: Badge | None = None,
    show_prompt: bool = False,
    undrawable: Collection[str] = frozenset(),
) -> Layout:
    """Place everything one card shows.

    `measure(text, size)` is the advance width in pixels at an em size in pixels; `ascent` and
    `descent` are the font's, as positive fractions of the em. Characters in `undrawable` are left out.
    The badge comes apart from the rest, and nothing else depends on it.
    """
    type_ = _Type(style, measure, ascent, descent, "..." if ELLIPSIS in undrawable else ELLIPSIS)
    left, right = style.margin_x, style.width - style.margin_x

    # Top bar
    shot_label, time_label = card.shot_label, _without(card.time_label, undrawable)
    for size in type_.sizes(style.size_label):
        gap = round(size * _COLUMN_GAP)
        time_x = left + type_.advance(shot_label, size) + gap
        room = right - max(_badge_width(b, size, type_) for b in _WIDEST_BADGES) - gap - time_x
        if type_.advance(time_label, size) <= room:
            break
    else:
        time_label = type_.shorten(time_label, size, room)
    baseline = style.pad_y + type_.above(size)
    runs = [
        Run(shot_label, left, baseline, size, style.accent_color),
        Run(time_label, time_x, baseline, size, style.muted_color),
    ]
    top_bar = Rect(0, 0, style.width, baseline + type_.below(size) + style.pad_y, style.bar_color, style.bar_opacity)
    badge_shapes: tuple = ((), (), ())
    if badge:
        shown = Badge(badge.kind, _without(badge.label, undrawable))
        badge_shapes = _draw_badge(shown, right, baseline, size, style.accent_color, type_)

    # Bottom bar: sections of rows of runs, placed from 0 and then moved down to the edge of the frame
    cleaned = (HudTerm(*(_clean(text, undrawable) for text in (t.tag, t.name, t.meaning))) for t in card.terms)
    terms = [term for term in cleaned if term.head]
    keywords = _clean(card.prompt_keywords, undrawable) if show_prompt else ""
    section_gap = 2 * style.line_gap
    free = style.height - top_bar.h - 2 * style.pad_y

    def lines_left(size: int, most: int) -> int:
        """How many lines the frame still has the height for. Only tiny frames run out."""
        return max(0, min(most, (free + style.line_gap) // (type_.height(size) + style.line_gap)))

    def height(rows: list[list[Run]]) -> int:
        """What rows take from `free`, the gap before the next section included."""
        lines = sum(max(type_.height(run.size) for run in row) for row in rows)
        return lines + style.line_gap * (len(rows) - 1) + section_gap if rows else 0

    def after(label: str) -> int:
        return left + type_.advance(label, style.size_label) + round(style.size_label * _LABEL_GAP) if label else left

    def labelled(label: str, rows: list[list[Run]]) -> list[list[Run]]:
        if label:
            rows[0].insert(0, Run(label, left, 0, style.size_label, style.accent_color))
        return rows

    labelled_size = max(style.size_label, style.size_term, style.size_prompt)
    kept_for_terms = type_.height(labelled_size) + section_gap if terms else 0
    free -= kept_for_terms
    names = {name for term in terms for name in (term.head, term.tag)}
    body, size = type_.paragraph(
        _clean(card.explanation, undrawable), style.size_body, right - left,
        max(1, lines_left(style.size_body, style.max_body_lines)), functools.partial(_balance, names=names),
    )
    sections = [[[Run(line, left, 0, size, style.text_color)] for line in body]]
    free += kept_for_terms - height(sections[-1])

    if terms:
        label = _clean(card.term_label, undrawable)
        x, max_lines = after(label), max(1, lines_left(labelled_size, style.max_term_lines))
        lines, size = _fit_terms(terms, _without(TERM_SEPARATOR, undrawable), right - x, max_lines, style, type_)
        sections.append(labelled(label, [type_.place(line, x, 0, size) for line in lines]))
        free -= height(sections[-1])

    if keywords and (max_lines := lines_left(labelled_size, style.max_prompt_lines)):
        x = after(PROMPT_LABEL)
        prompt, size = type_.paragraph(keywords, style.size_prompt, right - x, max_lines, _keep_company)
        sections.append(labelled(PROMPT_LABEL, [[Run(line, x, 0, size, style.prompt_color)] for line in prompt]))

    placed: list[Run] = []
    y = style.pad_y
    for rows in filter(None, sections):
        for row in rows:
            baseline = y + max(type_.above(run.size) for run in row)
            placed += [run._replace(baseline=baseline) for run in row]
            y = baseline + max(type_.below(run.size) for run in row) + style.line_gap
        y += section_gap - style.line_gap
    bar_height = y - (section_gap if placed else 0) + style.pad_y
    bar_y = style.height - bar_height
    runs += [run._replace(baseline=run.baseline + bar_y) for run in placed]
    bottom_bar = Rect(0, bar_y, style.width, bar_height, style.bar_color, style.bar_opacity)

    # Show shot position, independent of playback speed and hold duration.
    rects = [top_bar, bottom_bar]
    if card.total > 1:
        thickness = max(1, round(style.pad_y / 4))
        y = top_bar.h - style.pad_y // 2
        width = right - left
        filled = max(1, round(width * card.number / card.total))
        if filled < width:
            rects.append(Rect(left + filled, y, width - filled, thickness, style.track_color, 1.0))
        rects.append(Rect(left, y, filled, thickness, style.accent_color, 1.0))
    return Layout(tuple(rects), tuple(runs), *badge_shapes)


# --- Backends ---------------------------------------------------------------------------------


def _is_invisible(ch: str) -> bool:
    """Characters that legitimately draw nothing, so a font without them is not at fault."""
    return (
        ch.isspace()
        or unicodedata.category(ch) == "Cf"
        or 0xFE00 <= ord(ch) <= 0xFE0F
        or 0xE0100 <= ord(ch) <= 0xE01EF
    )


def _face_count(font: FontChoice) -> int:
    """How many faces the font file holds, after checking that it is readable and has the chosen one."""
    try:
        with open(font.path, "rb") as handle:
            header = handle.read(12)
    except OSError as exc:
        raise ShotnoteError(f"cannot read the font {font.path}: {exc.strerror or exc}") from exc
    count = int.from_bytes(header[8:12], "big") if header[:4] == b"ttcf" else 1
    if not 0 <= font.index < count:
        raise ShotnoteError(
            f"{font.path} has {count} font face(s), so there is no face {font.index} (they count from 0)"
        )
    return count


class _CGRect(ctypes.Structure):
    _fields_ = [(name, ctypes.c_double) for name in ("x", "y", "w", "h")]


class _CGAffineTransform(ctypes.Structure):
    _fields_ = [(name, ctypes.c_double) for name in ("a", "b", "c", "d", "tx", "ty")]


class _CFRange(ctypes.Structure):
    _fields_ = [("location", ctypes.c_long), ("length", ctypes.c_long)]


@functools.lru_cache(maxsize=None)
def _frameworks() -> SimpleNamespace:
    """The macOS functions and constants the CoreText backend calls. Raises OSError where they do not exist."""
    ref, integer, real, flag = ctypes.c_void_p, ctypes.c_long, ctypes.c_double, ctypes.c_bool
    refs = ctypes.POINTER(ref)
    functions = {
        "CoreFoundation": {
            "CFRelease": (None, ref),
            "CFStringCreateWithBytes": (ref, ref, ctypes.c_char_p, integer, ctypes.c_uint32, flag),
            "CFStringGetCString": (flag, ref, ctypes.c_char_p, integer, ctypes.c_uint32),
            "CFURLCreateFromFileSystemRepresentation": (ref, ref, ctypes.c_char_p, integer, flag),
            "CFArrayGetCount": (integer, ref),
            "CFArrayGetValueAtIndex": (ref, ref, integer),
            "CFDictionaryCreate": (ref, ref, refs, refs, integer, ref, ref),
            "CFDictionaryGetValue": (ref, ref, ref),
            "CFSetCreate": (ref, ref, refs, integer, ref),
            "CFNumberGetValue": (flag, ref, integer, ref),
            "CFAttributedStringCreate": (ref, ref, ref, ref),
        },
        "CoreGraphics": {
            "CGColorSpaceCreateWithName": (ref, ref),
            "CGBitmapContextCreate": (
                ref, ref, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t, ref, ctypes.c_uint32,
            ),
            "CGBitmapContextCreateImage": (ref, ref),
            "CGContextClearRect": (None, ref, _CGRect),
            "CGContextFillRect": (None, ref, _CGRect),
            "CGContextMoveToPoint": (None, ref, real, real),
            "CGContextAddLineToPoint": (None, ref, real, real),
            "CGContextClosePath": (None, ref),
            "CGContextFillPath": (None, ref),
            "CGContextSetFillColorSpace": (None, ref, ref),
            "CGContextSetFillColor": (None, ref, ctypes.POINTER(real)),
            "CGContextSetShouldAntialias": (None, ref, flag),
            "CGContextSetShouldSmoothFonts": (None, ref, flag),
            "CGContextSetTextMatrix": (None, ref, _CGAffineTransform),
            "CGContextSetTextPosition": (None, ref, real, real),
        },
        "CoreText": {
            "CTFontManagerCreateFontDescriptorsFromURL": (ref, ref),
            "CTFontDescriptorCreateWithAttributes": (ref, ref),
            "CTFontDescriptorCreateMatchingFontDescriptor": (ref, ref, ref),
            "CTFontDescriptorCopyAttribute": (ref, ref, ref),
            "CTFontCreateWithFontDescriptor": (ref, ref, real, ref),
            "CTFontCreateWithName": (ref, ref, real, ref),
            "CTFontCreateCopyWithAttributes": (ref, ref, real, ref, ref),
            "CTFontCopyPostScriptName": (ref, ref),
            "CTFontGetAscent": (real, ref),
            "CTFontGetDescent": (real, ref),
            "CTLineCreateWithAttributedString": (ref, ref),
            "CTLineGetTypographicBounds": (real, ref, ref, ref, ref),
            "CTLineGetGlyphRuns": (ref, ref),
            "CTLineDraw": (None, ref, ref),
            "CTRunGetAttributes": (ref, ref),
            "CTRunGetStringRange": (_CFRange, ref),
        },
        "ImageIO": {
            "CGImageDestinationCreateWithURL": (ref, ref, ref, ctypes.c_size_t, ref),
            "CGImageDestinationAddImage": (None, ref, ref, ref),
            "CGImageDestinationFinalize": (flag, ref),
        },
    }
    objects = {
        "CoreFoundation": ("kCFBooleanTrue",),
        "CoreGraphics": ("kCGColorSpaceSRGB",),
        "CoreText": (
            "kCTFontAttributeName", "kCTForegroundColorFromContextAttributeName",
            "kCTFontFamilyNameAttribute", "kCTFontNameAttribute", "kCTFontDisplayNameAttribute",
            "kCTFontTraitsAttribute", "kCTFontWeightTrait", "kCTFontWidthTrait", "kCTFontSlantTrait",
        ),
        "ImageIO": (),
    }
    bound: dict[str, object] = {}
    for framework, signatures in functions.items():
        library = ctypes.CDLL(f"/System/Library/Frameworks/{framework}.framework/{framework}")
        for name, (result, *arguments) in signatures.items():
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments
            bound[name] = function
        for name in objects[framework]:
            bound[name] = ref.in_dll(library, name).value
        if framework == "CoreFoundation":
            for name in ("kCFTypeDictionaryKeyCallBacks", "kCFTypeDictionaryValueCallBacks", "kCFTypeSetCallBacks"):
                bound[name] = ctypes.addressof(ctypes.c_char.in_dll(library, name))
    return SimpleNamespace(**bound)


_UTF8 = 0x08000100  # kCFStringEncodingUTF8
_PREMULTIPLIED_RGBA = 1  # kCGImageAlphaPremultipliedLast
_CF_DOUBLE = 13  # kCFNumberDoubleType
_METRIC_SIZE = 1000


class _Owned:
    """Holds CoreFoundation objects this module created and releases them together."""

    def __init__(self) -> None:
        self._refs: list[int] = []

    def __call__(self, ref: int | None) -> int | None:
        if ref:
            self._refs.append(ref)
        return ref

    def __enter__(self) -> _Owned:
        return self

    def __exit__(self, *_: object) -> None:
        self.release()

    def release(self) -> None:
        while self._refs:
            _frameworks().CFRelease(self._refs.pop())


class _CoreText:
    def __init__(self, font: FontChoice, style: HudStyle):
        self._mac = mac = _frameworks()
        self._width, self._height = style.width, style.height
        self._keep = _Owned()
        self._attributes: dict[int, int] = {}
        self.measure = functools.lru_cache(maxsize=8192)(self._advance)
        try:
            self._base = self._keep(self._load(font))
            self._space = self._keep(mac.CGColorSpaceCreateWithName(mac.kCGColorSpaceSRGB))
            # 8 bits per channel; a row length of 0 lets CoreGraphics choose.
            self._context = self._keep(
                mac.CGBitmapContextCreate(None, style.width, style.height, 8, 0, self._space, _PREMULTIPLIED_RGBA)
            )
            if not self._context:
                raise ShotnoteError(f"macOS could not create a {style.width}x{style.height} image for the HUD")
        except BaseException:
            self.close()
            raise
        mac.CGContextSetShouldAntialias(self._context, True)
        # Font smoothing thickens glyphs for LCD text; it has no place in an image with alpha.
        mac.CGContextSetShouldSmoothFonts(self._context, False)
        mac.CGContextSetFillColorSpace(self._context, self._space)
        self.ascent = mac.CTFontGetAscent(self._base) / _METRIC_SIZE
        self.descent = mac.CTFontGetDescent(self._base) / _METRIC_SIZE

    def close(self) -> None:
        self._keep.release()

    def _string(self, text: str) -> int:
        data = text.encode("utf-8")
        return self._mac.CFStringCreateWithBytes(None, data, len(data), _UTF8, False)

    def _url(self, path: Path) -> int:
        data = os.fsencode(path.absolute())
        return self._mac.CFURLCreateFromFileSystemRepresentation(None, data, len(data), False)

    def _dictionary(self, items: dict[int, int]) -> int:
        mac, array = self._mac, ctypes.c_void_p * len(items)
        return mac.CFDictionaryCreate(
            None, array(*items), array(*items.values()), len(items),
            mac.kCFTypeDictionaryKeyCallBacks, mac.kCFTypeDictionaryValueCallBacks,
        )

    def _load(self, font: FontChoice) -> int:
        return self._load_file(font) if font.path else self._load_family(font.family)

    def _load_file(self, font: FontChoice) -> int:
        mac, faces = self._mac, _face_count(font)
        with _Owned() as own:
            found = own(mac.CTFontManagerCreateFontDescriptorsFromURL(own(self._url(Path(font.path)))))
            count = mac.CFArrayGetCount(found) if found else 0
            if not count:
                raise ShotnoteError(f"{font.path} is not a font file macOS can read")
            # Descriptors come in face order, but a variable font lists every named instance of a face,
            # lightest first: take the plain one.
            per_face, uneven = divmod(count, faces)
            if uneven:
                raise ShotnoteError(f"cannot tell the faces of {font.path} apart; use a font file with a single face")
            first = font.index * per_face
            descriptors = [mac.CFArrayGetValueAtIndex(found, i) for i in range(first, first + per_face)]
            return mac.CTFontCreateWithFontDescriptor(min(descriptors, key=self._emphasis), _METRIC_SIZE, None)

    def _emphasis(self, descriptor: int) -> float:
        """0 for a regular, upright, normal-width face; more the further it is from that."""
        mac, value, total = self._mac, ctypes.c_double(), 0.0
        with _Owned() as own:
            traits = own(mac.CTFontDescriptorCopyAttribute(descriptor, mac.kCTFontTraitsAttribute))
            for trait in (mac.kCTFontWeightTrait, mac.kCTFontWidthTrait, mac.kCTFontSlantTrait):
                number = mac.CFDictionaryGetValue(traits, trait) if traits else None
                if number and mac.CFNumberGetValue(number, _CF_DOUBLE, ctypes.byref(value)):
                    total += abs(value.value)
        return total

    def _load_family(self, family: str) -> int:
        mac = self._mac
        with _Owned() as own:
            name = own(self._string(family))
            for attribute in (
                mac.kCTFontFamilyNameAttribute, mac.kCTFontNameAttribute, mac.kCTFontDisplayNameAttribute,
            ):
                wanted = own(mac.CTFontDescriptorCreateWithAttributes(own(self._dictionary({attribute: name}))))
                required = own(mac.CFSetCreate(None, (ctypes.c_void_p * 1)(attribute), 1, mac.kCFTypeSetCallBacks))
                if own(mac.CTFontDescriptorCreateMatchingFontDescriptor(wanted, required)):
                    # CTFontCreateWithName picks the family's regular face, but answers with a
                    # substitute for a name it does not know. Hence the check above.
                    return mac.CTFontCreateWithName(name, _METRIC_SIZE, None)
        raise ShotnoteError(f"no installed font is called {family!r}; pass the name of an installed font or a font file")

    def _line(self, own: _Owned, text: str, size: int) -> int:
        mac = self._mac
        if size not in self._attributes:
            sized = self._keep(mac.CTFontCreateCopyWithAttributes(self._base, size, None, None))
            self._attributes[size] = self._keep(self._dictionary({
                mac.kCTFontAttributeName: sized,
                mac.kCTForegroundColorFromContextAttributeName: mac.kCFBooleanTrue,
            }))
        styled = own(mac.CFAttributedStringCreate(None, own(self._string(text)), self._attributes[size]))
        return own(mac.CTLineCreateWithAttributedString(styled))

    def _advance(self, text: str, size: int) -> float:
        with _Owned() as own:
            return self._mac.CTLineGetTypographicBounds(self._line(own, text, size), None, None, None)

    def undrawable(self, text: str) -> list[str]:
        mac, units, found = self._mac, text.encode("utf-16-le"), []
        name = ctypes.create_string_buffer(256)
        with _Owned() as own:
            runs = mac.CTLineGetGlyphRuns(self._line(own, text, _METRIC_SIZE))
            for i in range(mac.CFArrayGetCount(runs)):
                run = mac.CFArrayGetValueAtIndex(runs, i)
                font = mac.CFDictionaryGetValue(mac.CTRunGetAttributes(run), mac.kCTFontAttributeName)
                mac.CFStringGetCString(own(mac.CTFontCopyPostScriptName(font)), name, len(name), _UTF8)
                if name.value.lstrip(b".") == b"LastResort":
                    span = mac.CTRunGetStringRange(run)
                    part = units[2 * span.location : 2 * (span.location + span.length)]
                    found += [ch for ch in part.decode("utf-16-le", "ignore") if not _is_invisible(ch)]
        return found

    def _set_color(self, color: RGB, opacity: float) -> None:
        components = (ctypes.c_double * 4)(*(channel / 255 for channel in color), opacity)
        self._mac.CGContextSetFillColor(self._context, components)

    def clear(self) -> None:
        self._mac.CGContextClearRect(self._context, _CGRect(0, 0, self._width, self._height))

    def fill(self, rect: Rect) -> None:
        self._set_color(rect.color, rect.opacity)
        # CoreGraphics counts y up from the bottom edge.
        self._mac.CGContextFillRect(self._context, _CGRect(rect.x, self._height - rect.y - rect.h, rect.w, rect.h))

    def fill_polygon(self, polygon: Polygon) -> None:
        mac = self._mac
        self._set_color(polygon.color, polygon.opacity)
        first, *others = polygon.points
        mac.CGContextMoveToPoint(self._context, first[0], self._height - first[1])
        for x, y in others:
            mac.CGContextAddLineToPoint(self._context, x, self._height - y)
        mac.CGContextClosePath(self._context)
        mac.CGContextFillPath(self._context)

    def write(self, run: Run) -> None:
        mac = self._mac
        self._set_color(run.color, 1.0)
        with _Owned() as own:
            line = self._line(own, run.text, run.size)
            mac.CGContextSetTextMatrix(self._context, _CGAffineTransform(1, 0, 0, 1, 0, 0))
            mac.CGContextSetTextPosition(self._context, run.x, self._height - run.baseline)
            mac.CTLineDraw(line, self._context)

    def save(self, path: Path) -> None:
        mac = self._mac
        with _Owned() as own:
            image = own(mac.CGBitmapContextCreateImage(self._context))
            kind = own(self._string("public.png"))
            target = own(mac.CGImageDestinationCreateWithURL(own(self._url(path)), kind, 1, None))
            if target and image:
                mac.CGImageDestinationAddImage(target, image, None)
            if not (target and image and mac.CGImageDestinationFinalize(target)):
                raise ShotnoteError(f"cannot write the HUD image {path}")


class _Pillow:
    def __init__(self, font: FontChoice, style: HudStyle):
        from PIL import Image, ImageDraw, ImageFont

        if not font.path:
            raise ShotnoteError(
                f"the Pillow HUD backend needs a font file, and none is known for {font.family!r}; pass the path of a font"
            )
        _face_count(font)
        self._image_module, self._draw_module, self._font_module = Image, ImageDraw, ImageFont
        self._choice = font
        self._size = (style.width, style.height)
        self._fonts: dict[int, object] = {}
        self._drawable: dict[str, bool] = {}
        self.measure = functools.lru_cache(maxsize=8192)(self._advance)
        # Without shaping every missing glyph is drawn as the font's "no glyph" box, marks included.
        self._probe = self._open(40, layout_engine=ImageFont.Layout.BASIC)
        ascent, descent = self._font(_METRIC_SIZE).getmetrics()
        self.ascent, self.descent = ascent / _METRIC_SIZE, descent / _METRIC_SIZE
        self._no_glyph = self._picture("\U0010ffff")  # a code point no font may map

    def close(self) -> None:
        self._fonts.clear()

    def _open(self, size: int, **options: object):
        choice = self._choice
        try:
            font = self._font_module.truetype(str(choice.path), size, index=choice.index, **options)
        except OSError as exc:
            raise ShotnoteError(f"cannot load the font {choice.path}: {exc}") from exc
        try:
            # A variable font starts at its default instance, which can be the thinnest one.
            if b"Regular" in font.get_variation_names():
                font.set_variation_by_name("Regular")
        except (OSError, NotImplementedError):
            pass  # not a variable font
        return font

    def _font(self, size: int):
        if size not in self._fonts:
            self._fonts[size] = self._open(size)
        return self._fonts[size]

    def _picture(self, ch: str) -> bytes:
        canvas = self._image_module.new("L", (96, 96))
        self._draw_module.Draw(canvas).text((24, 64), ch, font=self._probe, fill=255, anchor="ls")
        return canvas.tobytes()

    def _advance(self, text: str, size: int) -> float:
        return self._font(size).getlength(text)

    def undrawable(self, text: str) -> list[str]:
        for ch in set(text) - self._drawable.keys():
            self._drawable[ch] = _is_invisible(ch) or self._picture(ch) != self._no_glyph
        return [ch for ch in text if not self._drawable[ch]]

    def clear(self) -> None:
        self._canvas = self._image_module.new("RGBA", self._size)

    def fill(self, rect: Rect) -> None:
        box = (rect.x, rect.y, rect.x + rect.w, rect.y + rect.h)
        self._canvas.paste((*rect.color, round(rect.opacity * 255)), box)

    def fill_polygon(self, polygon: Polygon) -> None:
        # ImageDraw does not smooth edges, so draw the shape larger and shrink it.
        scale, points = 8, polygon.points
        left, top = (min(point[axis] for point in points) for axis in (0, 1))
        width, height = (max(point[axis] for point in points) - low for axis, low in ((0, left), (1, top)))
        mask = self._image_module.new("L", (width * scale, height * scale))
        outline = [((x - left) * scale, (y - top) * scale) for x, y in points]
        self._draw_module.Draw(mask).polygon(outline, fill=round(polygon.opacity * 255))
        shape = self._image_module.new("RGBA", (width, height), (*polygon.color, 0))
        shape.putalpha(mask.reduce(scale))
        self._canvas.alpha_composite(shape, (left, top))

    def write(self, run: Run) -> None:
        font = self._font(run.size)
        left, top, right, bottom = font.getbbox(run.text, anchor="ls")
        # Drawing straight onto the bar would blend colours as if it were opaque, darkening the edges.
        ink = self._image_module.new("RGBA", (right - left + 2, bottom - top + 2), (*run.color, 0))
        self._draw_module.Draw(ink).text((1 - left, 1 - top), run.text, font=font, fill=(*run.color, 255), anchor="ls")
        x, y = run.x + left - 1, run.baseline + top - 1
        visible = ink.crop((max(0, -x), max(0, -y), *ink.size))
        self._canvas.alpha_composite(visible, (max(0, x), max(0, y)))

    def save(self, path: Path) -> None:
        try:
            self._canvas.save(path, "PNG")
        except OSError as exc:
            raise ShotnoteError(f"cannot write the HUD image {path}: {exc.strerror or exc}") from exc


_BACKENDS = {"coretext": _CoreText, "pillow": _Pillow}
_REQUIREMENTS = {
    "coretext": "the coretext HUD backend only exists on macOS",
    "pillow": "the pillow HUD backend needs Pillow: python3 -m pip install pillow",
}


def available_backends() -> list[str]:
    """The backends this machine can use, best first."""
    found = []
    if sys.platform == "darwin":
        try:
            _frameworks()
            found.append("coretext")
        except (OSError, AttributeError, ValueError):
            pass
    try:
        from PIL import features

        if features.check("freetype2"):
            found.append("pillow")
    except ImportError:
        pass
    return found


def _pick_backend(name: str) -> str:
    if name != "auto" and name not in _BACKENDS:
        raise ShotnoteError(f"unknown HUD backend {name!r}; choose auto, {' or '.join(_BACKENDS)}")
    available = available_backends()
    if name == "auto":
        if not available:
            raise ShotnoteError(
                "nothing on this machine can draw the HUD: install Pillow (python3 -m pip install pillow) "
                "or an ffmpeg built with libass"
            )
        return available[0]
    if name not in available:
        raise ShotnoteError(_REQUIREMENTS[name])
    return name


def render_cards(
    cards: Sequence[HudCard],
    style: HudStyle,
    font: FontChoice,
    out_dir: str | os.PathLike[str],
    *,
    backend: str = "auto",
    badges: Mapping[int, Badge] = {},
    show_prompt: bool = False,
) -> dict:
    """Draw every card as out_dir/hud_NNNN.png, and blank.png.

    A card whose number is in `badges` also gets hud_NNNN_<kind>.png, the same picture with that badge.
    The images are RGBA with straight alpha, the size of the frame, transparent outside the bars.
    Returns {"backend", "cards": {number: Path}, "badged": {number: Path}, "blank": Path, "missing": str}, where
    "missing" lists the characters no font could draw; they are left out of the images.
    """
    name = _pick_backend(backend)
    out_dir = Path(out_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ShotnoteError(f"cannot create the folder {out_dir}: {exc.strerror or exc}") from exc

    images: dict[int, Path] = {}
    badged: dict[int, Path] = {}
    blank = out_dir / "blank.png"
    missing: dict[str, None] = {}  # in order of appearance
    canvas = _BACKENDS[name](font, style)
    try:
        undrawable = set(canvas.undrawable(ELLIPSIS))
        canvas.clear()
        canvas.save(blank)
        for card in cards:
            badge = badges.get(card.number)
            missing.update(dict.fromkeys(canvas.undrawable(_clean(shown_text(card, badge, show_prompt=show_prompt)))))
            layout = layout_card(
                card, style, canvas.measure, canvas.ascent, canvas.descent,
                badge=badge, show_prompt=show_prompt, undrawable=undrawable | missing.keys(),
            )
            canvas.clear()
            for rect in layout.rects:
                canvas.fill(rect)
            for run in layout.runs:
                canvas.write(run)
            images[card.number] = out_dir / f"hud_{card.number:04d}.png"
            canvas.save(images[card.number])
            if badge:
                for rect in layout.badge_rects:
                    canvas.fill(rect)
                for polygon in layout.badge_polygons:
                    canvas.fill_polygon(polygon)
                for run in layout.badge_runs:
                    canvas.write(run)
                badged[card.number] = out_dir / f"hud_{card.number:04d}_{badge.kind}.png"
                canvas.save(badged[card.number])
    finally:
        canvas.close()
    return {"backend": name, "cards": images, "badged": badged, "blank": blank, "missing": "".join(missing)}
