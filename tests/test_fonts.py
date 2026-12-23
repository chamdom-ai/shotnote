"""Font selection and font-file parsing, mostly against tiny fonts built here."""

from __future__ import annotations

import os
import random
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  (puts the scripts on sys.path)

import fonts
import hud_ass
from _common import ShotnoteError

APPLE_GOTHIC = Path("/System/Library/Fonts/AppleSDGothicNeo.ttc")
LATIN = "".join(map(chr, range(0x20, 0x7F))) + "–·…’“”"
HANGUL = "로우앵글천천히"
KANA = "カメラを低く"
HAN = "把摄像机放低"


def _cmap(glyphs: dict[int, int], fmt: int) -> bytes:
    codes = sorted(glyphs)
    if fmt == 12:
        body = b"".join(struct.pack(">LLL", c, c, glyphs[c]) for c in codes)
        table = struct.pack(">HHLLL", 12, 0, 16 + len(body), 0, len(codes)) + body
        return struct.pack(">HHHHL", 0, 1, 3, 10, 12) + table
    # Format 4, one segment per character; odd segments go through the glyph array to cover both paths.
    ends = [*codes, 0xFFFF]
    count = len(ends)
    offsets, array = [], []
    for position, code in enumerate(ends):
        if position % 2 and code != 0xFFFF:
            offsets.append(2 * (count - position + len(array)))
            array.append(glyphs[code])
        else:
            offsets.append(0)
    deltas = [0 if offset else (glyphs.get(code, 0) - code) & 0xFFFF for code, offset in zip(ends, offsets)]
    pack = lambda values: struct.pack(f">{len(values)}H", *values)  # noqa: E731
    body = pack(ends) + b"\0\0" + pack(ends) + pack(deltas) + pack(offsets) + pack(array)
    table = struct.pack(">HHHHHHH", 4, 14 + len(body), 0, 2 * count, 0, 0, 0) + body
    return struct.pack(">HHHHL", 0, 1, 3, 1, 12) + table


def _weight_axis(low: int, default: int, high: int) -> bytes:
    axis = struct.pack(">4s3lHH", b"wght", low << 16, default << 16, high << 16, 0, 256)
    return struct.pack(">8H", 1, 0, 16, 2, 1, len(axis), 0, 8) + axis


def _sfnt(
    family: str, chars: str, *, weight: int = 400, fmt: int = 4, width: int = 500, at: int = 0,
    replace: dict[bytes, bytes] | None = None,
) -> bytes:
    """A font with no outlines, complete enough for everything fonts.py reads. `at`: offset in the file."""
    glyphs = {ord(ch): n for n, ch in enumerate(dict.fromkeys(chars), start=1)}
    names = [(1, family), (4, f"{family} {weight}"), (6, f"{family.replace(' ', '')}-{weight}")]
    strings, records = b"", b""
    for name_id, text in names:
        raw = text.encode("utf-16-be")
        records += struct.pack(">6H", 3, 1, 0x409, name_id, len(raw), len(strings))
        strings += raw
    os2 = bytearray(78)
    struct.pack_into(">HH", os2, 4, weight, 5)
    struct.pack_into(">hh", os2, 74, 900, 300)
    head = bytearray(54)
    struct.pack_into(">H", head, 18, 1000)
    hhea = bytearray(36)
    struct.pack_into(">hh", hhea, 4, 800, -200)
    struct.pack_into(">H", hhea, 34, 2)
    tables = {
        b"OS/2": bytes(os2),
        b"cmap": _cmap(glyphs, fmt),
        b"head": bytes(head),
        b"hhea": bytes(hhea),
        b"hmtx": struct.pack(">HhHh", 250, 0, width, 0),  # .notdef, then every other glyph
        b"name": struct.pack(">HHH", 0, len(names), 6 + len(records)) + records + strings,
        **(replace or {}),
    }
    directory, body = b"", b""
    start = at + 12 + 16 * len(tables)
    for tag, data in tables.items():
        directory += struct.pack(">4sLLL", tag, 0, start + len(body), len(data))
        body += data + b"\0" * (-len(data) % 4)
    return b"\x00\x01\x00\x00" + struct.pack(">HHHH", len(tables), 0, 0, 0) + directory + body


