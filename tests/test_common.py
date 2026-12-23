"""_common.py: locating and probing with ffmpeg, timecodes, text width, JSON files and the taxonomy."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest import mock

import helpers

import _common
from _common import ShotnoteError

MINI_TAXONOMY = helpers.FIXTURES / "taxonomy_mini.md"

FILTERS_WITH_ASS = """Filters:
  T.. = Timeline support
  .S. = Slice threading
  ..C = Command support
  A = Audio input/output
  | = Source or sink filter
 ... ass               V->V       Render ASS subtitles onto input video using the libass library.
 TSC overlay           VV->V      Overlay a video source on top of the input.
"""
FILTERS_WITHOUT_ASS = "Filters:\n TS overlay           VV->V      Overlay a video source on top of the input.\n"


class TempDirCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(prefix="shotnote-common-")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)

    def script(self, relative: str, body: str) -> Path:
        """An executable stand-in for ffmpeg or ffprobe. It may only use shell builtins: PATH can be empty."""
        if os.name == "nt":
            self.skipTest("the stand-ins are shell scripts")
        path = self.dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        path.chmod(0o755)
        return path

    def printing(self, relative: str, output: str) -> Path:
        return self.script(relative, f"echo '{output}'")

    def environment(self, *path_dirs: Path, keg_only: tuple[Path, ...] = (), **variables: object) -> None:
        """Only these folders on PATH, only these keg-only builds, and no SHOTNOTE_* setting but `variables`."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("SHOTNOTE_")}
        env.update({k: str(v) for k, v in variables.items()}, PATH=os.pathsep.join(map(str, path_dirs)))
        for patch in (
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.object(_common, "_KEG_ONLY_FFMPEG", tuple(map(str, keg_only))),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def assert_problem(self, *needles: str):
        pattern = "(?s)" + "".join(f"(?=.*{re.escape(n)})" for n in needles)
        return self.assertRaisesRegex(ShotnoteError, pattern)


class Timecode(unittest.TestCase):
    def test_rounds_to_hundredths_and_carries(self) -> None:
        for seconds, expected in (
            (0, "00:00.00"),
            (12.34, "00:12.34"),
            (0.417, "00:00.42"),
            (0.994, "00:00.99"),
            (0.996, "00:01.00"),
            (59.994, "00:59.99"),
            (59.996, "01:00.00"),
            (60, "01:00.00"),
            (125.0, "02:05.00"),
            (3599.994, "59:59.99"),
            (3599.996, "1:00:00.00"),
            (3600, "1:00:00.00"),
            (3723.4, "1:02:03.40"),
            (36000, "10:00:00.00"),
            (-0.2, "00:00.00"),
        ):
            with self.subTest(seconds=seconds):
                self.assertEqual(_common.format_timecode(seconds), expected)

    def test_hours_field_on_request(self) -> None:
        self.assertEqual(_common.format_timecode(12.34, hours=True), "0:00:12.34")
        self.assertEqual(_common.format_timecode(59.996, hours=True), "0:01:00.00")


class DisplayWidth(unittest.TestCase):
    def test_columns(self) -> None:
        for label, text, columns in (
            ("empty", "", 0),
            ("latin", "Low Angle", 9),
            ("hangul", "로우 앵글", 9),
            ("kana and kanji", "ローアングル撮影", 16),
            ("fullwidth punctuation", "，。", 4),
            ("combining accent", "e\u0301", 1),
            ("decomposed hangul", "\u1112\u1161\u11ab\u1100\u1173\u11af", 4),
            ("thai vowel and tone marks", "\u0e17\u0e35\u0e48", 1),
            ("emoji", "🎬", 2),
            ("emoji with variation selector", "🎞\ufe0f", 1),
            ("zero-width joiner", "a\u200db", 2),
        ):
            with self.subTest(label):
                self.assertEqual(_common.display_width(text), columns)


class NormalizeTerm(unittest.TestCase):
    def test_case_hyphens_and_punctuation_do_not_matter(self) -> None:
        self.assertEqual({_common.normalize_term(t) for t in ("Dolly-In", "dolly in", "DOLLY  IN", "Dollyin")}, {"dollyin"})
        self.assertEqual(_common.normalize_term("Worm's-Eye View"), "wormseyeview")

    def test_different_terms_stay_apart(self) -> None:
        self.assertNotEqual(_common.normalize_term("Dolly-In"), _common.normalize_term("Dolly-Out"))
        self.assertNotEqual(_common.normalize_term("35mm Lens"), _common.normalize_term("85mm Lens"))


class LoadTaxonomy(TempDirCase):
    HEADER = "| Term | Also called | Plain explanation | Prompt keywords |\n| --- | --- | --- | --- |\n"

    def load(self, text: str) -> _common.Taxonomy:
        path = self.dir / "taxonomy.md"
        path.write_text(text, encoding="utf-8")
        return _common.load_taxonomy(path)

    def test_reads_every_section_in_order(self) -> None:
        taxonomy = _common.load_taxonomy(MINI_TAXONOMY)
        self.assertEqual(
            [(t.name, t.category) for t in taxonomy.terms],
            [
                ("Wide Shot", "Shot Size"),
                ("Close-Up", "Shot Size"),
                ("Low Angle", "Composition"),
                ("Dolly-In", "Camera Movement"),
                ("Static Shot", "Camera Movement"),
                ("Hard Cut", "Editing"),
            ],
        )
        self.assertEqual(len(taxonomy), 6)
        wide = taxonomy.terms[0]
        self.assertEqual(wide.aliases, ("WS", "Long Shot"))
        self.assertTrue(wide.explanation.startswith("Shows the whole subject"))
        self.assertEqual(wide.prompt, "wide shot, full body, environment visible")
        self.assertEqual(wide.short, "whole subject and the place around it")
        self.assertEqual(taxonomy.lookup("Hard Cut").short, "")  # its table has no such column

    def test_columns_are_found_by_their_header(self) -> None:
        cells = {
            "Also called": "Push-In", "In short": "camera rolls closer", "Plain explanation": "Moves in.",
            "Prompt keywords": "`dolly in`", "Notes": "ignored",
        }
        for order in (
            ("Also called", "In short", "Plain explanation", "Prompt keywords"),
            ("Prompt keywords", "Plain explanation", "Also called", "In short"),
            ("In short", "Notes", "Prompt keywords", "Also called", "Plain explanation"),
            ("also called", "IN SHORT", "plain explanation", "prompt keywords"),
        ):
            with self.subTest(order=order):
                values = {key.casefold(): value for key, value in cells.items()}
                row = " | ".join(values[column.casefold()] for column in order)
                (term,) = self.load(
                    f"## A\n| Term | {' | '.join(order)} |\n|{' --- |' * (len(order) + 1)}\n| Dolly-In | {row} |\n"
                ).terms
                self.assertEqual(
                    term, _common.Term("Dolly-In", "A", ("Push-In",), "Moves in.", "dolly in", "camera rolls closer")
                )

    def test_a_table_without_a_required_column_is_skipped(self) -> None:
        full = "## Good\n" + self.HEADER + "| Pan | | Text. | `pan` |\n"
        for missing in ("Also called", "Plain explanation", "Prompt keywords"):
            with self.subTest(missing):
                kept = [c for c in ("Also called", "In short", "Plain explanation", "Prompt keywords") if c != missing]
                partial = f"## Bad\n| Term | {' | '.join(kept)} |\n| --- | --- | --- | --- |\n| Tilt | a | b | c |\n"
                self.assertEqual([t.name for t in self.load(partial + full).terms], ["Pan"])

    def test_a_row_may_leave_the_short_text_empty(self) -> None:
        taxonomy = self.load(
            "## A\n| Term | Also called | Plain explanation | Prompt keywords | In short |\n| --- | --- | --- | --- | --- |\n"
            "| Pan | | Text. | `pan` | |\n| Tilt | | Text. | `tilt` |\n| Cut | | Text. |\n| Truck | | Text. | `truck` | slides aside |\n"
        )
        self.assertEqual([(t.name, t.short) for t in taxonomy.terms], [("Pan", ""), ("Tilt", ""), ("Truck", "slides aside")])

    def test_every_shipped_term_has_a_short_text_that_fits_the_hud(self) -> None:
        terms = _common.load_taxonomy().terms
        self.assertEqual([t.name for t in terms if not t.short], [])
        self.assertEqual([(t.name, len(t.short)) for t in terms if len(t.short) > 40], [])

    def test_lookup_by_spelling_variant_and_alias(self) -> None:
        taxonomy = _common.load_taxonomy(MINI_TAXONOMY)
        for tag, name in (
            ("Dolly-In", "Dolly-In"),
            ("dolly in", "Dolly-In"),
            ("Push In", "Dolly-In"),
            ("closeup", "Close-Up"),
            ("CU", "Close-Up"),
            ("Worm's Eye View", "Low Angle"),
            ("cut", "Hard Cut"),
        ):
            with self.subTest(tag):
                term = taxonomy.lookup(tag)
                self.assertIsNotNone(term)
                self.assertEqual(term.name, name)
        for tag in ("Crane Shot", "Dolly", "", "로우 앵글"):
            with self.subTest(tag):
                self.assertIsNone(taxonomy.lookup(tag))

    def test_a_term_name_wins_over_another_terms_later_alias(self) -> None:
        taxonomy = self.load("## A\n" + self.HEADER + "| Pan | | First. | `pan` |\n| Tilt | Pan | Second. | `tilt` |\n")
        self.assertEqual(taxonomy.lookup("pan").name, "Pan")

    def test_escaped_pipes_and_empty_cells(self) -> None:
        taxonomy = self.load(
            "## Editing\n" + self.HEADER
            + "| Split \\| Screen | A \\| B | Two \\| pictures. | `split screen` |\n"
            + "| Ends In Pipe | — | Text. | either \\| or \\||\n"
            + "| No Prompt || Text. ||\n"
        )
        split, ends, empty = taxonomy.terms
        self.assertEqual((split.name, split.aliases, split.explanation), ("Split | Screen", ("A | B",), "Two | pictures."))
        self.assertEqual(ends.prompt, "either | or |")
        self.assertEqual((empty.name, empty.aliases, empty.prompt), ("No Prompt", (), ""))

    def test_dash_placeholders_are_not_aliases(self) -> None:
        taxonomy = self.load(
            "## A\n" + self.HEADER + "".join(f"| Term {n} | {dash} | Text. | `p` |\n" for n, dash in enumerate("-–—"))
        )
        self.assertEqual([t.aliases for t in taxonomy.terms], [(), (), ()])

    def test_names_without_ascii_letters_never_match_each_other(self) -> None:
        taxonomy = self.load("## A\n" + self.HEADER + "| Low Angle | 로우 앵글 | Text. | `low angle` |\n")
        self.assertIsNone(taxonomy.lookup("하이 앵글"))
        self.assertIsNone(taxonomy.lookup("–"))

    def test_other_tables_are_ignored(self) -> None:
        taxonomy = self.load(
            "## Notes\n| Model | Reads | a | b |\n| --- | --- | --- | --- |\n| X | y | z | w |\n\n"
            "## A\n" + self.HEADER + "| Pan | | Text. | `pan` |\n"
        )
        self.assertEqual([t.name for t in taxonomy.terms], ["Pan"])

    def test_unusable_files(self) -> None:
        with self.assert_problem("no terms found", "taxonomy.md"):
            self.load("# Title\n\nNo tables here.\n")
        with self.assert_problem("cannot read taxonomy", "absent.md"):
            _common.load_taxonomy(self.dir / "absent.md")
        binary = self.dir / "clip.mp4"
        binary.write_bytes(b"\x00\x00\x00\x18ftyp\xff\xfe\x80")
        with self.assertRaises(ShotnoteError) as caught:
            _common.load_taxonomy(binary)
        self.assertEqual(str(caught.exception), f"{binary} is not a UTF-8 text file")


class GlossaryFields(unittest.TestCase):
    def test_every_form_of_an_entry(self) -> None:
        for value, name, meaning, definition in (
            (" 낮은 구도. ", "", "", "낮은 구도."),
            ({"name": " 로우 앵글 ", "meaning": "올려다보기", "definition": "낮은 구도."}, "로우 앵글", "올려다보기", "낮은 구도."),
            ({"meaning": "올려다보기"}, "", "올려다보기", ""),
            ({"name": None, "meaning": 5, "definition": ["x"], "extra": "x"}, "", "", ""),
            ({}, "", "", ""),
            (None, "", "", ""),
            (["x"], "", "", ""),
        ):
            with self.subTest(value=value):
                self.assertEqual(
                    _common.glossary_fields(value), {"name": name, "meaning": meaning, "definition": definition}
                )


class Run(TempDirCase):
    def test_failure_names_the_command_and_keeps_the_end_of_stderr(self) -> None:
        code = "import sys; print('\\n'.join(f'line {n}' for n in range(40)), file=sys.stderr); sys.exit(3)"
        with self.assertRaises(ShotnoteError) as caught:
            _common.run([sys.executable, "-c", code])
        lines = str(caught.exception).splitlines()
        self.assertEqual(lines[0], f"{Path(sys.executable).name} failed (exit 3):")
        self.assertEqual(lines[1:], [f"line {n}" for n in range(25, 40)])

    def test_silent_failure(self) -> None:
        with self.assertRaises(ShotnoteError) as caught:
            _common.run([sys.executable, "-c", "raise SystemExit(4)"])
        self.assertEqual(str(caught.exception), f"{Path(sys.executable).name} failed (exit 4)")

    def test_unchecked_failure_returns_the_process(self) -> None:
        proc = _common.run([sys.executable, "-c", "print('out'); raise SystemExit(5)"], check=False)
        self.assertEqual((proc.returncode, proc.stdout), (5, "out\n"))

    def test_command_that_cannot_start(self) -> None:
        with self.assert_problem("could not run", "no-such-tool"):
            _common.run([str(self.dir / "no-such-tool")])

    def test_undecodable_output_is_replaced(self) -> None:
        proc = _common.run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'a\\xffb')"])
        self.assertEqual(proc.stdout, "a\ufffdb")

    def test_children_do_not_consume_the_callers_stdin(self) -> None:
        code = (
            "import sys, _common\n"
            "child = _common.run([sys.executable, '-c', 'import sys; print(repr(sys.stdin.read()))'])\n"
            "print(child.stdout.strip(), repr(sys.stdin.read()))\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code], input="for the caller", capture_output=True, text=True, cwd=helpers.SCRIPTS
        )
        self.assertEqual(proc.stdout.strip(), "'' 'for the caller'", proc.stderr)


