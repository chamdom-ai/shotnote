"""render_overlay.py: real renders of tiny clips, checked frame by frame, plus the timing arithmetic.

The clips have a flat background with a moving picture in the middle, and are encoded losslessly
(--crf 0). A change in the HUD area can then only be the HUD, and the middle must match the source
bit for bit.
"""

from __future__ import annotations

import array
import bisect
import contextlib
import dataclasses
import functools
import io
import itertools
import json
import os
import random
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from fractions import Fraction
from pathlib import Path
from unittest import mock

import helpers

import _common
import extract_shots
import fonts
import hud_ass
import hud_png
import render_overlay
from hud import build_cards, make_style

FPS = 30
WIDTH, HEIGHT = 320, 180
MIDDLE = "crop=160:40:80:70"  # between the bars of a 320x180 frame
SHOTS = ((0, 30), (30, 75), (75, 84), (96, 120))  # frames; nothing is annotated over 84-96
HOLD = 15  # frames; --freeze-duration 0.5
RATE = 8000  # samples per second for looking at sound

HOSTILE_TEXTS = (
    r"{\pos(160,90)}옮기기 {\an5\fs80}크게 \N\N\N\N줄바꿈",
    r"100% 'quoted' \"double\", a:b; [v] $HOME `x` \h \n",
    r"{\p1}m 0 0 l 320 0 320 180 0 180{\p0} 도형",
    r"끝 \ { } {{ }} \{ \} \\ %d %{pts}",
)
WINDOWS = sys.platform == "win32"  # its file names cannot hold " or :
HOSTILE_NAME = "we ird 'q' (1), [x]; %d 한글" if WINDOWS else "we ird 'q\" (1), [x]; %d 한글"