def _collection(*faces: dict) -> bytes:
    header, body = 12 + 4 * len(faces), b""
    offsets = []
    for face in faces:
        offsets.append(header + len(body))
        body += _sfnt(at=header + len(body), **face)
    return b"ttcf" + struct.pack(">HHL", 1, 0, len(faces)) + struct.pack(f">{len(faces)}L", *offsets) + body


class FontCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.addCleanup(fonts.installed_faces.cache_clear)

    def write(self, name: str, data: bytes) -> Path:
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def install(self, platform: str, **families: str) -> None:
        """Pretend to be `platform` with exactly these fonts installed (underscores stand for spaces)."""
        for name, chars in families.items():
            self.write(f"installed/{name}.ttf", _sfnt(name.replace("_", " "), chars))
        fonts.installed_faces.cache_clear()
        for patch in (
            mock.patch.object(sys, "platform", platform),
            mock.patch.object(fonts, "font_dirs", lambda: [self.folder / "installed"]),
            mock.patch.object(fonts.shutil, "which", lambda name: None),
        ):
            patch.start()
            self.addCleanup(patch.stop)


class DefaultFontTests(FontCase):
    def test_macos_korean_order(self):
        full = LATIN + HANGUL
        self.install("darwin", Pretendard=full, Nanum_Gothic=full, Apple_SD_Gothic_Neo=full, Helvetica_Neue=LATIN)
        self.assertEqual(fonts.resolve_font(None, HANGUL, "ko").family, "Pretendard")
        (self.folder / "installed/Pretendard.ttf").unlink()
        fonts.installed_faces.cache_clear()
        self.assertEqual(fonts.resolve_font(None, HANGUL, "ko").family, "Nanum Gothic")
        (self.folder / "installed/Nanum_Gothic.ttf").unlink()
        fonts.installed_faces.cache_clear()
        self.assertEqual(fonts.resolve_font(None, HANGUL, "ko").family, "Apple SD Gothic Neo")

    def test_windows_picks_by_language(self):
        self.install("win32", Malgun_Gothic=LATIN + HANGUL + HAN, Yu_Gothic=LATIN + KANA + HAN,
                     Meiryo=LATIN + KANA, Microsoft_YaHei=LATIN + HAN, Segoe_UI=LATIN + "é")
        for text, language, family in (
            (HANGUL, "ko", "Malgun Gothic"),
            (KANA, "ja", "Yu Gothic"),
            (HAN, "zh", "Microsoft YaHei"),
            (HAN, "ja", "Yu Gothic"),
            ("Low angle", "en", "Segoe UI"),
            ("Contre-plongée", "fr", "Segoe UI"),
            (HANGUL, "en", "Malgun Gothic"),
        ):
            with self.subTest(text=text, language=language):
                self.assertEqual(fonts.resolve_font(None, text, language).family, family)

    def test_a_preferred_font_without_the_characters_is_passed_over(self):
        self.install("linux", Pretendard=LATIN + HANGUL, Noto_Sans_CJK_KR=LATIN + HANGUL + "ア")
        self.assertEqual(fonts.resolve_font(None, HANGUL, "ko").family, "Pretendard")
        self.assertEqual(fonts.resolve_font(None, HANGUL + "ア", "ko").family, "Noto Sans CJK KR")

    def test_the_words_of_the_hud_itself_count(self):
        self.install("linux", Pretendard=LATIN, Noto_Sans_CJK_KR=LATIN + "용어")
        self.assertEqual(fonts.resolve_font(None, "Low angle", "ko").family, "Noto Sans CJK KR")

    def test_emoji_do_not_disqualify_a_font(self):
        self.install("linux", Pretendard=LATIN + HANGUL, NanumGothic=LATIN + HANGUL)
        self.assertEqual(fonts.resolve_font(None, HANGUL + "🎬👍🏽", "ko").family, "Pretendard")

    def test_an_unlisted_font_is_used_when_it_is_all_there_is(self):
        self.install("linux", Mystery_Sans=LATIN)
        choice = fonts.resolve_font(None, "Low angle", "en")
        self.assertEqual(choice.family, "Mystery Sans")
        self.assertTrue(choice.path.is_file())

    def test_no_fonts_at_all_says_what_to_do(self):
        self.install("linux")
        with self.assertRaisesRegex(ShotnoteError, "--font"):
            fonts.resolve_font(None, "Low angle", "en")

    @unittest.skipIf(sys.platform == "win32", "the stand-in fc-match is a shell script")
    def test_fc_match_answers_when_the_usual_fonts_are_missing(self):
        self.install("linux")
        path = self.write("elsewhere/odd.ttf", _sfnt("Odd Sans", LATIN))
        tool = self.write("fc-match", f"#!/bin/sh\nprintf '%s\\n0\\n' '{path}'\n".encode())
        tool.chmod(0o755)
        with mock.patch.object(fonts.shutil, "which", lambda name: str(tool)):
            self.assertEqual(fonts.resolve_font(None, "Low angle", "en").path, path)


