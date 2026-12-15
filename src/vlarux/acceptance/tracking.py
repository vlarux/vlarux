"""Evidence of target transport in fixed-camera, single-target recordings."""

from __future__ import annotations

from collections.abc import Callable
from math import ceil, dist, hypot, sqrt
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import BeforeValidator, Field
from scipy.ndimage import median_filter
from scipy.signal import find_peaks

from .adaptive import Profile
from .models import Batch, Model, Text, digest
from .visual import Frames, fingerprint, read_views


def coordinates(v: object) -> object:
    return tuple(v) if isinstance(v, list) else v


XY = Annotated[tuple[float, float], BeforeValidator(coordinates)]
Box = Annotated[tuple[int, int, int, int], BeforeValidator(coordinates)]
State = Literal["miss", "carried", "retry", "separated", "stationary", "fall", "unknown"]
TRANSPORT_PRIOR = (3.0, 3.0, -1.0)


def require_tracking() -> None:
    try:
        import cv2  # noqa: F401
    except ImportError as exc:
        raise ValueError("Tracking requires the vlarux[tracking] extra") from exc


class Paint(Model):
    hue: int = Field(ge=0, lt=180)
    saturation: int = Field(ge=0, le=255)
    value: int = Field(ge=0, le=255)

    @classmethod
    def read(cls, hsv: np.ndarray, box: Box, target: bool) -> Paint:
        x, y, w, h = box
        if min(x, y) < 0 or min(w, h) < 3 or x + w > hsv.shape[1] or y + h > hsv.shape[0]:
            raise ValueError("Invalid box. Use x,y,width,height on the exported reference")
        pixels = hsv[y : y + h, x : x + w].reshape(-1, 3)
        if target:
            pixels = pixels[pixels[:, 1] >= 55]
            if len(pixels) < 0.25 * w * h:
                raise ValueError("Choose a distinctive colored area of the target")
        hue = int(np.argmax(np.bincount(pixels[:, 0], minlength=180)))
        s, v = np.median(pixels[:, 1:], axis=0)
        return cls(hue=hue, saturation=int(s), value=int(v))

    def mask(self, hsv: np.ndarray) -> np.ndarray:
        import cv2

        if self.saturation < 55:
            return cv2.inRange(
                hsv, (0, 0, max(0, self.value - 55)), (179, 95, min(255, self.value + 55))
            )
        # At the black level sensor tint can produce a saturated but meaningless hue.
        if self.value < 40:
            return cv2.inRange(hsv, (0, 0, 0), (179, 255, self.value + 35))
        lo, hi = self.hue - 10, self.hue + 10

        def band(a: int, b: int) -> np.ndarray:
            return cv2.inRange(
                hsv,
                (a, max(45, int(0.47 * self.saturation)), int(0.23 * self.value)),
                (b, 255, 255),
            )

        mask = band(max(0, lo), min(179, hi))
        if lo < 0:
            mask |= band(180 + lo, 179)
        if hi > 179:
            mask |= band(0, hi - 180)
        return mask


class Tracker(Model):
    format: Literal["vlarux.tracker/1", "vlarux.side/1"] = "vlarux.tracker/1"
    profile: Text
    reference: Text
    frame: int = Field(ge=0)
    pixels: Text
    height: int = Field(ge=64, le=640)
    object_box: Box
    jaw_box: Box
    target: Paint
    jaw: Paint
    area: float = Field(gt=0)

    @classmethod
    def build(
        cls, profile: str, uid: str, frame: int, rgb: np.ndarray, object_box: Box, jaw_box: Box
    ) -> Tracker:
        require_tracking()
        import cv2

        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        target = Paint.read(hsv, object_box, True)
        jaw = Paint.read(hsv, jaw_box, False)
        x, y, w, h = object_box
        mask = target.mask(hsv)
        if np.mean(jaw.mask(hsv)[y : y + h, x : x + w] > 0) > 0.30:
            raise ValueError("Object and jaw colors overlap. Mark a different jaw surface")
        labels, stats, _ = components(mask)
        region = labels[y : y + h, x : x + w]
        counts = np.bincount(region.ravel(), minlength=2)
        best = 1 + int(np.argmax(counts[1:]))
        if counts[best] < 0.20 * w * h or stats[best, 4] > 6 * w * h:
            raise ValueError("Reference target is not distinguishable from the background")
        return cls(
            profile=profile,
            reference=uid,
            frame=frame,
            pixels=fingerprint({frame: rgb}),
            height=rgb.shape[0],
            object_box=object_box,
            jaw_box=jaw_box,
            target=target,
            jaw=jaw,
            area=float(stats[best, 4]),
        )


