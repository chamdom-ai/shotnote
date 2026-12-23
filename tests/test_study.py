"""study.py: which shots a study video holds or slows, for how long and at what speed."""

from __future__ import annotations

import unittest
from typing import Any

import helpers

import _common
import study
from study import StudyStep, moves_camera, plan_study, reading_seconds, slow_factor_for

TAXONOMY = _common.load_taxonomy(helpers.FIXTURES / "taxonomy_mini.md")
PLAYED = StudyStep()
MOVING, STILL = ["Low Angle", "Dolly-In"], ["Low Angle", "Close-Up"]


def plan(duration: float, tags: list[str] = STILL, *, start: float = 0.0, taxonomy: Any = TAXONOMY,
         options: dict[str, Any] | None = None, **fields: Any) -> StudyStep:
    """What the plan says about one shot."""
    shot = {"shot_id": 7, "start": start, "end": round(start + duration, 3), "tags": tags, **fields}
    steps = plan_study([shot], taxonomy, **(options or {}))
    assert list(steps) == [7]
    return steps[7]


class ExplicitModes(unittest.TestCase):
    def test_a_stated_mode_beats_every_automatic_rule(self) -> None:
        for auto in study.AUTO_RULES:
            for duration in (0.8, 5.0):
                with self.subTest(auto=auto, duration=duration):
                    options = {"auto": auto}
                    self.assertEqual(plan(duration, MOVING, study_mode="normal", options=options), PLAYED)
                    self.assertEqual(plan(duration, MOVING, study_mode="freeze", options=options), StudyStep("freeze", hold=1.5))
                    self.assertEqual(plan(duration, STILL, study_mode="slow", options=options).mode, "slow")

    def test_a_shots_own_numbers_beat_the_defaults(self) -> None:
        options = {"slow_factor": 0.8, "freeze_duration": 3.0}
        self.assertEqual(plan(2, study_mode="slow", slow_factor=0.35, options=options), StudyStep("slow", factor=0.35))
        self.assertEqual(plan(2, study_mode="freeze", freeze_duration=0.4, options=options), StudyStep("freeze", hold=0.4))
        self.assertEqual(plan(2, study_mode="slow", options=options), StudyStep("slow", factor=0.8))
        self.assertEqual(plan(2, study_mode="freeze", options=options), StudyStep("freeze", hold=3.0))

    def test_a_shot_names_the_frame_to_hold(self) -> None:
        self.assertEqual(plan(2, start=10, study_mode="freeze", freeze_at=11.5), StudyStep("freeze", hold=1.5, at=11.5))
        self.assertIsNone(plan(2, start=10, study_mode="freeze").at)
        held = plan(2, start=10, study_mode="slow", freeze_duration=2, freeze_at=10.25)
        self.assertEqual(held, StudyStep("slow", factor=0.5, hold=2.0, at=10.25))
        # A slowed shot that is not held has no frame to hold.
        self.assertEqual(plan(2, start=10, study_mode="slow", freeze_at=10.25), StudyStep("slow", factor=0.5))

    def test_a_stated_speed_is_kept_even_when_the_shot_stays_too_short(self) -> None:
        self.assertEqual(plan(0.3, study_mode="slow", slow_factor=0.9).factor, 0.9)


