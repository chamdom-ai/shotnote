"""importers/reav.py against a real reav analysis of the synthetic clip (tests/fixtures/reav_sample)."""

from __future__ import annotations

import builtins
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any, Callable, Iterator
from unittest import mock

import helpers

import importers
from _common import ShotnoteError
from importers import reav
from validate_annotations import validate_shots

FIXTURE = helpers.FIXTURES / "reav_sample"
SHOTS, EDITS, SUMMARY, MANIFEST = "measures/shots.json", "measures/edits.json", "summary.md", "manifest.json"


class ReavCase(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(prefix="shotnote-reav-")
        self.addCleanup(temp.cleanup)
        self.empty = Path(temp.name).resolve() / "empty"
        self.empty.mkdir()
        self.folder = self.empty.with_name("analysis")
        shutil.copytree(FIXTURE, self.folder)

    def remove(self, *names: str) -> None:
        for name in names:
            (self.folder / name).unlink()

    def write(self, name: str, content: Any) -> None:
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")

    def edit(self, name: str, change: Callable[[Any], Any]) -> None:
        data = json.loads((self.folder / name).read_text(encoding="utf-8"))
        result = change(data)
        self.write(name, data if result is None else result)

    def convert(self) -> dict[str, Any]:
        """The converted folder; what the importer printed is in self.printed."""
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            result = importers.convert(self.folder, "reav")
        self.printed = printed.getvalue()
        return result

    @contextlib.contextmanager
    def recorded(self) -> Iterator[list[str]]:
        """Every path the file system is asked about inside the block."""
        asked: list[str] = []

        def spy(module: Any, name: str) -> Any:
            real = getattr(module, name)

            def call(path: Any, *args: Any, **kwargs: Any) -> Any:
                asked.append(str(path))
                return real(path, *args, **kwargs)
            return mock.patch.object(module, name, call)

        with spy(os, "stat"), spy(os, "lstat"), spy(os, "readlink"), spy(os, "listdir"), spy(os, "scandir"), \
                spy(os, "open"), spy(builtins, "open"), spy(io, "open"):
            yield asked
        self.assertTrue(asked, "the spies saw nothing")

    def assert_sample_timeline(self, result: dict[str, Any]) -> None:
        cuts = helpers.sample_cuts()
        self.assertEqual(len(result["shots"]), len(cuts))
        for shot, cut in zip(result["shots"], cuts):
            self.assertAlmostEqual(shot["start"], cut["start"], delta=0.05)
            self.assertAlmostEqual(shot["end"], cut["end"], delta=0.05)
        for shot, following in zip(result["shots"], result["shots"][1:]):
            self.assertEqual(shot["end"], following["start"])
        self.assertAlmostEqual(result["duration"], 10.0, delta=0.05)


class Detect(ReavCase):
    def test_reav_folder(self) -> None:
        self.assertTrue(reav.detect(FIXTURE))
        self.assertEqual(importers.detect(FIXTURE), "reav")

    def test_other_folders(self) -> None:
        self.assertFalse(reav.detect(self.empty))
        self.assertFalse(reav.detect(self.empty / "missing"))
        (self.empty / "VIDEO.md").write_text("# Video\n", encoding="utf-8")
        self.assertFalse(reav.detect(self.empty))
        # Another tool's manifest and summary do not make a folder reav's.
        (self.empty / "manifest.json").write_text('{"schema": "other/1"}', encoding="utf-8")
        (self.empty / "summary.md").write_text("# Summary\n", encoding="utf-8")
        (self.empty / "VIDEO.md").unlink()
        self.assertFalse(reav.detect(self.empty))

    def test_a_damaged_or_partial_copy_is_still_reavs(self) -> None:
        for name in (SHOTS, SUMMARY, "board.json"):
            with self.subTest(only=name):
                partial = self.empty.with_name("only_" + Path(name).stem)
                (partial / name).parent.mkdir(parents=True)
                shutil.copy(FIXTURE / name, partial / name)
                self.assertTrue(reav.detect(partial))
        self.write(MANIFEST, '{"schema": "reav/1", ')
        self.assertTrue(reav.detect(self.folder))


class Convert(ReavCase):
    def test_the_eight_shots(self) -> None:
        result = importers.convert(FIXTURE, "reav")
        self.assert_sample_timeline(result)
        self.assertIsNone(result["url"])  # analysed from a local file
        self.assertIsNone(result["video"])  # the fixture is kept without its video copy

    def test_the_result_makes_a_valid_shots_json(self) -> None:
        result = self.convert()
        document = {
            "schema_version": 1,
            "source": {"mode": reav.NAME, "video": result["video"], "url": result["url"]},
            "video": {"duration": result["duration"], "width": None, "height": None, "fps": None, "has_audio": None},
            "shots": [
                {**shot, "shot_id": number, "duration": shot["end"] - shot["start"]}
                for number, shot in enumerate(result["shots"], 1)
            ],
        }
        self.assertEqual(validate_shots(json.loads(json.dumps(document)))[0], [])

    def test_keyframes_are_whole_frames_from_inside_the_shot(self) -> None:
        names = [shot["keyframe"] and Path(shot["keyframe"]).name for shot in self.convert()["shots"]]
        # frames/8.0-900-200-200-200.png is a crop, so shot 8 has no still.
        self.assertEqual(names, ["1.0-320.jpg", None, None, "4.2-320.jpg", None, "6.0-320.jpg", None, None])
        for shot in self.convert()["shots"]:
            if shot["keyframe"]:
                self.assertTrue(Path(shot["keyframe"]).is_absolute() and Path(shot["keyframe"]).is_file())

    def test_a_still_asked_for_just_before_a_cut_is_not_used(self) -> None:
        # reav saves the first frame at or after the time, here the first frame of shot 3.
        shutil.copy(self.folder / "frames/1.0-320.jpg", self.folder / "frames/3.49.jpg")
        shots = self.convert()["shots"]
        self.assertIsNone(shots[1]["keyframe"])
        self.assertIsNone(shots[2]["keyframe"])

    def test_the_kept_video_and_the_url(self) -> None:
        self.write("media/video.mp4", "")
        self.edit(MANIFEST, lambda m: m.update(source="https://www.youtube.com/watch?v=PVGeM40dABA"))
        result = self.convert()
        self.assertEqual(result["video"], str(self.folder / "media/video.mp4"))
        self.assertEqual(result["url"], "https://www.youtube.com/watch?v=PVGeM40dABA")

    def test_the_plan_for_a_new_video_is_never_read_as_shots(self) -> None:
        self.remove(SHOTS, EDITS, SUMMARY)
        self.write("recipe.json", {"duration": 12, "shots": [{"start": 0}, {"start": "0:08.000"}]})
        with self.assertRaises(ShotnoteError):
            self.convert()


class OutsideTheFolder(ReavCase):
    """An analysis can come from a stranger, so nothing in it may lead to files elsewhere."""

    LEADS_OUTSIDE = "it leads outside the analysis folder"

    def setUp(self) -> None:
        super().setUp()
        self.outside = self.empty.with_name("private")
        self.outside.mkdir()
        self.secret = self.outside / "secret.jpg"
        self.secret.write_bytes(b"\xff\xd8\xffsecret")

    def link(self, name: str, target: Path) -> None:
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        path.unlink(missing_ok=True)
        try:
            path.symlink_to(target)
        except OSError as exc:
            if os.name != "nt":
                raise
            self.skipTest(f"this Windows account may not make links: {exc}")

    def keyframes(self) -> list[str | None]:
        return [shot["keyframe"] for shot in self.convert()["shots"]]

    def test_a_linked_still(self) -> None:
        self.link("frames/2.5.jpg", self.secret)
        self.assertIsNone(self.keyframes()[1])
        self.assertEqual(self.printed, f"warning: ignored frames/2.5.jpg: {self.LEADS_OUTSIDE}\n")

    def test_a_linked_still_never_reaches_the_output_folder(self) -> None:
        self.link("frames/2.5.jpg", self.secret)
        out = self.empty.with_name("out")
        helpers.run_script("extract_shots.py", self.folder, "-o", out)
        copies = [path.read_bytes() for path in out.rglob("*") if path.is_file()]
        self.assertTrue(copies)
        self.assertFalse([data for data in copies if b"secret" in data])

    def test_a_playlist_named_like_a_still(self) -> None:
        # ffmpeg would open the files a playlist lists, whatever the playlist is called.
        self.write("frames/2.5.png", "ffconcat version 1.0\nfile part.mp4\n")
        self.link("frames/part.mp4", self.secret)
        self.assertIsNone(self.keyframes()[1])
        self.assertEqual(self.printed, "warning: ignored frames/2.5.png: it is not a JPEG, PNG or WebP picture\n")

    def test_a_linked_folder_of_stills(self) -> None:
        self.secret.rename(self.outside / "2.5.jpg")
        self.link("frames", self.outside)
        self.assertEqual(self.keyframes(), [None] * 8)
        self.assertEqual(self.printed, f"warning: ignored frames: {self.LEADS_OUTSIDE}\n")

    def test_a_link_that_stays_inside_the_folder(self) -> None:
        self.link("frames/2.5.jpg", self.folder / "frames/1.0-320.jpg")
        self.assertEqual(self.keyframes()[1], str(self.folder / "frames/1.0-320.jpg"))
        self.assertEqual(self.printed, "")

    def test_an_analysis_folder_reached_through_a_link(self) -> None:
        real, self.folder = self.folder, self.folder.with_name("shortcut")
        self.folder.symlink_to(real)
        self.assertTrue(reav.detect(self.folder))
        self.assertEqual(self.keyframes()[0], str(real / "frames/1.0-320.jpg"))
        self.assertEqual(self.printed, "")

    def test_a_linked_video(self) -> None:
        self.link("media/video.mp4", self.secret)
        self.assertIsNone(self.convert()["video"])
        self.assertEqual(self.printed, f"warning: ignored media/video.mp4: {self.LEADS_OUTSIDE}\n")

    def test_a_video_named_outside_the_folder(self) -> None:
        (self.folder / "media").mkdir()
        for media in (str(self.secret), "../private/secret.jpg", "media/../../private/secret.jpg"):
            with self.subTest(media=media):
                self.edit(MANIFEST, lambda m: m["facts"].update(media=media))
                self.assertIsNone(self.convert()["video"])
                self.assertIn(self.LEADS_OUTSIDE, self.printed)

    def test_pictures_named_outside_the_folder(self) -> None:
        for name in (str(self.secret), "../private/secret.jpg", "sheets/\x01../../private/secret.jpg"):
            with self.subTest(name=name):
                self.edit("board.json", lambda b: b["closer"][0].update(src=name))
                self.edit("sheets/shots.json", lambda s: [tile.update(sheet=name) for tile in s["tiles"]] and None)
                hints = self.convert()["shots"][3]["hints"]
                self.assertEqual(hints["closer_look"], "Every frame across the cuts at 4.0, 4.4 and 5.0 s.")
                self.assertNotIn("shot_sheet", hints)
                self.assertEqual(self.printed.count(self.LEADS_OUTSIDE), 1)

    def assert_only_the_folder_is_asked(self, asked: list[str]) -> None:
        above = {str(path) for path in self.folder.parents}  # looked at once, to resolve the folder itself
        folder = str(self.folder)
        strangers = [path for path in asked if path not in above and path != folder
                     and not path.startswith(folder + os.sep)]
        self.assertEqual(strangers, [])
        self.assertEqual([path for path in asked if "evil" in path or "secret" in path or ".." in path], [])

    def test_a_name_is_judged_before_the_file_system_is_asked(self) -> None:
        names = (
            "//evil/share/v.mp4", r"\\evil\share\v.mp4", r"\\?\UNC\evil\share\v.mp4", r"\??\UNC\evil\share\v.mp4",
            r"\\.\pipe\evil", str(self.secret), "/evil/v.mp4", r"\evil\v.mp4", r"C:\evil\v.mp4", "C:/evil/v.mp4", "C:evil.mp4",
            "media/C:/evil/v.mp4", "media/C:evil.mp4", "https://evil/v.mp4", "file:///evil/v.mp4", "file:/evil/v.mp4",
            "smb://evil/v.mp4", "../private/secret.jpg", "media/../../private/secret.jpg",
        )
        places: dict[str, Callable[[str], None]] = {
            "media": lambda name: self.edit(MANIFEST, lambda m: m["facts"].update(media=name)),
            "closer": lambda name: self.edit("board.json", lambda b: b["closer"][0].update(src=name)),
            "sheet": lambda name: self.edit("sheets/shots.json", lambda s: s["tiles"][3].update(sheet=name)),
        }
        for place, put in places.items():
            for name in names:
                with self.subTest(place, name=name):
                    put(name)
                    with self.recorded() as asked:
                        result = self.convert()
                    self.assert_only_the_folder_is_asked(asked)
                    self.assertIsNone(result["video"])
                    self.assertNotIn(name, json.dumps(result["shots"], ensure_ascii=False))
                    self.assertEqual(self.printed.count("warning: "), 1)
                    self.assertIn(self.LEADS_OUTSIDE, self.printed)
            put("gone.jpg")

    def test_the_target_of_a_link_is_judged_before_it_is_asked_about(self) -> None:
        targets = (str(self.secret), "../../private/secret.jpg", "//evil/share/v.jpg", "/evil/v.jpg", "C:/evil/v.jpg")
        for name in ("media/video.mp4", "frames/2.5.jpg", "claims.jsonl", MANIFEST, "VIDEO.md"):
            for target in targets:
                with self.subTest(name, target=target):
                    self.link(name, Path(target))
                    with self.recorded() as asked:
                        self.assertTrue(reav.detect(self.folder))
                        result = self.convert()
                    self.assert_only_the_folder_is_asked(asked)
                    self.assertIsNone(result["video"])
                    self.assertIsNone(result["shots"][1]["keyframe"])
            (self.folder / name).unlink()
            if (FIXTURE / name).is_file():
                shutil.copy(FIXTURE / name, self.folder / name)

    def test_a_link_halfway_down_a_name(self) -> None:
        self.link("media", self.outside)
        self.link("inner", Path("sheets"))
        for name, kept in (("media/secret.jpg", None), ("inner/../../private/secret.jpg", None),
                           ("inner/shots-001.jpg", "sheets/shots-001.jpg"), ("inner/../sheets/shots-001.jpg", "sheets/shots-001.jpg")):
            with self.subTest(name):
                self.edit(MANIFEST, lambda m: m["facts"].update(media=name))
                with self.recorded() as asked:
                    video = self.convert()["video"]
                self.assert_only_the_folder_is_asked(asked)
                self.assertEqual(video, str(self.folder / kept) if kept else None)

    def test_linked_measurements_are_not_read(self) -> None:
        claim = {"id": "C9", "kind": "seen", "title": "secret", "spans": [[0, 1]]}
        (self.outside / "claims.jsonl").write_text(json.dumps(claim), encoding="utf-8")
        (self.outside / "shots.json").write_text('[{"start": 0, "end": 99}]', encoding="utf-8")
        self.link("claims.jsonl", self.outside / "claims.jsonl")
        self.link(SHOTS, self.outside / "shots.json")
        result = self.convert()
        self.assert_sample_timeline(result)  # from measures/edits.json
        self.assertNotIn("secret", json.dumps(result))
        self.remove(EDITS, SUMMARY)
        with self.assertRaisesRegex(ShotnoteError, f"{SHOTS}: {self.LEADS_OUTSIDE}"):
            self.convert()

    def test_many_links_give_a_short_list_of_warnings(self) -> None:
        for number in range(40):
            self.link(f"frames/2.{number:02d}.jpg", self.secret)
        self.assertIsNone(self.keyframes()[1])
        self.assertLess(len(self.printed.splitlines()), 10)
        self.assertIn("35 more", self.printed)


class PathsThatCannotBeProbed(ReavCase):
    """Python 3.11 raises from is_file() for a name the file system refuses; newer versions return False."""

    def test_an_over_long_name_means_the_file_is_not_there(self) -> None:
        name = "x" * 5000
        self.edit(MANIFEST, lambda m: m["facts"].update(media=name))
        self.edit("board.json", lambda b: b["closer"][0].update(src=name))
        self.edit("sheets/shots.json", lambda s: [tile.update(sheet=name) for tile in s["tiles"]] and None)
        result = self.convert()
        self.assert_sample_timeline(result)
        self.assertIsNone(result["video"])
        self.assertEqual(result["shots"][3]["hints"]["closer_look"], "Every frame across the cuts at 4.0, 4.4 and 5.0 s.")
        self.assertNotIn("shot_sheet", result["shots"][3]["hints"])
        self.assertRegex(self.printed, r"\Awarning: ignored x+…: .*too long\n\Z")
        self.assertLess(len(self.printed), 200)

    def test_a_link_to_itself_and_a_null_byte(self) -> None:
        try:
            (self.folder / "frames/2.5.jpg").symlink_to("2.5.jpg")
        except OSError as exc:
            self.skipTest(f"links cannot be made here: {exc}")
        self.edit(MANIFEST, lambda m: m["facts"].update(media="media/\0.mp4"))
        result = self.convert()
        self.assert_sample_timeline(result)
        self.assertIsNone(result["video"])
        self.assertIsNone(result["shots"][1]["keyframe"])
        self.assertIn("warning: ignored frames/2.5.jpg: ", self.printed)


class Hints(ReavCase):
    def hints(self) -> list[dict[str, str]]:
        return [shot["hints"] for shot in self.convert()["shots"]]

    def test_what_reav_said_about_each_shot(self) -> None:
        hints = self.hints()
        self.assertNotIn("transition_in", hints[0])
        self.assertEqual([h["transition_in"] for h in hints[1:]], ["cut"] * 7)
        self.assertEqual([h["section"] for h in hints[1:6]], [
            "Pattern, then rest", "Burst", "Burst", "Burst", "Hold and close",
        ])
        self.assertEqual(hints[3]["camera_motion"], "zoom (inferred)")
        self.assertNotIn("camera_motion", hints[1])  # reav recorded "unknown"
        self.assertEqual(hints[5]["speech"], "The pace drops, and the picture rests.")
        self.assertEqual(hints[4]["shot_sheet"], "sheets/shots-001.jpg row 2, column 1")
        for shot in hints:
            for label, text in shot.items():
                self.assertIsInstance(text, str, label)
                self.assertNotIn("\n", text)

    def test_claims_reach_only_the_shots_they_cite(self) -> None:
        where = {
            label: [number for number, h in enumerate(self.hints(), 1) if label in h]
            for label in ("claim_C1", "claim_C2", "claim_C3", "claim_C4", "claim_C5")
        }
        self.assertEqual(where, {
            "claim_C1": [3, 4, 5],
            "claim_C2": [2, 6],
            "claim_C3": [1, 8],
            "claim_C4": [],  # spans the whole video
            "claim_C5": [],  # contradicted in reav's own audit
        })
        self.assertTrue(self.hints()[1]["claim_C2"].startswith(
            "[colour and light, seen, high confidence] Flat colour cards act as rests. "
        ))

    def test_claims_without_a_verdict_are_marked_and_bad_lines_skipped(self) -> None:
        claim = {"id": "C9", "kind": "seen", "title": "A\nbright \ud83d card", "spans": [[5.0, "0:07"]], "lens": "type"}
        self.write("claims.jsonl", '{"id": "C8", \n[]\n' + json.dumps(claim) + "\n")
        hint = self.hints()[5]["claim_C9"]
        self.assertEqual(hint, "[type, seen, not audited] A bright  card.")
        hint.encode("utf-8")

    def test_at_most_three_claims_the_most_specific_first(self) -> None:
        rows = [
            {"id": f"C{n}", "kind": "seen", "title": f"Claim {n}", "spans": [[5.0, 5.0 + n / 4]], "audit": "supported"}
            for n in (5, 4, 3, 2, 1)
        ]
        self.write("claims.jsonl", "\n".join(map(json.dumps, rows)))
        self.assertEqual(
            [label for label in self.hints()[5] if label.startswith("claim_")], ["claim_C1", "claim_C2", "claim_C3"]
        )

    def test_optional_measurements(self) -> None:
        def soften(shots: list[dict[str, Any]]) -> None:
            shots[1].update(transition_in="dissolve", transition_s=0.542)
            shots[7]["flag"] = "no boundary for over 60 s: a long take, or transitions every pass missed"

        self.edit(SHOTS, soften)
        self.edit("measures/transcript.json", lambda t: t.update(words=[
            {"start": 3.4, "end": 3.8, "text": "Then"}, {"start": 3.6, "end": 3.9, "text": "bars."},
        ]))
        self.write("measures/ocr.json", {"model": "RapidOCR", "rows": [
            {"start": 0.0, "end": 0.5, "text": "HELLO", "confidence": 0.98},
            {"start": 0.5, "end": 1.0, "text": "HELLO", "confidence": 0.97},
            {"start": 1.0, "end": 1.5, "text": "H3L|0", "confidence": 0.2},
        ]})
        self.write("measures/chapters.json", [{"start": 0, "end": 5, "title": "Intro"}, {"start": 5, "end": 10}])
        hints = self.hints()
        self.assertEqual(hints[1]["transition_in"], "dissolve (0.542 s)")
        self.assertEqual((hints[1]["speech"], hints[2]["speech"]), ("Then", "bars."))
        self.assertEqual(hints[0]["on_screen_text"], "HELLO")
        self.assertEqual([h.get("chapter") for h in hints], ["Intro"] * 5 + [None] * 3)
        self.assertIn("long take", hints[7]["long_take"])

    def test_shot_times_alone_are_enough(self) -> None:
        for path in sorted(self.folder.rglob("*")):
            if path.is_file() and path != self.folder / SHOTS:
                path.unlink()
        result = self.convert()
        self.assert_sample_timeline(result)
        self.assertEqual(result["shots"][1]["hints"], {"transition_in": "cut"})


class Fallbacks(ReavCase):
    def test_boundaries_when_the_shot_list_is_missing_or_broken(self) -> None:
        broken = {
            "malformed": '[{"shot": 1, "start_time": 0, "end_t',
            "empty": "[]",
            "unreadable time": json.dumps([{"start_time": 0, "end_time": 2}, {"start_time": None, "end_time": 3}]),
            "not text": None,
        }
        for label, content in broken.items():
            with self.subTest(label):
                if content is None:
                    (self.folder / SHOTS).write_bytes(b"\xff\xfe\x00\x01")
                else:
                    self.write(SHOTS, content)
                result = self.convert()
                self.assert_sample_timeline(result)
                self.assertEqual(result["shots"][1]["hints"]["transition_in"], "cut")
        self.remove(SHOTS)
        self.assert_sample_timeline(self.convert())

    def test_a_video_without_cuts_is_one_shot(self) -> None:
        self.remove(SHOTS)
        self.edit(EDITS, lambda e: e.update(boundaries=[]))
        claims = (self.folder / "claims.jsonl").read_text(encoding="utf-8").splitlines()
        self.write("claims.jsonl", next(line for line in claims if '"id": "C4"' in line))
        shots = self.convert()["shots"]
        self.assertEqual([(s["start"], s["end"]) for s in shots], [(0.0, 10.0)])
        self.assertIn("claim_C4", shots[0]["hints"])  # about the whole video, which is this shot

    def test_the_summary_table_alone(self) -> None:
        self.remove(SHOTS, EDITS, MANIFEST)
        text = (self.folder / SUMMARY).read_text(encoding="utf-8")
        self.write(SUMMARY, text.replace("- Source: sample.mp4", "- Source: https://example.com/v/1, credit A, B"))
        result = self.convert()
        self.assert_sample_timeline(result)
        self.assertEqual(result["url"], "https://example.com/v/1")
        self.assertEqual(result["shots"][1]["hints"]["transition_in"], "cut")

    def test_a_shortened_summary_table_is_refused(self) -> None:
        self.remove(SHOTS, EDITS)
        text = (self.folder / SUMMARY).read_text(encoding="utf-8")
        row = "| 4 | 0:04.000 | 120 | 0.400 | cut | scene score |"
        self.assertIn(row, text)
        self.write(SUMMARY, text.replace(row, "| ... | 12 more in `measures/shots.json` | | | | |"))
        with self.assertRaisesRegex(ShotnoteError, "leaves out the middle"):
            self.convert()


class NoTimecodes(ReavCase):
    def test_fetched_but_never_measured(self) -> None:
        self.remove(SHOTS, EDITS, SUMMARY, "claims.jsonl")
        self.write("board.json", {})
        self.assertTrue(reav.detect(self.folder))
        with self.assertRaises(ShotnoteError) as caught:
            self.convert()
        message = str(caught.exception)
        for part in (str(self.folder), SHOTS, EDITS, SUMMARY, "measure.py", "extract_shots.py"):
            self.assertIn(part, message)

    def test_every_source_malformed(self) -> None:
        for path in self.folder.rglob("*.json*"):
            path.write_text('{"broken": ', encoding="utf-8")
        self.write(SUMMARY, "# Measured summary: sample.mp4\n\nNo table here.\n")
        self.assertTrue(reav.detect(self.folder))
        with self.assertRaises(ShotnoteError) as caught:
            self.convert()
        self.assertIn("not valid JSON", str(caught.exception))
        self.assertIn("no shot table", str(caught.exception))

    def test_broken_notes_do_not_stop_the_import(self) -> None:
        for name in (MANIFEST, "board.json", "claims.jsonl", "measures/motion.json", "sheets/shots.json"):
            self.write(name, "[1, 2")
        self.write("measures/transcript.json", {"words": "none", "segments": [3, {"start": "x"}]})
        self.assert_sample_timeline(self.convert())


class FormatDrift(ReavCase):
    def test_clock_strings(self) -> None:
        clocks = ["0:00.000", "0:02.000", "00:00:03,500", "0:04", "4.4", "5s", "00:07.000", "0:07.8", "0:10.000"]
        self.write(SHOTS, [
            {"shot": n, "start_time": start, "end_time": end, "new_field": {"x": 1}}
            for n, (start, end) in enumerate(zip(clocks, clocks[1:]), 1)
        ])
        self.edit(MANIFEST, lambda m: m["facts"].update(duration="0:10.000", fps="30"))
        self.assert_sample_timeline(self.convert())

    def test_clock_strings_past_a_minute_and_an_hour(self) -> None:
        self.write(SHOTS, [{"start": "0:00", "end": "1:02.5"}, {"start": "1:02.5", "end": "1:01:01.250"}])
        self.assertEqual([(s["start"], s["end"]) for s in self.convert()["shots"]], [(0.0, 62.5), (62.5, 3661.25)])

    def test_a_wrapped_list_with_other_names_and_no_ends(self) -> None:
        starts = [cut["start"] for cut in helpers.sample_cuts()]
        self.write(SHOTS, {"version": 2, "shots": [{"start": start} for start in reversed(starts)]})
        self.assert_sample_timeline(self.convert())

    def test_overlapping_shots_are_cut_at_the_next_start(self) -> None:
        self.edit(SHOTS, lambda shots: shots[0].update(end_time=2.033))
        self.assert_sample_timeline(self.convert())

    def test_times_that_cannot_be_used(self) -> None:
        self.remove(EDITS, SUMMARY)
        for value in (True, -1, "NaN", "0:75", "1:2:3:4", "soon", [], 10 ** 400, float("nan"), float("inf")):
            with self.subTest(value=str(value)[:20]):
                self.write(SHOTS, [{"start_time": 0, "end_time": 2}, {"start_time": value, "end_time": 3}])
                with self.assertRaisesRegex(ShotnoteError, "shot 2 has no readable start time"):
                    self.convert()
        self.write(SHOTS, [{"start_time": 3, "end_time": 2}])
        with self.assertRaisesRegex(ShotnoteError, "no length"):
            self.convert()


if __name__ == "__main__":
    unittest.main()
