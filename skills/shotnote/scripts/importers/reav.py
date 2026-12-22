"""Reader for reav evidence folders (https://github.com/kunchenguid/reav, manifest schema "reav/1").

Shot times come from the first of these that is complete:

    measures/shots.json   one {shot, start_time, end_time, transition_in, ...} row per shot
    measures/edits.json   the boundary times between shots, closed by 0 and the video's duration
    summary.md            the "| shot | start | frame | length s | in | found by |" table

manifest.json gives the URL, the duration and the kept video copy. The shot notes come from
claims.jsonl, board.json and the optional files under measures/ and sheets/.

recipe.json, and `beat_sheet`, `recipe` and `mine` in board.json, are timed on the clock of the new
video that reav plans. They are never read as shots.
"""

from __future__ import annotations

import errno
import json
import math
import os
import re
import stat
import unicodedata
from bisect import bisect_left, bisect_right
from itertools import islice
from pathlib import Path
from typing import Any, Callable, Iterable

from _common import ShotnoteError, load_json

NAME = "reav"

SHOTS = "measures/shots.json"
EDITS = "measures/edits.json"
SUMMARY = "summary.md"

# summary.md rounds starts and lengths to 1 ms, so a shot can seem to end just before the next starts.
_JOIN_TOLERANCE = 0.01
_MAX_HINT_CHARS = 280
_MAX_NAME_CHARS = 80
_MAX_WARNINGS = 5
_MAX_LINKS = 40
_OUTSIDE = "it leads outside the analysis folder"
_MAX_CLAIMS_PER_SHOT = 3
_MIN_TEXT_CONFIDENCE = 0.5
_REJECTED_VERDICTS = ("contradicted", "not shown")

_SUMMARY_TITLE = "# Measured summary"
_CLOCK_PART = re.compile(r"\d+(?:\.\d+)?")
# look.py names a still after the time asked for: 56.25.png, 56.25-1920.jpg (longest edge).
# A name with four more numbers is a crop, which does not show the whole frame.
_STILL_NAME = re.compile(r"(\d+(?:\.\d+)?)(?:-(\d+))?\.(?:png|jpe?g|webp)", re.IGNORECASE)
# ffmpeg goes by content, not by name: a text file called 2.5.png can be a playlist of files elsewhere.
_PICTURE_START = re.compile(rb"\xff\xd8\xff|\x89PNG\r\n\x1a\n|RIFF.{4}WEBP", re.DOTALL)
# Judged alike on every system: \\server\share and //server/share, \\?\ and \??\ devices, and URLs;
# then paths from a root or a drive.
_REMOTE = re.compile(r"[/\\][/\\?]|[A-Za-z][A-Za-z0-9+.-]+:[/\\]")
_ROOTED = re.compile(r"[/\\]|[A-Za-z]:")

Row = dict[str, Any]  # every row that reaches the notes has "start" and "end" in seconds


