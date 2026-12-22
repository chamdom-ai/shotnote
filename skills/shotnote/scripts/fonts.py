"""Pick the HUD font and measure text with it.

Reads font files (.ttf, .otf, .ttc, .otc) directly, so it needs neither fontconfig nor any
imaging library: names and weights to find a family, `cmap` to know which characters a font
has, `hmtx` to know how wide text is.
"""

from __future__ import annotations

import bisect
import difflib
import functools
import os
import re
import shutil
import struct
import subprocess
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterable, Iterator

from _common import ShotnoteError
from hud import HOLD_LABEL, PROMPT_LABEL, TAG_SEPARATOR, FontChoice

FONT_SUFFIXES = (".ttf", ".otf", ".ttc", ".otc")
_HUD_CHARACTERS = f"SHOT 0123456789/:.s–·…{PROMPT_LABEL}{HOLD_LABEL}{TAG_SEPARATOR}"


def is_invisible(char: str) -> bool:
    """Characters that legitimately draw nothing, so a font without them is not at fault."""
    return (
        char.isspace()
        or unicodedata.category(char) in ("Cf", "Cc")
        or 0xFE00 <= ord(char) <= 0xFE0F
        or 0xE0100 <= ord(char) <= 0xE01EF
    )


_MAX_TABLE = 4 * 2**20  # bytes; real tables of the kinds read here stay well below 1 MiB
_MAX_NAMES = 4096
_MAX_NAME_BYTES = 1024
_ENGLISH = 0x409
_MAC_ENCODINGS = {0: "mac_roman", 1: "shift_jis", 2: "big5", 3: "euc_kr", 25: "gb2312"}


# --- reading font files -------------------------------------------------------------------


@dataclass(frozen=True)
class Face:
    """One face of a font file, as listed in its name and OS/2 tables."""

    path: Path
    index: int
    family: str  # the family name libass matches a font loaded from this file by
    names: frozenset[str]  # normalized family, full and PostScript names in every language
    families: frozenset[str]  # the subset of `names` that are family names
    weight: int
    italic: bool
    width: int  # OS/2 usWidthClass, 5 is normal
    needs_instance: bool  # a variable font that is Regular only when asked to be, see _needs_instance

    @property
    def regularity(self) -> tuple[bool, int, int, bool, int]:
        """Sort key: upright, normal width and closest to weight 400 first, preferably without instancing."""
        weight = 400 if self.needs_instance else self.weight
        return (self.italic, abs(self.width - 5), abs(weight - 400), self.needs_instance, self.index)


def _name_key(name: str) -> str:
    return re.sub(r"[\s_-]+", "", unicodedata.normalize("NFKC", name)).casefold()


def _read_at(handle: BinaryIO, offset: int, size: int) -> bytes:
    if offset + size > os.fstat(handle.fileno()).st_size:
        raise ValueError("truncated font file")
    handle.seek(offset)
    return handle.read(size)


