"""The HUD layout engine and the PNG renderer, checked on real pixels."""

from __future__ import annotations

import ctypes
import functools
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
import sample_annotations
from _common import (
    EXPLANATION_MAX_COLUMNS,
    PROMPT_MAX_CHARS,
    TAG_MAX_CHARS,
    TERM_MEANING_MAX_COLUMNS,
    TERM_NAME_MAX_COLUMNS,
    ShotnoteError,
    display_width,
    load_taxonomy,
)
from hud import FREEZE_BADGE, PROMPT_LABEL, Badge, FontChoice, HudCard, HudTerm, build_cards, make_style, slow_badge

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

TERMS = (
    HudTerm("Low Angle", "로우 앵글", "카메라를 낮춰 올려다보는 구도"),
    HudTerm("Dolly-In", "달리 인", "카메라가 통째로 다가가는 움직임"),
    HudTerm("Hard Cut", "하드 컷", "효과 없이 바로 넘어가는 편집"),
)
ENGLISH_TERMS = (
    HudTerm("Low Angle", meaning="camera looks up at the subject"),
    HudTerm("Dolly-In", meaning="the whole camera moves closer"),
    HudTerm("Hard Cut", meaning="straight jump to the next shot"),
)
LONGEST_TERM = HudTerm(
    "Over-the-Shoulder Shot With Shallow Focu", "어깨너머로 바라본 얕은 심도숏", "한 사람의 어깨 너머로 맞은편 상대를 보여 주는 화면"
)
KOREAN = "로우 앵글(Low Angle)로 천천히 다가가 인물이 크고 위압적으로 느껴지게 한다."
ENGLISH = "The camera looks up from below, so the character feels bigger and more threatening."
JAPANESE = "カメラが下から人物を見上げ、ゆっくり近づく。"
PROMPT = "low-angle dolly-in, golden hour rim light, 35mm"
LONG_KOREAN = "로우 앵글로 천천히 다가가 인물이 크고 위압적으로 느껴지게 하며 뒤쪽 창에서 들어오는 빛이 윤곽을 살려 " * 2
LONG_PROMPT = "low-angle slow dolly-in, golden hour rim light, 35mm anamorphic lens, shallow depth of field, " * 2
TOKEN = "x" * 80
FRAMES = ((1280, 720), (1920, 1080), (2560, 1440), (1440, 1080), (640, 360), (720, 1280), (960, 2000))
TINY_FRAMES = ((426, 240), (320, 180), (256, 144), (144, 256))
BADGES = (None, FREEZE_BADGE, slow_badge(0.5), slow_badge(0.25))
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


def card(explanation=KOREAN, prompt=PROMPT, terms=TERMS, number=1, total=12, label="용어") -> HudCard:
    tags = tuple(term.tag for term in terms)
    return HudCard(number, total, 7.0, 7.8, tags, explanation, prompt, terms=tuple(terms), term_label=label)


def sample_cards(language: str) -> list[HudCard]:
    shots = [{"shot_id": n, "start": 2.0 * n, "end": 2.0 * n + 1.5} for n in range(1, len(sample_annotations.SHOTS) + 1)]
    return build_cards(sample_annotations.build({"shots": shots}, language), load_taxonomy())


# Greedy wrapping left the last word of this one alone on a third line.
ORPHAN = (
    "손끝을 크게 잡은 익스트림 클로즈업(Extreme Close-Up)이 긴장을 순식간에 끌어올리고, "
    "뒤 배경을 흐리게 날려 관객의 시선을 오직 한 곳에만 묶어 둔 채 다음 장면을 기다리게 한다."
)


# --- Layout -----------------------------------------------------------------------------------


@functools.lru_cache(maxsize=None)
def columns(text: str, size: int) -> float:
    """A stand-in font: every column is half an em wide."""
    return display_width(text) * size / 2


def lay_out(a_card: HudCard, width=1280, height=720, **options) -> hud_png.Layout:
    return hud_png.layout_card(a_card, make_style(width, height), columns, 0.9, 0.3, **options)


def lines_in(layout: hud_png.Layout, color) -> list[hud_png.Run]:
    return [run for run in layout.runs if run.color == color]


