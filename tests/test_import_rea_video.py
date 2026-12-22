"""importers/rea_video.py: reading rea-video breakdowns and other VIDEO.md packages."""

from __future__ import annotations

import builtins
import contextlib
import errno
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path, PureWindowsPath
from typing import Any
from unittest import mock

import helpers

import importers
from _common import ShotnoteError, find_ffmpeg, run
from importers import rea_video

FIXTURE = helpers.FIXTURES / "rea_video_sample"

JPEG, PNG, WEBP = b"\xff\xd8\xff\xe0", b"\x89PNG\r\n\x1a\n", b"RIFF\n\0\0\0WEBP"

CARD = """---
videomd: 1
name: city-walk
description: >-
  A two-shot city walk: a crossing at dusk,
  then a lit shopfront.
source: {file: city-walk.mp4, url: "https://example.com/v/1?a=b", duration: 8.0}
shots: 2
lang: en
---

# city-walk.mp4
"""


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.folder = self.root / "analyses" / "package"
        self.folder.mkdir(parents=True)
        # Keeps rea-video's own index of source videos on this machine out of the tests.
        environment = mock.patch.dict(os.environ, {"REA_VIDEO_HOME": str(self.root / "rea-home")})
        environment.start()
        self.addCleanup(environment.stop)

    def write(self, **files: Any) -> Path:
        """Files of a package, named by what they are."""
        names = {
            "card": "VIDEO.md", "timeline": "video/timeline.md", "part1": "video/timeline/01.md",
            "part2": "video/timeline/02.md", "shot1": "video/shots/01.md", "shot2": "video/shots/02.md",
            "breakdown": "breakdown.json", "report": "report.md",
        }
        for name, content in files.items():
            path = self.folder / names[name]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return self.folder

    def fixture_without(self, *names: str) -> Path:
        shutil.copytree(FIXTURE, self.folder, dirs_exist_ok=True)
        for name in names:
            path = self.folder / name
            shutil.rmtree(path) if path.is_dir() else path.unlink()
        return self.folder

    def link(self, name: str, target: str | Path) -> Path:
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.symlink_to(target)
        except OSError as exc:
            self.skipTest(f"links cannot be made here: {exc}")
        return path

    def read(self) -> tuple[dict[str, Any] | None, str, list[str]]:
        """The result (None for a ShotnoteError), what was printed, and every path the file system was asked about."""
        asked: list[str] = []

        def spy(module: Any, name: str) -> Any:
            real = getattr(module, name)

            def call(path: Any, *args: Any, **kwargs: Any) -> Any:
                asked.append(str(path))
                return real(path, *args, **kwargs)
            return mock.patch.object(module, name, call)

        printed = io.StringIO()
        with spy(os, "stat"), spy(os, "lstat"), spy(os, "readlink"), spy(os, "listdir"), spy(os, "scandir"), \
                spy(builtins, "open"), contextlib.redirect_stdout(printed):
            try:
                result = rea_video.convert(self.folder)
            except ShotnoteError:
                result = None
        self.assertTrue(asked, "the spies saw nothing")
        return result, printed.getvalue(), asked

    def assert_sample_shots(self, result: dict[str, Any]) -> None:
        cuts = helpers.sample_cuts()
        self.assertEqual(len(result["shots"]), len(cuts))
        for shot, cut in zip(result["shots"], cuts):
            self.assertAlmostEqual(shot["start"], cut["start"], delta=0.05)
            self.assertAlmostEqual(shot["end"], cut["end"], delta=0.05)

    def times(self) -> list[tuple[float, float]]:
        return [(shot["start"], shot["end"]) for shot in rea_video.convert(self.folder)["shots"]]


class Detect(Case):
    def test_fixture(self) -> None:
        self.assertTrue(rea_video.detect(FIXTURE))
        self.assertEqual(importers.detect(FIXTURE), rea_video.NAME)

    def test_empty_and_missing_folders(self) -> None:
        self.assertFalse(rea_video.detect(self.folder))
        self.assertFalse(rea_video.detect(self.folder / "missing"))

    def test_reav_folder(self) -> None:
        (self.folder / "summary.md").write_text("# Measured summary\n", encoding="utf-8")
        (self.folder / "board.json").write_text('{"beat_sheet": [], "recipe": []}', encoding="utf-8")
        self.assertFalse(rea_video.detect(self.folder))

    def test_partly_copied_folders(self) -> None:
        for kept in ("breakdown.json", "report.md"):
            with self.subTest(kept), tempfile.TemporaryDirectory() as folder:
                shutil.copy(FIXTURE / kept, folder)
                self.assertTrue(rea_video.detect(Path(folder)))

    def test_other_tools_files_of_the_same_name(self) -> None:
        self.write(breakdown={"schema": "budget.v2", "shots": []}, report="# Quarterly report\n")
        self.assertFalse(rea_video.detect(self.folder))


