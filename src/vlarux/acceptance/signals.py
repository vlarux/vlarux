"""Deterministic gripper evidence. Never interprets a closure as an outcome."""

from itertools import pairwise
from math import ceil

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Grip(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    closed: float
    opened: float
    hold_s: float = Field(default=0.2, gt=0)
    reset_s: float = Field(default=1.0, ge=0)
    horizon_s: float = Field(default=15, gt=0)

    @model_validator(mode="after")
    def check(self) -> "Grip":
        if self.closed >= self.opened:
            raise ValueError("closed must be smaller than opened")
        return self


def spans(flags: np.ndarray, hold: int = 1) -> list[tuple[int, int]]:
    edges = np.flatnonzero(np.diff(flags.astype(int), prepend=0, append=0))
    return [(int(a), int(b)) for a, b in edges.reshape(-1, 2) if b - a >= hold]


def retry_events(values: list[float], fps: float, profile: Grip) -> list[tuple[int, int]]:
    """Return (frame, priority) events. Require another reach, then look for a loaded grip."""
    x = np.asarray(values, dtype=np.float64)
    if x.ndim != 1 or not np.isfinite(x).all() or not fps > 0:
        raise ValueError("Expected finite 1-D readings with a positive sample rate")
    width = profile.opened - profile.closed
    hold = ceil(profile.hold_s * fps)
    opened = spans(x >= profile.opened, hold)
    events: list[tuple[int, int]] = []
    for (_, a), (b, end) in pairwise(opened):
        if a < profile.reset_s * fps or b - a > profile.horizon_s * fps:
            continue
        empty = spans(x[a:b] <= profile.closed, hold)
        if not empty:
            continue
        frame = a + empty[0][0]
        # A later grip that stays wider than empty is independent support.
        # Stop before the next reach or the horizon. A late park has no such hold.
        stop = min(len(x), frame + int(profile.horizon_s * fps))
        after = x[end:stop]
        stable = spans(
            (after > profile.closed) & (after < profile.opened + 1.5 * width), ceil(0.5 * fps)
        )
        loaded = any(
            np.ptp(after[i : i + ceil(0.5 * fps)]) <= width / 2
            for left, right in stable
            for i in range(left, right - ceil(0.5 * fps) + 1)
        )
        score = 1 + int(loaded)
        events.append((frame, score))
    return events


def priority(events: list[tuple[int, int]]) -> int:
    return 2 * min(len(events), 2) + int(any(p == 2 for _, p in events))


def rank_key(score: int, seconds: float, uid: str) -> tuple[int, float, str]:
    return -score, -seconds, uid.zfill(32) if uid.isdecimal() else uid
