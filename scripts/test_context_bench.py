from itertools import product

import numpy as np
import pytest
from scripts.action_context import Library, Record
from scripts.context_bench import WINDOW, corrected, random_rate, start, tail_probability


def test_windows_use_equal_time_even_at_edges() -> None:
    assert start(0, 80) == 0
    assert start(79, 80) == 80 - WINDOW
    assert random_rate(np.zeros(80)) == 0
    assert random_rate(np.ones(80)) == 1
    y = np.zeros(80)
    y[[0, 79]] = 1
    assert random_rate(y) == pytest.approx(2 / 21)
    with pytest.raises(ValueError):
        start(80, 80)


def test_exact_uniform_null_and_correction() -> None:
    rates = [0.2, 0.4, 0.5, 0.7]
    expected = sum(
        np.prod([p if k else 1 - p for p, k in zip(rates, v, strict=True)])
        for v in product([0, 1], repeat=4)
        if sum(v) >= 2
    )
    assert tail_probability(rates, 2) == pytest.approx(expected)
    assert corrected({1, 2}, {1, 2}) == 1.0
    assert corrected(set(range(6)), set()) == pytest.approx(1 / 32)


def test_local_motion_distinguishes_an_extra_close_before_a_lift() -> None:
    def item(offset: float) -> Record:
        x = np.zeros((180, 6))
        x[:, 0] = np.linspace(1, 15, len(x)) + offset
        x[:, 5] = np.r_[np.full(120, 30.0), np.zeros(60)]
        return Record(x, x.copy())

    known = [item(v / 10) for v in range(5)]
    with pytest.raises(ValueError):
        Library.fit(known[:2])
    lib = Library.fit(known)
    test = item(0.15)
    old = lib.screen(test)
    test.q[35:55, 5] = 0
    test.u[35:55, 5] = 0
    new = lib.screen(test)
    assert new["context"].peak > old["context"].peak
    assert abs(new["context"].focus - 45) < 30
    assert new["closes"].peak > old["closes"].peak
    test.q[0, 5] = np.nan
    with pytest.raises(ValueError):
        Record(test.q, test.u)