class Fixture(Case):
    """Each source of shot times in turn, by taking away the better ones."""

    def test_breakdown_json(self) -> None:
        result = rea_video.convert(FIXTURE)
        self.assertEqual(set(result), {"video", "url", "duration", "shots"})
        self.assert_sample_shots(result)
        self.assertEqual(result["duration"], 10.0)
        self.assertIsNone(result["video"])
        self.assertIsNone(result["url"])
        for number, shot in enumerate(result["shots"], 1):
            self.assertEqual(shot["keyframe"], str((FIXTURE / f"shots/shot_{number:03d}_first.jpg").resolve()))
        fractal = result["shots"][3]["hints"]
        self.assertTrue(fractal["description"].startswith("A Mandelbrot fractal"))
        self.assertEqual(fractal["story"], "turn: Break the pattern with an organic shape")
        self.assertEqual(fractal["camera"], "push-in; planar zoom pan")
        self.assertEqual(fractal["likely_made_with"], "code / template render 72%")
        self.assertIn("slow push in", fractal["video_prompt"])
        self.assertEqual(result["shots"][2]["hints"]["transition"], "fade 1.5 s")
        self.assertNotIn("transition", fractal)

    def test_shot_files(self) -> None:
        folder = self.fixture_without("breakdown.json", "report.md", "video/timeline.md")
        result = rea_video.convert(folder)
        self.assert_sample_shots(result)
        self.assertEqual(result["duration"], 10.0)
        fractal = result["shots"][3]
        self.assertTrue(fractal["keyframe"].endswith("shot_004_first.jpg"))
        self.assertTrue(fractal["hints"]["description"].endswith("slowly toward the centre."))
        self.assertEqual(fractal["hints"]["camera"], "planar zoom pan")
        self.assertIn("slow push in", fractal["hints"]["video_prompt"])

    def test_timeline_lines(self) -> None:
        result = rea_video.convert(self.fixture_without("breakdown.json", "report.md", "video/shots"))
        self.assert_sample_shots(result)
        fractal = result["shots"][3]
        self.assertTrue(fractal["keyframe"].endswith("shot_004_first.jpg"))
        self.assertEqual(fractal["hints"]["camera"], "whole-frame zoom / pan")
        self.assertTrue(fractal["hints"]["story"].startswith("turn, Break the pattern"))

    def test_timeline_completes_missing_shot_files(self) -> None:
        folder = self.fixture_without("breakdown.json", "report.md", "video/shots/05.md")
        result = rea_video.convert(folder)
        self.assert_sample_shots(result)
        # The full sentence from the shot file, where there is one, over the shortened one in the timeline.
        self.assertTrue(result["shots"][3]["hints"]["description"].endswith("toward the centre."))
        self.assertTrue(result["shots"][4]["hints"]["description"].endswith("…"))

    def test_report_headings(self) -> None:
        result = rea_video.convert(self.fixture_without("breakdown.json", "video", "VIDEO.md"))
        self.assert_sample_shots(result)
        self.assertIsNone(result["duration"])
        hints = result["shots"][3]["hints"]
        self.assertEqual(hints["likely_made_with"], "code / template render")
        self.assertTrue(hints["description"].endswith("slowly toward the centre."))
        self.assertEqual(hints["camera"], "whole-frame zoom / pan")

    def test_report_table(self) -> None:
        folder = self.fixture_without("breakdown.json", "video", "VIDEO.md")
        text = (folder / "report.md").read_text(encoding="utf-8")
        (folder / "report.md").write_text(text[: text.index("## Appendix")], encoding="utf-8")
        result = rea_video.convert(folder)
        self.assert_sample_shots(result)
        self.assertEqual(result["shots"][3]["hints"]["story"], "turn: Break the pattern with an organic shape")

    def test_incomplete_sources_are_passed_over(self) -> None:
        folder = self.fixture_without("video/timeline.md", "video/shots/05.md")
        (folder / "breakdown.json").write_text('{"schema":"rea_video.breakdown.v1","shots":[{"sta', encoding="utf-8")
        self.assert_sample_shots(rea_video.convert(folder))  # from report.md
        (folder / "report.md").unlink()
        with self.assertRaises(ShotnoteError) as caught:
            rea_video.convert(folder)
        self.assertIn("breakdown.json is not valid JSON", str(caught.exception))
        self.assertIn("times for only 7 of the 8 shots", str(caught.exception))


