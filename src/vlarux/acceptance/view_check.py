"""Diagnose a fixed view on calibration footage only. Never emit rankings or decisions."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field

from .adaptive import Profile, calibrate
from .models import Batch, Model, Text, digest
from .tracking import Box, Trace, Tracker, track_variants
from .visual import Frames, read_views


@dataclass
class ViewPictures:
    marked: np.ndarray | None = None
    by_uid: dict[str, Frames] = field(default_factory=dict)


class Shift(Model):
    box: Literal["object", "jaw"]
    dx: int
    dy: int
    changed: list[Text]
    moved_frames: dict[str, int] = Field(default_factory=dict)
    error: str | None = None


class Observation(Model):
    uid: Text
    states: list[str]
    reasons: list[str]
    inspect_frames: list[int]
    pixels: str


class ViewCheck(Model):
    format: Literal["vlarux.view-check/1"] = "vlarux.view-check/1"
    reference_hash: Text
    tracker: Text
    review_successes: list[Text]
    successes: int
    carried: int
    readable: int
    unresolved: dict[str, int]
    duplicate_images: list[Text]
    trials: list[Observation]
    shifts: list[Shift]
    recommendation: Literal["change_view", "inspect", "compare"]


def summarize(ref: Batch, tracks: dict[str, Trace], tracker: str, shifts: list[Shift]) -> ViewCheck:
    counts = Counter[str]()
    pixels = Counter(trace.pixels for trace in tracks.values())
    repeats: list[str] = []
    flagged: list[str] = []
    rows: list[Observation] = []
    carried = readable = successes = 0
    for trial in ref.trials:
        trace = tracks[trial.uid]
        if pixels[trace.pixels] > 1:
            repeats.append(trial.uid)
        states = [a.state for a in trace.events]
        reasons = [a.reason for a in trace.events] or ["no_complete_contraction"]
        if not states:
            counts.update(reasons)
        counts.update(a.reason for a in trace.events if a.state == "unknown")
        readable += int(any(s != "unknown" for s in states))
        if trial.success is True:
            successes += 1
            carried += int("carried" in states)
            if any(state not in ("unknown", "carried") for state in states):
                flagged.append(trial.uid)
        rows.append(
            Observation(
                uid=trial.uid,
                states=list(states),
                reasons=reasons,
                inspect_frames=[a.focus for a in trace.events],
                pixels=trace.pixels,
            )
        )
    needs_review = (
        carried < successes
        or flagged
        or counts
        or repeats
        or any(x.changed or x.moved_frames or x.error for x in shifts)
    )
    return ViewCheck(
        reference_hash=digest(ref),
        tracker=tracker,
        review_successes=flagged,
        successes=successes,
        carried=carried,
        readable=readable,
        unresolved=dict(sorted(counts.items())),
        duplicate_images=repeats,
        trials=rows,
        shifts=shifts,
        recommendation="change_view" if not carried else "inspect" if needs_review else "compare",
    )


def check_view(
    root: Path,
    ref: Batch,
    profile: Profile,
    tracker: Tracker,
    jitter_px: int = 0,
    *,
    samples: ViewPictures | None = None,
) -> ViewCheck:
    """Check that the same marked view produces visible carries on known successful runs."""
    if not 0 <= jitter_px <= 3:
        raise ValueError("Use 0 to 3 pixels in the 320 pixel reference")
    if profile.reference_hash != digest(ref) or tracker.profile != digest(profile):
        raise ValueError("Use the original reference batch, calibration and tracker")
    if calibrate(ref, profile.camera, sensor_max=profile.sensor_max) != profile:
        raise ValueError("Calibration differs from reference data")
    t = next((r for r in ref.trials if r.uid == tracker.reference), None)
    if t is None:
        raise ValueError("Missing marked reference")
    frames: dict[int, np.ndarray] = {}
    read_views(root, [(t, {tracker.frame})], consume=lambda _, images: frames.update(images))

    def build(obj: Box, jaw: Box) -> Tracker:
        cfg = Tracker.build(
            tracker.profile, tracker.reference, tracker.frame, frames[tracker.frame], obj, jaw
        )
        cfg.format = tracker.format
        return cfg

    if build(tracker.object_box, tracker.jaw_box) != tracker:
        raise ValueError("The original reference frame or saved tracker has changed")
    if samples is not None:
        samples.marked = frames[tracker.frame]
    trackers = [tracker]
    shifts: list[Shift] = []
    alternatives: list[tuple[Shift, int]] = []

    # The two color models and the area fully determine tracking for a fixed camera.
    def identity(cfg: Tracker) -> tuple[str, str, float]:
        return digest(cfg.target), digest(cfg.jaw), cfg.area

    keys = {identity(tracker): 0}
    if jitter_px:
        for index, box in enumerate([tracker.object_box, tracker.jaw_box]):
            x, y, w, h = box
            for dx, dy in [(-jitter_px, 0), (jitter_px, 0), (0, -jitter_px), (0, jitter_px)]:
                result = Shift(box="object" if index == 0 else "jaw", dx=dx, dy=dy, changed=[])
                shifts.append(result)
                shifted = (x + dx, y + dy, w, h)
                try:
                    other = (
                        build(shifted, tracker.jaw_box)
                        if index == 0
                        else build(tracker.object_box, shifted)
                    )
                except ValueError as exc:
                    result.error = str(exc)
                    continue
                slot = keys.setdefault(identity(other), len(trackers))
                if slot == len(trackers):
                    trackers.append(other)
                if slot:
                    alternatives.append((result, slot))
    rates = {trial.uid: trial.fps for trial in ref.trials}

    def capture(uid: str, trace: Trace, frames: Frames) -> None:
        if samples is None:
            return
        focus = next(
            (event.focus for event in trace.events if event.state != "carried"),
            trace.events[0].focus if trace.events else max(frames) // 2,
        )
        gap = round(rates[uid] * 0.4)
        chosen = {min(frames, key=lambda i: (abs(i - (focus + d)), i)) for d in [-gap, 0, gap]}
        samples.by_uid[uid] = {i: frames[i] for i in sorted(chosen)}

    outputs = track_variants(
        root,
        ref,
        profile,
        trackers,
        events_only=True,
        sample=capture if samples is not None else None,
    )
    original = outputs[0]
    for result, slot in alternatives:
        for row in ref.trials:
            before = original[row.uid].events
            after = outputs[slot][row.uid].events
            if [e.state for e in before] != [e.state for e in after]:
                result.changed.append(row.uid)
            else:
                movement = max(
                    (abs(a.focus - b.focus) for a, b in zip(before, after, strict=True)), default=0
                )
                if movement:
                    result.moved_frames[row.uid] = movement
    return summarize(ref, original, digest(tracker), shifts)
