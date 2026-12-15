"""Run from repo root with python -m pytest scripts/test_screening_study.py."""

import numpy as np
import pytest
from scripts.screening_study import (
    clips,
    closures,
    empty_then_open,
    exact_parents,
    grasp_events,
    runs,
)


def test_edges_and_merged_clip_budget() -> None:
    assert runs(np.array([1, 0, 1, 1])) == [(0, 1), (2, 4)]
    assert clips([(0, 1), (10, 11), (29, 30)], 30, 2, False) == [(0, 15), (23, 30)]
    assert clips([(8, 28)], 30, 2, True) == [(2, 12)]
    with pytest.raises(ValueError):
        clips([(0, 6), (5, 7)], 8, 1, False)
    with pytest.raises(ValueError):
        runs(np.array([0, np.nan, 1]))


def test_physical_opening_required_before_another_closure() -> None:
    g = np.array([1, 1, 9, 3, 3, 5, 3, 3, 10, 1, 1])
    assert closures(g, 8, 4, 2) == [3, 9]
    with pytest.raises(ValueError):
        closures(np.array([1, np.nan]), 8, 4, 2)


@pytest.mark.parametrize("fps", [20, 30])
def test_grasp_rule_preserves_physical_duration(fps: int) -> None:
    n = fps // 5
    grip = np.ones(n)
    gap = np.full(15 * fps - n, 9)
    assert grasp_events(np.r_[9, grip, gap, grip], fps) == ([1, 1 + 15 * fps], True)
    assert not grasp_events(np.r_[9, grip, gap, 9, grip], fps)[1]
    assert not grasp_events(np.r_[9, grip, gap, grip[1:]], fps)[1]


def test_basket_filter_excludes_reset_short_openings_and_final_close() -> None:
    opened = np.full(4, 10)
    grip = np.ones(20)
    assert empty_then_open(np.r_[opened, grip, opened, grip], 20) == []
    assert empty_then_open(np.r_[opened, grip, opened, grip, opened], 20) == [28]
    assert empty_then_open(np.r_[opened, grip, opened, grip, opened[:3]], 20) == []


def test_exact_matching_checks_action_and_episode_edges() -> None:
    first = np.arange(90, dtype=np.float32)
    clip = first[11:44]
    across = np.r_[first[-20:], clip[:15]]
    pieces = [first, clip, clip, across, clip[:29], clip]
    starts = np.cumsum([0] + [len(x) for x in pieces[:-1]])
    values = np.concatenate(pieces)[:, None]
    actions = values.copy()
    actions[-1, 0] += 1.0
    assert exact_parents(values, actions, starts).tolist() == [0, 0, 0, 3, 4, 5]
    zeros = np.zeros_like(values)
    assert np.array_equal(exact_parents(zeros, zeros, starts), np.arange(len(starts)))
    with pytest.raises(ValueError):
        exact_parents(values.astype(np.float64), actions, starts)
