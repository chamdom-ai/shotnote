"""validate_annotations.py: every rule of data-formats.md, the shots.json cross-check and the CLI."""

from __future__ import annotations

import contextlib
import io
import json
import math
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

import helpers

import _common
import validate_annotations as va

MINI_TAXONOMY = helpers.FIXTURES / "taxonomy_mini.md"
HUGE = 10**400  # a legal JSON integer that does not fit a float


def shots_doc(*spans: tuple[float, float]) -> dict[str, Any]:
    spans = spans or ((0.0, 2.0), (2.0, 3.5), (3.5, 4.0))
    return {
        "schema_version": 1,
        "source": {"mode": "standalone", "video": "source.mp4", "url": None, "import_path": None},
        "video": {"duration": spans[-1][1], "width": 1280, "height": 720, "fps": 30.0, "has_audio": True},
        "detection": {"method": "ffmpeg-scdet"},
        "shots": [
            {
                "shot_id": number,
                "start": start,
                "end": end,
                "duration": round(end - start, 3),
                "keyframe": f"keyframes/shot_{number:03d}.jpg",
                "strip": None,
                "hints": {"description": "a harbor"},
            }
            for number, (start, end) in enumerate(spans, start=1)
        ],
    }


def annotations_doc(*spans: tuple[float, float]) -> dict[str, Any]:
    spans = spans or ((0.0, 2.0), (2.0, 3.5), (3.5, 4.0))
    return {
        "schema_version": 1,
        "language": "en",
        "shots": [
            {
                "shot_id": number,
                "start": start,
                "end": end,
                "tags": ["Low Angle", "Dolly-In"],
                "explanation": "The camera looks up, so the subject feels powerful.",
                "prompt_keywords": "low-angle dolly-in, golden hour rim light, 35mm",
            }
            for number, (start, end) in enumerate(spans, start=1)
        ],
    }


class RuleCase(unittest.TestCase):
    def assert_message(self, messages: list[str], prefix: str, *needles: str) -> None:
        """Exactly one message, naming the field first."""
        self.assertEqual(len(messages), 1, messages)
        self.assertTrue(messages[0].startswith(f"{prefix}: "), messages[0])
        for needle in needles:
            self.assertIn(needle, messages[0])


