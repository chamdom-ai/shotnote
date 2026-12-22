"""Reader for rea-video breakdowns (https://github.com/JuneYaooo/rea-video) and other VIDEO.md packages.

Shot times and notes come from the first of these that covers every shot:

    breakdown.json              shots[] with start and end to the millisecond and every reading of the shot
    video/shots/*.md            one file per shot: `time: [start, end]` in the front matter, notes in the body
      + video/timeline.md       one `#07 16.2-18.5 | key value | ...` line per shot (or video/timeline/*.md)
    VIDEO.md                    a shot list written straight into the entry file
    report.md, report_*.md      the report for people: "#7 00:16.200–00:18.467" headings, or the shot table

The VIDEO.md front matter gives the source's name, URL and duration and the number of shots.
rea-video writes in Chinese by default, or in English.
Format: https://github.com/videomd/videomd/blob/main/docs/spec.md (version 1).
"""

from __future__ import annotations

import errno
import json
import math
import os
import re
import stat
import unicodedata
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable

from _common import ShotnoteError, load_json

NAME = "rea-video"

ENTRY = "VIDEO.md"
BREAKDOWN = "breakdown.json"

# Timeline lines and the report's shot table round to 0.1 s, so neighbours can seem to overlap or leave a gap.
_ROUNDING = 0.11
_MAX_HINT_CHARS = 280
_MAX_NESTING = 40
_MAX_LINKS = 40
_OUTSIDE = "it is outside the analysis folder"

# Network shares, Windows device paths and URLs, then every other path that does not start from the folder.
_REMOTE = re.compile(r"[/\\][/\\?]|[A-Za-z][A-Za-z0-9+.-]+:[/\\]")
_ROOTED = re.compile(r"[/\\]|[A-Za-z]:")

# ffmpeg goes by content, not by name: a text file called 01.png can be a playlist of files elsewhere.
_PICTURE_START = re.compile(rb"\xff\xd8\xff|\x89PNG\r\n\x1a\n|RIFF.{4}WEBP", re.DOTALL)
# It also takes a picture called a%d.png for a series and opens a0.png or a1.png instead.
_SERIES_NAME = re.compile(r"%\d*d")

Row = dict[str, Any]  # "start", "end" (seconds or None), "stills" (paths in the package), "hints"
Shots = dict[int, Row]

_TIME = r"(?:\d+:)?\d+:\d+(?:[.,]\d+)?|\d+\s*(?:分钟?|min|m)(?:\s*\d+(?:\.\d+)?)?|\d+(?:\.\d+)?"
_UNIT = r"(?:\s*(?:(?:seconds|secs?|s)\b|秒))?"
_RANGE = rf"(?P<start>{_TIME}){_UNIT}\s*(?:-->|[-–—−~～〜→至到]|to\b)\s*(?P<end>{_TIME}){_UNIT}"
_SHOT_WORD = r"(?:shot|镜头|鏡頭|分镜|ショット|샷|숏|컷)"
_SHOT_LINE = re.compile(
    rf"[\s>#*_-]{{0,12}}(?:<[^>]*>\s*)*(?:#|{_SHOT_WORD}\s*#?|第)\s*(?P<number>\d{{1,6}})(?!\d)[^\d|]{{1,12}}?{_RANGE}(?P<rest>.*)",
    re.IGNORECASE,
)
_SHOT_CELL = re.compile(rf"(?:#|{_SHOT_WORD})?\s*#?(\d{{1,6}})", re.IGNORECASE)
_RANGE_CELL = re.compile(_RANGE, re.IGNORECASE)
_CLOCK_CELL = re.compile(r"(?P<start>(?:\d+:)?\d+:\d+(?:\.\d+)?)(?:\s*·\s*(?P<length>\d+(?:\.\d+)?)\s*(?:s|秒))?")
_LENGTH_CELL = re.compile(r"(\d+(?:\.\d+)?)\s*(?:s|秒)")
_LABELLED_LINE = re.compile(r"\s*[-*]\s+([^:：]{1,60})[:：]\s*(.+)")
_IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")
_YAML_ITEM = re.compile(r"-(?:\s|$)")
_YAML_PAIR = re.compile(r"""("[^"]*"|'[^']*'|[^\s\[\]{},"'][^:]*?)\s*:(?:\s+(.*))?""")
_YAML_FLOW_TOKEN = re.compile(
    r"""\s*("(?:\\.|[^"\\])*"|'(?:''|[^'])*'|[\[\]{},]|:(?=\s|$)|(?:[^\[\]{},:]|:(?!\s|$))+)"""
)

