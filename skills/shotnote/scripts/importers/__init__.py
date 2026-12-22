"""Readers for analysis folders written by other video tools (integration mode).

Each importer module exposes:

    NAME: str                        # the value stored in shots.json `source.mode`
    detect(folder: Path) -> bool     # cheap check: does this folder look like the tool's output?
    convert(folder: Path) -> dict    # see `convert` below

Importers only read; none of the tools is a dependency of shotnote.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from types import ModuleType
from typing import Any

from _common import ShotnoteError

_MODULES = {"reav": "importers.reav", "rea-video": "importers.rea_video"}
KINDS = tuple(_MODULES)


def _module(kind: str) -> ModuleType:
    if kind not in _MODULES:
        raise ShotnoteError(f"unknown import format {kind!r}; expected one of {', '.join(KINDS)}")
    return importlib.import_module(_MODULES[kind])


def detect(folder: Path) -> str | None:
    """Name of the tool whose output `folder` holds, or None."""
    for kind in KINDS:
        if _module(kind).detect(folder):
            return kind
    return None


def convert(folder: Path, kind: str) -> dict[str, Any]:
    """Read the tool's timecodes and shot notes.

    Returns {
        "video":    absolute path of the source video when the folder names one that exists, else None,
        "url":      the URL the analysis was made from, or None,
        "duration": video length in seconds when the analysis records it, else None,
        "shots":    [{"start": float, "end": float,
                      "keyframe": absolute path of an existing still for the shot, or None,
                      "hints": {label: text}}, ...]   ordered by start, never overlapping
    }
    Raises ShotnoteError when the folder is recognizably the tool's but holds no usable timecodes.
    """
    return _module(kind).convert(folder)
