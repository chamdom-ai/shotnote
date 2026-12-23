"""hud.py: which card says what, and how big the HUD is on each frame size."""

from __future__ import annotations

import math
import unittest
from typing import Any

import helpers

import _common
from hud import (
    FREEZE_BADGE,
    LATIN_EM,
    TERM_SEPARATOR,
    HudCard,
    HudTerm,
    build_cards,
    fixed_text,
    make_style,
    resolve_terms,
    slow_badge,
    speed_label,
    term_label,
)

TEXT_SIZES = ("size_label", "size_body", "size_term", "size_prompt")
TAXONOMY = _common.load_taxonomy(helpers.FIXTURES / "taxonomy_mini.md")


def shot(shot_id: int, start: float, end: float, **changes: Any) -> dict[str, Any]:
    return {
        "shot_id": shot_id,
        "start": start,
        "end": end,
        "tags": ["Low Angle", "Dolly-In"],
        "explanation": f"Shot {shot_id}.",
        "prompt_keywords": f"keywords {shot_id}",
        **changes,
    }


def card(number: int = 1, total: int = 1, start: float = 0.0, end: float = 1.0, hours: bool = False) -> HudCard:
    return HudCard(number, total, start, end, ("A", "B"), "Text.", "text", hours)


class Cards(unittest.TestCase):
    def test_playback_order_whatever_the_file_order(self) -> None:
        source = [shot(3, 3.5, 4.0), shot(1, 0, 2), shot(2, 2, 3.5)]
        cards = build_cards({"shots": source})
        self.assertEqual([(c.number, c.total) for c in cards], [(1, 3), (2, 3), (3, 3)])
        self.assertEqual([c.explanation for c in cards], ["Shot 1.", "Shot 2.", "Shot 3."])
        self.assertEqual([s["shot_id"] for s in source], [3, 1, 2])

    def test_partial_annotations_keep_each_shot_id_and_drop_the_total(self) -> None:
        cards = build_cards({"shots": [shot(2, 2, 3), shot(7, 9, 10)]})
        self.assertEqual([(c.shot_label, c.number) for c in cards], [("SHOT 02", 2), ("SHOT 07", 7)])

    def test_text_is_carried_over_trimmed(self) -> None:
        (only,) = build_cards({"shots": [shot(1, 0, 2, tags=["Wide Shot", "Hard Cut", "Golden Hour"],
                                              explanation="  넓게 보여 준다. ", prompt_keywords=" wide shot, 24mm ")]})
        self.assertEqual(only.tags, ("Wide Shot", "Hard Cut", "Golden Hour"))
        self.assertEqual((only.explanation, only.prompt_keywords), ("넓게 보여 준다.", "wide shot, 24mm"))
        self.assertEqual(only.duration, 2.0)

    def test_shot_label_padding(self) -> None:
        for number, total, label in (
            (1, 1, "SHOT 01/01"),
            (3, 12, "SHOT 03/12"),
            (99, 99, "SHOT 99/99"),
            (3, 100, "SHOT 003/100"),
            (100, 100, "SHOT 100/100"),
        ):
            with self.subTest(label):
                self.assertEqual(card(number, total).shot_label, label)

    def test_time_label(self) -> None:
        self.assertEqual(card(start=7.0, end=7.8).time_label, "00:07.00 – 00:07.80 · 0.80s")
        self.assertEqual(card(start=59.0, end=61.25, hours=True).time_label, "0:00:59.00 – 0:01:01.25 · 2.25s")

    def test_time_label_duration_is_the_difference_of_the_times_shown(self) -> None:
        self.assertEqual(card(start=0.542, end=0.958).time_label, "00:00.54 – 00:00.96 · 0.42s")
        self.assertEqual(card(start=0.006, end=0.016).time_label, "00:00.01 – 00:00.02 · 0.01s")

    def test_every_card_shows_hours_once_the_video_passes_one_hour(self) -> None:
        cards = build_cards({"shots": [shot(1, 0, 10), shot(2, 3590, 3600)]})
        self.assertEqual(
            [c.time_label for c in cards], ["0:00:00.00 – 0:00:10.00 · 10.00s", "0:59:50.00 – 1:00:00.00 · 10.00s"]
        )
        cards = build_cards({"shots": [shot(1, 0, 10), shot(2, 3580, 3590)]})
        self.assertEqual(cards[1].time_label, "59:40.00 – 59:50.00 · 10.00s")

    def test_hours_switch_agrees_with_rounding(self) -> None:
        (only,) = build_cards({"shots": [shot(1, 3590, 3599.997)]})
        self.assertEqual(only.time_label, "0:59:50.00 – 1:00:00.00 · 10.00s")

    def test_terms_follow_the_tags_of_each_shot(self) -> None:
        glossary = {
            "Low Angle": {"name": "로우 앵글", "meaning": "올려다보는 구도"},
            "Dolly-In": {"name": "달리 인", "meaning": "다가가는 움직임"},
        }
        shots = [shot(1, 0, 2, tags=["Dolly-In", "Low Angle"]), shot(2, 2, 3, tags=["Low Angle", "Hard Cut"])]
        cards = build_cards({"language": "ko", "shots": shots, "glossary": glossary}, TAXONOMY)
        self.assertEqual(
            [[term.text for term in c.terms] for c in cards],
            [
                ["달리 인(Dolly-In: 다가가는 움직임)", "로우 앵글(Low Angle: 올려다보는 구도)"],
                ["로우 앵글(Low Angle: 올려다보는 구도)", "Hard Cut"],
            ],
        )
        self.assertEqual({c.term_label for c in cards}, {"용어"})

    def test_a_guide_without_a_language_is_english(self) -> None:
        (only,) = build_cards({"shots": [shot(1, 0, 2)]}, TAXONOMY)
        self.assertEqual(only.term_label, "TERMS")
        self.assertEqual(only.terms[0].text, "Low Angle (camera looks up at the subject)")