# Hint names by timeline key (spec section 7), report column, and label or heading in a shot file.
_LABELS = {
    "story": "story", "what it says": "story", "在讲什么": "story",
    "seen": "description", "picture": "description", "画面": "description",
    "act": "acting", "acting": "acting", "表演": "acting",
    "layers": "layers",
    "camera": "camera", "运镜": "camera",
    "camera / lighting": "framing_and_light", "拍法/打光": "framing_and_light",
    "framing / light": "framing_and_light", "构图/光影": "framing_and_light",
    "transition": "transition",
    "overlay": "overlays", "overlays": "overlays", "叠加层": "overlays",
    "text track": "on_screen_text", "文字轨": "on_screen_text",
    "made": "likely_made_with", "made with": "likely_made_with", "制作方式": "likely_made_with",
    "material": "likely_source", "素材来源": "likely_source",
    "full video prompt": "video_prompt", "video prompt": "video_prompt",
    "完整视频提示词": "video_prompt", "视频提示词": "video_prompt",
    "first-frame image prompt": "image_prompt", "首帧生图提示词": "image_prompt", "首帧图像提示词": "image_prompt",
    "flag": "needs_check",
}
# Answers that say a question does not apply to the shot.
_NOTHING = {"", "—", "-", "none", "n/a", "unknown", "normal", "not applicable", "无", "不适用", "无法判断", "正常"}


def detect(folder: Path) -> bool:
    analysis = _Folder(folder)
    if analysis.file(ENTRY):
        return True
    # A partly copied folder: rea-video writes its schema name first, and its report links shots/shot_001*.jpg.
    return '"rea_video.' in analysis.text(BREAKDOWN, 200) or any(
        re.search(r"\brea-video\b|\bshots/shot_001[_.]", analysis.text(name), re.IGNORECASE)
        for name in _reports(analysis)
    )


def convert(folder: Path) -> dict[str, Any]:
    analysis = _Folder(folder)
    card, overview = _front_matter(analysis.text(ENTRY))
    breakdown, breakdown_problem = _breakdown(analysis)
    source, raw_source = _dict(card.get("source")), _dict(breakdown.get("source"))
    duration = _seconds(raw_source.get("duration")) or _seconds(source.get("duration")) or None
    announced = card.get("shots") if isinstance(card.get("shots"), int) else 0

    def from_breakdown() -> Shots:
        if breakdown_problem:
            raise ShotnoteError(breakdown_problem)
        return _shots_from_breakdown(breakdown)

    readers: list[tuple[str, Callable[[], Shots]]] = [
        (BREAKDOWN, from_breakdown),
        ("video/shots/*.md, video/timeline.md", lambda: _shots_from_package(analysis)),
        (ENTRY, lambda: _shots_from_text(overview)),
        *((name, lambda name=name: _shots_from_text(analysis.text(name))) for name in _reports(analysis)),
    ]
    problems = []
    for name, read in readers:
        try:
            shots = _timeline(read(), duration, announced)
            break
        except ShotnoteError as exc:
            problems.append(f"  {name}: {exc}")
    else:
        analysis.warn()
        raise ShotnoteError(
            f"{analysis.path} is a rea-video breakdown without usable shot times.\n" + "\n".join(problems)
            + "\nRun `rea-video decompose VIDEO -o FOLDER` to the end and import that folder, "
            "or run extract_shots.py on the video file itself."
        )
    result = {
        "video": _video(analysis, raw_source, source),
        "url": next((url for url in map(_line, (source.get("url"), raw_source.get("url")))
                     if url.startswith(("https://", "http://"))), None),
        "duration": duration,
        "shots": [
            {
                "start": row["start"],
                "end": row["end"],
                "keyframe": _still(analysis, number, row["stills"]),
                "hints": {label: text for label, text in row["hints"].items() if text},
            }
            for number, row in shots
        ],
    }
    analysis.warn()
    return result


