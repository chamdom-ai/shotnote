#!/usr/bin/env python3
"""Check annotations.json (and optionally shots.json) against the shotnote data formats.

    validate_annotations.py annotations.json [--shots shots.json] [--allow-partial]

Exit status: 0 valid, 1 errors found, 2 a file could not be read.
The formats are specified in ../references/data-formats.md.
"""

from __future__ import annotations

import argparse
import functools
import json
import math
import re
import sys
import unicodedata
from typing import Any, Callable

from _common import (
    EXIT_INVALID,
    EXIT_USAGE,
    EXPLANATION_MAX_COLUMNS,
    PROMPT_MAX_CHARS,
    TAG_MAX_CHARS,
    TERM_LINE_COLUMNS,
    TERM_MEANING_MAX_COLUMNS,
    TERM_NAME_MAX_COLUMNS,
    ShotnoteError,
    Taxonomy,
    display_width,
    glossary_fields,
    load_json,
    load_taxonomy,
    normalize_term,
)
from hud import TERM_SEPARATOR, resolve_terms
from study import FREEZE_SECONDS_MAX, SLOW_FACTOR_MIN, STUDY_MODES, plan_study, reading_seconds

SCHEMA_VERSION = 1
SOURCE_MODES = ("standalone", "reav", "rea-video")

TAGS_MIN, TAGS_MAX = 2, 3
EXPLANATION_WRAP_COLUMNS = 110
DEFINITION_COLUMNS = 200
TIME_TOLERANCE = 0.05  # seconds an annotation may drift from shots.json
OVERLAP_TOLERANCE = 0.001
DURATION_TOLERANCE = 0.002
READ_SHARE = 0.85  # of its reading time a shot may be on screen for without a warning
_FLOAT_ERROR = 1e-9  # 1.05 - 1.0 is a hair over 0.05; a difference of exactly one tolerance passes
_PARTIAL_NAMES = 5  # how many unexplained tags to name while the annotations are still being written