class Timecodes(Case):
    def test_no_timecodes(self) -> None:
        self.write(card=CARD + "\nTwo shots. The first opens on a crossing.\n")
        with self.assertRaises(ShotnoteError) as caught:
            rea_video.convert(self.folder)
        message = str(caught.exception)
        self.assertIn(str(self.folder), message)
        self.assertIn("breakdown.json: not in the folder", message)
        self.assertIn("rea-video decompose", message)
        self.assertIn("extract_shots.py", message)

    def test_unusable_breakdowns(self) -> None:
        for content, problem in (
            ({"schema": "rea_video.breakdown.v1"}, "no list of shots"),
            ({"shots": []}, "no shot times"),
            ({"shots": [7]}, "shot 1 is not an object"),
            ({"shots": [{"start": 0, "end": 1}, {"start": None, "end": 2}]}, "shot 2 has no usable times"),
            ({"shots": [{"start": 3, "end": 1}]}, "shot 1 has no usable times"),
            ({"shots": [{"start": 0}]}, "shot 1 has no end time"),
            ([], "no list of shots"),
        ):
            with self.subTest(problem), self.assertRaisesRegex(ShotnoteError, problem):
                rea_video.convert(self.write(breakdown=content))

    def test_clock_strings(self) -> None:
        cases = {
            "breakdown": {"shots": [{"start": "0:00.0", "end": "00:00:05,250"}, {"start": "0:05.25", "end": "8s"}]},
            "timeline": "```videomd-timeline\n#01 0:00.0-0:05.25 | seen a\n#02 00:00:05.250-00:00:08 | seen b\n```\n",
            "report": "| # | Time | Picture |\n|---|---|---|\n| 1 | 0:00 – 0:05.25 | a |\n| 2 | 0:05.25 – 0:08 | b |\n",
            "card": CARD + "\n### Shot 1 (0:00 - 0:05.25)\n\nA crossing.\n\n### Shot 2 (0:05.25 - 0:08)\n\nA shop.\n",
        }
        for name, content in cases.items():
            with self.subTest(name):
                shutil.rmtree(self.folder)
                self.write(**{name: content})
                self.assertEqual(self.times(), [(0.0, 5.25), (5.25, 8.0)])

    def test_clock_strings_in_shot_files(self) -> None:
        self.write(
            card=CARD,
            shot1="---\npart: shot\nshot: 1\ntime: ['0:00', 0:05.250]\n---\n",
            shot2='---\npart: shot\nshot: 2\ntime:\n- "00:00:05,250"\n- 8 s\n---\n',
        )
        self.assertEqual(self.times(), [(0.0, 5.25), (5.25, 8.0)])

    def test_rounded_times_meet_without_overlapping(self) -> None:
        self.write(card=CARD.replace("8.0}", "8.04}").replace("shots: 2", "shots: 4"), timeline=(
            "#01 0.0-3.1 | seen a\n#02 3.0-3.0 | seen one frame\n#03 3.0-5.2 | seen b\n#04 5.3-8.0 | seen c\n"
        ))
        self.assertEqual(self.times(), [(0.0, 3.0), (3.0, 5.3), (5.3, 8.04)])

    def test_missing_ends_come_from_the_next_shot_and_the_duration(self) -> None:
        self.write(breakdown={"source": {"duration": 9.5}, "shots": [{"start": 0}, {"start": 4}]})
        self.assertEqual(self.times(), [(0.0, 4.0), (4.0, 9.5)])

    def test_split_timeline(self) -> None:
        self.write(
            card=CARD, timeline="---\npart: timeline\n---\n\nThe timeline is split by scene.\n",
            part1="```videomd-timeline\n#01 0.0-5.0 | seen a\n```\n", part2="```videomd-timeline\n#02 5.0-8.0 | seen b\n```\n",
        )
        self.assertEqual(self.times(), [(0.0, 5.0), (5.0, 8.0)])

    def test_numbers_in_prose_are_not_shots(self) -> None:
        self.write(card=CARD, timeline=(
            "- 3 cuts from 1.2-3.4 s\n- Part 1: shots #1–#9 (0.0–70.0s)\n#S01 0.0-8.0 | shots 1-2\n"
            "**Narrative**: #01 hook → #02-03 proof 4-6\n" + "#" + "1" * 5000 + " 1.0-2.0\n"
        ))
        with self.assertRaisesRegex(ShotnoteError, "no shot times"):
            rea_video.convert(self.folder)