class FindFfmpeg(TempDirCase):
    def test_nothing_installed(self) -> None:
        self.environment(self.dir)
        with self.assert_problem("ffmpeg was not found", "--ffmpeg", "SHOTNOTE_FFMPEG"):
            _common.find_ffmpeg()

    def test_explicit_path_must_exist_and_be_executable(self) -> None:
        good = self.printing("bin/ffmpeg", FILTERS_WITH_ASS)
        self.environment(good.parent, SHOTNOTE_FFMPEG=good)
        plain = self.dir / "plain"
        plain.write_text("not a program", encoding="utf-8")
        for bad in (self.dir / "absent", plain, self.dir):
            with self.subTest(bad.name), self.assert_problem("--ffmpeg", str(bad), "not an executable"):
                _common.find_ffmpeg(str(bad))

    def test_order_is_explicit_then_environment_then_path(self) -> None:
        explicit, pinned, on_path = (self.printing(f"{d}/ffmpeg", FILTERS_WITH_ASS) for d in ("a", "b", "c"))
        self.environment(on_path.parent, SHOTNOTE_FFMPEG=pinned)
        self.assertEqual(_common.find_ffmpeg(str(explicit)), str(explicit))
        self.assertEqual(_common.find_ffmpeg(), str(pinned))
        del os.environ["SHOTNOTE_FFMPEG"]
        self.assertEqual(_common.find_ffmpeg(), str(on_path))

    def test_broken_environment_setting_is_reported_not_skipped(self) -> None:
        on_path = self.printing("bin/ffmpeg", FILTERS_WITH_ASS)
        self.environment(on_path.parent, SHOTNOTE_FFMPEG=self.dir / "absent")
        with self.assert_problem("SHOTNOTE_FFMPEG", "absent"):
            _common.find_ffmpeg()

    def test_pinned_binary_is_never_replaced(self) -> None:
        capable = self.printing("full/ffmpeg", FILTERS_WITH_ASS)
        limited = self.printing("basic/ffmpeg", FILTERS_WITHOUT_ASS)
        self.environment(capable.parent, keg_only=(capable,), SHOTNOTE_FFMPEG=limited)
        for explicit in (None, str(limited)):
            with self.subTest(explicit=explicit), self.assert_problem(str(limited), "lacks the filter(s): ass"):
                _common.find_ffmpeg(explicit, require_filters=("ass",))
        self.assertEqual(_common.find_ffmpeg(require_filters=("overlay",)), str(limited))

    def test_missing_libass_message_says_what_to_install(self) -> None:
        limited = self.printing("bin/ffmpeg", FILTERS_WITHOUT_ASS)
        self.environment(limited.parent)
        with self.assert_problem("libass", "brew install ffmpeg-full", "apt install ffmpeg", "winget", "--ffmpeg PATH"):
            _common.find_ffmpeg(require_filters=("ass",))
        with self.assert_problem("lacks the filter(s): zscale", "'zscale' is required"):
            _common.find_ffmpeg(require_filters=("overlay", "zscale"))

    def test_keg_only_build_is_used_when_path_lacks_the_filter(self) -> None:
        limited = self.printing("bin/ffmpeg", FILTERS_WITHOUT_ASS)
        full = self.printing("opt/ffmpeg-full/bin/ffmpeg", FILTERS_WITH_ASS)
        self.environment(limited.parent, keg_only=(self.dir / "absent", full))
        self.assertEqual(_common.find_ffmpeg(require_filters=("ass",)), str(full))
        self.assertEqual(_common.find_ffmpeg(), str(limited))

    def test_message_pairs_each_binary_with_its_own_missing_filters(self) -> None:
        limited = self.printing("bin/ffmpeg", FILTERS_WITHOUT_ASS)
        other = self.printing("keg/ffmpeg", "Filters:\n ... ass  V->V  Render ASS.\n")
        self.environment(limited.parent, keg_only=(other,))
        with self.assertRaises(ShotnoteError) as caught:
            _common.find_ffmpeg(require_filters=("ass", "overlay"))
        self.assertIn(f"{limited} lacks the filter(s): ass.", str(caught.exception))

    def test_binary_that_does_not_run_is_not_blamed_on_libass(self) -> None:
        broken = self.script("bin/ffmpeg", "echo 'Library not loaded: libx265.dylib' >&2; exit 134")
        self.environment(broken.parent)
        with self.assertRaises(ShotnoteError) as caught:
            _common.find_ffmpeg(require_filters=("ass",))
        self.assertIn("Library not loaded", str(caught.exception))
        self.assertNotIn("libass", str(caught.exception))

        working = self.printing("keg/ffmpeg", FILTERS_WITH_ASS)
        with mock.patch.object(_common, "_KEG_ONLY_FFMPEG", (str(working),)):
            self.assertEqual(_common.find_ffmpeg(require_filters=("ass",)), str(working))


