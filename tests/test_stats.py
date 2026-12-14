from __future__ import annotations

import math

import pytest

from vlarux.ir.models import (
    EpisodeOutcome,
    EpisodePairSummary,
    EpisodeRecord,
    IngestionTier,
    PairCategory,
    RunFormat,
    RunRecord,
)
from vlarux.stats.regression import (
    benjamini_hochberg_fdr,
    compute_statistical_verdict,
    exact_mcnemar_p,
    stratified_conditional_hypergeom_p,
    wilson_ci,
)


def test_wilson_ci_bounds() -> None:
    lo, hi = wilson_ci(9, 10)
    assert 0.59 <= lo <= 0.61
    assert 0.97 <= hi <= 0.99
    assert wilson_ci(0, 0) == (0.0, 0.0)


def test_exact_mcnemar_known_values() -> None:
    # 0 discordant pairs -> p = 1.0
    assert exact_mcnemar_p(0, 0) == 1.0
    # 10 regressions, 0 improvements -> 2 * (0.5^10) = 2/1024 = 0.001953125
    assert math.isclose(exact_mcnemar_p(10, 0), 2.0 / 1024.0, rel_tol=1e-9)
    # Symmetric 5 vs 5 -> p = 1.0
    assert exact_mcnemar_p(5, 5) == 1.0


def test_stratified_hypergeom_exact() -> None:
    # Single stratum identical to Fisher exact test: A=10/10, B=0/10
    p = stratified_conditional_hypergeom_p([(10, 10, 0, 10)])
    assert p < 1e-4
    # Identical across strata -> p = 1.0
    assert math.isclose(stratified_conditional_hypergeom_p([(5, 10, 5, 10), (3, 6, 3, 6)]), 1.0, rel_tol=1e-6)


def test_benjamini_hochberg_fdr_monotonic() -> None:
    qs = benjamini_hochberg_fdr([0.001, 0.04, 0.03, 0.8])
    assert len(qs) == 4
    assert qs[0] == pytest.approx(0.004)
    assert qs[2] <= qs[1]
    assert qs[3] <= 1.0


def test_compute_verdict_detects_regression_and_duplicate() -> None:
    eps_a = [
        EpisodeRecord(
            episode_uid=f"a_{i}",
            pair_key=f"task0::ep{i:04d}",
            task_name="task0",
            episode_index=i,
            seed=i,
            outcome=EpisodeOutcome.SUCCESS,
            success=True,
            num_steps=100,
        )
        for i in range(12)
    ]
    eps_b_reg = [
        EpisodeRecord(
            episode_uid=f"b_{i}",
            pair_key=f"task0::ep{i:04d}",
            task_name="task0",
            episode_index=i,
            seed=i,
            outcome=EpisodeOutcome.FAIL if i < 9 else EpisodeOutcome.SUCCESS,
            success=i >= 9,
            num_steps=100,
        )
        for i in range(12)
    ]
    run_a = RunRecord(run_id="a", label="A", source_path=".", detected_format=RunFormat.MP4_FOLDER, tier=IngestionTier.TIER_0A_VIDEO, episodes=eps_a)
    run_b = RunRecord(run_id="b", label="B", source_path=".", detected_format=RunFormat.MP4_FOLDER, tier=IngestionTier.TIER_0A_VIDEO, episodes=eps_b_reg)
    pairs = [
        EpisodePairSummary(
            comparison_basis="task_seed",
            pair_id=f"p{i}",
            pair_key=eps_a[i].pair_key,
            task_name="task0",
            episode_index=i,
            category=PairCategory.REGRESSION if i < 9 else PairCategory.BOTH_PASS,
            episode_a=eps_a[i],
            episode_b=eps_b_reg[i],
        )
        for i in range(12)
    ]
    verdict = compute_statistical_verdict(run_a, run_b, pairs)
    assert verdict.a_pass_b_fail == 9
    assert verdict.mcnemar_exact_p < 0.01
    assert verdict.verdict_label == "SIGNIFICANT REGRESSION"
    assert not verdict.duplicate_outcome_warning

    # Duplicate check
    pairs_dup = [
        EpisodePairSummary(
            comparison_basis="task_seed",
            pair_id=f"p{i}",
            pair_key=eps_a[i].pair_key,
            task_name="task0",
            episode_index=i,
            category=PairCategory.BOTH_PASS,
            episode_a=eps_a[i],
            episode_b=eps_a[i],
        )
        for i in range(12)
    ]
    dup_v = compute_statistical_verdict(run_a, run_a, pairs_dup)
    assert dup_v.duplicate_outcome_warning is True
