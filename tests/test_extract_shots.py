"""extract_shots.py: cut detection, keyframes, input modes and failure messages."""

from __future__ import annotations

import contextlib
import functools
import http.server
import io
import itertools
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from typing import Sequence
from unittest import mock

import helpers

import _common
import extract_shots
import importers
from validate_annotations import validate_shots

FRAME = 1 / 30
CHOSEN_FFMPEG = _common.find_ffmpeg()
PATH_FFMPEG = shutil.which("ffmpeg")


def ffmpeg(*args: object) -> None:
    _common.run([CHOSEN_FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", *map(str, args)])


def image_size(path: Path) -> tuple[int, int]:
    out = _common.run([_common.find_ffprobe(CHOSEN_FFMPEG), "-v", "error", "-show_entries", "stream=width,height",
                       "-of", "csv=p=0", "-f", "image2", "-pattern_type", "none", str(path)]).stdout
    width, height = out.strip().split(",")[:2]
    return int(width), int(height)


def average_color(path: Path, left: float = 0.0, width: float = 1.0) -> tuple[int, ...]:
    """Mean RGB of a vertical slice of an image; left and width are fractions of its width."""
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "pixel.rgb"
        ffmpeg("-i", path, "-vf", f"crop=iw*{width}:ih:iw*{left}:0,scale=1:1:flags=area,format=rgb24", "-f", "rawvideo", raw)
        return tuple(raw.read_bytes())


def write_script(path: Path, *lines: str) -> Path:
    path.write_text("\n".join([f"#!{sys.executable}", *lines, ""]), encoding="utf-8")
    path.chmod(0o755)
    return path


class ExtractCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="shotnote-extract-")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()

    def extract(self, source: object, *args: object) -> tuple[dict, Path, str]:
        """Run the script; returns (shots.json, its folder, stdout)."""
        out = self.dir / "out"
        proc = helpers.run_script("extract_shots.py", source, "-o", out, *args)
        last = proc.stdout.strip().splitlines()[-1]
        self.assertEqual(last, f"shots.json: {out / 'shots.json'}")
        return self.load(out), out, proc.stdout

    def load(self, out: Path) -> dict:
        document = json.loads((out / "shots.json").read_text(encoding="utf-8"))
        self.assertEqual(validate_shots(document), ([], []))
        return document

    def assertFails(self, message: str, *args: object, env: dict[str, str] | None = None) -> str:
        proc = helpers.run_script("extract_shots.py", *args, check=False, env=env)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn(message, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        return proc.stderr

    def assertCuts(self, document: dict, expected: list[float], tolerance: float = FRAME) -> None:
        shots = document["shots"]
        self.assertEqual(len(shots), len(expected) + 1, [s["start"] for s in shots])
        self.assertEqual(shots[0]["start"], 0.0)
        self.assertEqual(shots[-1]["end"], document["video"]["duration"])
        for before, after, cut in zip(shots, shots[1:], expected):
            self.assertEqual(before["end"], after["start"])
            self.assertAlmostEqual(after["start"], cut, delta=tolerance + 0.0006)

    def assertImagesExist(self, document: dict, out: Path, strips: bool = True) -> None:
        for number, shot in enumerate(document["shots"], start=1):
            self.assertEqual(shot["keyframe"], f"keyframes/shot_{number:03d}.jpg")
            self.assertTrue((out / shot["keyframe"]).is_file())
            if strips:
                self.assertEqual(shot["strip"], f"keyframes/shot_{number:03d}_strip.jpg")
                self.assertTrue((out / shot["strip"]).is_file())
            else:
                self.assertIsNone(shot["strip"])


class SampleClip(ExtractCase):
    CUTS = [shot["start"] for shot in helpers.sample_cuts()[1:]]

    def test_landscape(self) -> None:
        document, out, stdout = self.extract(helpers.sample_video())
        self.assertCuts(document, self.CUTS)
        self.assertImagesExist(document, out)
        self.assertEqual(document["source"], {
            "mode": "standalone", "video": str(helpers.sample_video()), "url": None, "import_path": None})
        self.assertEqual({k: v for k, v in document["video"].items() if k != "duration"},
                         {"width": 1280, "height": 720, "fps": 30.0, "has_audio": True})
        self.assertEqual(document["detection"]["threshold"], extract_shots.DEFAULT_THRESHOLD)
        self.assertIn("8 shot(s); 4 shorter than 1.2 s", stdout)
        self.assertEqual(image_size(out / "keyframes/shot_001.jpg"), (640, 360))
        self.assertGreater(image_size(out / "keyframes/shot_001_strip.jpg")[0], 3 * 640)

    def test_portrait(self) -> None:
        document, out, _ = self.extract(helpers.sample_video("720x1280"))
        self.assertCuts(document, self.CUTS)
        self.assertImagesExist(document, out)
        self.assertEqual((document["video"]["width"], document["video"]["height"]), (720, 1280))
        width, height = image_size(out / "keyframes/shot_004.jpg")
        self.assertEqual(width, 640)
        self.assertAlmostEqual(height, 640 * 1280 / 720, delta=2)

    @unittest.skipIf(PATH_FFMPEG in (None, CHOSEN_FFMPEG), "there is no second ffmpeg on PATH to compare with")
    def test_another_ffmpeg_build_gives_the_same_shots(self) -> None:
        document, out, _ = self.extract(helpers.sample_video(), "--ffmpeg", PATH_FFMPEG)
        self.assertCuts(document, self.CUTS)
        self.assertImagesExist(document, out)

    def test_awkward_path_without_audio_and_without_strips(self) -> None:
        video = self.dir / "레퍼런스 (final) 50% it's [v2], a:b.mp4"
        shutil.copyfile(helpers.sample_video(audio=False), video)
        out = self.dir / "결과 (1) 100%d"
        helpers.run_script("extract_shots.py", video, "-o", out, "--no-strip", "--keyframe-width", 200)
        document = self.load(out)
        self.assertCuts(document, self.CUTS)
        self.assertImagesExist(document, out, strips=False)
        self.assertFalse(document["video"]["has_audio"])
        self.assertEqual(document["source"]["video"], str(video))
        self.assertEqual(image_size(out / "keyframes/shot_001.jpg")[0], 200)

    def test_default_output_folder_and_stale_keyframes(self) -> None:
        video = self.dir / "clip one.mp4"
        shutil.copyfile(helpers.sample_video(), video)
        folder = self.dir / "shotnote-out" / "clip one"
        (folder / "keyframes").mkdir(parents=True)
        (folder / "keyframes" / "shot_042_strip.jpg").write_bytes(b"from an earlier run")
        (folder / "keyframes" / "notes.txt").write_text("mine", encoding="utf-8")
        here = Path.cwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.dir)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(extract_shots.main(["clip one.mp4"]), 0)
        self.assertEqual(len(self.load(folder)["shots"]), 8)
        self.assertFalse((folder / "keyframes" / "shot_042_strip.jpg").exists())
        self.assertTrue((folder / "keyframes" / "notes.txt").exists())

    def test_repaired_boundaries_get_new_stills_and_a_plain_run_undoes_them(self) -> None:
        def panels(number: int) -> list[tuple[int, ...]]:
            strip = out / f"keyframes/shot_{number:03d}_strip.jpg"
            return [average_color(strip, left, 0.3) for left in (0.01, 0.35, 0.69)]

        def assertSameColor(a: tuple[int, ...], b: tuple[int, ...]) -> None:
            self.assertLess(max(abs(x - y) for x, y in zip(a, b)), 12, (a, b))

        detected, out, _ = self.extract(helpers.sample_video())
        self.assertEqual(detected["detection"]["added_cuts"], [])
        self.assertEqual(detected["detection"]["removed_cuts"], [])
        pattern, blue, bars, fractal = panels(1), panels(2), panels(3), panels(4)

        document, out, stdout = self.extract(
            helpers.sample_video(), "--remove-cut", 4.1, "--add-cut", 1.0, "--remove-cut", 7.0, "--remove-cut", 7.8)
        self.assertCuts(document, [1.0, 2.0, 3.5, 4.4, 5.0])
        self.assertEqual([shot["shot_id"] for shot in document["shots"]], [1, 2, 3, 4, 5, 6])
        self.assertEqual(document["detection"]["added_cuts"], [1.0])
        self.assertEqual(document["detection"]["removed_cuts"], [4.0, 7.0, 7.8])
        lines = stdout.splitlines()
        for line in ("added cut at 1.000", "removed cut at 4.000", "removed cut at 7.000", "removed cut at 7.800"):
            self.assertEqual(lines.count(line), 1, stdout)
        self.assertImagesExist(document, out)
        self.assertEqual(len(list((out / "keyframes").iterdir())), 2 * 6, "stills of the old shots 7 and 8 are gone")
        for half in (panels(1), panels(2)):
            for color in half:
                assertSameColor(color, pattern[1])
        assertSameColor(panels(3)[1], blue[1])
        assertSameColor(panels(4)[0], bars[0])
        assertSameColor(panels(4)[2], fractal[2])

        self.assertEqual(self.extract(helpers.sample_video())[0], detected)

    def test_an_added_cut_may_make_a_shot_shorter_than_min_shot(self) -> None:
        document, out, _ = self.extract(helpers.sample_video(), "--min-shot", 1, "--add-cut", 1.9)
        self.assertEqual([shot["shot_id"] for shot in document["shots"] if shot["duration"] < 1], [2])
        self.assertEqual((document["shots"][1]["start"], document["shots"][1]["end"]), (1.9, 2.0))
        self.assertImagesExist(document, out)

    def test_an_impossible_repair_leaves_the_earlier_result_alone(self) -> None:
        document, out, _ = self.extract(helpers.sample_video())
        for message, *args in (
            ("--add-cut -1.000 is outside the video", "--add-cut", -1),
            ("--add-cut 10.500 is outside the video", "--add-cut", 10.5),
            ("--add-cut 2.010 (frame at 2.000) falls on the same frame as the boundary at 2.000", "--add-cut", 2.01),
            ("--remove-cut 8.500: no boundary within 0.5 s; nearest: 7.800 and 7.000", "--remove-cut", 8.5),
        ):
            with self.subTest(message):
                stderr = self.assertFails(message, helpers.sample_video(), "-o", out, *args)
                self.assertEqual(len(stderr.splitlines()), 1, stderr)
                self.assertEqual(self.load(out), document)
                self.assertImagesExist(document, out)


class OtherFootage(ExtractCase):
    """Small clips built from solid colors and test patterns."""

    def clip(self, name: str, sources: list[tuple[str, float]], *, rate: int | str = 30, then: str = "null") -> Path:
        inputs: list[object] = []
        for source, seconds in sources:
            inputs += ["-f", "lavfi", "-t", seconds, "-i", f"{source}{':' if '=' in source else '='}s=320x240:r={rate}"]
        labels = "".join(f"[{n}]" for n in range(len(sources)))
        path = self.dir / name
        ffmpeg(*inputs, "-filter_complex", f"{labels}concat=n={len(sources)},{then}[v]", "-map", "[v]",
               "-c:v", "libx264", "-preset", "ultrafast", path)
        return path

    def test_one_shot_without_cuts(self) -> None:
        document, out, _ = self.extract(self.clip("one.mp4", [("testsrc2", 2)]))
        self.assertCuts(document, [])
        self.assertImagesExist(document, out)

    def test_single_frame(self) -> None:
        document, out, _ = self.extract(self.clip("frame.mp4", [("testsrc2", 0.02)]))
        self.assertCuts(document, [])
        self.assertImagesExist(document, out)

    def test_60_fps_and_odd_size_is_not_upscaled(self) -> None:
        video = self.clip("odd.mp4", [("testsrc2", 1), ("smptebars", 0.6), ("testsrc", 1)], rate=60,
                          then="scale=321:241,format=yuv444p")
        document, out, _ = self.extract(video)
        self.assertCuts(document, [1.0, 1.6], 1 / 60)
        self.assertEqual((document["video"]["width"], document["video"]["height"], document["video"]["fps"]), (321, 241, 60.0))
        self.assertEqual(image_size(out / "keyframes/shot_001.jpg"), (320, 240))

    def test_slideshows_with_very_few_frames_per_second(self) -> None:
        sources = [("testsrc2", 3), ("smptebars", 2), ("color=c=orange", 3), ("rgbtestsrc", 2)]
        slides = self.clip("slides.mp4", sources, rate=1, then="setsar=1")
        gif = self.dir / "slides.gif"
        ffmpeg("-i", self.clip("two.mp4", sources, rate=2, then="setsar=1"), gif)
        for video in (slides, gif):
            with self.subTest(video.name):
                document, out, _ = self.extract(video)
                self.assertCuts(document, [3.0, 5.0, 8.0], 0.01)
                self.assertImagesExist(document, out)
        document, out, _ = self.extract(slides, "--add-cut", 1, "--add-cut", 9)
        self.assertCuts(document, [1.0, 3.0, 5.0, 8.0, 9.0], 0)
        self.assertImagesExist(document, out)

    def test_slideshows_with_one_frame_per_slide(self) -> None:
        pictures = ["testsrc2", "smptebars", "color=c=orange", "rgbtestsrc", "smptebars", "mandelbrot", "color=c=navy", "testsrc"]
        for seconds in (1, 3):
            with self.subTest(seconds=seconds):
                # concat loses inputs of a single frame, so the clip is thinned out after it.
                video = self.clip("slides.mp4", [(picture, seconds) for picture in pictures], rate=10,
                                  then=f"setsar=1,framestep={10 * seconds}")
                document, out, _ = self.extract(video)
                self.assertEqual(document["video"]["fps"], round(1 / seconds, 3))
                self.assertCuts(document, [seconds * number for number in range(1, len(pictures))], 0.01)
                self.assertImagesExist(document, out)

    def test_variable_frame_rate(self) -> None:
        constant = self.clip("constant.mp4", [("testsrc2", 2), ("smptebars", 1), ("color=c=orange", 1), ("testsrc", 2)])
        video = self.dir / "variable.mkv"
        kept = "+".join(["not(mod(n,7))", "not(mod(n,3))", "between(n,95,110)", "eq(n,60)", "eq(n,90)", "eq(n,120)"])
        ffmpeg("-i", constant, "-vf", f"select='{kept}'", "-c:v", "libx264", "-preset", "ultrafast", video)
        document, out, _ = self.extract(video)
        self.assertCuts(document, [2.0, 3.0, 4.0], 0.002)
        orange = average_color(out / "keyframes/shot_003.jpg")
        self.assertGreater(orange[0] - orange[2], 150, orange)

    def test_audio_that_starts_before_the_picture(self) -> None:
        clip = self.clip("clip.mp4", [("testsrc2", 1), ("color=c=blue", 1), ("color=c=red", 1)])
        for name in ("late.ts", "late.mkv"):
            with self.subTest(name):
                video = self.dir / name
                ffmpeg("-f", "lavfi", "-t", 3.5, "-i", "sine", "-itsoffset", 0.5, "-i", clip,
                       "-map", "0:a", "-map", "1:v", "-c:v", "copy", video)
                document, out, _ = self.extract(video)
                self.assertCuts(document, [1.5, 2.5], 0.05)
                blue = average_color(out / "keyframes/shot_002_strip.jpg", 0.01, 0.3)
                self.assertGreater(blue[2] - blue[0], 150, blue)

    def test_timestamps_that_jump_backwards(self) -> None:
        part = self.dir / "part.ts"
        ffmpeg("-i", self.clip("clip.mp4", [("testsrc2", 2)]), "-c", "copy", part)
        joined = self.dir / "joined.ts"
        joined.write_bytes(part.read_bytes() * 2)
        self.assertFails("jump backwards; convert it to MP4 first", joined, "-o", self.dir / "out")

    def test_picture_that_ends_before_the_audio(self) -> None:
        video = self.dir / "long-audio.mp4"
        ffmpeg("-i", self.clip("clip.mp4", [("testsrc2", 1), ("smptebars", 1)]), "-f", "lavfi", "-t", 5, "-i", "sine",
               "-map", "0:v", "-map", "1:a", "-c:v", "copy", video)
        document, out, stdout = self.extract(video)
        self.assertCuts(document, [1.0])
        self.assertAlmostEqual(document["shots"][-1]["end"], 5.0, delta=0.05)
        self.assertImagesExist(document, out)
        self.assertIn("warning: the picture ends at", stdout)

    def test_cut_within_the_first_frames_joins_the_first_shot(self) -> None:
        video = self.clip("early.mp4", [("smptebars", 0.1), ("testsrc2", 2)])
        self.assertCuts(self.extract(video)[0], [])
        self.assertCuts(self.extract(video, "--min-shot", 0)[0], [0.1])

    def test_added_cut_snaps_to_a_frame_start(self) -> None:
        for rate, wanted, expected in ((30, 1.01, 1.0), (30, 1.02, 1.033), ("24000/1001", 1.0, 1.001), ("24000/1001", 0.97, 0.959)):
            with self.subTest(rate=rate, wanted=wanted):
                video = self.clip("clip.mp4", [("testsrc2", 2)], rate=rate)
                document, _, stdout = self.extract(video, "--add-cut", wanted, "--no-strip")
                self.assertCuts(document, [expected], 0)
                self.assertEqual(document["detection"]["added_cuts"], [expected])
                self.assertIn(f"added cut at {expected:.3f}\n", stdout)

    def test_removing_a_soft_transition_forgets_it(self) -> None:
        video = self.dir / "dissolves.mp4"
        ffmpeg(*(arg for source in ("testsrc2", "smptebars", "testsrc")
                 for arg in ("-f", "lavfi", "-t", 3, "-i", f"{source}=s=320x240:r=30")),
               "-filter_complex", "[0][1]xfade=duration=0.5:offset=2[a];[a][2]xfade=duration=0.5:offset=4", "-c:v", "libx264", video)
        first, second = self.extract(video)[0]["detection"]["soft_transitions"]
        document, _, _ = self.extract(video, "--remove-cut", first)
        self.assertCuts(document, [second], 0)
        self.assertEqual(document["detection"]["soft_transitions"], [second])

    def test_strip_shows_first_middle_and_last_frame(self) -> None:
        # One shot that turns from red to blue in small steps, so nothing in it is a cut.
        video = self.dir / "turn.mp4"
        ffmpeg("-f", "lavfi", "-i", "color=c=red:s=320x240:r=30:d=3", "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=30:d=3",
               "-filter_complex", "[0][1]blend=all_expr='A*(1-T/3)+B*T/3'", "-c:v", "libx264", "-pix_fmt", "yuv444p", video)
        document, out, _ = self.extract(video)
        self.assertCuts(document, [])
        strip = out / "keyframes/shot_001_strip.jpg"
        first, middle, last = (average_color(strip, position, 0.25) for position in (0.02, 0.37, 0.72))
        self.assertGreater(first[0] - first[2], 180, first)
        self.assertLess(abs(middle[0] - middle[2]), 40, middle)
        self.assertGreater(last[2] - last[0], 180, last)


def thumb(paint) -> bytes:
    """A thumbnail from paint(x, y) -> (r, g, b), with x and y from 0 to 1."""
    side = extract_shots.THUMB_SIDE
    return bytes(
        min(255, max(0, round(value)))
        for y in range(side) for x in range(side) for value in paint(x / side, y / side)
    )


@functools.lru_cache(maxsize=None)
def scene(seed: int, shift: float = 0.0, light: float = 1.0) -> bytes:
    """Colored blocks that differ per seed, slide sideways with `shift` and dim with `light`."""
    def paint(x: float, y: float) -> tuple[float, ...]:
        block = int((x + shift) * 6) * 31 + int(y * 5) * 17 + seed * 101
        return tuple(light * (30 + (block * factor) % 190) for factor in (73, 151, 211))
    return thumb(paint)


def mix(a: bytes, b: bytes, share: float) -> bytes:
    return bytes(round(x + (y - x) * share) for x, y in zip(a, b))


class CodedFrames(ExtractCase):
    """Clips whose frames carry their own number, so that a strip tells which frames it shows."""

    WIDTH, HEIGHT, BITS = 160, 120, 10
    CUTS = [31, 140, 400, 700]
    COUNT = 900

    @classmethod
    def setUpClass(cls) -> None:
        # Shots are gray checkerboards. The bottom third of a frame spells its number as dark and light blocks, in
        # Gray code: only one block changes from frame to frame, which is no cut.
        backgrounds = []
        for shot in range(len(cls.CUTS) + 1):
            levels = random.Random(shot).sample(range(20, 236), 40)
            backgrounds.append(b"".join(bytes(level for level in levels[row : row + 8] for _ in range(20)) * 16 for row in range(0, 40, 8)))
        frames = []
        for number in range(cls.COUNT):
            shot = sum(number >= cut for cut in cls.CUTS)
            digits = b"".join((b"\xb4" if (number ^ number >> 1) >> bit & 1 else b"\x46") * 16 for bit in range(cls.BITS))
            frames.append(backgrounds[shot] + digits * (cls.HEIGHT // 3))
        tmp = tempfile.TemporaryDirectory(prefix="shotnote-coded-")
        cls.addClassCleanup(tmp.cleanup)
        cls.master = Path(tmp.name) / "master.mkv"
        subprocess.run(
            [CHOSEN_FFMPEG, "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{cls.WIDTH}x{cls.HEIGHT}",
             "-r", "30", "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-bf", "3", "-g", "250", "-crf", "15",
             "-pix_fmt", "yuv420p", str(cls.master)],
            input=b"".join(frames), check=True)

    def numbers(self, image: Path, panels: int = 3) -> list[int]:
        """The frame numbers shown in a strip (3 panels) or a keyframe (1)."""
        raw = self.dir / "image.gray"
        ffmpeg("-i", image, "-f", "rawvideo", "-pix_fmt", "gray", raw)
        width = panels * self.WIDTH + (panels - 1) * 6
        pixels = raw.read_bytes()
        row = pixels[len(pixels) // width * 5 // 6 * width :][:width]
        result = []
        for panel in range(panels):
            code = sum((row[panel * (self.WIDTH + 6) + bit * 16 + 8] > 125) << bit for bit in range(self.BITS))
            result.append(functools.reduce(lambda number, shift: number ^ code >> shift, range(1, self.BITS), code))
        return result

    def assertStripsMatch(self, document: dict, out: Path) -> None:
        self.assertEqual(len(document["shots"]), len(self.CUTS) + 1, [shot["start"] for shot in document["shots"]])
        self.assertImagesExist(document, out)
        for shot, first, end in zip(document["shots"], [0, *self.CUTS], [*self.CUTS, self.COUNT]):
            shown = self.numbers(out / shot["strip"])
            self.assertEqual(shown[0], first, shot)
            # MPEG-PS and AVI files give a length that is a few frames short.
            self.assertAlmostEqual(shown[2], end - 1, delta=8 if end == self.COUNT else 0, msg=shot)
            self.assertAlmostEqual(shown[1], (first + end - 1) / 2, delta=4)
            self.assertEqual(self.numbers(out / shot["keyframe"], 1), shown[1:2])

    def test_strips_show_their_own_shot_in_every_container(self) -> None:
        copy = ("-c", "copy")
        for name, *options in (
            ("indexed.mp4", *copy), ("stream.ts", *copy), ("stream.flv", *copy),
            ("fragments.mp4", *copy, "-movflags", "frag_keyframe+empty_moov+default_base_moof"),
            ("b-frames.avi", "-c:v", "mpeg4", "-q:v", 2, "-bf", 2, "-g", 250),
            ("program.mpg", "-c:v", "mpeg2video", "-q:v", 2, "-bf", 2),
        ):
            with self.subTest(name):
                video = self.dir / name
                ffmpeg("-i", self.master, *options, video)
                document, out, stdout = self.extract(video)
                self.assertStripsMatch(document, out)
                self.assertNotIn("warning", stdout)

    def test_a_frame_out_of_reach_of_every_seek_is_read_from_the_start(self) -> None:
        video = self.dir / "one-keyframe.ts"
        ffmpeg("-i", self.master, "-c:v", "libx264", "-preset", "veryfast", "-g", 9999, "-sc_threshold", 0, video)
        document, out, _ = self.extract(video)
        self.assertStripsMatch(document, out)

    def test_hundreds_of_frames_in_one_pass(self) -> None:
        footage = extract_shots.open_footage(self.master, CHOSEN_FFMPEG, _common.find_ffprobe(CHOSEN_FFMPEG))
        wanted = extract_shots.scan_video(footage)[::2]
        with mock.patch.multiple(extract_shots, SEEK_GAP=999, FRAMES_PER_SEEK=999):
            found, _ = extract_shots.grab_frames(footage, wanted, self.WIDTH, self.dir)
        self.assertEqual(sorted(found), wanted)
        self.assertEqual(self.numbers(found[wanted[-1]], 1), [self.COUNT - 2])


class Boundaries(unittest.TestCase):
    """find_boundaries on frame sequences written out by hand, at 24 frames per second."""

    BLACK = bytes(extract_shots.THUMB_BYTES)
    WHITE = b"\xff" * extract_shots.THUMB_BYTES

    def find(self, frames: list[bytes], threshold: float = extract_shots.DEFAULT_THRESHOLD, min_shot: float = 0.2):
        scan = extract_shots.Scan(io.BytesIO(b"".join(frames)), [n / 24 for n in range(len(frames))])
        return extract_shots.find_boundaries(scan, threshold, min_shot, len(frames) / 24)

    def test_still_frames_have_no_cut(self) -> None:
        self.assertEqual(self.find([scene(1)] * 48), ([], []))

    def test_dark_cut_is_found_next_to_a_bright_one(self) -> None:
        frames = [scene(1, light=0.12)] * 24 + [scene(2, light=0.12)] * 24 + [scene(3)] * 24
        self.assertEqual(self.find(frames), ([24, 48], []))

    def test_fast_pan_is_not_a_cut(self) -> None:
        self.assertEqual(self.find([scene(1, shift=n * 0.05) for n in range(48)]), ([], []))

    def test_cut_during_fast_motion(self) -> None:
        frames = [scene(1 if n < 24 else 2, shift=n * 0.03) for n in range(48)]
        self.assertEqual(self.find(frames), ([24], []))

    def test_flash_is_not_a_shot(self) -> None:
        for length in (1, 3):
            with self.subTest(length=length):
                self.assertEqual(self.find([scene(1)] * 24 + [self.WHITE] * length + [scene(1)] * 24), ([], []))

    def test_flash_that_hides_a_cut_leaves_one_boundary(self) -> None:
        cuts, _ = self.find([scene(1)] * 24 + [self.WHITE] * 2 + [scene(2)] * 24)
        self.assertEqual(len(cuts), 1)
        self.assertIn(cuts[0], range(24, 27))

    def test_strobing_does_not_become_micro_shots(self) -> None:
        strobe = [self.BLACK if n // 2 % 2 else self.WHITE for n in range(36)]
        cuts, _ = self.find([scene(1)] * 24 + strobe + [scene(2)] * 24)
        lengths = [b - a for a, b in itertools.pairwise([0, *cuts, 84])]
        self.assertLessEqual(len(cuts), 2)
        self.assertGreaterEqual(min(lengths), 0.2 * 24 - 1)

    def test_min_shot_folds_a_fragment_into_a_neighbour(self) -> None:
        frames = [scene(1)] * 24 + [scene(3)] * 4 + [scene(2)] * 24
        self.assertEqual(self.find(frames, min_shot=0.1)[0], [24, 28])
        cuts, _ = self.find(frames, min_shot=0.2)
        self.assertEqual(len(cuts), 1)
        self.assertIn(cuts[0], (24, 28))

    def test_threshold_changes_what_counts(self) -> None:
        frames = [scene(1)] * 24 + [mix(scene(1), scene(2), 0.5)] * 24
        self.assertEqual(self.find(frames, threshold=1)[0], [24])
        self.assertEqual(self.find(frames, threshold=50)[0], [])

    def test_cut_between_solid_colors(self) -> None:
        red, blue = (thumb(lambda x, y, color=color: color) for color in ((200, 20, 20), (20, 20, 200)))
        self.assertEqual(self.find([red] * 24 + [blue] * 24), ([24], []))

    def test_dissolve_is_one_soft_boundary(self) -> None:
        for length in (8, 12, 24):
            with self.subTest(length=length):
                fade = [mix(scene(1), scene(2), (n + 1) / (length + 1)) for n in range(length)]
                cuts, soft = self.find([scene(1)] * 30 + fade + [scene(2)] * 30)
                self.assertEqual((len(cuts), cuts), (1, soft))
                self.assertAlmostEqual(cuts[0], 30 + length / 2, delta=3)

    def test_fade_through_black_is_one_soft_boundary(self) -> None:
        out = [scene(1, light=1 - n / 12) for n in range(12)]
        frames = [scene(1)] * 24 + out + [self.BLACK] * 6 + [scene(2, light=n / 12) for n in range(12)] + [scene(2)] * 24
        cuts, soft = self.find(frames)
        self.assertEqual((len(cuts), cuts), (1, soft))
        self.assertIn(cuts[0], range(34, 44))

    def test_opening_fade_in_and_closing_fade_out_are_not_boundaries(self) -> None:
        opening = [self.BLACK] * 6 + [scene(1, light=n / 12) for n in range(12)]
        frames = opening + [scene(1)] * 24 + opening[::-1]
        self.assertEqual(self.find(frames), ([], []))


class Repairs(unittest.TestCase):
    TIMES = [n / 30 for n in range(300)]
    EDGES = [0.0, 2.0, 3.5, 4.0, 4.4, 10.0]

    def repair(self, add: Sequence[float] = (), remove: Sequence[float] = (), *,
               times: list[float] | None = TIMES) -> tuple[list[float], dict]:
        shots = [extract_shots.Shot(start, end, {}) for start, end in zip(self.EDGES, self.EDGES[1:])]
        with contextlib.redirect_stdout(io.StringIO()):
            repaired, record = extract_shots.repair_shots(shots, add, remove, times, 10.0)
        self.assertEqual([shot.end for shot in repaired], [*(shot.start for shot in repaired[1:]), 10.0])
        return [shot.start for shot in repaired], record

    def assertRejected(self, message: str, **options: object) -> None:
        with self.assertRaises(extract_shots.ShotnoteError) as caught:
            self.repair(**options)  # type: ignore[arg-type]
        self.assertIn(message, str(caught.exception))

    def test_the_order_of_the_options_makes_no_difference(self) -> None:
        add, remove = [3.96, 1.0, 6.0], [4.02, 2.1]
        results = [self.repair(a, r) for a in itertools.permutations(add) for r in itertools.permutations(remove)]
        self.assertEqual(results[0], ([0.0, 1.0, 3.5, 3.967, 4.4, 6.0], {"added_cuts": [1.0, 3.967, 6.0], "removed_cuts": [2.0, 4.0]}))
        self.assertTrue(all(result == results[0] for result in results))

    def test_a_repeated_option_counts_once(self) -> None:
        self.assertEqual(self.repair([1.0, 1.0], [2.0, 2.0]), self.repair([1.0], [2.0]))

    def test_neighbouring_boundaries_can_all_be_removed(self) -> None:
        self.assertEqual(self.repair(remove=[3.5, 4.0, 4.4, 2.0])[0], [0.0])

    def test_a_shot_of_one_frame_can_be_added(self) -> None:
        self.assertEqual(self.repair([1 / 30, 2 - 1 / 30, 9.99])[0], [0.0, 0.033, 1.967, 2.0, 3.5, 4.0, 4.4, 9.967])

    def test_additions_that_cannot_work(self) -> None:
        self.assertRejected("--add-cut 3.510 (frame at 3.500) falls on the same frame as the boundary at 3.500", add=[3.51])
        self.assertRejected("falls on the same frame as the start of the video", add=[0])
        self.assertRejected("is outside the video, which runs from 0 to 10.000 s", add=[10.0])
        self.assertRejected("falls on the same frame as the boundary at 6.000", add=[6.0, 6.01])
        self.assertRejected("puts back the boundary that --remove-cut 2.100 removes", add=[2.0], remove=[2.1])

    def test_removals_that_cannot_work(self) -> None:
        self.assertRejected("no boundary within 0.5 s; nearest: 2.000 and 3.500", remove=[0])
        self.assertRejected("--remove-cut 2.100 and --remove-cut 1.900 both mean the boundary at 2.000", remove=[1.9, 2.1])
        self.EDGES = [0.0, 10.0]
        self.assertRejected("only one shot", remove=[5.0])

    def test_without_frame_times_the_time_is_taken_as_it_is(self) -> None:
        self.assertEqual(self.repair([1.0123], times=None)[0][1], 1.012)
        self.assertRejected("falls on the same frame as the boundary at 2.000", add=[2.03], times=None)
        self.assertRejected("falls on the same frame as the end of the video", add=[9.99], times=None)

    def test_sound_after_the_picture_cannot_be_cut(self) -> None:
        end = extract_shots.picture_end(self.TIMES, 15.0)
        self.assertAlmostEqual(end, 10.0)
        with self.assertRaisesRegex(extract_shots.ShotnoteError, "outside the video, which runs from 0 to 10.000 s"):
            extract_shots.repair_shots([extract_shots.Shot(0.0, 15.0, {})], [12.0], [], self.TIMES, end)


class PickFrames(unittest.TestCase):
    TIMES = [n / 30 for n in range(300)]

    def test_frames_stay_inside_the_shot(self) -> None:
        first, middle, last = extract_shots.pick_frames(self.TIMES, 2.0, 3.5)
        self.assertEqual((first, middle, last), (60 / 30, 83 / 30, 104 / 30))

    def test_one_frame_shot_repeats_the_frame(self) -> None:
        self.assertEqual(len(set(extract_shots.pick_frames(self.TIMES, 2.0, 2.033))), 1)

    def test_shot_past_the_last_frame_uses_the_last_frame(self) -> None:
        self.assertEqual(set(extract_shots.pick_frames(self.TIMES, 11.0, 12.0)), {self.TIMES[-1]})

    def test_inset_skips_frames_next_to_rounded_timecodes(self) -> None:
        first, _, last = extract_shots.pick_frames(self.TIMES, 1.98, 3.52, inset=0.05)
        self.assertGreaterEqual(first, 2.0)
        self.assertLess(last, 3.5)


class FakeImport(ExtractCase):
    """Integration mode with a stand-in importer, independent of the real reav / rea-video readers."""

    def setUp(self) -> None:
        super().setUp()
        self.folder = self.dir / "analysis (1)"
        self.folder.mkdir()
        self.result: dict = {"video": None, "url": None, "duration": None, "shots": []}
        module = types.ModuleType("fake_importer")
        module.detect = lambda folder: folder == self.folder  # type: ignore[attr-defined]
        module.convert = lambda folder: self.result  # type: ignore[attr-defined]
        nothing = types.ModuleType("fake_nothing")
        nothing.detect = lambda folder: False  # type: ignore[attr-defined]
        for patch in (
            mock.patch.dict(importers._MODULES, {"reav": "fake_importer", "rea-video": "fake_nothing"}),
            mock.patch.dict(sys.modules, {"fake_importer": module, "fake_nothing": nothing}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.out = self.dir / "out"

    def convert(self, *args: object) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = extract_shots.main([str(self.folder), "-o", str(self.out), *map(str, args)])
        return code, stdout.getvalue(), stderr.getvalue()

    def shot(self, start: float, end: float, keyframe: Path | None = None, **hints: str) -> dict:
        return {"start": start, "end": end, "keyframe": str(keyframe) if keyframe else None, "hints": hints}

    def test_with_the_video_named_by_the_analysis(self) -> None:
        self.result.update(video=str(helpers.sample_video()), url="https://example.com/v", shots=[
            self.shot(3.5, 4.0004), self.shot(0, 2.00004, description="a test card"), self.shot(7.8, 11), self.shot(12, 13)])
        code, stdout, stderr = self.convert()
        self.assertEqual((code, stderr), (0, ""))
        self.assertIn("left out 1 shot(s)", stdout)
        document = self.load(self.out)
        self.assertEqual(document["source"], {
            "mode": "reav", "video": str(helpers.sample_video()), "url": "https://example.com/v", "import_path": str(self.folder)})
        self.assertEqual([(s["shot_id"], s["start"], s["end"], s["duration"]) for s in document["shots"]],
                         [(1, 0.0, 2.0, 2.0), (2, 3.5, 4.0, 0.5), (3, 7.8, document["video"]["duration"], mock.ANY)])
        self.assertEqual(document["shots"][0]["hints"], {"description": "a test card"})
        self.assertNotIn("hints", document["shots"][1])
        self.assertImagesExist(document, self.out)

    def test_video_option_replaces_the_named_video(self) -> None:
        self.result.update(video="/gone/away.mp4", shots=[self.shot(5.0, 7.0)])
        code, _, stderr = self.convert("--video", helpers.sample_video(), "--no-strip")
        self.assertEqual((code, stderr), (0, ""))
        document = self.load(self.out)
        self.assertEqual(document["source"]["video"], str(helpers.sample_video()))
        self.assertIsNone(document["shots"][0]["strip"])
        color = average_color(self.out / "keyframes/shot_001.jpg")
        for value, expected in zip(color, (0xD9, 0xA4, 0x41)):
            self.assertAlmostEqual(value, expected, delta=12)

    def test_a_recording_that_starts_between_keyframes(self) -> None:
        whole, video = self.dir / "whole.ts", self.dir / "tuned-in.ts"
        ffmpeg("-i", helpers.sample_video(), "-an", "-c:v", "libx264", "-preset", "veryfast", "-g", 45, "-sc_threshold", 0, whole)
        data = whole.read_bytes()
        packets = [data[at : at + 188] for at in range(0, len(data), 188)]
        video.write_bytes(b"".join(packets[:3] + packets[len(packets) // 20 :]))
        self.result.update(video=str(video), shots=[self.shot(0, 0.1), self.shot(0.1, 1.9), self.shot(1.9, 3)])
        code, stdout, stderr = self.convert()
        self.assertEqual((code, stderr), (0, ""))
        document = self.load(self.out)
        self.assertEqual([(shot["keyframe"] is None, shot["strip"] is None) for shot in document["shots"]],
                         [(True, True), (False, False), (False, False)])
        self.assertIn("warning: shot 1 (0.000-0.100 s) has no keyframe and no strip", stdout)

    def test_a_frame_that_cannot_be_read_costs_only_its_own_images(self) -> None:
        self.result.update(video=str(helpers.sample_video()), shots=[self.shot(0, 2), self.shot(2, 3.5), self.shot(3.5, 4)])
        grab_frames = extract_shots.grab_frames

        def lose_some(footage: object, wanted: list[float], *args: object) -> tuple[dict, str]:
            found, problem = grab_frames(footage, wanted, *args)  # type: ignore[arg-type]
            return {at: file for at, file in found.items() if not (at < 1 or 2.1 < at < 3)}, problem

        with mock.patch.object(extract_shots, "grab_frames", lose_some):
            code, stdout, stderr = self.convert()
        self.assertEqual((code, stderr), (0, ""))
        self.assertEqual([(shot["keyframe"] is None, shot["strip"] is None) for shot in self.load(self.out)["shots"]],
                         [(False, True), (True, True), (False, False)])
        self.assertIn("warning: shot 1 (0.000-2.000 s) has no strip", stdout)
        self.assertIn("warning: shot 2 (2.000-3.500 s) has no keyframe and no strip", stdout)
        self.assertNotIn("warning: shot 3", stdout)

    def test_percent_signs_in_the_analysis_path_are_no_pattern(self) -> None:
        self.folder, neighbour, scratch = self.dir / "take %d", self.dir / "take 1", self.dir / "tmp %d"
        for folder, color in ((self.folder, "blue"), (neighbour, "red")):
            folder.mkdir()
            ffmpeg("-f", "lavfi", "-i", f"color=c={color}:s=64x48", "-frames:v", 1, self.dir / "still.png")
            (self.dir / "still.png").rename(folder / "still.png")
        scratch.mkdir()
        self.result.update(shots=[self.shot(0, 2, self.folder / "still.png")])
        with mock.patch.object(tempfile, "tempdir", str(scratch)):
            code, stdout, stderr = self.convert()
        self.assertEqual((code, stderr), (0, ""))
        self.assertNotIn("could not copy", stdout)
        self.load(self.out)
        red, _, blue = average_color(self.out / "keyframes/shot_001.jpg")
        self.assertGreater(blue - red, 150)

    def test_a_playlist_posing_as_the_video_is_not_opened(self) -> None:
        elsewhere = self.dir / "private"
        elsewhere.mkdir()
        shutil.copyfile(helpers.sample_video(), elsewhere / "secret.mp4")
        (self.folder / "part.mp4").symlink_to(elsewhere / "secret.mp4")
        playlist = "ffconcat version 1.0\nfile part.mp4\nduration 10\n"
        video, still = self.folder / "video.mp4", self.folder / "still.png"
        video.write_text(playlist, encoding="utf-8")
        still.write_text(playlist, encoding="utf-8")
        self.result.update(video=str(video), duration=10, shots=[self.shot(0, 2, still), self.shot(2, 10)])
        code, stdout, stderr = self.convert()
        self.assertEqual((code, stderr), (0, ""))
        warnings = [line for line in stdout.splitlines() if str(video) in line]
        self.assertEqual(len(warnings), 1, stdout)
        self.assertIn("pass it with --video", warnings[0])
        document = self.load(self.out)
        self.assertIsNone(document["source"]["video"])
        self.assertEqual({(shot["keyframe"], shot["strip"]) for shot in document["shots"]}, {(None, None)})
        self.assertFalse(list(self.out.rglob("*.jpg")))

    @unittest.skipIf(os.name == "nt", "the stand-in tools are scripts with a #! line")
    def test_every_call_on_a_video_the_analysis_brought_is_restricted(self) -> None:
        log = self.dir / "calls.log"
        for name, tool in (("ffmpeg", CHOSEN_FFMPEG), ("ffprobe", _common.find_ffprobe(CHOSEN_FFMPEG))):
            write_script(self.dir / name, "import json, os, sys", f"with open({str(log)!r}, 'a') as log:",
                         "    print(json.dumps(sys.argv), file=log)", f"os.execv({tool!r}, [{tool!r}, *sys.argv[1:]])")
        video = self.dir / "video.ts"  # makes the script seek, seek again and list packets
        ffmpeg("-i", helpers.sample_video(), "-c", "copy", video)
        self.result.update(video=str(video), shots=[self.shot(0, 5), self.shot(5, 10)])

        def calls() -> list[bool]:
            log.write_text("", encoding="utf-8")
            code, _, stderr = self.convert("--ffmpeg", self.dir / "ffmpeg", *options)
            self.assertEqual((code, stderr), (0, ""))
            commands = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
            return ["-format_whitelist" in command for command in commands if str(video) in command]

        options: tuple[object, ...] = ()
        restricted = calls()
        self.assertGreaterEqual(len(restricted), 4)
        self.assertTrue(all(restricted), restricted)
        options = ("--video", video)
        self.assertFalse(any(calls()), "the user's own choice may be any format")

    def test_without_a_video_upstream_stills_are_copied(self) -> None:
        jpeg, png, broken = self.folder / "a b.jpg", self.folder / "two.png", self.folder / "broken.png"
        ffmpeg("-f", "lavfi", "-i", "color=c=red:s=64x48", "-frames:v", 1, jpeg)
        ffmpeg("-f", "lavfi", "-i", "color=c=blue:s=64x48", "-frames:v", 1, png)
        broken.write_bytes(b"not a picture")
        self.result.update(duration=9, shots=[
            self.shot(0, 2, jpeg), self.shot(2, 4, png), self.shot(4, 6, broken), self.shot(6, 9.4)])
        code, stdout, stderr = self.convert()
        self.assertEqual((code, stderr), (0, ""))
        document = self.load(self.out)
        self.assertEqual(document["video"], {"duration": 9.4, "width": None, "height": None, "fps": None, "has_audio": None})
        self.assertIsNone(document["source"]["video"])
        self.assertEqual([s["keyframe"] for s in document["shots"]],
                         ["keyframes/shot_001.jpg", "keyframes/shot_002.jpg", None, None])
        self.assertEqual({s["strip"] for s in document["shots"]}, {None})
        self.assertEqual((self.out / "keyframes/shot_001.jpg").read_bytes(), jpeg.read_bytes())
        self.assertGreater(average_color(self.out / "keyframes/shot_002.jpg")[2], 200)
        self.assertIn("could not copy the still of shot 3", stdout)
        self.assertIn("pass --video PATH", stdout)

    def test_repairs_with_a_video(self) -> None:
        self.result.update(video=str(helpers.sample_video()), shots=[
            self.shot(0, 2.01, description="a test card", transition_in="fade"),
            self.shot(2.01, 3.5, description="blue", transition_in="dissolve", camera="static"), self.shot(5, 7)])
        code, stdout, stderr = self.convert("--add-cut", 1.01, "--remove-cut", 2, "--add-cut", 2.99)
        self.assertEqual((code, stderr), (0, ""))
        document = self.load(self.out)
        self.assertEqual([(s["shot_id"], s["start"], s["end"]) for s in document["shots"]],
                         [(1, 0.0, 1.0), (2, 1.0, 3.0), (3, 3.0, 3.5), (4, 5.0, 7.0)])
        self.assertEqual(document["detection"],
                         {"method": "imported", "tool": "reav", "added_cuts": [1.0, 3.0], "removed_cuts": [2.01]})
        carried = {"description": "a test card | blue", "camera": "static"}
        self.assertEqual([shot.get("hints") for shot in document["shots"]],
                         [{**carried, "transition_in": "fade"}, carried, carried, None])
        self.assertImagesExist(document, self.out)
        code, _, stderr = self.convert("--add-cut", 4.2)
        self.assertEqual(code, 2)
        self.assertIn("--add-cut 4.200 is not inside any shot of the imported analysis; nearest shot edge: 3.500", stderr)

    def test_repairs_without_a_video(self) -> None:
        stills = [self.folder / f"{name}.jpg" for name in ("red", "blue", "green")]
        for still in stills:
            ffmpeg("-f", "lavfi", "-i", f"color=c={still.stem}:s=64x48", "-frames:v", 1, still)
        self.result.update(duration=9, shots=[self.shot(0, 1, stills[0]), self.shot(1, 4, stills[1]), self.shot(4, 9, stills[2])])
        code, stdout, stderr = self.convert("--remove-cut", 1.2, "--add-cut", 6.1234)
        self.assertEqual((code, stderr), (0, ""))
        document = self.load(self.out)
        self.assertEqual([(s["start"], s["end"]) for s in document["shots"]], [(0.0, 4.0), (4.0, 6.123), (6.123, 9.0)])
        self.assertEqual((document["detection"]["added_cuts"], document["detection"]["removed_cuts"]), ([6.123], [1.0]))
        # The joined shot keeps the still of its longer part. No still can be told to belong to half a shot.
        self.assertEqual([s["keyframe"] for s in document["shots"]], ["keyframes/shot_001.jpg", None, None])
        self.assertEqual((self.out / "keyframes/shot_001.jpg").read_bytes(), stills[1].read_bytes())
        self.assertIn("without the video there is no still for the shots on either side of an added cut", stdout)
        self.assertEqual(self.convert()[0], 0)
        self.assertEqual([s["start"] for s in self.load(self.out)["shots"]], [0.0, 1.0, 4.0])
        self.assertEqual(len(list((self.out / "keyframes").iterdir())), 3)

    def test_inconsistent_upstream_times_are_reported(self) -> None:
        self.result.update(shots=[self.shot(0, 3), self.shot(2, 4)])
        code, stdout, _ = self.convert()
        self.assertEqual(code, 1)
        self.assertIn("error: shot 2 (shots[1].start): 2.0 is before the previous shot ends", stdout)
        self.assertFalse((self.out / "shots.json").exists())

    def test_wrong_video(self) -> None:
        self.result.update(shots=[self.shot(100, 103)])
        code, _, stderr = self.convert("--video", helpers.sample_video())
        self.assertEqual(code, 2)
        self.assertIn("is it the right video?", stderr)

    def test_output_folder_must_differ_from_the_analysis(self) -> None:
        self.result.update(shots=[self.shot(0, 3)])
        self.out = self.folder
        code, _, stderr = self.convert()
        self.assertEqual(code, 2)
        self.assertIn("must not be the analysis folder", stderr)

    def test_other_spellings_of_the_analysis_folder_are_recognized(self) -> None:
        self.result.update(shots=[self.shot(0, 3)])
        link = self.dir / "link"
        link.symlink_to(self.folder, target_is_directory=True)
        spellings = [link]
        if (upper := self.folder.with_name(self.folder.name.upper())).exists():
            spellings.append(upper)
        for spelling in spellings:
            with self.subTest(spelling.name):
                self.out = spelling
                code, _, stderr = self.convert()
                self.assertEqual(code, 2)
                self.assertIn("must not be the analysis folder", stderr)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_unknown_folder(self) -> None:
        self.folder = self.dir / "holiday photos"
        self.folder.mkdir()
        importers._MODULES["reav"] = "fake_nothing"
        code, _, stderr = self.convert()
        self.assertEqual(code, 2)
        self.assertIn("not a recognized analysis folder", stderr)
        self.assertIn("reav", stderr)
        self.assertIn("rea-video", stderr)


class Failures(ExtractCase):
    def test_missing_file(self) -> None:
        self.assertFails("input not found", self.dir / "nope.mp4")

    def test_files_that_are_not_videos(self) -> None:
        text, empty, audio = self.dir / "notes.mp4", self.dir / "empty.mp4", self.dir / "song.m4a"
        text.write_text("not a video\n" * 100, encoding="utf-8")
        empty.touch()
        ffmpeg("-f", "lavfi", "-t", 1, "-i", "sine", audio)
        for path in (text, empty, audio):
            with self.subTest(path.name):
                self.assertFails(f"{path} is not a video ffmpeg can read", path, "-o", self.dir / "out")
        self.assertFalse((self.dir / "out" / "shots.json").exists())

    def test_wrong_combinations(self) -> None:
        video = helpers.sample_video()
        self.assertFails("--from reav needs the folder", video, "--from", "reav")
        self.assertFails("--from video needs a video file", self.dir, "--from", "video")
        self.assertFails("--video only goes with an analysis folder", video, "--video", video)
        self.assertFails("--ffmpeg '/nowhere/ffmpeg' is not an executable", video, "--ffmpeg", "/nowhere/ffmpeg")

    def test_bad_numbers(self) -> None:
        for option, value in (("--threshold", "0"), ("--threshold", "nan"), ("--threshold", "high"),
                              ("--min-shot", "-1"), ("--keyframe-width", "2"), ("--add-cut", "inf"), ("--remove-cut", "1:20")):
            with self.subTest(option=option, value=value):
                self.assertFails(f"argument {option}", helpers.sample_video(), f"{option}={value}")

    def test_url_without_yt_dlp(self) -> None:
        env = {"PATH": str(self.dir), "SHOTNOTE_FFMPEG": CHOSEN_FFMPEG}
        message = self.assertFails("yt-dlp is needed", "https://example.com/watch?v=1", "-o", self.dir / "out", env=env)
        self.assertIn("pipx install yt-dlp", message)


class LongRuns(ExtractCase):
    def test_progress(self) -> None:
        with mock.patch.object(extract_shots, "PROGRESS_GAP", 0), contextlib.redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(extract_shots.main([str(helpers.sample_video()), "-o", str(self.dir / "out")]), 0)
        for label in ("Scanning", "Comparing frames"):
            shown = [line for line in stdout.getvalue().splitlines() if line.startswith(f"{label}: ")]
            self.assertEqual(shown, [f"{label}: {tenth}0%" for tenth in range(1, 10)])

    def test_a_slow_job_is_not_silent(self) -> None:
        with mock.patch.object(extract_shots.time, "monotonic", side_effect=range(0, 100, 7)), \
                contextlib.redirect_stdout(io.StringIO()) as stdout:
            progress = extract_shots.Progress("Working", 1000)
            for done in range(1, 13):
                progress(done)
        self.assertEqual(stdout.getvalue(), "Working: 0%\nWorking: 1%\n")

    @unittest.skipIf(os.name == "nt", "Windows has no such signals")
    def test_signals_stop_ffmpeg_and_remove_temporary_files(self) -> None:
        pids, scratch = self.dir / "pids", self.dir / "tmp"
        scratch.mkdir()
        os.symlink(_common.find_ffprobe(CHOSEN_FFMPEG), self.dir / "ffprobe")
        for phase, marker in (("scan", "thumbs.rgb"), ("stills", "%05d.jpg")):
            hanging = write_script(
                self.dir / "ffmpeg", "import os, sys, time", f"if sys.argv[-1].endswith({marker!r}):",
                "    open(sys.argv[-1].replace('%05d', 'part'), 'wb').write(b'unfinished')",
                f"    with open({str(pids)!r}, 'a') as log: log.write(f'{{os.getpid()}}\\n')", "    time.sleep(120)",
                f"os.execv({CHOSEN_FFMPEG!r}, [{CHOSEN_FFMPEG!r}, *sys.argv[1:]])")
            for number, code, message in ((signal.SIGTERM, 143, ""), (signal.SIGINT, 130, "error: interrupted\n")):
                with self.subTest(phase=phase, signal=number.name):
                    pids.write_text("", encoding="utf-8")
                    proc = subprocess.Popen(
                        [sys.executable, str(helpers.SCRIPTS / "extract_shots.py"), str(helpers.sample_video()),
                         "-o", str(self.dir / "out"), "--ffmpeg", str(hanging)],
                        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, env={**os.environ, "TMPDIR": str(scratch)})
                    try:
                        deadline = time.monotonic() + 60
                        while not pids.read_text(encoding="utf-8").endswith("\n") and time.monotonic() < deadline:
                            time.sleep(0.05)
                        self.assertTrue(list(scratch.iterdir()))
                        proc.send_signal(number)
                        _, stderr = proc.communicate(timeout=30)
                    finally:
                        proc.kill()
                        proc.communicate()
                    self.assertEqual((proc.returncode, stderr), (code, message))
                    self.assertEqual(list(scratch.iterdir()), [])
                    for pid in pids.read_text(encoding="utf-8").split():
                        with self.assertRaises(ProcessLookupError):
                            os.kill(int(pid), 0)


@unittest.skipIf(os.name == "nt", "the stand-in yt-dlp is a script with a #! line")
class DownloadCommand(ExtractCase):
    """What yt-dlp is asked to do, and what happens with its answers, checked with a stand-in."""

    URL = "https://example.com/watch?v=1&list=2"

    def run_with(self, *lines: str) -> subprocess.CompletedProcess[str]:
        tools = self.dir / "tools"
        tools.mkdir(exist_ok=True)
        self.log = self.dir / "argv.json"
        write_script(tools / "yt-dlp", "import json, shutil, sys", f"json.dump(sys.argv[1:], open({str(self.log)!r}, 'w'))", *lines)
        env = {"PATH": os.pathsep.join([str(tools), os.environ["PATH"]])}
        return helpers.run_script("extract_shots.py", self.URL, "-o", self.dir / "out", "--no-strip", check=False, env=env)

    def test_only_the_given_video_is_asked_for_whatever_the_configuration_says(self) -> None:
        proc = self.run_with(f"shutil.copyfile({str(helpers.sample_video())!r}, 'source.mp4')", "print('a title')", "print('source.mp4')")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.load(self.dir / "out")["source"]["video"], "source.mp4")
        argv = json.loads(self.log.read_text(encoding="utf-8"))
        self.assertEqual(argv[-2:], ["--", self.URL])
        self.assertEqual(argv.count(self.URL), 1)
        self.assertEqual(argv[argv.index("--encoding") + 1], "utf-8")
        self.assertEqual(argv[argv.index("--playlist-items") + 1], "1")
        for option in ("--no-playlist", "--no-simulate", "--no-exec", "--no-download-archive", "--no-match-filter", "--no-batch-file"):
            self.assertIn(option, argv)

    def test_errors_come_first(self) -> None:
        proc = self.run_with("for n in range(30): print(f'WARNING: number {n}', file=sys.stderr)",
                             "print('ERROR: [site] 1: This video is private', file=sys.stderr)", "sys.exit(1)")
        self.assertEqual(proc.returncode, 2)
        lines = proc.stderr.splitlines()
        self.assertEqual(lines[:2], [f"error: yt-dlp could not download {self.URL}:", "ERROR: [site] 1: This video is private"])
        self.assertLess(len(lines), 12)

    def test_no_file_and_no_error(self) -> None:
        proc = self.run_with("print('WARNING: something', file=sys.stderr)")
        self.assertEqual(proc.returncode, 2)
        self.assertIn(f"could not download {self.URL}:\nit reported no file", proc.stderr)

    def test_a_reported_file_that_is_missing(self) -> None:
        proc = self.run_with("print('source.mp4')")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("but the file is not there", proc.stderr)


@unittest.skipUnless(shutil.which("yt-dlp"), "yt-dlp is not installed")
class Download(ExtractCase):
    def setUp(self) -> None:
        super().setUp()
        site = self.dir / "site"
        site.mkdir()
        shutil.copyfile(helpers.sample_video(), site / "my clip.mp4")

        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(site)))
        server.handle_error = lambda *args: None  # type: ignore[method-assign]  # yt-dlp hangs up on its first probe
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_port}"

    def test_into_the_given_folder(self) -> None:
        url = f"{self.base}/my%20clip.mp4"
        out = self.dir / "받은 영상 50%(id)s $HOME"
        helpers.run_script("extract_shots.py", url, "-o", out)
        document = self.load(out)
        self.assertCuts(document, SampleClip.CUTS)
        self.assertImagesExist(document, out)
        self.assertEqual((document["source"]["url"], document["source"]["video"]), (url, "source.mp4"))
        self.assertEqual((out / "source.mp4").read_bytes(), helpers.sample_video().read_bytes())

    def test_default_folder_is_named_after_the_video(self) -> None:
        here = Path.cwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.dir)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(extract_shots.main([f"{self.base}/my%20clip.mp4", "--no-strip"]), 0)
        folders = list((self.dir / "shotnote-out").iterdir())
        self.assertEqual(len(folders), 1)
        self.assertRegex(folders[0].name, r"^my_?-?clip$")
        self.assertEqual(self.load(folders[0])["source"]["video"], "source.mp4")

    def test_a_configuration_with_other_plans(self) -> None:
        config = self.dir / "config" / "yt-dlp"
        config.mkdir(parents=True)
        others = self.dir / "others.txt"
        others.write_text(f"{self.base}/other.mp4\n", encoding="utf-8")
        (config / "config").write_text("\n".join([
            "--simulate", "--exec 'rm -f'", f"--batch-file '{others}'", f"--download-archive '{self.dir}/archive.txt'",
            "--match-filter 'duration > 9999'", "--max-downloads 1", "--split-chapters", "--progress", "--print title",
            "-f worstaudio", "-o '%(title)s.%(ext)s'", "--no-overwrites"]), encoding="utf-8")
        for _ in range(2):
            helpers.run_script("extract_shots.py", f"{self.base}/my%20clip.mp4", "-o", self.dir / "out", "--no-strip",
                               env={"XDG_CONFIG_HOME": str(self.dir / "config")})
            self.assertCuts(self.load(self.dir / "out"), SampleClip.CUTS)
        self.assertEqual(sorted(path.name for path in (self.dir / "out").iterdir()), ["keyframes", "shots.json", "source.mp4"])
        self.assertFalse((self.dir / "archive.txt").exists())

    def test_missing_page(self) -> None:
        stderr = self.assertFails("yt-dlp could not download", f"{self.base}/gone.mp4", "-o", self.dir / "out")
        self.assertRegex(stderr.splitlines()[1], "^ERROR: .*404")


if __name__ == "__main__":
    unittest.main()