class _Folder:
    """The only way this module reaches the disk.

    An analysis can come from a stranger. reav copies the video into the folder and refuses a folder
    with links (core.py, open_folder), so a link or a name that leads elsewhere is never reav's own.
    """

    def __init__(self, path: Path):
        self.path = Path(path).resolve()
        self.refused: dict[str, str] = {}

    def _follow(self, name: str) -> Path:
        """Where `name` leads inside the folder, whether or not something is there.

        Raises ShotnoteError for a name that leads outside. Links are followed one step at a time, because
        only asking whether an outside file exists can do harm: Windows sends the user's login to the
        server of a network path.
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
                # Not a link, or not there. What follows a missing part can still lead outside.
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
            parts = (Path(path).relative_to(self.path) if _ROOTED.match(path) else Path(path)).parts
        except ValueError:
            raise ShotnoteError(_OUTSIDE) from None
        # On Windows, joining a part such as "C:" would drop everything before it.
        if any(_ROOTED.match(part) for part in parts):
            raise ShotnoteError(_OUTSIDE)
        return [*reversed(parts)]

    def file(self, name: str) -> Path | None:
        """The path of a file that is in the folder, with its links followed, else None."""
        try:
            path = self._follow(name)
            return path if stat.S_ISREG(os.stat(path).st_mode) else None
        except (FileNotFoundError, NotADirectoryError):
            return None
        except (OSError, ShotnoteError) as exc:
            self.refused[name] = str(exc if isinstance(exc, ShotnoteError) else _unreadable(exc))
            return None

    def picture(self, name: str) -> Path | None:
        path = self.file(name)
        if path is None:
            return None
        try:
            with open(path, "rb") as handle:
                if _PICTURE_START.match(handle.read(12)):
                    return path
            self.refused[name] = "it is not a JPEG, PNG or WebP picture"
        except OSError as exc:
            self.refused[name] = str(_unreadable(exc))
        return None

    def names(self, directory: str) -> list[str]:
        """The entries of a subfolder, as names `file` takes."""
        try:
            return sorted(f"{directory}/{entry}" for entry in os.listdir(self._follow(directory)))
        except (FileNotFoundError, NotADirectoryError):
            return []
        except (OSError, ShotnoteError) as exc:
            self.refused[directory] = str(exc if isinstance(exc, ShotnoteError) else _unreadable(exc))
            return []

    def text(self, name: str) -> str:
        path = self.file(name)
        try:
            return path.read_text(encoding="utf-8-sig", errors="replace") if path else ""
        except OSError:
            return ""

    def json(self, name: str) -> Any:
        """The parsed file. Raises ShotnoteError when it is missing or malformed."""
        path = self.file(name)
        if path is None:
            raise ShotnoteError(self.refused.get(name, "not in the folder"))
        return load_json(path)

    def optional(self, name: str) -> Any:
        try:
            return self.json(name)
        except ShotnoteError:
            return None

    def object(self, name: str) -> Row:
        value = self.optional(name)
        return value if isinstance(value, dict) else {}

    def warn(self) -> None:
        for name, reason in islice(self.refused.items(), _MAX_WARNINGS):
            print(f"warning: ignored {_clip(_line(name), _MAX_NAME_CHARS)}: {_line(reason)}")
        if len(self.refused) > _MAX_WARNINGS:
            print(f"warning: ignored {len(self.refused) - _MAX_WARNINGS} more names in the analysis like these")


def _unreadable(exc: Exception) -> ShotnoteError:
    return ShotnoteError(f"it cannot be read: {getattr(exc, 'strerror', None) or exc}")


def detect(folder: Path) -> bool:
    analysis = _Folder(folder)
    if str(analysis.object("manifest.json").get("schema", "")).startswith("reav/"):
        return True
    if analysis.file("VIDEO.md"):
        return False
    # A damaged or partly copied folder: any file that marks reav's output on its own.
    return (
        analysis.file(".reav-files") is not None
        or analysis.file(SHOTS) is not None
        or analysis.text(SUMMARY).startswith(_SUMMARY_TITLE)
        or {"beat_sheet", "recipe"} <= analysis.object("board.json").keys()
    )


def convert(folder: Path) -> dict[str, Any]:
    analysis = _Folder(folder)
    manifest = analysis.object("manifest.json")
    facts = manifest.get("facts") if isinstance(manifest.get("facts"), dict) else {}
    summary = analysis.text(SUMMARY)

    duration = _seconds(facts.get("duration")) or _summary_duration(summary)
    shots = _read_shots(analysis, summary, duration)
    if duration is None:
        # reav closes its last shot at the video's duration.
        duration = shots[-1]["end"]

    stills = _stills(analysis, _seconds(facts.get("fps")))
    result = {
        "video": _video(analysis, facts.get("media")),
        "url": _url(manifest.get("source"), summary),
        "duration": duration,
        "shots": [
            {
                "start": shot["start"],
                "end": shot["end"],
                "keyframe": _nearest_still(stills, shot),
                "hints": hints,
            }
            for shot, hints in zip(shots, _notes(analysis, shots, duration))
        ],
    }
    analysis.warn()
    return result


# --- shot times ---------------------------------------------------------------------------------


def _read_shots(folder: _Folder, summary: str, duration: float | None) -> list[Row]:
    readers: tuple[tuple[str, Callable[[], list[Row]]], ...] = (
        (SHOTS, lambda: _shots_from_list(folder.json(SHOTS))),
        (EDITS, lambda: _shots_from_boundaries(folder.json(EDITS), duration)),
        (SUMMARY, lambda: _shots_from_summary(summary)),
    )
    problems = []
    for name, read in readers:
        if folder.file(name) is None:
            problems.append(f"{name}: {folder.refused.get(name, 'not in the folder')}")
            continue
        try:
            return _timeline(read(), duration)
        except ShotnoteError as exc:
            problems.append(f"{name}: {exc}")
    raise ShotnoteError(
        f"{folder.path} is a reav folder without usable shot times.\n"
        + "\n".join(f"  {problem}" for problem in problems)
        + "\nIf reav has not measured this video yet, run its measure.py on the folder and import it again. "
        "Otherwise run extract_shots.py on the video file itself."
    )


def _shots_from_list(data: Any) -> list[Row]:
    rows = data.get("shots") if isinstance(data, dict) else data
    if not isinstance(rows, list) or not rows:
        raise ShotnoteError("no shots listed")
    shots = []
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ShotnoteError(f"shot {number} is not an object")
        start = _seconds(row.get("start_time", row.get("start")))
        if start is None:
            raise ShotnoteError(f"shot {number} has no readable start time")
        raw_end = row.get("end_time", row.get("end"))
        end = _seconds(raw_end)
        if end is None and raw_end is not None:
            raise ShotnoteError(f"shot {number} has an unreadable end time {raw_end!r}")
        shots.append({**row, "start": start, "end": end})
    return shots


def _shots_from_boundaries(data: Any, duration: float | None) -> list[Row]:
    rows = data.get("boundaries") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ShotnoteError("no shot boundaries listed")
    if duration is None:
        raise ShotnoteError("the video's duration is missing, so the last shot has no end")
    shots: list[Row] = [{"start": 0.0, "end": None}]
    for number, row in enumerate(rows, 1):
        start = _seconds(row.get("time")) if isinstance(row, dict) else None
        if start is None:
            raise ShotnoteError(f"boundary {number} has no readable time")
        shots.append({
            "start": start, "end": None,
            "transition_in": row.get("kind"), "transition_s": row.get("transition_s"),
        })
    return shots


def _shots_from_summary(text: str) -> list[Row]:
    lines = iter(text.splitlines())
    header: list[str] = []
    for line in lines:
        header = [cell.casefold() for cell in _cells(line)]
        if header[:1] == ["shot"] and "start" in header:
            break
    else:
        raise ShotnoteError("no shot table")
    length_column = next((name for name in header if name.startswith("length")), "")
    shots: list[Row] = []
    for line in lines:
        cells = _cells(line)
        if not cells:
            break
        if set("".join(cells)) <= set("-: "):
            continue
        row = dict(zip(header, cells))
        if not row["shot"].strip(".…"):
            # Over 60 shots, reav prints the first 40 and the last 10.
            raise ShotnoteError("the shot table leaves out the middle of the video")
        start = _seconds(row.get("start"))
        if start is None:
            raise ShotnoteError(f"shot {row['shot']} has no readable start time")
        length = _seconds(row.get(length_column))
        shots.append({
            "start": start,
            "end": None if length is None else round(start + length, 3),
            "transition_in": row.get("in"),
        })
    if not shots:
        raise ShotnoteError("the shot table is empty")
    return shots


def _timeline(shots: list[Row], duration: float | None) -> list[Row]:
    """Order the shots, fill in missing ends and make neighbours meet without overlapping."""
    shots = sorted(shots, key=lambda shot: shot["start"])
    for index, shot in enumerate(shots):
        following = shots[index + 1]["start"] if index + 1 < len(shots) else None
        end = shot["end"]
        if end is None:
            end = duration if following is None else following
            if end is None:
                raise ShotnoteError("the last shot has no end time and the video's duration is missing")
        if following is not None and end > following - _JOIN_TOLERANCE:
            end = following
        if end <= shot["start"]:
            raise ShotnoteError(f"the shot starting at {shot['start']:g} s has no length")
        shot["end"] = end
    return shots


def _seconds(value: Any) -> float | None:
    """Seconds from a number, a numeric string or a clock string (m:ss.mmm, h:mm:ss,mmm)."""
    if isinstance(value, str):
        parts = value.strip().removesuffix("s").rstrip().replace(",", ".").split(":")
        if len(parts) > 3 or not all(_CLOCK_PART.fullmatch(part) for part in parts):
            return None
        total = 0.0
        for index, part in enumerate(parts):
            if index and float(part) >= 60:
                return None
            total = total * 60 + float(part)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            total = float(value)
        except OverflowError:
            return None
    else:
        return None
    return total if math.isfinite(total) and total >= 0 else None


# --- video, URL, stills -------------------------------------------------------------------------


def _video(folder: _Folder, media: Any) -> str | None:
    """The kept copy: the file `facts.media` names, else media/video.*."""
    copies = [name for name in folder.names("media") if name.startswith("media/video.")]
    names = [media, *copies] if isinstance(media, str) else copies
    return next((str(path) for path in map(folder.file, names) if path), None)


def _url(source: Any, summary: str) -> str | None:
    if not isinstance(source, str):
        match = re.search(r"^- Source: (\S+?)(?:, credit .*)?$", summary, re.MULTILINE)
        source = match[1] if match else ""
    # For a local file, reav records only its name.
    return _line(source) if source.startswith(("https://", "http://")) else None


def _summary_duration(summary: str) -> float | None:
    match = re.search(r"^- Duration ([\d:.]+)", summary, re.MULTILINE)
    return _seconds(match[1]) if match else None


def _stills(folder: _Folder, fps: float | None) -> list[tuple[float, float, float, str]]:
    """(time, latest time the picture can be from, longest edge, path) of each whole-frame still."""
    # look.py saves the first frame at or after the time asked for.
    wait = 1 / fps if fps else 0.0
    stills = []
    for name in folder.names("frames"):
        match = _STILL_NAME.fullmatch(name.removeprefix("frames/"))
        path = folder.picture(name) if match else None
        if match and path:
            time = float(match[1])
            stills.append((time, time + wait, float(match[2] or math.inf), str(path)))
    return stills


def _nearest_still(stills: list[tuple[float, float, float, str]], shot: Row) -> str | None:
    middle = (shot["start"] + shot["end"]) / 2
    inside = [still for still in stills if shot["start"] <= still[0] and still[1] <= shot["end"] + 0.001]
    return min(inside, key=lambda still: (abs(still[0] - middle), -still[2]))[3] if inside else None


# --- shot notes ---------------------------------------------------------------------------------


def _notes(folder: _Folder, shots: list[Row], duration: float) -> list[dict[str, str]]:
    board = folder.object("board.json")
    transcript = folder.object("measures/transcript.json")
    # Word times are finer than segments; a word belongs to the shot it starts in.
    speech = _spans(transcript.get("words"), end="start") or _spans(transcript.get("segments"))
    texts = _spans(folder.object("measures/ocr.json").get("rows"))
    texts = [row for row in texts if (_seconds(row.get("confidence")) or 0) >= _MIN_TEXT_CONFIDENCE]

    sources = (
        _by_shot(_spans(folder.object("measures/motion.json").get("rows")), shots),
        _by_shot(_spans(board.get("sections")), shots),
        _by_shot(_spans(folder.optional("measures/chapters.json")), shots),
        # A claim over most of a video with several shots describes the edit, not a shot.
        _by_shot(_claims(folder.text("claims.jsonl"), duration / 2 if len(shots) > 2 else math.inf), shots),
        _by_shot(_looks(folder, board.get("closer")), shots),
        _by_shot(speech, shots),
        _by_shot(texts, shots),
        _by_shot(_tiles(folder, folder.object("sheets/shots.json").get("tiles")), shots),
    )
    notes = []
    for shot, motion, sections, chapters, claims, looks, spoken, written, tiles in zip(shots, *sources):
        moves = _join(row.get("motion") for row in motion if row.get("motion") != "unknown")
        hints = {
            "transition_in": _transition(shot),
            # reav's evidence contract: camera motion is inferred, never measured.
            "camera_motion": f"{moves} (inferred)" if moves else "",
            "section": _join(row.get("name") for row in sections),
            "chapter": _join(row.get("title") for row in chapters),
            **dict(islice({row["label"]: row["text"] for row in claims}.items(), _MAX_CLAIMS_PER_SHOT)),
            "closer_look": _join(row["text"] for row in looks),
            "speech": _clip(" ".join(filter(None, (_line(row.get("text")) for row in spoken)))),
            "on_screen_text": _join(row.get("text") for row in written),
            "long_take": _line(shot.get("flag")),
            "shot_sheet": _join(row["text"] for row in tiles),
        }
        notes.append({label: text for label, text in hints.items() if text})
    return notes


def _transition(shot: Row) -> str:
    kind, length = _line(shot.get("transition_in")), _seconds(shot.get("transition_s"))
    return f"{kind} ({length:g} s)" if kind and length else kind


def _looks(folder: _Folder, rows: Any) -> list[Row]:
    """The board's closer looks. A picture is named only when it is in the folder."""
    looks = []
    for row in _spans(rows):
        # Checked as it will be printed: dropping a control character can turn a name into another path.
        caption, src = _line(row.get("caption")), _line(row.get("src"))
        looks.append({**row, "text": f"{caption} ({src})" if caption and src and folder.file(src) else caption})
    return looks


