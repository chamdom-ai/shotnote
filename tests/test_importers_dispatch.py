"""importers/__init__.py: picking the reader for an analysis folder. The readers have their own tests."""

from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import helpers  # noqa: F401  (puts the scripts on sys.path)

import importers
from _common import ShotnoteError


class Dispatch(unittest.TestCase):
    def setUp(self) -> None:
        self.calls: list[tuple[str, str, Path]] = []
        self.folder = Path("analysis")

    def register(self, **detects: bool) -> None:
        """Stand-ins for the reader modules, keyed reav / rea_video, until the test ends."""
        modules, names = {}, {}
        for key, detected in detects.items():
            kind = key.replace("_", "-")
            modules[f"fake_{key}"] = self.reader(kind, detected)
            names[kind] = f"fake_{key}"
        for patch in (mock.patch.dict(sys.modules, modules), mock.patch.dict(importers._MODULES, names)):
            patch.start()
            self.addCleanup(patch.stop)

    def reader(self, kind: str, detected: bool) -> types.ModuleType:
        module = types.ModuleType(f"fake {kind}")

        def detect(folder: Path) -> bool:
            self.calls.append(("detect", kind, folder))
            return detected

        def convert(folder: Path) -> dict[str, Any]:
            self.calls.append(("convert", kind, folder))
            return {"video": None, "url": None, "duration": None, "shots": [], "made_by": kind}

        module.detect, module.convert = detect, convert
        return module

    def test_kinds_are_the_source_modes_of_shots_json(self) -> None:
        self.assertEqual(importers.KINDS, ("reav", "rea-video"))

    def test_detect_names_the_matching_tool(self) -> None:
        self.register(reav=False, rea_video=True)
        self.assertEqual(importers.detect(self.folder), "rea-video")
        self.assertEqual(self.calls, [("detect", "reav", self.folder), ("detect", "rea-video", self.folder)])

    def test_detect_stops_at_the_first_match(self) -> None:
        self.register(reav=True, rea_video=True)
        self.assertEqual(importers.detect(self.folder), "reav")
        self.assertEqual(self.calls, [("detect", "reav", self.folder)])

    def test_detect_nothing(self) -> None:
        self.register(reav=False, rea_video=False)
        self.assertIsNone(importers.detect(self.folder))

    def test_convert_uses_only_the_named_reader(self) -> None:
        self.register(reav=True, rea_video=True)
        self.assertEqual(importers.convert(self.folder, "rea-video")["made_by"], "rea-video")
        self.assertEqual(self.calls, [("convert", "rea-video", self.folder)])

    def test_reader_problems_reach_the_caller(self) -> None:
        self.register(reav=True, rea_video=False)
        broken = sys.modules["fake_reav"]
        broken.convert = mock.Mock(side_effect=ShotnoteError("board.json has no timecodes"))
        with self.assertRaisesRegex(ShotnoteError, "board.json has no timecodes"):
            importers.convert(self.folder, "reav")

    def test_unknown_kind(self) -> None:
        for kind in ("vlog", "", "rea_video"):
            with self.subTest(kind), self.assertRaises(ShotnoteError) as caught:
                importers.convert(self.folder, kind)
            self.assertEqual(str(caught.exception), f"unknown import format {kind!r}; expected one of reav, rea-video")

    def test_key_error_inside_a_reader_is_not_called_an_unknown_format(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "fake_crashing_reader.py").write_text("{}['missing']\n", encoding="utf-8")
            with (
                mock.patch.object(sys, "path", [folder, *sys.path]),
                mock.patch.dict(importers._MODULES, {"reav": "fake_crashing_reader"}),
                self.assertRaisesRegex(KeyError, "missing"),
            ):
                importers.convert(self.folder, "reav")


if __name__ == "__main__":
    unittest.main()