def _timeline(shots: Shots, duration: float | None, announced: int) -> list[tuple[int, Row]]:
    """The shots in order of time, with missing ends filled in and rounding between neighbours removed."""
    if not shots:
        raise ShotnoteError("no shot times")
    if len(shots) < announced:
        raise ShotnoteError(f"times for only {len(shots)} of the {announced} shots {ENTRY} counts")
    for number, row in shots.items():
        if row["start"] is None:
            raise ShotnoteError(f"shot {number} has no usable times")
    ordered = sorted(shots.items(), key=lambda item: (item[1]["start"], item[0]))
    timeline = []
    for index, (number, row) in enumerate(ordered):
        following = ordered[index + 1][1]["start"] if index + 1 < len(ordered) else None
        limit = duration if following is None else following
        end = row["end"]
        if end is None and limit is None:
            raise ShotnoteError(f"shot {number} has no end time and the video's duration is missing")
        if end is None or (limit is not None and abs(end - limit) <= _ROUNDING):
            end = limit
        elif limit is not None and (following is not None or limit > row["start"]):
            end = min(end, limit)
        # The spec allows a line whose times round to the same tenth; such a flash frame goes to its neighbour.
        if end > row["start"]:
            timeline.append((number, {**row, "end": end}))
    if not timeline:
        raise ShotnoteError("every shot ends where it starts")
    return timeline


# --- breakdown.json -----------------------------------------------------------------------------


def _breakdown(folder: _Folder) -> tuple[Row, str]:
    """The document and, when it cannot be used, why."""
    path = folder.file(BREAKDOWN)
    if path is None:
        return {}, folder.refused.get(BREAKDOWN, "not in the folder")
    try:
        data = load_json(path)
    except ShotnoteError as exc:
        return {}, str(exc)
    return _dict(data), ""


def _shots_from_breakdown(data: Row) -> Shots:
    records = data.get("shots")
    if not isinstance(records, list):
        raise ShotnoteError("no list of shots")
    shots: Shots = {}
    for position, record in enumerate(records, 1):
        if not isinstance(record, dict):
            raise ShotnoteError(f"shot {position} is not an object")
        assets = _dict(record.get("assets"))
        shots[position] = {
            **_span(record.get("start"), record.get("end")),
            "stills": [assets.get(name) for name in ("first_frame", "sheet", "last_frame")],
            "hints": _breakdown_hints(record),
        }
    return shots


def _breakdown_hints(shot: Row) -> dict[str, str]:
    # An agent's review of the frames is the later, checked reading, so it wins over the vision model's.
    readers = [_dict(shot.get("review")), _dict(shot.get("vlm"))]
    aspects, base = _dict(shot.get("aspects")), _dict(shot.get("base"))

    def said(*path: str) -> str:
        for value in readers:
            for key in path:
                value = _dict(value).get(key)
            if text := _answer(value):
                return text
        return ""

    def aspect(name: str, seen: str, result: str = "") -> str:
        return said("aspects", name, seen) or _answer(_dict(_dict(aspects.get(name)).get("result")).get(result))

    narrative, camera = _dict(shot.get("narrative")), _dict(aspects.get("camera"))
    written = next((reader["overlay_text"] for reader in readers if isinstance(reader.get("overlay_text"), list)), None)
    if written is None:
        written = [text for track in _dicts(_dict(shot.get("text")).get("tracks")) for text in _list(track.get("texts"))]
    made, confidence = _answer(base.get("label_zh")) or _words(base.get("label")), base.get("confidence")
    transition, length = _words(shot.get("transition_in")), _seconds(_dict(shot.get("transition")).get("duration"))
    return {
        "description": said("description"),
        "story": _join((narrative.get("role_zh"), narrative.get("point")), ": "),
        "acting": _join(said("performance", key) for key in ("emotion", "face", "body")),
        "framing": _join((
            aspect("framing", "shot_size", "shot_size") or said("shot_size"),
            aspect("framing", "camera_angle", "camera_angle"),
            aspect("framing", "composition", "position"),
        )),
        "camera": _join((
            _dict(shot.get("camera_path")).get("path_en"),
            said("camera_move") or _dict(camera.get("measured")).get("move"),
            _words(_dict(shot.get("features")).get("camera")),
            aspect("camera", "camera_support", "support_zh"),
            aspect("camera", "lens"),
            aspect("camera", "speed"),
        )),
        "lighting": _join((
            aspect("lighting", "lighting_setup", "setup_name"),
            aspect("lighting", "key_light", "key_direction"),
            aspect("lighting", "light_quality", "quality"),
            aspect("lighting", "color_temp", "color_temp"),
        )),
        "color": aspect("grade", "color_grade", "look"),
        "transition": "" if transition in ("start", "cut") else f"{transition} {length:.1f} s" if length else transition,
        "overlays": _join(_words(layer.get("kind")) for layer in _dicts(shot.get("layers"))),
        "on_screen_text": _join(written, " / "),
        "likely_made_with": f"{made} {confidence:.0%}" if made and _is_number(confidence) else made,
        "likely_source": _answer(_dict(shot.get("material")).get("origin_zh")),
        "video_prompt": said("replication", "video_prompt_en") or said("replication", "video_prompt"),
        "image_prompt": said("replication", "image_prompt"),
        "needs_check": _join((base.get("uncertain"), base.get("disputed"))),
    }


