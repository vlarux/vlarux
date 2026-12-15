"""Sensor study controls. No remote access or preexisting release data."""

import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from scripts.contact_bench import event_mask, history_target, summarize
from scripts.contact_features import contact_delta, features, fit, peak


def test_unmarked_sensors_are_relative_to_their_own_reference() -> None:
    def image(n: int) -> bytes:
        with io.BytesIO() as buffer:
            Image.new("RGB", (3, 3), (0, n, 10)).save(buffer, "PNG")
            return buffer.getvalue()

    base, higher = image(102), image(151)
    v = contact_delta([base] * 18 + [higher] * 12 + [base] * 8)
    assert np.all(v[:18] == 0)
    assert np.all(v[-8:] == 0)
    assert np.all(v[18:30] > 0)
    with pytest.raises(ValueError, match="shape"):
        features(np.zeros((60, 26)), np.zeros((60, 26)), np.zeros((60, 33)))


def test_frozen_columns_and_linear_comparison() -> None:
    q = np.zeros((91, 26))
    u = q.copy()
    u[30:60, 2] = 1
    c = np.zeros((91, 34))
    c[31:55, 16] = 100
    xx = features(q, u, c)
    assert xx.keys() == {"motion", "touch", "joint", "speed", "loss"}
    assert np.array_equal(xx["joint"], np.column_stack([xx["motion"], xx["touch"]]))
    assert 40 <= peak(xx["loss"])[1] <= 63
    y = np.zeros(91, dtype=bool)
    y[30:60] = True
    model = fit(xx["joint"], y)
    assert 30 <= peak(model(xx["joint"]))[1] < 60
    with pytest.raises(ValueError, match="both"):
        fit(xx["joint"], np.zeros(91, dtype=bool))


def test_training_cannot_use_target_episodes() -> None:
    with pytest.raises(ValueError, match="history"):
        history_target(Path("not-used.parquet"), 10)
    marked: list[dict[str, int | str]] = [
        {
            "episode_index": 12,
            "failure_type": "slip",
            "failure_type_id": 0,
            "start_frame": 3,
            "end_frame_exclusive": 6,
            "episode_length_frames": 9,
        },
        {
            "episode_index": 12,
            "failure_type": "missed_grasp",
            "failure_type_id": 2,
            "start_frame": 5,
            "end_frame_exclusive": 8,
            "episode_length_frames": 9,
        },
    ]
    assert event_mask(12, 9, marked).tolist() == [False] * 3 + [True] * 5 + [False]
    with pytest.raises(ValueError, match="interval"):
        event_mask(12, 9, [marked[0] | {"end_frame_exclusive": 10}])


def test_duration_ties_and_unseen_sets() -> None:
    from scripts.contact_features import METHODS

    rows = {}
    masks = {}
    for i in range(8):
        rows[i] = {"source": str(i), "frames": "90", "task": "10"}
        for name in METHODS:
            rows[i][name] = str(i)
            rows[i][name + "_frame"] = "0"
        masks[i] = np.arange(90) < (10 if i >= 6 else 0)
    out, groups = summarize(rows, masks)
    assert groups[0]["slots"] == 2
    assert (groups[0]["min_time"], groups[0]["max_time"]) == (0, 2)
    assert groups[0]["joint"] == 2 and groups[0]["time"] == 0
    assert out["test_records"] == 8
    assert out["all_targets"] == 2
    with pytest.raises(ValueError, match="labels"):
        summarize(rows, dict(list(masks.items())[1:]))
