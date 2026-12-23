"""Shared helpers for the shotnote scripts. Python 3.10+ standard library only."""

from __future__ import annotations

import functools
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, NoReturn, Sequence

SKILL_DIR = Path(__file__).resolve().parent.parent
TAXONOMY_PATH = SKILL_DIR / "references" / "cinematography-taxonomy.md"

EXIT_INVALID = 1
EXIT_USAGE = 2

# Shots shorter than this are fast cuts: study mode pauses or slows them and prompts.md marks them.
FAST_CUT_SECONDS = 1.2

# Limits on what a shot's annotation says, shared by the validator and the HUD's line budgets.
TAG_MAX_CHARS = 40
EXPLANATION_MAX_COLUMNS = 200  # display columns: a CJK character counts as 2
PROMPT_MAX_CHARS = 200

# A term on the HUD reads "name(Tag: meaning)". Limits in display columns (a CJK character counts as 2).
TERM_NAME_MAX_COLUMNS = 30
TERM_MEANING_MAX_COLUMNS = 50
TERM_LINE_COLUMNS = 150  # what two HUD lines of a 16:9 video hold; a longer term line shrinks, then loses its last term

# What render_overlay.py writes beside annotations.json in each mode; the exported documents name them.
OUTPUT_NAMES = {"overlay": "annotated.mp4", "study": "study.mp4"}

# Python 3.14 parses JSON of any depth, but printing or writing the result again still overflows.
_MAX_JSON_DEPTH = 100

# Escape what the console cannot encode instead of crashing: a legacy code page on Windows, or half of
# a split emoji anywhere, which the "surrogateescape" of the C locale rejects too. stderr always escapes.
if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(errors="backslashreplace")

# Homebrew's default `ffmpeg` formula ships without libass; the full build is keg-only.
_KEG_ONLY_FFMPEG = (
    "/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg",
    "/usr/local/opt/ffmpeg-full/bin/ffmpeg",
    "/home/linuxbrew/.linuxbrew/opt/ffmpeg-full/bin/ffmpeg",
)

_FILTER_HELP = {
    "ass": (
        "This ffmpeg was built without libass, which draws the HUD.\n"
        "  macOS (Homebrew): brew install ffmpeg-full   (found automatically once installed)\n"
        "  Debian/Ubuntu:    sudo apt install ffmpeg\n"
        "  Windows:          winget install Gyan.FFmpeg  (the 'full' build)\n"
        "Or point at a libass-enabled binary with --ffmpeg PATH or SHOTNOTE_FFMPEG."
    ),
}


class ShotnoteError(Exception):
    """A problem the user can act on. CLIs print the message and exit with EXIT_USAGE."""


def die(message: str, code: int = EXIT_USAGE) -> NoReturn:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(code)