class Listings(TempDirCase):
    def test_agrees_with_what_each_installed_ffmpeg_says_about_a_filter(self) -> None:
        for ffmpeg in sorted({_common.find_ffmpeg(), shutil.which("ffmpeg") or _common.find_ffmpeg()}):
            filters, encoders = _common.ffmpeg_filters(ffmpeg), _common.ffmpeg_encoders(ffmpeg)
            for name in ("ass", "overlay", "concat", "color", "no_such_filter"):
                with self.subTest(ffmpeg=ffmpeg, filter=name):
                    answer = _common.run([ffmpeg, "-hide_banner", "-h", f"filter={name}"], check=False)
                    known = "Unknown filter" not in answer.stdout + answer.stderr
                    self.assertEqual(name in filters, known)
            self.assertLessEqual({"aac", "png"}, encoders)
            for legend in ("=", "Filters:", "Encoders:", "Timeline", "Video"):
                self.assertNotIn(legend, filters | encoders)

    def test_two_flag_columns(self) -> None:
        fake = self.printing("ffmpeg", FILTERS_WITHOUT_ASS)
        self.assertEqual(_common.ffmpeg_filters(str(fake)), {"overlay"})

    def test_three_flag_columns(self) -> None:
        fake = self.printing("ffmpeg", FILTERS_WITH_ASS)
        self.assertEqual(_common.ffmpeg_filters(str(fake)), {"ass", "overlay"})

    def test_encoder_rows(self) -> None:
        fake = self.printing(
            "ffmpeg",
            "Encoders:\n V..... = Video\n .....D = Supports direct rendering method 1\n ------\n"
            " V....D libx264              libx264 H.264 (codec h264)\n A..X.D opus   Opus\n",
        )
        self.assertEqual(_common.ffmpeg_encoders(str(fake)), {"libx264", "opus"})


