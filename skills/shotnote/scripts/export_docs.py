#!/usr/bin/env python3
"""Write glossary.md and prompts.md from annotations.json.

    export_docs.py annotations.json [-o OUTDIR] [--taxonomy MD]

glossary.md  the technique terms this video uses, defined and located, as a study sheet
prompts.md   one copy-ready AI video prompt per shot, then the whole sequence as a shot list

Both name the rendered videos, annotated.mp4 and study.mp4, that are beside annotations.json when
this runs, so export after rendering. The output depends only on the annotations, the taxonomy and
which of those two files exist: exporting an unchanged folder again writes byte-identical documents.

Exit status: 0 written, 1 the annotations are invalid (nothing is written), 2 a file problem.
"""

from __future__ import annotations

import argparse
import dataclasses
import re
import sys
from dataclasses import dataclass, field
from itertools import groupby
from pathlib import Path
from typing import Any, NamedTuple, Sequence

from _common import (
    EXIT_INVALID,
    EXIT_USAGE,
    FAST_CUT_SECONDS,
    OUTPUT_NAMES,
    ShotnoteError,
    Taxonomy,
    Term,
    format_timecode,
    glossary_fields,
    load_json,
    load_taxonomy,
    normalize_term,
)
from hud import HudCard, HudTerm, build_cards
from validate_annotations import validate_annotations

GLOSSARY_NAME = "glossary.md"
PROMPTS_NAME = "prompts.md"


@dataclass(frozen=True)
class Labels:
    """The fixed wording of both documents in one language: Markdown templates for str.format.

    Technique terms and prompt text are not here: they are English in every language, and what the
    guide's language calls a term comes from annotations.json.
    """

    timecode_note: str  # the {video_note} of both intros; {annotated} is annotated_note once that video exists
    annotated_note: str
    study_note: str  # follows timecode_note when there is a study video, whose timeline is stretched
    glossary_title: str
    glossary_intro: str
    glossary_stats: str
    sections: dict[str, str]  # taxonomy section -> heading; a section not listed keeps its own name
    unlisted_heading: str  # the group for tags the taxonomy does not list
    unlisted_note: str
    meaning: str
    definition: str
    borrowed_definition: str  # the taxonomy's English text, in a guide written in another language
    no_definition: str
    aliases: str
    spellings: str
    seen: str  # {s} is the English plural ending of {total}
    place: str
    keywords: str
    shared_keywords: str  # for a term whose names are listed apart, printed once above them
    prompts_title: str
    prompts_intro: str  # its link target is the slug of sequence_title
    prompts_stats: str
    fast_cut_tip: str
    shot_heading: str
    fast_cut_mark: str
    tags: str
    explanation: str
    sequence_title: str
    sequence_note: str