def term_lines(layout: hud_png.Layout) -> list[str]:
    """What each line of terms reads, without spaces: `lines_in` cannot tell the parentheses from the timecode."""
    style = make_style(layout.rects[1].w, layout.rects[1].y + layout.rects[1].h)
    rows: dict[int, str] = {}
    for run in layout.runs:
        if run.baseline > layout.rects[0].h and run.color in (style.term_color, style.muted_color):
            rows[run.baseline] = rows.get(run.baseline, "") + run.text.replace(" ", "")
    return list(rows.values())


def reads(*terms: HudTerm) -> str:
    return "·".join(term.text for term in terms).replace(" ", "")


class LayoutTests(unittest.TestCase):
    style = make_style(1280, 720)

    def test_progress_tracks_shots_and_omits_unknown_or_single_totals(self):
        for total in (0, 1):
            self.assertEqual(len(lay_out(card(total=total)).rects), 2)
        for width, height in (*FRAMES, *TINY_FRAMES):
            style = make_style(width, height)
            for number in (1, 2, 4):
                layout = lay_out(card(number=number, total=4), width, height)
                top, bottom, *progress = layout.rects
                fill = progress[-1]
                self.assertEqual(fill.color, style.accent_color)
                self.assertEqual(fill.x, style.margin_x)
                self.assertEqual(fill.w, round((width - 2 * style.margin_x) * number / 4))
                self.assertLessEqual(fill.y + fill.h, top.h)
                self.assertEqual(sum(rect.w for rect in progress), width - 2 * style.margin_x)
                self.assertEqual(len(progress), 1 if number == 4 else 2)

    def body(self, explanation: str, width=1280, height=720) -> list[str]:
        layout = lay_out(card(explanation), width, height)
        return [run.text for run in lines_in(layout, self.style.text_color)]

    def assert_tidy(self, layout: hud_png.Layout, width: int, height: int, measure=columns, ascent=0.9, descent=0.3):
        """Everything is inside the margins and inside its bar, and no two pieces of text touch."""
        style = make_style(width, height)
        top, bottom = layout.rects[:2]
        self.assertEqual((top.y, bottom.y + bottom.h), (0, height))
        self.assertLess(top.h, bottom.y)
        boxes = []
        for run in layout.runs + layout.badge_runs:
            self.assertEqual(run.text, run.text.strip())
            self.assertTrue(run.text)
            end = run.x + measure(run.text, run.size)
            box = (run.x, run.baseline - ascent * run.size, end, run.baseline + descent * run.size)
            boxes.append(box)
            bar = top if run.baseline <= top.h else bottom
            self.assertGreaterEqual(box[0], style.margin_x)
            self.assertLessEqual(box[2], width - style.margin_x + 1)
            self.assertGreaterEqual(box[1], bar.y + style.pad_y - 1)
            self.assertLessEqual(box[3], bar.y + bar.h - style.pad_y + 1)
        for shape in layout.badge_rects:
            boxes.append((shape.x, shape.y, shape.x + shape.w, shape.y + shape.h))
        for shape in layout.badge_polygons:
            xs, ys = zip(*shape.points)
            boxes.append((min(xs), min(ys), max(xs), max(ys)))
        for one, other in itertools.combinations(boxes, 2):
            apart = min(one[2], other[2]) - max(one[0], other[0]) <= 1 or min(one[3], other[3]) - max(one[1], other[1]) <= 1
            self.assertTrue(apart, (one, other))

    def test_nothing_overlaps_or_leaves_the_margins_and_bars(self):
        wide = tuple(HudTerm(letter * 40, letter * 30, letter * 50) for letter in "WMX")
        cards = (
            card(),
            card(ENGLISH, PROMPT, ENGLISH_TERMS, label="TERMS"),
            card(LONG_KOREAN, LONG_PROMPT, (LONGEST_TERM,) * 3),
            card(TOKEN, TOKEN, wide),
            card(JAPANESE * 4, LONG_PROMPT, ()),
            card("a", "b", (HudTerm("c"),)),
        )
        for (width, height), a_card, show_prompt in itertools.product((*FRAMES, *TINY_FRAMES), cards, (False, True)):
            with self.subTest(frame=(width, height), text=a_card.explanation[:10], prompt=show_prompt):
                for badge in (FREEZE_BADGE, slow_badge(0.25)):
                    self.assert_tidy(lay_out(a_card, width, height, badge=badge, show_prompt=show_prompt), width, height)

    def test_the_top_bar_names_the_shot_and_its_time_only(self):
        for width, height in ALL_FRAMES:
            with self.subTest(frame=(width, height)):
                layout = lay_out(card(), width, height)
                shown = [run.text for run in layout.runs if run.baseline < layout.rects[0].h]
                self.assertEqual(shown, ["SHOT 01/12", "00:07.00 – 00:07.80 · 0.80s"])

    def test_the_badge_never_moves_anything_else(self):
        long_time = HudCard(118, 120, 3599.0, 3612.4, (), KOREAN, PROMPT, hours=True, terms=TERMS, term_label="용어")
        for (width, height), a_card, show_prompt in itertools.product(
            (*ALL_FRAMES, *TINY_FRAMES), (card(), long_time), (False, True)
        ):
            plain = lay_out(a_card, width, height, show_prompt=show_prompt)
            self.assertEqual((plain.badge_rects, plain.badge_polygons, plain.badge_runs), ((), (), ()))
            for badge in BADGES[1:]:
                with self.subTest(frame=(width, height), number=a_card.number, badge=badge):
                    held = lay_out(a_card, width, height, badge=badge, show_prompt=show_prompt)
                    self.assertEqual((plain.rects, plain.runs), (held.rects, held.runs))

    def test_the_badge_is_an_icon_and_a_label_at_the_right_margin(self):
        for width, height in ALL_FRAMES:
            right = width - make_style(width, height).margin_x
            with self.subTest(frame=(width, height)):
                frozen, slowed = (lay_out(card(), width, height, badge=badge) for badge in (FREEZE_BADGE, slow_badge(0.4)))
                self.assertEqual([run.text for run in frozen.badge_runs + slowed.badge_runs], ["FREEZE", "0.4x SLOW"])
                self.assertEqual((len(frozen.badge_rects), len(frozen.badge_polygons)), (2, 0))
                self.assertEqual((len(slowed.badge_rects), len(slowed.badge_polygons)), (0, 1))
                for layout in (frozen, slowed):
                    (label,) = layout.badge_runs
                    self.assertAlmostEqual(label.x + columns(label.text, label.size), right, delta=1)
                    self.assertEqual((label.baseline, label.size), (layout.runs[0].baseline, layout.runs[0].size))
                one, other = frozen.badge_rects
                self.assertEqual((one.y, one.h, one.w), (other.y, other.h, other.w))
                self.assertGreater(other.x, one.x + one.w)
                (above, tip, below) = slowed.badge_polygons[0].points
                self.assertEqual(above[0], below[0])
                self.assertGreater(tip[0], above[0])
                self.assertEqual(2 * tip[1], above[1] + below[1])
                self.assertEqual((above[1], below[1]), (one.y, one.y + one.h))

    def test_lines_of_terms_end_between_terms(self):
        for a_card, (width, height) in itertools.product(sample_cards("ko") + sample_cards("en"), ALL_FRAMES):
            with self.subTest(frame=(width, height), shot=a_card.number, text=a_card.explanation[:12]):
                lines = term_lines(lay_out(a_card, width, height))
                self.assertLessEqual(len(lines), make_style(width, height).max_term_lines)
                self.assertEqual("·".join(lines), reads(*a_card.terms))

    def test_terms_share_a_line_where_they_fit(self):
        layout = lay_out(card(terms=ENGLISH_TERMS), 1920, 1080)
        self.assertEqual(term_lines(layout), [reads(*ENGLISH_TERMS[:2]), reads(ENGLISH_TERMS[2])])
        self.assertEqual(term_lines(lay_out(card(), 720, 1280)), [reads(term) for term in TERMS])

    def test_a_term_reads_name_then_english_and_meaning(self):
        for terms, label, wanted in (
            (TERMS, "용어", ["용어", "로우 앵글", "(Low Angle: 카메라를 낮춰 올려다보는 구도)", "·", "달리 인"]),
            (ENGLISH_TERMS, "TERMS", ["TERMS", "Low Angle", "(camera looks up at the subject)", "·", "Dolly-In"]),
            ((HudTerm("Low Angle"), HudTerm("Dolly-In", "달리 인")), "용어", ["용어", "Low Angle", "·", "달리 인", "(Dolly-In)"]),
        ):
            with self.subTest(terms=terms):
                layout = lay_out(card(terms=terms, label=label), 2400, 1080)
                style = make_style(2400, 1080)
                first = next(i for i, run in enumerate(layout.runs) if run.text == label)
                runs = layout.runs[first : first + 5]
                self.assertEqual([run.text for run in runs], wanted)
                self.assertEqual(len({run.baseline for run in runs}), 1)
                self.assertEqual([run.color for run in runs[:2]], [style.accent_color, style.term_color])
                # A space precedes the parenthesis after Latin text only.
                (head, detail) = next((a, b) for a, b in zip(runs, runs[1:]) if b.text.startswith("("))
                space = detail.x - head.x - columns(head.text, head.size)
                self.assertAlmostEqual(space, 0 if display_width(head.text[-1]) == 2 else detail.size / 2, delta=1)

    def test_terms_shrink_before_any_is_left_out(self):
        style = self.style
        sizes = set()
        for length in range(1, 40):
            terms = [HudTerm(term.tag, term.name, "가" * length) for term in TERMS]
            layout = lay_out(card(terms=terms))
            (size,) = {run.size for run in lines_in(layout, style.term_color)}
            shown = "·".join(term_lines(layout))
            with self.subTest(length=length):
                self.assertLessEqual(len(term_lines(layout)), style.max_term_lines)
                if shown == reads(*terms):
                    sizes.add(size)
                else:
                    self.assertEqual(shown, reads(*terms[:2]))
        self.assertEqual(max(sizes), style.size_term)
        self.assertEqual(min(sizes), math.ceil(style.size_term * style.min_text_scale))

    def test_a_term_a_little_wider_than_the_line_shrinks_instead_of_breaking(self):
        style = make_style(720, 1280)
        term = HudTerm("Low Angle", "로우 앵글", "카메라를 눈높이보다 낮춰 올려다보는 구도")
        layout = lay_out(card(terms=(term,)), 720, 1280)
        self.assertEqual(term_lines(layout), [reads(term)])
        self.assertLess(lines_in(layout, style.term_color)[0].size, style.size_term)

    def test_a_term_far_wider_than_a_line_is_broken_and_kept_whole(self):
        for width, height in ((720, 1280), (1080, 1080)):
            with self.subTest(frame=(width, height)):
                layout = lay_out(card(terms=(LONGEST_TERM, *TERMS)), width, height)
                lines = term_lines(layout)
                self.assertGreater(len(lines), 1)
                self.assertTrue("".join(lines).startswith(reads(LONGEST_TERM)), lines)
                name = lines_in(layout, self.style.term_color)[0]
                self.assertTrue(LONGEST_TERM.name.startswith(name.text))

    def test_the_first_term_is_cut_rather_than_left_out(self):
        endless = HudTerm("Low Angle", "로우 앵글", "카메라를 낮춰 올려다보는 구도 " * 20)
        lines = term_lines(lay_out(card(terms=(endless, *TERMS))))
        self.assertEqual(len(lines), self.style.max_term_lines)
        self.assertTrue(lines[0].startswith("로우앵글(LowAngle:카메라를"), lines)
        self.assertTrue(lines[-1].endswith("…"), lines)

    def test_a_shot_without_terms_has_no_term_line(self):
        layout = lay_out(card(terms=()))
        self.assertEqual(term_lines(layout), [])
        self.assertNotIn("용어", [run.text for run in layout.runs])
        self.assertGreater(layout.rects[1].y, lay_out(card()).rects[1].y)

    def test_a_name_the_font_cannot_draw_gives_way_to_the_english_term(self):
        layout = lay_out(card(terms=TERMS[:1]), undrawable=set("로우앵글용어"))
        self.assertTrue(term_lines(layout)[0].startswith("LowAngle("), term_lines(layout))
        self.assertNotIn("", [run.text for run in layout.runs])

    def test_the_prompt_is_shown_only_when_asked_for(self):
        for width, height in ALL_FRAMES:
            with self.subTest(frame=(width, height)):
                plain, full = (lay_out(card(), width, height, show_prompt=wanted) for wanted in (False, True))
                self.assertEqual(
                    [(run.text, run.x, run.size) for run in plain.runs],
                    [(run.text, run.x, run.size) for run in full.runs[: len(plain.runs)]],
                )
                self.assertEqual(lines_in(plain, self.style.prompt_color), [])
                self.assertNotIn(PROMPT_LABEL, [run.text for run in plain.runs])
                keywords = lines_in(full, self.style.prompt_color)
                self.assertEqual(" ".join(run.text for run in keywords), PROMPT)
                self.assertGreater(keywords[0].baseline, lines_in(full, self.style.term_color)[-1].baseline)

    def test_latin_breaks_at_spaces_and_keeps_every_word(self):
        lines = self.body(ENGLISH, 720, 1280)
        self.assertGreater(len(lines), 1)
        self.assertEqual(" ".join(lines), ENGLISH)

    def test_japanese_breaks_between_characters_but_never_before_a_full_stop(self):
        lines = self.body("あ" * 21 + "。" + "い" * 20)  # the middle of the text is just before 。
        self.assertEqual("".join(lines), "あ" * 21 + "。" + "い" * 20)
        self.assertEqual(sorted(map(len, lines)), [20, 22])

    def greedy(self, explanation: str, width: int, height: int) -> hud_png.Layout:
        with mock.patch.object(hud_png, "_balance", lambda text, lines, *_, **__: lines):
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

    def test_a_term_named_in_the_explanation_stays_whole(self):
        # The even split of this one falls between 달리 and 인.
        text = "로우 앵글(Low Angle)로 천천히 다가가는 달리 인(Dolly-In)이 인물을 크고 위압적으로 느끼게 한다."
        with_terms, without = (
            [run.text for run in lines_in(lay_out(card(text, terms=terms)), self.style.text_color)] for terms in (TERMS, ())
        )
        self.assertTrue(without[0].endswith(" 달리"), without)
        self.assertTrue(with_terms[1].startswith("달리 인(Dolly-In)"), with_terms)

    def test_a_short_keyword_is_not_left_alone_on_the_last_line(self):
        style = self.style
        keywords = FULL_LENGTH["keywords"][1]
        changed = 0
        frames = ((1280, 720), (720, 1280), (1080, 1080))
        for (width, height), length in itertools.product(frames, range(40, len(keywords) + 1)):
            prompt = keywords[:length].rstrip(" ,")
            with self.subTest(frame=(width, height), prompt=prompt[-30:]):
                with mock.patch.object(hud_png, "_keep_company", lambda text, lines, *_: lines):
                    greedy = lines_in(lay_out(card(prompt=prompt), width, height, show_prompt=True), style.prompt_color)
                lines = lines_in(lay_out(card(prompt=prompt), width, height, show_prompt=True), style.prompt_color)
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
        frames = ((1280, 720), (1440, 1080), (720, 1280), (1080, 1080), (640, 360))
        for (width, height), length, unit in itertools.product(frames, (40, 200, 400), ("W", "word, ", "가", "단어 ")):
            text = (unit * length)[:length].strip()
            layout = lay_out(card(text, text, (HudTerm(text),)), width, height, show_prompt=True)
            for kind, color in (
                ("explanation", style.text_color), ("prompt", style.prompt_color), ("term", style.term_color),
            ):
                with self.subTest(frame=(width, height), length=length, unit=unit, kind=kind):
                    shown = "".join(run.text for run in lines_in(layout, color))
                    if shown.replace(" ", "") != text.replace(" ", ""):
                        self.assertTrue(shown.endswith("…"), shown[-20:])

    def test_keywords_line_up_after_the_prompt_label(self):
        layout = lay_out(card(prompt=LONG_PROMPT), show_prompt=True)
        keywords = lines_in(layout, self.style.prompt_color)
        label = next(run for run in layout.runs if run.text == PROMPT_LABEL)
        self.assertGreater(len(keywords), 1)
        self.assertEqual(len({run.x for run in keywords}), 1)
        self.assertGreater(keywords[0].x, label.x + columns(label.text, label.size))
        self.assertEqual(keywords[0].baseline, label.baseline)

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
                result = self.render([card()], size, out="%dx%d" % size, badges={1: FREEZE_BADGE})
                self.assertEqual(result["backend"], self.backend)
                for path in (result["cards"][1], result["badged"][1], result["blank"]):
                    png = Png(path, pixels=False)
                    self.assertEqual((png.width, png.height, png.depth, png.color_type), (*size, 8, 6))

    def test_the_longest_accepted_texts_are_shown_whole(self):
        for name, (explanation, prompt) in FULL_LENGTH.items():
            self.assertLessEqual(display_width(explanation), EXPLANATION_MAX_COLUMNS, name)
            self.assertLessEqual(len(prompt), PROMPT_MAX_CHARS, name)
            self.assertGreaterEqual(max(display_width(explanation), len(prompt)), 190, name)
        for text, limit in (
            (LONGEST_TERM.name, TERM_NAME_MAX_COLUMNS), (LONGEST_TERM.tag, TAG_MAX_CHARS),
            (LONGEST_TERM.meaning, TERM_MEANING_MAX_COLUMNS),
        ):
            self.assertIn(display_width(text), (limit, limit - 1, limit - 2), text)
        for path in filter(None, (KOREAN_FONT, NANUM_FONT, JAPANESE_FONT)):
            for size in ALL_FRAMES:
                style = make_style(*size)
                canvas = hud_png._BACKENDS[self.backend](FontChoice("", path), style)
                self.addCleanup(canvas.close)
                for name, (explanation, prompt) in FULL_LENGTH.items():
                    with self.subTest(font=path.name, size=size, text=name):
                        layout = hud_png.layout_card(
                            card(explanation, prompt, (LONGEST_TERM, *TERMS)),
                            style, canvas.measure, canvas.ascent, canvas.descent, show_prompt=True,
                        )
                        self.assertTrue("".join(term_lines(layout)).startswith(reads(LONGEST_TERM)))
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
        badges = {3: slow_badge(0.5), 12: FREEZE_BADGE, 99: FREEZE_BADGE}
        result = self.render([card(number=n) for n in (3, 7, 12)], badges=badges)
        self.assertEqual(
            sorted(p.name for p in (self.out / "out").iterdir()),
            ["blank.png", "hud_0003.png", "hud_0003_slow.png", "hud_0007.png", "hud_0012.png", "hud_0012_freeze.png"],
        )
        self.assertEqual((list(result["cards"]), list(result["badged"])), ([3, 7, 12], [3, 12]))

    def test_bars_are_translucent_and_the_rest_is_clear(self):
        style = make_style(640, 360)
        result = self.render([card()], show_prompt=True)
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
            ("explanation", style.text_color, range(360 - bottom, 360)),
            ("term label", style.accent_color, range(360 - bottom, 360)),
            ("term", style.term_color, range(360 - bottom, 360)),
            ("prompt", style.prompt_color, range(360 - bottom, 360)),
        ):
            with self.subTest(text=name):
                self.assertTrue(png.has(color, rows))

    def test_glyph_edges_use_straight_alpha(self):
        style = make_style(640, 360)
        png = Png(self.render([card(terms=())])["cards"][1])  # only white text in the bottom bar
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
        long = Png(self.render([card(LONG_KOREAN)], out="b")["cards"][1]).bars()
        style = make_style(640, 360)
        self.assertEqual(short[0], long[0])
        self.assertGreater(long[1], short[1] + style.size_body)

    def test_a_badge_is_painted_inside_the_top_bar_and_changes_nothing_else(self):
        width, height = 640, 360
        style = make_style(width, height)
        result = self.render([card(number=1), card(number=2)], badges={1: FREEZE_BADGE, 2: slow_badge(0.5)})
        for number, solid_rows in ((1, "all"), (2, "middle")):
            with self.subTest(badge=result["badged"][number].name):
                plain, badged = Png(result["cards"][number]), Png(result["badged"][number])
                top, _ = plain.bars()
                changed = [y for y in range(height) if plain.rows[y] != badged.rows[y]]
                self.assertLess(changed[-1], top)
                columns_changed = [x for x in range(width) if any(plain.pixel(x, y) != badged.pixel(x, y) for y in changed)]
                self.assertGreater(columns_changed[0], width * 2 // 3)
                self.assertLessEqual(columns_changed[-1], width - style.margin_x)
                # The icon: two bars as solid at the top as in the middle, or a triangle that points right.
                icon = range(columns_changed[0], columns_changed[0] + round(style.size_label * 0.62))
                rows = [y for y in changed if badged.pixel(icon[0], y)[3] > 200]
                solid = [
                    [x - icon[0] for x in icon if badged.pixel(x, y) == (*style.accent_color, 255)]
                    for y in (rows[1], rows[len(rows) // 2])
                ]
                if solid_rows == "all":
                    self.assertEqual(solid[0], solid[1])
                    self.assertIn(plain.pixel(icon[0] + len(icon) // 2, rows[1]), [badged.pixel(x, rows[1]) for x in icon])
                else:
                    self.assertEqual(solid[1], list(range(len(solid[1]))))
                    self.assertGreater(len(solid[1]), 0.6 * len(icon))
                    self.assertLess(len(solid[0]), 0.35 * len(icon))

    def test_missing_is_empty_for_korean_english_and_japanese(self):
        self.assertEqual(self.render([card(KOREAN), card(ENGLISH, number=2), card(JAPANESE, number=3)])["missing"], "")

    def test_characters_no_font_has_are_reported_once_and_left_out(self):
        result = self.render([card("빛\U000f0000 속에서 \U000f0000"), card("빛 속에서", number=2)])
        self.assertEqual(result["missing"], "\U000f0000")
        clean = self.render([card("빛 속에서")], out="clean")
        self.assertEqual(result["cards"][1].read_bytes(), clean["cards"][1].read_bytes())

    def test_every_kind_of_text_that_is_drawn_is_checked_for_missing_characters(self):
        odd = "\U0010ff00\U0010ff01\U0010ff02\U0010ff03\U0010ff04"  # icon fonts use other private characters
        a_card = card(
            prompt=f"rim light {odd[0]}", terms=(HudTerm("Low Angle", "로우 앵글" + odd[1], "구도" + odd[2]),), label="용어" + odd[3]
        )
        badges = {1: Badge("slow", "0.5x SLOW" + odd[4])}
        self.assertEqual(self.render([a_card], badges=badges)["missing"], odd[3] + odd[1] + odd[2] + odd[4])
        self.assertEqual(self.render([a_card], show_prompt=True)["missing"], odd[3] + odd[1] + odd[2] + odd[0])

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
        result = self.render(cards, (320, 180), badges={n: FREEZE_BADGE for n in range(1, 301, 10)})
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
        options = {"badges": {1: slow_badge(0.5), 2: FREEZE_BADGE}, "show_prompt": True}
        mine = self.render(cards, **options)
        theirs = hud_png.render_cards(
            cards, make_style(640, 360), self.font, self.out / "ct", backend="coretext", **options
        )
        for kind, number in itertools.product(("cards", "badged"), (1, 2)):
            self.assertEqual(Png(mine[kind][number]).bars(), Png(theirs[kind][number]).bars())

    @unittest.skipUnless("coretext" in hud_png.available_backends(), "compares with CoreText")
    def test_both_backends_put_the_same_words_on_the_same_lines(self):
        for size in ((1920, 1080), (1280, 720), (1440, 1080), (1080, 1920), (640, 360)):
            style = make_style(*size)
            canvases = [hud_png._BACKENDS[name](self.font, style) for name in ("coretext", "pillow")]
            for canvas in canvases:
                self.addCleanup(canvas.close)
            for a_card in sample_cards("ko") + sample_cards("en"):
                with self.subTest(size=size, shot=a_card.number, text=a_card.explanation[:12]):
                    mac, pillow = (
                        [
                            (run.text, run.size)
                            for run in hud_png.layout_card(
                                a_card, style, canvas.measure, canvas.ascent, canvas.descent, show_prompt=True
                            ).runs
                        ]
                        for canvas in canvases
                    )
                    self.assertEqual(mac, pillow)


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