class Notes(Case):
    def test_chinese_breakdown(self) -> None:
        self.write(
            card=CARD.replace("lang: en", "lang: zh"),
            timeline="""---
videomd: 1
part: timeline
shots: 2
tokens: 120
---

# 时间线

每行一个镜头：`#编号 起-止(秒) | 键 值 | …`。键后带 `~` 的是工具推断，不带的是画面里看得到或直接测得的。

```videomd-timeline
#01 0.0-5.2 | story 抓注意、先亮出夜里的路口 | seen 行人穿过… | camera 手持晃动 | overlay 字幕、标题 | made~ 实拍 91% · 次选 AI 生成视频 6% | material~ 用户真实素材 | remake 实拍 · S1
#02 5.2-8.0 | story 给结论 | seen 亮着暖光的店面。 | camera 固定 | transition 叠化 0.4s | made~ 实拍 55% | flag 低置信
```
""",
            shot1="""---
videomd: 1
part: shot
shot: 1
time:
- 0.0
- 5.167
camera: handheld_like
inferred:
  made: live_action
  p: 0.91
keyframes:
- - 0.0
  - first
frames:
  sheet: shots/shot_001.jpg
tokens: 90
---

# 镜头 1 · 0.0–5.2s · 实拍 + 代码/剪辑叠加（字幕、标题）

**画面里看得到的**（可以对照截图核实）
- 画面：行人穿过傍晚的路口，车灯在背景里虚成光斑。
- 拍法/打光：全景；平视；手持
- 文字轨（字幕/bottom）：下班了

**工具推断的制作方式**（是推断，不是看到的）
- 推断：实拍 91%，AI 生成视频 6%（fused）
""",
        )
        first, second = rea_video.convert(self.folder)["shots"]
        self.assertEqual((first["start"], first["end"], second["start"], second["end"]), (0.0, 5.2, 5.2, 8.0))
        self.assertEqual(first["hints"], {
            "story": "抓注意、先亮出夜里的路口",
            "description": "行人穿过傍晚的路口，车灯在背景里虚成光斑。",
            "camera": "手持晃动",
            "framing_and_light": "全景；平视；手持",
            "overlays": "字幕、标题",
            "on_screen_text": "下班了",
            "likely_made_with": "实拍 91% · 次选 AI 生成视频 6%",
            "likely_source": "用户真实素材",
        })
        self.assertEqual(second["hints"]["transition"], "叠化 0.4s")
        self.assertEqual(second["hints"]["needs_check"], "低置信")

    def test_chinese_prose(self) -> None:
        self.write(card=CARD + "\n**镜头1**：0秒–5秒\n\n行人穿过路口。\n\n镜头 2（5秒至8秒）：店面\n")
        shots = rea_video.convert(self.folder)["shots"]
        self.assertEqual([(shot["start"], shot["end"]) for shot in shots], [(0.0, 5.0), (5.0, 8.0)])
        self.assertEqual([shot["hints"]["description"] for shot in shots], ["行人穿过路口。", "店面"])

    def test_what_a_vision_model_and_a_reviewer_said(self) -> None:
        self.write(breakdown={"shots": [{
            "start": 0.0, "end": 2.0, "transition_in": "start",
            "features": {"camera": "smooth_move"},
            "aspects": {
                "framing": {"result": {"shot_size": "medium shot", "camera_angle": "eye level", "position": "centred"}},
                "camera": {"measured": {"move": "pan / track"}, "result": {"support_zh": "moving camera (gimbal)"}},
                "lighting": {"result": {"setup_name": "window light", "key_direction": "from the left", "quality": "soft"}},
                "grade": {"result": {"look": "warm film"}},
            },
            "vlm": {
                "description": "A cup.", "camera_move": "push-in", "overlay_text": ["SALE"],
                "aspects": {"framing": {"shot_size": "close-up"}, "camera": {"lens": "不适用", "speed": "slow motion"}},
                "replication": {"video_prompt": "慢推", "video_prompt_en": "slow push in on a cup"},
            },
            "review": {"description": "A hand\nlifts a cup.", "aspects": {}, "overlay_text": None},
            "base": {"label": "live_action", "label_zh": "live action", "confidence": 0.5, "uncertain": "filmed or AI"},
            "layers": [{"kind": "styled_text"}, {"kind": "styled_text"}, {"kind": "subtitle"}],
        }]})
        self.assertEqual(rea_video.convert(self.folder)["shots"][0]["hints"], {
            "description": "A hand lifts a cup.",
            "framing": "close-up; eye level; centred",
            "camera": "push-in; smooth move; moving camera (gimbal); slow motion",
            "lighting": "window light; from the left; soft",
            "color": "warm film",
            "overlays": "styled text; subtitle",
            "on_screen_text": "SALE",
            "likely_made_with": "live action 50%",
            "video_prompt": "slow push in on a cup",
            "needs_check": "filmed or AI",
        })

    def test_fields_other_producers_use(self) -> None:
        self.write(
            card=CARD,
            shot1="---\nshot: 1\ntime: [0.0, 5.0]\ncamera:\n  rig: virtual\n  moves:\n"
                  "    - {type: orbit, direction: cw, speed: medium, time: [0.0, 4.6]}\n"
                  "    - {type: whip_pan, direction: right}\nlens: [shallow_focus]\n"
                  "speed: {rate: 0.25, ramp: true}\ninferred: {made: x-game_capture, p: 0.61}\n---\n\n"
                  "# Shot 1\n\n## Seen\n\nA city at dusk.\n\n## Inferred\n\nGame capture: no noise.\n",
            shot2="---\nshot: 2\ntime: [5.0, 8.0]\ntransition_in: {type: whip, time: [4.9, 5.2]}\n---\n\n# Shot 2\n\nA shop.\n",
        )
        first, second = rea_video.convert(self.folder)["shots"]
        self.assertEqual(first["hints"], {
            "description": "A city at dusk.",
            "camera": "virtual; orbit cw medium, then whip pan right",
            "lens": "shallow focus",
            "speed": "0.25x speed; ramp",
            "likely_made_with": "game capture 61%",
        })
        self.assertEqual(second["hints"], {"description": "A shop.", "transition": "whip"})

    def test_long_texts_are_cut(self) -> None:
        self.write(breakdown={"shots": [{"start": 0, "end": 1, "vlm": {"description": "word " * 500}}]})
        text = rea_video.convert(self.folder)["shots"][0]["hints"]["description"]
        self.assertLessEqual(len(text), 300)
        self.assertTrue(text.endswith("…"))


