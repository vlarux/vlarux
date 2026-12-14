from __future__ import annotations

import math
from collections import defaultdict

from vlarux.ir.models import (
    EpisodePairSummary,
    EpisodeRecord,
    RunRecord,
    RunStatsSummary,
    StatisticalVerdict,
    TaskStatRow,
)


def wilson_ci(successes: int, total: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """95% Wilson score confidence interval on [0.0, 1.0]."""
    if total <= 0:
        return (0.0, 0.0)
    p = successes / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def exact_mcnemar_p(b_regressions: int, c_improvements: int) -> float:
    """Two-sided exact McNemar test in log-space (overflow/underflow-safe for any N)."""
    n = b_regressions + c_improvements
    if n <= 0:
        return 1.0
    k = min(b_regressions, c_improvements)
    log_half_n = -n * math.log(2.0)
    lg_n1 = math.lgamma(n + 1)
    log_terms = [
        lg_n1 - math.lgamma(i + 1) - math.lgamma(n - i + 1) + log_half_n
        for i in range(k + 1)
    ]
    m = max(log_terms)
    log_tail = m + math.log(sum(math.exp(t - m) for t in log_terms))
    return min(1.0, 2.0 * math.exp(log_tail))


def _hypergeom_pmf(k: int, n_total: int, k_success: int, n_draws: int) -> float:
    if k < max(0, n_draws + k_success - n_total) or k > min(n_draws, k_success):
        return 0.0
    if n_total <= 0:
        return 0.0
    # Log-space hypergeometric PMF avoids integer->float overflow on large N
    log_p = (
        math.lgamma(k_success + 1)
        - math.lgamma(k + 1)
        - math.lgamma(k_success - k + 1)
        + math.lgamma(n_total - k_success + 1)
        - math.lgamma(n_draws - k + 1)
        - math.lgamma(n_total - k_success - n_draws + k + 1)
        - (math.lgamma(n_total + 1) - math.lgamma(n_draws + 1) - math.lgamma(n_total - n_draws + 1))
    )
    return math.exp(log_p)


def stratified_conditional_hypergeom_p(strata: list[tuple[int, int, int, int]]) -> float:
    """Exact conditional Cochran-Mantel-Haenszel / stratified hypergeometric two-sided p-value.

    Each stratum is (a_succ, a_n, b_succ, b_n). Convolves exact per-stratum
    hypergeometric distributions for total B successes under H0 (no difference
    between A and B within each task stratum). Falls back to continuity-corrected
    Mantel-Haenszel normal approximation when total DP width exceeds 2,000.
    """
    valid = [(a_s, a_n, b_s, b_n) for (a_s, a_n, b_s, b_n) in strata if a_n > 0 and b_n > 0]
    if not valid:
        return 1.0

    dp_span = sum(
        max(0, min(b_n, a_s + b_s) - max(0, b_n + (a_s + b_s) - (a_n + b_n)) + 1)
        for a_s, a_n, b_s, b_n in valid
    )
    if dp_span > 2000:
        # Continuity-corrected Cochran-Mantel-Haenszel Z-test (O(S), zero underflow)
        obs_b = 0.0
        exp_b = 0.0
        var_b = 0.0
        for a_s, a_n, b_s, b_n in valid:
            n_tot = a_n + b_n
            k_tot = a_s + b_s
            obs_b += b_s
            exp_b += (b_n * k_tot) / n_tot
            if n_tot > 1:
                var_b += (a_n * b_n * k_tot * (n_tot - k_tot)) / (n_tot * n_tot * (n_tot - 1))
        if var_b <= 0.0:
            return 1.0
        diff = max(0.0, abs(obs_b - exp_b) - 0.5)
        z = diff / math.sqrt(var_b)
        return min(1.0, max(0.0, math.erfc(z / math.sqrt(2.0))))

    # Dynamic-programming convolution of exact PMFs over sum of B successes
    dist: dict[int, float] = {0: 1.0}
    observed_b = 0
    for a_s, a_n, b_s, b_n in valid:
        observed_b += b_s
        n_tot = a_n + b_n
        k_tot = a_s + b_s
        lo = max(0, b_n + k_tot - n_tot)
        hi = min(b_n, k_tot)
        stratum_pmf = {k: _hypergeom_pmf(k, n_tot, k_tot, b_n) for k in range(lo, hi + 1)}
        next_dist: dict[int, float] = defaultdict(float)
        for prev_sum, prev_p in dist.items():
            if prev_p <= 1e-18:
                continue
            for k, pk in stratum_pmf.items():
                if pk > 1e-18:
                    next_dist[prev_sum + k] += prev_p * pk
        dist = dict(next_dist)

    obs_prob = dist.get(observed_b, 0.0)
    # Two-sided exact p-value: sum probabilities <= obs_prob (with tiny float tolerance)
    eps = 1e-12
    p_val = sum(prob for prob in dist.values() if prob <= obs_prob + eps)
    return min(1.0, max(0.0, p_val))


def benjamini_hochberg_fdr(p_values: list[float]) -> list[float]:
    """Benjamini-Hochberg FDR-adjusted q-values preserving input order."""
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda x: x[1])
    q_sorted = [0.0] * m
    running_min = 1.0
    for rank_rev in range(m - 1, -1, -1):
        rank = rank_rev + 1
        p = indexed[rank_rev][1]
        q = min(running_min, (p * m) / rank)
        running_min = min(1.0, q)
        q_sorted[rank_rev] = running_min
    result = [0.0] * m
    for (orig_idx, _), q in zip(indexed, q_sorted, strict=True):
        result[orig_idx] = q
    return result


