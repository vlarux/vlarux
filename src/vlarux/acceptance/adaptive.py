"""Station-specific calibration and time-localized, label-free features."""

from __future__ import annotations

import hashlib
from math import log1p
from statistics import median
from typing import Literal

import numpy as np
from pydantic import SerializerFunctionWrapHandler, model_serializer

from .models import Batch, Model, Text, Trial, digest
from .signals import Grip, priority, retry_events, spans
from .visual import Frames, fingerprint, revisit

PRIOR = (1.0, 0.85, 0.35, 0.2, 0.35)


class Origin(Model):
    batch: Text
    sources: list[Text]
    traces: list[Text]


class Profile(Model):
    format: Literal["vlarux.calibration/1"] = "vlarux.calibration/1"
    station: Text
    task: Text
    procedure: Text
    camera: Text
    narrow: bool
    reference: Origin
    reference_hash: Text
    low: float
    high: float
    typical_seconds: float
    grip: Grip
    sensor_max: float | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        data: dict[str, object] = handler(self)
        if self.sensor_max is None:
            data.pop("sensor_max", None)
        return data


class Attempt(Model):
    start: int
    end: int
    empty_seconds: float
    held_seconds: float
    samples: list[int]
    return_score: float = 0.0


class Features(Model):
    attempts: list[Attempt]
    view_hash: str | None
    time: float
    empty: float
    held: float
    extra: float
    visual: float
    cycle_score: int | None

    def vector(self) -> list[float]:
        return [self.time, self.empty, self.held, self.extra, self.visual]

    def motion(self) -> float:
        # Repeated short alignment taps should never outvote a sustained empty
        # lift. Two long holds separated by opening suggest a second transfer.
        if self.cycle_score is not None:
            return self.cycle_score * 5.0 + self.time
        return sum(w * v for w, v in zip(PRIOR[:4], self.vector()[:4], strict=True))

    def fusion(self) -> float:
        return self.motion() + PRIOR[4] * self.visual


def provenance(batch: Batch) -> Origin:
    sources: list[str] = []
    traces: list[str] = []
    for t in batch.trials:
        if not t.source or not t.gripper:
            raise ValueError(f"{t.uid}: adaptive scoring needs a source ID and gripper trace")
        sources.append(t.source)
        traces.append(hashlib.sha256(np.asarray(t.gripper, dtype="<f4").tobytes()).hexdigest())
    return Origin(batch=batch.batch, sources=sorted(sources), traces=sorted(traces))


def independent(left: Origin, right: Origin) -> None:
    if (
        left.batch == right.batch
        or set(left.sources).intersection(right.sources)
        or set(left.traces).intersection(right.traces)
    ):
        raise ValueError("Independent batches required: batch, source or action trace reused")