def run(cmd: Sequence[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run a command, capturing text output. A non-zero exit raises ShotnoteError with the stderr tail."""
    try:
        # ffmpeg reads keystrokes from an inherited stdin, which can stop it or stall a background job.
        proc = subprocess.run(
            list(cmd), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
    except OSError as exc:
        raise ShotnoteError(f"could not run {cmd[0]}: {exc}") from exc
    if check and proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-15:])
        raise ShotnoteError(f"{Path(cmd[0]).name} failed (exit {proc.returncode})" + (f":\n{tail}" if tail else ""))
    return proc


@functools.lru_cache(maxsize=None)
def _ffmpeg_listing(ffmpeg: str, flag: str) -> frozenset[str]:
    out = run([ffmpeg, "-hide_banner", flag]).stdout
    names = set()
    for line in out.splitlines():
        parts = line.split()
        # Rows look like " TS overlay  VV->V  desc" / " V....D libx264  desc"; headers lack the flag column.
        if len(parts) >= 2 and re.fullmatch(r"[A-Z.|]{2,6}", parts[0]) and parts[1] != "=":
            names.add(parts[1])
    return frozenset(names)


def ffmpeg_filters(ffmpeg: str) -> frozenset[str]:
    return _ffmpeg_listing(ffmpeg, "-filters")


def ffmpeg_encoders(ffmpeg: str) -> frozenset[str]:
    return _ffmpeg_listing(ffmpeg, "-encoders")


def _resolve_binary(value: str, label: str) -> str:
    found = shutil.which(value)
    if not found:
        raise ShotnoteError(f"{label} {value!r} is not an executable file")
    return found


def find_ffmpeg(explicit: str | None = None, *, require_filters: Sequence[str] = ()) -> str:
    """Locate ffmpeg: --ffmpeg, then $SHOTNOTE_FFMPEG, then PATH, then keg-only Homebrew builds.

    An explicit or environment choice is never replaced by another binary: if it lacks a
    required filter the error says so. Otherwise the first candidate with every filter wins.
    """
    pinned = explicit or os.environ.get("SHOTNOTE_FFMPEG")
    if pinned:
        label = "--ffmpeg" if explicit else "SHOTNOTE_FFMPEG"
        candidates = [_resolve_binary(pinned, label)]
    else:
        candidates = [p for p in (shutil.which("ffmpeg"), *_KEG_ONLY_FFMPEG) if p and Path(p).is_file()]
        if not candidates:
            raise ShotnoteError(
                "ffmpeg was not found. Install it (https://ffmpeg.org/download.html) "
                "or pass --ffmpeg PATH / set SHOTNOTE_FFMPEG."
            )
    problems: list[str] = []
    for candidate in candidates:
        try:
            missing = [f for f in require_filters if f not in ffmpeg_filters(candidate)]
        except ShotnoteError as exc:
            problems.append(f"{candidate} does not run: {exc}")
            continue
        if not missing:
            return candidate
        help_text = "\n".join(_FILTER_HELP.get(f, f"The ffmpeg filter '{f}' is required.") for f in missing)
        problems.append(f"{candidate} lacks the filter(s): {', '.join(missing)}.\n{help_text}")
    raise ShotnoteError(problems[0])


def find_ffprobe(ffmpeg: str | None = None) -> str:
    """Locate ffprobe: $SHOTNOTE_FFPROBE, then next to the chosen ffmpeg (or $SHOTNOTE_FFMPEG), then PATH."""
    env = os.environ.get("SHOTNOTE_FFPROBE")
    if env:
        return _resolve_binary(env, "SHOTNOTE_FFPROBE")
    ffmpeg = ffmpeg or shutil.which(os.environ.get("SHOTNOTE_FFMPEG", ""))
    if ffmpeg:
        sibling = Path(ffmpeg).with_name("ffprobe" + Path(ffmpeg).suffix)
        if sibling.is_file():
            return str(sibling)
    found = shutil.which("ffprobe")
    if not found:
        raise ShotnoteError("ffprobe was not found. It ships with ffmpeg; set SHOTNOTE_FFPROBE to its path.")
    return found


@dataclass(frozen=True)
class VideoInfo:
    duration: float
    width: int  # display size, after pixel aspect ratio and rotation
    height: int
    fps: Fraction
    has_audio: bool
    rotation: int  # degrees clockwise the player applies: 0, 90, 180, 270


def _last_packet_end(source: Sequence[str], ffprobe: str, stream: int, frame_seconds: float) -> float:
    """When the last picture of a stream leaves the screen, on the file's own clock; 0 when it has no timestamps.

    source: the input arguments for ffprobe, the file last.
    """
    out = run(
        [ffprobe, "-v", "error", "-select_streams", str(stream),
         "-show_entries", "packet=pts_time,duration_time", "-of", "csv=p=0", *source]
    ).stdout
    end = 0.0
    for line in out.splitlines():
        start, length, *_ = [*line.split(","), ""]
        try:
            shown_at = float(start)
        except ValueError:
            continue
        try:
            end = max(end, shown_at + float(length))
        except ValueError:
            end = max(end, shown_at + frame_seconds)
    return end


def probe_video(
    path: str | os.PathLike[str], ffprobe: str | None = None, *, input_options: Sequence[str] = ()
) -> VideoInfo:
    """input_options: ffprobe options that apply every time the file is opened, e.g. -format_whitelist."""
    path = Path(path)
    if not path.is_file():
        raise ShotnoteError(f"video not found: {path}")
    ffprobe = ffprobe or find_ffprobe()
    # Absolute, because ffprobe reads a relative "-a.mp4" as an option and "ep1:a.mp4" as a protocol.
    source = [*input_options, os.path.abspath(path)]
    proc = run([ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", *source])
    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams", [])
    video = next(
        (s for s in streams
         if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")),
        None,
    )
    if video is None:
        raise ShotnoteError(f"no video stream in {path}")

    def ratio(key: str) -> Fraction:
        try:
            value = Fraction(video.get(key, "0/1").replace(":", "/"))
        except (ValueError, ZeroDivisionError):
            return Fraction(0)
        return value if value > 0 else Fraction(0)

    fps = ratio("avg_frame_rate") or ratio("r_frame_rate")
    if not fps:
        raise ShotnoteError(f"could not read a frame rate from {path}")

    rotation = 0
    for side in video.get("side_data_list", []):
        if "rotation" in side:
            rotation = -int(round(float(side["rotation"]))) % 360
    width, height = int(video.get("width") or 0), int(video.get("height") or 0)
    if width <= 0 or height <= 0:
        raise ShotnoteError(f"could not read a frame size from {path}")
    width = max(1, round(width * (ratio("sample_aspect_ratio") or 1)))
    if rotation in (90, 270):
        width, height = height, width

    duration = 0.0
    for raw in (data.get("format", {}).get("duration"), video.get("duration")):
        try:
            duration = max(duration, float(raw))
        except (TypeError, ValueError):
            continue
    if duration <= 0:
        # Browsers and other live recorders never go back to write the length into the header.
        start = float(data.get("format", {}).get("start_time") or 0)
        duration = _last_packet_end(source, ffprobe, video["index"], float(1 / fps)) - start
    if duration <= 0:
        raise ShotnoteError(f"could not read a duration from {path}")

    return VideoInfo(
        duration=duration,
        width=width,
        height=height,
        fps=fps,
        has_audio=any(s.get("codec_type") == "audio" for s in streams),
        rotation=rotation,
    )


def format_timecode(seconds: float, *, hours: bool = False) -> str:
    """12.34 -> '00:12.34'; with hours (or from one hour up) -> '1:02:03.40'.

    Hundredths, because fast cuts last a few frames: at tenths a 0.21 s shot and a 0.29 s shot read the same.
    """
    hundredths = int(round(max(0.0, seconds) * 100))
    whole, part = divmod(hundredths, 100)
    minutes, secs = divmod(whole, 60)
    if hours or minutes >= 60:
        hrs, minutes = divmod(minutes, 60)
        return f"{hrs}:{minutes:02d}:{secs:02d}.{part:02d}"
    return f"{minutes:02d}:{secs:02d}.{part:02d}"


def display_width(text: str) -> int:
    """Columns the text takes in a monospace-like layout: wide East Asian characters count 2.

    Combining marks, joiners and the vowels and finals of decomposed Hangul take none.
    """
    width = 0
    for ch in text:
        if (
            unicodedata.combining(ch)
            or unicodedata.category(ch) in ("Mn", "Me", "Cf")
            or "\u1160" <= ch <= "\u11ff"
        ):
            continue
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def _nested_deeper_than(limit: int, value: Any) -> bool:
    level = [value] if isinstance(value, (dict, list)) else []
    for _ in range(limit):
        if not level:
            return False
        level = [
            child
            for item in level
            for child in (item.values() if isinstance(item, dict) else item)
            if isinstance(child, (dict, list))
        ]
    return bool(level)


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """json keeps the last of two equal keys, which would drop what the first one said without a word."""
    keys = dict(pairs)
    if len(keys) != len(pairs):
        seen: set[str] = set()
        repeated = next(key for key, _ in pairs if key in seen or seen.add(key))
        raise ValueError(f"the key {repeated!r} appears twice in one object")
    return keys


def load_json(path: str | os.PathLike[str]) -> Any:
    too_deep = f"{path} is nested more than {_MAX_JSON_DEPTH} levels deep"
    try:
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle, object_pairs_hook=_unique_keys)
    except OSError as exc:
        raise ShotnoteError(f"cannot read {path}: {exc.strerror or exc}") from exc
    except UnicodeDecodeError as exc:
        raise ShotnoteError(f"{path} is not a UTF-8 text file") from exc
    except RecursionError as exc:
        raise ShotnoteError(too_deep) from exc
    # ValueError: json also raises it bare, for integers past Python's digit limit.
    except ValueError as exc:
        raise ShotnoteError(f"{path} is not valid JSON: {exc}") from exc
    if _nested_deeper_than(_MAX_JSON_DEPTH, data):
        raise ShotnoteError(too_deep)
    return data


def write_json(path: str | os.PathLike[str], data: Any) -> None:
    """Write the whole file or leave the one that is there untouched."""
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    try:
        content = text.encode("utf-8")
    except UnicodeEncodeError as exc:
        line = text[text.rfind("\n", 0, exc.start) + 1 : text.index("\n", exc.start)].strip().rstrip(",")
        shown = line.encode("utf-8", "backslashreplace").decode("utf-8")
        raise ShotnoteError(
            f"cannot write {path}: {shown} is not valid Unicode text; rename the file or correct the value"
        ) from exc
    try:
        target = Path(os.path.realpath(path))  # so that a symlink keeps pointing at the file
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(f".shotnote-{os.getpid()}.part")
        try:
            partial.write_bytes(content)
            os.replace(partial, target)
        finally:
            partial.unlink(missing_ok=True)
    except OSError as exc:
        raise ShotnoteError(f"cannot write {path}: {exc.strerror or exc}") from exc
    except UnicodeEncodeError as exc:
        raise ShotnoteError(f"cannot write {path}: the path is not valid Unicode text") from exc


def normalize_term(term: str) -> str:
    """Key for matching tags: 'Dolly-In', 'dolly in' and 'Dolly In' are the same term."""
    return re.sub(r"[^a-z0-9]+", "", term.casefold())


@dataclass(frozen=True)
class Term:
    name: str
    category: str
    aliases: tuple[str, ...]
    explanation: str
    prompt: str
    short: str = ""  # a few plain English words for the HUD, e.g. "camera looks up at the subject"


def glossary_fields(value: Any) -> dict[str, str]:
    """A `glossary` value of annotations.json as its three texts; a bare string is the definition."""
    if isinstance(value, str):
        return {"name": "", "meaning": "", "definition": value.strip()}
    fields = value if isinstance(value, dict) else {}
    return {
        key: fields[key].strip() if isinstance(fields.get(key), str) else ""
        for key in ("name", "meaning", "definition")
    }


class Taxonomy:
    """Terms parsed from cinematography-taxonomy.md.

    Each `## Category` section holds one table that starts with the column `Term` and also has
    `Also called`, `Plain explanation`, `Prompt keywords` and, optionally, `In short`.
    """

    def __init__(self, terms: Sequence[Term]):
        self.terms = list(terms)
        self._index: dict[str, Term] = {}
        for term in self.terms:
            for key in (term.name, *term.aliases):
                self._index.setdefault(normalize_term(key), term)
        self._index.pop("", None)  # names without ASCII letters or digits all normalize to ""

    def lookup(self, tag: str) -> Term | None:
        return self._index.get(normalize_term(tag))

    def __len__(self) -> int:
        return len(self.terms)


_TERM_COLUMNS = frozenset({"term", "also called", "plain explanation", "prompt keywords"})


def _table_cells(line: str) -> list[str]:
    cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().removeprefix("|"))]
    if not cells[-1]:  # what follows the closing pipe
        cells.pop()
    return cells


def load_taxonomy(path: str | os.PathLike[str] | None = None) -> Taxonomy:
    path = Path(path) if path else TAXONOMY_PATH
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ShotnoteError(f"cannot read taxonomy {path}: {exc.strerror or exc}") from exc
    except UnicodeDecodeError as exc:
        raise ShotnoteError(f"{path} is not a UTF-8 text file") from exc
    terms: list[Term] = []
    category = ""
    columns: dict[str, int] | None = None  # header -> position, inside a term table
    for line in text.splitlines():
        if line.startswith("## "):
            category, columns = line[3:].strip(), None
            continue
        if not line.lstrip().startswith("|"):
            columns = None
            continue
        cells = _table_cells(line)
        if cells and cells[0].casefold() == "term":
            headers = {cell.casefold(): position for position, cell in enumerate(cells)}
            columns = headers if _TERM_COLUMNS <= headers.keys() else None
            continue
        if columns is None or len(cells) <= max(columns[c] for c in _TERM_COLUMNS) or set(cells[0]) <= set("-: "):
            continue
        row = {header: cells[position] for header, position in columns.items() if position < len(cells)}
        aliases = tuple(a.strip() for a in re.split(r"[,;]", row["also called"]) if a.strip(" -–—"))
        terms.append(Term(
            row["term"].strip("*`"), category, aliases,
            row["plain explanation"], row["prompt keywords"].strip("`"), row.get("in short", ""),
        ))
    if not terms:
        raise ShotnoteError(f"no terms found in taxonomy {path}")
    return Taxonomy(terms)