# --- the VIDEO.md package -----------------------------------------------------------------------


def _shots_from_package(folder: _Folder) -> Shots:
    shots: Shots = {}
    # The spec allows either one timeline or numbered parts of it.
    for name in ("video/timeline.md", *folder.markdown("video/timeline")):
        for number, row in _shots_from_text(folder.text(name)).items():
            shots.setdefault(number, row)
    for name in folder.markdown("video/shots"):
        path = folder.file(name)
        if path is None:
            continue
        meta, body = _front_matter(_text(path))
        number = meta.get("shot") if isinstance(meta.get("shot"), int) else _number(PurePosixPath(name).stem)
        if number is None:
            continue
        written = _shots_from_text(body, number).get(number, _row())
        times = _list(meta.get("time"))
        row = shots.setdefault(number, _row())
        # Shot files carry milliseconds, timeline lines tenths.
        for exact in (_span(*times) if len(times) == 2 else _row(), written):
            if exact["start"] is not None:
                row.update(start=exact["start"], end=exact["end"])
                break
        frames = _dict(meta.get("frames"))
        row["stills"] = [frames.get(name) for name in ("first", "sheet", "last")] + list(frames.values())
        # The timeline words things best but cuts long texts short.
        in_line = {label: text for label, text in row["hints"].items()
                   if not (text.endswith("…") and label in written["hints"])}
        row["hints"] = {**written["hints"], **_front_matter_hints(meta), **in_line}
    return shots


def _front_matter_hints(meta: Row) -> dict[str, str]:
    inferred, change, speed = _dict(meta.get("inferred")), meta.get("transition_in"), _dict(meta.get("speed"))
    change = change if isinstance(change, dict) else {"type": change}
    made, sure = _words(inferred.get("made")), inferred.get("p")
    pace = [f"{speed['rate']:g}x speed" if _is_number(speed.get("rate")) and speed["rate"] != 1 else ""]
    pace += [word for word in ("ramp", "reverse", "freeze") if speed.get(word)]
    camera = meta.get("camera")
    if isinstance(camera, dict):
        moves = (
            _join((_words(move.get("type")), move.get("direction"), move.get("speed")), " ")
            for move in _dicts(camera.get("moves"))
        )
        camera = _join((_words(camera.get("rig")), _join(moves, ", then ")))
    hints = {
        "camera": _words(camera),
        "transition": _join((_words(change.get("type")), change.get("direction")), " "),
        "overlays": _join(map(_words, _list(meta.get("overlays")))),
        "lens": _join(map(_words, _list(meta.get("lens")))),
        "speed": _join(pace),
        "layers": _join(layer.get("seen") for layer in _dicts(meta.get("layers"))),
        "likely_made_with": f"{made} {sure:.0%}" if made and _is_number(sure) else made,
    }
    return {label: text for label, text in hints.items() if text}


# --- shot lists in text -------------------------------------------------------------------------