class Shots(RuleCase):
    def setUp(self) -> None:
        self.doc = shots_doc()

    def assert_valid(self) -> None:
        self.assertEqual(va.validate_shots(self.doc), ([], []))

    def assert_error(self, prefix: str, *needles: str) -> None:
        self.assert_message(va.validate_shots(self.doc)[0], prefix, *needles)

    def test_valid(self) -> None:
        self.assert_valid()

    def test_top_level(self) -> None:
        for doc in (None, [], "x", 1):
            with self.subTest(doc=doc):
                self.assert_message(va.validate_shots(doc)[0], "shots.json", "expected an object")

    def test_schema_version(self) -> None:
        for value in (2, 0, "1", None, True, 1.0):
            with self.subTest(value=value):
                self.doc["schema_version"] = value
                self.assert_error("schema_version", "expected 1", repr(value))
        del self.doc["schema_version"]
        self.assert_error("schema_version")

    def test_source_mode(self) -> None:
        for mode in ("standalone", "reav", "rea-video"):
            self.doc["source"]["mode"] = mode
            self.assert_valid()
        for mode in ("rea_video", "", None, ["reav"]):
            with self.subTest(mode=mode):
                self.doc["source"]["mode"] = mode
                self.assert_error("source.mode", "standalone, reav, rea-video")
        self.doc["source"] = "source.mp4"
        self.assert_error("source")

    def test_source_strings_or_null(self) -> None:
        for key in ("video", "url", "import_path"):
            for value in ("x", None):
                self.doc["source"][key] = value
                self.assert_valid()
            self.doc["source"][key] = 5
            self.assert_error(f"source.{key}", "string or null")
            self.doc["source"][key] = None
        del self.doc["source"]["url"], self.doc["source"]["import_path"]
        self.assert_valid()

    def test_video_numbers(self) -> None:
        for key in ("width", "height", "fps"):
            self.doc["video"][key] = None
            self.assert_valid()
            for value in (0, -1, "720", True, math.nan, math.inf, HUGE):
                with self.subTest(key=key, value=str(value)[:8]):
                    self.doc["video"][key] = value
                    self.assert_error(f"video.{key}", "positive number")
            self.doc["video"][key] = 30
        for value in (0, -4.0, "4", True, math.nan):
            with self.subTest(key="duration", value=value):
                self.doc["video"]["duration"] = value
                self.assert_error("video.duration", "positive number")
        self.doc["video"] = None
        self.assert_error("video", "expected an object")

    def test_video_duration_is_null_only_without_a_video_file(self) -> None:
        self.doc["video"]["duration"] = None
        self.doc["source"].update(mode="reav", video=None)
        self.assert_valid()
        self.doc["source"].update(mode="reav", video="source.mp4")
        self.assert_error("video.duration", "without a video file")
        self.doc["source"].update(mode="standalone", video=None)
        self.assert_error("video.duration", "without a video file")

    def test_has_audio(self) -> None:
        for value in (True, False, None):
            self.doc["video"]["has_audio"] = value
            self.assert_valid()
        for value in (1, "yes"):
            self.doc["video"]["has_audio"] = value
            self.assert_error("video.has_audio")

    def test_detection_is_an_optional_object(self) -> None:
        self.doc["detection"] = {}
        self.assert_valid()
        del self.doc["detection"]
        self.assert_valid()
        for value in ("scdet", None):
            self.doc["detection"] = value
            self.assert_error("detection")

    def test_shots_is_a_non_empty_array(self) -> None:
        for value in ([], {}, None):
            self.doc["shots"] = value
            self.assert_error("shots", "non-empty array")
        self.doc = shots_doc()
        self.doc["shots"][1] = "2.0-3.5"
        self.assert_error("shots[1]", "expected an object")

    def test_ids_count_up_from_one(self) -> None:
        for value in (1, 3, 0, "2", 2.0, None):
            with self.subTest(value=value):
                self.doc["shots"][1]["shot_id"] = value
                self.assert_error("shots[1].shot_id", "expected 2")
        self.doc = shots_doc((0.0, 1.0))
        self.doc["shots"][0]["shot_id"] = True
        self.assert_error("shots[0].shot_id")

    def test_times_are_numbers(self) -> None:
        for key in ("start", "end"):
            for value in (None, "1.0", True, math.nan, math.inf, HUGE):
                with self.subTest(key=key, value=str(value)[:8]):
                    self.doc = shots_doc()
                    self.doc["shots"][1][key] = value
                    self.assert_error(f"shot 2 (shots[1].{key})", "number of seconds")

    def test_start_and_end(self) -> None:
        self.doc["shots"][0].update(start=-0.1, duration=2.1)
        self.assert_error("shot 1 (shots[0].start)", "0 or more")
        self.doc = shots_doc()
        for end in (2.0, 1.0):
            self.doc["shots"][1]["end"] = end
            self.assert_error("shot 2 (shots[1].end)", "greater than start")

    def test_duration_is_end_minus_start(self) -> None:
        for value in (2.002, 1.998, 2):
            self.doc["shots"][0]["duration"] = value
            self.assert_valid()
        for value in (2.003, 1.997, None, "2.0", True):
            with self.subTest(value=value):
                self.doc["shots"][0]["duration"] = value
                self.assert_error("shot 1 (shots[0].duration)", "end - start = 2.0")

    def test_last_shot_ends_with_the_video(self) -> None:
        self.doc["video"]["duration"] = 3.95
        self.assert_valid()
        self.doc["video"]["duration"] = 3.94
        self.assert_error("shot 3 (shots[2].end)", "past the end of the video")

    def test_images(self) -> None:
        for key in ("keyframe", "strip"):
            self.doc["shots"][0][key] = None
            self.assert_valid()
            self.doc["shots"][0][key] = 7
            self.assert_error(f"shot 1 (shots[0].{key})", "string or null")
            self.doc["shots"][0][key] = "a.jpg"
        del self.doc["shots"][0]["strip"]
        self.assert_valid()
        del self.doc["shots"][0]["keyframe"]
        self.assert_error("shot 1 (shots[0].keyframe)", "missing")

    def test_hints_hold_strings(self) -> None:
        self.doc["shots"][0]["hints"] = {}
        self.assert_valid()
        del self.doc["shots"][0]["hints"]
        self.assert_valid()
        for value in (None, ["a"], "a"):
            self.doc["shots"][0]["hints"] = value
            self.assert_error("shot 1 (shots[0].hints)", "expected an object")
        self.doc["shots"][0]["hints"] = {"camera": "pan", "motion": 0.5}
        self.assert_error("shot 1 (shots[0].hints['motion'])", "expected a string")

    def test_ordered_and_never_overlapping(self) -> None:
        self.doc = shots_doc((0.0, 2.0), (2.5, 3.0))
        self.assert_valid()
        self.doc = shots_doc((0.0, 2.0), (1.999, 3.0))
        self.assert_valid()
        self.doc = shots_doc((0.0, 2.0), (1.998, 3.0))
        self.assert_error("shot 2 (shots[1].start)", "1.998 is before the previous shot ends (2.0)")
        self.doc = shots_doc((2.0, 3.0), (0.0, 2.0))
        self.doc["video"]["duration"] = 3.0
        self.assert_error("shot 2 (shots[1].start)", "ordered by start")

    def test_every_message_names_the_shot_by_number_and_path(self) -> None:
        broken = {"start": 9.0, "end": 9.5, "duration": 7, "keyframe": 1, "strip": 1, "hints": {"a": 1}}
        fields = ["duration", "end", "keyframe", "strip", "hints['a']"]
        self.doc["shots"][2].update(broken)
        errors = va.validate_shots(self.doc)[0]
        self.assertEqual([e.split(": ")[0] for e in errors], [f"shot 3 (shots[2].{field})" for field in fields])
        self.doc["shots"][2]["shot_id"] = 7  # not what the stills are numbered by, so not a name to use
        errors = va.validate_shots(self.doc)[0]
        self.assertEqual([e.split(": ")[0] for e in errors], [f"shots[2].{field}" for field in ["shot_id", *fields]])


