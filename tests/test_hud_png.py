"""The HUD layout engine and the PNG renderer, checked on real pixels."""

from __future__ import annotations

import ctypes
import itertools
import math
import os
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  (puts the scripts on sys.path)

import hud_png
from _common import ShotnoteError, display_width
from hud import HOLD_LABEL, PROMPT_LABEL, FontChoice, HudCard, make_style
from validate_annotations import EXPLANATION_MAX_COLUMNS, PROMPT_MAX_CHARS

KOREAN_FONT_FILES = (
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "C:/Windows/Fonts/malgun.ttf",
)
KOREAN_FONT = next((Path(p) for p in KOREAN_FONT_FILES if Path(p).is_file()), None)

NANUM_FONT = next(
    (
        path
        for folder, pattern in (
            ("/System/Library/AssetsV2", "com_apple_MobileAsset_Font*/*/AssetData/NanumGothic.ttc"),
            ("/usr/share/fonts/truetype/nanum", "NanumGothic.ttf"),
        )
        for path in Path(folder).glob(pattern)
    ),
    None,
)

JAPANESE_FONT_FILES = (
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
)
JAPANESE_FONT = next((Path(p) for p in JAPANESE_FONT_FILES if Path(p).is_file()), None)

TAGS = ("Low Angle", "Dolly-In", "Hard Cut")
KOREAN = "로우 앵글(Low Angle)로 천천히 다가가 인물이 크고 위압적으로 느껴지게 한다."
ENGLISH = "The camera looks up from below, so the character feels bigger and more threatening."
JAPANESE = "カメラが下から人物を見上げ、ゆっくり近づく。"
PROMPT = "low-angle dolly-in, golden hour rim light, 35mm"
LONG_KOREAN = "로우 앵글로 천천히 다가가 인물이 크고 위압적으로 느껴지게 하며 뒤쪽 창에서 들어오는 빛이 윤곽을 살려 " * 2
LONG_PROMPT = "low-angle slow dolly-in, golden hour rim light, 35mm anamorphic lens, shallow depth of field, " * 2
TOKEN = "x" * 80
FRAMES = ((1280, 720), (1920, 1080), (2560, 1440), (640, 360), (720, 1280), (960, 2000))
ALL_FRAMES = (*FRAMES, (1080, 1080), (1908, 1080), (1888, 1072), (1912, 1080))

# The longest texts the validator accepts, as (explanation, prompt).
FULL_LENGTH = {
    "100 syllables without a space": ("가" * 100, "x"),
    "Korean words": (
        ("카메라가 천천히 다가가 인물이 크고 위압적으로 느껴지게 하며 뒤쪽 창에서 들어오는 빛이 윤곽을 살려 배경과 분리하고 " * 2)[:112]
        + "끝.",
        "x",
    ),
    "Korean with English terms": (
        "로우 앵글(Low Angle)로 다가가는 돌리 인(Dolly-In)과 얕은 심도(Shallow Depth of Field)가 인물을 크게 보이게 하고 "
        "림 라이트(Rim Light)가 윤곽을 살려 배경과 분리하며 하드 컷(Hard Cut)이 긴장을 끌어올린다",
        "x",
    ),
    "Japanese whose first line cannot be filled": ("あ" * 50 + "。" + "漢" * 49, "x"),
    "Japanese with English terms": (
        "ローアングル(Low Angle)でゆっくり近づき、人物を大きく威圧的に見せる。逆光(Backlight)で輪郭だけを残し、"
        "寂しさを強調する。観客は思わず息をのみ、ハードカット(Hard Cut)で次の場面へ引き込まれる。静かだ。",
        "x",
    ),
    "English sentence": (
        "The camera looks up from below and creeps closer, so the character feels bigger and more threatening, as a "
        "thin rim light keeps the outline apart from the wall and the hard cut leaves us breathless.",
        "x",
    ),
    "keywords": (
        "x",
        "low-angle slow dolly-in, golden hour rim light, 35mm anamorphic lens, shallow depth of field, drifting dust, "
        "muted teal and amber palette, handheld micro-shake, volumetric haze, cinematic film grain",
    ),
    "keywords in capitals": ("x", ("WIDE ANGLE, HARD CUT, SLOW MOTION, LOW KEY LIGHTING, " * 4)[:199] + "X"),
}