class AutomaticRule(unittest.TestCase):
    def test_what_each_rule_does_with_a_fast_shot(self) -> None:
        for auto, moving, still in (
            ("motion", "slow", "freeze"),
            ("freeze", "freeze", "freeze"),
            ("slow", "slow", "slow"),
            ("off", "normal", "normal"),
        ):
            with self.subTest(auto):
                self.assertEqual(plan(0.8, MOVING, options={"auto": auto}).mode, moving)
                self.assertEqual(plan(0.8, STILL, options={"auto": auto}).mode, still)

    def test_motion_is_the_default(self) -> None:
        self.assertEqual(plan(0.8, MOVING), StudyStep("slow", factor=0.5))
        self.assertEqual(plan(0.8, STILL), StudyStep("freeze", hold=1.5))

    def test_longer_shots_play_as_they_are(self) -> None:
        for auto in study.AUTO_RULES:
            with self.subTest(auto):
                self.assertEqual(plan(1.2, MOVING, options={"auto": auto}), PLAYED)

    def test_threshold_boundary_wherever_the_shot_starts(self) -> None:
        for start in (0.0, 2.4, 7.0, 59.9):  # 8.2 - 7.0 is a hair under 1.2 in floating point
            with self.subTest(start=start):
                self.assertEqual(plan(1.2, start=start).mode, "normal")
                self.assertEqual(plan(1.199, start=start).mode, "freeze")
        self.assertEqual(plan(1.9, options={"fast_threshold": 2.0}).mode, "freeze")
        self.assertEqual(plan(0.8, options={"fast_threshold": 0.8}).mode, "normal")

    def test_without_a_taxonomy_fast_shots_are_held(self) -> None:
        self.assertEqual(plan(0.8, MOVING, taxonomy=None).mode, "freeze")

    def test_unknown_rule(self) -> None:
        with self.assertRaisesRegex(ValueError, "motion, freeze, slow, off.*'fast'"):
            plan(1, options={"auto": "fast"})

    def test_every_shot_gets_a_step_under_its_id(self) -> None:
        shots = [
            {"shot_id": 9, "start": 5, "end": 5.5, "tags": MOVING},
            {"shot_id": 2, "start": 0, "end": 4, "tags": STILL},
            {"shot_id": 4, "start": 4, "end": 5, "tags": STILL, "study_mode": "normal"},
        ]
        self.assertEqual(
            plan_study(shots, TAXONOMY), {9: StudyStep("slow", factor=0.3), 2: PLAYED, 4: PLAYED}
        )


class SlowFactor(unittest.TestCase):
    def test_the_fastest_readable_step_of_the_ladder(self) -> None:
        for duration, factor in (
            (3.0, 0.5),
            (0.75, 0.5),
            (0.749, 0.4),
            (0.6, 0.4),  # 0.6 / 0.4 is a hair under 1.5 in floating point
            (0.599, 0.3),
            (0.45, 0.3),
            (0.449, 0.25),
            (0.375, 0.25),
            (0.1, 0.25),  # nothing makes it readable: the slowest step
        ):
            with self.subTest(duration):
                self.assertEqual(slow_factor_for(duration), factor)

    def test_the_same_length_gets_the_same_speed_wherever_the_shot_starts(self) -> None:
        for duration, factor in ((0.75, 0.5), (0.6, 0.4), (0.45, 0.3)):
            found = {plan(duration, MOVING, start=n / 100).factor for n in range(0, 6000, 7)}
            self.assertEqual(found, {factor}, duration)

    def test_a_faster_start_steps_down_onto_the_ladder(self) -> None:
        self.assertEqual(slow_factor_for(1.2, 0.8), 0.8)
        self.assertEqual(slow_factor_for(1.0, 0.8), 0.5)
        self.assertEqual(slow_factor_for(0.6, 0.8), 0.4)

    def test_a_start_between_steps_only_gets_slower(self) -> None:
        self.assertEqual(slow_factor_for(0.7, 0.45), 0.45)
        self.assertEqual(slow_factor_for(0.6, 0.45), 0.4)

    def test_a_start_below_the_ladder_is_used_as_it_is(self) -> None:
        self.assertEqual(slow_factor_for(5.0, 0.2), 0.2)
        self.assertEqual(slow_factor_for(0.1, 0.2), 0.2)