class Annotations(RuleCase):
    def setUp(self) -> None:
        self.doc = annotations_doc()
        self.shot = self.doc["shots"][0]
        self.taxonomy = _common.load_taxonomy(MINI_TAXONOMY)

    def check(self) -> tuple[list[str], list[str]]:
        return va.validate_annotations(self.doc, taxonomy=self.taxonomy)

    def assert_clean(self) -> None:
        self.assertEqual(self.check(), ([], []))

    def assert_error(self, prefix: str, *needles: str) -> None:
        self.assert_message(self.check()[0], prefix, *needles)

    def assert_warning(self, prefix: str, *needles: str) -> None:
        errors, warnings = self.check()
        self.assertEqual(errors, [])
        self.assert_message(warnings, prefix, *needles)

    def test_valid(self) -> None:
        self.assert_clean()

    def test_top_level(self) -> None:
        for doc in (None, [], "x"):
            with self.subTest(doc=doc):
                self.assert_message(va.validate_annotations(doc)[0], "annotations.json", "expected an object")

    def test_schema_version(self) -> None:
        for value in (2, "1", None, True, 1.0):
            with self.subTest(value=value):
                self.doc["schema_version"] = value
                self.assert_error("schema_version", "expected 1", repr(value))

    def test_unknown_fields_are_warnings(self) -> None:
        self.doc["video"] = {}
        self.assert_warning("video", "unknown field")
        del self.doc["video"]
        self.shot["notes"] = "x"
        self.assert_warning("shot 1 (shots[0].notes)", "unknown field")

    def test_language_tag(self) -> None:
        for value in ("en", "en-US", "pt-BR", "zh-Hant-TW", "fil"):
            with self.subTest(value):
                self.doc["language"] = value
                self.assertEqual(self.check()[0], [])
        for value in ("korean", "", "pt_BR", "e", "ko\n", None, 1, ["ko"]):
            with self.subTest(value=value):
                self.doc["language"] = value
                self.assert_error("language", "BCP 47", repr(value))

    def test_language_defaults_to_english(self) -> None:
        del self.doc["language"]
        self.assert_clean()
        self.shot["explanation"] = "아래에서 올려다본다."
        self.assert_warning("shot 1 (shots[0].explanation)", "'en'")

    def test_title(self) -> None:
        self.doc["title"] = "샘플"
        self.assert_clean()
        for value in (None, 3):
            self.doc["title"] = value
            self.assert_error("title", "expected a string")

    def test_shots_is_a_non_empty_array(self) -> None:
        for value in ([], {}, None):
            self.doc["shots"] = value
            self.assert_error("shots", "non-empty array")
        self.doc["shots"] = annotations_doc()["shots"]
        self.doc["shots"][2] = None
        self.assert_error("shots[2]", "expected an object")

    def test_shot_id(self) -> None:
        for value in (0, -1, "1", 1.0, True, None):
            with self.subTest(value=value):
                self.shot["shot_id"] = value
                self.assert_error("shots[0].shot_id", "positive integer")
        self.shot["shot_id"] = 2
        self.assert_error("shot 2 (shots[1].shot_id)", "2 is annotated more than once")

    def test_times(self) -> None:
        for key in ("start", "end"):
            for value in (None, "1.0", True, math.nan, math.inf, HUGE):
                with self.subTest(key=key, value=str(value)[:8]):
                    self.doc = annotations_doc()
                    self.doc["shots"][1][key] = value
                    self.assert_error(f"shot 2 (shots[1].{key})", "number of seconds")
        self.doc = annotations_doc((-1.0, 2.0))
        self.assert_error("shot 1 (shots[0].start)", "0 or more")
        for end in (0.0, -0.5):
            self.doc = annotations_doc((0.0, end))
            self.assert_error("shot 1 (shots[0].end)", "greater than start")

    def test_shots_may_be_listed_in_any_order(self) -> None:
        self.doc["shots"].reverse()
        self.assert_clean()

    def test_overlap(self) -> None:
        self.doc = annotations_doc((0.0, 2.0), (1.999, 3.0))
        self.assert_clean()
        self.doc = annotations_doc((0.0, 2.0), (1.998, 3.0))
        self.assertEqual(self.check()[0], ["shot 2 (shots[1]): 1.998-3.0 overlaps shot 1 (shots[0]), which runs 0.0-2.0"])
        self.doc = annotations_doc((0.0, 1.0), (1.0, 2.5), (4.0, 5.0), (2.0, 3.5))
        self.assertEqual(self.check()[0], ["shot 4 (shots[3]): 2.0-3.5 overlaps shot 2 (shots[1]), which runs 1.0-2.5"])
        self.doc["shots"][1]["shot_id"] = None
        self.assertEqual(self.check()[0][1], "shot 4 (shots[3]): 2.0-3.5 overlaps shots[1], which runs 1.0-2.5")

    def test_overlap_with_a_shot_that_contains_several(self) -> None:
        self.doc = annotations_doc((3.0, 4.0), (0.0, 10.0), (1.0, 2.0))
        self.assertEqual(
            self.check()[0],
            [
                "shot 3 (shots[2]): 1.0-2.0 overlaps shot 2 (shots[1]), which runs 0.0-10.0",
                "shot 1 (shots[0]): 3.0-4.0 overlaps shot 2 (shots[1]), which runs 0.0-10.0",
            ],
        )

    def test_two_or_three_tags(self) -> None:
        tags = ["Low Angle", "Dolly-In", "Hard Cut", "Wide Shot"]
        for count in (2, 3):
            self.shot["tags"] = tags[:count]
            self.assert_clean()
        for count in (0, 1, 4):
            with self.subTest(count=count):
                self.shot["tags"] = tags[:count]
                self.assert_error("shot 1 (shots[0].tags)", f"expected 2 or 3 tags, got {count}")
        for value in ("Low Angle, Dolly-In", None, {"a": 1}):
            with self.subTest(value=value):
                self.shot["tags"] = value
                self.assert_error("shot 1 (shots[0].tags)", "expected an array")

    def test_tag_length(self) -> None:
        self.taxonomy = None
        self.shot["tags"] = ["Low Angle", "A" * 40]
        self.assert_clean()
        self.shot["tags"] = ["Low Angle", "A" * 41]
        self.assert_error("shot 1 (shots[0].tags[1])", "41 characters", "limit is 40")
        self.shot["tags"] = ["Low Angle", "X"]
        self.assert_clean()

    def test_tag_characters(self) -> None:
        self.taxonomy = None
        self.shot["tags"] = ["Low Angle", "Shot/Reverse Shot (A+B) & Worm's-Eye No. 2"[:40]]
        self.assert_clean()
        for tag in ("로우 앵글", "Low Angle (로우)", "Café Shot", "Low, Angle", "Low\nAngle", "Low|Angle", "{Low}", "-Low",
                    " Low", "Low ", "Low\u00a0Angle", "Dolly\u2011In"):
            with self.subTest(tag):
                self.shot["tags"] = ["Wide Shot", tag]
                self.assert_error("shot 1 (shots[0].tags[1])", "not a standard English term", repr(tag))
        for tag in ("", "  ", None, 5):
            with self.subTest(tag=tag):
                self.shot["tags"] = ["Wide Shot", tag]
                self.assert_error("shot 1 (shots[0].tags[1])", "non-empty string")

    def test_duplicate_tags_ignore_case_and_hyphens(self) -> None:
        for repeat in ("Dolly-In", "DOLLY-IN", "Dolly In"):
            with self.subTest(repeat):
                self.shot["tags"] = ["Dolly-In", "Low Angle", repeat]
                self.assertEqual(self.check()[0], [f"shot 1 (shots[0].tags[2]): {repeat!r} repeats 'Dolly-In'"])

    def test_two_names_for_one_term_are_duplicates(self) -> None:
        for first, second in (("CU", "Close-Up"), ("Close-Up", "CU"), ("Push-In", "Track-In")):
            with self.subTest(first=first, second=second):
                self.shot["tags"] = [first, "Low Angle", second]
                self.assertEqual(
                    self.check()[0], [f"shot 1 (shots[0].tags[2]): {second!r} repeats {first!r}, another name for the same term"]
                )
        self.taxonomy = None  # without one, nothing says that they are the same
        self.shot["tags"] = ["CU", "Close-Up"]
        self.assert_clean()

    def test_title_case_warning(self) -> None:
        self.shot["tags"] = ["low angle", "Dolly-In"]
        self.assert_warning("shot 1 (shots[0].tags[0])", "Title Case", "write 'Low Angle'")
        self.taxonomy = None
        for tag in ("Close-up", "rack focus", "180-degree Rule"):
            with self.subTest(tag):
                self.shot["tags"] = ["Low Angle", tag]
                self.assert_warning("shot 1 (shots[0].tags[1])", "Title Case", repr(tag))
        for tag in ("Over-the-Shoulder Shot", "Rule of Thirds", "35mm Lens", "J-Cut", "POV", "Worm's-Eye View", "Dolly in"):
            with self.subTest(tag):
                self.shot["tags"] = ["Low Angle", tag]
                self.assert_clean()

    def test_tag_outside_the_taxonomy(self) -> None:
        self.shot["tags"] = ["Low Angle", "Snorricam"]
        self.assert_warning("shot 1 (shots[0].tags[1])", "'Snorricam' is not in the taxonomy", "glossary")
        self.doc["glossary"] = {"Snorricam": "A camera strapped to the actor."}
        self.assert_clean()
        self.shot["tags"] = ["Low Angle", "Push In"]
        self.doc.pop("glossary")
        self.assert_clean()

    def test_explanation_width(self) -> None:
        for language, text, columns in (
            ("en", "a" * 110, 110),
            ("ko", "가" * 55, 110),
        ):
            with self.subTest(language=language, columns=columns):
                self.doc["language"] = language
                self.shot["explanation"] = text
                self.assertEqual([m for ms in self.check() for m in ms if "display columns" in m], [])
        self.doc["language"] = "en"
        for text in ("a" * 111, "a" * 200):
            self.shot["explanation"] = text
            self.assert_warning("shot 1 (shots[0].explanation)", f"{len(text)} display columns", "a third line")
        self.shot["explanation"] = "a" * 201
        self.assert_error("shot 1 (shots[0].explanation)", "201 display columns", "limit is 200")

    def test_cjk_counts_two_columns(self) -> None:
        self.doc = annotations_doc((0.0, 1.0))
        self.shot = self.doc["shots"][0]
        self.doc.update(language="ko", glossary={"Low Angle": "낮은 구도.", "Dolly-In": "다가가기."})
        self.shot["explanation"] = "가" * 55 + "a"
        self.assert_warning("shot 1 (shots[0].explanation)", "111 display columns")
        self.shot["explanation"] = "가" * 100
        self.assert_warning("shot 1 (shots[0].explanation)", "200 display columns")
        self.shot["explanation"] = "가" * 100 + "a"
        self.assert_error("shot 1 (shots[0].explanation)", "201 display columns")

    def test_explanation_is_one_line_of_text(self) -> None:
        for value in ("", "  ", None, 5, ["a"]):
            with self.subTest(value=value):
                self.shot["explanation"] = value
                self.assert_error("shot 1 (shots[0].explanation)", "expected one sentence")
        for value in ("a\nb", "a\n", "a\r\nb", "a\u2028b", "a\x0bb"):
            with self.subTest(value=value):
                self.shot["explanation"] = value
                self.assert_error("shot 1 (shots[0].explanation)", "single line")
        for value, code in (("a\x00b", "U+0000"), ("a\x1b[1m", "U+001B"), ("a\tb", "U+0009"), ("a\ud83d", "U+D83D")):
            with self.subTest(code):
                self.shot["explanation"] = value
                self.assert_error("shot 1 (shots[0].explanation)", "control character", code)
        self.shot["explanation"] = r"""Quotes " ' \ {\b1} 100% : , | * emoji 🎬 stay."""
        self.assert_clean()

    def test_language_script_warnings(self) -> None:
        glossary = {"Low Angle": "x", "Dolly-In": "x"}
        for language, text, expected in (
            ("ko", "The camera looks up.", "Hangul"),
            ("ko-KR", "カメラが見上げる。", "Hangul"),
            ("ja", "The camera looks up.", "Hiragana"),
            ("zh-Hant", "The camera looks up.", "Cjk"),
            ("en", "카메라가 올려다본다.", "set 'language'"),
            ("en-GB", "カメラ", "set 'language'"),
        ):
            with self.subTest(language=language, text=text):
                self.doc = annotations_doc((0.0, 1.0))
                self.doc.update(language=language, glossary=glossary)
                self.doc["shots"][0]["explanation"] = text
                self.assert_warning("shot 1 (shots[0].explanation)", expected)
        for language, text in (
            ("ko", "로우 앵글(Low Angle)로 올려다본다."),
            ("ja", "ローアングル(Low Angle)で見上げる。"),
            ("zh", "低角度仰拍。"),
            ("fr", "La caméra regarde vers le haut."),
        ):
            with self.subTest(language=language, text=text):
                self.doc = annotations_doc((0.0, 1.0))
                self.doc.update(language=language, glossary=glossary)
                self.doc["shots"][0]["explanation"] = text
                self.assert_clean()

    def test_prompt_length(self) -> None:
        self.shot["prompt_keywords"] = "a" * 200
        self.assert_clean()
        self.shot["prompt_keywords"] = "a" * 201
        self.assert_error("shot 1 (shots[0].prompt_keywords)", "201 characters", "limit is 200")

    def test_prompt_is_one_english_string(self) -> None:
        self.shot["prompt_keywords"] = ["low angle", "35mm"]
        self.assert_error("shot 1 (shots[0].prompt_keywords)", "got an array", "join")
        for value in ("", " ", None, 5):
            with self.subTest(value=value):
                self.shot["prompt_keywords"] = value
                self.assert_error("shot 1 (shots[0].prompt_keywords)", "expected a comma-separated English string")
        for value, found in (
            ("로우 앵글, 35mm", "로우앵글"), ("low–angle", "–"), ("low angle\t35mm", "\\t"), ("caf\u00e9", "é")
        ):
            with self.subTest(value):
                self.shot["prompt_keywords"] = value
                self.assert_error("shot 1 (shots[0].prompt_keywords)", "printable ASCII", found)
        self.shot["prompt_keywords"] = "low angle,\n35mm"
        self.assert_error("shot 1 (shots[0].prompt_keywords)", "single line")
        self.shot["prompt_keywords"] = "로우,\n35mm"
        self.assertEqual(len(self.check()[0]), 2)

    def test_glossary_shape(self) -> None:
        self.doc["glossary"] = {"Low Angle": "The camera looks up."}
        self.assert_clean()
        for value in ([], "Low Angle", 3):
            self.doc["glossary"] = value
            self.assert_error("glossary", "expected an object")
        for value in ("", " ", None, ["x"]):
            with self.subTest(value=value):
                self.doc["glossary"] = {"Low Angle": value}
                self.assert_error("glossary['Low Angle']", "one-line definition")
        for value in ("a\nb", "a\rb"):
            with self.subTest(value=value):
                self.doc["glossary"] = {"Low Angle": value}
                self.assert_error("glossary['Low Angle']", "single line")

    def test_unused_glossary_entry(self) -> None:
        self.doc["glossary"] = {"low angle": "Matched by spelling.", "Push-In": "Matched by alias."}
        self.assert_clean()
        for shot in self.doc["shots"]:
            shot["tags"] = ["Worm's-Eye View", "Track-In"]
        self.assert_clean()
        for term in ("Crane Shot", "로우 앵글"):
            with self.subTest(term):
                self.doc["glossary"] = {term: "x"}
                self.assert_warning(f"glossary[{term!r}]", "no shot uses this tag")

    def test_other_languages_need_a_definition_for_every_tag(self) -> None:
        self.doc = annotations_doc((0.0, 1.0))
        self.doc["language"] = "ko"
        self.doc["shots"][0]["explanation"] = "아래에서 올려다본다."
        self.assert_warning("glossary", "no 'ko' definition for Low Angle, Dolly-In")
        self.doc["glossary"] = {"Low Angle": "낮은 구도."}
        self.assert_warning("glossary", "no 'ko' definition for Dolly-In")
        self.doc["glossary"]["Push-In"] = "다가가는 움직임."
        self.assert_clean()

    def test_missing_definitions_are_summed_up_while_the_file_is_partial(self) -> None:
        names = [f"Term {n}" for n in range(1, 38)]
        self.doc = annotations_doc(*((float(n), n + 1.0) for n in range(19)))
        self.doc["language"] = "ko"
        for number, shot in enumerate(self.doc["shots"]):
            shot.update(tags=[names[2 * number], (names + ["Term 1"])[2 * number + 1]], explanation="올려다본다.")

        def warning(**options: Any) -> list[str]:
            return va.validate_annotations(self.doc, **options)[1]

        self.assertEqual(
            warning(allow_partial=True),
            ["glossary: 37 tag(s) have no 'ko' definition yet: Term 1, Term 2, Term 3, Term 4, Term 5 … and 32 more"],
        )
        self.assertEqual(warning(), [f"glossary: no 'ko' definition for {', '.join(names)}"])
        self.doc["glossary"] = {name: "뜻." for name in names[5:]}
        self.assertEqual(
            warning(allow_partial=True),
            ["glossary: 5 tag(s) have no 'ko' definition yet: Term 1, Term 2, Term 3, Term 4, Term 5"],
        )
        self.doc["glossary"].update({name: "뜻." for name in names[:5]})
        self.assertEqual((warning(allow_partial=True), warning()), ([], []))

    def test_every_message_names_the_shot_by_number_and_path(self) -> None:
        broken = {"mood": 1, "start": None, "tags": ["a", "a"], "explanation": "", "prompt_keywords": ""}
        self.shot.update(broken, shot_id=81)
        errors, warnings = self.check()
        fields = ["start", "tags[1]", "explanation", "prompt_keywords"]
        self.assertEqual([e.split(": ")[0] for e in errors], [f"shot 81 (shots[0].{field})" for field in fields])
        self.assertEqual(
            {w.split(": ")[0] for w in warnings},
            {"shot 81 (shots[0].mood)", "shot 81 (shots[0].tags[0])", "shot 81 (shots[0].tags[1])"},
        )
        self.shot["shot_id"] = "81"
        errors, warnings = self.check()
        self.assertEqual([e.split(": ")[0] for e in errors], [f"shots[0].{field}" for field in ["shot_id", *fields]])
        self.assertEqual({w.split(": ")[0] for w in warnings}, {"shots[0].mood", "shots[0].tags[0]", "shots[0].tags[1]"})

    def test_every_problem_is_reported_at_once(self) -> None:
        self.doc["shots"][0]["tags"] = ["Low Angle"]
        self.doc["shots"][1]["explanation"] = ""
        self.doc["shots"][2]["prompt_keywords"] = None
        self.assertEqual(
            [e.split(":")[0] for e in self.check()[0]],
            ["shot 1 (shots[0].tags)", "shot 2 (shots[1].explanation)", "shot 3 (shots[2].prompt_keywords)"],
        )