class FindFfprobe(TempDirCase):
    def test_order_is_environment_then_sibling_then_path(self) -> None:
        pinned, sibling, on_path = (self.script(f"{d}/ffprobe", "exit 0") for d in ("a", "b", "c"))
        beside = self.script("b/ffmpeg", "exit 0")
        alone = self.script("d/ffmpeg", "exit 0")
        self.environment(on_path.parent, SHOTNOTE_FFPROBE=pinned)
        self.assertEqual(_common.find_ffprobe(str(beside)), str(pinned))
        del os.environ["SHOTNOTE_FFPROBE"]
        self.assertEqual(_common.find_ffprobe(str(beside)), str(sibling))
        self.assertEqual(_common.find_ffprobe(str(alone)), str(on_path))
        self.assertEqual(_common.find_ffprobe(), str(on_path))

    def test_sibling_of_the_environment_ffmpeg(self) -> None:
        sibling = self.script("static/ffprobe", "exit 0")
        ffmpeg = self.script("static/ffmpeg", "exit 0")
        self.environment(self.dir, SHOTNOTE_FFMPEG=ffmpeg)
        self.assertEqual(_common.find_ffprobe(), str(sibling))

    def test_missing(self) -> None:
        self.environment(self.dir)
        with self.assert_problem("ffprobe was not found", "SHOTNOTE_FFPROBE"):
            _common.find_ffprobe()
        os.environ["SHOTNOTE_FFPROBE"] = str(self.dir / "absent")
        with self.assert_problem("SHOTNOTE_FFPROBE", "absent"):
            _common.find_ffprobe()