class ReadingSeconds(unittest.TestCase):
    def columns(self, doc: dict[str, Any], taxonomy: Any = TAXONOMY) -> int:
        """How much text the only shot's reading time stands for."""
        ((shot_id, seconds),) = reading_seconds(doc, taxonomy).items()
        self.assertEqual(shot_id, 7)
        return round(seconds * 30, 6)

    def doc(self, language: str, explanation: str, glossary: Any = None) -> dict[str, Any]:
        shot = {"shot_id": 7, "start": 0, "end": 1, "tags": STILL, "explanation": explanation, "prompt_keywords": "x" * 99}
        return {"language": language, "title": "x" * 99, "shots": [shot], "glossary": glossary}

    def test_english_text(self) -> None:
        doc = self.doc("en", " The camera looks up. ")
        terms = "Low Angle (camera looks up at the subject)  ·  Close-Up (a face or object fills the frame)"
        self.assertEqual(self.columns(doc), len("The camera looks up." + terms))
        self.assertEqual(self.columns(doc, None), len("The camera looks up." + "Low Angle  ·  Close-Up"))

    def test_korean_characters_count_twice(self) -> None:
        doc = self.doc("ko", "올려다본다.")
        bare = 5 * 2 + 1 + len("Low Angle  ·  Close-Up")
        self.assertEqual(self.columns(doc), bare)
        doc["glossary"] = {"Low Angle": {"name": "로우 앵글", "meaning": "낮은 구도", "definition": "가" * 100}}
        # 로우 앵글(Low Angle: 낮은 구도)
        self.assertEqual(self.columns(doc), bare + (4 * 2 + 1) + len("(: )") + (4 * 2 + 1))

    def test_reading_speed(self) -> None:
        doc = self.doc("en", "a" * 38)  # 60 columns with the tags
        for speed, seconds in ((30, 2.0), (60, 1.0), (15, 4.0)):
            with self.subTest(speed):
                self.assertAlmostEqual(reading_seconds(doc, None, speed)[7], seconds)
        self.assertEqual(reading_seconds(doc, None, 0), {})

    def test_every_shot_has_its_own_time(self) -> None:
        doc = self.doc("en", "a" * 38)
        doc["shots"].append({**doc["shots"][0], "shot_id": 3, "explanation": "a" * 68})
        self.assertEqual(reading_seconds(doc, None), {7: 2.0, 3: 3.0})


