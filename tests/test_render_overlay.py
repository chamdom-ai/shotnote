"""render_overlay.py: real renders of tiny clips, checked frame by frame, plus the timing arithmetic.

The clips have a flat background with a moving picture in the middle, and are encoded losslessly
(--crf 0). A change in the HUD area can then only be the HUD, and the middle must match the source
bit for bit.
"""

from __future__ import annotations

import array
import bisect
import cmath
import contextlib
import dataclasses
import functools
import io
import itertools
import json
import math
import operator
import os
import random
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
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
from hud import FREEZE_BADGE, build_cards, make_style, slow_badge
from study import StudyStep

FPS = 30
WIDTH, HEIGHT = 320, 180
MIDDLE = "crop=160:40:80:70"  # between the bars of a 320x180 frame
SHOTS = ((0, 30), (30, 75), (75, 84), (96, 120))  # frames; nothing is annotated over 84-96
HOLD = 15  # frames; --freeze-duration 0.5
# The study video of these shots: 1 and 3 are held because they are fast, 2 is slowed although it is
# not, 4 plays as it is although it is fast.
STUDY = {2: {"study_mode": "slow", "slow_factor": 0.5}, 4: {"study_mode": "normal"}}
HELD, SLOWED = (range(15, 30), range(140, 155)), range(45, 135)  # frames of the study video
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