class ProbeVideo(TempDirCase):
    def test_landscape_with_audio(self) -> None:
        info = _common.probe_video(helpers.sample_video())
        self.assertAlmostEqual(info.duration, 10.0, delta=0.05)
        self.assertEqual((info.width, info.height, info.fps), (1280, 720, Fraction(30)))
        self.assertEqual((info.has_audio, info.rotation), (True, 0))

    def test_portrait(self) -> None:
        info = _common.probe_video(helpers.sample_video("720x1280"))
        self.assertEqual((info.width, info.height, info.rotation), (720, 1280, 0))

    def test_silent(self) -> None:
        self.assertFalse(_common.probe_video(helpers.sample_video(audio=False)).has_audio)

    def rotated(self, video: Path, flag: str) -> Path:
        out = self.dir / f"{video.stem}_rotated{flag}.mp4"
        proc = _common.run(
            [_common.find_ffmpeg(), "-v", "error", "-y", "-display_rotation", flag, "-i", str(video), "-c", "copy", str(out)],
            check=False,
        )
        if "display_rotation" in proc.stderr:
            self.skipTest("this ffmpeg has no -display_rotation option")
        return out

    def with_pixel_shape(self, shape: str) -> Path:
        out = self.dir / f"sar_{shape.replace('/', '_')}.mp4"
        _common.run([_common.find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=s=720x576:r=25:d=0.2",
                     "-vf", f"setsar={shape}", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)])
        return out

    def test_rotated_recording_reports_the_displayed_size(self) -> None:
        for flag, clockwise in (("-90", 90), ("90", 270), ("180", 180)):
            with self.subTest(clockwise=clockwise):
                info = _common.probe_video(self.rotated(helpers.sample_video(), flag))
                size = (1280, 720) if clockwise == 180 else (720, 1280)
                self.assertEqual((info.width, info.height, info.rotation), (*size, clockwise))

    def test_non_square_pixels_report_the_displayed_size(self) -> None:
        for shape, size in (("4/3", (960, 576)), ("8/9", (640, 576)), ("1/1", (720, 576))):
            with self.subTest(shape):
                info = _common.probe_video(self.with_pixel_shape(shape))
                self.assertEqual((info.width, info.height), size)

    def test_pixel_shape_applies_before_rotation(self) -> None:
        info = _common.probe_video(self.rotated(self.with_pixel_shape("4/3"), "-90"))
        self.assertEqual((info.width, info.height, info.rotation), (576, 960, 90))

    def test_unknown_pixel_shape_means_square(self) -> None:
        for shape in ("0:1", "N/A", "1:0", "0:0"):
            with self.subTest(shape):
                self.assertEqual(self.probe_reporting({"sample_aspect_ratio": shape}).width, 640)

    def live_recording(self, name: str, *options: str) -> Path:
        """A file whose writer could not go back to fill in the length, like a browser recording."""
        out = self.dir / name
        with open(out, "wb") as handle:
            subprocess.run(
                [_common.find_ffmpeg(), "-v", "error", "-i", str(helpers.sample_video()), "-c", "copy", *options,
                 "-f", "matroska", "pipe:1"],
                stdin=subprocess.DEVNULL, stdout=handle, check=True,
            )
        stated = _common.run([_common.find_ffprobe(), "-v", "error", "-show_entries", "format=duration:stream=duration",
                              "-of", "csv=p=0", str(out)]).stdout
        self.assertEqual(set(stated.split()), {"N/A"}, "the clip must not state a duration")
        return out

    def test_duration_is_measured_when_the_file_states_none(self) -> None:
        for name, options in (("live.mkv", ()), ("silent.mkv", ("-an",)), ("late.mkv", ("-output_ts_offset", "5"))):
            with self.subTest(name):
                info = _common.probe_video(self.live_recording(name, *options))
                self.assertAlmostEqual(info.duration, 10.0, delta=0.03)
                self.assertEqual((info.width, info.height, info.fps), (1280, 720, 30))

    def test_measured_duration_when_the_last_packet_has_no_length(self) -> None:
        stream = {"index": 0, "codec_type": "video", "width": 640, "height": 360, "avg_frame_rate": "25/1"}
        answer = json.dumps({"streams": [stream], "format": {}})
        fake = self.script(
            "ffprobe",
            f"case \"$*\" in *packet=*) printf '0.0,0.04\\n1.96,N/A\\n1.0,0.04\\nN/A,0.04\\n';; *) echo '{answer}';; esac",
        )
        clip = self.dir / "clip.webm"
        clip.touch()
        self.assertAlmostEqual(_common.probe_video(clip, str(fake)).duration, 2.0)

    def test_input_options_limit_what_may_be_opened(self) -> None:
        allowed = ("-format_whitelist", "mov,matroska")
        self.assertEqual(_common.probe_video(helpers.sample_video(), input_options=allowed).width, 1280)
        playlist = self.dir / "x.mp4"
        playlist.write_text(f"ffconcat version 1.0\nfile '{helpers.sample_video().as_posix()}'\n", encoding="utf-8")
        with self.assert_problem("ffprobe failed", "x.mp4"):
            _common.probe_video(playlist, input_options=allowed)

    def test_input_options_precede_the_file_in_every_ffprobe_command(self) -> None:
        stream = {"index": 0, "codec_type": "video", "width": 640, "height": 360, "avg_frame_rate": "25/1"}
        answer = json.dumps({"streams": [stream], "format": {}})
        log = self.dir / "commands.txt"
        fake = self.script(
            "ffprobe",
            f"echo \"$*\" >> '{log}'\ncase \"$*\" in *packet=*) echo '1.96,0.04';; *) echo '{answer}';; esac",
        )
        clip = self.dir / "clip.webm"
        clip.touch()
        _common.probe_video(clip, str(fake), input_options=("-format_whitelist", "matroska"))
        commands = log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(commands), 2)
        for command in commands:
            self.assertTrue(command.endswith(f" -format_whitelist matroska {clip}"), command)

    def test_file_names_that_look_like_options_or_protocols(self) -> None:
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.dir)
        for name in ("-intro.mp4", "ep1:intro.mp4", "100% 샷 'a' \"b\".mp4"):
            with self.subTest(name):
                shutil.copy(helpers.sample_video(), self.dir / name)
                self.assertEqual(_common.probe_video(name).width, 1280)

    def test_unusable_files(self) -> None:
        with self.assert_problem("video not found", "absent.mp4"):
            _common.probe_video(self.dir / "absent.mp4")
        with self.assert_problem("video not found"):
            _common.probe_video(self.dir)
        text = self.dir / "notes.mp4"
        text.write_text("this is not a video\n", encoding="utf-8")
        with self.assert_problem("ffprobe failed", "notes.mp4", "Invalid data"):
            _common.probe_video(text)
        sound = self.dir / "sound.m4a"
        _common.run([_common.find_ffmpeg(), "-v", "error", "-i", str(helpers.sample_video()), "-vn", "-c", "copy", str(sound)])
        with self.assert_problem("no video stream", "sound.m4a"):
            _common.probe_video(sound)

    def probe_reporting(self, video: dict, *, duration: object = "4.0", extra: tuple[dict, ...] = ()) -> _common.VideoInfo:
        """probe_video() against an ffprobe that answers with these streams."""
        stream = {"index": 0, "codec_type": "video", "width": 640, "height": 360, "avg_frame_rate": "25/1", **video}
        answer = json.dumps({"streams": [*extra, stream], "format": {"duration": duration}})
        clip = self.dir / "clip.mp4"
        clip.touch()
        return _common.probe_video(clip, str(self.printing("ffprobe", answer)))

    def test_cover_art_is_not_the_video(self) -> None:
        cover = {"codec_type": "video", "width": 500, "height": 500, "disposition": {"attached_pic": 1}}
        self.assertEqual(self.probe_reporting({}, extra=(cover,)).width, 640)

    def test_frame_rate_fallback(self) -> None:
        info = self.probe_reporting({"avg_frame_rate": "0/0", "r_frame_rate": "30000/1001"})
        self.assertEqual(info.fps, Fraction(30000, 1001))
        with self.assert_problem("could not read a frame rate"):
            self.probe_reporting({"avg_frame_rate": "0/0", "r_frame_rate": "0/0"})

    def test_duration_fallback(self) -> None:
        self.assertEqual(self.probe_reporting({"duration": "3.5"}, duration="N/A").duration, 3.5)
        with self.assert_problem("could not read a duration"):
            self.probe_reporting({}, duration="N/A")

    def test_unknown_frame_size(self) -> None:
        with self.assert_problem("could not read a frame size"):
            self.probe_reporting({"width": 0, "height": 0})