class Files(Case):
    TIMELINE = "#01 0.0-5.0 | seen a\n#02 5.0-8.0 | seen b\n"

    def test_url_and_duration_from_the_card(self) -> None:
        result = rea_video.convert(self.write(card=CARD, timeline=self.TIMELINE))
        self.assertEqual(result["url"], "https://example.com/v/1?a=b")
        self.assertEqual(result["duration"], 8.0)
        self.assertIsNone(result["video"])

    def named(self, path: str, index: dict[str, Any] | None = None, still: str | None = None, **source: Any) -> Path:
        """A breakdown of a video at `path`, and what rea-video's index on this machine says."""
        if index is not None:
            home = self.root / "rea-home"
            home.mkdir(exist_ok=True)
            (home / "sources.json").write_text(json.dumps(index), encoding="utf-8")
        return self.write(breakdown={
            "source": {"path": path, "filename": "clip.mp4", "sha256_head": "abc", "duration": 2.0, **source},
            "shots": [{"start": 0.0, "end": 2.0, "assets": {"first_frame": still}}],
        })

    def assert_not_touched(self, name: str) -> None:
        result, printed, asked = self.read()
        self.assertIsNone(result["video"])
        self.assertEqual(printed.count("warning: "), 1, printed)
        self.assertIn(name, printed)
        self.assertIn("--video", printed)
        mark = Path(name).name
        self.assertEqual([path for path in asked if mark in path], [])

    def test_video_inside_the_folder(self) -> None:
        (self.folder / "media").mkdir()
        video = self.folder / "media" / "clip.mp4"
        video.touch()
        self.link("linked.mp4", "media/../media/clip.mp4")
        self.link("absolute.mp4", video)
        for name in ("media/clip.mp4", "media/../media/clip.mp4", "linked.mp4", "absolute.mp4", str(video)):
            with self.subTest(name):
                self.named(name)
                result, printed, _ = self.read()
                self.assertEqual((result["video"], printed), (str(video), ""))

    def test_video_that_is_not_in_the_folder(self) -> None:
        self.named("clip.mp4")
        # A file of that name beside the folder may be another video.
        (self.folder.parent / "clip.mp4").touch()
        result, printed, asked = self.read()
        self.assertEqual((result["video"], printed), (None, ""))
        self.assertNotIn(str(self.folder.parent / "clip.mp4"), asked)

    def test_video_outside_the_folder_is_only_reported(self) -> None:
        private = self.root / "private.mp4"
        private.touch()
        for name in (str(private), "../../private.mp4", "media/../../../private.mp4", f"{self.folder}/../../private.mp4"):
            with self.subTest(name):
                self.named(name)
                self.assert_not_touched(name)
        self.write(breakdown="", card=CARD.replace("city-walk.mp4,", f"{private},"), timeline=self.TIMELINE)
        self.assert_not_touched(str(private))

    def test_network_and_url_names_are_never_touched(self) -> None:
        names = (
            r"\\evil.example\share\private.mp4", "//evil.example/share/private.mp4", r"\\?\UNC\evil.example\s\private.mp4",
            r"\??\UNC\evil.example\s\private.mp4", r"C:\Users\me\private.mp4", "C:private.mp4", r"\private.mp4",
            "https://evil.example/private.mp4", "file:///tmp/private.mp4", "file:/tmp/private.mp4", "smb://evil.example/private.mp4",
        )
        for name in names:
            with self.subTest("named by the analysis", name=name):
                self.named(name)
                self.assert_not_touched(name)
        for name in names:
            with self.subTest("in the index", name=name):
                self.named("clip.mp4", {"abc": name})
                self.assert_not_touched(name)

    def test_a_drive_in_the_middle_of_a_name(self) -> None:
        names = ("media/C:/Users/private.mp4", "media/C:private.mp4", "media/../C:/private.mp4")
        for name in names:
            with self.subTest(name):
                self.named(name)
                self.assert_not_touched(name)
                self.assertEqual([path for path in self.read()[2] if "media" in path or "C:" in path], [])

        home = PureWindowsPath("D:/analysis")
        folder = rea_video._Folder(self.folder)
        folder.path = home
        with mock.patch.object(rea_video, "Path", PureWindowsPath), \
                mock.patch.object(os, "readlink", side_effect=OSError(errno.EINVAL, "not a link")) as asked:
            for name in (*names, "D:/analysis/media/C:/private.mp4"):
                with self.subTest("on Windows", name=name):
                    # Joining a part with a drive drops everything before it.
                    self.assertFalse(home.joinpath(*PureWindowsPath(name.partition("media/")[2]).parts).is_relative_to(home))
                    with self.assertRaisesRegex(ShotnoteError, "outside"):
                        folder.follow(name)
                    asked.assert_not_called()
            for name in ("media/clip.mp4", r"media\clip.mp4", "D:/analysis/media/clip.mp4"):
                with self.subTest("on Windows", name=name):
                    self.assertEqual(folder.follow(name), home / "media" / "clip.mp4")

    def test_links_that_leave_the_folder(self) -> None:
        private = self.root / "private.mp4"
        private.touch()
        for target in (str(private), "../../private.mp4", "//evil.example/share/private.mp4"):
            with self.subTest(target):
                link = self.link("clip.mp4", target)
                self.named("clip.mp4")
                result, printed, asked = self.read()
                link.unlink()
                self.assertIsNone(result["video"])
                self.assertIn("outside", printed)
                self.assertEqual([path for path in asked if "private.mp4" in path], [])
        self.link("media", self.root)
        self.named("media/private.mp4")
        self.assert_not_touched("media/private.mp4")
        self.link("clip.mp4", "clip.mp4")
        self.named("clip.mp4")
        self.assertIn("warning: ", self.read()[1])

    def test_names_no_file_can_have(self) -> None:
        for name in ("a" * 5000, "/" + "a" * 5000, "media/" + "a" * 5000):
            for place in ({"path": name}, {"path": "clip.mp4", "filename": name}, {"path": "clip.mp4", "index": {"abc": "/" + name}}):
                with self.subTest(name[:8], place=[*place]):
                    self.named(**place)
                    result, printed, _ = self.read()
                    self.assertIsNone(result["video"])
                    self.assertEqual(printed.count("warning: "), 1)
                    self.assertLess(len(printed), 800)
                    self.named("clip.mp4", {})
        (self.folder / "shots").mkdir()
        usual = self.folder / "shots/shot_001_first.jpg"
        usual.write_bytes(JPEG)
        for still in ("a" * 5000, "a\0b", "\ud800", r"\\evil.example\share\a.jpg"):
            with self.subTest("still", still=still[:8]):
                self.named("clip.mp4", still=still)
                result, printed, asked = self.read()
                self.assertEqual(result["shots"][0]["keyframe"], str(usual))
                self.assertEqual(printed.count("warning: "), 1)
                self.assertFalse([path for path in asked if "evil.example" in path])

    def test_video_from_rea_videos_own_index(self) -> None:
        video = self.root / "elsewhere.mp4"
        video.touch()
        self.named("clip.mp4", {"abc": str(video)})
        self.assertEqual(self.read()[:2], (rea_video.convert(self.folder), ""))
        self.assertEqual(rea_video.convert(self.folder)["video"], str(video))
        with self.subTest("the index settles which file an outside path means"):
            self.named(str(self.root / "private.mp4"))
            result, printed, _ = self.read()
            self.assertEqual((result["video"], printed), (str(video), ""))
        with self.subTest("without a checksum rea-video files it under name and duration"):
            self.named("clip.mp4", {"clip.mp4:2.0": str(video)}, sha256_head=None)
            self.assertEqual(rea_video.convert(self.folder)["video"], str(video))
        with self.subTest("the entry of another analysis"):
            self.named("clip.mp4", {"clip.mp4:2.0": str(video), "def": str(video)})
            self.assertIsNone(rea_video.convert(self.folder)["video"])
        for index in ({"abc": str(self.root / "gone.mp4")}, {"abc": 7}, {}):
            with self.subTest(index):
                self.named("clip.mp4", index)
                self.assertIsNone(rea_video.convert(self.folder)["video"])
        (self.root / "rea-home/sources.json").write_text("{", encoding="utf-8")
        self.assertIsNone(rea_video.convert(self.folder)["video"])

    def test_rea_videos_home_is_only_read(self) -> None:
        home = self.root / "user"
        home.mkdir()
        environment = {"HOME": str(home), "USERPROFILE": str(home), "REA_VIDEO_HOME": ""}

        def run(number: int) -> dict[str, Any]:
            out = self.root / f"out{number}"
            result = helpers.run_script("extract_shots.py", FIXTURE, "-o", out, env=environment)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads((out / "shots.json").read_text(encoding="utf-8"))

        run(1)
        self.assertEqual(list(home.iterdir()), [])
        source = json.loads((FIXTURE / "breakdown.json").read_text(encoding="utf-8"))["source"]
        index = home / ".rea-video" / "sources.json"
        index.parent.mkdir()
        index.write_text(json.dumps({source["sha256_head"]: str(helpers.sample_video())}), encoding="utf-8")
        before = index.read_bytes(), index.stat().st_mtime_ns, index.parent.stat().st_mtime_ns
        self.assertEqual(run(2)["source"]["video"], str(helpers.sample_video()))
        self.assertEqual((index.read_bytes(), index.stat().st_mtime_ns, index.parent.stat().st_mtime_ns), before)
        self.assertEqual(sorted(home.rglob("*")), [index.parent, index])

    def test_still_choice(self) -> None:
        shot = "---\nshot: 1\ntime: [0.0, 5.0]\nframes: {sheet: frames/01.jpg, first: %s}\n---\n"
        (self.folder / "frames").mkdir()
        (self.folder / "frames/01.jpg").write_bytes(JPEG)
        (self.root / "outside.jpg").write_bytes(JPEG)
        for first in ("frames/missing.jpg", "../../outside.jpg", str(self.root / "outside.jpg")):
            with self.subTest(first):
                self.write(card=CARD, timeline=self.TIMELINE, shot1=shot % first)
                result, printed, asked = self.read()
                self.assertEqual(result["shots"][0]["keyframe"], str(self.folder / "frames/01.jpg"))
                self.assertIsNone(result["shots"][1]["keyframe"])
                self.assertEqual("warning: " in printed, "outside" in first)
                self.assertEqual([path for path in asked if "outside.jpg" in path], [])


