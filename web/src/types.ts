export type IngestionTier = "tier_0a_video" | "tier_0b_structured" | "tier_1_tap";

export type EpisodeOutcome = "success" | "fail" | "error" | "unknown";

export type PairCategory =
  | "pass_to_fail"
  | "fail_to_pass"
  | "fail_to_fail"
  | "pass_to_pass"
  | "partial_or_unknown";

export type AlertSeverity = "critical" | "warning" | "info";

export type AlertCategory =
  | "checkpoint_contract"
  | "chunk_seam"
  | "latency_deadline"
  | "actuator_anomaly"
  | "visual_sensor"
  | "eval_hygiene";

export interface CameraSource {
  camera_key: string;
  video_path: string;
  fps: number;
  width: number;
  height: number;
  frame_count: number;
  codec: string;
  from_timestamp: number;
  to_timestamp: number | null;
  frame_offset: number;
  proxy_video_id: string | null;
}

export interface ActionChunkRecord {
  step_index: number;
  timestamp_s: number;
  chunk: number[][];
  executed_steps: number | null;
  seam_l2_jump: number | null;
}

export interface LatencyPoint {
  step_index: number;
  timestamp_s: number;
  total_rtt_ms: number;
  policy_infer_ms: number | null;
  server_infer_ms: number | null;
  prev_total_ms: number | null;
  wire_overhead_ms: number | null;
}

export interface EpisodeRecord {
  episode_uid: string;
  pair_key: string;
  task_name: string;
  task_id: number;
  episode_index: number;
  seed: number | null;
  prompt: string | null;
  outcome: EpisodeOutcome;
  success: boolean | null;
  total_reward: number | null;
  max_reward: number | null;
  num_steps: number;
  fps: number;
  duration_s: number;
  cameras: CameraSource[];
  has_actions: boolean;
  has_states: boolean;
  has_chunks: boolean;
  has_latency: boolean;
  action_dim: number;
  state_dim: number;
  action_names: string[];
  state_names: string[];
}

export interface EpisodeTelemetry {
  episode_uid: string;
  timestamps: number[];
  states: number[][];
  actions: number[][];
  rewards: number[];
  dones: boolean[];
  chunks: ActionChunkRecord[];
  latencies: LatencyPoint[];
  action_names: string[];
  state_names: string[];
}

export interface PairTelemetryResponse {
  pair_id: string;
  a: EpisodeTelemetry | null;
  b: EpisodeTelemetry | null;
}

export interface NormStatSummary {
  feature_key: string;
  norm_mode: string;
  dim: number;
  mean: number[];
  std: number[];
  min_val: number[];
  max_val: number[];
  q01: number[];
  q99: number[];
  zero_std_dims: number[];
}

export interface CheckpointContract {
  path: string;
  ecosystem: string;
  policy_type: string | null;
  chunk_size: number | null;
  horizon_field_name: string | null;
  n_action_steps: number | null;
  n_obs_steps: number | null;
  action_dim: number | null;
  state_dim: number | null;
  embodiment_tag: string | null;
  normalization_mapping: Record<string, string>;
  norm_stats: Record<string, NormStatSummary>;
  warnings: string[];
}

export interface RunRecord {
  run_id: string;
  label: string;
  source_path: string;
  detected_format: string;
  tier: IngestionTier;
  episodes: EpisodeRecord[];
  checkpoint: CheckpointContract | null;
  warnings: string[];
  metadata: Record<string, string | number | boolean | null>;
}

export interface ForensicAlert {
  alert_id: string;
  severity: AlertSeverity;
  category: AlertCategory;
  title: string;
  detail: string;
  episode_pair_id: string | null;
  frame_index: number | null;
  timestamp_s: number | null;
  channel_index: number | null;
  channel_name: string | null;
  run_side: "A" | "B" | "BOTH";
  metric_value: number | null;
  threshold_value: number | null;
  remediation: string | null;
}

export interface DoFRankEntry {
  dim_index: number;
  name: string;
  semantic_verified: boolean;
  mean_abs_delta: number;
  max_abs_delta: number;
  peak_frame: number;
  divergence_share: number;
}

export interface EpisodePairSummary {
  pair_id: string;
  pair_key: string;
  task_name: string;
  episode_index: number;
  seed: number | null;
  seed_matched: boolean;
  comparison_basis: "task_seed" | "index_only" | "conflict" | "unmatched";
  category: PairCategory;
  episode_a: EpisodeRecord | null;
  episode_b: EpisodeRecord | null;
  first_divergence_frame: number | null;
  first_divergence_time_s: number | null;
  divergence_source: "kinematic" | "visual" | "none";
  peak_divergence_score: number;
  dtw_distance: number | null;
  chunk_seam_ratio_a: number | null;
  chunk_seam_ratio_b: number | null;
  p95_latency_ms_a: number | null;
  p95_latency_ms_b: number | null;
  top_divergent_dofs: DoFRankEntry[];
  alerts: ForensicAlert[];
  frame_count: number;
  fps: number;
  visual_divergence_curve: number[];
  motion_energy_a: number[];
  motion_energy_b: number[];
  kinematic_delta_curve: number[];
}

export interface RunStatsSummary {
  label: string;
  n_total: number;
  n_scored: number;
  n_success: number;
  success_rate: number;
  wilson_ci_low: number;
  wilson_ci_high: number;
  avg_steps: number;
}

export interface TaskStatRow {
  task_name: string;
  n_paired: number;
  a_pass_b_pass: number;
  a_pass_b_fail: number;
  a_fail_b_pass: number;
  a_fail_b_fail: number;
  sr_a: number;
  sr_b: number;
  delta_pp: number;
  mcnemar_p: number;
  fdr_q: number;
}

export interface StatisticalVerdict {
  run_a: RunStatsSummary;
  run_b: RunStatsSummary;
  delta_pp: number | null;
  overall_delta_pp: number | null;
  evidence_gaps: string[];
  paired_ci95_pp: [number, number] | null;
  n_paired: number;
  n_unpaired_a: number;
  n_unpaired_b: number;
  a_pass_b_pass: number;
  a_pass_b_fail: number;
  a_fail_b_pass: number;
  a_fail_b_fail: number;
  mcnemar_exact_p: number | null;
  verdict_label: string;
  duplicate_outcome_warning: boolean;
  per_task: TaskStatRow[];
}

export interface DaggerSlice {
  slice_id: string;
  pair_id: string;
  task_name: string;
  episode_index: number;
  start_frame: number;
  end_frame: number;
  start_time_s: number;
  end_time_s: number;
  tag: string;
  note: string;
  run_side: "A" | "B" | "BOTH";
}

export interface ComparisonReport {
  schema_version: string;
  generated_at_iso: string;
  run_a: RunRecord;
  run_b: RunRecord;
  effective_tier: IngestionTier;
  stats: StatisticalVerdict;
  pairs: EpisodePairSummary[];
  run_alerts: ForensicAlert[];
  default_pair_id: string | null;
  control_deadline_ms: number;
}

export interface StaticBundlePayload {
  bundle_version: string;
  report: ComparisonReport;
  telemetry: Record<string, EpisodeTelemetry>;
  videos_b64: Record<string, string>;
}

declare global {
  interface Window {
    __VLARUX_BUNDLE__?: StaticBundlePayload;
  }
}

export type CompareMode = "side_by_side" | "wipe" | "diff";
export type WhiskerMode = "playhead" | "trail" | "off";
export type VideoEngineTier = "webcodecs" | "video_blob" | "pyav_webp";