class TermText(unittest.TestCase):
    def test_every_combination_of_name_and_meaning(self) -> None:
        for name, meaning, head, detail in (
            ("로우 앵글", "올려다보는 구도", "로우 앵글", "(Low Angle: 올려다보는 구도)"),
            ("로우 앵글", "", "로우 앵글", "(Low Angle)"),
            ("", "올려다보는 구도", "Low Angle", " (올려다보는 구도)"),
            ("", "", "Low Angle", ""),
        ):
            with self.subTest(name=name, meaning=meaning):
                term = HudTerm("Low Angle", name, meaning)
                self.assertEqual((term.head, term.detail, term.text), (head, detail, head + detail))

    def test_only_a_latin_head_is_set_off_by_a_space(self) -> None:
        for name, text in (
            ("ローアングル", "ローアングル(Low Angle)"),
            ("低角度", "低角度(Low Angle)"),
            ("Contre-plongée", "Contre-plongée (Low Angle)"),
            ("Нижний ракурс", "Нижний ракурс (Low Angle)"),
            ("POV 샷", "POV 샷(Low Angle)"),
            ("샷 A", "샷 A (Low Angle)"),
        ):
            with self.subTest(name):
                self.assertEqual(HudTerm("Low Angle", name).text, text)


class ResolveTerms(unittest.TestCase):
    def resolve(self, tag: str, glossary: Any = None, language: str | None = "ko", taxonomy: Any = TAXONOMY) -> HudTerm:
        doc: dict[str, Any] = {"shots": [{"tags": [tag, "Hard Cut"]}]}
        if language:
            doc["language"] = language
        if glossary is not None:
            doc["glossary"] = glossary
        terms = resolve_terms(doc, taxonomy)
        self.assertEqual(list(terms), [tag, "Hard Cut"])
        return terms[tag]

    def test_entry_under_the_tag_in_any_spelling(self) -> None:
        for key in ("Low Angle", "low angle", "Low-Angle"):
            with self.subTest(key):
                term = self.resolve("Low Angle", {key: {"name": " 로우 앵글 ", "meaning": "올려다보는 구도"}})
                self.assertEqual(term, HudTerm("Low Angle", "로우 앵글", "올려다보는 구도"))

    def test_the_standard_name_lends_its_meaning_but_not_its_name(self) -> None:
        entry = {"name": "달리 인", "meaning": "다가가는 움직임"}
        self.assertEqual(self.resolve("Track-In", {"Dolly-In": entry}), HudTerm("Track-In", "", "다가가는 움직임"))
        self.assertEqual(self.resolve("Track-In", {"Dolly-In": entry}, taxonomy=None), HudTerm("Track-In"))

    def test_the_standard_name_lends_even_when_a_shot_uses_it(self) -> None:
        doc = {
            "language": "ko",
            "shots": [{"tags": ["Dolly-In", "Low Angle"]}, {"tags": ["Track-In", "push in"]}],
            "glossary": {"Dolly-In": {"name": "달리 인", "meaning": "다가가는 움직임"}},
        }
        terms = resolve_terms(doc, TAXONOMY)
        self.assertEqual(terms["Dolly-In"], HudTerm("Dolly-In", "달리 인", "다가가는 움직임"))
        self.assertEqual(terms["Track-In"], HudTerm("Track-In", "", "다가가는 움직임"))
        self.assertEqual(terms["push in"], HudTerm("push in", "", "다가가는 움직임"))
        self.assertEqual(terms["Low Angle"], HudTerm("Low Angle"))

    def test_no_other_name_lends_anything_whether_a_shot_uses_it_or_not(self) -> None:
        shipped = _common.load_taxonomy()
        glossary = {"Pan Left": {"name": "왼쪽 팬", "meaning": "카메라를 왼쪽으로 돌리는 움직임"}}
        for shots in ([["Pan Right", "Low Angle"]], [["Pan Right", "Low Angle"], ["Low Angle", "pan left"]]):
            with self.subTest(shots=shots):
                doc = {"language": "ko", "shots": [{"tags": tags} for tags in shots], "glossary": glossary}
                self.assertEqual(resolve_terms(doc, shipped)["Pan Right"], HudTerm("Pan Right"))
                english = resolve_terms({**doc, "language": "en"}, shipped)["Pan Right"]
                self.assertEqual(english, HudTerm("Pan Right", "", shipped.lookup("Pan").short))
        self.assertEqual(self.resolve("Dolly-In", {"Push-In": {"meaning": "밀고 들어가기"}}), HudTerm("Dolly-In"))

    def test_the_tags_own_entry_comes_first(self) -> None:
        for own, term in (
            ({"meaning": "따라 들어가기"}, HudTerm("Track-In", "", "따라 들어가기")),
            ({"name": "트랙 인"}, HudTerm("Track-In", "트랙 인", "다가가는 움직임")),
            ({"name": "트랙 인", "meaning": "따라 들어가기"}, HudTerm("Track-In", "트랙 인", "따라 들어가기")),
        ):
            for order in ("own entry last", "own entry first"):
                with self.subTest(own=own, order=order):
                    entries = [("Dolly-In", {"name": "달리 인", "meaning": "다가가는 움직임"}), ("Track-In", own)]
                    glossary = dict(entries if order == "own entry last" else reversed(entries))
                    self.assertEqual(self.resolve("Track-In", glossary), term)

    def test_a_bare_string_is_a_definition_and_not_for_the_hud(self) -> None:
        self.assertEqual(self.resolve("Low Angle", {"Low Angle": "낮은 구도."}), HudTerm("Low Angle"))
        self.assertEqual(
            self.resolve("Low Angle", {"Low Angle": "A low view."}, "en"),
            HudTerm("Low Angle", "", "camera looks up at the subject"),
        )

    def test_an_english_guide_falls_back_on_the_taxonomy(self) -> None:
        for language in ("en", "en-GB", None):
            with self.subTest(language=language):
                self.assertEqual(self.resolve("Push-In", None, language).meaning, "camera rolls toward the subject")
        own = {"Dolly-In": {"meaning": "camera glides in"}}
        self.assertEqual(self.resolve("Dolly-In", own, "en").meaning, "camera glides in")
        self.assertEqual(self.resolve("Straight Cut", None, "en").meaning, "")  # its table has no short text
        self.assertEqual(self.resolve("Snorricam", None, "en"), HudTerm("Snorricam"))
        self.assertEqual(self.resolve("Dolly-In", None, "en", taxonomy=None), HudTerm("Dolly-In"))

    def test_other_languages_never_borrow_the_english_text(self) -> None:
        for language in ("ko", "ja", "pt-BR"):
            with self.subTest(language):
                self.assertEqual(self.resolve("Dolly-In", None, language), HudTerm("Dolly-In"))
                self.assertEqual(self.resolve("Dolly-In", {"Dolly-In": {"name": "x"}}, language), HudTerm("Dolly-In", "x"))

    def test_a_name_that_is_just_the_tag_is_dropped(self) -> None:
        for name in ("Low Angle", "low angle", "Low-Angle"):
            with self.subTest(name):
                self.assertEqual(self.resolve("Low Angle", {"Low Angle": {"name": name, "meaning": "x"}}), HudTerm("Low Angle", "", "x"))

    def test_a_localized_name_may_contain_the_tag(self) -> None:
        for tag, name in (("POV", "POV 샷"), ("Handheld", "Handheld 촬영"), ("Match Cut", "매치 컷 Match Cut")):
            with self.subTest(name):
                self.assertEqual(self.resolve(tag, {tag: {"name": name, "meaning": "x"}}).name, name)