def _summarize_run(run: RunRecord) -> RunStatsSummary:
    n_total = len(run.episodes)
    scored = [ep for ep in run.episodes if ep.success is not None]
    n_scored = len(scored)
    n_success = sum(1 for ep in scored if ep.success is True)
    sr = (n_success / n_scored) if n_scored > 0 else 0.0
    lo, hi = wilson_ci(n_success, n_scored)
    avg_steps = (sum(ep.num_steps for ep in run.episodes) / n_total) if n_total > 0 else 0.0
    return RunStatsSummary(
        label=run.label,
        n_total=n_total,
        n_scored=n_scored,
        n_success=n_success,
        success_rate=sr,
        wilson_ci_low=lo,
        wilson_ci_high=hi,
        avg_steps=avg_steps,
    )


def _outcome_fingerprint(episodes: list[EpisodeRecord]) -> tuple[tuple[str, int, int], ...]:
    return tuple(
        sorted(
            (ep.pair_key, -1 if ep.success is None else int(ep.success), ep.num_steps)
            for ep in episodes
        )
    )


def compute_statistical_verdict(
    run_a: RunRecord,
    run_b: RunRecord,
    pairs: list[EpisodePairSummary],
) -> StatisticalVerdict:
    """Compute exact paired small-sample statistical regression verdict."""
    summary_a = _summarize_run(run_a)
    summary_b = _summarize_run(run_b)
    overall_delta = (
        100 * (summary_b.success_rate - summary_a.success_rate)
        if summary_a.n_scored and summary_b.n_scored else None
    )

    a_pp_b_pp = 0
    a_pp_b_ff = 0
    a_ff_b_pp = 0
    a_ff_b_ff = 0
    n_paired = 0

    task_buckets: dict[str, list[EpisodePairSummary]] = defaultdict(list)

    for pair in pairs:
        ea, eb = pair.episode_a, pair.episode_b
        if (ea is None or eb is None or ea.success is None or eb.success is None
                or ea.seed is None or ea.seed != eb.seed
                or ea.task_name != eb.task_name or pair.comparison_basis != "task_seed"):
            continue
        n_paired += 1
        task_buckets[pair.task_name].append(pair)
        if ea.success and eb.success:
            a_pp_b_pp += 1
        elif ea.success:
            a_pp_b_ff += 1
        elif eb.success:
            a_ff_b_pp += 1
        else:
            a_ff_b_ff += 1

    n_unpaired_a = summary_a.n_total - n_paired
    n_unpaired_b = summary_b.n_total - n_paired
    delta_pp = 100 * (a_ff_b_pp - a_pp_b_ff) / n_paired if n_paired else None
    mcnemar_p = exact_mcnemar_p(a_pp_b_ff, a_ff_b_pp) if n_paired else None
    gaps: list[str] = []
    if not n_paired:
        gaps.append("No unique, scored task + seed pairs.")
    if n_unpaired_a or n_unpaired_b:
        gaps.append(f"Excluded episodes A={n_unpaired_a}, B={n_unpaired_b}. Check missing scores, duplicate keys, protocols and clocks.")
    if run_a.source_path == run_b.source_path:
        gaps.append("Both inputs refer to the same evaluation source.")
    # Simultaneous 97.5% Clopper-Pearson bounds on each discordance probability.
    # Bonferroni coverage is at least 95% for their difference under iid pairs.
    interval = None
    if n_paired:
        from scipy.special import betaincinv

        def bounds(k: int) -> tuple[float, float]:
            lo = float(betaincinv(k, n_paired-k+1, 0.0125)) if k else 0.0
            hi = float(betaincinv(k+1, n_paired-k, 0.9875)) if k < n_paired else 1.0
            return lo, hi

        win, loss = bounds(a_ff_b_pp), bounds(a_pp_b_ff)
        interval = (100 * (win[0]-loss[1]), 100 * (win[1]-loss[0]))

    # Build per-task contingency rows
    raw_task_rows: list[tuple[str, int, int, int, int, int, float, float, float, float]] = []
    for task_name in sorted(task_buckets.keys()):
        tpairs = task_buckets[task_name]
        t_pp = sum(
            1
            for p in tpairs
            if p.episode_a and p.episode_b and p.episode_a.success is True and p.episode_b.success is True
        )
        t_pf = sum(
            1
            for p in tpairs
            if p.episode_a and p.episode_b and p.episode_a.success is True and p.episode_b.success is False
        )
        t_fp = sum(
            1
            for p in tpairs
            if p.episode_a and p.episode_b and p.episode_a.success is False and p.episode_b.success is True
        )
        t_ff = sum(
            1
            for p in tpairs
            if p.episode_a and p.episode_b and p.episode_a.success is False and p.episode_b.success is False
        )
        scored_n = t_pp + t_pf + t_fp + t_ff
        sr_a = ((t_pp + t_pf) / scored_n) if scored_n > 0 else 0.0
        sr_b = ((t_pp + t_fp) / scored_n) if scored_n > 0 else 0.0
        t_delta = (sr_b - sr_a) * 100.0
        t_p = exact_mcnemar_p(t_pf, t_fp)
        raw_task_rows.append((task_name, len(tpairs), t_pp, t_pf, t_fp, t_ff, sr_a, sr_b, t_delta, t_p))

    fdr_qs = benjamini_hochberg_fdr([row[9] for row in raw_task_rows])
    per_task = [
        TaskStatRow(
            task_name=row[0],
            n_paired=row[1],
            a_pass_b_pass=row[2],
            a_pass_b_fail=row[3],
            a_fail_b_pass=row[4],
            a_fail_b_fail=row[5],
            sr_a=row[6],
            sr_b=row[7],
            delta_pp=row[8],
            mcnemar_p=row[9],
            fdr_q=q,
        )
        for row, q in zip(raw_task_rows, fdr_qs, strict=True)
    ]
    # Sort tasks with worst regressions first
    per_task.sort(key=lambda r: (-r.a_pass_b_fail, r.delta_pp, r.task_name))


    # Duplicate-eval fingerprinting (only meaningful when episodes are actually scored!)
    dup_warning = (
        summary_a.n_scored > 0
        and summary_b.n_scored > 0
        and len(run_a.episodes) == len(run_b.episodes)
        and _outcome_fingerprint(run_a.episodes) == _outcome_fingerprint(run_b.episodes)
        and a_pp_b_ff == 0
        and a_ff_b_pp == 0
    )

    if summary_a.n_scored == 0 and summary_b.n_scored == 0:
        verdict_label = "UNSCORED VISUAL DIFF"
    elif mcnemar_p is None:
        verdict_label = "INSUFFICIENT EVIDENCE"
    elif dup_warning:
        verdict_label = "IDENTICAL OUTCOMES (CHECK DUPLICATE RUN)"
    elif mcnemar_p < 0.05 and a_pp_b_ff > a_ff_b_pp:
        verdict_label = "SIGNIFICANT REGRESSION"
    elif mcnemar_p < 0.05 and a_ff_b_pp > a_pp_b_ff:
        verdict_label = "SIGNIFICANT IMPROVEMENT"
    elif a_pp_b_ff > a_ff_b_pp and a_pp_b_ff > 0:
        verdict_label = "REGRESSION TREND (UNDERPOWERED)"
    elif a_ff_b_pp > a_pp_b_ff and a_ff_b_pp > 0:
        verdict_label = "IMPROVEMENT TREND (UNDERPOWERED)"
    elif a_pp_b_ff > 0 and a_pp_b_ff == a_ff_b_pp:
        verdict_label = "MIXED FLIPS (NET ZERO)"
    else:
        verdict_label = "NO SIGNIFICANT DIFFERENCE"

    return StatisticalVerdict(
        run_a=summary_a,
        run_b=summary_b,
        delta_pp=delta_pp,
        n_paired=n_paired,
        n_unpaired_a=n_unpaired_a,
        n_unpaired_b=n_unpaired_b,
        a_pass_b_pass=a_pp_b_pp,
        a_pass_b_fail=a_pp_b_ff,
        a_fail_b_pass=a_ff_b_pp,
        a_fail_b_fail=a_ff_b_ff,
        mcnemar_exact_p=mcnemar_p,
        overall_delta_pp=overall_delta,
        paired_ci95_pp=interval,
        evidence_gaps=gaps,
        verdict_label=verdict_label,
        duplicate_outcome_warning=dup_warning,
        per_task=per_task,
    )
