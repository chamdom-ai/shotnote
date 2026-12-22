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

FPS = 30
FRAME = 1 / FPS
SOURCE_SECONDS = 10.0
FREEZE_SECONDS = 1.5
FAST_SHOTS = (3, 4, 5, 7)  # shorter than 1.2 s in the synthetic clip
RENDERERS = ("ass", "coretext", "pillow")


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


def study_time(source_seconds: float) -> float:
    """Where a moment of the source clip plays in the study-mode output: each fast shot paused before it adds a hold."""
    cuts = helpers.sample_cuts()
    holds = sum(1 for n in FAST_SHOTS if (cuts[n - 1]["start"] + cuts[n - 1]["end"]) / 2 < source_seconds)
    return source_seconds + holds * FREEZE_SECONDS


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

    def test_study_mode_holds_every_fast_cut(self) -> None:
        cuts = helpers.sample_cuts()
        for renderer in RENDERERS:
            with self.subTest(renderer=renderer):
                if not renderer_available(renderer):
                    self.skipTest(f"{renderer} renderer is not available here")
                out = self.render(renderer, "study", "ko")
                info = _common.probe_video(out)
                expected = SOURCE_SECONDS + len(FAST_SHOTS) * FREEZE_SECONDS
                self.assertAlmostEqual(info.duration, expected, delta=2 * FRAME)
                self.assertTrue(info.has_audio)
                # Shot 4 is the animated mandelbrot: it plays, freezes on its middle frame, then plays on.
                start = cuts[3]["start"]
                middle = (start + cuts[3]["end"]) / 2
                hold_begins = study_time(start) + (middle - start)
                early = gray_frame(out, hold_begins + 0.2)
                late = gray_frame(out, hold_begins + FREEZE_SECONDS - 0.2)
                self.assertLess(mean_abs_diff(early, late), 1.0, "the hold is not a still frame")
                before = gray_frame(out, study_time(start) + FRAME)
                self.assertGreater(mean_abs_diff(early, before), 1.0, "the shot does not play before its hold")
                after = gray_frame(out, hold_begins + FREEZE_SECONDS + 0.1)
                self.assertGreater(mean_abs_diff(early, after), 1.0, "the shot does not play on after its hold")
                self.assert_hud_drawn(out, hold_begins + 0.75, middle, "shot04_hold")
                for number in (1, 6, 8):
                    middle = (cuts[number - 1]["start"] + cuts[number - 1]["end"]) / 2
                    self.assert_hud_drawn(out, study_time(middle), middle, f"shot{number:02d}")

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
        helpers.run_script("render_overlay.py", self.video, annotations, "--mode", "study")
        self.assertAlmostEqual(_common.probe_video(folder / "annotated.mp4").duration, SOURCE_SECONDS, delta=2 * FRAME)
        expected = SOURCE_SECONDS + len(FAST_SHOTS) * FREEZE_SECONDS
        self.assertAlmostEqual(_common.probe_video(folder / "study.mp4").duration, expected, delta=2 * FRAME)

    def test_export_writes_a_glossary_of_used_terms_and_a_prompt_pack(self) -> None:
        out = self.work / "docs_ko"
        helpers.run_script("export_docs.py", self.annotations["ko"], "-o", out)
        glossary = (out / "glossary.md").read_text(encoding="utf-8")
        prompts = (out / "prompts.md").read_text(encoding="utf-8")
        used = {tag for entry in sample_annotations.SHOTS for tag in entry[0]}
        for tag in used:
            self.assertIn(tag, glossary)
            self.assertIn(sample_annotations.GLOSSARY_KO[tag], glossary)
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
