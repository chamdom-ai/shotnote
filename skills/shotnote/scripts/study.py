"""How a study video treats each shot: plays it, holds one of its frames, or slows it down.

A shot's `study_mode` in annotations.json decides. A shot without one follows the automatic
rule: a shot too short to read is held, or slowed when a tag says the camera moves.

A held or slowed shot stays on screen for as long as its HUD text takes to read: the hold is
sized for that, and a slowed shot that is over too soon is also held. The frame that is held
is the shot's middle one, or the one at the shot's `freeze_at`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from _common import FAST_CUT_SECONDS, Taxonomy, display_width
from hud import TERM_SEPARATOR, resolve_terms

STUDY_MODES = ("normal", "freeze", "slow")
AUTO_RULES = ("motion", "freeze", "slow", "off")

DEFAULT_FREEZE_SECONDS = 1.5  # the least a held shot is held
DEFAULT_SLOW_FACTOR = 0.5
DEFAULT_READ_SPEED = 30.0  # display columns of HUD text read per second: 15 Korean characters or 30 Latin letters
HOLD_WORTH_SECONDS = 0.5  # a slowed shot is stopped only when at least this much reading time is missing,
MIN_HOLD_SECONDS = 1.0  # and then for at least this long: a shorter stop reads as a stutter
SLOW_FACTOR_MIN = 0.1  # slower than this is a slide show
FREEZE_SECONDS_MAX = 10.0
SLOW_LADDER = (0.5, 0.4, 0.3, 0.25)  # speeds tried in turn when a slowed shot has no slow_factor
MIN_READ_SECONDS = 1.5  # a slowed shot should stay on screen at least this long

_MOTION_CATEGORY = "camera movement"
_STILL_TERMS = frozenset({"Static Shot"})


@dataclass(frozen=True)
class StudyStep:
    mode: str = "normal"
    factor: float = 1.0  # playback speed of the whole shot; below 1 only when mode is "slow"
    hold: float = 0.0  # seconds one frame is held: always when mode is "freeze", sometimes when "slow"
    at: float | None = None  # source time of the frame that is held; None is the shot's middle frame

    def shown_seconds(self, duration: float) -> float:
        """How long a shot of `duration` seconds stays on screen in the study video."""
        return duration / self.factor + self.hold


def moves_camera(tags: Sequence[str], taxonomy: Taxonomy | None) -> bool:
    """Whether a tag names a camera movement."""
    if taxonomy is None:
        return False
    terms = (taxonomy.lookup(tag) for tag in tags)
    return any(
        term is not None and term.category.casefold() == _MOTION_CATEGORY and term.name not in _STILL_TERMS
        for term in terms
    )


def slow_factor_for(duration: float, fastest: float = DEFAULT_SLOW_FACTOR) -> float:
    """The fastest speed, `fastest` or a slower step of the ladder, that keeps the shot readable."""
    steps = [fastest, *(step for step in SLOW_LADDER if step < fastest)]
    # Rounded, because 0.6 / 0.4 is a hair under 1.5 and so is a duration taken from two timecodes.
    return next((step for step in steps if round(duration / step, 3) >= MIN_READ_SECONDS), steps[-1])


def reading_seconds(
    annotations: Mapping[str, Any], taxonomy: Taxonomy | None = None, speed: float = DEFAULT_READ_SPEED
) -> dict[int, float]:
    """shot_id -> how long the shot's explanation and term line take to read. Empty when `speed` is 0.

    Expects a validated annotations document.
    """
    if speed <= 0:
        return {}
    terms = resolve_terms(dict(annotations), taxonomy)
    return {
        shot["shot_id"]: (
            display_width(shot["explanation"].strip())
            + display_width(TERM_SEPARATOR.join(terms[tag].text for tag in shot["tags"]))
        ) / speed
        for shot in annotations["shots"]
    }


def plan_study(
    shots: Sequence[Mapping[str, Any]],
    taxonomy: Taxonomy | None = None,
    *,
    auto: str = "motion",
    fast_threshold: float = FAST_CUT_SECONDS,
    slow_factor: float = DEFAULT_SLOW_FACTOR,
    freeze_duration: float = DEFAULT_FREEZE_SECONDS,
    read_seconds: Mapping[int, float] | None = None,
) -> dict[int, StudyStep]:
    """shot_id -> what the study video does with it. `shots` are those of a validated annotations document.

    auto: what a shot without `study_mode` gets when it is shorter than `fast_threshold`:
    "motion" slows it if a tag names a camera movement and holds it otherwise, "freeze" always
    holds, "slow" always slows, "off" leaves it alone. Longer shots without `study_mode` play as they are.

    read_seconds: from `reading_seconds`. A held shot without `freeze_duration` is held for
    `freeze_duration` or, if that leaves too little time to read, for as long as reading takes.
    A slowed shot without `freeze_duration` that is over before its text is read is held for the
    rest of that time. No hold sized this way is longer than FREEZE_SECONDS_MAX. Without it, holds
    last `freeze_duration` and slowed shots are not held.
    """
    if auto not in AUTO_RULES:
        raise ValueError(f"auto must be one of {', '.join(AUTO_RULES)}, got {auto!r}")
    steps: dict[int, StudyStep] = {}
    for shot in shots:
        duration = float(shot["end"]) - float(shot["start"])
        needed = (read_seconds or {}).get(shot["shot_id"], 0.0)
        hold = shot.get("freeze_duration")
        at = shot.get("freeze_at")
        at = float(at) if at is not None else None
        mode = shot.get("study_mode")
        if mode is None:
            if auto == "off" or round(duration, 3) >= fast_threshold:
                mode = "normal"
            elif auto == "motion":
                mode = "slow" if moves_camera(shot.get("tags", ()), taxonomy) else "freeze"
            else:
                mode = auto
        if mode == "slow":
            factor = shot.get("slow_factor")
            factor = float(factor) if factor is not None else slow_factor_for(duration, slow_factor)
            if hold is None:
                missing = min(round(needed - duration / factor, 3), FREEZE_SECONDS_MAX)
                hold = max(missing, MIN_HOLD_SECONDS) if missing >= HOLD_WORTH_SECONDS else 0.0
            step = StudyStep("slow", factor=factor, hold=float(hold), at=at if hold else None)
        elif mode == "freeze":
            if hold is None:
                hold = max(freeze_duration, min(round(needed - duration, 3), FREEZE_SECONDS_MAX))
            step = StudyStep("freeze", hold=float(hold), at=at)
        else:
            step = StudyStep()
        steps[shot["shot_id"]] = step
    return steps
