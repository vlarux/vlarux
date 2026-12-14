from __future__ import annotations

import math
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from vlarux.adapters.base import is_semantic_channel_name
from vlarux.adapters.detect import LoadedRun
from vlarux.ir.models import (
    AlertCategory,
    AlertSeverity,
    CheckpointContract,
    ComparisonReport,
    DoFRankEntry,
    EpisodePairSummary,
    EpisodeRecord,
    EpisodeTelemetry,
    ForensicAlert,
    IngestionTier,
    PairCategory,
)
from vlarux.media.proxy import MediaProxyManager, analyze_video_pair_visual
from vlarux.stats.regression import compute_statistical_verdict


def _to_2d_float_array(rows: list[list[float]]) -> np.ndarray:
    """Convert potentially ragged nested float lists into a clean 2D float64 array (shape [T, D])."""
    if not rows:
        return np.zeros((0, 0), dtype=np.float64)
    widths = [len(r) for r in rows if isinstance(r, (list, tuple)) and len(r) > 0]
    if not widths:
        return np.zeros((0, 0), dtype=np.float64)
    # Use most common positive width (usually uniform); pad short / truncate extra entries
    target_w = max(set(widths), key=widths.count)
    buf = np.full((len(rows), target_w), np.nan, dtype=np.float64)
    for i, r in enumerate(rows):
        if not isinstance(r, (list, tuple)) or not r:
            continue
        k = min(len(r), target_w)
        for j in range(k):
            try:
                buf[i, j] = float(r[j])
            except (TypeError, ValueError):
                buf[i, j] = np.nan
    return buf


def _sakoe_chiba_dtw(seq_a: np.ndarray, seq_b: np.ndarray, band_ratio: float = 0.2) -> float:
    """Fast pure-NumPy Sakoe-Chiba banded DTW distance (zero C-extension sdist deps, NaN-safe)."""
    n, m = len(seq_a), len(seq_b)
    if n == 0 or m == 0:
        return 0.0
    seq_a = np.nan_to_num(seq_a, nan=0.0, posinf=0.0, neginf=0.0)
    seq_b = np.nan_to_num(seq_b, nan=0.0, posinf=0.0, neginf=0.0)
    # Downsample very long sequences for instant sub-10ms triage
    if n > 240:
        idx = np.linspace(0, n - 1, 240).astype(int)
        seq_a = seq_a[idx]
        n = len(seq_a)
    if m > 240:
        idx = np.linspace(0, m - 1, 240).astype(int)
        seq_b = seq_b[idx]
        m = len(seq_b)

    band = max(abs(n - m) + 4, int(max(n, m) * band_ratio))
    inf = float("inf")
    prev = np.full(m + 1, inf, dtype=np.float64)
    prev[0] = 0.0
    for i in range(1, n + 1):
        curr = np.full(m + 1, inf, dtype=np.float64)
        j_lo = max(1, i - band)
        j_hi = min(m, i + band)
        diff = seq_b[j_lo - 1 : j_hi] - seq_a[i - 1]
        costs = np.linalg.norm(diff, axis=1)
        for offset, j in enumerate(range(j_lo, j_hi + 1)):
            curr[j] = float(costs[offset]) + min(prev[j], curr[j - 1], prev[j - 1])
        prev = curr
    res = float(prev[m] / max(n, m))
    return res if math.isfinite(res) else 0.0