# Keyed by base language tag. To add a language, add an entry; any other language gets "en".
LABELS = {
    "en": Labels(
        timecode_note=" Timecodes are positions in the original video{annotated}, so you can jump straight to a shot.",
        annotated_note=" and in {video}",
        study_note=" {video} runs longer because it holds and slows shots, so find a shot there by its number on the HUD.",
        glossary_title="Glossary",
        glossary_intro="The filming and editing techniques this video uses, grouped by what they control.{video_note}",
        glossary_stats="**Terms:** {terms} · **Shots:** {shots} · **Definitions in:** {language}",
        sections={},
        unlisted_heading="Other",
        unlisted_note="Tags outside the shotnote taxonomy, so they have no standard prompt keywords.",
        meaning="**In short:** {text}",
        definition="**What it is:** {text}",
        borrowed_definition="**What it is (English original):** {text}",
        no_definition=(
            "*No definition. The taxonomy does not list this tag "
            "and `annotations.json` has no `glossary` entry for it.*"
        ),
        aliases="**Also called:** {names}",
        spellings="**Tagged in this video as:** {names}",
        seen="**Seen in {uses} of {total} shot{s}:** {places}",
        place="{number} ({start})",
        keywords="**Prompt keywords:**",
        shared_keywords="**Prompt keywords for {name}, shared by the names below:**",
        prompts_title="Prompt pack",
        prompts_intro=(
            "One prompt per shot, in playback order, for rebuilding this video segment by segment "
            "with an AI video model.{video_note} "
            "The [whole sequence](#whole-sequence) is at the end as a single shot list."
        ),
        prompts_stats="**Shots:** {shots} · **Fast cuts:** {fast_cuts} · **Explanations in:** {language}",
        fast_cut_tip=(
            "A fast cut is a shot shorter than {limit} s. Video models usually make longer "
            "clips than that, so generate a longer one and trim it to the duration shown. "
            "A study video holds or slows these shots so you can follow them."
        ),
        shot_heading="Shot {number} · {start} – {end} · {duration}s",
        fast_cut_mark=" · Fast cut",
        tags="**Tags:** {tags}",
        explanation="**Why it works:** {text}",
        sequence_title="Whole sequence",
        sequence_note="Every shot in order with its timecode and duration, for models that take a multi-shot prompt.",
    ),
    "ko": Labels(
        timecode_note=" 타임코드는 원본 영상{annotated}의 재생 위치라서, 그 시간으로 이동하면 해당 샷을 바로 볼 수 있습니다.",
        annotated_note="과 {video}",
        study_note=" {video}는 샷을 멈추거나 느리게 보여 주느라 더 길어서 시간이 맞지 않습니다. 화면에 표시된 샷 번호로 찾으세요.",
        glossary_title="용어집",
        glossary_intro="이 영상에 쓰인 촬영·편집 기법을 종류별로 모았습니다.{video_note}",
        glossary_stats="**용어:** {terms}개 · **샷:** {shots}개",
        sections={
            "Shot Size": "샷 사이즈(Shot Size)",
            "Camera Angle": "카메라 앵글(Camera Angle)",
            "Composition": "구도(Composition)",
            "Camera Movement": "카메라 움직임(Camera Movement)",
            "Lens and Focus": "렌즈와 초점(Lens and Focus)",
            "Lighting": "조명(Lighting)",
            "Color and Texture": "색감과 질감(Color and Texture)",
            "Editing": "편집(Editing)",
            "Time and Speed": "시간과 속도(Time and Speed)",
        },
        unlisted_heading="기타",
        unlisted_note="shotnote 표준 용어 목록에 없는 태그라서 권장 프롬프트 키워드가 없습니다.",
        meaning="**뜻:** {text}",
        definition="**설명:** {text}",
        borrowed_definition="**설명(영어 원문):** {text}",
        no_definition=(
            "*아직 설명이 없습니다. 표준 용어 목록에도, "
            "`annotations.json`의 `glossary`에도 없는 태그입니다.*"
        ),
        aliases="**다른 이름:** {names}",
        spellings="**이 영상에서 쓴 이름:** {names}",
        seen="**{total}개 샷 중 {uses}개에 등장:** {places}",
        place="샷 {number} ({start})",
        keywords="**프롬프트 키워드:**",
        shared_keywords="**{name} 공통 프롬프트 키워드:**",
        prompts_title="프롬프트 모음",
        prompts_intro=(
            "이 영상을 AI 영상 모델로 한 샷씩 다시 만들어 볼 수 있도록, 샷마다 쓸 프롬프트를 재생 순서대로 정리했습니다."
            "{video_note} 맨 끝의 [전체 샷 목록](#전체-샷-목록)에서는 모든 샷의 프롬프트를 한 번에 복사할 수 있습니다."
        ),
        prompts_stats="**샷:** {shots}개 · **빠른 컷:** {fast_cuts}개",
        fast_cut_tip=(
            "빠른 컷은 {limit}초보다 짧은 샷입니다. AI 영상 모델은 대개 이보다 긴 클립을 만듭니다. "
            "길게 생성한 다음 샷 제목에 적힌 길이로 잘라 쓰세요. "
            "학습용 영상에서는 이런 샷을 잠시 멈추거나 느리게 보여 줍니다."
        ),
        shot_heading="샷 {number} · {start} – {end} · {duration}초",
        fast_cut_mark=" · 빠른 컷",
        tags="**태그:** {tags}",
        explanation="**연출 의도:** {text}",
        sequence_title="전체 샷 목록",
        sequence_note=(
            "모든 샷의 타임코드와 길이, 프롬프트를 순서대로 모았습니다. "
            "여러 샷을 한 번에 입력받는 모델에 그대로 붙여 넣으세요."
        ),
    ),
}

