"""Sensitivity to a relative delay, never an estimate of actual clock error."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Literal

import numpy as np
from pydantic import Field, model_validator

from .models import Batch, Model, Trial
from .side import assess_side
from .tracking import Trace, Transport, transfers, windows


def delays(frames: int) -> Iterator[int]:
    for n in range(1, frames + 1):
        yield -n
        yield n


def shifted_events(
    trial: Trial, trace: Trace, width: float, side: bool, delay: int
) -> list[Transport]:
    """Positive delay moves aperture samples later. Hold the first/last value at edges."""
    if not trial.gripper or abs(delay) >= len(trial.gripper):
        raise ValueError(f"{trial.uid}: timing check needs a longer gripper trace")
    if trace.unstable:
        return trace.events
    raw = np.asarray(trial.gripper)
    moved = raw[np.clip(np.arange(len(raw)) - delay, 0, len(raw) - 1)]
    analyze = assess_side if side else transfers
    return analyze(trace.points, windows(moved.tolist(), trial.fps, width), trial.fps)


class Delay(Model):
    delay_frames: int
    events: list[Transport]

    def change(self, original: Trace) -> Literal["state", "reason", "focus", "unresolved", "same"]:
        before, after = original.events, self.events
        if original.unstable:
            return "unresolved"
        if [a.state for a in before] != [a.state for a in after]:
            return "state"
        if [a.reason for a in before] != [a.reason for a in after]:
            return "reason"
        if not any(a.state != "unknown" for a in before):
            return "unresolved"
        if [a.focus for a in before] != [a.focus for a in after]:
            return "focus"
        return "same"


class TimingTest(Model):
    frames: int = Field(ge=1)
    runs: dict[str, list[Delay]] = Field(min_length=1)

    @model_validator(mode="after")
    def complete(self) -> TimingTest:
        for uid, row in self.runs.items():
            if len(row) != 2 * self.frames or any(
                test.delay_frames != d for test, d in zip(row, delays(self.frames), strict=True)
            ):
                raise ValueError(f"{uid}: incomplete or unordered timing checks")
        return self

    def alerts(self, tracks: dict[str, Trace]) -> dict[str, Delay]:
        """The first (smallest) offset changing interpretation, excluding focus shifts."""
        flags: dict[str, Delay] = {}
        for uid, row in self.runs.items():
            for test in row:
                if test.change(tracks[uid]) in {"state", "reason"}:
                    flags[uid] = test
                    break
        return flags

    def rows(self, tracks: dict[str, Trace]) -> Iterator[tuple[object, ...]]:
        for uid, row in self.runs.items():
            before = tracks[uid].events
            for test in row:
                yield (
                    uid,
                    test.delay_frames,
                    test.change(tracks[uid]),
                    " ".join(a.state for a in before),
                    " ".join(a.state for a in test.events),
                    " ".join(a.reason for a in before),
                    " ".join(a.reason for a in test.events),
                    " ".join(str(a.focus) for a in before),
                    " ".join(str(a.focus) for a in test.events),
                )


def check_timing(
    batch: Batch, tracks: dict[str, Trace], width: float, side: bool, frames: int
) -> TimingTest:
    return TimingTest(
        frames=frames,
        runs={
            t.uid: [
                Delay(delay_frames=d, events=shifted_events(t, tracks[t.uid], width, side, d))
                for d in delays(frames)
            ]
            for t in batch.trials
        },
    )