def _shots_from_text(text: str, number: int | None = None) -> Shots:
    """Shots named with their times in Markdown: timeline lines, headings with notes under them, or a table.

    `number` is the shot a whole file is about; its notes count even when no line gives the times.
    """
    shots: Shots = {}
    row = shots.setdefault(number, _row()) if number is not None else None
    label: str | None = "description"
    table: list[list[str]] = []
    tables: list[Shots] = []
    for line in [*text.splitlines(), ""]:
        if line.lstrip().startswith("|"):
            cells = re.split(r"(?<!\\)\|", line.strip().removeprefix("|"))
            table.append([cell.replace("\\|", "|").strip() for cell in cells])
            continue
        if table:
            tables.append(_shots_from_table(table))
            table = []
        found = _SHOT_LINE.match(line)
        if found and (span := _span(found["start"], found["end"]))["start"] is not None:
            # A report names some shots in passing before its shot-by-shot part, so the last mention counts.
            row = {**_row(), **span}
            shots[int(found["number"])] = row
            label = "description"
            first, *fields = re.split(r"\s\|\s", re.sub(r"<[^>]*>", "", found["rest"]))
            for key, _, value in (field.strip().partition(" ") for field in fields):
                _note(row, _label(key), value)
            # rea-video's headings go "Shot 7 · 16.2–18.5s · how it was made".
            made = first.lstrip(")） ").startswith("·")
            _note(row, "likely_made_with" if made else "description", first.lstrip(" ·:：)）*").rstrip(" *"))
        elif row is None:
            continue
        elif "</details>" in line:
            row = None
        elif image := _IMAGE.match(line.strip()):
            row["stills"].append(image[1])
        elif line.startswith("#"):
            # "# Shot 7" is the file's title; what follows "## Seen" is about what is seen.
            label = _label(line.strip("# ")) if line.startswith("##") else label
        elif labelled := _LABELLED_LINE.match(line):
            _note(row, _label(labelled[1]), labelled[2])
        elif label and re.match(r"[^\W_]", line):
            _note(row, label, line)
            label = None
    from_table = next(filter(None, tables), {})
    if len(shots) < len(from_table):
        return from_table
    for shot in shots.keys() & from_table.keys():
        shots[shot]["hints"] = {**from_table[shot]["hints"], **shots[shot]["hints"]}
        shots[shot]["stills"] = from_table[shot]["stills"] + shots[shot]["stills"]
    return shots


def _shots_from_table(table: list[list[str]]) -> Shots:
    """Rows that start with a shot number and hold a time range, or a start and a length."""
    header, shots = table[0], {}
    for cells in table[1:]:
        number = _SHOT_CELL.fullmatch(cells[0])
        span = _cell_span(cells[1:]) if number else None
        if not span:
            continue
        row = {**_row(), **span, "stills": [image[1] for cell in cells if (image := _IMAGE.match(cell))]}
        for name, value in zip(header, cells):
            _note(row, _label(name), value)
        shots.setdefault(int(number[1]), row)
    return shots


def _cell_span(cells: list[str]) -> Row | None:
    for index, cell in enumerate(cells):
        if found := _RANGE_CELL.fullmatch(cell):
            return _span(found["start"], found["end"])
        if found := _CLOCK_CELL.fullmatch(cell):
            start, length = _seconds(found["start"]), found["length"]
            if not length and (following := _LENGTH_CELL.fullmatch(cells[index + 1] if index + 1 < len(cells) else "")):
                length = following[1]
            return _span(start, None if start is None or not length else round(start + float(length), 3))
    return None


def _label(name: str) -> str | None:
    return _LABELS.get(re.split(r"[(（]", name, maxsplit=1)[0].strip(" ~*").casefold())


def _note(row: Row, label: str | None, value: Any) -> None:
    text = _answer(value)
    if label and text:
        row["hints"][label] = _join((row["hints"].get(label), text), " / ")


# --- front matter -------------------------------------------------------------------------------