def _face_offsets(handle: BinaryIO) -> list[int]:
    header = _read_at(handle, 0, 12)
    if header[:4] == b"ttcf":
        count = struct.unpack(">L", header[8:12])[0]
        if not 0 < count <= 1024:
            raise ValueError("implausible number of faces")
        return list(struct.unpack(f">{count}L", _read_at(handle, 12, 4 * count)))
    if header[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
        return [0]
    raise ValueError("not a TrueType or OpenType font")


def _table_directory(handle: BinaryIO, offset: int) -> dict[bytes, tuple[int, int]]:
    count = struct.unpack(">H", _read_at(handle, offset + 4, 2))[0]
    raw = _read_at(handle, offset + 12, 16 * count)
    return {tag: (start, size) for tag, _, start, size in struct.iter_unpack(">4sLLL", raw)}


def _table(handle: BinaryIO, tables: dict[bytes, tuple[int, int]], tag: bytes) -> bytes:
    if tag not in tables:
        return b""
    offset, size = tables[tag]
    if size > _MAX_TABLE:
        raise ValueError(f"implausibly large {tag.decode('latin-1')} table")
    return _read_at(handle, offset, size)


def _needs_instance(handle: BinaryIO, tables: dict[bytes, tuple[int, int]]) -> bool:
    """Whether a variable font has a Regular weight but starts out at another, as Noto Sans KR does at Thin."""
    data = _table(handle, tables, b"fvar")
    if not data:
        return False
    first, _, count, size = struct.unpack(">4H", data[4:12])
    for at in range(first, first + count * size, max(size, 1)):
        tag, low, default, high = struct.unpack(">4s3l", data[at : at + 16])
        if tag == b"wght":
            return low <= 400 * 65536 <= high and abs(default - 400 * 65536) > 50 * 65536
    return False


def _damage_is_value_error(read):
    """The tables of a damaged font lead anywhere; callers only need to know that it is not usable."""
    @functools.wraps(read)
    def wrapper(*args, **kwargs):
        try:
            return read(*args, **kwargs)
        except (struct.error, LookupError, ArithmeticError) as exc:
            raise ValueError("damaged font file") from exc
    return wrapper


def _parse_names(data: bytes) -> list[tuple[int, int, int, str]]:
    """(platform, language, name id, text) for the family, full and PostScript name records."""
    if len(data) < 6:
        return []
    count, storage = struct.unpack(">HH", data[2:6])
    records = []
    for platform, encoding, language, name_id, size, start in struct.iter_unpack(
        ">6H", data[6 : 6 + 12 * min(count, _MAX_NAMES)]
    ):
        if name_id not in (1, 4, 6, 16) or size > _MAX_NAME_BYTES:
            continue
        codec = _MAC_ENCODINGS.get(encoding) if platform == 1 else "utf-16-be"
        raw = data[storage + start : storage + start + size]
        if not codec or not raw:
            continue
        text = raw.decode(codec, errors="ignore").strip("\x00 ")
        if text:
            records.append((platform, language, name_id, text))
    return records


def _libass_family(records: list[tuple[int, int, int, str]]) -> str:
    """libass matches Microsoft-platform family names (id 1), else the name FreeType reports."""
    microsoft = [(language, text) for platform, language, name_id, text in records
                 if platform == 3 and name_id == 1]
    if microsoft:
        return next((text for language, text in microsoft if language == _ENGLISH), microsoft[0][1])
    for wanted in (16, 1):
        found = [(language, text) for platform, language, name_id, text in records
                 if name_id == wanted and platform in (0, 1)]
        if found:
            return next((text for language, text in found if language == 0), found[0][1])
    return ""


@_damage_is_value_error
def read_faces(path: Path) -> list[Face]:
    """Every face in a font file. Raises ValueError or OSError when it is not a readable font."""
    faces = []
    with open(path, "rb") as handle:
        for index, offset in enumerate(_face_offsets(handle)):
            tables = _table_directory(handle, offset)
            records = _parse_names(_table(handle, tables, b"name"))
            family = _libass_family(records)
            if not family:
                continue
            os2, head = _table(handle, tables, b"OS/2"), _table(handle, tables, b"head")
            weight, width = struct.unpack(">HH", os2[4:8]) if len(os2) >= 8 else (400, 5)
            style = struct.unpack(">H", head[44:46])[0] if len(head) >= 46 else 0
            faces.append(
                Face(
                    path=path,
                    index=index,
                    family=family,
                    names=frozenset(_name_key(text) for *_, text in records),
                    families=frozenset(_name_key(text) for _, _, name_id, text in records if name_id in (1, 16)),
                    weight=weight,
                    italic=bool(style & 2),
                    width=width,
                    needs_instance=_needs_instance(handle, tables),
                )
            )
    if not faces:
        raise ValueError("the font has no family name")
    return faces


class FontMetrics:
    """Character coverage and advance widths of one face. All measures are fractions of 1 em."""

    @_damage_is_value_error
    def __init__(self, path: Path, index: int = 0):
        with open(path, "rb") as handle:
            offsets = _face_offsets(handle)
            if index >= len(offsets):
                raise ValueError(f"face {index} does not exist, the file has {len(offsets)}")
            tables = _table_directory(handle, offsets[index])
            head = _table(handle, tables, b"head")
            hhea = _table(handle, tables, b"hhea")
            os2 = _table(handle, tables, b"OS/2")
            if len(head) < 54 or len(hhea) < 36:
                raise ValueError("the font lacks its head or hhea table")
            self._em = struct.unpack(">H", head[18:20])[0] or 1000
            ascent, descent = struct.unpack(">hh", hhea[4:8])
            count = struct.unpack(">H", hhea[34:36])[0]
            hmtx = _table(handle, tables, b"hmtx")
            if not count or len(hmtx) < 4 * count:
                raise ValueError("the font has no advance widths")
            self._advances = struct.unpack(f">{'Hh' * count}", hmtx[: 4 * count])[::2]
            self._starts, self._ranges = _parse_cmap(_table(handle, tables, b"cmap"))
            self.needs_instance = _needs_instance(handle, tables)
        self.weight = struct.unpack(">H", os2[4:6])[0] if len(os2) >= 6 else 400
        typo = struct.unpack(">hh", os2[68:72]) if len(os2) >= 72 else (0, 0)
        if ascent == 0 and descent == 0:
            ascent, descent = typo
        self.ascent = ascent / self._em
        self.descent = -descent / self._em
        # libass scales a font so that these two, not the em, add up to the ASS font size.
        win = struct.unpack(">hh", os2[74:78]) if len(os2) >= 78 else (0, 0)
        if sum(win) != 0:
            self.win_ascent, self.win_descent = win[0] / self._em, win[1] / self._em
        else:
            self.win_ascent, self.win_descent = self.ascent, self.descent

    def _glyph(self, char: str) -> int:
        code = ord(char)
        position = bisect.bisect_right(self._starts, code) - 1
        if position < 0:
            return 0
        end, glyphs, first, step = self._ranges[position]
        if code > end:
            return 0
        if glyphs is None:
            return (first + (code - self._starts[position]) * step) & 0xFFFF
        return glyphs[code - self._starts[position]]

    def covers(self, char: str) -> bool:
        return self._glyph(char) != 0

    def advance(self, char: str) -> float:
        """Width of one character; an estimate for characters a fallback font will draw."""
        if unicodedata.combining(char) or (is_invisible(char) and not char.isspace()):
            return 0.0
        glyph = self._glyph(char)
        if glyph == 0:
            return 1.0 if unicodedata.east_asian_width(char) in ("W", "F") else 0.6
        return self._advances[min(glyph, len(self._advances) - 1)] / self._em

    def measure(self, text: str, size: float) -> float:
        """Width in pixels of `text` set at `size` pixels per em, without kerning."""
        return sum(map(self._cached_advance, text)) * size

    @functools.cached_property
    def _cached_advance(self):
        return functools.lru_cache(maxsize=None)(self.advance)


# One run of consecutive characters: (last character, glyph per character or None, first glyph, step).
_Range = tuple[int, "tuple[int, ...] | None", int, int]


def _parse_cmap(data: bytes) -> tuple[list[int], list[_Range]]:
    if len(data) < 4:
        raise ValueError("the font has no character map")
    count = struct.unpack(">H", data[2:4])[0]
    best, best_rank = None, -1
    for platform, encoding, offset in struct.iter_unpack(">HHL", data[4 : 4 + 8 * count]):
        fmt = struct.unpack(">H", data[offset : offset + 2])[0]
        unicode_table = platform == 0 or (platform == 3 and encoding in (1, 10))
        rank = {12: 3, 13: 2, 4: 1, 6: 0}.get(fmt, -1) if unicode_table else -1
        if rank > best_rank:
            best, best_rank = (fmt, offset), rank
    if best is None:
        raise ValueError("the font has no Unicode character map")
    fmt, offset = best
    ranges: list[tuple[int, _Range]] = []
    if fmt in (12, 13):
        groups = struct.unpack(">L", data[offset + 12 : offset + 16])[0]
        body = data[offset + 16 : offset + 16 + 12 * groups]
        for start, end, glyph in struct.iter_unpack(">LLL", body):
            ranges.append((start, (end, None, glyph, 1 if fmt == 12 else 0)))
    elif fmt == 6:
        first, size = struct.unpack(">HH", data[offset + 6 : offset + 10])
        glyphs = struct.unpack(f">{size}H", data[offset + 10 : offset + 10 + 2 * size])
        ranges.append((first, (first + size - 1, glyphs, 0, 0)))
    else:
        segments = struct.unpack(">H", data[offset + 6 : offset + 8])[0] // 2
        at = offset + 14
        ends = struct.unpack(f">{segments}H", data[at : at + 2 * segments])
        at += 2 * segments + 2
        starts = struct.unpack(f">{segments}H", data[at : at + 2 * segments])
        at += 2 * segments
        deltas = struct.unpack(f">{segments}H", data[at : at + 2 * segments])
        at += 2 * segments
        range_offsets = struct.unpack(f">{segments}H", data[at : at + 2 * segments])
        reached = -1
        for i, (start, end) in enumerate(zip(starts, ends)):
            # Segments ascend. Thousands that each span everything would take gigabytes to expand.
            if start == 0xFFFF or not reached < start <= end:
                continue
            reached = end
            if range_offsets[i] == 0:
                ranges.append((start, (end, None, start + deltas[i], 1)))
                continue
            first = at + 2 * i + range_offsets[i]
            size = end - start + 1
            raw = data[first : first + 2 * size]
            glyphs = struct.unpack(f">{len(raw) // 2}H", raw[: len(raw) // 2 * 2])
            glyphs += (0,) * (size - len(glyphs))
            glyphs = tuple((g + deltas[i]) & 0xFFFF if g else 0 for g in glyphs)
            ranges.append((start, (end, glyphs, 0, 0)))
    ranges.sort(key=lambda item: item[0])
    return [start for start, _ in ranges], [body for _, body in ranges]


@functools.lru_cache(maxsize=16)
def load_metrics(path: Path, index: int = 0) -> FontMetrics:
    try:
        return FontMetrics(path, index)
    except (OSError, ValueError) as exc:
        raise ShotnoteError(f"cannot read the font {path}: {exc}") from exc


# --- finding installed fonts --------------------------------------------------------------


def font_dirs() -> list[Path]:
    home = Path.home()
    if sys.platform == "darwin":
        dirs = [home / "Library/Fonts", Path("/Library/Fonts"), Path("/System/Library/Fonts")]
        # Fonts Apple ships as on-demand downloads (Nanum Gothic, PingFang) land here.
        dirs += sorted(Path("/System/Library/AssetsV2").glob("com_apple_MobileAsset_Font*"))
        return dirs
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        dirs = [Path(local) / "Microsoft/Windows/Fonts"] if local else []
        return dirs + [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"]
    data_home = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
    data_dirs = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    return [data_home / "fonts", home / ".fonts", *(Path(d) / "fonts" for d in data_dirs if d)]


def _font_files(dirs: Iterable[Path]) -> Iterator[Path]:
    seen = set()
    for top in dirs:
        # Font managers link whole folders in; a link may also lead back to a folder above it.
        for folder, subfolders, names in os.walk(top, followlinks=True):
            real = os.path.realpath(folder)
            if real in seen:
                subfolders.clear()
                continue
            seen.add(real)
            subfolders.sort()
            for name in sorted(names):
                path = Path(folder, name)
                if path.suffix.lower() in FONT_SUFFIXES:
                    yield path


@functools.lru_cache(maxsize=1)
def installed_faces() -> tuple[Face, ...]:
    faces: list[Face] = []
    for path in _font_files(font_dirs()):
        try:
            faces += read_faces(path)
        except (OSError, ValueError):
            continue  # an unreadable file among the system fonts is not the user's problem
    return tuple(faces)


def find_installed(name: str) -> Face | None:
    """The most regular face whose family is `name`; failing that, the face with that full name."""
    key = _name_key(name)
    faces = installed_faces()
    matches = [f for f in faces if key in f.families] or [f for f in faces if key in f.names]
    return min(matches, key=lambda f: f.regularity, default=None)


# --- choosing one -------------------------------------------------------------------------

_KOREAN, _JAPANESE, _CHINESE, _LATIN = "ko", "ja", "zh", "latin"

_DEFAULTS = {
    "darwin": {
        _KOREAN: ("Pretendard", "Pretendard Variable", "Nanum Gothic", "Apple SD Gothic Neo"),
        _JAPANESE: ("Hiragino Sans", "Hiragino Kaku Gothic ProN"),
        _CHINESE: ("PingFang SC", "Hiragino Sans GB", "Heiti SC"),
        _LATIN: ("Helvetica Neue", "Helvetica", "Arial", "Arial Unicode MS"),
    },
    "win32": {
        _KOREAN: ("Pretendard", "Pretendard Variable", "Malgun Gothic"),
        _JAPANESE: ("Yu Gothic", "Meiryo", "MS Gothic"),
        _CHINESE: ("Microsoft YaHei", "SimHei"),
        _LATIN: ("Segoe UI", "Arial", "Nirmala UI", "Leelawadee UI"),
    },
    "linux": {
        _KOREAN: ("Pretendard", "Pretendard Variable", "Noto Sans CJK KR", "Noto Sans KR", "NanumGothic"),
        _JAPANESE: ("Noto Sans CJK JP", "Noto Sans JP", "IPAGothic", "TakaoPGothic"),
        _CHINESE: ("Noto Sans CJK SC", "Noto Sans SC", "WenQuanYi Zen Hei"),
        _LATIN: ("Noto Sans", "DejaVu Sans", "Liberation Sans", "Noto Sans CJK KR"),
    },
}
_TRADITIONAL = {
    "PingFang SC": "PingFang TC",
    "Heiti SC": "Heiti TC",
    "Microsoft YaHei": "Microsoft JhengHei",
    "Noto Sans CJK SC": "Noto Sans CJK TC",
    "Noto Sans SC": "Noto Sans TC",
}


def _scripts(text: str, language: str) -> list[str]:
    """Font lists to try, most important first: the language's own, then the scripts in the text."""
    base = language.split("-")[0].lower()
    names = {unicodedata.name(ch, "").split(" ")[0] for ch in set(text)}
    found = []
    if "HANGUL" in names:
        found.append(_KOREAN)
    if names & {"HIRAGANA", "KATAKANA"}:
        found.append(_JAPANESE)
    if "CJK" in names and not found:
        found.append(base if base in (_JAPANESE, _KOREAN) else _CHINESE)
    if base in found:
        found.remove(base)
        found.insert(0, base)
    return [*found, _LATIN] if found else [_LATIN]


def _default_families(text: str, language: str, platform: str) -> list[str]:
    table = _DEFAULTS.get(platform, _DEFAULTS["linux"])
    names = [name for script in _scripts(text, language) for name in table[script]]
    if re.search(r"-(Hant|TW|HK|MO)\b", language, re.IGNORECASE):
        names = [_TRADITIONAL.get(name, name) for name in names]
    return list(dict.fromkeys(names))


def _needed(text: str) -> set[str]:
    """Characters a text font should have: anything visible except emoji, symbols and unassigned codes."""
    return {
        ch for ch in set(text) | set(_HUD_CHARACTERS)
        if not is_invisible(ch) and unicodedata.category(ch) not in ("Cn", "Co", "Cs", "Mn", "So", "Sk")
    }


def _fc_match(language: str) -> Face | None:
    tool = shutil.which("fc-match")
    if not tool:
        return None
    pattern = f"sans-serif:lang={language.split('-')[0].lower()}"
    try:
        out = subprocess.run([tool, "-f", "%{file}\n%{index}\n", pattern],
                             capture_output=True, text=True, encoding="utf-8", timeout=30).stdout.splitlines()
        faces = read_faces(Path(out[0]))
        # The upper half of a fontconfig index numbers the named instances of a variable font.
        wanted = int(out[1]) & 0xFFFF
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None
    return next((f for f in faces if f.index == wanted), faces[0])


def _explicit(spec: str) -> FontChoice:
    path = Path(spec).expanduser()
    if path.is_file():
        path = path.resolve()
        try:
            face = min(read_faces(path), key=lambda f: f.regularity)
            load_metrics(path, face.index)
        except (OSError, ValueError, ShotnoteError) as exc:
            raise ShotnoteError(f"--font {spec!r} is not a usable .ttf, .otf or .ttc font: {exc}") from exc
        return FontChoice(face.family, path, face.index, "--font file")
    if path.suffix.lower() in FONT_SUFFIXES or os.sep in spec:
        raise ShotnoteError(f"--font file not found: {spec}")
    face = find_installed(spec)
    if face is None:
        families = {f.family for f in installed_faces() if not f.family.startswith(".")}
        close = difflib.get_close_matches(spec, families, n=3, cutoff=0.6)
        hint = f" Did you mean {' or '.join(repr(c) for c in close)}?" if close else ""
        raise ShotnoteError(
            f"--font {spec!r} is not an installed font family.{hint} "
            "Pass a family name as your system lists it, or the path of a .ttf, .otf or .ttc file."
        )
    return FontChoice(face.family, face.path, face.index, "--font")


def resolve_font(spec: str | None, text: str, language: str) -> FontChoice:
    """The font named by --font, or the system's default Sans that covers `text` best."""
    if spec:
        return _explicit(spec)

    needed = _needed(text)
    best: tuple[int, bool, Face] | None = None

    def consider(face: Face | None) -> bool:
        nonlocal best
        if face is None:
            return False
        try:
            metrics = load_metrics(face.path, face.index)
        except ShotnoteError:
            return False
        lacking = sum(not metrics.covers(ch) for ch in needed)
        # Not every renderer can draw a font that needs instancing, so one that does not goes first.
        if best is None or (lacking, face.needs_instance) < best[:2]:
            best = (lacking, face.needs_instance, face)
        return lacking == 0 and not face.needs_instance

    platform = sys.platform if sys.platform in _DEFAULTS else "linux"
    complete = any(consider(find_installed(name)) for name in _default_families(text, language, platform))
    if not complete:
        consider(_fc_match(language))
    if best is None:
        # None of the usual fonts is installed: any upright face is better than no HUD.
        any(consider(face) for face in installed_faces() if face.regularity[:2] == (False, 0))
    if best is None:
        raise ShotnoteError(
            "no usable font was found on this system. Install one (Debian/Ubuntu: sudo apt install fonts-noto-cjk) "
            "or pass --font with the path of a .ttf, .otf or .ttc file."
        )
    face = best[2]
    return FontChoice(face.family, face.path, face.index, f"system default for {language}")
