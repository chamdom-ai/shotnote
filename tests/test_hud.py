"""hud.py: which card says what, and how big the HUD is on each frame size."""

from __future__ import annotations

import math
import unittest
from typing import Any

import helpers  # noqa: F401  (puts the scripts on sys.path)

from hud import HudCard, build_cards, make_style

TEXT_SIZES = ("size_label", "size_tag", "size_body", "size_prompt")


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


class Style(unittest.TestCase):
    SIZES = ((1280, 720), (1920, 1080), (640, 360), (720, 1280), (960, 2000), (2560, 1440))

    def test_text_is_the_same_share_of_the_short_side_everywhere(self) -> None:
        for width, height in self.SIZES:
            style, short = make_style(width, height), min(width, height)
            with self.subTest(size=f"{width}x{height}"):
                self.assertEqual((style.width, style.height), (width, height))
                for name, share in (("size_body", 0.044), ("size_label", 0.036), ("size_tag", 0.036), ("size_prompt", 0.034)):
                    self.assertAlmostEqual(getattr(style, name), short * share, delta=0.5, msg=name)
                self.assertGreater(style.size_body, style.size_label)
                self.assertGreaterEqual(style.size_label, style.size_prompt)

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

    def test_small_frames_stay_legible(self) -> None:
        for size in ((160, 90), (90, 160), (16, 16)):
            with self.subTest(size=size):
                style = make_style(*size)
                self.assertEqual([getattr(style, name) for name in TEXT_SIZES], [10, 10, 12, 10])
                self.assertEqual((style.margin_x, style.pad_y, style.line_gap), (8, 4, 2))

    def test_full_bars_leave_most_of_the_picture_visible(self) -> None:
        for width, height in self.SIZES:
            style = make_style(width, height)
            top = 2 * style.pad_y + 2 * style.size_label + style.line_gap
            lines = style.max_body_lines + style.max_prompt_lines
            bottom = (
                2 * style.pad_y + style.max_body_lines * style.size_body
                + style.max_prompt_lines * style.size_prompt + (lines - 1) * style.line_gap
            )
            with self.subTest(size=f"{width}x{height}"):
                self.assertLess((top + bottom) / height, 0.5)


if __name__ == "__main__":
    unittest.main()
