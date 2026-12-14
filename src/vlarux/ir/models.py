from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _VlaBaseModel(BaseModel):
    """Base IR model guaranteeing RFC 8259 JSON serialization (`NaN`/`Inf` -> `null`)."""

    model_config = ConfigDict(ser_json_inf_nan="null")


class IngestionTier(StrEnum):
    TIER_0A_VIDEO = "tier_0a_video"
    TIER_0B_STRUCTURED = "tier_0b_structured"
    TIER_1_TAP = "tier_1_tap"


class RunFormat(StrEnum):
    MP4_FOLDER = "mp4_folder"
    OPENVLA_MP4 = "openvla_mp4"
    OPENPI_MP4 = "openpi_mp4"
    GROOT_MP4 = "groot_mp4"
    LEROBOT_EVAL = "lerobot_eval"
    LEROBOT_V3 = "lerobot_v3"
    LEROBOT_V21 = "lerobot_v21"
    ALLENAI_SQLITE = "allenai_sqlite"
    INSPECT_ROBOTS = "inspect_robots"
    VLARUX_TAP = "vlarux_tap"
    HDF5_ROLLOUT = "hdf5_rollout"
    GENERIC_TABLE = "generic_table"


class EpisodeOutcome(StrEnum):
    SUCCESS = "success"
    FAIL = "fail"
    ERROR = "error"
    UNKNOWN = "unknown"


class PairCategory(StrEnum):
    REGRESSION = "pass_to_fail"  # A PASS -> B FAIL (highest priority!)
    IMPROVEMENT = "fail_to_pass"  # A FAIL -> B PASS
    BOTH_FAIL = "fail_to_fail"
    BOTH_PASS = "pass_to_pass"
    PARTIAL = "partial_or_unknown"


class AlertSeverity(StrEnum):
    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"


class AlertCategory(StrEnum):
    CONTRACT = "checkpoint_contract"
    CHUNK_SEAM = "chunk_seam"
    LATENCY = "latency_deadline"
    ACTUATOR = "actuator_anomaly"
    VISUAL = "visual_sensor"
    HYGIENE = "eval_hygiene"


class CameraSource(_VlaBaseModel):
    camera_key: str
    video_path: str
    fps: float = 30.0
    width: int = 0
    height: int = 0
    frame_count: int = 0
    codec: str = "unknown"
    from_timestamp: float = 0.0
    to_timestamp: float | None = None
    frame_offset: int = 0  # e.g. N+1 reset frame in AllenAI LIBERO
    proxy_video_id: str | None = None


class ActionChunkRecord(_VlaBaseModel):
    """Full predicted future action chunk [H, A] at a specific inference step."""

    step_index: int
    timestamp_s: float
    chunk: list[list[float]]  # shape [horizon, action_dim]
    executed_steps: int | None = None
    seam_l2_jump: float | None = None


class LatencyPoint(_VlaBaseModel):
    step_index: int
    timestamp_s: float
    total_rtt_ms: float
    policy_infer_ms: float | None = None
    server_infer_ms: float | None = None
    prev_total_ms: float | None = None
    wire_overhead_ms: float | None = None


class EpisodeRecord(_VlaBaseModel):
    episode_uid: str
    pair_key: str  # canonical matching key: f"{task_key}::ep{episode_index}" or seed-based
    task_name: str = "default"
    task_id: int = 0
    episode_index: int = 0
    seed: int | None = None
    prompt: str | None = None
    outcome: EpisodeOutcome = EpisodeOutcome.UNKNOWN
    success: bool | None = None
    total_reward: float | None = None
    max_reward: float | None = None
    num_steps: int = 0
    fps: float = 30.0
    duration_s: float = 0.0
    cameras: list[CameraSource] = Field(default_factory=list)
    has_actions: bool = False
    has_states: bool = False
    has_chunks: bool = False
    has_latency: bool = False
    action_dim: int = 0
    state_dim: int = 0
    action_names: list[str] = Field(default_factory=list)
    state_names: list[str] = Field(default_factory=list)
    source_meta: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


class EpisodeTelemetry(_VlaBaseModel):
    """Per-step telemetry arrays for one episode (loaded on demand or cached)."""

    episode_uid: str
    timestamps: list[float] = Field(default_factory=list)
    states: list[list[float]] = Field(default_factory=list)  # [T, state_dim]
    actions: list[list[float]] = Field(default_factory=list)  # [T, action_dim]
    rewards: list[float] = Field(default_factory=list)
    dones: list[bool] = Field(default_factory=list)
    chunks: list[ActionChunkRecord] = Field(default_factory=list)
    latencies: list[LatencyPoint] = Field(default_factory=list)
    action_names: list[str] = Field(default_factory=list)
    state_names: list[str] = Field(default_factory=list)


class NormStatSummary(_VlaBaseModel):
    feature_key: str
    norm_mode: str = "unknown"
    dim: int = 0
    mean: list[float] = Field(default_factory=list)
    std: list[float] = Field(default_factory=list)
    min_val: list[float] = Field(default_factory=list)
    max_val: list[float] = Field(default_factory=list)
    q01: list[float] = Field(default_factory=list)
    q99: list[float] = Field(default_factory=list)
    zero_std_dims: list[int] = Field(default_factory=list)


