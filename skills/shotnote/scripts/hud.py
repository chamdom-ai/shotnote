"""What the HUD says and how big it is.

Both renderers (ASS through libass, and PNG images composited with ffmpeg's overlay filter)
build from these cards and this style, so the picture looks the same whichever one runs.

Layout, top to bottom of the frame:

    top bar     SHOT 03/12   00:07.0 – 00:07.8 · 0.8s   Low Angle  ·  Dolly-In  ·  Hard Cut
                (tags move to a second row when the frame is too narrow for one)
    ...the video...
    bottom bar  one-sentence explanation, wrapped to `max_body_lines`
                PROMPT  english keywords, wrapped to `max_prompt_lines`

Both bars span the full width. Text that still does not fit shrinks down to
`min_text_scale`, then the last line ends with an ellipsis. The line limits are sized so
that the longest text the validator accepts still fits whole at that scale.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from _common import format_timecode
from validate_annotations import EXPLANATION_MAX_COLUMNS, PROMPT_MAX_CHARS

PROMPT_LABEL = "PROMPT"
HOLD_LABEL = "FREEZE"  # shown next to a pause icon while study mode holds a frame
TAG_SEPARATOR = "  ·  "

MIN_TEXT_SCALE = 0.75
LATIN_EM = 0.6  # upper bound on the average advance of Latin text, in ems, across the default fonts
WRAP_SLACK = 1.1  # lines rarely fill to the last pixel: a break before a word or punctuation leaves a gap

RGB = tuple[int, int, int]


@dataclass(frozen=True)
class FontChoice:
    family: str  # the name the OS and libass know the font by, e.g. "Apple SD Gothic Neo"
    path: Path | None = None  # the font file when known (.ttf, .otf, .ttc)
    index: int = 0  # face index inside a .ttc collection
    source: str = ""  # how it was chosen, for the log: "--font", "system default for ko", ...


@dataclass(frozen=True)
class HudCard:
    number: int  # the shot's id in shots.json: what the HUD, the stills and the documents call it
    total: int  # how many shots there are, or 0 when the annotations skip some (the label then omits it)
    start: float  # seconds in the source video
    end: float
    tags: tuple[str, ...]
    explanation: str
    prompt_keywords: str
    hours: bool = False  # timecodes carry an hours field (some shot ends an hour or more in)

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def shot_label(self) -> str:
        digits = max(2, len(str(max(self.number, self.total))))
        if not self.total:
            return f"SHOT {self.number:0{digits}d}"
        return f"SHOT {self.number:0{digits}d}/{self.total:0{digits}d}"

    @property
    def shown_duration(self) -> str:
        """Seconds between the two timecodes as they are shown, so a label never contradicts itself."""
        hundredths = round(max(0.0, self.end) * 100) - round(max(0.0, self.start) * 100)
        return f"{hundredths / 100:.2f}"

    @property
    def time_label(self) -> str:
        start = format_timecode(self.start, hours=self.hours)
        end = format_timecode(self.end, hours=self.hours)
        return f"{start} – {end} · {self.shown_duration}s"


def build_cards(annotations: dict[str, Any]) -> list[HudCard]:
    """One card per annotated shot, in playback order. Expects a validated annotations document."""
    shots = sorted(annotations["shots"], key=lambda s: s["start"])
    hours = any(round(s["end"] * 100) >= 360000 for s in shots)  # the hundredth format_timecode rounds to
    complete = sorted(s["shot_id"] for s in shots) == list(range(1, len(shots) + 1))
    return [
        HudCard(
            number=shot["shot_id"],
            total=len(shots) if complete else 0,
            start=float(shot["start"]),
            end=float(shot["end"]),
            tags=tuple(shot["tags"]),
            explanation=shot["explanation"].strip(),
            prompt_keywords=shot["prompt_keywords"].strip(),
            hours=hours,
        )
        for shot in shots
    ]


@dataclass(frozen=True)
class HudStyle:
    width: int
    height: int
    margin_x: int  # left and right padding inside the bars
    pad_y: int  # padding above the first and below the last line of a bar
    line_gap: int  # extra space between lines
    size_label: int  # shot label, timecode, PROMPT and FREEZE labels (pixels)
    size_tag: int
    size_body: int  # explanation
    size_prompt: int
    max_body_lines: int
    max_prompt_lines: int
    min_text_scale: float = MIN_TEXT_SCALE
    bar_color: RGB = (10, 12, 16)
    bar_opacity: float = 0.78
    text_color: RGB = (255, 255, 255)  # explanation
    muted_color: RGB = (176, 186, 197)  # timecode, separators
    accent_color: RGB = (255, 199, 64)  # shot label, PROMPT and FREEZE labels
    tag_color: RGB = (125, 211, 252)
    prompt_color: RGB = (167, 243, 208)


def make_style(width: int, height: int) -> HudStyle:
    """Sizes scale with the short side of the frame, so 720p, 4K and portrait clips all read alike."""
    unit = min(width, height)
    margin_x = max(8, round(width * 0.03))
    size_label = max(10, round(unit * 0.036))
    size_body = max(12, round(unit * 0.044))
    size_prompt = max(10, round(unit * 0.034))
    text_width = width - 2 * margin_x
    # A CJK character is one em wide, so a line of the smallest body text (whole pixels) holds this many.
    cjk_per_line = max(1, int(text_width / math.ceil(size_body * MIN_TEXT_SCALE)))
    prompt_width = text_width - (len(PROMPT_LABEL) + 1) * LATIN_EM * size_label
    latin_per_line = max(1, int(prompt_width / (math.ceil(size_prompt * MIN_TEXT_SCALE) * LATIN_EM)))
    return HudStyle(
        width=width,
        height=height,
        margin_x=margin_x,
        pad_y=max(4, round(unit * 0.018)),
        line_gap=max(2, round(unit * 0.008)),
        size_label=size_label,
        size_tag=size_label,
        size_body=size_body,
        size_prompt=size_prompt,
        max_body_lines=max(2, math.ceil(WRAP_SLACK * EXPLANATION_MAX_COLUMNS / 2 / cjk_per_line)),
        max_prompt_lines=max(2, math.ceil(WRAP_SLACK * PROMPT_MAX_CHARS / latin_per_line)),
    )