class Links(Case):
    """A link counts only when it stays in the folder: a stranger's analysis must not read the user's other files."""

    def setUp(self) -> None:
        super().setUp()
        self.outside = self.root / "outside"
        shutil.copytree(FIXTURE, self.outside)

    def link_outside(self, *names: str) -> None:
        for name in names:
            self.link(name, self.outside / name)

    def assert_outside_untouched(self, asked: list[str]) -> None:
        self.assertEqual([path for path in asked if path.startswith(str(self.outside))], [])

    def test_linked_files_and_directories_are_not_there(self) -> None:
        cases = {
            "breakdown.json": 1, "VIDEO.md": 1, "video/timeline.md": 1, "video/shots/03.md": 1, "video/shots": 1,
            "report.md": 0,  # never needed
        }
        for name, count in cases.items():
            with self.subTest(name):
                shutil.rmtree(self.folder)
                self.fixture_without(name, *({"breakdown.json"} - {name}))
                self.link_outside(name)
                result, printed, asked = self.read()
                self.assert_sample_shots(result)
                self.assert_outside_untouched(asked)
                self.assertEqual(printed.count("\n"), count, printed)
                self.assertEqual(f"{name}: it is outside the analysis folder" in printed, bool(count))
        with self.subTest("the text of the linked shot file"):
            shutil.rmtree(self.folder)
            self.fixture_without("breakdown.json", "video/shots/04.md")
            self.link_outside("video/shots/04.md")
            self.assertNotIn("video_prompt", self.read()[0]["shots"][3]["hints"])

    def test_a_folder_of_nothing_but_links(self) -> None:
        self.link_outside("breakdown.json", "VIDEO.md", "report.md", "video", "shots")
        result, printed, asked = self.read()
        self.assertIsNone(result)
        self.assert_outside_untouched(asked)
        self.assertRegex(printed, r"\Awarning: did not open 6 file\(s\) of the analysis; .*outside.*\n\Z")
        with self.assertRaisesRegex(ShotnoteError, r"breakdown\.json: it is outside"), contextlib.redirect_stdout(io.StringIO()):
            rea_video.convert(self.folder)
        self.assertFalse(rea_video.detect(self.folder))

    def test_links_that_stay_inside(self) -> None:
        self.fixture_without("breakdown.json")
        plain = self.read()[0]
        (self.folder / "kept").mkdir()
        for name in ("VIDEO.md", "video", "shots"):
            (self.folder / name).rename(self.folder / "kept" / name)
            self.link(name, Path("kept", name))
        result, printed, _ = self.read()
        self.assertEqual(printed, "")
        self.assertTrue(rea_video.detect(self.folder))
        for shot, before in zip(result["shots"], plain["shots"], strict=True):
            kept = before["keyframe"].replace(f"{os.sep}shots{os.sep}", f"{os.sep}kept{os.sep}shots{os.sep}")
            self.assertEqual(shot, {**before, "keyframe": kept})

    def test_the_folder_itself_through_a_link(self) -> None:
        self.fixture_without()
        plain, real = self.read()[0], self.folder
        self.folder = self.root / "shortcut"
        self.folder.symlink_to(real)
        self.assertTrue(rea_video.detect(self.folder))
        self.assertEqual(self.read()[:2], (plain, ""))