class CheckpointContract(_VlaBaseModel):
    path: str
    ecosystem: str = "unknown"  # lerobot | openpi | groot | unknown
    policy_type: str | None = None
    chunk_size: int | None = None  # resolved chunk_size ?? horizon
    horizon_field_name: str | None = None
    n_action_steps: int | None = None
    n_obs_steps: int | None = None
    action_dim: int | None = None
    state_dim: int | None = None
    embodiment_tag: str | None = None
    normalization_mapping: dict[str, str] = Field(default_factory=dict)
    norm_stats: dict[str, NormStatSummary] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class RunRecord(_VlaBaseModel):
    run_id: str
    label: str
    source_path: str
    detected_format: RunFormat
    tier: IngestionTier
    episodes: list[EpisodeRecord] = Field(default_factory=list)
    checkpoint: CheckpointContract | None = None
    warnings: list[str] = Field(default_factory=list)
    metadata: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


class ForensicAlert(_VlaBaseModel):
    alert_id: str
    severity: AlertSeverity
    category: AlertCategory
    title: str
    detail: str
    episode_pair_id: str | None = None
    frame_index: int | None = None
    timestamp_s: float | None = None
    channel_index: int | None = None
    channel_name: str | None = None
    run_side: Literal["A", "B", "BOTH"] = "BOTH"
    metric_value: float | None = None
    threshold_value: float | None = None
    remediation: str | None = None


class DoFRankEntry(_VlaBaseModel):
    dim_index: int
    name: str
    semantic_verified: bool = False
    mean_abs_delta: float
    max_abs_delta: float
    peak_frame: int
    divergence_share: float


class EpisodePairSummary(_VlaBaseModel):
    pair_id: str
    pair_key: str
    task_name: str
    episode_index: int
    seed: int | None = None
    seed_matched: bool = False
    comparison_basis: Literal["task_seed", "index_only", "unmatched", "conflict"] = "index_only"
    category: PairCategory
    episode_a: EpisodeRecord | None = None
    episode_b: EpisodeRecord | None = None
    first_divergence_frame: int | None = None
    first_divergence_time_s: float | None = None
    divergence_source: Literal["kinematic", "visual", "none"] = "none"
    peak_divergence_score: float = 0.0
    dtw_distance: float | None = None
    chunk_seam_ratio_a: float | None = None
    chunk_seam_ratio_b: float | None = None
    p95_latency_ms_a: float | None = None
    p95_latency_ms_b: float | None = None
    top_divergent_dofs: list[DoFRankEntry] = Field(default_factory=list)
    alerts: list[ForensicAlert] = Field(default_factory=list)
    frame_count: int = 0
    fps: float = 30.0
    visual_divergence_curve: list[float] = Field(default_factory=list)
    motion_energy_a: list[float] = Field(default_factory=list)
    motion_energy_b: list[float] = Field(default_factory=list)
    kinematic_delta_curve: list[float] = Field(default_factory=list)


class RunStatsSummary(_VlaBaseModel):
    label: str
    n_total: int
    n_scored: int
    n_success: int
    success_rate: float
    wilson_ci_low: float
    wilson_ci_high: float
    avg_steps: float


class TaskStatRow(_VlaBaseModel):
    task_name: str
    n_paired: int
    a_pass_b_pass: int
    a_pass_b_fail: int
    a_fail_b_pass: int
    a_fail_b_fail: int
    sr_a: float
    sr_b: float
    delta_pp: float
    mcnemar_p: float
    fdr_q: float


class StatisticalVerdict(_VlaBaseModel):
    run_a: RunStatsSummary
    run_b: RunStatsSummary
    delta_pp: float | None
    overall_delta_pp: float | None = None
    evidence_gaps: list[str] = Field(default_factory=list)
    n_paired: int
    n_unpaired_a: int
    n_unpaired_b: int
    a_pass_b_pass: int
    a_pass_b_fail: int  # regressions
    a_fail_b_pass: int  # improvements
    a_fail_b_fail: int
    mcnemar_exact_p: float | None
    paired_ci95_pp: tuple[float, float] | None = None
    verdict_label: str  # e.g. "SIGNIFICANT REGRESSION", "NO SIGNIFICANT DIFFERENCE", "SIGNIFICANT IMPROVEMENT"
    duplicate_outcome_warning: bool = False
    per_task: list[TaskStatRow] = Field(default_factory=list)


class DaggerSlice(_VlaBaseModel):
    slice_id: str
    pair_id: str
    task_name: str
    episode_index: int
    start_frame: int
    end_frame: int
    start_time_s: float
    end_time_s: float
    tag: str = "regression"
    note: str = ""
    run_side: Literal["A", "B", "BOTH"] = "B"


class ComparisonReport(_VlaBaseModel):
    schema_version: str = "vlarux.comparison.v2"
    generated_at_iso: str
    run_a: RunRecord
    run_b: RunRecord
    effective_tier: IngestionTier
    stats: StatisticalVerdict
    pairs: list[EpisodePairSummary] = Field(default_factory=list)
    run_alerts: list[ForensicAlert] = Field(default_factory=list)
    default_pair_id: str | None = None
    control_deadline_ms: float = 100.0