def _front_matter(text: str) -> tuple[Row, str]:
    """(front matter, body). Reads the YAML that packages use; a line it cannot read is left out."""
    found = re.match(r"---[ \t]*\n(.*?\n)---[ \t]*(?:\n|$)(.*)", text, re.DOTALL)
    if not found:
        return {}, text
    lines = [
        (len(line) - len(line.lstrip(" ")), line.strip())
        for line in found[1].splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    return _dict(_yaml_block(lines, 0, 0)[0]), found[2]


def _yaml_block(lines: list[tuple[int, str]], at: int, depth: int) -> tuple[Any, int]:
    """The mapping, sequence or scalar that starts at line `at`, and the line after it."""
    indent, content = lines[at]
    if depth > _MAX_NESTING:
        return None, len(lines)
    if _YAML_ITEM.match(content):
        items = []
        while at < len(lines) and lines[at][0] == indent and _YAML_ITEM.match(lines[at][1]):
            item = lines[at][1][1:].lstrip()
            if item:
                # "- key: value" and "- - value" open a block that is indented by the dash.
                lines[at] = (indent + len(lines[at][1]) - len(item), item)
                value, at = _yaml_block(lines, at, depth + 1)
            elif at + 1 < len(lines) and lines[at + 1][0] > indent:
                value, at = _yaml_block(lines, at + 1, depth + 1)
            else:
                value, at = None, at + 1
            items.append(value)
        return items, at

    mapping: Row = {}
    if not _YAML_PAIR.fullmatch(content):
        text, at = _yaml_text(lines, at, content, indent - 1)
        return _yaml_value(text), at
    while at < len(lines) and lines[at][0] >= indent:
        found = _YAML_PAIR.fullmatch(lines[at][1]) if lines[at][0] == indent else None
        if not found:
            at += 1
            continue
        key, value = found[1].strip("\"'"), found[2] or ""
        following = lines[at + 1] if at + 1 < len(lines) else (-1, "")
        if re.fullmatch(r"[|>][-+\d]*", value):
            mapping[key], at = _yaml_text(lines, at, "", indent)
        elif value:
            text, at = _yaml_text(lines, at, value, indent)
            mapping[key] = _yaml_value(text)
        elif following[0] > indent or (following[0] == indent and _YAML_ITEM.match(following[1])):
            mapping[key], at = _yaml_block(lines, at + 1, depth + 1)
        else:
            mapping[key], at = None, at + 1
    return mapping, at


def _yaml_text(lines: list[tuple[int, str]], at: int, text: str, indent: int) -> tuple[str, int]:
    """`text` joined with the deeper-indented lines that continue it."""
    parts, at = [text], at + 1
    while at < len(lines) and lines[at][0] > indent:
        parts.append(lines[at][1])
        at += 1
    return " ".join(filter(None, parts)), at


def _yaml_value(text: str) -> Any:
    if text[:1] in ("[", "{"):
        return _yaml_flow(_YAML_FLOW_TOKEN.findall(text)[::-1], 0)
    return _yaml_scalar(text)


def _yaml_flow(tokens: list[str], depth: int) -> Any:
    """One value of a flow collection, taken off the end of the reversed token list."""
    token = tokens.pop().strip() if tokens else ""
    if token not in ("[", "{"):
        return _yaml_scalar(token)
    if depth > _MAX_NESTING:
        tokens.clear()
        return None
    items: list[Any] = []
    mapping: Row = {}
    while tokens and tokens[-1] not in ("]", "}"):
        if tokens[-1] in (",", ":"):
            tokens.pop()
            continue
        value = _yaml_flow(tokens, depth + 1)
        if token == "[":
            items.append(value)
        elif tokens and tokens[-1] == ":":
            tokens.pop()
            mapping[str(value)] = None if tokens and tokens[-1] in (",", "}") else _yaml_flow(tokens, depth + 1)
    if tokens:
        tokens.pop()
    return items if token == "[" else mapping


def _yaml_scalar(text: str) -> Any:
    text = text.strip()
    if text[:1] == '"' and text[-1:] == '"' and len(text) > 1:
        try:
            return json.loads(text, strict=False)
        except ValueError:
            return text[1:-1]
    if text[:1] == "'" and text[-1:] == "'" and len(text) > 1:
        return text[1:-1].replace("''", "'")
    text = re.sub(r"\s+#.*", "", text)
    if re.fullmatch(r"[-+]?\d{1,18}", text):
        return int(text)
    if re.fullmatch(r"[-+]?\d+\.\d*(?:[eE][-+]?\d+)?", text):
        return float(text)
    return {"true": True, "false": False, "null": None, "~": None, "": None}.get(text.lower(), text)


# --- files --------------------------------------------------------------------------------------


class _Folder:
    """The analysis folder, which may come from someone else. Only what really is inside it counts as there.

    `refused` has the names that lead outside, that no file can have, or that ffmpeg could be misled by.
    """

    def __init__(self, path: Path):
        self.path = Path(path).resolve()
        self.refused: dict[str, str] = {}

    def follow(self, name: str) -> Path:
        """Where `name` leads inside the folder, whether or not there is something.

        Raises ShotnoteError for a name that leads outside or that no file can have. Links are followed by
        hand because only asking whether an outside file exists can already do harm: Windows sends the
        user's login to the server of a network path.
        """
        ahead, done, links = self._steps(name), [], 0
        while ahead:
            step = ahead.pop()
            if step == "..":
                if not done:
                    raise ShotnoteError(_OUTSIDE)
                done.pop()
                continue
            try:
                target = os.readlink(self.path.joinpath(*done, step))
            except (OSError, ValueError) as exc:
                # Not a link, or not there; what follows a missing part can still lead outside.
                if getattr(exc, "errno", None) not in (errno.EINVAL, errno.ENOENT, errno.ENOTDIR):
                    raise _unreadable(exc) from exc
                done.append(step)
                continue
            links += 1
            if links > _MAX_LINKS:
                raise ShotnoteError("it goes through too many links")
            if _ROOTED.match(target):
                done.clear()
            ahead += self._steps(target)
        return self.path.joinpath(*done)

    def _steps(self, path: str) -> list[str]:
        """The parts of a path from the folder down, last one first."""
        if _REMOTE.match(path):
            raise ShotnoteError(_OUTSIDE)
        try:
            below = Path(path).relative_to(self.path) if _ROOTED.match(path) else Path(path)
        except ValueError:
            raise ShotnoteError(_OUTSIDE) from None
        # On Windows, joining a part such as "C:" drops the folder before it.
        if any(map(_ROOTED.match, below.parts)):
            raise ShotnoteError(_OUTSIDE)
        return [*reversed(below.parts)]

    def file(self, name: str) -> Path | None:
        try:
            path = self.follow(name)
            return path if _is_file(path) else None
        except ShotnoteError as exc:
            self.refused[name] = str(exc)
            return None

    def picture(self, name: str) -> Path | None:
        path = self.file(name)
        if path is None:
            return None
        try:
            with open(path, "rb") as handle:
                start = handle.read(12)
        except OSError as exc:
            self.refused[name] = str(_unreadable(exc))
            return None
        if not _PICTURE_START.match(start):
            self.refused[name] = "it is not a JPEG, PNG or WebP picture"
        elif _SERIES_NAME.search(str(path)):
            self.refused[name] = "ffmpeg would take its name for a series of pictures"
        else:
            return path
        return None

    def markdown(self, directory: str) -> list[str]:
        """The Markdown files of a directory, as names for the other methods."""
        try:
            entries = os.listdir(self.follow(directory))
        except (FileNotFoundError, NotADirectoryError):
            return []
        except (OSError, ShotnoteError) as exc:
            self.refused[directory] = str(exc if isinstance(exc, ShotnoteError) else _unreadable(exc))
            return []
        return sorted(str(PurePosixPath(directory, entry)) for entry in entries if entry.endswith(".md"))

    def text(self, name: str, limit: int = -1) -> str:
        path = self.file(name)
        return _text(path, limit) if path else ""

    def warn(self) -> None:
        if self.refused:
            name, reason = next(iter(self.refused.items()))
            print(f"warning: did not open {len(self.refused)} file(s) of the analysis; "
                  f"the first is {_clip(_line(name))}: {reason}")


def _video(folder: _Folder, breakdown: Row, card: Row) -> str | None:
    """The source video, if this machine's rea-video remembers where it is or the folder holds it.

    The folder may come from someone else, so any other path it names is left for the user to confirm.
    """
    refused = []
    entry = _remembered(breakdown)
    try:
        if entry and (_REMOTE.match(entry) or not os.path.isabs(entry)):
            raise ShotnoteError("it is not a path on this machine")
        if entry and _is_file(Path(entry)):
            return entry
    except ShotnoteError as exc:
        refused.append((entry, exc))
    names = [_line(source.get(key)) for source in (breakdown, card) for key in ("path", "filename", "file")]
    for name in filter(None, dict.fromkeys(names)):
        try:
            path = folder.follow(name)
            if _is_file(path):
                return str(path)
        except ShotnoteError as exc:
            refused.append((name, exc))
    for name, reason in refused:
        print(f"warning: did not open the source video the analysis names, {_clip(_line(name))}: {reason}. "
              "If it is the right file, pass it with --video")
    return None


def _remembered(source: Row) -> str:
    """The path rea-video on this machine recorded for the analysed video (its util.py, _source_key)."""
    index = Path(os.path.expanduser(os.environ.get("REA_VIDEO_HOME") or "~/.rea-video"), "sources.json")
    key = source.get("sha256_head") or f"{source.get('filename')}:{source.get('duration')}"
    try:
        entry = _dict(json.loads(_text(index) or "{}")).get(str(key))
    except (ValueError, RecursionError):
        return ""
    return entry if isinstance(entry, str) else ""


def _still(folder: _Folder, number: int, named: Iterable[Any]) -> str | None:
    """The first full-size frame if there is one: the sheet named after the shot is a row of small frames."""
    usual = (f"shots/shot_{number:03d}_first.jpg", f"shots/shot_{number:03d}.jpg")
    names = [name for name in (*named, *usual) if isinstance(name, str) and name]
    return next((str(path) for path in map(folder.picture, names) if path), None)


def _is_file(path: Path) -> bool:
    # Path.is_file raises "File name too long" on some versions of Python and answers no on others.
    try:
        return stat.S_ISREG(os.stat(path).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, ValueError) as exc:
        raise _unreadable(exc) from exc


def _unreadable(exc: Exception) -> ShotnoteError:
    return ShotnoteError(f"it cannot be looked up ({getattr(exc, 'strerror', None) or exc})")


def _reports(folder: _Folder) -> list[str]:
    # report.md sorts before its translations report_en.md, report_ja.md.
    return [name for name in folder.markdown("") if name.startswith("report")]


def _text(path: Path, limit: int = -1) -> str:
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as handle:
            return handle.read(limit)
    except (OSError, ValueError):
        return ""


# --- values -------------------------------------------------------------------------------------


def _row() -> Row:
    return {"start": None, "end": None, "stills": [], "hints": {}}


def _span(start: Any, end: Any) -> Row:
    """Start and end in seconds; both None when they are not a stretch of time."""
    first, last = _seconds(start), _seconds(end)
    if last is not None and first is not None and last < first:
        first = last = None
    return {"start": first, "end": last}


def _seconds(value: Any) -> float | None:
    """Seconds from a number, "3.5", "3.5 s", "3.5秒", "0:03.5", "00:00:03,500" or "1分3.5秒"."""
    if isinstance(value, str):
        text = re.sub(r"\s*(?:seconds|secs?|s|秒)$", "", value.strip().lower())
        text = re.sub(r"\s*(?:分钟?|min|m)\s*$", ":0", text)
        text = re.sub(r"\s*(?:分钟?|min|m)\s*", ":", text).replace(",", ".")
        parts = text.split(":")
        if len(parts) > 3 or not all(re.fullmatch(r"\d{1,9}(?:\.\d+)?", part) for part in parts):
            return None
        if any(float(part) >= 60 for part in parts[1:]):
            return None
        total = 0.0
        for part in parts:
            total = total * 60 + float(part)
        return round(total, 6)
    return float(value) if _is_number(value) and value >= 0 else None


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e9 and math.isfinite(value)


def _number(text: str) -> int | None:
    found = re.search(r"\d{1,9}", text)
    return int(found[0]) if found else None


def _dict(value: Any) -> Row:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _dicts(value: Any) -> list[Row]:
    return [item for item in _list(value) if isinstance(item, dict)]


def _words(value: Any) -> str:
    """An id from the format's taxonomy as words: "x-game_capture" -> "game capture"."""
    return _answer(value).removeprefix("x-").replace("_", " ")


def _answer(value: Any) -> str:
    text = _line(value)
    return "" if text.casefold() in _NOTHING else _clip(text)


def _line(value: Any) -> str:
    """One line of text without control characters or lone surrogates; "" for anything but a string."""
    if not isinstance(value, str):
        return ""
    return "".join(ch for ch in " ".join(value.split()) if unicodedata.category(ch) not in ("Cc", "Cs"))


def _join(values: Iterable[Any], separator: str = "; ") -> str:
    """The distinct texts, in order."""
    return _clip(separator.join(filter(None, dict.fromkeys(map(_answer, values)))))


def _clip(text: str) -> str:
    return text if len(text) <= _MAX_HINT_CHARS else text[: _MAX_HINT_CHARS - 1].rstrip() + "…"