def _tiles(folder: _Folder, rows: Any) -> list[Row]:
    """Where each tile is, for the contact sheets that are in the folder."""
    tiles = [(row, _line(row.get("sheet"))) for row in _spans(rows, start="time", end="time")]
    kept = {sheet for sheet in dict.fromkeys(sheet for _, sheet in tiles) if folder.file(sheet)}
    return [
        {**row, "text": f"{sheet} row {row.get('row')}, column {row.get('col')}"} for row, sheet in tiles if sheet in kept
    ]


def _claims(text: str, longest: float) -> list[Row]:
    """One row per cited span of each claim that covers at most `longest` seconds, the most specific first."""
    claims = []
    for line in text.splitlines():
        try:
            claim = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(claim, dict) or claim.get("audit") in _REJECTED_VERDICTS or claim.get("kind") == "unknown":
            continue
        cited = claim.get("spans") if isinstance(claim.get("spans"), list) else []
        spans = _spans([dict(zip(("start", "end"), span)) for span in cited if isinstance(span, list)])
        length = sum(span["end"] - span["start"] for span in spans)
        title = _line(claim.get("title"))
        if not title or length > longest:
            continue
        confidence = _line(claim.get("confidence"))
        labels = (
            _line(claim.get("lens")),
            _line(claim.get("kind")),
            f"{confidence} confidence" if confidence else "",
            "" if claim.get("audit") else "not audited",
        )
        sentences = (title, _line(claim.get("evidence")), _line(claim.get("why")))
        hint = f"[{', '.join(filter(None, labels))}] " + " ".join(f"{s.rstrip('.')}." for s in sentences if s)
        claims.append((length, {"label": f"claim_{_line(claim.get('id'))}", "text": _clip(hint)}, spans))
    claims.sort(key=lambda item: item[0])
    return [{**span, **row} for _, row, spans in claims for span in spans]