class Pictures(Case):
    def one_shot(self, still: str) -> None:
        self.write(breakdown={
            "schema": "rea_video.breakdown.v1", "source": {"path": "clip.mp4", "duration": 2.0},
            "shots": [{"start": 0.0, "end": 2.0, "assets": {"first_frame": still}}],
        })

    def test_only_pictures_are_stills(self) -> None:
        cases = {
            "a.jpg": JPEG, "a.png": PNG, "a.webp": WEBP, "misnamed.jpg": PNG,
            "list.png": b"ffconcat version 1.0\n", "list.jpg": b"#EXTM3U\n", "sound.webp": b"RIFF\n\0\0\0WAVE", "empty.jpg": b"",
            "a%d.png": PNG, "a%03d.png": PNG,
        }
        for name, data in cases.items():
            with self.subTest(name):
                (self.folder / name).write_bytes(data)
                self.one_shot(name)
                result, printed, _ = self.read()
                good = data in (JPEG, PNG, WEBP) and "%" not in name
                self.assertEqual(result["shots"][0]["keyframe"], str(self.folder / name) if good else None)
                self.assertEqual(printed.count(f"warning: did not open 1 file(s) of the analysis; the first is {name}: "), not good)

    def test_an_outside_video_never_reaches_the_keyframes(self) -> None:
        outside = self.root / "private.mp4"
        shutil.copyfile(helpers.sample_video(), outside)
        picture = self.root / "private.png"
        run([find_ffmpeg(None), "-hide_banner", "-loglevel", "error", "-i", outside, "-frames:v", "1", picture])
        shutil.copyfile(picture, self.folder / "series%d.png")
        (self.folder / "list.png").write_text("ffconcat version 1.0\nfile part.mp4\n", encoding="utf-8")
        self.link("part.mp4", outside)
        self.link("series1.png", picture)
        for still in ("list.png", "series%d.png"):
            with self.subTest(still):
                self.one_shot(still)
                out = self.root / "out"
                result = helpers.run_script("extract_shots.py", self.folder, "-o", out)
                self.assertEqual([path for path in out.rglob("*") if path.suffix != ".json" and path.is_file()], [])
                self.assertIn(f"the first is {still}: ", result.stdout)
                self.assertIsNone(json.loads((out / "shots.json").read_text(encoding="utf-8"))["shots"][0]["keyframe"])


if __name__ == "__main__":
    unittest.main()