class FontFolderTests(FontCase):
    """The real font folders of each system, found through the platform name and the environment."""

    def on(self, platform: str, **environment: str) -> None:
        fonts.installed_faces.cache_clear()
        home = str(self.folder / "home")
        for patch in (
            mock.patch.object(sys, "platform", platform),
            mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home, **environment}),
            mock.patch.object(fonts.shutil, "which", lambda name: None),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def assert_found(self, *places: str) -> None:
        for number, place in enumerate(places):
            self.write(f"{place}/face{number}.ttf", _sfnt(f"Placed Sans {number}", LATIN))
        for number, place in enumerate(places):
            with self.subTest(place):
                face = fonts.find_installed(f"Placed Sans {number}")
                self.assertIsNotNone(face, f"{place} is not searched")
                self.assertEqual(face.path.parent, self.folder / place)

    def test_windows(self):
        self.on("win32", WINDIR=str(self.folder / "win"), LOCALAPPDATA=str(self.folder / "local"))
        self.assert_found("win/Fonts", "local/Microsoft/Windows/Fonts")

    def test_linux(self):
        shares = os.pathsep.join(str(self.folder / name) for name in ("usr/local/share", "usr/share"))
        if os.pathsep != ":":
            self.skipTest("the folders on this system cannot be listed with colons")
        self.on("linux", XDG_DATA_HOME="", XDG_DATA_DIRS=shares)
        self.assert_found("home/.local/share/fonts", "home/.fonts", "usr/local/share/fonts/deep/down", "usr/share/fonts")

    def test_linux_with_its_own_data_home(self):
        self.on("linux", XDG_DATA_HOME=str(self.folder / "data"), XDG_DATA_DIRS="/nowhere")
        self.assert_found("data/fonts")

    def test_macos(self):
        self.on("darwin")
        self.assert_found("home/Library/Fonts")

    def test_linked_folders_are_followed_once(self):
        self.on("linux", XDG_DATA_HOME=str(self.folder / "data"), XDG_DATA_DIRS="/nowhere")
        self.write("elsewhere/linked.ttf", _sfnt("Linked Sans", LATIN))
        self.write("data/fonts/plain.ttf", _sfnt("Plain Sans", LATIN))
        try:
            (self.folder / "data/fonts/more").symlink_to(self.folder / "elsewhere", target_is_directory=True)
            (self.folder / "elsewhere/back").symlink_to(self.folder / "data/fonts", target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        self.assertEqual(sorted(face.family for face in fonts.installed_faces()), ["Linked Sans", "Plain Sans"])


class VariableFontTests(FontCase):
    """A variable font that starts out Thin. libass can only draw it like that."""

    def test_which_fonts_need_an_instance(self):
        for name, table, expected in (
            ("static", {}, False),
            ("thin first", {b"fvar": _weight_axis(100, 100, 900)}, True),
            ("regular first", {b"fvar": _weight_axis(45, 400, 920)}, False),
            ("no regular", {b"fvar": _weight_axis(700, 700, 900)}, False),
        ):
            with self.subTest(name):
                path = self.write("v.ttf", _sfnt("V Sans", LATIN, weight=100, replace=table))
                self.assertEqual(fonts.read_faces(path)[0].needs_instance, expected)
                self.assertEqual(fonts.FontMetrics(path).needs_instance, expected)

    def test_a_static_face_goes_first(self):
        self.install("linux")
        thin = {b"fvar": _weight_axis(100, 100, 900)}
        self.write("installed/a.ttf", _sfnt("Noto Sans KR", LATIN + HANGUL, weight=100, replace=thin))
        self.assertEqual(fonts.resolve_font(None, HANGUL, "ko").path.name, "a.ttf")
        self.write("installed/nanum.ttf", _sfnt("NanumGothic", LATIN + HANGUL))
        fonts.installed_faces.cache_clear()
        self.assertEqual(fonts.resolve_font(None, HANGUL, "ko").family, "NanumGothic")
        self.write("installed/b.ttf", _sfnt("Noto Sans KR", LATIN + HANGUL))
        fonts.installed_faces.cache_clear()
        self.assertEqual(fonts.resolve_font(None, HANGUL, "ko").path.name, "b.ttf")
        self.assertEqual(fonts.resolve_font("Noto Sans KR", HANGUL, "ko").path.name, "b.ttf")

    def test_libass_refuses_it_instead_of_drawing_hairlines(self):
        path = self.write("v.ttf", _sfnt("V Sans", LATIN, weight=100, replace={b"fvar": _weight_axis(100, 100, 900)}))
        with self.assertRaisesRegex(hud_ass.CannotDraw, "variable font"):
            hud_ass.install_font(fonts.resolve_font(str(path), "x", "en"), self.folder)


class ExplicitFontTests(FontCase):
    def test_file_path(self):
        path = self.write("my 'odd' font (1).ttf", _sfnt("House Sans", LATIN))
        choice = fonts.resolve_font(str(path), "x", "en")
        self.assertEqual((choice.family, choice.path, choice.index), ("House Sans", path.resolve(), 0))

    def test_collection_uses_its_regular_face(self):
        path = self.write("house.ttc", _collection(
            {"family": "House Sans", "chars": LATIN, "weight": 700},
            {"family": "House Sans", "chars": LATIN, "weight": 400},
        ))
        self.assertEqual(fonts.resolve_font(str(path), "x", "en").index, 1)

    def test_family_name_ignores_case_and_spaces(self):
        self.install("linux", House_Sans=LATIN)
        self.assertEqual(fonts.resolve_font("housesans", "x", "en").family, "House Sans")

    def test_unknown_family_suggests_a_close_one(self):
        self.install("linux", House_Sans=LATIN)
        with self.assertRaisesRegex(ShotnoteError, "'Hause Sans' is not an installed font family.*House Sans"):
            fonts.resolve_font("Hause Sans", "x", "en")

    def test_missing_and_broken_files(self):
        with self.assertRaisesRegex(ShotnoteError, "font file not found"):
            fonts.resolve_font(str(self.folder / "nope.ttf"), "x", "en")
        whole = _sfnt("House Sans", LATIN)
        no_widths = _sfnt("House Sans", LATIN, replace={b"hhea": bytes(36)})
        for name, data in (
            ("text.ttf", b"hello, this is text"), ("cut.ttf", whole[:200]), ("empty.ttf", b""), ("widths.ttf", no_widths),
        ):
            with self.subTest(name), self.assertRaisesRegex(ShotnoteError, "not a usable"):
                fonts.resolve_font(str(self.write(name, data)), "x", "en")


class MetricsTests(FontCase):
    def test_coverage_and_widths_in_both_map_formats(self):
        for fmt in (4, 12):
            with self.subTest(format=fmt):
                path = self.write(f"m{fmt}.ttf", _sfnt("M", "AB한", fmt=fmt, width=600))
                metrics = fonts.FontMetrics(path)
                self.assertEqual([metrics.covers(ch) for ch in "AB한CZ글"], [True] * 3 + [False] * 3)
                self.assertAlmostEqual(metrics.measure("AB한", 10), 18.0)
                # Estimates for what a fallback font will draw: wide characters 1 em, narrow ones 0.6 em.
                self.assertAlmostEqual(metrics.measure("글C", 10), 16.0)
                self.assertEqual(metrics.measure("\u200d\ufe0f", 10), 0.0)

    def test_vertical_metrics(self):
        metrics = fonts.FontMetrics(self.write("v.ttf", _sfnt("V", "A", weight=600)))
        self.assertEqual((metrics.ascent, metrics.descent), (0.8, 0.2))
        self.assertEqual((metrics.win_ascent, metrics.win_descent), (0.9, 0.3))
        self.assertEqual(metrics.weight, 600)


class DamagedFontTests(FontCase):
    def test_damage_anywhere_is_a_value_error(self):
        choose, whole = random.Random(7), _sfnt("House Sans", LATIN, replace={b"fvar": _weight_axis(100, 100, 900)})
        for number in range(1500):
            data = bytearray(whole)
            for _ in range(choose.randint(1, 6)):
                data[choose.randrange(len(data))] = choose.choice((0, 1, 0x7F, 0xFF, choose.randrange(256)))
            path = self.write("damaged.ttf", bytes(data))
            for read in (fonts.read_faces, fonts.FontMetrics):
                try:
                    read(path)
                except ValueError:
                    pass  # anything else fails the test

    def test_a_character_map_that_repeats_itself_stays_small(self):
        """400 segments that each map 65,000 characters through the glyph array: 26 million in all."""
        segments = 400
        ends, starts = [0xFFFE] * segments + [0xFFFF], [1] * segments + [0xFFFF]
        count = segments + 1
        pack = lambda values: struct.pack(f">{len(values)}H", *values)  # noqa: E731
        body = pack(ends) + b"\0\0" + pack(starts) + pack([0] * count) + pack([2] * segments + [0]) + b"\0\1" * 65600
        table = struct.pack(">HHHHL", 0, 1, 3, 1, 12) + struct.pack(">7H", 4, 0, 0, 2 * count, 0, 0, 0) + body
        metrics = fonts.FontMetrics(self.write("bomb.ttf", _sfnt("Bomb", LATIN, replace={b"cmap": table})))
        self.assertEqual(sum(len(glyphs or ()) for _, glyphs, _, _ in metrics._ranges), 0xFFFE)

    def test_a_table_larger_than_any_real_one_is_not_read(self):
        with mock.patch.object(fonts, "_MAX_TABLE", 1000):
            path = self.write("large.ttf", _sfnt("Large", LATIN, replace={b"name": bytes(1001)}))
            with self.assertRaisesRegex(ValueError, "implausibly large name table"):
                fonts.read_faces(path)


@unittest.skipUnless(APPLE_GOTHIC.is_file(), "needs macOS")
class MacOSTests(unittest.TestCase):
    def test_default_korean_font_is_real_and_complete(self):
        text = "로우 앵글(Low Angle)로 천천히 다가가 크게 보이게 한다."
        choice = fonts.resolve_font(None, text, "ko")
        metrics = fonts.load_metrics(choice.path, choice.index)
        self.assertEqual([ch for ch in text if not metrics.covers(ch)], [])

    def test_system_font_by_name_and_by_path(self):
        by_name = fonts.resolve_font("Apple SD Gothic Neo", "가", "ko")
        by_path = fonts.resolve_font(str(APPLE_GOTHIC), "가", "ko")
        self.assertEqual((by_name.family, by_name.path, by_name.index), (by_path.family, by_path.path, by_path.index))
        self.assertEqual(by_name.path, APPLE_GOTHIC)


if __name__ == "__main__":
    unittest.main()