def calibrate(batch: Batch, camera: str, *, sensor_max: float | None = None) -> Profile:
    """Equal weight per recording. Assumes increasing physical aperture."""
    origin = provenance(batch)
    if len(set(origin.sources)) != len(origin.sources) or len(set(origin.traces)) != len(
        origin.traces
    ):
        raise ValueError("Repeated reference source or trace")
    if set(origin.sources).intersection(batch.training_sources or []):
        raise ValueError("Training overlap in calibration")
    ranges = []
    times = []
    for t in batch.trials:
        if sensor_max is not None and t.gripper and max(t.gripper) > sensor_max:
            raise ValueError(f"{t.uid}: readings exceed the specified sensor maximum")
        if t.frames < 2 * t.fps or t.success is not True or not t.gripper:
            continue
        lo, hi = np.percentile(t.gripper, [5, 95])
        if hi > lo:
            ranges.append((float(lo), float(hi)))
            times.append(t.frames / t.fps)
    if len(batch.trials) < 5 or len(ranges) < 0.8 * len(batch.trials):
        raise ValueError("Need five independent references and at least 80% usable recordings")
    low, high = np.median(ranges, axis=0)
    width = high - low
    if width <= 0 or np.any(
        np.median(np.abs(np.asarray(ranges) - [low, high]), axis=0) > 0.25 * width
    ):
        raise ValueError("Inconsistent reference aperture ranges")
    # Some stations spend most of the trial close to the mechanical stop.
    # Empty-hold duration then ceases to distinguish a payload from an empty jaw.
    narrow = bool(
        np.median([np.median(t.gripper) for t in batch.trials if t.success and t.gripper])
        < low + 0.17 * width
    )
    grip = Grip(
        closed=float(low + (0.17 if narrow else 0.12) * width),
        opened=float(low + (0.58 if narrow else 0.45) * width),
    )
    cycles = 0
    for t in batch.trials:
        if not t.gripper or t.success is not True or t.frames < 2 * t.fps:
            continue
        x = np.asarray(t.gripper)
        n = int(np.ceil(grip.hold_s * t.fps))
        opens = spans(x >= grip.opened, n)
        holds = spans(x <= (low + 0.45 * width), n)
        if opens and holds and opens[0][1] <= holds[-1][0]:
            cycles += 1
    if cycles < max(4, 0.6 * len(ranges)):
        raise ValueError("Insufficient opening and closing cycles in reference")
    p = batch.protocol
    return Profile(
        sensor_max=sensor_max,
        station=p.station,
        task=p.task,
        procedure=p.procedure,
        camera=camera,
        narrow=narrow,
        reference=origin,
        reference_hash=digest(batch),
        low=float(low),
        high=float(high),
        grip=grip,
        typical_seconds=median(times),
    )


def attempts(t: Trial, profile: Profile) -> list[Attempt]:
    """Between sustained openings; ignore initial pose and a final parked jaw."""
    x = np.asarray(t.gripper)
    g = profile.grip
    fps = t.fps
    n = max(1, int(np.ceil(g.hold_s * fps)))
    opened = spans(x >= g.opened, n)
    stops = [(a, b) for (_, a), (b, _) in zip(opened, opened[1:], strict=False) if b - a >= n]
    results = []
    for start, end in stops:
        if start < g.reset_s * fps:
            continue
        v = x[start:end]
        empty = spans(v <= g.closed, n)
        held = spans((v > g.closed) & (v < profile.low + 0.5 * (profile.high - profile.low)), n)
        length = max((b - a for a, b in empty), default=0)
        occupied = max((b - a for a, b in held), default=0)
        if not length and not occupied:
            continue
        results.append(
            Attempt(
                start=start,
                end=end,
                empty_seconds=length / fps,
                held_seconds=occupied / fps,
                samples=[],
            )
        )
    for j, event in enumerate(results):
        a = max(0, event.start - n)
        b = (
            results[j + 1].start - n
            if j + 1 < len(results)
            else min(t.frames - 1, event.end + n - 1)
        )
        event.samples = [a, (a + b) // 2, b]
    return results


def describe(t: Trial, profile: Profile, events: list[Attempt], views: Frames | None) -> Features:
    if views is not None:
        for e in events:
            if e.samples:
                a, b, c = e.samples
                e.return_score = revisit(views[a], views[b], views[c])
    longest = max((e.empty_seconds for e in events), default=0.0)
    occupied = sorted((e.held_seconds for e in events), reverse=True)
    return Features(
        attempts=events,
        view_hash=fingerprint(views) if views is not None else None,
        time=min(4.0, t.frames / t.fps / profile.typical_seconds),
        empty=min(1.0, longest / 2.0),
        held=min(1.0, occupied[1] / 3) if len(occupied) > 1 else 0.0,
        extra=log1p(sum(e.empty_seconds >= 1 for e in events)),
        visual=max((e.return_score * min(1.0, e.empty_seconds / 2) for e in events), default=0.0),
        cycle_score=priority(retry_events(t.gripper, t.fps, profile.grip))
        if profile.narrow and t.gripper
        else None,
    )