class JsonFiles(TempDirCase):
    def test_round_trip_keeps_korean_readable(self) -> None:
        path = self.dir / "새 폴더" / "annotations.json"
        doc = {"explanation": "로우 앵글(Low Angle)로 \"크게\" 보인다. 🎬", "start": 0.1, "end": None}
        _common.write_json(path, doc)
        self.assertEqual(_common.load_json(path), doc)
        raw = path.read_text(encoding="utf-8")
        self.assertIn("로우 앵글", raw)
        self.assertTrue(raw.endswith("}\n"))

    def test_byte_order_mark_is_accepted(self) -> None:
        path = self.dir / "bom.json"
        path.write_bytes(b"\xef\xbb\xbf" + '{"a": "한글"}'.encode())
        self.assertEqual(_common.load_json(path), {"a": "한글"})

    def test_unreadable_files(self) -> None:
        with self.assert_problem("cannot read", "absent.json", "No such file"):
            _common.load_json(self.dir / "absent.json")
        with self.assert_problem("cannot read"):
            _common.load_json(self.dir)
        for name, content, message in (
            ("trailing.json", b'{"a": 1,}', "not valid JSON"),
            ("empty.json", b"", "not valid JSON"),
            ("digits.json", b"[" + b"9" * 5000 + b"]", "not valid JSON"),
            ("nested.json", b"[" * 100_000 + b"]" * 100_000, "nested more than 100 levels deep"),
            ("nested_keys.json", b'{"a":' * 100_000 + b"1" + b"}" * 100_000, "nested more than 100 levels deep"),
        ):
            with self.subTest(name):
                path = self.dir / name
                path.write_bytes(content)
                if name == "digits.json" and not hasattr(sys, "get_int_max_str_digits"):
                    self.skipTest("this Python has no integer digit limit")
                with self.assert_problem(name, message):
                    _common.load_json(path)

    def test_nesting_limit(self) -> None:
        path = self.dir / "nested.json"
        path.write_text("[" * 100 + "1" + "]" * 100, encoding="utf-8")
        self.assertIsInstance(_common.load_json(path), list)
        path.write_text("[" * 50 + '{"a":' * 51 + "1" + "}" * 51 + "]" * 50, encoding="utf-8")
        with self.assert_problem("nested more than 100 levels deep"):
            _common.load_json(path)
        path.write_text("3", encoding="utf-8")
        self.assertEqual(_common.load_json(path), 3)

    def test_a_repeated_key_is_not_silently_dropped(self) -> None:
        path = self.dir / "annotations.json"
        for content, key in (
            ('{"glossary": {"Low Angle": "a", "Close-Up": "b", "Low Angle": "c"}}', "Low Angle"),
            ('{"shots": [{"shot_id": 1}, {"shot_id": 2, "end": 1, "end": 1}]}', "end"),
            ('{"a": 1, "b": 2, "b": 3, "a": 4}', "b"),
            ('{"샷": 1, "\\uc0f7": 2}', "샷"),
        ):
            with self.subTest(content):
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(ShotnoteError) as caught:
                    _common.load_json(path)
                self.assertEqual(
                    str(caught.exception), f"{path} is not valid JSON: the key {key!r} appears twice in one object"
                )
        path.write_text('{"a": {"a": 1}, "b": [{"a": 1}, {"a": 1}], "A": 1}', encoding="utf-8")
        self.assertEqual(_common.load_json(path), {"a": {"a": 1}, "b": [{"a": 1}, {"a": 1}], "A": 1})

    def test_binary_and_utf16_files_are_named_as_not_utf8(self) -> None:
        for name, content in (("clip.mp4", b"\x00\x00\x00\x18ftyp\xff\x80"), ("utf16.json", '{"a": 1}'.encode("utf-16"))):
            with self.subTest(name):
                path = self.dir / name
                path.write_bytes(content)
                with self.assertRaises(ShotnoteError) as caught:
                    _common.load_json(path)
                self.assertEqual(str(caught.exception), f"{path} is not a UTF-8 text file")

    def test_unwritable_target(self) -> None:
        blocker = self.dir / "file"
        blocker.touch()
        with self.assert_problem("cannot write", "out.json"):
            _common.write_json(blocker / "out.json", {})
        with self.assert_problem("cannot write"):
            _common.write_json(self.dir, {})
        self.assertEqual([p.name for p in self.dir.iterdir()], ["file"])

    def test_text_that_is_not_unicode_leaves_the_old_file_alone(self) -> None:
        path = self.dir / "shots.json"
        _common.write_json(path, {"old": "샷"})
        before = path.read_bytes()
        # What Python makes of a Latin-1 file name on Linux.
        with self.assertRaises(ShotnoteError) as caught:
            _common.write_json(path, {"title": "샷", "source": {"video": "caf\udce9.mp4", "url": None}})
        self.assertEqual(
            str(caught.exception),
            f'cannot write {path}: "video": "caf\\udce9.mp4" is not valid Unicode text; '
            "rename the file or correct the value",
        )
        with self.assert_problem('"half \\ud83d"'):
            _common.write_json(path, ["half \ud83d"])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["shots.json"])

    @unittest.skipIf(os.name == "nt", "Windows accepts any UTF-16 path")
    def test_path_that_is_not_unicode(self) -> None:
        with self.assert_problem("cannot write", "out"):
            _common.write_json(self.dir / "out\ud83d" / "shots.json", {})

    def test_failed_write_leaves_the_old_file_and_no_leftovers(self) -> None:
        path = self.dir / "shots.json"
        _common.write_json(path, {"old": 1})
        with mock.patch.object(Path, "write_bytes", side_effect=OSError(28, "No space left on device")):
            with self.assert_problem("cannot write", "No space left on device"):
                _common.write_json(path, {"new": 1})
        with mock.patch("os.replace", side_effect=PermissionError(13, "Permission denied")):
            with self.assert_problem("cannot write", "Permission denied"):
                _common.write_json(path, {"new": 1})
        self.assertEqual(_common.load_json(path), {"old": 1})
        self.assertEqual([p.name for p in self.dir.iterdir()], ["shots.json"])

    @unittest.skipIf(os.name == "nt", "POSIX permissions and links")
    def test_replacing_keeps_links_and_normal_permissions(self) -> None:
        plain, linked, link = self.dir / "plain", self.dir / "linked.json", self.dir / "link.json"
        plain.write_text("x", encoding="utf-8")
        link.symlink_to(linked)
        for value in (1, 2):
            _common.write_json(link, value)
        self.assertTrue(link.is_symlink())
        self.assertEqual(_common.load_json(linked), 2)
        self.assertEqual(linked.stat().st_mode, plain.stat().st_mode)