def card(explanation=KOREAN, prompt=PROMPT, tags=TAGS, number=1, total=12) -> HudCard:
    return HudCard(number, total, 7.0, 7.8, tuple(tags), explanation, prompt)


# Greedy wrapping left the last word of this one alone on a third line.
ORPHAN = (
    "손끝을 크게 잡은 익스트림 클로즈업(Extreme Close-Up)이 긴장을 순식간에 끌어올리고, "
    "뒤 배경을 흐리게 날려 관객의 시선을 오직 한 곳에만 묶어 둔 채 다음 장면을 기다리게 한다."
)


# --- Layout -----------------------------------------------------------------------------------


def columns(text: str, size: int) -> float:
    """A stand-in font: every column is half an em wide."""
    return display_width(text) * size / 2


def lay_out(a_card: HudCard, width=1280, height=720, **options) -> hud_png.Layout:
    return hud_png.layout_card(a_card, make_style(width, height), columns, 0.9, 0.3, **options)


def lines_in(layout: hud_png.Layout, color) -> list[hud_png.Run]:
    return [run for run in layout.runs if run.color == color]


class LayoutTests(unittest.TestCase):
    style = make_style(1280, 720)

    def body(self, explanation: str, width=1280, height=720) -> list[str]:
        layout = lay_out(card(explanation), width, height)
        return [run.text for run in lines_in(layout, self.style.text_color)]

    def test_nothing_leaves_the_margins_or_the_bars(self):
        texts = ((KOREAN, PROMPT), (LONG_KOREAN, LONG_PROMPT), (TOKEN, TOKEN), (JAPANESE * 4, PROMPT), ("a", "b"))
        tag_sets = (TAGS, ("Over-the-Shoulder Shot", "Shallow Depth of Field", "Match Cut"), ("W" * 40, "M" * 40, "X" * 40))
        for (width, height), (explanation, prompt), tags, hold in itertools.product(
            (*FRAMES, (320, 180)), texts, tag_sets, (False, True)
        ):
            with self.subTest(frame=(width, height), text=explanation[:10], tags=tags[0], hold=hold):
                style = make_style(width, height)
                layout = lay_out(card(explanation, prompt, tags), width, height, hold=hold)
                top, bottom = layout.rects
                self.assertEqual((top.y, bottom.y + bottom.h), (0, height))
                self.assertLess(top.h, bottom.y)
                for run in layout.runs + layout.badge_runs:
                    self.assertGreaterEqual(run.x, style.margin_x)
                    self.assertLessEqual(run.x + columns(run.text, run.size), width - style.margin_x + 1)
                    bar = top if run.baseline <= top.h else bottom
                    self.assertGreaterEqual(run.baseline - 0.9 * run.size, bar.y + style.pad_y - 1)
                    self.assertLessEqual(run.baseline + 0.3 * run.size, bar.y + bar.h - style.pad_y + 1)

    def test_latin_breaks_at_spaces_and_keeps_every_word(self):
        lines = self.body(ENGLISH, 720, 1280)
        self.assertGreater(len(lines), 1)
        self.assertEqual(" ".join(lines), ENGLISH)

    def test_japanese_breaks_between_characters_but_never_before_a_full_stop(self):
        lines = self.body("あ" * 21 + "。" + "い" * 20)  # the middle of the text is just before 。
        self.assertEqual("".join(lines), "あ" * 21 + "。" + "い" * 20)
        self.assertEqual(sorted(map(len, lines)), [20, 22])

    def greedy(self, explanation: str, width: int, height: int) -> hud_png.Layout:
        with mock.patch.object(hud_png, "_balance", lambda text, lines, *_: lines):
            return lay_out(card(explanation), width, height)

    def test_balancing_only_moves_breaks_to_earlier_places(self):
        texts = [explanation for explanation, _ in FULL_LENGTH.values()]
        texts += [ORPHAN, ORPHAN[:60], KOREAN * 2, ENGLISH, JAPANESE * 2, "see " + TOKEN]
        moved = 0
        for (width, height), text in itertools.product(ALL_FRAMES, texts):
            with self.subTest(frame=(width, height), text=text[:12]):
                before, after = self.greedy(text, width, height), lay_out(card(text), width, height)
                self.assertEqual(before.rects, after.rects)
                was, now = (lines_in(layout, self.style.text_color) for layout in (before, after))
                self.assertEqual([(r.baseline, r.size) for r in was], [(r.baseline, r.size) for r in now])
                ends = [list(itertools.accumulate(len(r.text.replace(" ", "")) for r in runs)) for runs in (was, now)]
                self.assertEqual(ends[0][-1], ends[1][-1])
                self.assertTrue(all(new <= old for old, new in zip(*ends)), ends)
                moved += ends[0] != ends[1]
        self.assertGreater(moved, 50)

    def test_the_last_line_is_not_a_leftover_word(self):
        def evenness(lines: list[str]) -> float:
            widths = [display_width(line) for line in lines]
            return widths[-1] / max(widths)

        greedy = lines_in(self.greedy(ORPHAN, 1280, 720), self.style.text_color)
        self.assertLess(evenness([run.text for run in greedy]), 0.3)
        lines = self.body(ORPHAN)
        self.assertEqual(" ".join(lines), ORPHAN)
        self.assertGreater(evenness(lines), 0.8)

    def test_a_term_in_parentheses_stays_whole_when_the_lines_allow_it(self):
        # The even split of this one falls inside the parentheses.
        text = "카메라가 인물의 어깨 너머로 상대를 보는 구도(Over the Shoulder Shot)는 두 사람의 거리감을 드러낸다"
        lines = self.body(text)
        self.assertEqual(len(lines), 2)
        self.assertTrue(any("(Over the Shoulder Shot)" in line for line in lines), lines)

    def test_a_short_keyword_is_not_left_alone_on_the_last_line(self):
        style = self.style
        keywords = FULL_LENGTH["keywords"][1]
        changed = 0
        frames = ((1280, 720), (720, 1280), (1080, 1080))
        for (width, height), length in itertools.product(frames, range(40, len(keywords) + 1)):
            prompt = keywords[:length].rstrip(" ,")
            with self.subTest(frame=(width, height), prompt=prompt[-30:]):
                with mock.patch.object(hud_png, "_keep_company", lambda text, lines, *_: lines):
                    greedy = lines_in(lay_out(card(prompt=prompt), width, height), style.prompt_color)
                lines = lines_in(lay_out(card(prompt=prompt), width, height), style.prompt_color)
                self.assertEqual(" ".join(run.text for run in lines), prompt)
                self.assertEqual([(r.baseline, r.size) for r in greedy], [(r.baseline, r.size) for r in lines])
                third = (width - make_style(width, height).margin_x - lines[0].x) / 3

                def alone(text: str) -> bool:
                    return "," not in text.rstrip(",") and columns(text, lines[0].size) <= third

                if len(lines) > 1 and alone(lines[-1].text):
                    # Only acceptable where an earlier break would leave the line above just as empty.
                    self.assertTrue(alone(lines[-2].text.rpartition(", ")[0]), lines)
                changed += greedy != lines
        self.assertGreater(changed, 20)

    def test_korean_breaks_at_spaces_unless_that_costs_a_line(self):
        sentences = f"{KOREAN} {KOREAN}"
        self.assertEqual(" ".join(self.body(sentences)), sentences)
        solid = "가" * 60
        lines = self.body(solid)
        self.assertEqual((len(lines), "".join(lines)), (2, solid))

    def test_a_token_longer_than_the_line_is_broken_where_it_stands(self):
        lines = self.body("see " + TOKEN, 720, 1280)
        self.assertTrue(lines[0].startswith("see xxx"))
        self.assertEqual("".join(lines), "see " + TOKEN)

    def test_a_break_never_splits_an_emoji_or_a_letter_from_its_accent(self):
        for unit in ("👨‍👩‍👧", "🇰🇷", "👍🏽", "❤️", "x\u0323\u0301"):
            with self.subTest(unit=unit):
                for line in self.body(unit * 60, 720, 1280):
                    self.assertEqual(line.rstrip("…"), unit * line.count(unit))

    def test_text_shrinks_only_as_far_as_allowed_and_then_ends_with_an_ellipsis(self):
        style = make_style(1280, 720)
        full_size = style.max_body_lines * ((1280 - 2 * style.margin_x) // style.size_body)
        self.assertEqual(lines_in(lay_out(card("가" * full_size)), style.text_color)[0].size, style.size_body)

        fits_when_smaller = lines_in(lay_out(card("가" * (full_size + 1))), style.text_color)
        self.assertLess(fits_when_smaller[0].size, style.size_body)
        self.assertEqual("".join(r.text for r in fits_when_smaller), "가" * (full_size + 1))

        too_long = lines_in(lay_out(card("가" * full_size * 2)), style.text_color)
        self.assertEqual(len(too_long), style.max_body_lines)
        self.assertEqual({r.size for r in too_long}, {math.ceil(style.size_body * style.min_text_scale)})
        self.assertTrue(too_long[-1].text.endswith("…"))

    def test_cut_text_always_ends_with_an_ellipsis(self):
        style = self.style
        for (width, height), length, unit in itertools.product(ALL_FRAMES, (40, 200, 400), ("W", "word, ", "가", "단어 ")):
            text = (unit * length)[:length].strip()
            layout = lay_out(card(text, text, (text, text, text)), width, height)
            for kind, color, whole in (
                ("explanation", style.text_color, text),
                ("prompt", style.prompt_color, text),
                ("tags", style.tag_color, text * 3),
            ):
                with self.subTest(frame=(width, height), length=length, unit=unit, kind=kind):
                    shown = "".join(run.text for run in lines_in(layout, color))
                    if shown.replace(" ", "") != whole.replace(" ", ""):
                        self.assertTrue(shown.endswith("…"), shown[-20:])

    def test_keywords_line_up_after_the_prompt_label(self):
        layout = lay_out(card(prompt=LONG_PROMPT))
        keywords = lines_in(layout, self.style.prompt_color)
        label = next(run for run in layout.runs if run.text == PROMPT_LABEL)
        self.assertGreater(len(keywords), 1)
        self.assertEqual(len({run.x for run in keywords}), 1)
        self.assertGreater(keywords[0].x, label.x + columns(label.text, label.size))
        self.assertEqual(keywords[0].baseline, label.baseline)

    def test_tags_share_the_first_row_or_drop_to_a_second(self):
        for width, height, rows in ((1280, 720, 1), (720, 1280, 2)):
            with self.subTest(frame=(width, height)):
                layout = lay_out(card(), width, height)
                tags = lines_in(layout, self.style.tag_color)
                self.assertEqual([run.text for run in tags], list(TAGS))
                self.assertEqual(len({run.baseline for run in tags}), 1)
                self.assertEqual(len({layout.runs[0].baseline, tags[0].baseline}), rows)

    def test_hold_reserves_room_for_the_badge(self):
        # Just narrow enough that the tags fit beside the timecode only when there is no badge.
        tags = ("Extreme Close-Up", "Low-Key Lighting", "Rack Focus")
        plain, held = lay_out(card(tags=tags)), lay_out(card(tags=tags), hold=True)
        self.assertEqual(plain.badge_runs + plain.badge_rects, ())
        self.assertGreater(held.rects[0].h, plain.rects[0].h)
        self.assertEqual([run.text for run in held.badge_runs], [HOLD_LABEL])
        self.assertEqual(len(held.badge_rects), 2)
        badge_x = min(rect.x for rect in held.badge_rects)
        for run in held.runs:
            if run.baseline == held.badge_runs[0].baseline:
                self.assertLess(run.x + columns(run.text, run.size), badge_x)

    def test_line_breaks_and_control_characters_in_the_text_are_harmless(self):
        self.assertEqual(self.body("one\ntwo\t\x00 three\u2028four \ud800five"), ["one two three four five"])

    def test_undrawable_characters_leave_no_gap(self):
        layout = lay_out(card("빛 🌅 속에서"), undrawable={"🌅", "…"})
        self.assertEqual([r.text for r in lines_in(layout, self.style.text_color)], ["빛 속에서"])


# --- Pixels -----------------------------------------------------------------------------------


class Png:
    """A minimal reader for 8-bit RGBA images, so the tests judge the files without the code under test."""

    def __init__(self, path: Path, pixels: bool = True):
        data = path.read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n", path
        self.width, self.height, self.depth, self.color_type = struct.unpack(">IIBB", data[16:26])
        if not pixels:
            return
        packed, at = b"", 8
        while at < len(data):
            length, kind = struct.unpack(">I4s", data[at : at + 8])
            if kind == b"IDAT":
                packed += data[at + 8 : at + 8 + length]
            at += 12 + length
        raw, stride = zlib.decompress(packed), self.width * 4
        above = bytes(stride)
        self.rows: list[bytes] = []
        for y in range(self.height):
            start = y * (stride + 1)
            above = self._unfilter(raw[start], raw[start + 1 : start + 1 + stride], above)
            self.rows.append(above)

    @staticmethod
    def _unfilter(kind: int, line: bytes, above: bytes) -> bytes:
        if kind == 0 or not any(line) and (kind == 2 or not any(above)):
            return above if kind == 2 else line
        out = bytearray(line)
        for i, value in enumerate(line):
            left = out[i - 4] if i >= 4 else 0
            up, corner = above[i], above[i - 4] if i >= 4 else 0
            if kind == 1:
                guess = left
            elif kind == 2:
                guess = up
            elif kind == 3:
                guess = (left + up) // 2
            else:
                p = left + up - corner
                guess = min((left, up, corner), key=lambda c: abs(p - c))
            out[i] = (value + guess) & 255
        return bytes(out)

    def pixel(self, x: int, y: int) -> tuple[int, ...]:
        return tuple(self.rows[y][4 * x : 4 * x + 4])

    def bars(self) -> tuple[int, int]:
        """Heights of the top and the bottom bar: the opaque rows at the left edge."""
        filled = [bool(row[3]) for row in self.rows]
        top = filled.index(False)
        return top, filled[::-1].index(False)

    def has(self, color, rows: range) -> bool:
        """Whether some pixel is (nearly) solid in this colour. Thin strokes rarely cover a pixel entirely."""
        return any(
            self.rows[y][i + 3] > 240 and all(abs(self.rows[y][i + c] - color[c]) < 16 for c in range(3))
            for y in rows
            for i in range(0, self.width * 4, 4)
        )


class RasterCases:
    """Run once per backend by the classes below."""

    backend = ""

    def setUp(self):
        if KOREAN_FONT is None:
            self.skipTest("no Korean font file found")
        folder = tempfile.TemporaryDirectory(prefix="shotnote-hud-")
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.font = FontChoice("", KOREAN_FONT)

    def render(self, cards, size=(640, 360), font=None, out="out", **options) -> dict:
        return hud_png.render_cards(
            cards, make_style(*size), font or self.font, self.out / out, backend=self.backend, **options
        )

    def test_images_are_rgba_at_the_size_of_the_frame(self):
        for size in FRAMES:
            with self.subTest(size=size):
                result = self.render([card()], size, out="%dx%d" % size, hold_for=[1])
                self.assertEqual(result["backend"], self.backend)
                for path in (result["cards"][1], result["holds"][1], result["blank"]):
                    png = Png(path, pixels=False)
                    self.assertEqual((png.width, png.height, png.depth, png.color_type), (*size, 8, 6))

    def test_the_longest_accepted_texts_are_shown_whole(self):
        for name, (explanation, prompt) in FULL_LENGTH.items():
            self.assertLessEqual(display_width(explanation), EXPLANATION_MAX_COLUMNS, name)
            self.assertLessEqual(len(prompt), PROMPT_MAX_CHARS, name)
            self.assertGreaterEqual(max(display_width(explanation), len(prompt)), 190, name)
        for path in filter(None, (KOREAN_FONT, NANUM_FONT, JAPANESE_FONT)):
            for size in ALL_FRAMES:
                style = make_style(*size)
                canvas = hud_png._BACKENDS[self.backend](FontChoice("", path), style)
                self.addCleanup(canvas.close)
                for name, (explanation, prompt) in FULL_LENGTH.items():
                    with self.subTest(font=path.name, size=size, text=name):
                        layout = hud_png.layout_card(
                            card(explanation, prompt), style, canvas.measure, canvas.ascent, canvas.descent,
                        )
                        for color, wanted in ((style.text_color, explanation), (style.prompt_color, prompt)):
                            shown = "".join(run.text for run in lines_in(layout, color))
                            self.assertEqual(shown.replace(" ", ""), wanted.replace(" ", ""))

    def test_wrapped_explanations_have_lines_of_similar_length(self):
        texts = {name: explanation for name, (explanation, _) in FULL_LENGTH.items() if len(explanation) > 1}
        texts |= {"orphan": ORPHAN, "Korean": KOREAN, "English": ENGLISH, "Japanese": JAPANESE * 2}
        wrapped = 0
        for path in filter(None, (KOREAN_FONT, NANUM_FONT, JAPANESE_FONT)):
            for size in ALL_FRAMES:
                style = make_style(*size)
                canvas = hud_png._BACKENDS[self.backend](FontChoice("", path), style)
                self.addCleanup(canvas.close)
                for name, text in texts.items():
                    layout = hud_png.layout_card(card(text), style, canvas.measure, canvas.ascent, canvas.descent)
                    lines = lines_in(layout, style.text_color)
                    if len(lines) > 1:
                        wrapped += 1
                        with self.subTest(font=path.name, size=size, text=name):
                            widths = [canvas.measure(line.text, line.size) for line in lines]
                            self.assertGreaterEqual(min(widths), 0.55 * max(widths), [line.text for line in lines])
        self.assertGreater(wrapped, 60)

    def test_file_names(self):
        result = self.render([card(number=3), card(number=12)], hold_for=iter([12, 99]))
        self.assertEqual(
            sorted(p.name for p in (self.out / "out").iterdir()),
            ["blank.png", "hud_0003.png", "hud_0012.png", "hud_0012_hold.png"],
        )
        self.assertEqual((list(result["cards"]), list(result["holds"])), ([3, 12], [12]))

    def test_bars_are_translucent_and_the_rest_is_clear(self):
        style = make_style(640, 360)
        result = self.render([card()])
        self.assertFalse(any(map(any, Png(result["blank"]).rows)))
        png = Png(result["cards"][1])
        top, bottom = png.bars()
        self.assertFalse(any(any(row) for row in png.rows[top : 360 - bottom]))
        for x, y in ((0, 0), (639, 0), (639, top - 1), (0, 360 - bottom), (639, 359)):
            with self.subTest(pixel=(x, y)):
                *color, alpha = png.pixel(x, y)
                self.assertAlmostEqual(alpha, style.bar_opacity * 255, delta=1)
                for got, wanted in zip(color, style.bar_color):
                    self.assertAlmostEqual(got, wanted, delta=2)
        for name, color, rows in (
            ("shot label", style.accent_color, range(top)),
            ("tags", style.tag_color, range(top)),
            ("explanation", style.text_color, range(360 - bottom, 360)),
            ("prompt", style.prompt_color, range(360 - bottom, 360)),
        ):
            with self.subTest(text=name):
                self.assertTrue(png.has(color, rows))

    def test_glyph_edges_use_straight_alpha(self):
        style = make_style(640, 360)
        png = Png(self.render([card(prompt="")])["cards"][1])  # only white text in the bottom bar
        _, bottom = png.bars()
        edges = 0
        for row in png.rows[360 - bottom :]:
            for i in range(0, len(row), 4):
                alpha = row[i + 3] / 255
                cover = (alpha - style.bar_opacity) / (1 - style.bar_opacity)
                if 0.1 < cover < 0.9:
                    edges += 1
                    wanted = (cover * 255 + (alpha - cover) * style.bar_color[0]) / alpha
                    self.assertAlmostEqual(row[i], wanted, delta=8)
        self.assertGreater(edges, 100)

    def test_bars_grow_with_the_text(self):
        short = Png(self.render([card("짧다.", "soft light")], out="a")["cards"][1]).bars()
        long = Png(self.render([card(LONG_KOREAN, LONG_PROMPT)], out="b")["cards"][1]).bars()
        style = make_style(640, 360)
        self.assertEqual(short[0], long[0])
        self.assertGreater(long[1], short[1] + style.size_body)

    def test_hold_adds_a_badge_inside_the_top_bar_only(self):
        style = make_style(640, 360)
        result = self.render([card()], hold_for={1})
        plain, held = Png(result["cards"][1]), Png(result["holds"][1])
        top, _ = plain.bars()
        self.assertEqual(plain.bars(), held.bars())
        changed = [y for y in range(360) if plain.rows[y] != held.rows[y]]
        self.assertTrue(changed)
        self.assertLess(changed[-1], top)
        # The changes sit in the right third, and the icon is two solid bars of the accent colour.
        middle = changed[len(changed) // 2]
        differing = [x for x in range(640) if plain.pixel(x, middle) != held.pixel(x, middle)]
        self.assertGreater(differing[0], 640 * 2 // 3)
        self.assertEqual(held.pixel(differing[0], middle), (*style.accent_color, 255))

    def test_missing_is_empty_for_korean_english_and_japanese(self):
        self.assertEqual(self.render([card(KOREAN), card(ENGLISH, number=2), card(JAPANESE, number=3)])["missing"], "")

    def test_characters_no_font_has_are_reported_once_and_left_out(self):
        result = self.render([card("빛\U000f0000 속에서 \U000f0000"), card("빛 속에서", number=2, tags=TAGS)])
        self.assertEqual(result["missing"], "\U000f0000")
        clean = self.render([card("빛 속에서")], out="clean")
        self.assertEqual(result["cards"][1].read_bytes(), clean["cards"][1].read_bytes())

    def test_a_face_of_a_collection_is_chosen_by_index(self):
        if KOREAN_FONT.suffix != ".ttc":
            self.skipTest("needs a font collection")
        images = [
            self.render([card()], font=FontChoice("", KOREAN_FONT, index), out=str(index))["cards"][1].read_bytes()
            for index in (0, 6)
        ]
        self.assertNotEqual(*images)
        with self.assertRaisesRegex(ShotnoteError, r"has \d+ font face\(s\), so there is no face 999"):
            self.render([card()], font=FontChoice("", KOREAN_FONT, 999))

    def test_an_unusable_font_file_is_named_in_the_error(self):
        junk = self.out / "junk.ttf"
        junk.write_bytes(b"this is not a font" * 10)
        for path in (junk, self.out / "absent.ttf", self.out):
            with self.subTest(path=path.name), self.assertRaisesRegex(ShotnoteError, path.name):
                self.render([card()], font=FontChoice("", path))

    def test_an_output_path_that_is_a_file_is_refused(self):
        (self.out / "taken").write_text("")
        with self.assertRaisesRegex(ShotnoteError, "cannot create the folder .*taken"):
            self.render([card()], out="taken")

    def test_an_image_that_cannot_be_written_is_named_in_the_error(self):
        (self.out / "out" / "hud_0001.png").mkdir(parents=True)
        with self.assertRaisesRegex(ShotnoteError, "cannot write the HUD image .*hud_0001.png"):
            self.render([card()])

    @unittest.skipUnless(os.path.isdir("/dev/fd"), "counts open files through /dev/fd")
    def test_three_hundred_cards_leave_no_files_open(self):
        cards = [card(f"{KOREAN} {n}", number=n, total=300) for n in range(1, 301)]
        self.render(cards[:1], (320, 180), out="warm-up")
        before = len(os.listdir("/dev/fd"))
        result = self.render(cards, (320, 180), hold_for=range(1, 301, 10))
        self.assertEqual(len(os.listdir("/dev/fd")), before)
        self.assertEqual(len(result["cards"]), 300)
        self.assertEqual(sum(1 for _ in (self.out / "out").iterdir()), 300 + 30 + 1)


@unittest.skipUnless("coretext" in hud_png.available_backends(), "CoreText only exists on macOS")
class CoreTextTests(RasterCases, unittest.TestCase):
    backend = "coretext"

    def test_a_family_name_gives_its_regular_face(self):
        by_name = self.render([card()], font=FontChoice("Apple SD Gothic Neo"), out="name")
        by_path = self.render([card()], out="path")
        self.assertEqual(by_name["cards"][1].read_bytes(), by_path["cards"][1].read_bytes())

    def test_an_unknown_family_is_refused(self):
        for family in ("No Such Font XYZ", ""):
            with self.subTest(family=family), self.assertRaisesRegex(ShotnoteError, "no installed font is called"):
                self.render([card()], font=FontChoice(family))

    def test_other_scripts_and_emoji_come_from_system_fonts(self):
        result = self.render([card("노을 🌅 한국 🇰🇷 กล้อง العربية हिन्दी")], font=FontChoice("Helvetica"))
        self.assertEqual(result["missing"], "")

    def test_a_variable_font_is_drawn_in_its_regular_weight(self):
        # Its instances are listed lightest first, so taking the first would give Ultralight.
        path = Path("/System/Library/Fonts/SFNS.ttf")
        if not path.is_file():
            self.skipTest("SFNS.ttf is not on this system")
        canvas = hud_png._CoreText(FontChoice("", path), make_style(320, 180))
        self.addCleanup(canvas.close)
        name = ctypes.create_string_buffer(64)
        with hud_png._Owned() as own:
            copy = own(canvas._mac.CTFontCopyPostScriptName(canvas._base))
            canvas._mac.CFStringGetCString(copy, name, len(name), hud_png._UTF8)
        self.assertEqual(name.value, b".SFNS-Regular")


@unittest.skipUnless("pillow" in hud_png.available_backends(), "Pillow is not installed")
class PillowTests(RasterCases, unittest.TestCase):
    backend = "pillow"

    def test_a_family_without_a_file_is_refused(self):
        with self.assertRaisesRegex(ShotnoteError, "needs a font file.*Some Family"):
            self.render([card()], font=FontChoice("Some Family"))

    @unittest.skipUnless("coretext" in hud_png.available_backends(), "compares with CoreText")
    def test_both_backends_draw_the_same_design(self):
        cards = [card(KOREAN), card(LONG_KOREAN, LONG_PROMPT, number=2)]
        mine = self.render(cards)
        theirs = hud_png.render_cards(cards, make_style(640, 360), self.font, self.out / "ct", backend="coretext")
        for number in (1, 2):
            self.assertEqual(Png(mine["cards"][number]).bars(), Png(theirs["cards"][number]).bars())


class BackendChoiceTests(unittest.TestCase):
    def pick(self, backend: str, available: list[str]):
        with mock.patch.object(hud_png, "available_backends", return_value=available), tempfile.TemporaryDirectory() as out:
            hud_png.render_cards([], make_style(640, 360), FontChoice("x"), out, backend=backend)

    def test_an_unavailable_backend_says_what_it_needs(self):
        for backend, available, message in (
            ("pillow", ["coretext"], "pip install pillow"),
            ("coretext", ["pillow"], "macOS"),
            ("auto", [], "install Pillow"),
            ("gdi", ["coretext"], "unknown HUD backend 'gdi'"),
        ):
            with self.subTest(backend=backend), self.assertRaisesRegex(ShotnoteError, message):
                self.pick(backend, available)


if __name__ == "__main__":
    unittest.main()