class Labels(unittest.TestCase):
    def test_term_label_by_primary_language(self) -> None:
        for language, label in (
            ("en", "TERMS"), ("ko", "용어"), ("ko-KR", "용어"), ("KO", "용어"), ("ja-JP", "用語"), ("fr", "TERMS"), ("kok", "TERMS"),
        ):
            with self.subTest(language):
                self.assertEqual(term_label(language), label)

    def test_fixed_text_covers_everything_the_hud_adds_by_itself(self) -> None:
        for language in ("en", "ko", "ja"):
            doc = {"language": language, "shots": [shot(1, 0, 4000, tags=["A", "B"], explanation="x", prompt_keywords="x")]}
            doc["glossary"] = {"A": {"name": "A名", "meaning": "x"}, "B": {"meaning": "x"}}
            (only,) = build_cards(doc)
            added = "".join((
                only.shot_label, HudCard(7, 0, 0, 1, (), "", "").shot_label, only.time_label, only.term_label, TERM_SEPARATOR,
                *(term.detail for term in only.terms), "PROMPT", "…", FREEZE_BADGE.label, *(slow_badge(n / 100).label for n in range(10, 100)),
            ))
            with self.subTest(language):
                self.assertEqual(set(added) - set(fixed_text(language)) - set("ABx"), set())

    def test_speed_and_badges(self) -> None:
        for factor, label in ((0.5, "0.5x"), (0.25, "0.25x"), (0.1, "0.1x"), (0.333, "0.33x"), (0.4, "0.4x"), (0.99, "0.99x"), (0.999, "0.99x")):
            with self.subTest(factor):
                self.assertEqual(speed_label(factor), label)
        badge = slow_badge(0.5)
        self.assertEqual((badge.kind, badge.label), ("slow", "0.5x SLOW"))
        self.assertEqual((FREEZE_BADGE.kind, FREEZE_BADGE.label), ("freeze", "FREEZE"))


