from pathlib import Path

import numpy as np
import pytest

from vlarux.acceptance.tracking import Frame, Tracker, follow, observe, windows


def test_equal_low_readings_in_one_hold_are_not_two_attempts() -> None:
    # Small aperture fluctuations in the same hold can create equal-prominence minima.
    edge = [30.0] * 15
    grip = [10.0] * 15
    assert windows(edge + grip + [11.0] * 12 + grip + edge, 30, 20) == [(15, 57)]
    assert windows(edge + grip + [24.0] * 12 + grip + edge, 30, 20) == [(15, 30), (42, 57)]


def path(kind: str) -> list[Frame]:
    samples = []
    for i in range(35):
        x = min(30 + 4 * i, 130)
        o = (x, 50)
        if kind == "stationary":
            o = (30, 50)
        elif kind in ("release", "loss") and i >= 12:
            o = (74, 50 + min(40, 6 * (i - 11)))
        samples.append(
            Frame(frame=i, target=None if kind == "hidden" and i >= 12 else o, jaw=(x, 46), size=12)
        )
    return samples


def test_departure_requires_visible_object_and_closed_hand() -> None:
    def check(kind: str, end: int = 31) -> str:
        return follow(path(kind), 0, end, 10).state

    assert check("stationary") == "miss"
    assert check("carried") == "carried"
    assert check("loss") == "separated"
    assert check("hidden") == "unknown"
    assert check("release", 12) == "carried"
    incomplete = path("loss")
    for s in incomplete[11:17]:
        s.target = None
    assert follow(incomplete, 0, 31, 10).state == "unknown"
    invisible = path("stationary")
    for s in invisible:
        s.jaw = None
    assert follow(invisible, 0, 31, 10).state == "unknown"


def test_short_marker_switch_cannot_be_a_drop() -> None:
    carried = path("carried")
    for s in carried[12:16]:
        s.jaw = (113, 10)
    assert follow(carried, 0, 31, 10).state != "separated"


def test_aborted_grasp_requires_later_visible_carry() -> None:
    from vlarux.acceptance.tracking import transfers

    points = path("carried")
    for s in points[:9]:
        s.target = (30, 50)
        s.jaw = (30, 46)
    for s in points[9:]:
        s.target = (30 + 4 * (s.frame - 9), 50)
        s.jaw = (30 + 4 * (s.frame - 9), 46)
    assert transfers(points, [(0, 6), (9, 30)], 10)[0].state == "retry"
    assert transfers(points, [(0, 6)], 10)[0].state == "unknown"
    points[3].target = None
    points[4].target = None
    assert transfers(points, [(0, 6), (9, 30)], 10)[0].state == "unknown"


def test_relative_closure_above_mechanical_stop() -> None:
    assert windows([0.0] * 20 + [30.0] * 10 + [16.0] * 30 + [23.0] * 5 + [0.0] * 20, 10, 30) == [
        (30, 60)
    ]
    assert windows([30.0] * 20 + [0.0] * 20, 10, 30) == []


def test_side_view_requires_elevation_and_an_independent_descent() -> None:
    from vlarux.acceptance.side import assess_side

    def check(kind: str) -> str:
        frames = []
        for i in range(30):
            y = 100 if kind == "static" else 100 - min(26, max(0, i - 5) * 4)
            jaw = y - 7
            if i >= 14:
                if kind != "static":
                    y += min(26, (i - 13) * 9)
                jaw = y - 7 if kind == "lower" else jaw - 5 * (i - 13)
            frames.append(
                Frame(
                    frame=i,
                    target=None if kind == "hidden" and i >= 14 else (40, y),
                    jaw=(40, jaw),
                    size=16,
                )
            )
        return assess_side(frames, [(4, 23)], 15)[0].state

    assert check("drop") == "fall"
    assert check("lower") != "fall"
    assert check("static") != "fall"
    assert check("hidden") != "fall"


def test_slow_landing_with_a_switched_jaw_marker_is_not_a_fall() -> None:
    from vlarux.acceptance.side import assess_side

    points = []
    for i in range(29):
        y = 100 - min(30, max(0, i - 5) * 5) + min(30, max(0, i - 14) * 5)
        jaw = (80, 40) if i >= 15 else (50, y - 8)
        points.append(Frame(frame=i, target=(50, y), jaw=jaw, size=16))
    assert assess_side(points, [(5, 25)], 15)[0].state != "fall"


def test_one_reference_color_ambiguity_and_camera_shift(tmp_path: Path) -> None:
    rng = np.random.default_rng(1)
    image = rng.integers(80, 145, (240, 320, 1), dtype=np.uint8).repeat(3, axis=2)
    image[100:120, 90:110] = [211, 25, 25]
    image[65:99, 82:92] = 250
    tracker = Tracker.build("hash", "ref", 0, image, (90, 100, 20, 20), (82, 65, 10, 34))
    assert tracker == Tracker.model_validate_json(tracker.model_dump_json())
    assert observe(tracker, {0: image}).points[0].target is not None
    multiple = image.copy()
    multiple[120:140, 190:210] = [211, 25, 25]
    assert observe(tracker, {0: multiple}).points[0].target is None
    assert observe(tracker, {0: image, 1: np.roll(image, 20, axis=1)}).unstable
    with pytest.raises(ValueError, match="box"):
        Tracker.build("hash", "ref", 0, image, (290, 20, 44, 24), (82, 65, 10, 34))


def test_tinted_black_jaw_does_not_match_green_payload() -> None:
    image = np.full((240, 320, 3), 120, dtype=np.uint8)
    image[100:120, 90:110] = [41, 174, 125]
    image[75:99, 80:95] = [5, 17, 12]
    tracker = Tracker.build("hash", "one", 0, image, (90, 100, 20, 20), (80, 75, 15, 24))
    assert observe(tracker, {0: image}).points[0].jaw is not None


def test_side_camera_does_not_track_white_print_as_a_finger() -> None:
    image = np.full((240, 320, 3), 110, dtype=np.uint8)
    image[100:120, 90:110] = [210, 25, 25]
    image[106:114, 96:104] = 248
    image[53:70, 80:95] = 250
    tracker = Tracker.build("hash", "one", 0, image, (90, 100, 20, 20), (80, 53, 15, 17))
    tracker.format = "vlarux.side/1"
    jaw = observe(tracker, {0: image}).points[0].jaw
    assert jaw is not None and jaw[1] < 75