def _by_shot(rows: Iterable[Row], shots: list[Row]) -> list[list[Row]]:
    """For each shot, the rows that cover at least half of it or lie at least half inside it.

    A row without length belongs to the shot it falls in. `shots` are in order and do not overlap.
    """
    starts = [shot["start"] for shot in shots]
    found: list[list[Row]] = [[] for _ in shots]
    for row in rows:
        first = max(0, bisect_right(starts, row["start"]) - 1)
        for index in range(first, max(first + 1, bisect_left(starts, row["end"]))):
            shot = shots[index]
            shared = min(row["end"], shot["end"]) - max(row["start"], shot["start"])
            half = min(row["end"] - row["start"], shot["end"] - shot["start"]) / 2
            if row["start"] < shot["end"] and shared >= half:
                found[index].append(row)
    return found


def _spans(rows: Any, start: str = "start", end: str = "end") -> list[Row]:
    """The rows whose two time fields are readable, with "start" and "end" in seconds."""
    spans = []
    for row in rows if isinstance(rows, list) else ():
        if isinstance(row, dict):
            first, last = _seconds(row.get(start)), _seconds(row.get(end))
            if first is not None and last is not None and first <= last:
                spans.append({**row, "start": first, "end": last})
    return spans


# --- text ---------------------------------------------------------------------------------------


def _cells(line: str) -> list[str]:
    line = line.strip()
    return [cell.strip() for cell in line.strip("|").split("|")] if line.startswith("|") else []


def _line(value: Any) -> str:
    """One line of text: captions and claims may hold line breaks, control characters or lone surrogates."""
    if not isinstance(value, str):
        return ""
    return "".join(ch for ch in " ".join(value.split()) if unicodedata.category(ch) not in ("Cc", "Cs"))


def _clip(text: str, limit: int = _MAX_HINT_CHARS) -> str:
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _join(values: Iterable[Any]) -> str:
    """The distinct texts, in order."""
    return _clip(" / ".join(filter(None, dict.fromkeys(map(_line, values)))))