class Style(unittest.TestCase):
    SIZES = ((1280, 720), (1920, 1080), (640, 360), (720, 1280), (960, 2000), (2560, 1440))

    def test_text_is_the_same_share_of_the_short_side_everywhere(self) -> None:
        for width, height in self.SIZES:
            style, short = make_style(width, height), min(width, height)
            with self.subTest(size=f"{width}x{height}"):
                self.assertEqual((style.width, style.height), (width, height))
                for name, share in (("size_body", 0.044), ("size_label", 0.036), ("size_term", 0.034), ("size_prompt", 0.034)):
                    self.assertAlmostEqual(getattr(style, name), short * share, delta=0.5, msg=name)
                self.assertGreater(style.size_body, style.size_label)
                self.assertGreaterEqual(style.size_label, style.size_term)

    def test_margins_follow_the_width(self) -> None:
        for width, height in self.SIZES:
            with self.subTest(size=f"{width}x{height}"):
                self.assertAlmostEqual(make_style(width, height).margin_x, width * 0.03, delta=0.5)

    def test_turning_the_frame_keeps_the_text_size(self) -> None:
        landscape, portrait = make_style(1280, 720), make_style(720, 1280)
        for name in (*TEXT_SIZES, "pad_y", "line_gap"):
            self.assertEqual(getattr(landscape, name), getattr(portrait, name), name)

    def test_line_limits_hold_the_longest_valid_text(self) -> None:
        for width, height in (*self.SIZES, (1080, 1080), (1440, 1080)):
            with self.subTest(size=f"{width}x{height}"):
                style = make_style(width, height)
                smallest = math.ceil(style.size_body * style.min_text_scale)
                per_line = int((width - 2 * style.margin_x) / smallest)
                self.assertGreaterEqual(per_line * style.max_body_lines, 110)  # 200 columns of CJK, plus slack
                if (width, height) in self.SIZES:
                    self.assertEqual(style.max_body_lines, 4 if height > width else 3)
                    self.assertEqual(style.max_prompt_lines, 5 if height > width else 3)
        self.assertEqual(make_style(1080, 1080).max_body_lines, 4)
        self.assertEqual(make_style(1440, 1080).max_body_lines, 3)

    def test_term_lines_hold_the_line_budget_and_the_longest_valid_term(self) -> None:
        longest = HudTerm("T" * _common.TAG_MAX_CHARS, "n" * _common.TERM_NAME_MAX_COLUMNS, "m" * _common.TERM_MEANING_MAX_COLUMNS)
        for width, height in (*self.SIZES, (1080, 1080), (1440, 1080)):
            with self.subTest(size=f"{width}x{height}"):
                style = make_style(width, height)
                letter = math.ceil(style.size_term * style.min_text_scale) * LATIN_EM
                room = width - 2 * style.margin_x - len("PROMPT ") * style.size_label * LATIN_EM
                holds = int(room / letter) * style.max_term_lines
                self.assertGreaterEqual(holds, len(longest.text))
                self.assertGreaterEqual(holds, _common.TERM_LINE_COLUMNS)  # what the validator lets through unwarned
        lines = {size: make_style(*size).max_term_lines for size in ((1920, 1080), (1280, 720), (1440, 1080), (1080, 1920))}
        self.assertEqual(lines, {(1920, 1080): 2, (1280, 720): 2, (1440, 1080): 3, (1080, 1920): 4})

    def test_small_frames_stay_legible(self) -> None:
        for size in ((160, 90), (90, 160), (16, 16)):
            with self.subTest(size=size):
                style = make_style(*size)
                self.assertEqual([getattr(style, name) for name in TEXT_SIZES], [10, 12, 10, 10])
                self.assertEqual((style.margin_x, style.pad_y, style.line_gap), (8, 4, 2))

    def test_full_bars_leave_most_of_the_picture_visible(self) -> None:
        for width, height in self.SIZES:
            style = make_style(width, height)
            top = 2 * style.pad_y + style.size_label
            lines = style.max_body_lines + style.max_term_lines
            bottom = (
                2 * style.pad_y + style.max_body_lines * style.size_body
                + style.max_term_lines * style.size_term + (lines - 1) * style.line_gap
            )
            with self.subTest(size=f"{width}x{height}"):
                self.assertLess((top + bottom) / height, 0.4)


if __name__ == "__main__":
    unittest.main()