class CrossCheck(RuleCase):
    def errors(self, doc: dict[str, Any], shots: dict[str, Any], **options: Any) -> list[str]:
        return va.validate_annotations(doc, shots, **options)[0]

    def test_unknown_shot(self) -> None:
        doc = annotations_doc((0.0, 2.0), (2.0, 3.5), (3.5, 4.0), (4.0, 5.0))
        self.assert_message(self.errors(doc, shots_doc()), "shot 4 (shots[3].shot_id)", "4 is not a shot in shots.json")

    def test_drift_tolerance(self) -> None:
        # Pairs whose float difference lands on either side of 0.05.
        for reference in (0.0, 1.0, 4.4, 7.8, 100.0):
            shots = shots_doc((reference, reference + 1))
            for drift, expected in ((0.05, 0), (-0.05, 0), (0.06, 1), (-0.06, 1)):
                for key, base in (("start", reference), ("end", reference + 1)):
                    time = round(base + drift, 3)
                    if time < 0:
                        continue
                    with self.subTest(key=key, base=base, drift=drift):
                        doc = annotations_doc((reference, reference + 1))
                        doc["shots"][0][key] = time
                        self.assertEqual(len(self.errors(doc, shots)), expected)

    def test_drift_message(self) -> None:
        doc = annotations_doc()
        doc["shots"][2]["end"] = 4.2
        self.assert_message(self.errors(doc, shots_doc()), "shot 3 (shots[2])", "3.5-4.2", "(3.5-4.0)", "copy them from shot 3")

    def test_missing_shots(self) -> None:
        doc = annotations_doc()
        del doc["shots"][1]
        self.assert_message(self.errors(doc, shots_doc()), "shots", "no annotation for shot(s) 2;", "--allow-partial")
        self.assertEqual(self.errors(doc, shots_doc(), allow_partial=True), [])

    def test_many_missing_shots_are_abbreviated(self) -> None:
        shots = shots_doc(*((float(n), n + 1.0) for n in range(20)))
        errors = self.errors(annotations_doc((0.0, 1.0)), shots)
        self.assert_message(errors, "shots", "2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13 …")

    def test_allow_partial_still_checks_ids_and_times(self) -> None:
        doc = annotations_doc((0.0, 2.0), (2.2, 3.5))
        doc["shots"][0]["shot_id"] = 9
        self.assertEqual(len(self.errors(doc, shots_doc(), allow_partial=True)), 2)