class Output(unittest.TestCase):
    def test_die(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-c", "import _common; _common.die('no such shot')"],
            capture_output=True, text=True, cwd=helpers.SCRIPTS,
        )
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (2, "", "error: no such shot\n"))

    def test_text_the_console_cannot_encode_is_escaped(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-c", "import _common; print('shot \\ud55c')"], capture_output=True, text=True,
            cwd=helpers.SCRIPTS, env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        )
        self.assertEqual((proc.returncode, proc.stdout), (0, "shot \\ud55c\n"), proc.stderr)

    def test_half_an_emoji_prints_on_either_stream_in_every_locale(self) -> None:
        code = "import sys, _common; print('half \\ud83d'); print('half \\ud83d', file=sys.stderr)"
        for env in ({}, {"LC_ALL": "C"}, {"PYTHONIOENCODING": "utf-8:surrogateescape"}, {"PYTHONIOENCODING": "ascii"}):
            with self.subTest(env=env):
                proc = subprocess.run(
                    [sys.executable, "-c", code], capture_output=True, text=True, cwd=helpers.SCRIPTS,
                    env={**os.environ, **env},
                )
                self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, "half \\ud83d\n", "half \\ud83d\n"))

    def test_importing_leaves_a_replaced_stdout_alone(self) -> None:
        code = (
            "import sys\n"
            "class Console:\n"
            "    errors = 'strict'\n"
            "    write = sys.stdout.write\n"
            "    flush = sys.stdout.flush\n"
            "sys.stdout = Console()\n"
            "import _common\n"
            "print('ok')\n"
        )
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=helpers.SCRIPTS)
        self.assertEqual((proc.returncode, proc.stdout), (0, "ok\n"), proc.stderr)


if __name__ == "__main__":
    unittest.main()