# `~` and `$` are plain CommonMark, but GitHub reads "3~5 ... 2~3" as strikethrough and "$5 ... $" as math.
_MARKDOWN_SPECIAL = re.compile(r"[\\`*_\[\]<>|#~$]|&(?=#?\w+;)")
_LINE_BREAKS = re.compile(r"[\x00-\x1f\x7f\x85\u2028\u2029]+")


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _text(value: str) -> str:
    """Plain text as inline Markdown that renders to exactly the same characters on one line.

    Block markers that only count at the start of a line ("- ", "1. ") are left alone,
    so the result always goes after a label or inside a heading.
    """
    return _MARKDOWN_SPECIAL.sub(r"\\\g<0>", _LINE_BREAKS.sub(" ", value).strip())


def _code_block(content: str) -> str:
    longest = max(map(len, re.findall(r"`+", content)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{content}\n{fence}"


def _heading(label: str, annotations: dict[str, Any]) -> str:
    title = _text(annotations.get("title", ""))
    return f"# {label}: {title}" if title else f"# {label}"


def _language(annotations: dict[str, Any]) -> str:
    return annotations.get("language", "en")


def _base_language(annotations: dict[str, Any]) -> str:
    return _language(annotations).split("-")[0].lower()


def _labels(annotations: dict[str, Any]) -> Labels:
    return LABELS.get(_base_language(annotations), LABELS["en"])


def _video_note(videos: Sequence[str], labels: Labels) -> str:
    """Where a shot is found: by timecode, except in the study video, which holds and slows shots."""
    overlay, study = OUTPUT_NAMES["overlay"], OUTPUT_NAMES["study"]
    annotated = labels.annotated_note.format(video=f"`{overlay}`") if overlay in videos else ""
    note = labels.timecode_note.format(annotated=annotated)
    return note + labels.study_note.format(video=f"`{study}`") if study in videos else note


def _timecodes(card: HudCard) -> tuple[str, str]:
    return format_timecode(card.start, hours=card.hours), format_timecode(card.end, hours=card.hours)


def is_fast_cut(card: HudCard) -> bool:
    # 10.2 - 9.0 is 1.1999999999999993 in floating point; that is a 1.2 s shot.
    return round(card.duration, 3) < FAST_CUT_SECONDS


class Wording(NamedTuple):
    """What annotations.json says a term is; either text may be empty."""

    meaning: str
    definition: str


@dataclass
class GlossaryEntry:
    """One technique used in the video, or one of its names when they are worded differently."""

    tag: str  # the English term
    term: Term | None  # None when the taxonomy does not list the tag
    name: str = ""  # what the guide's language calls it; empty when it goes by the English term
    wordings: tuple[Wording, ...] = ()  # from annotations.json
    aliases: list[str] = field(default_factory=list)
    uses: list[tuple[HudTerm, HudCard]] = field(default_factory=list)  # (tag as on the HUD, shot) in playback order
    parts: list[GlossaryEntry] = field(default_factory=list)  # the used names to list apart, each with its own wording
    unused: list[GlossaryEntry] = field(default_factory=list)  # names no shot uses that have a text of their own

    @property
    def heading(self) -> str:
        return _text(f"{self.name} ({self.tag})" if self.name else self.tag)

    @property
    def spellings(self) -> list[str]:
        """The tags as written, where that differs from the term."""
        return list(dict.fromkeys(used.tag for used, _ in self.uses if used.tag != self.tag))


def _local_name(key: str, fields: Sequence[dict[str, str]]) -> str:
    """The `name` texts given for one tag, without one that only repeats the English term.

    key: the normalized tag. It takes two spellings of the tag in `glossary` to give two names.
    """
    names = dict.fromkeys(entry["name"] for entry in fields if entry["name"])
    return " / ".join(name for name in names if not (name.isascii() and normalize_term(name) == key))


def _completed(wordings: tuple[Wording, ...], meaning: str, definition: str) -> tuple[Wording, ...]:
    """wordings with a meaning or a definition put in where none of them gives one."""
    first, *others = wordings or (Wording("", ""),)
    if not any(wording.meaning for wording in wordings):
        first = first._replace(meaning=meaning)
    if not any(wording.definition for wording in wordings):
        first = first._replace(definition=definition)
    return (first, *others) if any(first) else ()


def _split_by_wording(
    entry: GlossaryEntry, names: dict[str, str], wordings: dict[str, tuple[Wording, ...]]
) -> tuple[list[GlossaryEntry], list[GlossaryEntry]]:
    """The English names of one term, grouped by wording: those the shots use, then others with a text of their own.

    names, wordings: what annotations.json gives under each English name, by normalized name.
    A used name takes a text it lacks from the standard name, the rule hud.resolve_terms() has for
    the meaning, and never from another name: "Tilt Up" does not describe "Tilt Down".
    """
    standard = wordings.get(normalize_term(entry.tag), ())
    definition = next((wording.definition for wording in standard if wording.definition), "")
    listed = {normalize_term(name): name for name in (entry.term.name, *entry.term.aliases)} if entry.term else {}
    groups: dict[tuple[Wording, ...], GlossaryEntry] = {}
    for term, card in entry.uses:
        key = normalize_term(term.tag)
        own = _completed(wordings.get(key, standard), term.meaning, definition)
        group = groups.setdefault(own, GlossaryEntry(listed.get(key, term.tag), entry.term, names.get(key, ""), own))
        group.uses.append((term, card))

    used = {normalize_term(term.tag) for term, _ in entry.uses}
    shown = {text for group in groups for wording in group for text in wording} | {""}
    unused: dict[tuple[Wording, ...], GlossaryEntry] = {}
    for key, own in wordings.items():
        if key not in used and not shown.issuperset(text for wording in own for text in wording):
            unused.setdefault(own, GlossaryEntry(listed[key], entry.term, names[key], own))
    return list(groups.values()), list(unused.values())


def collect_entries(
    cards: Sequence[HudCard], glossary: dict[str, Any], taxonomy: Taxonomy
) -> tuple[list[GlossaryEntry], list[str]]:
    """The terms the shots are tagged with, in taxonomy order, then unlisted tags by first use.

    Also returns the `glossary` keys whose term no shot is tagged with.
    """

    def key_of(name: str) -> str:
        term = taxonomy.lookup(name)
        return normalize_term(term.name if term else name)

    entries: dict[str, GlossaryEntry] = {}
    for card in cards:
        for used_term in card.terms:
            term = taxonomy.lookup(used_term.tag)
            entry = entries.setdefault(key_of(used_term.tag), GlossaryEntry(term.name if term else used_term.tag, term))
            entry.uses.append((used_term, card))

    written: dict[str, dict[str, list[dict[str, str]]]] = {key: {} for key in entries}
    unused: list[str] = []
    for tag, value in glossary.items():
        if key_of(tag) in written:
            written[key_of(tag)].setdefault(normalize_term(tag), []).append(glossary_fields(value))
        else:
            unused.append(tag)

    for key, entry in entries.items():
        names = {name_key: _local_name(name_key, fields) for name_key, fields in written[key].items()}
        wordings = {
            name_key: tuple(dict.fromkeys(Wording(f["meaning"], f["definition"]) for f in fields))
            for name_key, fields in written[key].items()
        }
        parts, entry.unused = _split_by_wording(entry, names, wordings)
        if len(parts) > 1:
            entry.parts = parts
        else:
            entry.wordings = parts[0].wordings

        # A video that only ever says "Handheld" gets that heading, as on its HUD, not "Handheld Shot".
        used = {normalize_term(used_term.tag) for used_term, _ in entry.uses}
        head = used.pop() if len(used) == 1 else key
        entry.name = names.get(head, "")
        if entry.term:
            every = (entry.term.name, *entry.term.aliases)
            entry.tag = next(name for name in every if normalize_term(name) == head)
            entry.aliases = [
                HudTerm(name, names.get(normalize_term(name), "")).text for name in every if normalize_term(name) != head
            ]

    ordered = sorted(
        entries.values(),
        key=lambda e: taxonomy.terms.index(e.term) if e.term else len(taxonomy),
    )
    return ordered, unused


def _wording_blocks(entry: GlossaryEntry, labels: Labels, english: bool) -> list[str]:
    """What the term is. The taxonomy explains what an English guide leaves out, and a term without any wording.

    The taxonomy is a Markdown file, so its explanation is used as written.
    """
    explanation = entry.term.explanation if entry.term else ""
    blocks = []
    for wording in entry.wordings:
        if wording.meaning:
            blocks.append(labels.meaning.format(text=_text(wording.meaning)))
        if wording.definition or (english and explanation):
            blocks.append(labels.definition.format(text=_text(wording.definition) or explanation))
    if not entry.wordings and explanation:
        blocks.append((labels.definition if english else labels.borrowed_definition).format(text=explanation))
    return blocks or [labels.definition.format(text=labels.no_definition)]


def _use_blocks(entry: GlossaryEntry, labels: Labels, total: int) -> list[str]:
    blocks = []
    if entry.spellings:
        blocks.append(labels.spellings.format(names=", ".join(map(_text, entry.spellings))))
    if entry.uses:
        places = ", ".join(
            labels.place.format(number=card.number, start=_timecodes(card)[0]) for _, card in entry.uses
        )
        blocks.append(
            labels.seen.format(uses=len(entry.uses), total=total, s="" if total == 1 else "s", places=places)
        )
    return blocks


def _entry_blocks(entry: GlossaryEntry, labels: Labels, total: int, english: bool) -> list[str]:
    aliases = [labels.aliases.format(names=", ".join(map(_text, entry.aliases)))] if entry.aliases else []
    keywords = [_code_block(entry.term.prompt)] if entry.term and entry.term.prompt else []
    blocks = [f"### {entry.heading}"]
    if entry.parts:
        blocks += aliases
        if keywords:
            blocks += [labels.shared_keywords.format(name=_text(entry.tag)), *keywords]
        for part in entry.parts:
            blocks.append(f"#### {part.heading}")
            blocks += _wording_blocks(part, labels, english) + _use_blocks(part, labels, total)
    else:
        blocks += _wording_blocks(entry, labels, english) + aliases + _use_blocks(entry, labels, total)
        if keywords:
            blocks += [labels.keywords, *keywords]
    for part in entry.unused:
        # Only what was written: the entry above already has the taxonomy's explanation if one is missing.
        blocks += [f"#### {part.heading}", *_wording_blocks(part, labels, english=False)]
    return blocks


def render_glossary(
    annotations: dict[str, Any],
    cards: Sequence[HudCard],
    entries: Sequence[GlossaryEntry],
    videos: Sequence[str],
) -> str:
    labels = _labels(annotations)
    blocks = [
        _heading(labels.glossary_title, annotations),
        labels.glossary_intro.format(video_note=_video_note(videos, labels)),
        labels.glossary_stats.format(terms=len(entries), shots=len(cards), language=_language(annotations)),
    ]
    for category, group in groupby(entries, key=lambda e: e.term and e.term.category):
        if category is None:
            blocks += [f"## {labels.unlisted_heading}", labels.unlisted_note]
        else:
            blocks.append(f"## {_text(labels.sections.get(category, category))}")
        for entry in group:
            blocks += _entry_blocks(entry, labels, len(cards), _base_language(annotations) == "en")
    return "\n\n".join(blocks) + "\n"


def _sequence_line(card: HudCard) -> str:
    """One line of the shot list. It is prompt text for a video model, so it is English in every language."""
    start, end = _timecodes(card)
    pace = ", fast cut" if is_fast_cut(card) else ""
    return f"Shot {card.number} ({start}-{end}, {card.shown_duration}s{pace}): {card.prompt_keywords}"


def _tag_text(term: HudTerm) -> str:
    """The tag named as on the HUD's term line, without the meaning: `로우 앵글(Low Angle)`."""
    return _text(dataclasses.replace(term, meaning="").text)


def render_prompts(annotations: dict[str, Any], cards: Sequence[HudCard], videos: Sequence[str]) -> str:
    labels = _labels(annotations)
    fast_cuts = sum(map(is_fast_cut, cards))
    blocks = [
        _heading(labels.prompts_title, annotations),
        labels.prompts_intro.format(video_note=_video_note(videos, labels)),
        labels.prompts_stats.format(shots=len(cards), fast_cuts=fast_cuts, language=_language(annotations)),
    ]
    if fast_cuts:
        blocks.append(labels.fast_cut_tip.format(limit=FAST_CUT_SECONDS))
    for card in cards:
        start, end = _timecodes(card)
        heading = labels.shot_heading.format(number=card.number, start=start, end=end, duration=card.shown_duration)
        blocks += [
            f"## {heading}{labels.fast_cut_mark if is_fast_cut(card) else ''}",
            labels.tags.format(tags=" · ".join(map(_tag_text, card.terms))),
            labels.explanation.format(text=_text(card.explanation)),
            _code_block(card.prompt_keywords),
        ]
    blocks += [
        f"## {labels.sequence_title}",
        labels.sequence_note,
        _code_block("\n".join(map(_sequence_line, cards))),
    ]
    return "\n\n".join(blocks) + "\n"


def _write(path: Path, text: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Bytes, so Windows keeps LF; "replace", because a title may carry half of a split emoji.
        path.write_bytes(text.encode("utf-8", "replace"))
    except OSError as exc:
        raise ShotnoteError(f"cannot write {path}: {exc.strerror or exc}") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Write glossary.md (the technique terms this video uses) and prompts.md "
        "(an AI video prompt per shot) from annotations.json."
    )
    parser.add_argument("annotations", type=Path, help="annotations.json to export")
    parser.add_argument("-o", "--outdir", type=Path, help="folder to write into (default: the one holding ANNOTATIONS)")
    parser.add_argument("--taxonomy", metavar="MD", help="taxonomy file with terms and definitions (default: the bundled one)")
    args = parser.parse_args(argv)
    outdir: Path = args.outdir or args.annotations.parent

    try:
        annotations = load_json(args.annotations)
        taxonomy = load_taxonomy(args.taxonomy)
        errors, _ = validate_annotations(annotations, taxonomy=taxonomy)
        if errors:
            for message in errors:
                print(f"error: {message}")
            print(f"INVALID: {_count(len(errors), 'error')} in {args.annotations}; nothing was written")
            return EXIT_INVALID

        cards = build_cards(annotations, taxonomy)
        entries, unused = collect_entries(cards, annotations.get("glossary") or {}, taxonomy)
        videos = [name for name in OUTPUT_NAMES.values() if (args.annotations.parent / name).is_file()]
        glossary_path, prompts_path = outdir / GLOSSARY_NAME, outdir / PROMPTS_NAME
        _write(glossary_path, render_glossary(annotations, cards, entries, videos))
        _write(prompts_path, render_prompts(annotations, cards, videos))
    except ShotnoteError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    printed = [part for entry in entries for part in entry.parts or [entry]]
    undefined = [e.tag for e in printed if not e.wordings and not (e.term and e.term.explanation)]
    print(f"Wrote {glossary_path}: {_count(len(entries), 'term')}, {len(undefined)} without a definition")
    print(f"Wrote {prompts_path}: {_count(len(cards), 'shot')}, {_count(sum(map(is_fast_cut, cards)), 'fast cut')}")
    if undefined:
        print(f"No definition for: {', '.join(undefined)}. Define each one under 'glossary' in {args.annotations.name}.")
    english = [e.tag for e in printed if not e.wordings and e.term and e.term.explanation]
    if english and _base_language(annotations) != "en":
        print(f"English definition used, no {_language(annotations)} entry in 'glossary': {', '.join(english)}")
    if unused:
        print(f"Left out of {GLOSSARY_NAME}, no shot is tagged with: {', '.join(unused)}")
    print(f"Output folder: {outdir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
