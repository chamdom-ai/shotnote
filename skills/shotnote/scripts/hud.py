"""What the HUD says and how big it is.

Both renderers (ASS through libass, and PNG images composited with ffmpeg's overlay filter)
build from these cards and this style, so the picture looks the same whichever one runs.

Layout, top to bottom of the frame:

    top bar     SHOT 03/12   00:07.00 – 00:07.80 · 0.80s                      ▶ 0.5x SLOW
                (the badge on the right shows only while a study video holds or slows the shot)
    ...the video...
    bottom bar  what the shot does and why, wrapped to `max_body_lines`
                TERMS  Low Angle (camera looks up at the subject)  ·  Dolly-In (camera rolls closer)
                PROMPT  english keywords, wrapped to `max_prompt_lines` (only when asked for)

Both bars span the full width. The term line breaks between terms and takes up to
`max_term_lines`; terms that still do not fit are left out from the end. Other text that does
not fit shrinks down to `min_text_scale`, then the last line ends with an ellipsis. The line
limits are sized so that the longest text the validator accepts still fits whole at that scale.
"""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from _common import (
    EXPLANATION_MAX_COLUMNS,
    PROMPT_MAX_CHARS,
    TAG_MAX_CHARS,
    TERM_LINE_COLUMNS,
    TERM_MEANING_MAX_COLUMNS,
    TERM_NAME_MAX_COLUMNS,
    Taxonomy,
    format_timecode,
    glossary_fields,
    normalize_term,
)

PROMPT_LABEL = "PROMPT"
FREEZE_LABEL = "FREEZE"  # beside a pause icon while a study video holds a frame
SLOW_LABEL = "SLOW"  # after the speed, beside a play icon, while a study video slows a shot
TERM_SEPARATOR = "  ·  "
TERM_LABELS = {"en": "TERMS", "ko": "용어", "ja": "用語"}  # by primary language; others read the English one

MIN_TEXT_SCALE = 0.75
LATIN_EM = 0.6  # upper bound on the average advance of Latin text, in ems, across the default fonts
WRAP_SLACK = 1.1  # lines rarely fill to the last pixel: a break before a word or punctuation leaves a gap
_TERM_MAX_COLUMNS = TERM_NAME_MAX_COLUMNS + TAG_MAX_CHARS + TERM_MEANING_MAX_COLUMNS + len("(: )")

RGB = tuple[int, int, int]


@dataclass(frozen=True)
class FontChoice:
    family: str  # the name the OS and libass know the font by, e.g. "Apple SD Gothic Neo"
    path: Path | None = None  # the font file when known (.ttf, .otf, .ttc)
    index: int = 0  # face index inside a .ttc collection
    source: str = ""  # how it was chosen, for the log: "--font", "system default for ko", ...


def term_label(language: str) -> str:
    """What the term line is headed with in a guide written in `language` (a BCP 47 tag)."""
    return TERM_LABELS.get(language.split("-")[0].lower(), TERM_LABELS["en"])


def fixed_text(language: str) -> str:
    """Every character the HUD may draw besides the annotations' own text. The font must have them all."""
    return f"SHOT 0123456789/:.s–·…x(){PROMPT_LABEL}{FREEZE_LABEL}{SLOW_LABEL}{TERM_SEPARATOR}{term_label(language)}"


@dataclass(frozen=True)
class HudTerm:
    """One technique as the term line shows it: `인서트 샷(Insert Shot: 손·물건만 크게 잡아 강조)`."""

    tag: str  # the standard English term
    name: str = ""  # what the guide's language calls it; empty when it goes by the English term
    meaning: str = ""  # a few plain words on what it is; empty when none was given

    @property
    def head(self) -> str:
        return self.name or self.tag

    @property
    def detail(self) -> str:
        """The parenthesis after the head, with the space that precedes it after Latin text."""
        inside = ": ".join(part for part in (self.tag if self.name else "", self.meaning) if part)
        if not inside:
            return ""
        wide = unicodedata.east_asian_width(self.head[-1]) in "WF"
        return f"{'' if wide else ' '}({inside})"

    @property
    def text(self) -> str:
        return self.head + self.detail


@dataclass(frozen=True)
class Badge:
    """What a study video is doing to the shot, shown at the right of the top bar."""

    kind: str  # "freeze" (drawn with a pause icon) or "slow" (a play icon)
    label: str


FREEZE_BADGE = Badge("freeze", FREEZE_LABEL)


def speed_label(factor: float) -> str:
    """A slow-motion speed as the badge shows it: 0.5 -> '0.5x', 0.25 -> '0.25x'. Never rounds up to '1x'."""
    return f"{min(round(factor, 2), 0.99):.2f}".rstrip("0").rstrip(".") + "x"