class Frame(Model):
    frame: int
    target: XY | None
    jaw: XY | None
    size: float


class Transport(Model):
    start: int
    end: int
    focus: int
    state: State
    reason: Text
    followed_at: int | None = None


class Trace(Model):
    pixels: Text
    points: list[Frame]
    unstable: bool
    events: list[Transport] = Field(default_factory=list)

    def vector(self) -> list[float]:
        states = [e.state for e in self.events]
        return [
            1.0 if "miss" in states or "retry" in states else 0.5 * float("stationary" in states),
            float("separated" in states or "fall" in states),
            float(bool(states) and all(s == "carried" for s in states)),
        ]

    def adjustment(self) -> float:
        return sum(x * y for x, y in zip(self.vector(), TRANSPORT_PRIOR, strict=True))


def components(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    import cv2

    clean = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    _, labels, stats, centers = cv2.connectedComponentsWithStats(clean)
    return labels, stats, centers


def camera_shift(first: np.ndarray, current: np.ndarray) -> bool:
    """Check for global displacement, ignoring moving foreground outliers."""
    import cv2

    a = cv2.cvtColor(first, cv2.COLOR_RGB2GRAY)
    b = cv2.cvtColor(current, cv2.COLOR_RGB2GRAY)
    pts = cv2.goodFeaturesToTrack(a, 120, 0.006, 9)
    if pts is None or len(pts) < 12:
        return False
    moved, ok, _ = cv2.calcOpticalFlowPyrLK(a, b, pts, pts.copy())
    offsets = (moved - pts)[ok.ravel() == 1].reshape(-1, 2)
    if len(offsets) < 12:
        return False
    shift = np.median(offsets, axis=0)
    if np.linalg.norm(shift) > 3 and np.mean(np.linalg.norm(offsets - shift, axis=1) < 2) > 0.65:
        return True
    return bool(np.mean(cv2.absdiff(a, b) > 30) > 0.65)


def observe(tracker: Tracker, images: Frames) -> Trace:
    require_tracking()
    points = locate(tracker, images)
    initial = images[min(images)]
    unstable = any(
        camera_shift(initial, rgb)
        for i, (_, rgb) in enumerate(sorted(images.items()))
        if i and (i % 3 == 0 or i == len(images) - 1)
    )
    return Trace(pixels=fingerprint(images), points=points, unstable=unstable)


def locate(tracker: Tracker, images: Frames) -> list[Frame]:
    import cv2

    points: list[Frame] = []
    initial = images[min(images)]
    last: XY | None = None
    scale = sqrt(tracker.area)
    for i, (frame, rgb) in enumerate(sorted(images.items())):
        if rgb.shape != (tracker.height, 320, 3):
            raise ValueError("Camera aspect ratio differs from the reference")
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        labels, stats, centers = components(tracker.target.mask(hsv))
        candidates = []
        for idx in range(1, len(stats)):
            x, y = centers[idx]
            area = float(stats[idx, 4])
            if 0.18 * tracker.area <= area <= 3.8 * tracker.area:
                xy = (round(float(x), 2), round(float(y), 2))
                delta = dist(last, xy) / scale if last else 0.0
                if delta <= 3.2:
                    candidates.append(
                        (delta + 0.5 * abs(np.log(area / tracker.area)), xy, area, idx)
                    )
        target: XY | None = None
        jaw: XY | None = None
        size = scale
        candidates.sort()
        if candidates and (len(candidates) == 1 or candidates[1][0] - candidates[0][0] > 0.5):
            _, target, area, component = candidates[0]
            last = target
            size = sqrt(area)
            mask = tracker.jaw.mask(hsv)
            if tracker.format == "vlarux.side/1":
                # White lettering and specular highlights move with the object.
                # Exclude enclosed marks before looking for a separating finger.
                shape = cv2.findNonZero((labels == component).astype(np.uint8))
                if shape is not None:
                    cv2.fillConvexPoly(mask, cv2.convexHull(shape), 0)
            # Exclude static surfaces in the same color as the jaw.
            if i:
                change = cv2.cvtColor(cv2.absdiff(initial, rgb), cv2.COLOR_RGB2GRAY)
                mask[change < 18] = 0
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
            yy, xx = np.nonzero(mask)
            if len(xx) >= 9:
                d2 = (xx - target[0]) ** 2 + (yy - target[1]) ** 2
                near = np.argpartition(d2, 8)[:9]
                jaw = (float(np.median(xx[near])), float(np.median(yy[near])))
        points.append(Frame(frame=frame, target=target, jaw=jaw, size=round(size, 3)))
    return points


def windows(values: list[float], fps: float, width: float) -> list[tuple[int, int]]:
    """A local contraction between two openings, even above the absolute stop."""
    x = median_filter(np.asarray(values), size=2 * int(0.05 * fps) + 1, mode="nearest")
    peaks, _ = find_peaks(-x, prominence=0.13 * width, distance=max(1, 0.20 * fps))
    openings, _ = find_peaks(x, prominence=0.13 * width)
    edges = np.r_[0, openings, len(x) - 1]
    periods = []
    # Equal minima may both have high prominence without a real opening between
    # them. A pair of consecutive openings can delimit at most one attempt.
    for index in np.unique(np.searchsorted(edges, peaks)):
        left, right = int(edges[index - 1]), int(edges[index])
        k = left + int(np.argmin(x[left:right]))
        low = x[k]
        start = left + int(np.flatnonzero(x[left : k + 1] <= low + 0.65 * (x[left] - low))[0])
        end = k + int(np.flatnonzero(x[k : right + 1] >= low + 0.35 * (x[right] - low))[0])
        if min(x[left], x[right]) - low >= 0.13 * width and end - start >= ceil(fps * 0.15):
            periods.append((start, int(end)))
    return periods


def follow(points: list[Frame], start: int, end: int, fps: float) -> Transport:
    """Require sustained, visible proximity AND transport before testing separation."""
    observed = [s for s in points if start - 0.20 * fps <= s.frame < end]
    followed = None

    def result(state: State, why: str, at: int = start) -> Transport:
        return Transport(
            start=start, end=end, state=state, reason=why, focus=at, followed_at=followed
        )

    anchors = [s for s in observed if s.frame <= start + 0.25 * fps and s.target is not None]
    if not anchors:
        return result("unknown", "target_not_visible_at_close")
    anchor = anchors[0]
    assert anchor.target is not None
    scale = max(4.0, anchor.size)
    contact = None
    attached = 0
    away = 0
    departed = 0
    first_far = start
    visible = 0
    travel = []
    previous = None
    last_jaw = None
    continuous = False
    for s in observed:
        if s.target is None:
            attached = away = departed = 0
            continue
        if previous and previous.target is not None:
            gap = (s.frame - previous.frame) / fps
            if dist(previous.target, s.target) > 2.5 * scale or (
                gap > 0.35 and followed is not None
            ):
                return result("unknown", "continuity_lost")
        previous = s
        visible += 1
        moved = dist(s.target, anchor.target) / scale
        travel.append(moved)
        if s.jaw is None:
            attached = away = departed = 0
            continue
        near = dist(s.jaw, s.target) / scale
        linked = (
            last_jaw is not None
            and last_jaw.jaw is not None
            and (s.frame - last_jaw.frame) / fps <= 0.25
            and dist(last_jaw.jaw, s.jaw) < 2.4 * scale
        )
        last_jaw = s
        if near <= 1.55:
            continuous = True
            if contact is None:
                contact = s.jaw
            attached += 1
            away = departed = 0
            if attached >= 3 and moved >= 1.2 and followed is None:
                d = (s.jaw[0] - contact[0], s.jaw[1] - contact[1])
                dot = d[0] * (s.target[0] - anchor.target[0]) + d[1] * (
                    s.target[1] - anchor.target[1]
                )
                if hypot(*d) >= 0.7 * scale and dot > 0.55 * hypot(*d) * moved * scale:
                    followed = s.frame
        else:
            attached = 0
            continuous = continuous and linked
            if near > 2.05 and contact is not None and dist(s.jaw, contact) > 1.4 * scale:
                if not away:
                    first_far = s.frame
                away += 1
                if near < 5:
                    departed += 1
                if (
                    followed is not None
                    and continuous
                    and away >= 3
                    and (end - s.frame) / fps > 0.15
                    and departed >= 1
                ):
                    return result("separated", "visible_divergence_before_open", first_far)
                if (
                    continuous
                    and followed is None
                    and away >= 3
                    and departed >= 1
                    and max(travel) < 0.8
                ):
                    return result("miss", "jaw_left_target_stayed", first_far)
            else:
                away = departed = 0
    if (
        followed is not None
        and previous
        and end - previous.frame <= 0.25 * fps
        and attached >= 2
        and visible >= 0.65 * len(observed)
    ):
        return result("carried", "co_motion_until_open", followed)
    return result("unknown", "insufficient_visible_motion")


def transfers(points: list[Frame], periods: list[tuple[int, int]], fps: float) -> list[Transport]:
    events = [follow(points, a, b, fps) for a, b in periods]
    for attempt, later in zip(events, events[1:], strict=False):
        if (
            attempt.state != "unknown"
            or attempt.followed_at is not None
            or later.followed_at is None
            or later.start - attempt.end > fps * 5
        ):
            continue
        segment = [p for p in points if attempt.start <= p.frame < attempt.end]
        visible = [p for p in segment if p.target is not None and p.jaw is not None]
        if len(visible) < max(3, 0.8 * len(segment)):
            continue
        origin = visible[0].target
        assert origin is not None
        size = visible[0].size
        close = sum(dist(p.jaw, p.target) < 1.65 * size for p in visible if p.jaw and p.target)
        between = [p for p in points if attempt.start <= p.frame <= later.start]
        seen = [p.target for p in between if p.target is not None]
        if (
            close >= 3
            and len(seen) >= 0.8 * len(between)
            and max(dist(x, origin) for x in seen) < 0.8 * size
        ):
            attempt.state = "retry"
            attempt.reason = "stationary_until_next_carry"
    # An offset reach may never bring the jaw close enough to infer contact.
    # Keep this weaker cue separate from a witnessed empty departure.
    if events and all(e.state == "unknown" and e.followed_at is None for e in events):
        seen_points = [p for p in points if p.target is not None]
        if len(seen_points) >= max(8, 0.8 * len(points)):
            start = seen_points[0].target
            assert start is not None
            scale = seen_points[0].size
            shift = [dist(p.target, start) / scale for p in seen_points if p.target]
            near_hand = [dist(p.jaw, start) / scale for p in seen_points if p.jaw]
            if (
                np.percentile(shift, 95) < 0.75
                and max(shift) < 1.3
                and len(near_hand) >= 5
                and min(near_hand) < 3.5
                and max(near_hand) - min(near_hand) > 1.5
            ):
                events[0].state = "stationary"
                events[0].reason = "target_remained_in_place_across_recording"
    return events


def track_batch(root: Path, batch: Batch, profile: Profile, tracker: Tracker) -> dict[str, Trace]:
    return track_variants(root, batch, profile, [tracker])[0]


def track_variants(
    root: Path,
    batch: Batch,
    profile: Profile,
    trackers: list[Tracker],
    *,
    events_only: bool = False,
    sample: Callable[[str, Trace, Frames], None] | None = None,
) -> list[dict[str, Trace]]:
    """Run alternative marks on the same pixels without reopening each recording."""
    require_tracking()
    if not trackers:
        raise ValueError("Provide a tracker")
    first = trackers[0]
    identity = digest(profile)
    for cfg in trackers:
        if cfg.profile != identity or cfg.format != first.format or cfg.height != first.height:
            raise ValueError("Tracker requires the original calibration and camera")
    outputs: list[dict[str, Trace]] = [{} for _ in trackers]
    side = first.format == "vlarux.side/1"
    hz = 15 if side else 10
    by_id = {t.uid: t for t in batch.trials}

    def finish(uid: str, images: Frames) -> None:
        t = by_id[uid]
        if side and t.fps < 12:
            raise ValueError("Side analysis requires at least 12 frames per second")
        periods = windows(t.gripper or [], t.fps, profile.high - profile.low)
        original = observe(first, images)
        for index, cfg in enumerate(trackers):
            trace = (
                original
                if not index
                else Trace(
                    pixels=original.pixels, unstable=original.unstable, points=locate(cfg, images)
                )
            )
            if trace.unstable:
                trace.events = [
                    Transport(start=a, end=b, focus=a, state="unknown", reason="camera_shift")
                    for a, b in periods
                ]
            elif side:
                from .side import assess_side

                trace.events = assess_side(trace.points, periods, t.fps)
            else:
                trace.events = transfers(trace.points, periods, t.fps)
            if not index and sample is not None:
                sample(uid, trace, images)
            if events_only:
                trace.points = []
            outputs[index][uid] = trace

    read_views(
        root,
        (
            (t, set(range(0, t.frames, max(1, int(t.fps / hz) if side else round(t.fps / hz)))))
            for t in batch.trials
        ),
        consume=finish,
    )
    # Decoders finish out of order. Restore input order before serializing any evidence.
    return [{uid: traces[uid] for uid in by_id} for traces in outputs]