class CommandLine(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(prefix="shotnote-validate-")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)

    def save(self, name: str, doc: Any) -> Path:
        path = self.dir / name
        _common.write_json(path, doc)
        return path

    def run_script(self, *args: object, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return helpers.run_script("validate_annotations.py", *args, "--taxonomy", MINI_TAXONOMY, check=False, env=env)

    def validate(self, *args: object) -> subprocess.CompletedProcess[str]:
        """Like run_script, without the cost of a new interpreter."""
        argv = [*map(str, args), "--taxonomy", str(MINI_TAXONOMY)]
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            code = va.main(argv)
        return subprocess.CompletedProcess(argv, code, out.getvalue(), err.getvalue())

    def test_valid_files(self) -> None:
        path = self.save("annotations.json", annotations_doc())
        proc = self.run_script(path, "--shots", self.save("shots.json", shots_doc()))
        self.assertEqual((proc.returncode, proc.stderr), (0, ""))
        self.assertEqual(proc.stdout, f"OK: 3 shot(s) annotated, 0 warning(s) in {path}\n")

    def test_errors_print_one_per_line(self) -> None:
        doc = annotations_doc()
        doc["shots"][0]["tags"] = ["Low Angle"]
        doc["shots"][1]["explanation"] = "a\nb"
        proc = self.run_script(self.save("annotations.json", doc))
        self.assertEqual((proc.returncode, proc.stderr), (1, ""))
        lines = proc.stdout.splitlines()
        self.assertEqual(lines[0], "error: shot 1 (shots[0].tags): expected 2 or 3 tags, got 1")
        self.assertEqual(lines[1], "error: shot 2 (shots[1].explanation): must be a single line")
        self.assertTrue(lines[2].startswith("INVALID: 2 error(s), 0 warning(s)"))

    def test_warnings_alone_still_exit_zero(self) -> None:
        doc = annotations_doc()
        doc["mood"] = "tense"
        proc = self.validate(self.save("annotations.json", doc))
        self.assertEqual(proc.returncode, 0)
        self.assertIn("warning: mood: unknown field, ignored\n", proc.stdout)
        self.assertIn("1 warning(s)", proc.stdout)

    def test_json_output(self) -> None:
        doc = annotations_doc()
        proc = self.validate(self.save("good.json", doc), "--json")
        self.assertEqual((proc.returncode, json.loads(proc.stdout)), (0, {"valid": True, "errors": [], "warnings": []}))
        doc["shots"][0]["prompt_keywords"] = "로우 앵글 é 🎬"
        proc = self.run_script(self.save("bad.json", doc), "--json", env={"PYTHONIOENCODING": "cp1252"})
        self.assertEqual(proc.returncode, 1, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertFalse(result["valid"])
        self.assertIn("'로우앵글é🎬'", result["errors"][0])

    def test_messages_count_shots_like_the_hud_in_text_and_json(self) -> None:
        doc = annotations_doc(*((float(n), n + 1.0) for n in range(81)))
        doc["shots"][80]["explanation"] = ""
        path = self.save("annotations.json", doc)
        message = "shot 81 (shots[80].explanation): expected one sentence, got ''"
        self.assertIn(f"error: {message}\n", self.validate(path).stdout)
        self.assertEqual(json.loads(self.validate(path, "--json").stdout)["errors"], [message])

    def test_partial_flag_shortens_the_glossary_warning(self) -> None:
        doc = annotations_doc()
        doc["language"] = "ko"
        for shot, tags in zip(doc["shots"], (["Low Angle", "Dolly-In"], ["Wide Shot", "Close-Up"], ["Hard Cut", "Static Shot"])):
            shot.update(tags=tags, explanation="올려다본다.")
        path = self.save("annotations.json", doc)
        self.assertIn(
            "warning: glossary: 6 tag(s) have no 'ko' definition yet: "
            "Low Angle, Dolly-In, Wide Shot, Close-Up, Hard Cut … and 1 more\n",
            self.validate(path, "--allow-partial").stdout,
        )
        self.assertIn("Close-Up, Hard Cut, Static Shot\n", self.validate(path).stdout)

    def test_partial(self) -> None:
        doc = annotations_doc()
        del doc["shots"][2]
        path, shots = self.save("annotations.json", doc), self.save("shots.json", shots_doc())
        self.assertEqual(self.validate(path, "--shots", shots).returncode, 1)
        self.assertEqual(self.validate(path, "--shots", shots, "--allow-partial").returncode, 0)

    def test_invalid_shots_file_is_reported_under_its_own_name(self) -> None:
        shots = shots_doc()
        shots["shots"][1]["shot_id"] = 5
        shots_path = self.save("shots.json", shots)
        proc = self.validate(self.save("annotations.json", annotations_doc()), "--shots", shots_path)
        self.assertEqual(proc.returncode, 1)
        errors = [line for line in proc.stdout.splitlines() if line.startswith("error: ")]
        self.assertEqual(len(errors), 1, errors)
        self.assertTrue(errors[0].startswith(f"error: {shots_path}: shots[1].shot_id: expected 2"), errors[0])

    def test_shots_file_holding_null_is_not_ignored(self) -> None:
        proc = self.validate(self.save("annotations.json", annotations_doc()), "--shots", self.save("shots.json", None))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("expected an object at the top level, got NoneType", proc.stdout)

    def test_empty_shots_argument_is_not_ignored(self) -> None:
        self.assertEqual(self.validate(self.save("annotations.json", annotations_doc()), "--shots", "").returncode, 2)

    def test_unreadable_files_exit_two_with_one_line(self) -> None:
        good = self.save("annotations.json", annotations_doc())
        broken = self.dir / "broken.json"
        broken.write_text('{"shots": [', encoding="utf-8")
        binary = self.dir / "clip.mp4"
        binary.write_bytes(b"\x00\x00\x00\x18ftyp\xff\xfe\x80")
        for bad, message in (
            (self.dir / "absent.json", "cannot read"),
            (self.dir, "cannot read"),
            (broken, "is not valid JSON"),
            (binary, "is not a UTF-8 text file"),
        ):
            for args in ((bad,), (good, "--shots", bad)):
                with self.subTest(file=bad.name, position=len(args)):
                    proc = self.validate(*args)
                    self.assertEqual((proc.returncode, proc.stdout), (2, ""))
                    self.assertEqual(len(proc.stderr.splitlines()), 1, proc.stderr)
                    self.assertTrue(proc.stderr.startswith("error: "), proc.stderr)
                    self.assertIn(message, proc.stderr)
                    self.assertIn(str(bad), proc.stderr)

    def test_unusable_taxonomy_exits_two(self) -> None:
        path = self.save("annotations.json", annotations_doc())
        proc = helpers.run_script("validate_annotations.py", path, "--taxonomy", self.dir / "absent.md", check=False)
        self.assertEqual((proc.returncode, proc.stdout), (2, ""))
        self.assertIn("cannot read taxonomy", proc.stderr)

    def test_usage_error_exits_two(self) -> None:
        self.assertEqual(helpers.run_script("validate_annotations.py", check=False).returncode, 2)

    def test_byte_order_mark(self) -> None:
        path = self.dir / "bom.json"
        path.write_bytes(b"\xef\xbb\xbf" + json.dumps(annotations_doc()).encode())
        self.assertEqual(self.validate(path).returncode, 0)

    def test_deeply_nested_values_exit_two_with_one_line(self) -> None:
        path = self.dir / "deep.json"
        for depth in (101, 990, 100_000):
            with self.subTest(depth=depth):
                doc = json.dumps({**annotations_doc(), "title": "@"})
                path.write_text(doc.replace('"@"', "[" * depth + "]" * depth), encoding="utf-8")
                proc = self.run_script(path)
                self.assertEqual((proc.returncode, proc.stdout), (2, ""), proc.stderr[-500:])
                self.assertEqual(proc.stderr, f"error: {path} is nested more than 100 levels deep\n")

    def test_half_an_emoji_in_a_key_prints_in_every_locale(self) -> None:
        path = self.dir / "annotations.json"
        path.write_text(json.dumps({**annotations_doc(), "\ud83dkey": 1}), encoding="utf-8")
        for env in ({"LC_ALL": "C"}, {"PYTHONIOENCODING": "utf-8:surrogateescape"}):
            with self.subTest(env=env):
                proc = self.run_script(path, env=env)
                self.assertEqual((proc.returncode, proc.stderr), (0, ""))
                self.assertIn("warning: \\ud83dkey: unknown field, ignored\n", proc.stdout)

    def test_messages_survive_a_legacy_console(self) -> None:
        doc = annotations_doc()
        doc["shots"][0]["prompt_keywords"] = "로우 앵글"
        proc = self.run_script(self.save("annotations.json", doc), env={"PYTHONIOENCODING": "cp1252"})
        self.assertEqual((proc.returncode, proc.stderr), (1, ""))
        self.assertIn("error: shot 1 (shots[0].prompt_keywords): must be English", proc.stdout)


if __name__ == "__main__":
    unittest.main()
