"""The promotion guard must hold over every order of tied items, independent of file names."""

from hashlib import sha256
from itertools import combinations, product

from scipy.stats import binomtest

from vlarux.acceptance.feedback import Comparison, Example, compare
from vlarux.acceptance.models import digest


def test_legacy_comparisons_preserve_their_digest() -> None:
    previous = (
        b'{"baseline_hits":0,"budget":5,"degraded":[],"hits":5,'
        b'"losses":0,"p_value":0.03125,"wins":5}'
    )
    compared = Comparison.model_validate_json(previous)
    assert compared.passes()
    assert digest(compared) == sha256(previous).hexdigest()


def possible(score: tuple[int, ...], good: set[int], k: int) -> list[set[int]]:
    threshold = sorted(score, reverse=True)[k - 1]
    fixed = {i for i, s in enumerate(score) if s > threshold}
    tied = {i for i, s in enumerate(score) if s == threshold}
    return [good.intersection(fixed.union(choice)) for choice in combinations(tied, k - len(fixed))]


def table(a: tuple[int, ...], b: tuple[int, ...], good: set[int]) -> list[Example]:
    return [
        Example(
            uid=str(i),
            vector=[float(a[i]), 0.0, 0.0, 0.0, 0.0],
            positive=i in good,
            seconds=1.0,
            condition="station",
            current=b[i],
        )
        for i in range(len(a))
    ]


def test_id_order_cannot_decide_whether_to_replace_duration() -> None:
    n = 40
    rows = table(tuple(range(n)), (0,) * n, set(range(30, 40)))
    compared = compare(rows, [1.0, 0.0, 0.0, 0.0, 0.0], 0.25, True)
    assert (compared.hits, compared.baseline_hits) == (10, 0)
    assert compared.p_value < 0.001
    assert compared.tie_check is not None
    assert compared.tie_check.minimum_gain == 0
    assert not compared.passes()
    robust = compare(rows, [1.0, 0.0, 0.0, 0.0, 0.0], 0.25, False)
    assert not robust.passes()


def test_tie_guard_matches_enumeration_of_every_equal_score_selection() -> None:
    # Both rankings can have overlapping tie blocks and mandatory positives.
    inputs = [(2, 1, 1, 1, 0), (1, 2, 1, 0, 1), (0, 0, 0, 0, 0), (1, 1, 2, 2, 1), (1, 2, 3, 4, 5)]
    for a, b, values in product(inputs, inputs, product([False, True], repeat=5)):
        good = {i for i, y in enumerate(values) if y}
        for k in (1, 2, 3, 4, 5):
            res = compare(table(a, b, good), [1.0, 0.0, 0.0, 0.0, 0.0], k / 5, False)
            pairs = list(product(possible(a, good, k), possible(b, good, k)))
            gap = min(len(x) - len(y) for x, y in pairs)
            bound = res.tie_check
            assert gap == (bound.minimum_gain if bound else res.hits - res.baseline_hits)
            if gap <= 0:
                assert not res.passes()
            else:
                expected = max(
                    binomtest(len(x - y), len(x ^ y), alternative="greater").pvalue
                    for x, y in pairs
                )
                assert expected == (bound.p_upper if bound else res.p_value)


def test_possible_regression_in_one_condition_blocks_an_overall_win() -> None:
    strong = table(tuple(range(40)), tuple(range(40, 0, -1)), set(range(30, 40)))
    weak = table((0, 0, 0, 0), (0, 0, 0, 0), {2})
    for item in weak:
        item.condition = "small"
    res = compare(strong + weak, [1.0, 0.0, 0.0, 0.0, 0.0], 0.25, False)
    assert res.p_value < 0.05 and not res.degraded
    assert res.tie_check and res.tie_check.possible_regression == ["small"]
    assert not res.passes()