def ffmpeg(*args: object) -> subprocess.CompletedProcess[str]:
    return _common.run([_common.find_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", *map(str, args)])


def annotate(path: Path, spans, language: str = "en", texts=("A plain sentence.",)) -> Path:
    shots = [
        {
            "shot_id": number,
            "start": round(float(start), 3),
            "end": round(float(end), 3),
            "tags": ["Low Angle", "Hard Cut"],
            "explanation": texts[(number - 1) % len(texts)],
            "prompt_keywords": f"shot {number}, 35mm",
        }
        for number, (start, end) in enumerate(spans, start=1)
    ]
    path.write_text(json.dumps({"schema_version": 1, "language": language, "shots": shots}), encoding="utf-8")
    return path


@functools.lru_cache(maxsize=None)
def clip(rate: str = "30", frames: int = 120, sound: bool = True) -> Path:
    """Flat grey with a moving picture in the middle; a hum with a loud beep at 1.5 s and 2.6 s."""
    path = helpers.session_dir() / f"overlay_{rate.replace('/', '_')}_{frames}_{sound}.mp4"
    seconds = float(frames / Fraction(rate))
    hum = "0.05*sin(2*PI*220*t)+0.8*sin(2*PI*880*t)*(between(t,1.5,1.6)+between(t,2.6,2.7))"
    ffmpeg(
        "-f", "lavfi", "-i", f"color=c=0x808080:s={WIDTH}x{HEIGHT}:r={rate}",
        "-f", "lavfi", "-i", f"testsrc2=s=160x40:r={rate}",
        *(["-f", "lavfi", "-t", f"{seconds:.6f}", "-i", f"aevalsrc='{hum}':s=48000"] if sound else []),
        "-filter_complex", "[0][1]overlay=80:70,format=yuv420p[v]", "-map", "[v]", "-frames:v", frames,
        *(["-map", "2:a", "-c:a", "aac"] if sound else []),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "0", path,
    )
    return path


def frame_hashes(video: Path, filters: str = "null") -> list[str]:
    out = ffmpeg("-i", video, "-an", "-vf", filters, "-fps_mode", "passthrough", "-f", "framemd5", "-").stdout
    return [line.rsplit(",", 1)[1].strip() for line in out.splitlines() if not line.startswith("#")]


def hud_changes(video: Path) -> list[int]:
    """Frames on which anything outside the moving middle differs from the frame before."""
    hashes = frame_hashes(video, "drawbox=80:70:160:40:black:fill")
    return [n for n in range(1, len(hashes)) if hashes[n] != hashes[n - 1]]


def loudness(video: Path) -> list[float]:
    """Mean level of every 10 ms of the sound track."""
    raw = subprocess.run(
        [_common.find_ffmpeg(), "-v", "error", "-nostdin", "-i", str(video), "-vn", "-ac", "1",
         "-ar", str(RATE), "-f", "s16le", "-"], capture_output=True, check=True,
    ).stdout
    samples = array.array("h", raw)
    step = RATE // 100
    return [sum(map(abs, samples[n : n + step])) / step / 32768 for n in range(0, len(samples) - step + 1, step)]


def beeps(levels: list[float]) -> list[float]:
    """Start times of the loud parts."""
    return [n / 100 for n in range(1, len(levels)) if levels[n] > 0.2 >= levels[n - 1]]


def stream_md5(video: Path, stream: str) -> str:
    return ffmpeg("-i", video, "-map", stream, "-c", "copy", "-f", "md5", "-").stdout


def stand_in_ffmpeg(folder: Path, cases: str) -> Path:
    """The real ffmpeg, except for the command lines that match the shell `case` branches given."""
    real = _common.find_ffmpeg()
    script = folder / "ffmpeg"
    script.write_text(
        f"#!/bin/sh\nreal='{real}'\ncase \" $* \" in\n{cases}\n  *) exec \"$real\" \"$@\" ;;\nesac\n", encoding="utf-8"
    )
    script.chmod(0o755)
    (folder / "ffprobe").symlink_to(_common.find_ffprobe(real))
    return script


def filtered_ffmpeg(folder: Path, hidden: str) -> Path:
    """The real ffmpeg, except that its -filters and -encoders listings lack the name `hidden`."""
    return stand_in_ffmpeg(folder, f"  *' -filters '*|*' -encoders '*) \"$real\" \"$@\" | grep -v ' {hidden} ' ;;")


def render_here(*args: object) -> tuple[int, str, str]:
    """render_overlay.main in this process, so that tests can patch it: (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = render_overlay.main([str(arg) for arg in args])
    return code, out.getvalue(), err.getvalue()


def pixel(video: Path, matrix: str, x: int = 2, y: int = 2) -> tuple[int, ...]:
    """The colour of one pixel of the first frame, for a player that assumes `matrix`."""
    raw = subprocess.run(
        [_common.find_ffmpeg(), "-v", "error", "-nostdin", "-i", str(video), "-frames:v", "1", "-vf",
         f"setparams=colorspace=bt709,scale=in_color_matrix={matrix},format=rgb24,crop=1:1:{x}:{y}", "-f", "rawvideo", "-"],
        capture_output=True, check=True,
    ).stdout
    return tuple(raw)


def luma(video: Path, crop: str) -> bytes:
    """The untouched Y values of a part of the first frame."""
    return subprocess.run(
        [_common.find_ffmpeg(), "-v", "error", "-nostdin", "-i", str(video), "-frames:v", "1",
         "-vf", f"extractplanes=y,crop={crop}", "-f", "rawvideo", "-"], capture_output=True, check=True,
    ).stdout


def renamed_font(path: Path, index: int, family: str) -> bytes:
    """One face of a font file as a file of its own, under another family name."""
    with open(path, "rb") as handle:
        tables = fonts._table_directory(handle, fonts._face_offsets(handle)[index])
        contents = {tag: fonts._read_at(handle, *place) for tag, place in tables.items()}
    raw = family.encode("utf-16-be")
    records = b"".join(struct.pack(">6H", 3, 1, 0x409, name_id, len(raw), 0) for name_id in (1, 4, 6))
    contents[b"name"] = struct.pack(">HHH", 0, 3, 6 + len(records)) + records + raw
    directory, body = b"", b""
    for tag, data in sorted(contents.items()):
        directory += struct.pack(">4sLLL", tag, 0, 12 + 16 * len(contents) + len(body), len(data))
        body += data + b"\0" * (-len(data) % 4)
    kind = b"OTTO" if b"CFF " in contents else b"\x00\x01\x00\x00"
    return kind + struct.pack(">HHHH", len(contents), 0, 0, 0) + directory + body


class TempCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)


# --- every renderer, both modes -----------------------------------------------------------


class RendererCases:
    renderer: str

    @classmethod
    def setUpClass(cls):
        available = hud_png.available_backends() + (["ass"] if helpers.libass_ffmpeg() else [])
        if cls.renderer not in available:
            raise unittest.SkipTest(f"the {cls.renderer} renderer is not available here")
        # One render per mode serves many tests; hostile names and texts come along for free.
        cls.folder = helpers.session_dir() / cls.renderer / HOSTILE_NAME
        shutil.rmtree(cls.folder, ignore_errors=True)
        cls.folder.mkdir(parents=True)
        cls.source = cls.folder / ("in put.mp4" if WINDOWS else "in: put.mp4")
        shutil.copyfile(clip(), cls.source)
        cls.font = fonts.resolve_font(None, "".join(HOSTILE_TEXTS), "ko")
        cls.font_file = cls.folder / f"my font{cls.font.path.suffix}"
        shutil.copyfile(cls.font.path, cls.font_file)
        spans = [(first / FPS, last / FPS) for first, last in SHOTS]
        cls.annotations = annotate(cls.folder / "annotations.json", spans, "ko", HOSTILE_TEXTS)
        cls.overlay, cls.overlay_log = cls.render("overlay", "--keep-hud", cls.folder / "hud")
        cls.study, cls.study_log = cls.render(
            "study", "--freeze-duration", HOLD / FPS, "--font", cls.font_file
        )

    @classmethod
    def render(cls, mode: str, *extra: object) -> tuple[Path, str]:
        out = cls.folder / f"{mode} out.mp4"
        proc = helpers.run_script(
            "render_overlay.py", cls.source, cls.annotations, "-o", out, "--mode", mode,
            "--renderer", cls.renderer, "--crf", 0, *extra,
        )
        return out, proc.stdout

    def test_overlay_keeps_the_shape_of_the_source(self):
        before, after = _common.probe_video(self.source), _common.probe_video(self.overlay)
        self.assertEqual((after.width, after.height, after.fps), (before.width, before.height, before.fps))
        self.assertAlmostEqual(after.duration, before.duration, places=3)
        self.assertEqual(stream_md5(self.overlay, "0:a"), stream_md5(self.source, "0:a"))

    def test_overlay_switches_on_the_cut_frame(self):
        self.assertEqual(hud_changes(self.overlay), [30, 75, 84, 96])

    def test_overlay_leaves_the_picture_between_the_bars_alone(self):
        # Also proves that no hostile text got out of its bar.
        self.assertEqual(frame_hashes(self.overlay, MIDDLE), frame_hashes(self.source, MIDDLE))

    def test_no_hud_over_a_shot_without_annotation(self):
        gap = frame_hashes(self.overlay)[84:96]
        self.assertEqual(gap, frame_hashes(self.source)[84:96])

    def test_study_holds_the_middle_frame_of_fast_shots(self):
        # Frames 15, 80 and 108; every frame plays once as well, before or after its shot's hold.
        source = frame_hashes(self.source, MIDDLE)
        expected = [
            *source[:15], *source[15:16] * HOLD, *source[15:80],
            *source[80:81] * HOLD, *source[80:108],
            *source[108:109] * HOLD, *source[108:],
        ]
        self.assertEqual(frame_hashes(self.study, MIDDLE), expected)
        self.assertEqual(len(set(frame_hashes(self.study)[95:110])), 1, "the frames of a hold are identical")

    def test_study_switches_on_the_cut_frame_and_shows_the_badge_during_the_hold(self):
        self.assertEqual(hud_changes(self.study), [15, 30, 45, 90, 95, 110, 114, 126, 138, 153])

    def test_the_badge_is_the_only_difference_between_hold_and_play(self):
        # The badge sits in the right half of the top bar; the rest must not move when it comes and goes.
        rest = frame_hashes(self.study, "drawbox=160:0:160:60:black:fill,drawbox=80:70:160:40:black:fill")
        self.assertEqual({rest[94], rest[109]}, {rest[95], rest[110]})

    def test_study_length_and_shape(self):
        before, after = _common.probe_video(self.source), _common.probe_video(self.study)
        self.assertEqual((after.width, after.height, after.fps), (before.width, before.height, before.fps))
        self.assertAlmostEqual(after.duration, before.duration + 3 * HOLD / FPS, places=2)

    def test_study_sound_is_silent_during_holds_and_in_sync_after(self):
        levels = loudness(self.study)
        for first in (15, 95, 138):
            hold = levels[int(first / FPS * 100) + 4 : int((first + HOLD) / FPS * 100) - 4]
            self.assertLess(max(hold), 0.002)
        for start, end in ((5, 45), (105, 310), (372, 455)):
            self.assertGreater(min(levels[start:end]), 0.01, "the hum plays between holds")
        self.assertEqual(beeps(loudness(self.source)), [1.5, 2.6])
        # The second hold, at frame 80, falls into the second beep and cuts it in two.
        expected = (1.5 + HOLD / FPS, 2.6 + HOLD / FPS, (80 + 2 * HOLD) / FPS)
        for heard, wanted in zip(beeps(levels), expected, strict=True):
            self.assertAlmostEqual(heard, wanted, delta=0.021)

    def test_log_names_the_renderer_and_the_font(self):
        self.assertIn(f"renderer: {self.renderer} ", self.overlay_log)
        self.assertIn(self.font.family, self.overlay_log)
        self.assertIn(str(self.font_file), self.study_log)
        self.assertEqual(self.study_log.splitlines()[-1], f"wrote {self.study}")

    def test_keep_hud(self):
        kept = {path.name for path in (self.folder / "hud").iterdir()}
        expected = {"hud.ass"} if self.renderer == "ass" else {"blank.png", *(f"hud_{n:04d}.png" for n in range(1, 5))}
        self.assertEqual(kept, expected)

    def test_hud_colours_survive_every_kind_of_source(self):
        """Bars in a flat test colour; a wrong matrix or range would shift it by 15 levels or more."""
        green = (20, 200, 40)
        style = lambda w, h: dataclasses.replace(make_style(w, h), bar_color=green, bar_opacity=1.0)  # noqa: E731
        annotations = annotate(self.folder / "color.json", [(0, 1)])
        for space, matrix, tone in (("bt709", "bt709", "tv"), ("bt709", "bt709", "pc"), ("smpte170m", "smpte170m", "tv"),
                                    ("bt2020nc", "bt2020", "tv"), ("bt2020c", "bt2020", "tv")):
            with self.subTest(space=space, range=tone), mock.patch.object(render_overlay, "make_style", style):
                video, out = self.folder / "color in.mp4", self.folder / "color out.mp4"
                ffmpeg("-f", "lavfi", "-i", "color=c=0x808080:s=320x180:r=10:d=1", "-vf",
                       f"scale=out_color_matrix={matrix}:out_range={tone},format=yuv420p,setparams=colorspace={space}",
                       "-c:v", "libx264", "-colorspace", space, "-color_range", tone, video)
                code, _, err = render_here(video, annotations, "-o", out, "--renderer", self.renderer, "--crf", 0)
                self.assertEqual(code, 0, err)
                for got, wanted in zip(pixel(out, matrix), green, strict=True):
                    self.assertAlmostEqual(got, wanted, delta=5)

    def test_matrices_ffmpeg_cannot_convert_to_still_get_a_hud(self):
        annotations = annotate(self.folder / "matrix.json", [(0, 1)])
        for space in ("ycgco", "ictcp", "chroma-derived-nc"):
            with self.subTest(space):
                video, out = self.folder / "matrix in.mp4", self.folder / "matrix out.mp4"
                ffmpeg("-f", "lavfi", "-i", "color=c=0x808080:s=320x180:r=10:d=1", "-c:v", "libx264", "-vf",
                       f"format=yuv420p,setparams=colorspace={space}", "-colorspace", space, video)
                helpers.run_script("render_overlay.py", video, annotations, "-o", out, "--renderer", self.renderer)
                raw = luma(out, "320:20:0:0")
                self.assertLess(sorted(raw)[len(raw) // 2], 60, "a dark bar")
                self.assertGreater(max(raw), 150, "with light text")

    def test_white_text_is_not_dazzling_in_hdr(self):
        style = lambda w, h: dataclasses.replace(make_style(w, h), bar_color=(255, 255, 255), bar_opacity=1.0)  # noqa: E731
        annotations = annotate(self.folder / "hdr.json", [(0, 1)])
        # The luma of 203 nits in PQ (58% signal) and of the same white in HLG (75%), limited range.
        for transfer, white in (("smpte2084", 143), ("arib-std-b67", 180)):
            with self.subTest(transfer), mock.patch.object(render_overlay, "make_style", style):
                video, out = self.folder / "hdr in.mp4", self.folder / "hdr out.mp4"
                tags = f"colorspace=bt2020nc:color_primaries=bt2020:color_trc={transfer}"
                ffmpeg("-f", "lavfi", "-i", "color=c=0x404040:s=320x180:r=10:d=1", "-vf",
                       f"format=yuv420p,setparams={tags}", "-c:v", "libx264", "-colorspace", "bt2020nc",
                       "-color_primaries", "bt2020", "-color_trc", transfer, video)
                code, _, err = render_here(video, annotations, "-o", out, "--renderer", self.renderer, "--crf", 0)
                self.assertEqual(code, 0, err)
                self.assertAlmostEqual(luma(out, "1:1:2:2")[0], white, delta=2)

    def test_nothing_else_is_left_behind(self):
        self.assertEqual([p.name for p in self.folder.glob("*.part*")], [])

    def test_film_rates_are_exact(self):
        for rate in ("24000/1001", "60000/1001"):
            with self.subTest(rate=rate):
                spans = [(a / Fraction(rate), b / Fraction(rate)) for a, b in ((0, 31), (31, 32), (32, 60))]
                annotations = annotate(self.folder / "film.json", spans)
                out = self.folder / "film.mp4"
                helpers.run_script(
                    "render_overlay.py", clip(rate, 60, sound=False), annotations, "-o", out, "--mode", "study",
                    "--renderer", self.renderer, "--crf", 0, "--freeze-threshold", 0.1, "--freeze-duration", 0.25,
                )
                hold = round(Fraction(rate) / 4)
                self.assertEqual(hud_changes(out), [31, 31 + hold, 32 + hold])
                self.assertEqual(len(frame_hashes(out)), 60 + hold)
                self.assertEqual(_common.probe_video(out).fps, Fraction(rate))

    def test_a_character_no_font_has(self):
        annotations = annotate(self.folder / "tofu.json", [(0, 1)], texts=("Nobody draws \u0378 this.",))
        out = self.folder / "tofu.mp4"
        proc = helpers.run_script(
            "render_overlay.py", clip(frames=30, sound=False), annotations, "-o", out,
            "--renderer", self.renderer, check=False,
        )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("U+0378", proc.stderr)
        self.assertIn("--font", proc.stderr)
        self.assertTrue(out.is_file())


class AssTests(RendererCases, unittest.TestCase):
    renderer = "ass"

    def ass(self, font: Path, *extra: object) -> tuple[int, str, Path]:
        out = self.folder / "font out.mp4"
        out.unlink(missing_ok=True)
        proc = helpers.run_script(
            "render_overlay.py", self.source, self.annotations, "-o", out,
            "--renderer", "ass", "--crf", 0, "--font", font, *extra, check=False,
        )
        return proc.returncode, proc.stderr, out

    def test_a_comma_in_the_font_name_changes_nothing(self):
        path = self.folder / "comma.ttf"
        path.write_bytes(renamed_font(self.font.path, self.font.index, "House, Sans"))
        kept = self.folder / "kept"
        code, stderr, out = self.ass(path, "--keep-hud", kept)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(frame_hashes(out), frame_hashes(self.overlay))
        # Both could be drawn with the same wrong font, so ask libass which one it took.
        (kept / "fonts").mkdir()
        shutil.copy(path, kept / "fonts")
        log = subprocess.run(
            [_common.find_ffmpeg(), "-hide_banner", "-nostdin", "-f", "lavfi", "-i", "color=s=320x180:d=0.1",
             "-vf", "ass=hud.ass:fontsdir=fonts", "-f", "null", "-"],
            cwd=kept, capture_output=True, text=True, encoding="utf-8", check=True).stderr
        self.assertRegex(log, r"fontselect: \(House, Sans, \d+, 0\) -> House, Sans")

    def test_a_font_name_ass_cannot_express_is_refused(self):
        for name in ("@House", "Ho{us}e", r"House\N", "House\nSans"):
            with self.subTest(name):
                path = self.folder / "odd.ttf"
                path.write_bytes(renamed_font(self.font.path, self.font.index, name))
                code, stderr, out = self.ass(path)
                self.assertEqual(code, 2, stderr)
                self.assertIn("cannot use a font named", stderr)
                self.assertFalse(out.exists())

    def test_a_hud_libass_draws_nothing_of_is_noticed(self):
        ffmpeg_path, style = helpers.libass_ffmpeg(), make_style(320, 180)
        shot = {"shot_id": 1, "start": 0, "end": 1, "tags": ["Low Angle", "Hard Cut"], "explanation": "x", "prompt_keywords": "y"}
        text = hud_ass.build_ass([hud_ass.CardTiming(build_cards({"shots": [shot]})[0], 0, 100)], style, self.font)
        with tempfile.TemporaryDirectory() as folder:
            hud_ass.install_font(self.font, Path(folder))
            for name, content in (("good.ass", text), ("bad.ass", text.replace(",Sans,", ",Sans, Serif,"))):
                Path(folder, name).write_text(content, encoding="utf-8")
            hud_ass.check_drawn(ffmpeg_path, "good.ass", 0.5, style, self.font, Path(folder))
            with self.assertRaises(hud_ass.CannotDraw):
                hud_ass.check_drawn(ffmpeg_path, "bad.ass", 0.5, style, self.font, Path(folder))


class CoreTextTests(RendererCases, unittest.TestCase):
    renderer = "coretext"


class PillowTests(RendererCases, unittest.TestCase):
    renderer = "pillow"


# --- unusual sources ----------------------------------------------------------------------


class SourceTests(TempCase):
    def render(self, video: Path, spans=((0, 0.5), (0.5, 1)), **options: object) -> Path:
        out = self.folder / "out.mp4"
        extra = [str(part) for name, value in options.items() for part in (f"--{name.replace('_', '-')}", value)]
        helpers.run_script("render_overlay.py", video, annotate(self.folder / "a.json", spans), "-o", out, *extra)
        return out

    def test_odd_size_without_sound(self):
        video = self.folder / "odd.mkv"
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=400x400:r=10:d=1", "-vf", "format=yuv444p,crop=201:361:0:0:exact=1",
               "-c:v", "ffv1", video)
        self.assertEqual(_common.probe_video(video).width, 201)
        info = _common.probe_video(self.render(video))
        self.assertEqual((info.width, info.height, info.has_audio), (200, 360, False))

    def test_rotation_metadata_is_applied(self):
        flat, video = self.folder / "flat.mp4", self.folder / "phone.mp4"
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180:r=10:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", flat)
        ffmpeg("-display_rotation", "90", "-i", flat, "-c", "copy", video)
        info = _common.probe_video(self.render(video))
        self.assertEqual((info.width, info.height, info.rotation), (180, 320, 0))

    def test_pixels_that_are_not_square_are_made_square(self):
        video = self.folder / "anamorphic.mp4"
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180:r=10:d=1,setsar=4/3", "-c:v", "libx264", "-pix_fmt", "yuv420p", video)
        shown = _common.probe_video(video)
        self.assertEqual(shown.width, 427)
        for renderer in ("auto", *hud_png.available_backends()):
            with self.subTest(renderer):
                out = self.render(video, renderer=renderer, crf=0)
                info = _common.probe_video(out)  # its size is the display size
                self.assertEqual((info.width, info.height), (426, 180))
                self.assertLess(max(luma(out, "2:4:424:0")), 80, "the bar reaches the edge")

    def source_of(self, video: Path) -> render_overlay.Source:
        return render_overlay.read_source(video, _common.find_ffprobe())

    def seconds(self, video: Path) -> list[float]:
        source = self.source_of(video)
        return [float(tick * source.time_base) for tick in (*source.pts, source.end)]

    def irregular(self, name: str, times: list[float], *options: object) -> Path:
        """Frames at exactly these times, the last of which is the end of the video."""
        video, ticks = self.folder / name, [round(t * 90000) for t in times]
        table = render_overlay._lookup("N", [(str(n), str(ticks[n])) for n in range(1, len(ticks))], str(ticks[0]))
        ffmpeg("-f", "lavfi", "-i", f"testsrc2=s=320x180:r=30,trim=end_frame={len(ticks) - 1}",
               "-vf", f"settb=1/90000,setpts='{table}'", "-fps_mode", "vfr", "-enc_time_base", "1:90000",
               "-c:v", "libx264", "-bf", "0", "-pix_fmt", "yuv420p",
               "-bsf:v", f"setts=duration='if(eq(N,{len(ticks) - 2}),{times[-1] - times[-2]:.6f}/TB,DURATION)'",
               *options, video)
        return video

    def test_clocks_that_only_look_as_if_they_jumped(self):
        still = [0, 0.1, 0.2, 15, 15.1, 15.2]  # nothing moves on a recorded screen for 15 s
        for name in ("still.mp4", "still.mkv"):
            with self.subTest(name):
                self.assertEqual(len(self.source_of(self.irregular(name, still)).pts), 5)
        with self.subTest("the sound goes on"):
            video = self.folder / "still.ts"
            ffmpeg("-i", self.folder / "still.mp4", "-f", "lavfi", "-i", "sine=d=15.2", "-map", "0:v", "-map", "1:a",
                   "-c:v", "copy", "-c:a", "aac", video)
            self.assertEqual(len(self.source_of(video).pts), 5)
        moving = ("-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=2", "-c:v", "libx264", "-bf", 3, "-pix_fmt", "yuv420p")
        for name, offset in (("reordered", 0), ("past the 33 bits of the clock", 2**33 / 90000 - 1)):
            with self.subTest(name):
                video = self.folder / "moving.ts"
                ffmpeg(*moving, "-output_ts_offset", offset, video)
                source = self.source_of(video)
                self.assertEqual((len(source.pts), source.rate, source.constant_rate), (50, 25, True))

    def test_uneven_timing_off_any_grid(self):
        """Bursts at 60 fps, pauses, an odd phase after each, and a long last frame.

        The first burst is a little faster, so that two of its frames are nearest to the same 1/60 s.
        """
        gaps = [0.016] * 18 + [0.4, 0.0167, 0.0167, 0.0211, 0.05, 0.0167, 0.133, 0.0167, 0.0167] * 4 + [1.0]
        times = [sum(gaps[:n]) for n in range(len(gaps) + 1)]
        spans = [(times[0], times[9]), (times[9], times[21]), (times[21], times[-1])]
        for name, options in (("off.mp4", ("-video_track_timescale", 90000)), ("off.mkv", ())):
            video = self.irregular(name, times, *options)
            source, pictures = self.source_of(video), frame_hashes(video, MIDDLE)
            self.assertFalse(source.constant_rate)
            self.assertEqual(len(source.pts), len(gaps))
            for renderer in {"auto", *hud_png.available_backends()[:1]}:
                with self.subTest(name, renderer=renderer, mode="overlay"):
                    out = self.render(video, spans, renderer=renderer, crf=0)
                    self.assertEqual(frame_hashes(out, MIDDLE), pictures, "every frame exactly once")
                    for got, wanted in zip(self.seconds(out), self.seconds(video), strict=True):
                        self.assertAlmostEqual(got, wanted, delta=0.001)
                with self.subTest(name, renderer=renderer, mode="study"):
                    out = self.render(video, spans, renderer=renderer, crf=0, mode="study", freeze_duration=0.5)
                    self.assertEqual(_common.probe_video(out).fps, 60)
                    shown, wanted = ([picture for picture, _ in itertools.groupby(hashes)]
                                     for hashes in (frame_hashes(out, MIDDLE), pictures))
                    self.assertEqual(shown, wanted, "every frame, in order")

    def test_a_long_last_frame_keeps_its_length(self):
        video = self.folder / "long.gif"
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180:r=10:d=1", "-final_delay", 150, video)
        out = self.render(video, crf=0)
        self.assertEqual(len(frame_hashes(out)), 10)
        self.assertAlmostEqual(_common.probe_video(out).duration, 2.4, delta=0.01)

    def test_the_last_frame_length_does_not_depend_on_the_encoder(self):
        # Newer versions of ffmpeg pass the length of a frame on by themselves, older ones do not.
        out, tool = self.folder / "last.mp4", _common.find_ffmpeg()
        timeline = render_overlay.Timeline(Fraction(1, 30), range(30), (), last_length=45)
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30", "-frames:v", 30, "-c:v", "libx264",
               *render_overlay._last_frame_options(tool, timeline), out)
        self.assertAlmostEqual(_common.probe_video(out).duration, 29 / 30 + 1.5, delta=0.001)

    def test_times_count_from_the_start_of_the_file(self):
        """MPEG-TS starts at 1.4 s, here with a second audio track that has 0.8 s to itself."""
        picture = clip(sound=False)
        for name in ("tracks.ts", "tracks.mkv"):
            video = self.folder / name
            ffmpeg("-itsoffset", 0.8, "-i", picture, "-itsoffset", 0.8, "-f", "lavfi", "-t", 4, "-i", "sine",
                   "-f", "lavfi", "-t", 4.8, "-i", "sine", "-map", "0:v", "-map", "1:a", "-map", "2:a",
                   "-c:v", "copy", "-c:a", "aac", video)
            start = float(_common.run([_common.find_ffprobe(), "-v", "error", "-show_entries", "format=start_time",
                                       "-of", "csv=p=0", str(video)]).stdout)
            packets = _common.run([_common.find_ffprobe(), "-v", "error", "-select_streams", "v", "-show_entries",
                                   "packet=pts_time", "-of", "csv=p=0", str(video)]).stdout.split()
            first = float(packets[0].strip(",")) - start
            spans = [(first + a / FPS, first + b / FPS) for a, b in ((0, 45), (45, 110))]
            with self.subTest(name):
                self.assertGreater(first, 0.7)
                self.assertEqual(hud_changes(self.render(video, spans, crf=0)), [45, 110])
                # Study mode fills the time before the picture with its first frame.
                lead = int(first * FPS + 0.001)
                out = self.render(video, spans, crf=0, mode="study")
                self.assertEqual(hud_changes(out), [lead, lead + 45, lead + 110])
                self.assertEqual(len(frame_hashes(out)), lead + 120)

    def test_sound_stays_with_a_picture_that_starts_late(self):
        video = self.folder / "late.mp4"
        ffmpeg("-i", clip(), "-itsoffset", 0.5, "-i", clip(), "-map", "1:v", "-map", "0:a", "-c", "copy", video)
        spans = [(0.5, 1.5), (1.5, 4.5)]
        out = self.render(video, spans, crf=0, mode="study", freeze_duration=0.5)
        self.assertEqual(hud_changes(out), [15, 30, 45, 60])
        for heard, wanted in zip(beeps(loudness(out)), (2.0, 3.1), strict=True):
            self.assertAlmostEqual(heard, wanted, delta=0.021)

    def clicking(self) -> Path:
        """A click every 0.6 s, in PCM, which has to be encoded again in both modes."""
        video = self.folder / "clicks.mkv"
        ffmpeg("-f", "lavfi", "-i", "color=s=320x180:r=30:d=7.2", "-f", "lavfi", "-i",
               "aevalsrc='0.9*sin(2*PI*3000*t)*between(mod(t,0.6),0.1,0.104)':s=48000:d=7.2",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", video)
        return video

    def clicks(self, path: Path) -> list[float]:
        raw = array.array("h", subprocess.run(
            [_common.find_ffmpeg(), "-v", "error", "-nostdin", "-i", str(path), "-ac", "1", "-f", "s16le", "-"],
            capture_output=True, check=True).stdout)
        found, at = [], 0
        while at < len(raw):
            if abs(raw[at]) < 3000:
                at += 1
                continue
            # The middle of the burst: encoding blurs its edges.
            burst = [value * value for value in raw[max(0, at - 1500) : at + 1500]]
            found.append((max(0, at - 1500) + sum(n * v for n, v in enumerate(burst)) / sum(burst)) / 48000)
            at += 1500
        return found

    def test_a_first_shot_of_one_frame(self):
        """Its hold opens with silence. The AAC encoder of ffmpeg 9 never finished that at 192 kbit/s for one channel."""
        video, out = self.clicking(), self.folder / "out.mp4"
        spans = [(0, 1 / FPS), (3, 5)]
        process = subprocess.Popen(
            [sys.executable, str(helpers.SCRIPTS / "render_overlay.py"), str(video),
             str(annotate(self.folder / "a.json", spans)), "-o", str(out), "--mode", "study", "--freeze-duration", "0.35"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        )
        try:
            _, stderr = process.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.communicate()
            self.fail("still rendering 7 seconds of video after a minute")
        self.assertEqual(process.returncode, 0, stderr)
        held = 11 / FPS  # 0.35 s, to the nearest frame
        self.assertAlmostEqual(_common.probe_video(out).duration, 7.2 + held, delta=0.03)
        for got, start in zip(self.clicks(out), self.clicks(video), strict=True):
            self.assertAlmostEqual(got, start + held, delta=0.002)

    def test_sound_keeps_to_the_picture_through_many_holds(self):
        video = self.clicking()
        spans = [(n * 0.6, n * 0.6 + 0.6) for n in range(12)]
        original = self.clicks(video)
        self.assertEqual(len(original), 12)
        for mode, hold in (("overlay", 0), ("study", Fraction(7, 20))):
            heard = self.clicks(self.render(video, spans, mode=mode, **({"freeze_duration": 0.35} if hold else {})))
            for number, (got, start) in enumerate(zip(heard, original, strict=True)):
                held = int(number * hold * FPS + Fraction(1, 2)) / FPS  # by the earlier shots; this one's comes later
                with self.subTest(mode, shot=number + 1):
                    self.assertAlmostEqual(got, start + held, delta=0.002)

    def test_chapters_stay_only_where_they_still_fit(self):
        marks, video = self.folder / "marks.txt", self.folder / "chapters.mp4"
        marks.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/10\nSTART=0\nEND=20\ntitle=a\n"
                         "[CHAPTER]\nTIMEBASE=1/10\nSTART=20\nEND=40\ntitle=b\n")
        ffmpeg("-i", clip(), "-i", marks, "-map", "0", "-map_metadata", "1", "-c", "copy", video)
        for mode, count in (("overlay", 2), ("study", 0)):
            listed = _common.run([_common.find_ffprobe(), "-v", "error", "-show_chapters", "-of", "json",
                                  str(self.render(video, mode=mode))]).stdout
            self.assertEqual(len(json.loads(listed)["chapters"]), count, mode)

    def test_nothing_sounds_after_the_end_of_the_source_track(self):
        # A decoder that returns more than the container promises, as some do for AAC and Opus.
        source = dataclasses.replace(self.source_of(clip()), audio_end=Fraction(3))
        cards = cards_at([(0, 30), (30, 120)], Fraction(FPS))
        timeline = render_overlay.study_timeline(source, cards, 1.2, 0.5)
        out = self.folder / "sound.wav"
        ffmpeg("-i", clip(), "-filter_complex", f"[0:a]{render_overlay._hold_sound(source, timeline)}[a]", "-map", "[a]", out)
        self.assertAlmostEqual(float(_common.run(
            [_common.find_ffprobe(), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)]
        ).stdout), 3.5, delta=0.001)


# --- leaving nothing behind ---------------------------------------------------------------


class CleanupTests(TempCase):
    def setUp(self):
        super().setUp()
        self.annotations = annotate(self.folder / "a.json", [(0, 1)])
        self.video = self.folder / "v.mp4"
        shutil.copyfile(clip(frames=30, sound=False), self.video)

    def names(self) -> set[str]:
        return {path.name for path in self.folder.iterdir()}

    def test_a_file_that_looks_like_a_partial_one_is_left_alone(self):
        source = self.video.rename(self.folder / "clip.part.mp4")
        before = source.read_bytes()
        helpers.run_script("render_overlay.py", source, self.annotations, "-o", self.folder / "clip.mp4")
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(self.names(), {"a.json", "clip.part.mp4", "clip.mp4"})

    def test_a_failed_render_leaves_the_old_output_and_nothing_else(self):
        out = self.folder / "out.mp4"
        out.write_text("the previous one")
        with mock.patch.object(render_overlay, "_video_encoder", lambda *_: ["-c:v", "no_such_encoder"]):
            code, _, stderr = render_here(self.video, self.annotations, "-o", out)
        self.assertEqual(code, 2)
        self.assertRegex(stderr, r"\Aerror: ffmpeg failed: .*no_such_encoder")
        self.assertEqual(out.read_text(), "the previous one")
        self.assertEqual(self.names(), {"a.json", "v.mp4", "out.mp4"})

    def test_a_folder_that_refuses_permission_changes_still_gets_the_video(self):
        # As /mnt/c does under WSL, and some network volumes.
        with mock.patch.object(os, "chmod", side_effect=PermissionError(1, "Operation not permitted")):
            code, _, stderr = render_here(self.video, self.annotations)
        self.assertEqual((code, stderr), (0, ""))
        self.assertEqual(self.names(), {"a.json", "v.mp4", "annotated.mp4"})
        self.assertEqual(_common.probe_video(self.folder / "annotated.mp4").duration, 1)

    def test_an_output_that_cannot_be_put_in_place_is_an_error(self):
        with mock.patch.object(os, "replace", side_effect=PermissionError(13, "Permission denied")):
            code, _, stderr = render_here(self.video, self.annotations)
        self.assertEqual(code, 2)
        self.assertRegex(stderr, r"\Aerror: cannot write .*annotated\.mp4: Permission denied\n\Z")
        self.assertEqual(self.names(), {"a.json", "v.mp4"})

    @unittest.skipIf(WINDOWS, "Windows has no permission bits")
    def test_the_output_has_the_permissions_of_any_new_file(self):
        helpers.run_script("render_overlay.py", self.video, self.annotations)
        plain = self.folder / "plain"
        plain.touch()
        self.assertEqual((self.folder / "annotated.mp4").stat().st_mode, plain.stat().st_mode)

    def test_the_source_under_another_name_is_not_overwritten(self):
        for name, link in (("hard.mp4", os.link), ("soft.mp4", os.symlink)):
            with self.subTest(name):
                try:
                    link(self.video, self.folder / name)
                except OSError as exc:
                    self.skipTest(str(exc))
                before = self.names()
                code, _, stderr = render_here(self.video, self.annotations, "-o", self.folder / name)
                self.assertEqual(code, 2)
                self.assertIn("overwrite the source", stderr)
                self.assertEqual(self.names(), before)

    @unittest.skipIf(WINDOWS or os.geteuid() == 0, "needs a folder this user cannot write to")
    def test_a_read_only_folder_is_one_line(self):
        folder = self.folder / "locked"
        folder.mkdir()
        folder.chmod(0o555)
        self.addCleanup(folder.chmod, 0o755)
        code, _, stderr = render_here(self.video, self.annotations, "-o", folder / "out.mp4")
        self.assertEqual((code, stderr.count("\n")), (2, 1), stderr)
        self.assertIn("Permission denied", stderr)

    @unittest.skipIf(WINDOWS, "the stand-in ffmpeg is a shell script")
    def test_an_encoder_failure_names_the_cause_and_no_statistics(self):
        log = (r"[libx264 @ 0x1] [info] frame I:3     Avg QP:14.57  size: 18435\n"
               r"[out#0/mp4 @ 0x2] [error] Error writing trailer: No space left on device\n"
               r"[libx264 @ 0x1] [info] kb/s:3342.95\n[error] Conversion failed!\n")
        tool = stand_in_ffmpeg(self.folder, f"  *' -progress '*) printf '{log}' >&2; exit 228 ;;")
        proc = helpers.run_script("render_overlay.py", self.video, self.annotations, "--ffmpeg", tool, check=False)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(
            proc.stderr, "error: ffmpeg failed: Error writing trailer: No space left on device\n  Conversion failed!\n")
        self.assertFalse((self.folder / "annotated.mp4").exists())

    @unittest.skipIf(WINDOWS, "the stand-in ffmpeg is a shell script")
    def test_signals_stop_ffmpeg_and_clean_up(self):
        tool = stand_in_ffmpeg(
            self.folder,
            "  *' -progress '*) for last; do :; done; echo started > \"$last\"; "
            f"echo $$ > '{self.folder}/pid'; exec sleep 60 ;;",
        )
        temp = self.folder / "temp"
        temp.mkdir()
        before = self.names() | {"pid"}
        for number, code in ((signal.SIGTERM, 143), (signal.SIGHUP, 143), (signal.SIGINT, 130)):
            with self.subTest(number.name):
                (self.folder / "pid").unlink(missing_ok=True)
                process = subprocess.Popen(
                    [sys.executable, str(helpers.SCRIPTS / "render_overlay.py"), str(self.video), str(self.annotations),
                     "--ffmpeg", str(tool)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, env={**os.environ, "TMPDIR": str(temp)},
                )
                deadline = time.monotonic() + 60
                while not ((self.folder / "pid").exists() and (self.folder / "pid").read_text().strip()):
                    self.assertLess(time.monotonic(), deadline, "ffmpeg never started")
                    time.sleep(0.02)
                self.assertEqual(len(list(self.folder.glob("*.part.mp4"))), 1)
                process.send_signal(number)
                _, stderr = process.communicate(timeout=30)
                self.assertEqual((process.returncode, stderr.count("\n")), (code, 1), stderr)
                self.assertEqual(self.names(), before)
                self.assertEqual(list(temp.iterdir()), [])
                with self.assertRaises(ProcessLookupError):
                    os.kill(int((self.folder / "pid").read_text()), 0)


# --- when libass will not do --------------------------------------------------------------


class FallbackTests(TempCase):
    def setUp(self):
        super().setUp()
        self.annotations = annotate(self.folder / "a.json", [(0, 1)])

    @unittest.skipUnless(helpers.libass_ffmpeg() and hud_png.available_backends(), "needs libass and an image renderer")
    def test_auto_draws_images_when_libass_cannot_draw_the_hud(self):
        with mock.patch.object(hud_ass, "check_drawn", side_effect=hud_ass.CannotDraw("libass draws nothing")):
            code, stdout, stderr = render_here(clip(frames=30, sound=False), self.annotations)
            self.assertEqual(code, 0, stderr)
            fallback = hud_png.available_backends()[0]
            self.assertRegex(stdout, rf"(?s)renderer: ass .*libass draws nothing; .*renderer: {fallback} ")
            code, _, stderr = render_here(clip(frames=30, sound=False), self.annotations, "--renderer", "ass",
                                          "-o", self.folder / "forced.mp4")
        self.assertEqual(code, 2)
        self.assertIn("libass draws nothing; use another --font or --renderer ", stderr)
        self.assertFalse((self.folder / "forced.mp4").exists())

    def test_an_ffmpeg_from_before_fps_mode(self):
        listings = {
            "new": "\n-fps_mode[:<stream_spec>]  set\n",
            "old": "\n-vsync  set\n-filter_complex_script filename  read\n",
        }
        with mock.patch.object(render_overlay, "_options", listings.get):
            for name, option in (("new", "-fps_mode"), ("old", "-vsync")):
                self.assertEqual(render_overlay._timestamp_options(name, Fraction(1, 600)),
                                 [option, "vfr", "-enc_time_base:v", "1:600"])
            self.assertEqual([render_overlay._graph_option(name) for name in ("new", "old")],
                             ["-/filter_complex", "-filter_complex_script"])


# --- choosing a renderer and an encoder ---------------------------------------------------


@unittest.skipIf(sys.platform == "win32", "the stand-in ffmpeg is a shell script")
class ToolTests(TempCase):
    @unittest.skipUnless(hud_png.available_backends(), "no image renderer here")
    def test_ffmpeg_without_libass_gets_the_image_renderer(self):
        annotations = annotate(self.folder / "a.json", [(0, 1)])
        proc = helpers.run_script(
            "render_overlay.py", clip(frames=30, sound=False), annotations, "--ffmpeg", filtered_ffmpeg(self.folder, "ass")
        )
        self.assertIn(f"renderer: {hud_png.available_backends()[0]} ", proc.stdout)
        self.assertTrue((self.folder / "annotated.mp4").is_file(), "the default output is beside the annotations")

    def test_ass_without_libass_explains(self):
        annotations = annotate(self.folder / "a.json", [(0, 1)])
        proc = helpers.run_script(
            "render_overlay.py", clip(frames=30, sound=False), annotations, "--renderer", "ass",
            "--ffmpeg", filtered_ffmpeg(self.folder, "ass"), check=False,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("libass", proc.stderr)
        self.assertFalse((self.folder / "annotated.mp4").exists())

    def test_nothing_available_names_both_remedies(self):
        plain = str(filtered_ffmpeg(self.folder, "ass"))
        with mock.patch.object(hud_png, "available_backends", lambda: []):
            with self.assertRaisesRegex(_common.ShotnoteError, r"(?s)libass.*pip install pillow"):
                render_overlay.choose_renderer("auto", plain)
            for name, reason in (("pillow", "pip install pillow"), ("coretext", "macOS")):
                with self.subTest(name), self.assertRaisesRegex(_common.ShotnoteError, f"{name} is not available.*{reason}"):
                    render_overlay.choose_renderer(name, plain)

    def test_another_h264_encoder_replaces_libx264(self):
        source = render_overlay.read_source(clip(frames=30, sound=False), _common.find_ffprobe())
        wrapped = filtered_ffmpeg(self.folder, "libx264")
        try:
            render_overlay._video_encoder(str(wrapped), source, 20)
        except _common.ShotnoteError as exc:
            self.skipTest(str(exc))
        annotations = annotate(self.folder / "a.json", [(0, 1)])
        helpers.run_script("render_overlay.py", source.path, annotations, "--ffmpeg", wrapped)
        self.assertEqual(len(frame_hashes(self.folder / "annotated.mp4")), 30)


# --- bad input ----------------------------------------------------------------------------


class RefusalTests(TempCase):
    def refuse(self, code: int, *args: object) -> subprocess.CompletedProcess[str]:
        proc = helpers.run_script("render_overlay.py", *args, "-o", self.folder / "out.mp4", check=False)
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertFalse((self.folder / "out.mp4").exists())
        return proc

    def test_missing_annotation_fields(self):
        path = annotate(self.folder / "a.json", [(0, 1)])
        doc = json.loads(path.read_text(encoding="utf-8"))
        del doc["shots"][0]["tags"], doc["shots"][0]["explanation"]
        path.write_text(json.dumps(doc), encoding="utf-8")
        proc = self.refuse(1, clip(frames=30, sound=False), path)
        self.assertRegex(proc.stdout, r"(?m)^error: shot 1 \(shots\[0\]\.tags\): ")
        self.assertRegex(proc.stdout, r"(?m)^error: shot 1 \(shots\[0\]\.explanation\): ")

    def test_annotations_the_validator_refuses(self):
        """Two names of one term are a duplicate only to whoever knows the taxonomy."""
        path = annotate(self.folder / "a.json", [(0, 1)])
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["shots"][0]["tags"] = ["CU", "Close-Up"]
        path.write_text(json.dumps(doc), encoding="utf-8")
        checked = helpers.run_script("validate_annotations.py", path, check=False)
        errors = [line for line in checked.stdout.splitlines() if line.startswith("error: ")]
        self.assertTrue(errors, checked.stdout)
        self.assertEqual(self.refuse(1, clip(frames=30, sound=False), path).stdout.splitlines(), errors)

    def test_shot_after_the_end_of_the_video(self):
        proc = self.refuse(1, clip(frames=30, sound=False), annotate(self.folder / "a.json", [(0, 1), (5, 6)]))
        self.assertIn("error: shot 2 (shots[1].start): 5.0 is after the last frame", proc.stdout)

    def test_a_clock_that_jumps(self):
        """Two MPEG-TS recordings in one file, as `cat a.ts b.ts` makes them."""
        annotations = annotate(self.folder / "a.json", [(0, 1), (1, 2)])
        for start, message in ((0, "jump backwards"), (5000, "leap ahead")):
            with self.subTest(message):
                joined = self.folder / "joined.ts"
                joined.write_bytes(b"")
                for offset in (0, start):
                    part = self.folder / "part.ts"
                    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=1", "-f", "lavfi", "-i", "sine=d=1",
                           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-output_ts_offset", offset, part)
                    with open(joined, "ab") as file:
                        file.write(part.read_bytes())
                for mode in ("overlay", "study"):
                    stderr = self.refuse(2, joined, annotations, "--mode", mode).stderr
                    self.assertRegex(stderr, rf"\Aerror: the timestamps in .*joined\.ts {message}.*; "
                                             r"convert it to MP4 first and use that file\n\Z")

    def test_unknown_font(self):
        annotations = annotate(self.folder / "a.json", [(0, 1)])
        proc = self.refuse(2, clip(frames=30, sound=False), annotations, "--font", "No Such Font 123")
        self.assertIn("No Such Font 123", proc.stderr)

    def test_missing_video_and_unusable_video(self):
        annotations = annotate(self.folder / "a.json", [(0, 1)])
        self.assertIn("not found", self.refuse(2, self.folder / "nope.mp4", annotations).stderr)
        fake = self.folder / "fake.mp4"
        fake.write_text("not a video")
        self.refuse(2, fake, annotations)

    def test_the_source_is_never_overwritten(self):
        video = self.folder / "v.mp4"
        shutil.copyfile(clip(frames=30, sound=False), video)
        proc = helpers.run_script(
            "render_overlay.py", video, annotate(self.folder / "a.json", [(0, 1)]), "-o", video, check=False
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("overwrite the source", proc.stderr)


# --- timing arithmetic --------------------------------------------------------------------


def fake_source(rate: Fraction, frames: int) -> render_overlay.Source:
    info = _common.VideoInfo(float(frames / rate), 1920, 1080, rate, False, 0)
    return render_overlay.Source(
        path=Path("/x.mp4"), info=info, width=1920, height=1080, fit="", video_index=0, audio_index=None,
        audio_copy=False, audio_bitrate=0, audio_end=None, is_rgb=False, color_space="bt709", known_space="bt709",
        transfer="bt709", full_range=False, start=Fraction(0), time_base=1 / rate, pts=range(frames), end=frames, rate=rate,
        constant_rate=True,
    )


def cards_at(frames, rate: Fraction):
    shots = [
        {"shot_id": n + 1, "start": round(float(a / rate), 3), "end": round(float(b / rate), 3),
         "tags": ["Low Angle", "Hard Cut"], "explanation": "x", "prompt_keywords": "y"}
        for n, (a, b) in enumerate(frames)
    ]
    return build_cards({"shots": shots})


def evaluate(expression: str, **variables: float) -> float:
    """Run an ffmpeg expression made of if() and lt() in Python."""
    names = {"_if": lambda test, yes, no: yes if test else no, "lt": lambda a, b: a < b, **variables}
    return eval(re.sub(r"\bif\(", "_if(", expression), {"__builtins__": {}}, names)


class TimelineTests(unittest.TestCase):
    def test_many_holds_add_up_exactly(self):
        for rate in (Fraction(24000, 1001), Fraction(60000, 1001), Fraction(25), Fraction(30)):
            with self.subTest(rate=rate):
                # 150 fast shots of 10 frames between 150 slow ones of 80.
                edges = [n * 90 + part for n in range(150) for part in (0, 10)] + [150 * 90]
                source = fake_source(rate, 150 * 90)
                timeline = render_overlay.study_timeline(source, cards_at(zip(edges, edges[1:]), rate), 1.2, 1.5)
                self.assertEqual(len(timeline.holds), 150)
                self.assertEqual(len(timeline.ticks), 150 * 90 + round(150 * Fraction(3, 2) * rate))
                lengths = {span.hold[1] - span.hold[0] for span in timeline.spans if span.hold}
                self.assertLessEqual(max(lengths) - min(lengths), 1)
                self.assertEqual([frame for frame, _ in timeline.holds], [n * 90 + 5 for n in range(150)])

    def test_the_held_frame_is_the_keyframe(self):
        """The same frame extract_shots.py saves, for any shot and any frame timing."""
        choose = random.Random(5)
        uneven = [0]
        for _ in range(600):
            uneven.append(uneven[-1] + choose.choice((1500, 1503, 1900, 4500, 12000)))
        for name, pts, unit, rate in (
            ("30", range(600), Fraction(1, 30), Fraction(30)),
            ("film", range(600), Fraction(1001, 24000), Fraction(24000, 1001)),
            ("uneven", uneven, Fraction(1, 90000), Fraction(60)),
        ):
            source = dataclasses.replace(fake_source(rate, 600), pts=pts, time_base=unit)
            times = [float(tick * unit) for tick in pts]
            for _ in range(300):
                first = choose.randrange(590)
                last = min(599, first + choose.choice((1, 2, 3, 7, 20, 31)))
                shot = {"shot_id": 1, "start": round(times[first], 3), "end": round(times[last], 3),
                        "tags": ["Low Angle", "Hard Cut"], "explanation": "x", "prompt_keywords": "y"}
                card, begin, end = render_overlay._shot_frames(source, build_cards({"shots": [shot]}))[0]
                with self.subTest(name, first=first, last=last):
                    self.assertEqual((begin, end), (first, last))
                    _, middle, _ = extract_shots.pick_frames(times, shot["start"], shot["end"])
                    self.assertEqual(times[render_overlay._middle_frame(source, card, begin, end)], middle)

    def test_a_shot_of_exactly_the_threshold_is_not_held(self):
        rate = Fraction(30)
        cards = cards_at([(210, 246), (246, 281)], rate)  # 7.0-8.2 is 1.1999999999999993 in floating point
        timeline = render_overlay.study_timeline(fake_source(rate, 300), cards, 1.2, 1.5)
        self.assertEqual([frame for frame, _ in timeline.holds], [264])

    def test_ass_times_fall_between_the_right_frames(self):
        for rate in (Fraction(24000, 1001), Fraction(30), Fraction(60000, 1001), Fraction(120), Fraction(240)):
            with self.subTest(rate=rate):
                source = fake_source(rate, 1000)
                timeline = render_overlay.overlay_timeline(source, cards_at([(0, 1000)], rate))
                frames = set(range(1000))
                stretch, times = next(
                    (k, t) for k in (1, 10, 100) if (t := render_overlay._centiseconds(timeline, frames, k)) is not None
                )
                self.assertEqual(stretch, 1 if rate <= 60 else 10)
                for frame in range(1, 1000):
                    shown = [int(n * 1000 * stretch / rate) for n in (frame - 1, frame)]  # libass sees whole ms
                    self.assertLess(shown[0], times[frame] * 10)
                    self.assertGreaterEqual(shown[1], times[frame] * 10)

    def test_lookup_is_a_step_function_and_stays_shallow(self):
        steps = [(n * 7 + 3, n * 100 + 1) for n in range(600)]
        expression = render_overlay._lookup("N", [(str(at), str(value)) for at, value in steps], "0")
        for x in (0, 2, 3, 4, 9, 10, 2000, 7 * 599 + 2, 7 * 599 + 3, 9999):
            position = bisect.bisect_right([at for at, _ in steps], x)
            self.assertEqual(evaluate(expression, N=x), steps[position - 1][1] if position else 0)
        depth = max(expression[:n].count("if(") + expression[:n].count("lt(") - expression[:n].count(")")
                    for n in range(0, len(expression), 5))
        self.assertLess(depth, 20)


class AssTextTests(unittest.TestCase):
    def setUp(self):
        self.font = fonts.resolve_font(None, "abc", "en")
        self.style = make_style(1280, 720)

    def events(self, explanation: str) -> list[str]:
        shot = {"shot_id": 1, "start": 0, "end": 2, "tags": ["Low Angle", "Hard Cut"],
                "explanation": explanation, "prompt_keywords": r"a {\b1} \N, b"}
        card = build_cards({"shots": [shot]})[0]
        text = hud_ass.build_ass([hud_ass.CardTiming(card, 0, 200, (50, 100))], self.style, self.font)
        return [line for line in text.splitlines() if line.startswith("Dialogue:")]

    def test_text_cannot_open_a_block_or_break_a_line(self):
        plain, hostile = self.events("plain words"), self.events(r"{\pos(0,0)}\N\h\n, {\p1}m 0 0{\p0} \{")
        self.assertEqual(len(hostile), len(plain))
        for line in hostile:
            text = line.split(",", 9)[9]
            body = re.sub(r"^\{[^}]*\}", "", text)
            body = re.sub(r"\{\\p0\}$", "", body)  # the end of our own drawings
            unescaped = re.sub(r"\\[{}]", "", body)
            self.assertNotRegex(unescaped, r"[{}]")
            self.assertNotRegex(unescaped, r"\\[Nnh]")

    def test_missing_glyph_messages(self):
        head = "[Parsed_ass_0 @ 0x600] "
        for line, expected in (
            ("fontselect: failed to find any fallback with glyph 0x1F600 for font: (Pretendard, 400, 0)", "\U0001f600"),
            ("Glyph 0x378 not found in font for (Pretendard, 400, 0)", "\u0378"),
            ("Glyph 0xE44 not found, selecting one more font for (Pretendard, 400, 0)", ""),
            ("fontselect: failed to find any fallback with glyph 0x200D for font: (Pretendard, 400, 0)", ""),
            ("fontselect: (Pretendard, 400, 0) -> /x/Pretendard.otf, -1, Pretendard-Regular", ""),
        ):
            with self.subTest(line):
                self.assertEqual(hud_ass.missing_in_log(head + line), expected)


if __name__ == "__main__":
    unittest.main()