def _detect_first_divergence_index(curve: list[float], min_sustain: int = 3) -> tuple[int | None, float]:
    """Locate the earliest sustained divergence point above robust baseline noise floor (NaN-safe)."""
    if not curve:
        return (None, 0.0)
    raw = np.asarray(curve, dtype=np.float64)
    finite_mask = np.isfinite(raw)
    if not np.any(finite_mask):
        return (None, 0.0)
    arr = np.where(finite_mask, raw, 0.0)
    peak = float(np.max(arr))
    if not math.isfinite(peak) or peak < 1e-4:
        return (None, 0.0)

    # Robust baseline from initial 12% of rollout (minimum 5 frames)
    init_n = max(3, min(15, len(arr) // 8))
    base = arr[:init_n]
    med = float(np.median(base))
    mad = float(np.median(np.abs(base - med))) * 1.4826
    thresh = max(med + 4.0 * max(mad, 0.01), med + 0.25 * (peak - med))

    sustain = 0
    for idx, val in enumerate(arr):
        if finite_mask[idx] and val >= thresh:
            sustain += 1
            if sustain >= min_sustain:
                return (idx - min_sustain + 1, peak)
        else:
            sustain = 0
    return (None, peak)


def _compute_chunk_seam_metrics(
    tel: EpisodeTelemetry,
    side: str,
    pair_id: str,
) -> tuple[float | None, list[ForensicAlert]]:
    """Measure both Tier-1 explicit chunk-boundary L2 jumps AND Tier-0B executed jerk periodicity."""
    alerts: list[ForensicAlert] = []
    # Tier-1 explicit chunks: evaluate overlapping-horizon disagreement (immune to 1-frame gripper opens!)
    if len(tel.chunks) >= 2:
        seam_jumps: list[tuple[int, float, float, float]] = []
        within_steps: list[float] = []
        for idx in range(len(tel.chunks)):
            ch = _to_2d_float_array(tel.chunks[idx].chunk)
            if ch.ndim == 2 and ch.shape[0] >= 2 and ch.shape[1] > 0:
                diffs = np.diff(ch, axis=0)
                step_deltas = np.linalg.norm(diffs, axis=1)
                within_steps.extend(float(x) for x in step_deltas.tolist() if math.isfinite(x))
            if idx + 1 < len(tel.chunks):
                nxt = _to_2d_float_array(tel.chunks[idx + 1].chunk)
                es = tel.chunks[idx].executed_steps
                if es is None or es <= 0 or es > len(ch):
                    continue
                if (
                    ch.ndim == 2
                    and nxt.ndim == 2
                    and ch.shape[0] > 0
                    and nxt.shape[0] > 0
                    and ch.shape[1] > 0
                    and ch.shape[1] == nxt.shape[1]
                ):
                    if es < len(ch):
                        seam_v = float(np.linalg.norm(nxt[0] - ch[es]))
                        ov_len = min(len(ch) - es, len(nxt), 4)
                        ov_norms = np.linalg.norm(nxt[:ov_len] - ch[es : es + ov_len], axis=1)
                        finite_ov = ov_norms[np.isfinite(ov_norms)]
                        ov_err = float(np.mean(finite_ov)) if len(finite_ov) > 0 else float("nan")
                    else:
                        # Open-loop full-chunk execution (n_action_steps >= chunk_size)
                        seam_v = float(np.linalg.norm(nxt[0] - ch[-1]))
                        ov_err = seam_v
                    if math.isfinite(ov_err) and math.isfinite(seam_v):
                        tel.chunks[idx + 1].seam_l2_jump = round(ov_err, 5)
                        seam_jumps.append(
                            (tel.chunks[idx + 1].step_index, tel.chunks[idx + 1].timestamp_s, seam_v, ov_err)
                        )

        if seam_jumps and within_steps:
            p90_within = max(float(np.percentile(within_steps, 90)), 0.04)
            worst_step, worst_ts, worst_seam, worst_ov = max(seam_jumps, key=lambda x: x[3])
            ratio = worst_ov / p90_within
            if math.isfinite(ratio) and worst_ov >= 0.30 and ratio >= 2.8:
                alerts.append(
                    ForensicAlert(
                        alert_id=f"{pair_id}::seam_{side}_{worst_step}",
                        severity=AlertSeverity.CRITICAL if (worst_ov >= 0.50 or ratio >= 5.0) else AlertSeverity.WARNING,
                        category=AlertCategory.CHUNK_SEAM,
                        title=f"Run {side} Action Chunk Seam Discontinuity (Δ={worst_ov:.2f}, {ratio:.1f}x p90)",
                        detail=(
                            f"Replanning seam at step {worst_step} diverged L2={worst_ov:.3f} across overlap horizon "
                            f"(boundary jump {worst_seam:.3f} vs p90 within-chunk step {p90_within:.3f}). "
                            "Indicates unblended chunk handoff, multimodal indecision, or stale obs."
                        ),
                        episode_pair_id=pair_id,
                        frame_index=worst_step,
                        timestamp_s=worst_ts,
                        run_side=side,  # type: ignore[arg-type]
                        metric_value=round(ratio, 2),
                        threshold_value=2.8,
                        remediation="Enable temporal ensembling / RTC blending or reduce `n_action_steps`.",
                    )
                )
            return (round(ratio, 2) if math.isfinite(ratio) else None, alerts)

    # Tier-0B fallback on executed actions: detect periodic acceleration / jerk spikes!
    if len(tel.actions) >= 12:
        act = _to_2d_float_array(tel.actions)
        if act.ndim == 2 and act.shape[0] >= 12 and act.shape[1] > 0:
            vel_raw = np.linalg.norm(np.diff(act, axis=0), axis=1)
            finite_mask = np.isfinite(vel_raw)
            if np.any(finite_mask):
                vel_finite = vel_raw[finite_mask]
                med_v = max(float(np.median(vel_finite)), 1e-4)
                p99_v = float(np.percentile(vel_finite, 99))
                ratio = p99_v / med_v
                vel_safe = np.where(finite_mask, vel_raw, -1.0)
                worst_idx = int(np.argmax(vel_safe)) + 1
                if math.isfinite(ratio) and ratio >= 5.0 and p99_v >= 0.08:
                    ts = tel.timestamps[worst_idx] if worst_idx < len(tel.timestamps) else 0.0
                    alerts.append(
                        ForensicAlert(
                            alert_id=f"{pair_id}::jerk_{side}_{worst_idx}",
                            severity=AlertSeverity.WARNING,
                            category=AlertCategory.CHUNK_SEAM,
                            title=f"Run {side} Executed Action Jerk Spike ({ratio:.1f}x median)",
                            detail=(
                                f"Executed action delta spiked to {p99_v:.3f} at frame {worst_idx} "
                                f"({ratio:.1f}x median step {med_v:.4f}). Often caused by chunk-boundary discontinuity."
                            ),
                            episode_pair_id=pair_id,
                            frame_index=worst_idx,
                            timestamp_s=ts,
                            run_side=side,  # type: ignore[arg-type]
                            metric_value=round(ratio, 2),
                            threshold_value=5.0,
                            remediation="Capture live chunks via `vlarux tap` to inspect full [H, A] prediction whiskers.",
                        )
                    )
                return (round(ratio, 2) if math.isfinite(ratio) else None, alerts)

    return (None, alerts)


def _check_actuator_health(
    tel: EpisodeTelemetry,
    side: str,
    pair_id: str,
) -> list[ForensicAlert]:
    """Detect NaN/Inf, constant frozen actuators, and persistent saturation/clipping."""
    alerts: list[ForensicAlert] = []
    if not tel.actions:
        return alerts
    act = _to_2d_float_array(tel.actions)
    if act.ndim != 2 or act.shape[0] == 0 or act.shape[1] == 0:
        return alerts
    if not np.all(np.isfinite(act)):
        bad_rows = np.where(~np.all(np.isfinite(act), axis=1))[0]
        f0 = int(bad_rows[0])
        alerts.append(
            ForensicAlert(
                alert_id=f"{pair_id}::nan_{side}_{f0}",
                severity=AlertSeverity.CRITICAL,
                category=AlertCategory.ACTUATOR,
                title=f"Run {side} Non-Finite (NaN/Inf) Action",
                detail=f"Detected {len(bad_rows)} steps with NaN or Inf action values starting at frame {f0}.",
                episode_pair_id=pair_id,
                frame_index=f0,
                run_side=side,  # type: ignore[arg-type]
                remediation="Inspect normalization zero-std division or fp16/bf16 overflow in checkpoint.",
            )
        )
        return alerts

    if len(act) >= 20:
        # Check globally frozen action stream (e.g. silent vision bypass or stuck policy server)
        total_std = float(np.mean(np.std(act, axis=0)))
        if math.isfinite(total_std) and total_std < 1e-5:
            alerts.append(
                ForensicAlert(
                    alert_id=f"{pair_id}::frozen_act_{side}",
                    severity=AlertSeverity.CRITICAL,
                    category=AlertCategory.ACTUATOR,
                    title=f"Run {side} Constant/Frozen Action Output",
                    detail=f"All {act.shape[1]} action dims had mean std={total_std:.2e} across {len(act)} steps.",
                    episode_pair_id=pair_id,
                    frame_index=0,
                    run_side=side,  # type: ignore[arg-type]
                    remediation="Check silent vision-tower bypass (e.g. transformers>=4.50) or dead inference loop.",
                )
            )

        # Check saturation at normalized bounds +/-1.0
        sat_frac = float(np.mean(np.abs(act) >= 0.995))
        if math.isfinite(sat_frac) and sat_frac >= 0.35:
            alerts.append(
                ForensicAlert(
                    alert_id=f"{pair_id}::sat_{side}",
                    severity=AlertSeverity.WARNING,
                    category=AlertCategory.ACTUATOR,
                    title=f"Run {side} large action values ({sat_frac * 100:.0f}% at |x| ≥ 0.995)",
                    detail=(
                        "Confirm normalized units before interpreting this as clipping. Physical angles can exceed one radian."
                    ),
                    episode_pair_id=pair_id,
                    frame_index=int(np.argmax(np.mean(np.abs(act) >= 0.995, axis=1))),
                    run_side=side,  # type: ignore[arg-type]
                    metric_value=round(sat_frac, 3),
                    threshold_value=0.35,
                    remediation="Compare checkpoint `norm_stats` / `policy_preprocessor` against training dataset stats.",
                )
            )
    return alerts


def _check_latency_deadlines(
    tel: EpisodeTelemetry,
    side: str,
    pair_id: str,
    deadline_ms: float,
) -> tuple[float | None, list[ForensicAlert]]:
    alerts: list[ForensicAlert] = []
    if not tel.latencies:
        return (None, alerts)
    valid_pts = [p for p in tel.latencies if math.isfinite(p.total_rtt_ms)]
    if not valid_pts:
        return (None, alerts)
    rtts = [p.total_rtt_ms for p in valid_pts]
    p95 = float(np.percentile(rtts, 95))
    misses = [p for p in valid_pts if p.total_rtt_ms > deadline_ms]
    if misses:
        worst = max(misses, key=lambda p: p.total_rtt_ms)
        miss_rate = len(misses) / len(valid_pts)
        alerts.append(
            ForensicAlert(
                alert_id=f"{pair_id}::lat_{side}_{worst.step_index}",
                severity=AlertSeverity.CRITICAL if (worst.total_rtt_ms > deadline_ms * 1.5 or miss_rate > 0.1) else AlertSeverity.WARNING,
                category=AlertCategory.LATENCY,
                title=f"Run {side} Inference Deadline Miss (p95={p95:.0f}ms, max={worst.total_rtt_ms:.0f}ms)",
                detail=(
                    f"{len(misses)}/{len(valid_pts)} calls exceeded {deadline_ms:.0f}ms control budget "
                    f"(peak {worst.total_rtt_ms:.1f}ms at step {worst.step_index}). Causes stale obs phase lag."
                ),
                episode_pair_id=pair_id,
                frame_index=worst.step_index,
                timestamp_s=worst.timestamp_s,
                run_side=side,  # type: ignore[arg-type]
                metric_value=round(worst.total_rtt_ms, 1),
                threshold_value=deadline_ms,
                remediation="Inspect GPU contention, image compression/pipe buffering, or enable async RTC chunking.",
            )
        )
    return (round(p95, 2) if math.isfinite(p95) else None, alerts)


_BOOKKEEPING_STAT_KEYS = frozenset(
    {"episode_index", "frame_index", "index", "task_index", "timestamp"}
)


def checkpoint_gaps(a: CheckpointContract, b: CheckpointContract) -> list[str]:
    """Only comparable normalization vectors can support a normalization gate."""
    gaps: list[str] = []
    aliases = {"actions": "action", "observation.state": "state"}
    left, right = [
        {aliases.get(key,key): v for key,v in ck.norm_stats.items() if key not in _BOOKKEEPING_STAT_KEYS}
        for ck in (a,b)
    ]
    if not left or not right or left.keys() != right.keys():
        gaps.append("Missing or unmatched normalization features.")
    if not any("action" in k.lower() for k in left.keys() & right.keys()):
        gaps.append("No shared action statistics.")
    for key in sorted(left.keys() & right.keys()):
        x,y = left[key],right[key]
        if not x.mean or len({len(x.mean), len(x.std), len(y.mean), len(y.std)}) != 1:
            gaps.append(f"{key} needs equal-length means and standard deviations.")
        elif not all(math.isfinite(n) for n in x.mean+x.std+y.mean+y.std) or min(x.std+y.std) < 0:
            gaps.append(f"{key} contains invalid statistics.")
    if a.warnings or b.warnings:
        gaps.append("Checkpoint parsing was incomplete. See inspector warnings.")
    return gaps


def _audit_checkpoint_contracts(
    ckpt_a: CheckpointContract | None,
    ckpt_b: CheckpointContract | None,
) -> list[ForensicAlert]:
    alerts: list[ForensicAlert] = []

    for side, ck in (("A", ckpt_a), ("B", ckpt_b)):
        if ck is None:
            continue
        if ck.chunk_size and ck.n_action_steps and ck.n_action_steps > ck.chunk_size:
            alerts.append(ForensicAlert(
                alert_id=f"run::execution_horizon_{side}",
                severity=AlertSeverity.WARNING, category=AlertCategory.CONTRACT,
                title=f"Run {side} requests more steps than predicted",
                detail=f"Configured steps {ck.n_action_steps}, horizon {ck.chunk_size}. Check runtime overrides.",
                run_side=side,  # type: ignore[arg-type]
            ))
        for fk, ns in ck.norm_stats.items():
            if fk in _BOOKKEEPING_STAT_KEYS:
                continue
            if ns.zero_std_dims:
                alerts.append(
                    ForensicAlert(
                        alert_id=f"run::zero_std_{side}_{fk}",
                        severity=AlertSeverity.CRITICAL,
                        category=AlertCategory.CONTRACT,
                        title=f"Run {side} Zero-Variance Norm Stats in `{fk}` (dims {ns.zero_std_dims})",
                        detail=(
                            f"Feature `{fk}` has std≈0 on dims {ns.zero_std_dims}; dividing by eps amplifies tiny sensor noise."
                        ),
                        run_side=side,  # type: ignore[arg-type]
                        remediation="Inspect constant/unused joints in training dataset stats or clamp norm denominator.",
                    )
                )

    if ckpt_a is not None and ckpt_b is not None:
        if (
            ckpt_a.n_action_steps is not None
            and ckpt_b.n_action_steps is not None
            and ckpt_a.n_action_steps != ckpt_b.n_action_steps
        ):
            alerts.append(
                ForensicAlert(
                    alert_id="run::n_action_steps_mismatch",
                    severity=AlertSeverity.WARNING,
                    category=AlertCategory.CONTRACT,
                    title=f"`n_action_steps` Differs (A={ckpt_a.n_action_steps} vs B={ckpt_b.n_action_steps})",
                    detail="Replanning cadence changed between checkpoints; expect different chunk-seam behavior.",
                    run_side="BOTH",
                )
            )
        # Compare overlapping norm_stats keys (bidirectional LeRobot 'action' <-> OpenPI 'actions')
        aliases = {
            "action": "actions",
            "actions": "action",
            "observation.state": "state",
            "state": "observation.state",
        }
        for ka, nsa in ckpt_a.norm_stats.items():
            if ka in _BOOKKEEPING_STAT_KEYS:
                continue
            kb = ka if ka in ckpt_b.norm_stats else aliases.get(ka)
            if kb is None or kb not in ckpt_b.norm_stats:
                continue
            nsb = ckpt_b.norm_stats[kb]
            if nsa.norm_mode != "unknown" and nsb.norm_mode != "unknown" and nsa.norm_mode != nsb.norm_mode:
                alerts.append(
                    ForensicAlert(
                        alert_id=f"run::norm_mode_mismatch_{ka}",
                        severity=AlertSeverity.CRITICAL,
                        category=AlertCategory.CONTRACT,
                        title=f"Normalization Mode Mismatch on `{ka}` (A={nsa.norm_mode} vs B={nsb.norm_mode})",
                        detail=(
                            "Mixing `QUANTILES` (q01/q99) vs `MIN_MAX` vs `MEAN_STD` silently collapses closed-loop SR "
                            "(see allenai/vla-evaluation-harness#22)."
                        ),
                        run_side="BOTH",
                        remediation="Align unnormalization mode between training checkpoint and eval harness.",
                    )
                )
            if nsa.mean and len(nsa.mean) == len(nsb.mean) == len(nsa.std):
                ma = np.asarray(nsa.mean, dtype=np.float64)
                mb = np.asarray(nsb.mean, dtype=np.float64)
                sa = np.asarray(nsa.std, dtype=np.float64)
                with np.errstate(over="ignore", invalid="ignore"):
                    z_drift = np.abs(mb - ma) / np.maximum(np.abs(sa), 1e-3)
                max_z = float(np.max(z_drift))
                if max_z >= 0.35:
                    worst_d = int(np.argmax(z_drift))
                    z_label = f"{max_z:.2f}σ" if math.isfinite(max_z) else ">1e300σ"
                    alerts.append(
                        ForensicAlert(
                            alert_id=f"run::norm_mean_drift_{ka}",
                            severity=AlertSeverity.CRITICAL if max_z >= 0.75 else AlertSeverity.WARNING,
                            category=AlertCategory.CONTRACT,
                            title=f"`norm_stats` Mean Drift on `{ka}` dim {worst_d} ({z_label})",
                            detail=(
                                f"Checkpoint B mean[{worst_d}]={mb[worst_d]:.4f} drifted {z_label} from "
                                f"Checkpoint A mean[{worst_d}]={ma[worst_d]:.4f}. Common cause of grasp offset/miss."
                            ),
                            channel_index=worst_d,
                            run_side="BOTH",
                            metric_value=round(max_z, 3) if math.isfinite(max_z) else None,
                            threshold_value=0.35,
                            remediation="Recompute `norm_stats` on the exact target dataset and verify `unnorm_key`.",
                        )
                    )
            if nsa.std and nsb.std and len(nsa.std) == len(nsb.std):
                sa = np.maximum(np.abs(np.asarray(nsa.std, dtype=np.float64)), 1e-6)
                sb = np.maximum(np.abs(np.asarray(nsb.std, dtype=np.float64)), 1e-6)
                with np.errstate(over="ignore", invalid="ignore"):
                    ratios = np.maximum(sa / sb, sb / sa)
                max_r = float(np.max(ratios))
                if max_r >= 1.25:
                    worst_d = int(np.argmax(ratios))
                    r_label = f"{max_r:.2f}x" if math.isfinite(max_r) else ">1e300x"
                    alerts.append(
                        ForensicAlert(
                            alert_id=f"run::norm_std_drift_{ka}",
                            severity=AlertSeverity.CRITICAL if max_r >= 1.5 else AlertSeverity.WARNING,
                            category=AlertCategory.CONTRACT,
                            title=f"`norm_stats` Scale Drift on `{ka}` dim {worst_d} ({r_label} std)",
                            detail=(
                                f"Std ratio on dim {worst_d} is {r_label} (A={sa[worst_d]:.4f} vs B={sb[worst_d]:.4f}). "
                                "Causes systematic overshoot or under-pinch in closed-loop execution."
                            ),
                            channel_index=worst_d,
                            run_side="BOTH",
                            metric_value=round(max_r, 3) if math.isfinite(max_r) else None,
                            threshold_value=1.25,
                        )
                    )
    return alerts


def _pair_episodes(
    eps_a: list[EpisodeRecord],
    eps_b: list[EpisodeRecord],
) -> list[tuple[str, EpisodeRecord | None, EpisodeRecord | None, bool]]:
    """Pair episodes across Run A & B by `pair_key` without silently dropping duplicate keys."""
    buckets_a: dict[str, list[EpisodeRecord]] = defaultdict(list)
    buckets_b: dict[str, list[EpisodeRecord]] = defaultdict(list)
    for episodes, buckets in ((eps_a, buckets_a), (eps_b, buckets_b)):
        for ep in episodes:
            key = ep.pair_key if ep.seed is None else f"{ep.task_name}::seed{ep.seed}"
            buckets[key].append(ep)
    paired: list[tuple[str, EpisodeRecord | None, EpisodeRecord | None, bool]] = []
    if (not buckets_a.keys() & buckets_b.keys() and len(eps_a) == len(eps_b) == 1
            and eps_a[0].seed is None and eps_b[0].seed is None
            and eps_a[0].success is None and eps_b[0].success is None):
        # A manual side-by-side preview is never evidence of a paired outcome.
        return [("preview", eps_a[0], eps_b[0], False)]
    for key in sorted(buckets_a.keys() | buckets_b.keys()):
        left, right = buckets_a[key], buckets_b[key]
        if len(left) == len(right) == 1:
            a, b = left[0], right[0]
            if (a.task_name, a.task_id, a.seed) == (b.task_name, b.task_id, b.seed):
                paired.append((key, a, b, a.seed is not None and a.task_name.strip() not in {"", "default"}))
                continue
        # Ambiguous duplicates, mismatched identifiers and missing entries stay separate.
        for i, ep in enumerate(left):
            paired.append((f"{key}#A{i}", ep, None, False))
        for i, ep in enumerate(right):
            paired.append((f"{key}#B{i}", None, ep, False))
    return paired


def _clock_matches(a: EpisodeTelemetry, b: EpisodeTelemetry) -> bool:
    if not a.timestamps and not b.timestamps:
        return True
    n = min(len(a.timestamps), len(b.timestamps))
    if not n or len(a.timestamps) != len(a.actions or a.states) or len(b.timestamps) != len(b.actions or b.states):
        return False
    x, y = np.asarray(a.timestamps[:n]), np.asarray(b.timestamps[:n])
    return bool(np.isfinite(x).all() and np.isfinite(y).all()
                and np.all(np.diff(x) > 0) and np.all(np.diff(y) > 0)
                and np.allclose(x, y, rtol=0, atol=0.0001))


def _execution_notice(tel: EpisodeTelemetry, ck: CheckpointContract | None, side: str, pair_id: str) -> list[ForensicAlert]:
    if not ck or not ck.n_action_steps:
        return []
    for chunk in tel.chunks[:-1]:  # The final chunk may end early with the episode.
        actual = chunk.executed_steps
        if actual is not None and actual != ck.n_action_steps:
            return [ForensicAlert(
                alert_id=f"{pair_id}::cadence_{side}", episode_pair_id=pair_id,
                severity=AlertSeverity.WARNING, category=AlertCategory.CONTRACT,
                title=f"Run {side} configured {ck.n_action_steps} steps, recorded {actual}",
                detail="Check the client replan interval and any runtime overrides.",
                frame_index=chunk.step_index, run_side=side,  # type: ignore[arg-type]
            )]
    return []


def _classify_pair(ea: EpisodeRecord | None, eb: EpisodeRecord | None) -> PairCategory:
    if ea is None or eb is None or ea.success is None or eb.success is None:
        return PairCategory.PARTIAL
    if ea.success and not eb.success:
        return PairCategory.REGRESSION
    if not ea.success and eb.success:
        return PairCategory.IMPROVEMENT
    if not ea.success and not eb.success:
        return PairCategory.BOTH_FAIL
    return PairCategory.BOTH_PASS


_PAIR_SORT_ORDER = {
    PairCategory.REGRESSION: 0,
    PairCategory.BOTH_FAIL: 1,
    PairCategory.PARTIAL: 2,
    PairCategory.IMPROVEMENT: 3,
    PairCategory.BOTH_PASS: 4,
}


def build_comparison_report(
    loaded_a: LoadedRun,
    loaded_b: LoadedRun,
    media_mgr: MediaProxyManager,
    control_deadline_ms: float = 100.0,
    compute_visual_diff_limit: int = 30,
) -> tuple[ComparisonReport, dict[str, EpisodeTelemetry]]:
    """Build complete paired regression, divergence, and Top-6 runtime forensics report."""
    run_a = loaded_a.run
    run_b = loaded_b.run
    telemetry_cache: dict[str, EpisodeTelemetry] = {}
    run_alerts: list[ForensicAlert] = []

    # Register all cameras in media proxy manager (lazy build on stream or eager in bundle)
    for side_lbl, run in (("A", run_a), ("B", run_b)):
        for ep in run.episodes:
            for cam in ep.cameras:
                try:
                    cam.proxy_video_id = media_mgr.register_video(
                        cam.video_path,
                        from_timestamp=cam.from_timestamp,
                        to_timestamp=cam.to_timestamp,
                    )
                except Exception as exc:
                    run_alerts.append(
                        ForensicAlert(
                            alert_id=f"run::media_reg_err_{side_lbl}_{ep.episode_uid}_{cam.camera_key}",
                            severity=AlertSeverity.WARNING,
                            category=AlertCategory.VISUAL,
                            title=f"Run {side_lbl} Unreadable Camera Video ({cam.camera_key})",
                            detail=f"Failed to register video '{Path(cam.video_path).name}': {exc}",
                            run_side=side_lbl,  # type: ignore[arg-type]
                        )
                    )

    # Surface adapter warnings as run-level alerts
    for side, run in (("A", run_a), ("B", run_b)):
        for wi, w in enumerate(run.warnings):
            run_alerts.append(
                ForensicAlert(
                    alert_id=f"run::warn_{side}_{wi}",
                    severity=AlertSeverity.WARNING,
                    category=AlertCategory.HYGIENE,
                    title=f"Run {side} Ingest Notice",
                    detail=w,
                    run_side=side,  # type: ignore[arg-type]
                )
            )

    # Audit checkpoint contracts (config.json, .safetensors normalizer, norm_stats.json, GR00T statistics.json)
    run_alerts.extend(_audit_checkpoint_contracts(run_a.checkpoint, run_b.checkpoint))

    raw_pairs = _pair_episodes(run_a.episodes, run_b.episodes)

    # Pre-sort so PASS->FAIL regressions get priority for visual analysis budget
    raw_pairs.sort(key=lambda tup: (_PAIR_SORT_ORDER[_classify_pair(tup[1], tup[2])], tup[0]))

    pair_summaries: list[EpisodePairSummary] = []
    visual_computed = 0

    for idx, (pkey, ea, eb, seed_matched) in enumerate(raw_pairs):
        pair_id = f"pair_{idx:04d}"
        cat = _classify_pair(ea, eb)
        task_name = (ea.task_name if ea else None) or (eb.task_name if eb else "default")
        ep_index = ea.episode_index if ea else (eb.episode_index if eb else idx)
        seed = ea.seed if (ea and ea.seed is not None) else (eb.seed if eb else None)
        fps = ea.fps if ea else (eb.fps if eb else 30.0)

        tel_a = loaded_a.telemetry(ea.episode_uid) if ea else EpisodeTelemetry(episode_uid="")
        tel_b = loaded_b.telemetry(eb.episode_uid) if eb else EpisodeTelemetry(episode_uid="")
        if ea:
            telemetry_cache[ea.episode_uid] = tel_a
        if eb:
            telemetry_cache[eb.episode_uid] = tel_b

        alerts: list[ForensicAlert] = []
        # Check actuator health first so NaN/Inf actions are flagged before kinematic diffing
        alerts.extend(_check_actuator_health(tel_a, "A", pair_id))
        alerts.extend(_check_actuator_health(tel_b, "B", pair_id))

        alerts.extend(_execution_notice(tel_a, run_a.checkpoint, "A", pair_id))
        alerts.extend(_execution_notice(tel_b, run_b.checkpoint, "B", pair_id))
        comparable = bool(ea and eb and math.isclose(ea.fps, eb.fps, rel_tol=1e-5)
            and ea.source_meta.get("initial_state_id") == eb.source_meta.get("initial_state_id")
            and run_a.metadata.get("protocol_id") == run_b.metadata.get("protocol_id")
            and run_a.metadata.get("control_hz") == run_b.metadata.get("control_hz"))
        if ea and eb and not comparable:
            cat = PairCategory.PARTIAL
            alerts.append(ForensicAlert(alert_id=f"{pair_id}::protocol", severity=AlertSeverity.WARNING,
                category=AlertCategory.HYGIENE, episode_pair_id=pair_id,
                title="Incompatible evaluation conditions", detail="Verify protocol, initial state and rates. Comparison excluded."))
        kin_delta_curve: list[float] = []
        top_dofs: list[DoFRankEntry] = []
        dtw_dist: float | None = None
        first_div_frame: int | None = None
        peak_div = 0.0
        div_source: str = "none"

        # Kinematic A vs B comparison when both sides have actions (or states)
        same_signal = bool(tel_a.actions) == bool(tel_b.actions)
        arr_a = _to_2d_float_array(tel_a.actions or tel_a.states)
        arr_b = _to_2d_float_array(tel_b.actions or tel_b.states)
        chan_names = (
            (tel_a.action_names if tel_a.actions else tel_a.state_names)
            or (tel_b.action_names if tel_b.actions else tel_b.state_names)
        )

        names_b = tel_b.action_names if tel_b.actions else tel_b.state_names
        names_a = tel_a.action_names if tel_a.actions else tel_a.state_names
        timing_ok = _clock_matches(tel_a, tel_b)
        channels_ok = same_signal and names_a == names_b and arr_a.shape[1:] == arr_b.shape[1:]
        if comparable and arr_a.size and arr_b.size and not (timing_ok and channels_ok):
            alerts.append(ForensicAlert(alert_id=f"{pair_id}::signals", severity=AlertSeverity.WARNING,
                category=AlertCategory.HYGIENE, episode_pair_id=pair_id, title="Kinematic comparison skipped",
                detail="Check timestamps and channel order. Actions cannot be compared with states."))
        if (
            comparable and timing_ok and channels_ok and
            arr_a.ndim == 2
            and arr_b.ndim == 2
            and arr_a.shape[0] > 0
            and arr_b.shape[0] > 0
            and arr_a.shape[1] > 0
            and arr_a.shape[1] == arr_b.shape[1]
        ):
            common_t = min(len(arr_a), len(arr_b))
            raw_diff = np.abs(arr_b[:common_t] - arr_a[:common_t])
            finite_mask = np.isfinite(raw_diff)
            abs_diff = np.where(finite_mask, raw_diff, 0.0)
            l2_curve = np.linalg.norm(abs_diff, axis=1)
            kin_delta_curve = [round(float(x), 5) if math.isfinite(x) else 0.0 for x in l2_curve.tolist()]
            dtw_dist = round(_sakoe_chiba_dtw(arr_a, arr_b), 5)

            f_idx, f_peak = _detect_first_divergence_index(kin_delta_curve)
            first_div_frame = f_idx
            peak_div = round(f_peak, 5) if math.isfinite(f_peak) else 0.0
            if f_idx is not None:
                div_source = "kinematic"

            # Auto-rank Top-K most divergent DoFs (never assumes motor_N semantic roles!)
            per_dim_mean = np.mean(abs_diff, axis=0)
            per_dim_max = np.max(abs_diff, axis=0)
            per_dim_peak = np.argmax(abs_diff, axis=0)
            total_mean = max(float(np.sum(per_dim_mean)), 1e-9)
            ranked_dims = np.argsort(-per_dim_mean)
            for d in ranked_dims:
                di = int(d)
                raw_name = chan_names[di] if di < len(chan_names) else f"dim_{di}"
                m_val = float(per_dim_mean[di]) if math.isfinite(per_dim_mean[di]) else 0.0
                x_val = float(per_dim_max[di]) if math.isfinite(per_dim_max[di]) else 0.0
                top_dofs.append(
                    DoFRankEntry(
                        dim_index=di,
                        name=raw_name,
                        semantic_verified=is_semantic_channel_name(raw_name),
                        mean_abs_delta=round(m_val, 5),
                        max_abs_delta=round(x_val, 5),
                        peak_frame=int(per_dim_peak[di]),
                        divergence_share=round(m_val / total_mean, 4),
                    )
                )

        # Tier-0A / Visual analysis on primary matched camera (capped to keep huge 500-ep runs fast!)
        vis_curve: list[float] = []
        mot_a: list[float] = []
        mot_b: list[float] = []
        if (comparable and ea and eb and ea.cameras and eb.cameras and visual_computed < compute_visual_diff_limit
                and any(c.camera_key == ea.cameras[0].camera_key and math.isclose(c.fps, ea.cameras[0].fps, rel_tol=1e-5) for c in eb.cameras)):
            cam_a = ea.cameras[0]
            cam_b = next((c for c in eb.cameras if c.camera_key == cam_a.camera_key), eb.cameras[0])
            try:
                vis = analyze_video_pair_visual(
                    Path(cam_a.video_path),
                    Path(cam_b.video_path),
                    from_ts_a=cam_a.from_timestamp,
                    to_ts_a=cam_a.to_timestamp,
                    from_ts_b=cam_b.from_timestamp,
                    to_ts_b=cam_b.to_timestamp,
                )
            except Exception as exc:
                alerts.append(
                    ForensicAlert(
                        alert_id=f"{pair_id}::visual_err",
                        severity=AlertSeverity.WARNING,
                        category=AlertCategory.VISUAL,
                        title="Visual Diff Analysis Skipped (Video Decode Error)",
                        detail=f"Could not decode camera pair '{cam_a.camera_key}'/'{cam_b.camera_key}': {exc}",
                        episode_pair_id=pair_id,
                        run_side="BOTH",
                    )
                )
                vis = None

            if vis is not None:
                visual_computed += 1
                vis_curve = vis.visual_divergence_curve
                mot_a = vis.motion_energy_a
                mot_b = vis.motion_energy_b

                if first_div_frame is None and vis_curve:
                    v_idx, v_peak = _detect_first_divergence_index(vis_curve)
                    if vis.rgb_bgr_swap_score >= 0.30 and len(vis_curve) >= 3 and min(vis_curve[:3]) > 0.04:
                        v_idx = 0
                    first_div_frame = v_idx
                    peak_div = round(v_peak, 5) if math.isfinite(v_peak) else 0.0
                    if v_idx is not None:
                        div_source = "visual"

                if vis.rgb_bgr_swap_score >= 0.30:
                    alerts.append(
                        ForensicAlert(
                            alert_id=f"{pair_id}::rgb_bgr_swap",
                            severity=AlertSeverity.CRITICAL,
                            category=AlertCategory.VISUAL,
                            title=f"Suspected RGB↔BGR Channel Inversion (score {vis.rgb_bgr_swap_score:.2f})",
                            detail=(
                                "Swapping Red and Blue channels on Run B reduces visual frame error against Run A by "
                                f"{vis.rgb_bgr_swap_score * 100:.0f}%. Verify camera order and scene content before attributing a cause."
                            ),
                            episode_pair_id=pair_id,
                            frame_index=0,
                            timestamp_s=0.0,
                            run_side="B",
                            metric_value=vis.rgb_bgr_swap_score,
                            threshold_value=0.30,
                            remediation="Verify `cv2.cvtColor(..., cv2.COLOR_BGR2RGB)` or `XPL-RGB1` marker before inference.",
                        )
                    )

                for side_lbl, ranges in (("A", vis.frozen_ranges_a), ("B", vis.frozen_ranges_b)):
                    if ranges:
                        s0, s1 = ranges[0]
                        alerts.append(
                            ForensicAlert(
                                alert_id=f"{pair_id}::frozen_cam_{side_lbl}_{s0}",
                                severity=AlertSeverity.WARNING,
                                category=AlertCategory.VISUAL,
                                title=f"Run {side_lbl} Frozen Camera / Motion Stall (frames {s0}–{s1})",
                                detail=f"Camera image stayed static for {s1 - s0 + 1} consecutive frames.",
                                episode_pair_id=pair_id,
                                frame_index=s0,
                                timestamp_s=round(s0 / max(fps, 1.0), 3),
                                run_side=side_lbl,  # type: ignore[arg-type]
                            )
                        )

        # Inline runtime forensics: chunk seams & latency deadlines
        seam_a, seam_alerts_a = _compute_chunk_seam_metrics(tel_a, "A", pair_id)
        seam_b, seam_alerts_b = _compute_chunk_seam_metrics(tel_b, "B", pair_id)
        alerts.extend(seam_alerts_a)
        alerts.extend(seam_alerts_b)
        p95_a, lat_alerts_a = _check_latency_deadlines(tel_a, "A", pair_id, control_deadline_ms)
        p95_b, lat_alerts_b = _check_latency_deadlines(tel_b, "B", pair_id, control_deadline_ms)
        alerts.extend(lat_alerts_a)
        alerts.extend(lat_alerts_b)

        frame_count = max(
            ea.num_steps if ea else 0,
            eb.num_steps if eb else 0,
            len(vis_curve),
            len(kin_delta_curve),
        )
        first_div_time = (
            round(first_div_frame / max(fps, 1.0), 3) if first_div_frame is not None else None
        )

        pair_summaries.append(
            EpisodePairSummary(
                pair_id=pair_id,
                pair_key=pkey,
                task_name=task_name,
                episode_index=ep_index,
                seed=seed,
                seed_matched=seed_matched,
                comparison_basis=("unmatched" if not ea or not eb else "conflict" if not comparable
                                  else "task_seed" if seed_matched else "index_only"),
                category=cat,
                episode_a=ea,
                episode_b=eb,
                first_divergence_frame=first_div_frame,
                first_divergence_time_s=first_div_time,
                divergence_source=div_source,  # type: ignore[arg-type]
                peak_divergence_score=peak_div,
                dtw_distance=dtw_dist,
                chunk_seam_ratio_a=seam_a,
                chunk_seam_ratio_b=seam_b,
                p95_latency_ms_a=p95_a,
                p95_latency_ms_b=p95_b,
                top_divergent_dofs=top_dofs,
                alerts=alerts,
                frame_count=frame_count,
                fps=fps,
                visual_divergence_curve=vis_curve,
                motion_energy_a=mot_a,
                motion_energy_b=mot_b,
                kinematic_delta_curve=kin_delta_curve,
            )
        )

    # Sort pairs: PASS->FAIL regressions first (ordered by alert severity & peak divergence!)
    pair_summaries.sort(
        key=lambda p: (
            _PAIR_SORT_ORDER[p.category],
            -sum(2 if a.severity == AlertSeverity.CRITICAL else 1 for a in p.alerts),
            -p.peak_divergence_score,
            p.pair_key,
        )
    )

    stats = compute_statistical_verdict(run_a, run_b, pair_summaries)

    # Hygiene alert: duplicate run outcomes or unseeded pairing
    if stats.duplicate_outcome_warning:
        run_alerts.append(
            ForensicAlert(
                alert_id="run::duplicate_outcome_fingerprint",
                severity=AlertSeverity.WARNING,
                category=AlertCategory.HYGIENE,
                title="Identical Episode Outcomes Detected Across Run A & Run B",
                detail=(
                    "Every paired episode has identical success outcome and step count. "
                    "Verify you did not accidentally point Run A and Run B at the same eval folder!"
                ),
                run_side="BOTH",
            )
        )
    if run_a.checkpoint and run_b.checkpoint:
        stats.evidence_gaps.extend(checkpoint_gaps(run_a.checkpoint, run_b.checkpoint))
    elif run_a.checkpoint or run_b.checkpoint:
        stats.evidence_gaps.append("Only one checkpoint is available.")
    if stats.evidence_gaps:
        run_alerts.append(ForensicAlert(
            alert_id="run::coverage", severity=AlertSeverity.WARNING,
            category=AlertCategory.HYGIENE, title="Insufficient evidence for automated release",
            detail=" ".join(stats.evidence_gaps),
        ))

    dim_a = next((e.action_dim for e in run_a.episodes if e.action_dim > 0), 0)
    dim_b = next((e.action_dim for e in run_b.episodes if e.action_dim > 0), 0)
    if dim_a > 0 and dim_b > 0 and dim_a != dim_b:
        run_alerts.append(
            ForensicAlert(
                alert_id="run::action_dim_mismatch",
                severity=AlertSeverity.WARNING,
                category=AlertCategory.CONTRACT,
                title=f"Action Dimension Mismatch (Run A={dim_a}-DoF vs Run B={dim_b}-DoF)",
                detail=(
                    f"Run A logs {dim_a}-DoF actions while Run B logs {dim_b}-DoF actions. "
                    "Kinematic comparisons require equal dimensions."
                ),
                run_side="BOTH",
                remediation="Verify both runs share the same action space (e.g., joint angles vs EEF delta or single-arm vs bimanual).",
            )
        )

    # Effective tier is highest tier available across both runs
    tiers = {run_a.tier, run_b.tier}
    if IngestionTier.TIER_1_TAP in tiers:
        eff_tier = IngestionTier.TIER_1_TAP
    elif IngestionTier.TIER_0B_STRUCTURED in tiers:
        eff_tier = IngestionTier.TIER_0B_STRUCTURED
    else:
        eff_tier = IngestionTier.TIER_0A_VIDEO

    default_pair_id = pair_summaries[0].pair_id if pair_summaries else None

    report = ComparisonReport(
        generated_at_iso=datetime.now(UTC).isoformat(),
        run_a=run_a,
        run_b=run_b,
        effective_tier=eff_tier,
        stats=stats,
        pairs=pair_summaries,
        run_alerts=run_alerts,
        default_pair_id=default_pair_id,
        control_deadline_ms=control_deadline_ms,
    )
    return report, telemetry_cache