def slow_badge(factor: float) -> Badge:
    return Badge("slow", f"{speed_label(factor)} {SLOW_LABEL}")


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
    terms: tuple[HudTerm, ...] = ()  # the tags as the term line shows them, in the same order
    term_label: str = TERM_LABELS["en"]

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


def shown_text(card: HudCard, badge: Badge | None = None, *, show_prompt: bool = False) -> str:
    """Every piece of text the HUD draws for a card, separated by spaces."""
    parts = [card.shot_label, card.time_label, card.explanation]
    if card.terms:
        parts += [card.term_label, TERM_SEPARATOR.join(term.text for term in card.terms)]
    if show_prompt:
        parts += [PROMPT_LABEL, card.prompt_keywords]
    if badge:
        parts.append(badge.label)
    return " ".join(parts)


def resolve_terms(annotations: dict[str, Any], taxonomy: Taxonomy | None = None) -> dict[str, HudTerm]:
    """Every tag the shots use, as the term line shows it.

    The name comes from the `glossary` entry written under the tag: `푸시 인` is not what
    `Track-In` is called. The meaning does too, or else from the entry under the term's standard
    name. It is never lent from another of the term's names: what `Pan Left` means is wrong for
    `Pan Right`. An English guide falls back on the taxonomy's short meaning.
    """
    english = (annotations.get("language") or "en").split("-")[0].lower() == "en"

    def standard(name: str) -> str:
        term = taxonomy.lookup(name) if taxonomy else None
        return normalize_term(term.name if term else name)

    written: dict[str, dict[str, str]] = {}
    for name, value in (annotations.get("glossary") or {}).items():
        written.setdefault(normalize_term(name), glossary_fields(value))

    terms: dict[str, HudTerm] = {}
    for shot in annotations["shots"]:
        for tag in shot["tags"]:
            if tag in terms:
                continue
            own = written.get(normalize_term(tag), {})
            name = own.get("name", "")
            meaning = own.get("meaning") or written.get(standard(tag), {}).get("meaning", "")
            if not meaning and english and taxonomy and taxonomy.lookup(tag):
                meaning = taxonomy.lookup(tag).short
            # normalize_term() keeps ASCII only, and so would take "POV 샷" for the tag "POV".
            same = "".join(filter(str.isalnum, name.casefold())) == normalize_term(tag)
            terms[tag] = HudTerm(tag, "" if same else name, meaning)
    return terms


def build_cards(annotations: dict[str, Any], taxonomy: Taxonomy | None = None) -> list[HudCard]:
    """One card per annotated shot, in playback order. Expects a validated annotations document."""
    shots = sorted(annotations["shots"], key=lambda s: s["start"])
    hours = any(round(s["end"] * 100) >= 360000 for s in shots)  # the hundredth format_timecode rounds to
    complete = sorted(s["shot_id"] for s in shots) == list(range(1, len(shots) + 1))
    terms = resolve_terms(annotations, taxonomy)
    label = term_label(annotations.get("language") or "en")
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
            terms=tuple(terms[tag] for tag in shot["tags"]),
            term_label=label,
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
    size_label: int  # shot label, timecode, badge, term and PROMPT labels (pixels)
    size_body: int  # explanation
    size_term: int
    size_prompt: int
    max_body_lines: int
    max_term_lines: int
    max_prompt_lines: int
    min_text_scale: float = MIN_TEXT_SCALE
    bar_color: RGB = (10, 12, 16)
    bar_opacity: float = 0.86
    track_color: RGB = (77, 87, 102)
    text_color: RGB = (255, 255, 255)  # explanation
    muted_color: RGB = (204, 213, 224)  # timecode, separators, the parenthesis after a term
    accent_color: RGB = (255, 199, 64)  # shot label, badge, term and PROMPT labels
    term_color: RGB = (125, 211, 252)  # the name of a term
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
    # The term and prompt lines start after their label. A display column is at most a Latin letter wide.
    labelled_width = text_width - (len(PROMPT_LABEL) + 1) * LATIN_EM * size_label
    latin_per_line = max(1, int(labelled_width / (math.ceil(size_prompt * MIN_TEXT_SCALE) * LATIN_EM)))
    return HudStyle(
        width=width,
        height=height,
        margin_x=margin_x,
        pad_y=max(4, round(unit * 0.018)),
        line_gap=max(2, round(unit * 0.008)),
        size_label=size_label,
        size_body=size_body,
        size_term=size_prompt,
        size_prompt=size_prompt,
        max_body_lines=max(2, math.ceil(WRAP_SLACK * EXPLANATION_MAX_COLUMNS / 2 / cjk_per_line)),
        max_term_lines=max(2, math.ceil(WRAP_SLACK * max(TERM_LINE_COLUMNS, _TERM_MAX_COLUMNS) / latin_per_line)),
        max_prompt_lines=max(2, math.ceil(WRAP_SLACK * PROMPT_MAX_CHARS / latin_per_line)),
    )