def annotate(path: Path, spans, language: str = "en", texts=("A plain sentence.",), study=None) -> Path:
    """An annotations file. `study` gives shots their study fields: {shot_id: {...}}."""
    shots = [
        {
            "shot_id": number,
            "start": round(float(start), 3),
            "end": round(float(end), 3),
            "tags": ["Low Angle", "Hard Cut"],
            "explanation": texts[(number - 1) % len(texts)],
            "prompt_keywords": f"shot {number}, 35mm",
            **(study or {}).get(number, {}),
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


def rope_taxonomy(path: Path) -> Path:
    """The bundled taxonomy plus a camera movement of the user's own."""
    own = (
        "\n## Camera Movement\n\n"
        "| Term | Also called | In short | Plain explanation | Prompt keywords |\n| --- | --- | --- | --- | --- |\n"
        "| Rope Swing | Tarzan Shot | camera swings on a rope | The camera flies past. | `rope swing shot` |\n"
    )
    path.write_text(_common.TAXONOMY_PATH.read_text(encoding="utf-8") + own, encoding="utf-8")
    return path


def badged(video: Path) -> list[int]:
    """Frames of a 320x180 video with a badge: light letters at the right end of the top bar."""
    raw = subprocess.run(
        [_common.find_ffmpeg(), "-v", "error", "-nostdin", "-i", str(video), "-an", "-vf",
         "extractplanes=y,crop=70:16:250:0", "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
        capture_output=True, check=True,
    ).stdout
    return [n for n in range(len(raw) // 1120) if max(raw[n * 1120 : (n + 1) * 1120]) > 160]


def stream_seconds(video: Path, stream: str) -> float:
    return float(_common.run([_common.find_ffprobe(), "-v", "error", "-select_streams", stream, "-show_entries",
                              "stream=duration", "-of", "csv=p=0", str(video)]).stdout.strip().strip(","))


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


NORMAL = StudyStep()


def slow(factor: float, held: float = 0, at: float | None = None) -> StudyStep:
    return StudyStep("slow", factor, held, at)


def hold(seconds: float, at: float | None = None) -> StudyStep:
    return StudyStep("freeze", hold=seconds, at=at)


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
        cls.annotations = annotate(cls.folder / "annotations.json", spans, "ko", HOSTILE_TEXTS, STUDY)
        cls.overlay, cls.overlay_log = cls.render("overlay", "--keep-hud", cls.folder / "hud")
        cls.study, cls.study_log = cls.render(
            "study", "--freeze-duration", HOLD / FPS, "--read-speed", 0,
            "--font", cls.font_file, "--keep-hud", cls.folder / "study hud",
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
        self.assertEqual(badged(self.overlay), [])

    def test_overlay_leaves_the_picture_between_the_bars_alone(self):
        # Also proves that no hostile text got out of its bar.
        self.assertEqual(frame_hashes(self.overlay, MIDDLE), frame_hashes(self.source, MIDDLE))

    def test_no_hud_over_a_shot_without_annotation(self):
        gap = frame_hashes(self.overlay)[84:96]
        self.assertEqual(gap, frame_hashes(self.source)[84:96])

    def test_study_holds_slows_and_plays(self):
        """Held shots stop on frames 15 and 80; every frame plays as well, before or after its shot's hold."""
        source = frame_hashes(self.source, MIDDLE)
        expected = [
            *source[:15], *source[15:16] * HOLD, *source[15:30],
            *(source[30 + n // 2] for n in range(90)),
            *source[75:80], *source[80:81] * HOLD, *source[80:],
        ]
        self.assertEqual(frame_hashes(self.study, MIDDLE), expected)
        self.assertEqual(len(set(frame_hashes(self.study)[140:155])), 1, "the frames of a hold are identical")

    def test_study_shows_each_badge_for_its_hold_or_its_slowed_shot(self):
        self.assertEqual(badged(self.study), [*HELD[0], *SLOWED, *HELD[1]])
        self.assertEqual(hud_changes(self.study), [15, 30, 45, 135, 140, 155, 159, 171])

    def test_a_badge_moves_nothing_else(self):
        # The badge sits in the right half of the top bar.
        filters = "drawbox=160:0:160:60:black:fill,drawbox=80:70:160:40:black:fill"
        study, overlay = frame_hashes(self.study, filters), frame_hashes(self.overlay, filters)
        self.assertEqual({study[n] for n in (*range(45), *range(135, 159))}, {overlay[0], overlay[75]})
        self.assertEqual({study[n] for n in SLOWED}, {overlay[30]})

    def test_study_length_and_shape(self):
        before, after = _common.probe_video(self.source), _common.probe_video(self.study)
        self.assertEqual((after.width, after.height, after.fps), (before.width, before.height, before.fps))
        length = (120 + 2 * HOLD + 45) / FPS
        for stream in ("v:0", "a:0"):
            self.assertAlmostEqual(stream_seconds(self.study, stream), length, delta=1 / FPS, msg=stream)

    def test_study_sound_is_silent_during_holds_and_in_sync_after(self):
        levels = loudness(self.study)
        for hold in HELD:
            silence = levels[int(hold.start / FPS * 100) + 4 : int(hold.stop / FPS * 100) - 4]
            self.assertLess(max(silence), 0.002)
        for start, end in ((5, 45), (105, 460), (525, 640)):
            self.assertGreater(min(levels[start:end]), 0.01, "the hum plays between holds")
        self.assertEqual(beeps(loudness(self.source)), [1.5, 2.6])
        # The first beep is in the slowed shot. The second hold, at frame 80, cuts the second one in two.
        expected = ((45 + 2 * 15) / FPS, (135 + 3) / FPS, 155 / FPS)
        for heard, wanted in zip(beeps(levels), expected, strict=True):
            self.assertAlmostEqual(heard, wanted, delta=1 / FPS)
        self.assertGreater(min(levels[254:266]), 0.2, "a beep of 0.1 s lasts 0.2 s at half speed")
        self.assertLess(max(levels[274:455]), 0.1)

    def test_log_names_the_renderer_and_the_font(self):
        self.assertIn(f"renderer: {self.renderer} ", self.overlay_log)
        self.assertIn(self.font.family, self.overlay_log)
        self.assertIn(str(self.font_file), self.study_log)
        self.assertEqual(self.study_log.splitlines()[-1], f"wrote {self.study}")

    def test_keep_hud(self):
        kept = {folder: {path.name for path in (self.folder / folder).iterdir()} for folder in ("hud", "study hud")}
        cards = {"blank.png", *(f"hud_{n:04d}.png" for n in range(1, 5))}
        badges = {"hud_0001_freeze.png", "hud_0002_slow.png", "hud_0003_freeze.png"}
        if self.renderer == "ass":
            cards, badges = {"hud.ass"}, set()
        self.assertEqual(kept, {"hud": cards, "study hud": cards | badges})

    def test_the_prompt_shows_only_when_asked_for(self):
        shown = {}
        for prompt in ("wide shot, 24mm", "macro lens, neon"):
            annotations = annotate(self.folder / "prompt.json", [(0, 1)], study={1: {"prompt_keywords": prompt}})
            for mode in ("overlay", "study"):
                for option in ((), ("--show-prompt",)):
                    out = self.folder / "prompt.mp4"
                    code, _, err = render_here(
                        clip(frames=30, sound=False), annotations, "-o", out, "--mode", mode,
                        "--renderer", self.renderer, "--crf", 0, *option,
                    )
                    self.assertEqual(code, 0, err)
                    shown.setdefault((mode, bool(option)), []).append(frame_hashes(out, "crop=320:90:0:90")[0])
        for mode in ("overlay", "study"):
            hidden, asked_for = shown[mode, False], shown[mode, True]
            self.assertEqual(hidden[0], hidden[1], "another prompt is not even noticed")
            self.assertEqual(len({hidden[0], *asked_for}), 3)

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

    def test_full_range_ycgco_needs_no_scale_for_yuv420p(self):
        annotations = annotate(self.folder / "full.json", [(0, 1)])
        video, out = self.folder / "full.mkv", self.folder / "full.mp4"
        ffmpeg("-f", "lavfi", "-i", "color=s=320x180:d=1", "-vf",
               "format=yuv420p,setparams=colorspace=ycgco:range=full", "-c:v", "ffv1",
               "-color_range", "pc", "-colorspace", "ycgco", video)
        helpers.run_script("render_overlay.py", video, annotations, "-o", out, "--renderer", self.renderer)
        self.assertGreater(max(luma(out, "320:20:0:0")), 150, "light text on black")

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

    def test_a_taxonomy_of_the_users_own_explains_and_slows(self):
        """As if the annotations gave the meaning and the speed themselves."""
        taxonomy = rope_taxonomy(self.folder / "own terms.md")
        tags = {"tags": ["Rope Swing", "Hard Cut"]}
        plain = annotate(self.folder / "own.json", [(0, 0.5), (0.5, 1)], study={1: tags, 2: {"study_mode": "normal"}})
        doc = json.loads(plain.read_text(encoding="utf-8"))
        doc["glossary"] = {"Rope Swing": {"meaning": "camera swings on a rope"}}
        doc["shots"][0].update(study_mode="slow", slow_factor=0.3)
        stated = self.folder / "stated.json"
        stated.write_text(json.dumps(doc), encoding="utf-8")
        frames, logs = [], []
        for annotations, option in ((plain, ("--taxonomy", taxonomy)), (stated, ()), (plain, ())):
            out = self.folder / "own.mp4"
            code, log, err = render_here(clip(frames=30, sound=False), annotations, "-o", out, "--mode", "study",
                                         "--renderer", self.renderer, "--crf", 0, "--read-speed", 0, *option)
            self.assertEqual(code, 0, err)
            frames.append(frame_hashes(out))
            logs.append(re.search(r"study: .*;", log)[0])
        self.assertEqual(logs, ["study: 0 shot(s) held, 1 slowed;"] * 2 + ["study: 1 shot(s) held, 0 slowed;"])
        self.assertEqual(frames[0], frames[1])
        self.assertNotEqual(frames[0][0], frames[2][0], "without it the HUD cannot say what the term means")

    def test_a_slowed_shot_that_is_also_held(self):
        video, corner = clip(frames=30, sound=False), "crop=100:20:220:0"  # where the badge is
        spans, out = [(0, 20 / FPS), (20 / FPS, 1)], self.folder / "both.mp4"
        badges = {}
        for mode, extra in (("slow", {"slow_factor": 0.5}), ("freeze", {})):
            annotations = annotate(self.folder / "both.json", spans, study={
                1: {"study_mode": mode, "freeze_duration": 0.5, **extra}, 2: {"study_mode": "normal"}})
            code, log, err = render_here(video, annotations, "-o", out, "--mode", "study", "--crf", 0,
                                         "--renderer", self.renderer, "--keep-hud", self.folder / f"{mode} and held")
            self.assertEqual(code, 0, err)
            badges[mode] = frame_hashes(out, corner)
            if mode == "slow":
                self.assertIn("study: 0 shot(s) held, 1 slowed (1 of them also held); 1.00 s becomes 2.17 s\n", log)
                source = frame_hashes(video, MIDDLE)
                self.assertEqual(frame_hashes(out, MIDDLE), [
                    *(source[n // 2] for n in range(20)), *source[10:11] * 15,
                    *(source[n // 2] for n in range(20, 40)), *source[20:],
                ])
                self.assertEqual(hud_changes(out), [20, 35, 55])
                self.assertEqual(badged(out), [*range(55)])
        slowed, held = badges["slow"], badges["freeze"][10]
        self.assertEqual([set(slowed[:20]), set(slowed[20:35]), set(slowed[35:55])], [{slowed[0]}, {held}, {slowed[0]}])
        self.assertNotEqual(slowed[0], held)
        kept = {path.name for path in (self.folder / "slow and held").iterdir()}
        self.assertEqual(kept, {"hud.ass"} if self.renderer == "ass" else {
            "blank.png", "hud_0001.png", "hud_0001_slow.png", "hud_0001_freeze.png", "hud_0002.png"})

    def test_a_shot_is_held_on_the_frame_it_names(self):
        """The first frame of the shot, one between (by a time while it is on screen) and the last."""
        video, out = clip(frames=30, sound=False), self.folder / "named.mp4"
        source, normal = frame_hashes(video, MIDDLE), {"study_mode": "normal"}
        for mode, pace in (("freeze", 1), ("slow", 2)):
            for frame, at in ((10, 0.333), (13, 0.455), (19, 0.633)):
                with self.subTest(mode, frame=frame):
                    treated = {"study_mode": mode, "freeze_duration": 0.5, "freeze_at": at}
                    if mode == "slow":
                        treated["slow_factor"] = 0.5
                    annotations = annotate(self.folder / "named.json", [(n / 3, (n + 1) / 3) for n in range(3)],
                                           study={1: normal, 2: treated, 3: normal})
                    code, _, err = render_here(video, annotations, "-o", out, "--mode", "study", "--crf", 0,
                                               "--renderer", self.renderer)
                    self.assertEqual(code, 0, err)
                    begin, end = 10 + pace * (frame - 10), 10 + pace * 10 + 15  # of the hold, and of the shot
                    self.assertEqual(frame_hashes(out, MIDDLE), [
                        *source[:10], *(source[n // pace + 10] for n in range(begin - 10)), *[source[frame]] * 15,
                        *(source[n // pace + 10] for n in range(begin - 10, 10 * pace)), *source[20:],
                    ])
                    self.assertEqual(hud_changes(out), sorted({10, begin, begin + 15, end}))
                    self.assertEqual(badged(out), [*(range(10, end) if mode == "slow" else range(begin, begin + 15))])

    def test_film_rates_are_exact(self):
        for rate in ("24000/1001", "60000/1001"):
            with self.subTest(rate=rate):
                spans = [(a / Fraction(rate), b / Fraction(rate)) for a, b in ((0, 31), (31, 32), (32, 60))]
                slowed = {3: {"study_mode": "slow", "slow_factor": 0.4}}
                annotations = annotate(self.folder / "film.json", spans, study=slowed)
                out = self.folder / "film.mp4"
                helpers.run_script(
                    "render_overlay.py", clip(rate, 60, sound=False), annotations, "-o", out, "--mode", "study",
                    "--renderer", self.renderer, "--crf", 0, "--fast-threshold", 0.1, "--freeze-duration", 0.25,
                    "--read-speed", 0,
                )
                hold = round(Fraction(rate) / 4)
                self.assertEqual(hud_changes(out), [31, 31 + hold, 32 + hold])
                self.assertEqual(badged(out), [*range(31, 31 + hold), *range(32 + hold, 102 + hold)])
                self.assertEqual(len(frame_hashes(out)), 32 + hold + 70)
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
    def render(self, video: Path, spans=((0, 0.5), (0.5, 1)), study=None, **options: object) -> Path:
        out = self.folder / "out.mp4"
        extra = [str(part) for name, value in options.items() for part in (f"--{name.replace('_', '-')}", value)]
        annotations = annotate(self.folder / "a.json", spans, study=study)
        helpers.run_script("render_overlay.py", video, annotations, "-o", out, *extra)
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
                    slowed = {2: {"study_mode": "slow", "slow_factor": 0.25, "freeze_duration": 0.3}}
                    out = self.render(video, spans, slowed, renderer=renderer, crf=0, mode="study", freeze_duration=0.5)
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
                out = self.render(video, spans, crf=0, mode="study", study_auto="off")
                self.assertEqual(hud_changes(out), [lead, lead + 45, lead + 110])
                self.assertEqual(len(frame_hashes(out)), lead + 120)

    def test_sound_stays_with_a_picture_that_starts_late(self):
        video = self.folder / "late.mp4"
        ffmpeg("-i", clip(), "-itsoffset", 0.5, "-i", clip(), "-map", "1:v", "-map", "0:a", "-c", "copy", video)
        spans = [(0.5, 1.5), (1.5, 4.5)]
        out = self.render(video, spans, crf=0, mode="study", freeze_duration=0.5, read_speed=0)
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
             str(annotate(self.folder / "a.json", spans)), "-o", str(out), "--mode", "study", "--freeze-duration", "0.35",
             "--read-speed", "0"],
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
        for mode, hold, options in (
            ("overlay", 0, {}), ("study", Fraction(7, 20), {"freeze_duration": 0.35, "read_speed": 0}),
        ):
            heard = self.clicks(self.render(video, spans, mode=mode, **options))
            for number, (got, start) in enumerate(zip(heard, original, strict=True)):
                held = int(number * hold * FPS + Fraction(1, 2)) / FPS  # by the earlier shots; this one's comes later
                with self.subTest(mode, shot=number + 1):
                    self.assertAlmostEqual(got, start + held, delta=0.002)

    def test_overlay_mode_says_which_options_it_does_not_use(self):
        video, annotations = clip(frames=30, sound=False), annotate(self.folder / "a.json", [(0, 1)])
        given = ("--read-speed", 0, "--slow-factor", 0.4, "--study-auto", "motion")  # the last one is the default
        for mode, options, count in (("overlay", given, 1), ("study", given, 0), ("overlay", (), 0)):
            with self.subTest(mode, options=options):
                code, log, err = render_here(video, annotations, "-o", self.folder / "out.mp4", "--mode", mode, *options)
                self.assertEqual(code, 0, err)
                warnings = [line for line in log.splitlines() if line.startswith("warning: ")]
                self.assertEqual(len(warnings), count)
                for warning in warnings:
                    self.assertRegex(warning, "--study-auto.*--slow-factor.*--read-speed")
                    self.assertNotRegex(warning, "--fast-threshold|--freeze-duration")

    def test_chapters_stay_only_where_they_still_fit(self):
        marks, video = self.folder / "marks.txt", self.folder / "chapters.mp4"
        marks.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/10\nSTART=0\nEND=20\ntitle=a\n"
                         "[CHAPTER]\nTIMEBASE=1/10\nSTART=20\nEND=40\ntitle=b\n")
        ffmpeg("-i", clip(), "-i", marks, "-map", "0", "-map_metadata", "1", "-c", "copy", video)
        for mode, count in (("overlay", 2), ("study", 0)):
            listed = _common.run([_common.find_ffprobe(), "-v", "error", "-show_chapters", "-of", "json",
                                  str(self.render(video, mode=mode))]).stdout
            self.assertEqual(len(json.loads(listed)["chapters"]), count, mode)

    def study_sound(self, video: Path, frames, steps, **changes):
        """The timeline, and the sound that study mode makes for it, before it is encoded."""
        source = dataclasses.replace(self.source_of(video), **changes)
        cards = cards_at(frames, source.rate)
        timeline = render_overlay.study_timeline(source, cards, dict(enumerate(steps, start=1)))
        with contextlib.redirect_stdout(io.StringIO()) as self.log:
            track = render_overlay.Track(render_overlay.study_sound(source, timeline, _common.find_ffmpeg(), self.folder))
        self.addCleanup(track.close)
        self.assertEqual(track.length, round(len(timeline.ticks) / source.rate * track.rate))
        return timeline, track

    def sounding(self, name: str, sound: str, seconds: float, rate: str = "30") -> Path:
        video = self.folder / name
        ffmpeg("-f", "lavfi", "-i", f"color=s=320x180:r={rate}:d={seconds}", "-f", "lavfi", "-i", f"{sound}:d={seconds}",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", video)
        return video

    def test_nothing_sounds_after_the_end_of_the_source_track(self):
        # A decoder that returns more than the container promises, as some do for AAC and Opus.
        _, track = self.study_sound(clip(), [(0, 30), (30, 120)], [hold(0.5), NORMAL], audio_end=Fraction(3))
        self.assertGreater(max(track.read(int(3.4 * 48000), 4800)), 500)
        self.assertEqual(set(track.read(int(3.5 * 48000), track.length - int(3.5 * 48000))), {0})

    def test_a_slowed_tone_keeps_its_pitch_and_its_level(self):
        """A tone of 0.4 s in the middle of a slowed shot, silence around it."""
        video = self.sounding("tone.mkv", "aevalsrc='0.5*sin(2*PI*440*t)*between(t,1.3,1.7)':s=48000", 3)
        for factor in (0.5, 0.4, 0.25):
            with self.subTest(factor):
                _, track = self.study_sound(video, [(0, 30), (30, 60), (60, 90)], [NORMAL, slow(factor), NORMAL])
                samples = track.read(0, track.length)
                levels = [max(map(abs, samples[n : n + 480])) for n in range(0, len(samples) - 479, 480)]
                loud = [n / 100 for n, level in enumerate(levels) if level > 8000]
                for heard, wanted in ((loud[0], 1 + 0.3 / factor), (loud[-1] + 0.01, 1 + 0.7 / factor)):
                    self.assertAlmostEqual(heard, wanted, delta=1 / FPS)
                inside = samples[round((loud[0] + 0.1) * 48000) : round((loud[-1] - 0.1) * 48000)]
                crossings = [n for n in range(1, len(inside)) if inside[n - 1] < 0 <= inside[n]]
                pitch = 48000 * (len(crossings) - 1) / (crossings[-1] - crossings[0])
                self.assertAlmostEqual(pitch, 440, delta=2)
                # Five periods at a time; pieces that do not fit together would cancel out.
                power = [sum(v * v for v in inside[n : n + 545]) for n in range(0, len(inside) - 544, 545)]
                self.assertGreater(min(power) / max(power), 0.9)

    def test_a_slowed_shot_sounds_on_both_sides_of_its_hold(self):
        video = self.sounding("sides.mkv", "aevalsrc='0.5*sin(2*PI*440*t)':s=48000", 2)
        for at, before in ((None, 60), (0.5, 30)):
            with self.subTest(at=at):
                _, track = self.study_sound(video, [(0, 60)], [slow(0.5, held=0.4, at=at)])
                self.assertEqual(track.length, (120 + 12) * 1600)
                self.assertEqual(set(track.read(before * 1600, 12 * 1600)), {0})
                for first, last in ((0, before), (before + 12, 132)):
                    samples = track.read(first * 1600 + 480, (last - first) * 1600 - 960)  # apart from the fades
                    crossings = [n for n in range(1, len(samples)) if samples[n - 1] < 0 <= samples[n]]
                    self.assertAlmostEqual(48000 * (len(crossings) - 1) / (crossings[-1] - crossings[0]), 440, delta=2)
                    power = [sum(v * v for v in samples[n : n + 545]) for n in range(0, len(samples) - 544, 545)]
                    self.assertGreater(min(power) / max(power), 0.9)

    def test_opposite_channels_keep_their_pitch_and_level(self):
        """Added together they are silent, or leave only what is quiet in the middle."""
        for name, middle in (("opposite", "0"), ("with a quiet middle", "0.1*sin(2*PI*130.8*t)")):
            with self.subTest(name):
                sound = f"aevalsrc='0.4*sin(2*PI*440*t)+{middle}|-0.4*sin(2*PI*440*t)+{middle}':s=48000"
                _, track = self.study_sound(self.sounding("opposite.mkv", sound, 2), [(0, 60)], [slow(0.5)])
                samples = track.read(9600, track.length - 19200)
                for n in range(2):
                    channel = samples[n::2].tolist()
                    crossings = [i for i in range(1, len(channel)) if channel[i - 1] < 0 <= channel[i]]
                    pitch = 48000 * (len(crossings) - 1) / (crossings[-1] - crossings[0])
                    self.assertAlmostEqual(pitch, 440, delta=2)
                    # The strength of the tone in each tenth of a second, 44 periods.
                    for start in range(0, len(channel) - 4799, 4800):
                        waves = (cmath.exp(-2j * math.pi * 440 * i / 48000) for i in range(4800))
                        level = 2 * abs(sum(map(operator.mul, channel[start : start + 4800], waves))) / 4800 / 32768
                        self.assertAlmostEqual(level, 0.4, delta=0.02)

    def test_a_long_slowed_stretch_reports_its_progress(self):
        video = self.sounding("steps.mkv", "sine=r=48000", 2)
        for step, quarters in ((slow(0.5), ["25", "50", "75"]), (hold(1), [])):
            with self.subTest(step.mode):
                self.study_sound(video, [(0, 60)], [step])
                log = self.log.getvalue()
                self.assertEqual(re.findall(r"(?m)^  slowed sound: (\d+)% \(\d+ of 120 frames\)$", log), quarters)
                self.assertEqual(log.count("\n"), len(quarters))

    def test_no_clicks_where_holds_and_slowed_shots_begin_and_end(self):
        """No step from one sample to the next is larger than the steps of the tone itself."""
        video = self.sounding("steady.mkv", "aevalsrc='0.5*sin(2*PI*330*t)|0.3*sin(2*PI*330*t+1)':s=48000", 6)
        frames = [(n * 15, n * 15 + 15) for n in range(12)]
        steps = [NORMAL, slow(0.5), hold(0.4), slow(0.3, held=0.3), slow(0.7), hold(0.2)] * 2
        for shot, frame in ((2, 0), (3, 14), (8, 14), (9, 0)):  # held on their first or last frame
            steps[shot] = dataclasses.replace(steps[shot], at=(shot * 15 + frame) / FPS)
        timeline, track = self.study_sound(video, frames, steps)
        for channel, level in enumerate((0.5, 0.3)):
            samples = track.read(0, track.length)[channel :: track.channels]
            steepest = max(abs(b - a) for a, b in itertools.pairwise(samples))
            self.assertLess(steepest, 1.05 * level * 32768 * 2 * math.pi * 330 / 48000 + 2)
        held = [piece for piece in timeline.pieces if piece.held]
        self.assertEqual(len(held), 6)
        for piece in held:
            silence = track.read(piece.first * 1600, (piece.last - piece.first) * 1600)
            self.assertEqual(set(silence), {0})

    def test_sound_never_drifts(self):
        """After any number of holds and slowed shots, a shot at normal speed has its own samples in its own place."""
        rate = Fraction(24000, 1001)
        video = self.sounding("noise.mkv", "anoisesrc=a=0.3:seed=3:r=48000", 15.1, "24000/1001")  # 2002 samples a frame
        frames = [(n * 3, n * 3 + 3) for n in range(120)]
        steps = [slow(0.4), hold(0.13), NORMAL] * 40
        _, track = self.study_sound(video, frames, steps)
        original = self.folder / "original.wav"
        ffmpeg("-i", video, "-c:a", "pcm_s16le", original)
        with contextlib.closing(render_overlay.Track(original)) as source:
            for n in range(40):
                # So far: n + 1 shots of 3 frames that last 8 (7.5, to the even frame), as many holds, n others.
                held = math.floor((n + 1) * Fraction(13, 100) * rate + Fraction(1, 2))
                first = (n + 1) * (8 + 3) + n * 3 + held
                self.assertEqual(track.read(first * 2002, 3 * 2002), source.read((9 * n + 6) * 2002, 3 * 2002),
                                 f"shot {3 * n + 3}")

    def test_every_channel_is_slowed_alike(self):
        for layout, channels in (("mono", 1), ("stereo", 2), ("5.1", 6)):
            with self.subTest(layout):
                tones = "|".join(f"0.4*sin(2*PI*300*t+{n})" for n in range(channels))
                video = self.sounding("channels.mkv", f"aevalsrc='{tones}':s=48000:c={layout}", 2)
                _, track = self.study_sound(video, [(0, 30), (30, 60)], [slow(0.5), NORMAL])
                self.assertEqual(track.channels, channels)
                samples = track.read(24000, 4800)  # 30 periods
                angles = []
                for n in range(channels):
                    parts = [(v * math.cos(math.pi * i / 80), v * math.sin(math.pi * i / 80))
                             for i, v in enumerate(samples[n::channels])]
                    angles.append(math.atan2(*(sum(part) for part in zip(*parts))))
                for n, angle in enumerate(angles):
                    self.assertAlmostEqual(math.remainder(angle - angles[0] - n, 2 * math.pi), 0, delta=0.05)
                out = self.render(video, [(0, 1), (1, 2)], study_auto="slow", mode="study")
                listed = _common.run([_common.find_ffprobe(), "-v", "error", "-select_streams", "a", "-show_entries",
                                      "stream=channels,channel_layout", "-of", "csv=p=0", str(out)]).stdout
                self.assertEqual(listed.strip(), f"{channels},{layout}")

    def test_what_the_automatic_rules_do(self):
        """Shot 1 is fast with a camera movement, shot 2 fast without, shot 3 long, shot 4 says what it wants."""
        moving, still = {"tags": ["Whip Pan", "Hard Cut"]}, {"tags": ["Close-Up", "Hard Cut"]}
        stated = {**moving, "study_mode": "freeze", "freeze_duration": 0.2}
        path = annotate(self.folder / "a.json", [(0, 0.5), (0.5, 1), (1, 3), (3, 4)],
                        study={1: moving, 2: still, 3: moving, 4: stated})
        slower = 0.5 / 0.3 - 0.5  # half speed would leave 0.5 s too short to read
        for option, held, slowed, seconds in (
            ((), 2, 1, 4.2 + slower + 1.5),
            (("--study-auto", "motion"), 2, 1, 4.2 + slower + 1.5),
            (("--study-auto", "freeze"), 3, 0, 4.2 + 2 * 1.5),
            (("--study-auto", "slow"), 1, 2, 4.2 + 2 * slower),
            (("--study-auto", "off"), 1, 0, 4.2),
        ):
            with self.subTest(option):
                out = self.folder / "out.mp4"
                code, log, err = render_here(
                    clip(sound=False), path, "-o", out, "--mode", "study", "--read-speed", 0, *option)
                self.assertEqual(code, 0, err)
                self.assertIn(f"study: {held} shot(s) held, {slowed} slowed; 4.00 s becomes {seconds:.2f} s\n", log)
                self.assertAlmostEqual(_common.probe_video(out).duration, seconds, delta=0.01)


    def test_shots_stay_until_their_text_is_read(self):
        """Four shots of a second: 1 and 2 are held, 3 and 4 slowed to two seconds; 1 and 3 have little text."""
        short, long = "짧다.", "카메라가 옆으로 빠르게 돌아가면서 두 사람 사이의 거리와 긴장감을 한 번에 보여 준다."
        still, moving = {"tags": ["Close-Up", "Hard Cut"]}, {"tags": ["Whip Pan", "Hard Cut"]}
        automatic = {1: still, 2: still, 3: moving, 4: moving}
        stated = automatic | {2: {**still, "study_mode": "freeze", "freeze_duration": 0.4},
                              4: {**moving, "study_mode": "slow", "freeze_duration": 0.7}}
        columns = _common.display_width(long) + len("Whip Pan  ·  Hard Cut")
        self.assertGreater(columns, 90)
        plans, plan_study = [], render_overlay.plan_study

        def plan(*args, **options):
            plans.append(plan_study(*args, **options))
            return plans[-1]

        for study, options, holds in (
            (automatic, (), [1.5, columns / 30 - 1, 0, columns / 30 - 2]),
            (automatic, ("--read-speed", 15), [1.5, columns / 15 - 1, 0, columns / 15 - 2]),
            (automatic, ("--read-speed", 0), [1.5, 1.5, 0, 0]),
            (stated, (), [1.5, 0.4, 0, 0.7]),
        ):
            with self.subTest(options, stated=study is stated):
                annotations = annotate(self.folder / "a.json", [(n, n + 1) for n in range(4)], "ko", (short, long), study)
                with mock.patch.object(render_overlay, "plan_study", plan):
                    code, log, err = render_here(
                        clip(sound=False), annotations, "-o", self.folder / "out.mp4", "--mode", "study", *options)
                self.assertEqual(code, 0, err)
                for number, wanted in enumerate(holds, start=1):
                    self.assertAlmostEqual(plans[-1][number].hold, wanted, delta=0.001)
                self.assertIn("study: 2 shot(s) held, 2 slowed" + (" (1 of them also held);" if holds[3] else ";"), log)
                self.assertAlmostEqual(_common.probe_video(self.folder / "out.mp4").duration, 6 + sum(holds), delta=1 / FPS)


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
            "  *' -progress '*|*' -f wav '*) for last; do :; done; echo started > \"$last\"; "
            f"echo $$ > '{self.folder}/pid'; exec sleep 60 ;;",
        )
        shutil.copyfile(clip(frames=30), self.video)
        temp = self.folder / "temp"
        temp.mkdir()
        before = self.names() | {"pid"}
        for mode, number, code in (("overlay", signal.SIGTERM, 143), ("overlay", signal.SIGHUP, 143),
                                   ("overlay", signal.SIGINT, 130), ("study", signal.SIGINT, 130)):
            with self.subTest(number.name, mode=mode):  # study mode is stopped while it writes the sound
                (self.folder / "pid").unlink(missing_ok=True)
                process = subprocess.Popen(
                    [sys.executable, str(helpers.SCRIPTS / "render_overlay.py"), str(self.video), str(self.annotations),
                     "--ffmpeg", str(tool), "--mode", mode],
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


    @unittest.skipIf(WINDOWS, "os.kill does not send signals on Windows")
    def test_a_signal_while_ffmpeg_starts(self):
        """Neither leaves it running nor waits for it to finish."""
        started = []

        class Popen(subprocess.Popen):
            def __init__(self, *args, **options):
                super().__init__(*args, **options)
                started.append(self.pid)
                if moment == "in Popen":
                    os.kill(os.getpid(), signal.SIGTERM)

        class Thread(threading.Thread):
            def start(self):
                if moment == "before the log is read":
                    os.kill(os.getpid(), signal.SIGTERM)
                super().start()

        for moment in ("in Popen", "before the log is read"):
            with (self.subTest(moment), mock.patch.object(subprocess, "Popen", Popen),
                  mock.patch.object(threading, "Thread", Thread)):
                begin = time.monotonic()
                with self.assertRaises(render_overlay.Stopped), render_overlay._scratch():
                    render_overlay._run_ffmpeg(["sleep", "30"], self.folder, 1)
                self.assertLess(time.monotonic() - begin, 20)
                with self.assertRaises(ProcessLookupError):
                    os.kill(started[-1], 0)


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

    def test_the_taxonomy_given_is_the_one_that_validates(self):
        tags = {"tags": ["Rope Swing", "Tarzan Shot"]}  # two names of one term, but only there
        path = annotate(self.folder / "a.json", [(0, 1)], study={1: tags})
        proc = self.refuse(1, clip(frames=30, sound=False), path, "--taxonomy", rope_taxonomy(self.folder / "own.md"))
        self.assertRegex(proc.stdout, r"(?m)^error: shot 1 \(shots\[0\]\.tags")

    def test_an_unusable_taxonomy(self):
        annotations, empty = annotate(self.folder / "a.json", [(0, 1)]), self.folder / "empty.md"
        empty.write_text("# Nothing here\n", encoding="utf-8")
        for path, message in ((self.folder / "absent.md", "cannot read taxonomy"), (empty, "no terms found in taxonomy")):
            with self.subTest(message):
                stderr = self.refuse(2, clip(frames=30, sound=False), annotations, "--taxonomy", path).stderr
                self.assertRegex(stderr, rf"\Aerror: {message} .*{path.name}.*\n\Z")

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

    def test_numbers_out_of_range(self):
        annotations = annotate(self.folder / "a.json", [(0, 1)])
        for option, values in (("--slow-factor", ("1", "0.05", "0", "nan", "half")),
                               ("--freeze-duration", ("0", "10.5", "nan", "long")),
                               ("--fast-threshold", ("-1", "inf", "nan", "fast")),
                               ("--read-speed", ("-1", "inf", "nan", "fast")),
                               ("--crf", ("-1", "52", "20.5", "abc"))):
            for value in values:
                with self.subTest(option, value=value):
                    proc = self.refuse(2, clip(frames=30, sound=False), annotations, "--mode", "study", option, value)
                    self.assertRegex(proc.stderr, rf"argument {option}: expected a .*, got {value}\n\Z")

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
    """Run an ffmpeg expression made of if(), lt(), min() and ceil() in Python."""
    names = {"_if": lambda test, yes, no: yes if test else no, "lt": lambda a, b: a < b, "min": min, "ceil": math.ceil,
             **variables}
    return eval(re.sub(r"\bif\(", "_if(", expression), {"__builtins__": {}}, names)


class TimelineTests(unittest.TestCase):
    def test_many_holds_add_up_exactly(self):
        for rate in (Fraction(24000, 1001), Fraction(60000, 1001), Fraction(25), Fraction(30)):
            with self.subTest(rate=rate):
                # 150 fast shots of 10 frames between 150 slow ones of 80.
                edges = [n * 90 + part for n in range(150) for part in (0, 10)] + [150 * 90]
                source = fake_source(rate, 150 * 90)
                steps = {n: NORMAL if n % 2 == 0 else hold(1.5) for n in range(1, 301)}
                timeline = render_overlay.study_timeline(source, cards_at(zip(edges, edges[1:]), rate), steps)
                self.assertEqual(len(timeline.ticks), 150 * 90 + round(150 * Fraction(3, 2) * rate))
                holds = [piece for piece in timeline.pieces if piece.held]
                lengths = {hold.last - hold.first for hold in holds}
                self.assertLessEqual(max(lengths) - min(lengths), 1)
                self.assertEqual([hold.start for hold in holds], [n * 90 + 5 for n in range(150)])

    def test_a_slowed_shot_shows_its_frames_in_order(self):
        """Also when it is held on the way, for half a second: that only puts copies of the held frame between them."""
        rate = Fraction(30)
        for factor, frames in itertools.product((0.1, 0.25, 0.3, 0.4, 0.5, 0.66, 0.75, 0.9, 0.99), (1, 2, 3, 4, 7, 45)):
            source, cards = fake_source(rate, 20 + frames), cards_at([(10, 10 + frames)], rate)
            exact, badge = Fraction(str(factor)), slow_badge(factor)
            count, plain = round(frames / exact), []
            middle = min(math.ceil(frames / 2), frames - 1)
            named = [(0.5, (10 + frame) / 30, frame) for frame in {0, frames // 3, frames - 1}]
            for held, at, still in ((0, None, None), (0.5, None, middle), *named):
                with self.subTest(factor=factor, frames=frames, held=held, at=at):
                    timeline = render_overlay.study_timeline(source, cards, {1: slow(factor, held, at)})
                    after = 10 + count + round(held * 30)
                    self.assertEqual(len(timeline.ticks), after + 10)
                    # Where the filter chain puts each frame of the source; `fps` repeats it up to the next one.
                    table = render_overlay._study_chain(source, timeline)[3].removeprefix("setpts='").removesuffix("'")
                    starts = [evaluate(table, PTS=slot) for slot in range(20 + frames)]
                    self.assertEqual(starts[:10] + starts[10 + frames :], [*range(10), *range(after, after + 10)])
                    shown = [bisect.bisect_right(starts, n) - 11 for n in range(10, after)]
                    if not held:
                        plain = shown
                        self.assertEqual([frame for frame, _ in itertools.groupby(plain)], list(range(frames)))
                        if exact <= Fraction(2, 3):
                            self.assertEqual(plain, [math.floor(k * exact) for k in range(count)])
                        self.assertEqual(timeline.spans[0].badges, ((badge, 10, after),))
                        continue
                    before = plain.index(still)
                    self.assertEqual(shown, [*plain[:before], *[still] * 15, *plain[before:]])
                    pause = 10 + before
                    badges = [(badge, 10, pause), (FREEZE_BADGE, pause, pause + 15), (badge, pause + 15, after)]
                    self.assertEqual(timeline.spans[0].badges, tuple(b for b in badges if b[1] < b[2]))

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
                    self.assertEqual(times[render_overlay._held_frame(source, card, begin, end, None)], middle)

    def test_the_frame_on_screen_at_a_time(self):
        uneven = [0, 1500, 3003, 9000, 9100, 21000, 22500, 24000, 25500, 27000]
        for name, pts, unit, rate in (
            ("30", range(10), Fraction(1, 30), Fraction(30)),
            ("film", range(10), Fraction(1001, 24000), Fraction(24000, 1001)),
            ("uneven", uneven, Fraction(1, 90000), Fraction(60)),
        ):
            source = dataclasses.replace(fake_source(rate, 10), pts=pts, time_base=unit)
            times = [float(tick * unit) for tick in pts]
            card = cards_at([(2, 8)], rate)[0]
            for frame in range(2, 8):  # the shot
                between = times[frame] + 0.8 * (times[frame + 1] - times[frame] - render_overlay.KEYFRAME_MARGIN)
                # Three decimals, as annotations have them, can fall just short of the frame they mean.
                for at in (times[frame], round(times[frame], 3), between):
                    with self.subTest(name, frame=frame, at=at):
                        self.assertEqual(render_overlay._held_frame(source, card, 2, 8, at), frame)
            for at, frame in ((times[1], 2), (times[9], 7)):
                with self.subTest(name, outside=at):
                    self.assertEqual(render_overlay._held_frame(source, card, 2, 8, at), frame)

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

    def events(self, explanation: str, badge=FREEZE_BADGE) -> list[str]:
        shot = {"shot_id": 1, "start": 0, "end": 2, "tags": ["Low Angle", "Hard Cut"],
                "explanation": explanation, "prompt_keywords": r"a {\b1} \N, b"}
        card = build_cards({"shots": [shot]})[0]
        timings = [hud_ass.CardTiming(card, 0, 200, ((badge, 50, 100),))]
        text = hud_ass.build_ass(timings, self.style, self.font, show_prompt=True)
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

    def test_a_badge_is_drawn_for_its_time_only(self):
        for badge, shapes in ((FREEZE_BADGE, 2), (slow_badge(0.25), 1)):
            with self.subTest(badge.label):
                shown = [line for line in self.events("plain words", badge) if ",0:00:00.50,0:00:01.00," in line]
                self.assertEqual(sum(r"\p1" in line for line in shown), shapes)
                words = [re.sub(r"\{[^}]*\}", "", line.split(",", 9)[9]) for line in shown[shapes:]]
                self.assertEqual(words, [badge.label])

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