_TAG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 \-/'.&+()]*")
_LANGUAGE_RE = re.compile(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*")
_ANNOTATION_KEYS = {"schema_version", "language", "title", "shots", "glossary"}
_ANNOTATION_SHOT_KEYS = {
    "shot_id", "start", "end", "tags", "explanation", "prompt_keywords",
    "study_mode", "slow_factor", "freeze_duration", "freeze_at",
}


def _inside_shot(seconds: float, shot: dict[str, Any]) -> bool:
    start, end = shot.get("start"), shot.get("end")
    return not (_is_number(start) and _is_number(end)) or start <= seconds < end


_STUDY_FIELDS = (  # field, the study_modes it goes with, whether a number is in range for the shot, what to write
    ("slow_factor", ("slow",), lambda speed, shot: SLOW_FACTOR_MIN <= speed < 1,
     f"a playback speed from {SLOW_FACTOR_MIN:g} up to but not including 1"),
    ("freeze_duration", ("freeze", "slow"), lambda seconds, shot: 0 < seconds <= FREEZE_SECONDS_MAX,
     f"seconds above 0 and up to {FREEZE_SECONDS_MAX:g}"),
    ("freeze_at", ("freeze", "slow"), _inside_shot,
     "a time inside the shot in seconds, from its start up to but not including its end"),
)
_GLOSSARY_KEYS = ("name", "meaning", "definition")
_GLOSSARY_MAX_COLUMNS = {"name": TERM_NAME_MAX_COLUMNS, "meaning": TERM_MEANING_MAX_COLUMNS}
_TITLE_CASE_MINOR = {"a", "an", "and", "at", "by", "for", "from", "in", "into", "of", "on", "or", "the", "to", "vs", "with"}

# Scripts a language's text is expected to contain, for a cheap "wrong language" warning.
_LANGUAGE_SCRIPTS = {
    "ko": ("HANGUL",),
    "ja": ("HIRAGANA", "KATAKANA", "CJK"),
    "zh": ("CJK",),
}
_CJK_SCRIPTS = ("HANGUL", "HIRAGANA", "KATAKANA", "CJK")


_Place = Callable[..., str]  # shot_field() for one entry: takes the field, returns the full name
_Span = tuple[_Place, float, float]  # an entry whose times are valid, with its start and end


def shot_field(index: int, shot_id: int | None, field: str = "") -> str:
    """How messages name a field of a shot: 'shot 81 (shots[80].tags)'.

    The HUD and the stills show shot_id, while the JSON path counts from 0. Without a usable
    shot_id (None) the name is the path alone.
    """
    path = f"shots[{index}]{field}"
    return path if shot_id is None else f"shot {shot_id} ({path})"


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an integer too large for a float
        return False


def _is_title_case(tag: str) -> bool:
    first, *rest = re.findall(r"[A-Za-z0-9']+", tag)
    return not first[0].islower() and all(not w[0].islower() or w in _TITLE_CASE_MINOR for w in rest)


def _term_key(tag: str, taxonomy: Taxonomy | None) -> str:
    """One key for every spelling of a term, and for its aliases when the taxonomy lists it."""
    term = taxonomy.lookup(tag) if taxonomy is not None else None
    return normalize_term(term.name if term else tag)


def _has_script(text: str, scripts: tuple[str, ...]) -> bool:
    return any(unicodedata.name(ch, "").startswith(scripts) for ch in text)


def _check_one_line(text: str, at: str, errors: list[str]) -> None:
    lines = f"{text}.".splitlines()  # the "." exposes a line break at the very end
    if len(lines) > 1:
        errors.append(f"{at}: must be a single line")
    control = sorted({f"U+{ord(ch):04X}" for ch in "".join(lines) if unicodedata.category(ch) in ("Cc", "Cs")})
    if control:
        errors.append(f"{at}: remove the control character(s) {', '.join(control)}")


def _check_times(shot: dict[str, Any], place: _Place, errors: list[str]) -> tuple[float, float] | None:
    start, end = shot.get("start"), shot.get("end")
    ok = True
    for name, value in (("start", start), ("end", end)):
        if not _is_number(value):
            errors.append(f"{place('.' + name)}: expected a number of seconds, got {value!r}")
            ok = False
    if not ok:
        return None
    if start < 0:
        errors.append(f"{place('.start')}: must be 0 or more, got {start}")
        ok = False
    if end <= start:
        errors.append(f"{place('.end')}: must be greater than start ({start}), got {end}")
        ok = False
    return (float(start), float(end)) if ok else None


def _overlaps(start: float, earlier_end: float) -> bool:
    return start < earlier_end - OVERLAP_TOLERANCE - _FLOAT_ERROR


def _check_order(spans: list[_Span], errors: list[str]) -> None:
    for (_, _, prev_end), (place, start, _) in zip(spans, spans[1:]):
        if _overlaps(start, prev_end):
            errors.append(
                f"{place('.start')}: {start} is before the previous shot ends ({prev_end}); "
                "shots must be ordered by start and must not overlap"
            )


def _check_overlaps(spans: list[_Span], errors: list[str]) -> None:
    """Like _check_order, for shots that may be listed in any order."""
    latest: _Span | None = None  # the span reaching furthest so far
    for span in sorted(spans, key=lambda s: s[1:]):
        place, start, end = span
        if latest and _overlaps(start, latest[2]):
            errors.append(f"{place()}: {start}-{end} overlaps {latest[0]()}, which runs {latest[1]}-{latest[2]}")
        if latest is None or end > latest[2]:
            latest = span


def _check_schema_version(doc: dict[str, Any], errors: list[str]) -> None:
    version = doc.get("schema_version")
    if not _is_int(version) or version != SCHEMA_VERSION:
        errors.append(f"schema_version: expected {SCHEMA_VERSION}, got {version!r}")


def validate_shots(doc: Any) -> tuple[list[str], list[str]]:
    """Validate a shots.json document. Returns (errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(doc, dict):
        return [f"shots.json: expected an object at the top level, got {type(doc).__name__}"], warnings

    _check_schema_version(doc, errors)

    source = doc.get("source")
    if not isinstance(source, dict):
        errors.append("source: expected an object with 'mode' and 'video'")
    else:
        if source.get("mode") not in SOURCE_MODES:
            errors.append(f"source.mode: expected one of {', '.join(SOURCE_MODES)}, got {source.get('mode')!r}")
        for key in ("video", "url", "import_path"):
            if source.get(key) is not None and not isinstance(source[key], str):
                errors.append(f"source.{key}: expected a string or null, got {source[key]!r}")

    video = doc.get("video")
    duration = None
    if not isinstance(video, dict):
        errors.append("video: expected an object with duration, width, height, fps, has_audio")
    else:
        for key in ("duration", "width", "height", "fps"):
            value = video.get(key)
            if value is not None and not (_is_number(value) and value > 0):
                errors.append(f"video.{key}: expected a positive number or null, got {value!r}")
        if video.get("has_audio") is not None and not isinstance(video["has_audio"], bool):
            errors.append(f"video.has_audio: expected true, false or null, got {video['has_audio']!r}")
        if _is_number(video.get("duration")) and video["duration"] > 0:
            duration = float(video["duration"])
        elif video.get("duration") is None and isinstance(source, dict) and (
            source.get("mode") == "standalone" or source.get("video") is not None
        ):
            errors.append("video.duration: null is only for an imported analysis that came without a video file")

    if "detection" in doc and not isinstance(doc["detection"], dict):
        errors.append("detection: expected an object")

    shots = doc.get("shots")
    if not isinstance(shots, list) or not shots:
        errors.append("shots: expected a non-empty array")
        return errors, warnings

    spans: list[_Span] = []
    for index, shot in enumerate(shots):
        if not isinstance(shot, dict):
            errors.append(f"{shot_field(index, None)}: expected an object, got {type(shot).__name__}")
            continue
        shot_id = shot.get("shot_id")
        numbered = _is_int(shot_id) and shot_id == index + 1
        place = functools.partial(shot_field, index, shot_id if numbered else None)
        if not numbered:
            errors.append(f"{place('.shot_id')}: expected {index + 1} (ids count up from 1), got {shot_id!r}")
        times = _check_times(shot, place, errors)
        if times:
            start, end = times
            spans.append((place, start, end))
            if (
                not _is_number(shot.get("duration"))
                or abs(shot["duration"] - (end - start)) > DURATION_TOLERANCE + _FLOAT_ERROR
            ):
                errors.append(f"{place('.duration')}: expected end - start = {round(end - start, 3)}, got {shot.get('duration')!r}")
            if duration is not None and end > duration + TIME_TOLERANCE + _FLOAT_ERROR:
                errors.append(f"{place('.end')}: {end} is past the end of the video ({duration})")
        for key in ("keyframe", "strip"):
            if shot.get(key) is not None and not isinstance(shot[key], str):
                errors.append(f"{place('.' + key)}: expected a path string or null, got {shot[key]!r}")
        if "keyframe" not in shot:
            errors.append(f"{place('.keyframe')}: missing (use null when there is no image)")
        hints = shot.get("hints", {})
        if not isinstance(hints, dict):
            errors.append(f"{place('.hints')}: expected an object, got {type(hints).__name__}")
        else:
            for label, text in hints.items():
                if not isinstance(text, str):
                    errors.append(f"{place(f'.hints[{label!r}]')}: expected a string, got {text!r}")
    _check_order(spans, errors)
    return errors, warnings


def _check_tags(
    tags: Any, place: _Place, taxonomy: Taxonomy | None, defined: set[str], errors: list[str], warnings: list[str]
) -> None:
    """defined: the _term_key of every glossary entry that says what its term is."""
    if not isinstance(tags, list):
        errors.append(f"{place('.tags')}: expected an array of {TAGS_MIN} or {TAGS_MAX} strings, got {tags!r}")
        return
    if not TAGS_MIN <= len(tags) <= TAGS_MAX:
        errors.append(f"{place('.tags')}: expected {TAGS_MIN} or {TAGS_MAX} tags, got {len(tags)}")
    seen: dict[str, str] = {}
    for position, tag in enumerate(tags):
        at = place(f".tags[{position}]")
        if not isinstance(tag, str) or not tag.strip():
            errors.append(f"{at}: expected a non-empty string, got {tag!r}")
            continue
        if tag != tag.strip() or not _TAG_RE.fullmatch(tag):
            errors.append(
                f"{at}: {tag!r} is not a standard English term "
                "(ASCII letters, digits, spaces and -/'.&+() only, starting with a letter or digit)"
            )
            continue
        if len(tag) > TAG_MAX_CHARS:
            errors.append(f"{at}: {tag!r} is {len(tag)} characters, the limit is {TAG_MAX_CHARS}")
        key = _term_key(tag, taxonomy)
        if key in seen:
            alias = normalize_term(tag) != normalize_term(seen[key])
            errors.append(f"{at}: {tag!r} repeats {seen[key]!r}" + (", another name for the same term" if alias else ""))
        seen.setdefault(key, tag)
        term = taxonomy.lookup(tag) if taxonomy is not None else None
        if taxonomy is not None and term is None and key not in defined:
            warnings.append(
                f"{at}: {tag!r} is not in the taxonomy; add it to 'glossary' with a 'meaning', "
                "which the HUD and glossary.md show"
            )
        if not _is_title_case(tag) and not (term and tag in (term.name, *term.aliases)):
            warnings.append(f"{at}: {tag!r} is not in Title Case" + (f"; write {term.name!r}" if term else ""))


def _check_script(text: str, at: str, language: str, warnings: list[str]) -> None:
    """Whether the text can be in the guide's language, going by its letters."""
    base = language.split("-")[0].lower()
    expected = _LANGUAGE_SCRIPTS.get(base)
    if expected and not _has_script(text, expected):
        warnings.append(f"{at}: language is {language!r} but the text has no {'/'.join(expected).title()} characters")
    elif base == "en" and _has_script(text, _CJK_SCRIPTS):
        warnings.append(f"{at}: language is 'en' but the text has CJK characters; set 'language' to match")


def _check_explanation(text: Any, place: _Place, language: str, errors: list[str], warnings: list[str]) -> None:
    at = place(".explanation")
    if not isinstance(text, str) or not text.strip():
        errors.append(f"{at}: expected one sentence, got {text!r}")
        return
    _check_one_line(text, at, errors)
    columns = display_width(text)
    if columns > EXPLANATION_MAX_COLUMNS:
        errors.append(f"{at}: {columns} display columns, the limit is {EXPLANATION_MAX_COLUMNS} (a CJK character counts as 2)")
    elif columns > EXPLANATION_WRAP_COLUMNS:
        warnings.append(f"{at}: {columns} display columns; over {EXPLANATION_WRAP_COLUMNS} the HUD can take a third line")
    _check_script(text, at, language, warnings)


def _check_prompt(text: Any, place: _Place, errors: list[str]) -> None:
    at = place(".prompt_keywords")
    if isinstance(text, list):
        errors.append(f"{at}: expected one comma-separated string, got an array; join the items with ', '")
        return
    if not isinstance(text, str) or not text.strip():
        errors.append(f"{at}: expected a comma-separated English string, got {text!r}")
        return
    if "\n" in text or "\r" in text:
        errors.append(f"{at}: must be a single line")
    bad = "".join(dict.fromkeys(ch for ch in text if not " " <= ch <= "~" and ch not in "\r\n"))[:12]
    if bad:
        errors.append(f"{at}: must be English (printable ASCII) so it pastes into any video model; found {bad!r}")
    if len(text) > PROMPT_MAX_CHARS:
        errors.append(f"{at}: {len(text)} characters, the limit is {PROMPT_MAX_CHARS}")


def _check_study(shot: dict[str, Any], place: _Place, errors: list[str]) -> None:
    """The optional fields that say how study.mp4 treats the shot."""
    mode = shot.get("study_mode")
    known = "study_mode" not in shot or mode in STUDY_MODES
    if not known:
        errors.append(f"{place('.study_mode')}: expected one of {', '.join(STUDY_MODES)}, got {mode!r}")
    for field, owners, in_range, expected in _STUDY_FIELDS:
        if field not in shot:
            continue
        value = shot[field]
        if known and mode not in owners:
            wanted = " or ".join(f'"{owner}"' for owner in owners)
            stated = f"study_mode is {mode!r}" if mode else "the shot has no study_mode"
            errors.append(f'{place("." + field)}: only goes with "study_mode": {wanted}, but {stated}')
        elif not _is_number(value) or not in_range(value, shot):
            errors.append(f"{place('.' + field)}: expected {expected}, got {value!r}")


def _check_reading_time(doc: dict[str, Any], taxonomy: Taxonomy | None, warnings: list[str]) -> None:
    """Shots the study video takes off the screen before their text is read. `doc` has no errors."""
    needed = reading_seconds(doc, taxonomy)
    steps = plan_study(doc["shots"], taxonomy, read_seconds=needed)
    for index, shot in enumerate(doc["shots"]):
        shot_id = shot["shot_id"]
        step = steps[shot_id]
        if step.mode == "normal":
            field, remedy = ".study_mode", "use 'freeze' or 'slow' (the hold is then sized by itself)"
        elif "freeze_duration" in shot:
            field = ".freeze_duration"
            remedy = "leave freeze_duration out (the hold is then sized by itself) or raise it"
        else:
            continue
        shown = step.shown_seconds(shot["end"] - shot["start"])
        if round(shown, 3) < round(READ_SHARE * needed[shot_id], 3):
            warnings.append(
                f"{shot_field(index, shot_id, field)}: on screen for {shown:.1f} s in the study video, but its text "
                f"takes about {needed[shot_id]:.1f} s to read; {remedy}, or shorten the text"
            )


def _check_glossary_text(
    key: str, text: str, at: str, language: str, errors: list[str], warnings: list[str]
) -> None:
    if not text.strip():
        errors.append(f"{at}: expected one line of text, got {text!r}; leave it out when there is nothing to say")
        return
    _check_one_line(text, at, errors)
    columns = display_width(text.strip())
    limit = _GLOSSARY_MAX_COLUMNS.get(key)
    if limit is not None and columns > limit:
        errors.append(f"{at}: {columns} display columns, the limit is {limit} (a CJK character counts as 2)")
    elif key == "definition" and columns > DEFINITION_COLUMNS:
        warnings.append(f"{at}: {columns} display columns; keep a definition to {DEFINITION_COLUMNS}")
    if key != "name":  # a language may well call a term by its English name
        _check_script(text, at, language, warnings)


def _check_glossary_entry(value: Any, at: str, language: str, errors: list[str], warnings: list[str]) -> None:
    if isinstance(value, str):
        _check_glossary_text("definition", value, at, language, errors, warnings)
        return
    if not isinstance(value, dict):
        errors.append(f"{at}: expected an object with {', '.join(_GLOSSARY_KEYS)}, or a one-line definition, got {value!r}")
        return
    for key, text in value.items():
        if key not in _GLOSSARY_KEYS:
            errors.append(f"{at}.{key}: unknown field; an entry has only {', '.join(_GLOSSARY_KEYS)}")
        elif not isinstance(text, str):
            errors.append(f"{at}.{key}: expected one line of text, got {text!r}")
        else:
            _check_glossary_text(key, text, f"{at}.{key}", language, errors, warnings)
    if not value.keys() & {"meaning", "definition"}:
        errors.append(f"{at}: needs a 'meaning' or a 'definition'")


def validate_annotations(
    doc: Any,
    shots_doc: Any = None,
    *,
    taxonomy: Taxonomy | None = None,
    allow_partial: bool = False,
) -> tuple[list[str], list[str]]:
    """Validate an annotations.json document. Returns (errors, warnings).

    shots_doc: a shots.json document the annotations must line up with (assumed already valid).
    taxonomy:  the one the guide is rendered with. It tells which tags are standard, which names
               mean the same term, and what an English guide says about a term without an entry.
    allow_partial: the annotations are still being written, or skip shots on purpose.
    """
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(doc, dict):
        return [f"annotations.json: expected an object at the top level, got {type(doc).__name__}"], warnings

    _check_schema_version(doc, errors)
    for key in sorted(set(doc) - _ANNOTATION_KEYS):
        warnings.append(f"{key}: unknown field, ignored")

    language = doc.get("language", "en")
    if not isinstance(language, str) or not _LANGUAGE_RE.fullmatch(language):
        errors.append(f"language: expected a BCP 47 tag such as 'en' or 'ko', got {language!r}")
        language = "en"
    if "title" in doc and not isinstance(doc["title"], str):
        errors.append(f"title: expected a string, got {doc['title']!r}")

    shots = doc.get("shots")
    if not isinstance(shots, list) or not shots:
        errors.append("shots: expected a non-empty array with one entry per shot")
        return errors, warnings

    reference: dict[int, dict[str, Any]] = {}
    if isinstance(shots_doc, dict):
        reference = {s["shot_id"]: s for s in shots_doc.get("shots", []) if isinstance(s, dict) and "shot_id" in s}

    given = doc.get("glossary")
    glossary: dict[str, Any] = given if isinstance(given, dict) else {}
    defined = set()
    for term, value in glossary.items():
        fields = glossary_fields(value)
        if fields["meaning"] or fields["definition"]:
            defined.add(_term_key(term, taxonomy))

    spans: list[_Span] = []
    tagged: list[tuple[_Place, list[str]]] = []  # the usable tags of each shot
    seen_ids: set[int] = set()
    for index, shot in enumerate(shots):
        if not isinstance(shot, dict):
            errors.append(f"{shot_field(index, None)}: expected an object, got {type(shot).__name__}")
            continue
        shot_id = shot.get("shot_id")
        if not _is_int(shot_id) or shot_id < 1:
            shot_id = None
        place = functools.partial(shot_field, index, shot_id)
        for key in sorted(set(shot) - _ANNOTATION_SHOT_KEYS):
            warnings.append(f"{place('.' + key)}: unknown field, ignored")

        if shot_id is None:
            errors.append(f"{place('.shot_id')}: expected a positive integer, got {shot.get('shot_id')!r}")
        elif shot_id in seen_ids:
            errors.append(f"{place('.shot_id')}: {shot_id} is annotated more than once")
        else:
            seen_ids.add(shot_id)

        times = _check_times(shot, place, errors)
        if times:
            spans.append((place, *times))
        if shot_id is not None and shots_doc is not None:
            ref = reference.get(shot_id)
            if ref is None:
                errors.append(f"{place('.shot_id')}: {shot_id} is not a shot in shots.json")
            elif times and max(abs(times[0] - ref["start"]), abs(times[1] - ref["end"])) > TIME_TOLERANCE + _FLOAT_ERROR:
                errors.append(
                    f"{place()}: start/end {times[0]}-{times[1]} differ from shots.json "
                    f"({ref['start']}-{ref['end']}); copy them from shot {shot_id}"
                )

        _check_tags(shot.get("tags"), place, taxonomy, defined, errors, warnings)
        if isinstance(shot.get("tags"), list):
            tagged.append((place, [tag for tag in shot["tags"] if isinstance(tag, str) and _TAG_RE.fullmatch(tag)]))
        _check_explanation(shot.get("explanation"), place, language, errors, warnings)
        _check_prompt(shot.get("prompt_keywords"), place, errors)
        _check_study(shot, place, errors)

    _check_overlaps(spans, errors)

    if shots_doc is not None and not allow_partial:
        missing = sorted(set(reference) - seen_ids)
        if missing:
            listed = ", ".join(map(str, missing[:12])) + (" …" if len(missing) > 12 else "")
            errors.append(f"shots: no annotation for shot(s) {listed}; annotate every shot or pass --allow-partial")

    if given is not None and not isinstance(given, dict):
        errors.append(f"glossary: expected an object mapping tag to definition, got {type(given).__name__}")
        return errors, warnings
    used = {_term_key(tag, taxonomy) for _, tags in tagged for tag in tags}
    for term, value in glossary.items():
        at = f"glossary[{term!r}]"
        _check_glossary_entry(value, at, language, errors, warnings)
        if _term_key(term, taxonomy) not in used:
            warnings.append(f"{at}: no shot uses this tag")

    terms = resolve_terms(
        {"language": language, "glossary": glossary, "shots": [{"tags": tags} for _, tags in tagged]}, taxonomy
    )
    for place, tags in tagged:
        columns = display_width(TERM_SEPARATOR.join(terms[tag].text for tag in tags))
        if columns > TERM_LINE_COLUMNS:
            warnings.append(
                f"{place('.tags')}: the term line is {columns} display columns; over {TERM_LINE_COLUMNS} the HUD "
                "shrinks it and may leave out the last term, so give a term a shorter 'meaning' in 'glossary'"
                + (" or drop the third tag" if len(tags) > 2 else "")
            )

    bare = [tag for tag, term in terms.items() if not term.meaning]
    if bare and allow_partial:
        more = len(bare) - _PARTIAL_NAMES
        names = ", ".join(bare[:_PARTIAL_NAMES]) + (f" … and {more} more" if more > 0 else "")
        warnings.append(f"glossary: {len(bare)} tag(s) have no {language!r} meaning yet: {names}")
    elif bare:
        warnings.append(
            f"glossary: no {language!r} meaning for {', '.join(bare)}; "
            "give each tag its own 'meaning', or the HUD shows its name alone"
        )
    if not errors:
        _check_reading_time(doc, taxonomy, warnings)
    return errors, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("annotations", help="annotations.json to check")
    parser.add_argument("--shots", metavar="SHOTS_JSON", help="shots.json the annotations must line up with (also validated)")
    parser.add_argument("--taxonomy", metavar="MD", help="taxonomy file to check tags against (default: the bundled one)")
    parser.add_argument("--allow-partial", action="store_true", help="accept annotations that skip some shots")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)

    try:
        doc = load_json(args.annotations)
        shots_doc = load_json(args.shots) if args.shots is not None else None
        taxonomy = load_taxonomy(args.taxonomy)
    except ShotnoteError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    errors: list[str] = []
    warnings: list[str] = []
    if args.shots is not None:
        shot_errors, shot_warnings = validate_shots(shots_doc)
        errors += [f"{args.shots}: {e}" for e in shot_errors]
        warnings += [f"{args.shots}: {w}" for w in shot_warnings]
        if shot_errors:
            shots_doc = None  # do not cross-check against a broken file
    annotation_errors, annotation_warnings = validate_annotations(
        doc, shots_doc, taxonomy=taxonomy, allow_partial=args.allow_partial
    )
    errors += annotation_errors
    warnings += annotation_warnings

    if args.json:
        print(json.dumps({"valid": not errors, "errors": errors, "warnings": warnings}, indent=2))
    else:
        for message in warnings:
            print(f"warning: {message}")
        for message in errors:
            print(f"error: {message}")
        count = len(doc["shots"]) if isinstance(doc, dict) and isinstance(doc.get("shots"), list) else 0
        if errors:
            print(f"INVALID: {len(errors)} error(s), {len(warnings)} warning(s) in {args.annotations}")
        else:
            print(f"OK: {count} shot(s) annotated, {len(warnings)} warning(s) in {args.annotations}")
    return EXIT_INVALID if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
