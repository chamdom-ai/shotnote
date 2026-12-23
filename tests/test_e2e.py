"""End-to-end: extract shots, validate annotations, render both modes with every renderer, export docs.

Runs on the synthetic clip from make_sample_video.py. Set SHOTNOTE_TEST_OUT to keep the
videos and the grabbed frames for a look.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import unittest
from pathlib import Path

import helpers
import sample_annotations

import _common
import hud

FPS = 30
FRAME = 1 / FPS
SOURCE_SECONDS = 10.0
RENDERERS = ("ass", "coretext", "pillow")

# shot -> (speed, seconds its middle frame is held). Shots not listed play as they are.
# What the automatic rule makes of the clip's four fast cuts when holds are not sized by reading time
# (--read-speed 0): shots 4 (Whip Pan) and 5 (Handheld) have a camera-movement tag, so they are slowed, at the
# fastest ladder speed that keeps them on screen 1.5 s; the other two are held for 1.5 s.
AUTO_STUDY = {3: (1, 1.5), 4: (0.25, 0), 5: (0.4, 0), 7: (1, 1.5)}
# What sample_annotations.STUDY asks for, again without reading time.
DIRECTED_STUDY = {2: (0.5, 0), 3: (1, 2.0), 4: (0.4, 0), 5: (1, 1.5), 6: (1, 1.5)}
FIXED_HOLDS = ("--read-speed", "0")
READ_SPEED = 30  # display columns a second: the default of --read-speed

TOP_LEFT = "crop=iw*0.45:ih*0.08:0:0"
TOP_RIGHT = "crop=iw*0.25:ih*0.08:iw*0.75:0"  # where the badge sits
MIDDLE = "crop=iw:ih*0.30:0:ih*0.35"  # the HUD never covers it


def renderer_available(renderer: str) -> bool:
    if renderer == "ass":
        return helpers.libass_ffmpeg() is not None
    if renderer == "coretext":
        return sys.platform == "darwin"
    return importlib.util.find_spec("PIL") is not None


def plain_ffmpeg() -> str | None:
    """An ffmpeg on PATH that was built without libass, if this machine has one."""
    found = shutil.which("ffmpeg")
    return found if found and "ass" not in _common.ffmpeg_filters(found) else None


gray_frame = helpers.gray_frame
mean_abs_diff = helpers.mean_abs_diff


class StudyClock:
    """Where the shots of the synthetic clip play in a study video, counted in whole frames."""

    def __init__(self, treatment: dict[int, tuple[float, float]]) -> None:
        self.treatment = treatment
        self.cuts = helpers.sample_cuts()
        self.starts: list[float] = []
        frames = 0
        for number, cut in enumerate(self.cuts, start=1):
            self.starts.append(frames / FPS)
            speed, hold = treatment.get(number, (1, 0))
            frames += round(round((cut["end"] - cut["start"]) * FPS) / speed) + round(hold * FPS)
        self.seconds = frames / FPS

    def start(self, number: int) -> float:
        return self.starts[number - 1]

    def at(self, number: int, offset: float) -> float:
        """When the moment `offset` seconds into shot `number` plays; `offset` is before the middle of the shot."""
        return self.start(number) + offset / self.treatment.get(number, (1, 0))[0]

    def hold_begins(self, number: int) -> float:
        cut = self.cuts[number - 1]
        return self.at(number, (cut["end"] - cut["start"]) / 2)


def read_seconds(annotations: dict) -> dict[int, float]:
    """shot -> how long its explanation and term line take to read at the default speed."""
    cards = hud.build_cards(annotations, _common.load_taxonomy())
    return {
        card.number: (
            _common.display_width(card.explanation)
            + _common.display_width(hud.TERM_SEPARATOR.join(term.text for term in card.terms))
        ) / READ_SPEED
        for card in cards
    }


class Pipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.work = helpers.session_dir() / "e2e"
        shutil.rmtree(cls.work, ignore_errors=True)
        cls.work.mkdir(parents=True)
        cls.video = helpers.sample_video()
        cls.extract = helpers.run_script("extract_shots.py", cls.video, "-o", cls.work)
        cls.shots_path = cls.work / "shots.json"
        cls.shots = json.loads(cls.shots_path.read_text(encoding="utf-8"))
        cls.annotations = {}
        for language in ("ko", "en"):
            path = cls.work / f"annotations_{language}.json"
            _common.write_json(path, sample_annotations.build(cls.shots, language))
            cls.annotations[language] = path

    def test_extract_finds_every_cut_and_writes_stills(self) -> None:
        shots = self.shots["shots"]
        expected = helpers.sample_cuts()
        self.assertEqual(len(shots), len(expected), self.extract.stdout)
        for shot, cut in zip(shots, expected):
            self.assertAlmostEqual(shot["start"], cut["start"], delta=FRAME + 1e-6)
            self.assertAlmostEqual(shot["end"], cut["end"], delta=FRAME + 1e-6)
            self.assertTrue((self.work / shot["keyframe"]).is_file(), shot["keyframe"])
            self.assertTrue((self.work / shot["strip"]).is_file(), shot["strip"])
        self.assertEqual(self.shots["source"]["mode"], "standalone")
        self.assertEqual((self.shots["video"]["width"], self.shots["video"]["height"]), (1280, 720))
        self.assertIn("shots.json", self.extract.stdout.strip().splitlines()[-1])

    def test_validator_accepts_both_languages_and_knows_every_tag(self) -> None:
        for language, path in self.annotations.items():
            with self.subTest(language=language):
                proc = helpers.run_script("validate_annotations.py", path, "--shots", self.shots_path, "--json")
                result = json.loads(proc.stdout)
                self.assertTrue(result["valid"], result)
                self.assertEqual([w for w in result["warnings"] if "not in the taxonomy" in w], [])

    def test_validator_rejects_a_broken_file(self) -> None:
        doc = sample_annotations.build(self.shots, "ko")
        doc["shots"][1]["tags"] = ["로우 앵글"]
        doc["shots"][2]["prompt_keywords"] = "클로즈업"
        del doc["shots"][7]
        path = self.work / "annotations_broken.json"
        _common.write_json(path, doc)
        proc = helpers.run_script("validate_annotations.py", path, "--shots", self.shots_path, check=False)
        self.assertEqual(proc.returncode, 1, proc.stdout)
        for needle in ("shots[1].tags", "shots[2].prompt_keywords", "no annotation for shot(s) 8"):
            self.assertIn(needle, proc.stdout)

    def render(self, renderer: str, mode: str, language: str, *extra: object, env: dict[str, str] | None = None) -> Path:
        out = self.work / f"annotated_{renderer}_{mode}_{language}.mp4"
        helpers.run_script(
            "render_overlay.py", self.video, self.annotations[language], "-o", out,
            "--mode", mode, "--renderer", renderer, *extra, env=env,
        )
        return out

    def assert_hud_drawn(self, out: Path, seconds: float, source_seconds: float, label: str) -> None:
        """Both bars darken and letter the picture; the middle of the frame is left alone."""
        frame = helpers.grab_frame(out, seconds, self.work / "frames" / f"{out.stem}_{label}.jpg")
        self.assertGreater(frame.stat().st_size, 5000)
        for band, crop in (("top", "crop=iw:ih*0.08:0:0"), ("bottom", "crop=iw:ih*0.10:0:ih*0.90")):
            diff = mean_abs_diff(gray_frame(out, seconds, crop), gray_frame(self.video, source_seconds, crop))
            self.assertGreater(diff, 4, f"{out.name}: no {band} bar at {seconds}s")
        middle = "crop=iw:ih*0.30:0:ih*0.35"
        diff = mean_abs_diff(gray_frame(out, seconds, middle), gray_frame(self.video, source_seconds, middle))
        self.assertLess(diff, 6, f"{out.name}: the HUD covers the middle of the frame at {seconds}s")

    def test_overlay_mode_keeps_the_source_timing(self) -> None:
        for renderer in RENDERERS:
            for language in ("ko", "en"):
                with self.subTest(renderer=renderer, language=language):
                    if not renderer_available(renderer):
                        self.skipTest(f"{renderer} renderer is not available here")
                    out = self.render(renderer, "overlay", language)
                    info = _common.probe_video(out)
                    self.assertAlmostEqual(info.duration, SOURCE_SECONDS, delta=2 * FRAME)
                    self.assertEqual((info.width, info.height, info.fps), (1280, 720, FPS))
                    self.assertTrue(info.has_audio)
                    for number, cut in enumerate(helpers.sample_cuts(), start=1):
                        middle = (cut["start"] + cut["end"]) / 2
                        self.assert_hud_drawn(out, middle, middle, f"shot{number:02d}")

    def assert_badge(self, study: Path, seconds: float, overlay: Path, source_seconds: float, shown: bool) -> None:
        """The study frame differs from the same moment of the overlay video only by its badge, top right."""
        left = mean_abs_diff(gray_frame(study, seconds, TOP_LEFT), gray_frame(overlay, source_seconds, TOP_LEFT))
        right = mean_abs_diff(gray_frame(study, seconds, TOP_RIGHT), gray_frame(overlay, source_seconds, TOP_RIGHT))
        self.assertLess(left, 2, f"{study.name}: the shot label differs at {seconds}s")
        if shown:
            self.assertGreater(right, 4, f"{study.name}: no badge at {seconds}s")
        else:
            self.assertLess(right, 2, f"{study.name}: a badge at {seconds}s, where the shot plays as it is")

    def test_study_mode_holds_and_slows_the_fast_cuts_by_itself(self) -> None:
        clock = StudyClock(AUTO_STUDY)
        cuts = clock.cuts
        for renderer in RENDERERS:
            with self.subTest(renderer=renderer):
                if not renderer_available(renderer):
                    self.skipTest(f"{renderer} renderer is not available here")
                out = self.render(renderer, "study", "ko", *FIXED_HOLDS)
                overlay = self.render(renderer, "overlay", "ko")
                info = _common.probe_video(out)
                self.assertAlmostEqual(info.duration, clock.seconds, delta=2 * FRAME)
                self.assertEqual((info.width, info.height, info.fps), (1280, 720, FPS))
                self.assertTrue(info.has_audio)

                # Shot 3 is held on its middle frame for 1.5 s, under a FREEZE badge.
                middle = (cuts[2]["start"] + cuts[2]["end"]) / 2
                held = clock.hold_begins(3) + 0.75
                self.assert_hud_drawn(out, held, middle, "shot03_hold")
                self.assert_badge(out, held, overlay, middle, shown=True)
                self.assert_badge(out, clock.at(3, 0.1), overlay, cuts[2]["start"] + 0.1, shown=False)

                # Shot 4 is the animated mandelbrot, slowed to a quarter of its speed.
                start = cuts[3]["start"]
                slowed = gray_frame(out, clock.at(4, 0.3) + FRAME, MIDDLE)
                same_moment = mean_abs_diff(slowed, gray_frame(self.video, start + 0.3, MIDDLE))
                shot_start = mean_abs_diff(slowed, gray_frame(self.video, start, MIDDLE))
                self.assertGreater(shot_start, 1.0, "the slowed shot does not move")
                self.assertLess(same_moment, shot_start / 2, "the slowed shot is not at a quarter of its speed")
                self.assert_hud_drawn(out, clock.at(4, 0.2), start + 0.2, "shot04_slow")
                self.assert_badge(out, clock.at(4, 0.2), overlay, start + 0.2, shown=True)

                # The shots after them start where the holds and the slow motion have pushed them.
                for number in (1, 6, 8):
                    cut = cuts[number - 1]
                    offset = (cut["end"] - cut["start"]) / 2
                    self.assert_hud_drawn(out, clock.at(number, offset), cut["start"] + offset, f"shot{number:02d}")
                    self.assert_badge(out, clock.at(number, offset), overlay, cut["start"] + offset, shown=False)

    def test_study_mode_follows_the_annotations(self) -> None:
        clock = StudyClock(DIRECTED_STUDY)
        cuts = clock.cuts
        annotations = self.work / "annotations_directed.json"
        _common.write_json(annotations, sample_annotations.build(self.shots, "ko", directed=True))
        helpers.run_script("validate_annotations.py", annotations, "--shots", self.shots_path)
        for renderer in RENDERERS:
            with self.subTest(renderer=renderer):
                if not renderer_available(renderer):
                    self.skipTest(f"{renderer} renderer is not available here")
                out = self.work / f"directed_{renderer}.mp4"
                helpers.run_script(
                    "render_overlay.py", self.video, annotations, "-o", out,
                    "--mode", "study", "--renderer", renderer, *FIXED_HOLDS,
                )
                overlay = self.render(renderer, "overlay", "ko")
                info = _common.probe_video(out)
                self.assertAlmostEqual(info.duration, clock.seconds, delta=2 * FRAME)
                self.assertTrue(info.has_audio)
                # Shot 2 is long enough to read, and slowed because the annotations say so.
                self.assert_badge(out, clock.at(2, 0.75), overlay, cuts[1]["start"] + 0.75, shown=True)
                # Shot 3 is held for the 2 s it asks for: still held 1.8 s in, playing again 2.1 s in.
                middle = (cuts[2]["start"] + cuts[2]["end"]) / 2
                self.assert_badge(out, clock.hold_begins(3) + 1.8, overlay, middle, shown=True)
                self.assert_badge(out, clock.hold_begins(3) + 2.1, overlay, middle + 0.1, shown=False)
                # Shot 7 is a fast cut that asks to play as it is.
                self.assert_badge(out, clock.at(7, 0.4), overlay, cuts[6]["start"] + 0.4, shown=False)
                # Shot 8 starts where everything before it has pushed it.
                self.assert_hud_drawn(out, clock.at(8, 1.1), cuts[7]["start"] + 1.1, "shot08_directed")

    def test_a_study_video_stays_on_a_shot_until_its_text_can_be_read(self) -> None:
        doc = sample_annotations.build(self.shots, "ko")
        needed = read_seconds(doc)
        cuts = helpers.sample_cuts()
        length = {number: cut["end"] - cut["start"] for number, cut in enumerate(cuts, start=1)}
        # Held shots 3 and 7 wait until the text is read. Slowed shots 4 and 5 are also held for what is missing.
        treatment = {number: (1, max(1.5, needed[number] - length[number])) for number in (3, 7)}
        for number, speed in ((4, 0.25), (5, 0.4)):
            missing = needed[number] - length[number] / speed
            self.assertGreater(missing, 0.5, "the sample text of a slowed shot must take longer to read than the shot lasts")
            treatment[number] = (speed, missing)
        clock = StudyClock(treatment)
        self.assertGreater(clock.seconds, StudyClock(AUTO_STUDY).seconds + 4)

        out = self.work / "study_read.mp4"
        overlay = self.work / "study_read_overlay.mp4"
        helpers.run_script("render_overlay.py", self.video, self.annotations["ko"], "-o", out, "--mode", "study")
        helpers.run_script("render_overlay.py", self.video, self.annotations["ko"], "-o", overlay)
        self.assertAlmostEqual(_common.probe_video(out).duration, clock.seconds, delta=4 * FRAME)

        # Shot 4, the animated mandelbrot: slowed, then still at its middle frame under FREEZE, then slowed again.
        start, hold = cuts[3]["start"], treatment[4][1]
        held_early = gray_frame(out, clock.hold_begins(4) + 0.3, MIDDLE)
        held_late = gray_frame(out, clock.hold_begins(4) + hold - 0.3, MIDDLE)
        self.assertLess(mean_abs_diff(held_early, held_late), 1.0, "the slowed shot is not held still")
        before = gray_frame(out, clock.at(4, 0.05), MIDDLE)
        self.assertGreater(mean_abs_diff(held_early, before), 1.0, "the shot does not play before its hold")
        after = gray_frame(out, clock.hold_begins(4) + hold + 0.6, MIDDLE)
        self.assertGreater(mean_abs_diff(held_early, after), 1.0, "the shot does not play on after its hold")
        self.assert_hud_drawn(out, clock.hold_begins(4) + hold / 2, start + length[4] / 2, "shot04_slow_hold")
        # Every shot after them starts where the holds have pushed it.
        self.assert_hud_drawn(out, clock.seconds - 1.1, cuts[7]["end"] - 1.1, "shot08_read")
        self.assert_badge(out, clock.seconds - 1.1, overlay, cuts[7]["end"] - 1.1, shown=False)

    def test_a_shot_is_held_on_the_frame_it_names(self) -> None:
        cut = helpers.sample_cuts()[3]  # shot 4, the animated mandelbrot
        named = cut["start"] + 0.3
        doc = sample_annotations.build(self.shots, "ko")
        for shot in doc["shots"]:
            shot["study_mode"] = "normal"
        doc["shots"][3].update(study_mode="freeze", freeze_duration=2.0, freeze_at=named)
        annotations = self.work / "annotations_freeze_at.json"
        _common.write_json(annotations, doc)
        helpers.run_script("validate_annotations.py", annotations, "--shots", self.shots_path)
        out = self.work / "freeze_at.mp4"
        helpers.run_script("render_overlay.py", self.video, annotations, "-o", out, "--mode", "study")
        self.assertAlmostEqual(_common.probe_video(out).duration, SOURCE_SECONDS + 2.0, delta=2 * FRAME)
        # Nothing before shot 4 is held, so its named frame comes up at its own time and stays for 2 s.
        held = gray_frame(out, named + 1.0, MIDDLE)
        self.assertLess(mean_abs_diff(held, gray_frame(out, named + 1.8, MIDDLE)), 1.0, "the shot is not held still")
        wanted = mean_abs_diff(held, gray_frame(self.video, named + FRAME / 2, MIDDLE))
        middle = mean_abs_diff(held, gray_frame(self.video, (cut["start"] + cut["end"]) / 2 + FRAME / 2, MIDDLE))
        self.assertLess(wanted, middle, "the held frame is the middle one, not the one the shot names")
        self.assertLess(wanted, 2.0)

    def test_the_prompt_line_shows_only_when_asked_for(self) -> None:
        plain = self.work / "prompt_off.mp4"
        prompted = self.work / "prompt_on.mp4"
        helpers.run_script("render_overlay.py", self.video, self.annotations["en"], "-o", plain)
        helpers.run_script("render_overlay.py", self.video, self.annotations["en"], "-o", prompted, "--show-prompt")
        lower_half = "crop=iw:ih/2:0:ih/2"
        source = gray_frame(self.video, 2.75, lower_half)  # shot 2 is one flat colour

        def bar_rows(video: Path) -> int:
            """How many pixel rows of the lower half the bottom bar covers (the frame is read 320 px wide)."""
            frame = gray_frame(video, 2.75, lower_half)
            rows = range(0, len(frame), 320)
            return sum(1 for at in rows if mean_abs_diff(frame[at : at + 320], source[at : at + 320]) > 4)

        self.assertGreater(bar_rows(plain), 0)
        self.assertGreater(bar_rows(prompted), bar_rows(plain), "the prompt line does not make the bar taller")
        self.assert_hud_drawn(prompted, 2.75, 2.75, "shot02_prompt")

    def test_an_ffmpeg_without_libass_falls_back_to_drawing_the_hud(self) -> None:
        ffmpeg = plain_ffmpeg()
        if not ffmpeg:
            self.skipTest("the ffmpeg on PATH has libass; nothing to fall back from")
        if not (renderer_available("coretext") or renderer_available("pillow")):
            self.skipTest("no PNG renderer is available here")
        out = self.work / "annotated_fallback.mp4"
        proc = helpers.run_script(
            "render_overlay.py", self.video, self.annotations["ko"], "-o", out, env={"SHOTNOTE_FFMPEG": ffmpeg}
        )
        self.assertNotIn("renderer: ass", proc.stdout.lower())
        self.assertAlmostEqual(_common.probe_video(out).duration, SOURCE_SECONDS, delta=2 * FRAME)
        self.assert_hud_drawn(out, 2.75, 2.75, "shot02")

    def test_auto_redraws_as_images_when_libass_cannot_draw_an_emoji(self) -> None:
        if not (renderer_available("ass") and renderer_available("coretext")):
            self.skipTest("needs both a libass ffmpeg and the CoreText renderer")
        doc = sample_annotations.build(self.shots, "ko")
        doc["shots"][0]["explanation"] += " 🎬"
        annotations = self.work / "annotations_emoji.json"
        _common.write_json(annotations, doc)
        out = self.work / "annotated_emoji.mp4"
        env = {"SHOTNOTE_FFMPEG": helpers.libass_ffmpeg()}
        proc = helpers.run_script("render_overlay.py", self.video, annotations, "-o", out, env=env)
        self.assertIn("renderer: ass", proc.stdout)
        self.assertIn("renderer: coretext", proc.stdout)
        self.assert_hud_drawn(out, 1.0, 1.0, "shot01_emoji")
        forced = helpers.run_script(
            "render_overlay.py", self.video, annotations, "-o", out, "--renderer", "ass", env=env, check=False
        )
        self.assertEqual(forced.returncode, 1, forced.stdout + forced.stderr)
        self.assertIn("U+1F3AC", forced.stderr)

    def test_each_mode_has_its_own_default_file_name(self) -> None:
        folder = self.work / "defaults"
        folder.mkdir()
        annotations = folder / "annotations.json"
        shutil.copyfile(self.annotations["ko"], annotations)
        helpers.run_script("render_overlay.py", self.video, annotations)
        helpers.run_script("render_overlay.py", self.video, annotations, "--mode", "study", *FIXED_HOLDS)
        self.assertAlmostEqual(_common.probe_video(folder / "annotated.mp4").duration, SOURCE_SECONDS, delta=2 * FRAME)
        expected = StudyClock(AUTO_STUDY).seconds
        self.assertAlmostEqual(_common.probe_video(folder / "study.mp4").duration, expected, delta=2 * FRAME)

    def test_export_writes_a_glossary_of_used_terms_and_a_prompt_pack(self) -> None:
        out = self.work / "docs_ko"
        helpers.run_script("export_docs.py", self.annotations["ko"], "-o", out)
        glossary = (out / "glossary.md").read_text(encoding="utf-8")
        prompts = (out / "prompts.md").read_text(encoding="utf-8")
        used = {tag for entry in sample_annotations.SHOTS for tag in entry[0]}
        for tag in used:
            self.assertIn(tag, glossary)
            for text in sample_annotations.GLOSSARY_KO[tag].values():
                self.assertIn(text, glossary)
        taxonomy = _common.load_taxonomy()
        canonical = {taxonomy.lookup(tag).name for tag in used}
        unused = [t.name for t in taxonomy.terms if t.name not in canonical]
        self.assertGreater(len(unused), 50)
        headings = {line.lstrip("# ").strip() for line in glossary.splitlines() if line.startswith("#")}
        self.assertEqual(headings & set(unused), set())
        positions = [prompts.index(entry[3]) for entry in sample_annotations.SHOTS]
        self.assertEqual(positions, sorted(positions))
        self.assertIn(sample_annotations.SHOTS[5][1], prompts)


class Integration(unittest.TestCase):
    """Folders written by reav and rea-video are read instead of running scene detection."""

    FIXTURES = {"reav": "reav_sample", "rea-video": "rea_video_sample"}

    def test_imported_timecodes_become_shots_and_render(self) -> None:
        video = helpers.sample_video()
        for kind, folder in self.FIXTURES.items():
            with self.subTest(kind=kind):
                work = helpers.session_dir() / f"e2e_{kind}"
                shutil.rmtree(work, ignore_errors=True)
                helpers.run_script("extract_shots.py", helpers.FIXTURES / folder, "--video", video, "-o", work)
                shots = json.loads((work / "shots.json").read_text(encoding="utf-8"))
                self.assertEqual(shots["source"]["mode"], kind)
                self.assertEqual(len(shots["shots"]), len(helpers.sample_cuts()))
                for shot, cut in zip(shots["shots"], helpers.sample_cuts()):
                    self.assertAlmostEqual(shot["start"], cut["start"], delta=0.05)
                    self.assertAlmostEqual(shot["end"], cut["end"], delta=0.05)
                    self.assertTrue((work / shot["keyframe"]).is_file())
                annotations = work / "annotations.json"
                _common.write_json(annotations, sample_annotations.build(shots, "ko"))
                helpers.run_script("validate_annotations.py", annotations, "--shots", work / "shots.json")
                out = work / "annotated.mp4"
                helpers.run_script("render_overlay.py", video, annotations, "-o", out)
                self.assertAlmostEqual(_common.probe_video(out).duration, SOURCE_SECONDS, delta=2 * FRAME)
                helpers.run_script("export_docs.py", annotations, "-o", work)
                self.assertTrue((work / "glossary.md").is_file() and (work / "prompts.md").is_file())

    def test_an_analysis_folder_without_its_video_still_converts(self) -> None:
        for kind, folder in self.FIXTURES.items():
            with self.subTest(kind=kind):
                work = helpers.session_dir() / f"e2e_{kind}_novideo"
                shutil.rmtree(work, ignore_errors=True)
                helpers.run_script("extract_shots.py", helpers.FIXTURES / folder, "-o", work)
                shots = json.loads((work / "shots.json").read_text(encoding="utf-8"))
                self.assertEqual(shots["source"]["mode"], kind)
                self.assertEqual(len(shots["shots"]), len(helpers.sample_cuts()))
                proc = helpers.run_script(
                    "validate_annotations.py", self._annotate(work, shots), "--shots", work / "shots.json"
                )
                self.assertIn("OK", proc.stdout)

    @staticmethod
    def _annotate(work: Path, shots: dict) -> Path:
        path = work / "annotations.json"
        _common.write_json(path, sample_annotations.build(shots, "en"))
        return path


if __name__ == "__main__":
    unittest.main()