class TimeToRead(unittest.TestCase):
    """plan_study with the reading times of `reading_seconds`."""

    def held(self, duration: float, needed: float, options: dict[str, Any] | None = None, **fields: Any) -> StudyStep:
        return plan(duration, options={**(options or {}), "read_seconds": {7: needed}}, **fields)

    def test_a_held_shot_stays_until_it_is_read(self) -> None:
        for duration, needed, hold in (
            (0.8, 6.0, 5.2),
            (0.8, 2.301, 1.501),
            (0.8, 2.3, 1.5),
            (0.8, 1.0, 1.5),  # never under the minimum
            (5.0, 3.0, 1.5),
        ):
            for start in (0.0, 7.05):
                with self.subTest(duration=duration, needed=needed, start=start):
                    step = self.held(duration, needed, start=start, study_mode="freeze")
                    self.assertEqual(step, StudyStep("freeze", hold=hold))
        self.assertEqual(self.held(0.8, 2.0, {"freeze_duration": 3.0}, study_mode="freeze").hold, 3.0)
        self.assertEqual(self.held(0.8, 6.0, {"freeze_duration": 3.0}, study_mode="freeze").hold, 5.2)

    def test_a_slowed_shot_is_held_only_when_much_reading_time_is_missing(self) -> None:
        for duration, needed, hold in (
            (1.0, 6.0, 4.0),
            (1.0, 3.001, 1.001),
            (1.0, 3.0, 1.0),
            (1.0, 2.8, 1.0),  # a stop shorter than a second would read as a stutter
            (1.0, 2.5, 1.0),
            (1.0, 2.499, 0.0),
            (1.0, 1.0, 0.0),
        ):
            for start in (0.0, 7.05):
                with self.subTest(duration=duration, needed=needed, start=start):
                    step = self.held(duration, needed, start=start, study_mode="slow")
                    self.assertEqual(step, StudyStep("slow", factor=0.5, hold=hold))
        self.assertEqual(self.held(1.0, 6.0, study_mode="slow", slow_factor=0.25), StudyStep("slow", factor=0.25, hold=2.0))

    def test_the_automatic_rule_sizes_holds_too(self) -> None:
        self.assertEqual(self.held(1.0, 6.0, tags=MOVING), StudyStep("slow", factor=0.5, hold=4.0))
        self.assertEqual(self.held(1.0, 6.0, tags=STILL), StudyStep("freeze", hold=5.0))

    def test_a_shots_own_hold_is_kept(self) -> None:
        for hold in (0.2, 1.0, 9.0):
            with self.subTest(hold):
                self.assertEqual(self.held(1.0, 6.0, study_mode="freeze", freeze_duration=hold), StudyStep("freeze", hold=hold))
                slowed = StudyStep("slow", factor=0.5, hold=hold)
                self.assertEqual(self.held(1.0, 6.0, study_mode="slow", freeze_duration=hold), slowed)
                self.assertEqual(plan(1.0, study_mode="slow", freeze_duration=hold), slowed)

    def test_shots_that_play_as_they_are_stay_that_way(self) -> None:
        self.assertEqual(self.held(2.0, 20.0), PLAYED)
        self.assertEqual(self.held(0.5, 20.0, study_mode="normal"), PLAYED)
        self.assertEqual(self.held(0.5, 20.0, {"auto": "off"}), PLAYED)

    def test_without_a_reading_time_holds_are_not_sized(self) -> None:
        for read_seconds in (None, {}, {8: 20.0}):
            with self.subTest(read_seconds=read_seconds):
                options = {"read_seconds": read_seconds}
                self.assertEqual(plan(1.0, study_mode="freeze", options=options), StudyStep("freeze", hold=1.5))
                self.assertEqual(plan(1.0, study_mode="slow", options=options), StudyStep("slow", factor=0.5))


class MovesCamera(unittest.TestCase):
    def test_a_movement_by_any_of_its_names(self) -> None:
        for tag in ("Dolly-In", "dolly in", "Push-In", "Track In"):
            with self.subTest(tag):
                self.assertTrue(moves_camera(["Low Angle", tag], TAXONOMY))

    def test_what_does_not_move_the_camera(self) -> None:
        for tags in (["Low Angle", "Close-Up"], ["Static Shot"], ["Locked-Off Shot"], ["Snorricam"], []):
            with self.subTest(tags):
                self.assertFalse(moves_camera(tags, TAXONOMY))

    def test_a_movement_counts_beside_a_static_tag(self) -> None:
        self.assertTrue(moves_camera(["Static Shot", "Dolly-In"], TAXONOMY))

    def test_without_a_taxonomy_nothing_is_known_to_move(self) -> None:
        self.assertFalse(moves_camera(["Dolly-In"], None))

    def test_shipped_taxonomy(self) -> None:
        shipped = _common.load_taxonomy()
        for tag in ("Dolly-In", "Whip Pan", "Zoom In", "Handheld Shot", "Tracking Shot"):
            with self.subTest(tag):
                self.assertTrue(moves_camera([tag], shipped))
        for tag in ("Static Shot", "Hard Cut", "Low Angle", "Golden Hour"):
            with self.subTest(tag):
                self.assertFalse(moves_camera([tag], shipped))


class ShownSeconds(unittest.TestCase):
    def test_time_on_screen(self) -> None:
        for step, seconds in (
            (PLAYED, 0.8),
            (StudyStep("freeze", hold=1.5), 2.3),
            (StudyStep("slow", factor=0.5), 1.6),
            (StudyStep("slow", factor=0.25), 3.2),
            (StudyStep("slow", factor=0.5, hold=2.0), 3.6),
        ):
            with self.subTest(step):
                self.assertAlmostEqual(step.shown_seconds(0.8), seconds)


if __name__ == "__main__":
    unittest.main()
