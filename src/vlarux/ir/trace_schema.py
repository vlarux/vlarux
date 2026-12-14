from __future__ import annotations

from typing import Annotated

from pydantic import ConfigDict, Field

from vlarux.ir.models import _VlaBaseModel

FiniteFloat = Annotated[float, Field(allow_inf_nan=False)]


class VlaruxEpisodeEntryV1(_VlaBaseModel):
    """Per-episode entry inside `vlarux_manifest.json` (Open Trace Format v1)."""

    model_config = ConfigDict(extra="allow", ser_json_inf_nan="null")

    dir: str = Field(
        description="Relative path inside the trace bundle pointing to the episode directory (e.g. 'episodes/ep_0000')."
    )
    task_name: str = Field(default="default", description="Task or scene identifier used for paired matching.")
    episode_index: int = Field(default=0, ge=0, description="Zero-based episode index within the task.")
    seed: int | None = Field(default=None, description="Optional deterministic environment seed for exact seed-matched pairing.")
    prompt: str | None = Field(default=None, description="Optional language instruction passed to the VLA policy.")
    success: bool | None = Field(default=None, description="Episode binary outcome (`true`, `false`, or `null` if unscored).")
    total_reward: float | None = Field(default=None, allow_inf_nan=False, description="Cumulative episode reward.")
    max_reward: float | None = Field(default=None, allow_inf_nan=False, description="Peak step reward.")
    num_steps: int = Field(default=0, ge=0, description="Total executed control steps.")
    fps: float | None = Field(default=None, gt=0.0, allow_inf_nan=False, description="Optional per-episode control/video frame rate override (Hz).")
    action_dim: int = Field(default=0, ge=0, description="Action vector dimensionality A.")
    state_dim: int = Field(default=0, ge=0, description="Proprioceptive state vector dimensionality S.")
    action_names: list[str] | None = Field(default=None, description="Optional per-episode DoF channel labels for actions.")
    state_names: list[str] | None = Field(default=None, description="Optional per-episode DoF channel labels for states.")
    cameras: dict[str, str] = Field(
        default_factory=dict,
        description="Map of camera role (e.g. 'front', 'wrist') to relative MP4 path inside the episode or trace directory.",
    )
    has_chunks: bool = Field(default=False, description="True if `chunks.jsonl` with `[H, A]` action-chunk predictions is present.")
    has_latency: bool = Field(default=False, description="True if per-step inference/RTT timing columns are present in `steps.parquet`.")


class VlaruxTraceManifestV1(_VlaBaseModel):
    """Root manifest schema for `.vlarux` v1 closed-loop policy trace bundles (`vlarux_manifest.json`)."""

    model_config = ConfigDict(extra="allow", ser_json_inf_nan="null")

    schema_version: str = Field(default="1.0", description="Trace bundle format version ('1.0').")
    producer: str = Field(default="vlarux", description="Tool or harness that emitted this trace bundle.")
    codec: str = Field(default="openpi_ws", description="Wire protocol codec or simulator source identifier.")
    fps: float = Field(default=30.0, gt=0.0, allow_inf_nan=False, description="Nominal camera/control frame rate in Hz.")
    control_hz: float = Field(default=30.0, gt=0.0, allow_inf_nan=False, description="Nominal policy control loop frequency in Hz.")
    action_names: list[str] = Field(default_factory=list, description="Default action channel names (length A).")
    state_names: list[str] = Field(default_factory=list, description="Default proprioceptive state channel names (length S).")
    checkpoint_path: str | None = Field(
        default=None,
        description="Optional relative path inside the trace bundle to a checkpoint metadata snapshot.",
    )
    episodes: list[VlaruxEpisodeEntryV1] = Field(
        default_factory=list,
        description="Ordered list of recorded episodes in this evaluation run.",
    )


class VlaruxChunkLineV1(_VlaBaseModel):
    """Single JSONL record inside `episodes/<ep_id>/chunks.jsonl` (Open Trace Format v1)."""

    model_config = ConfigDict(extra="allow", ser_json_inf_nan="null")

    step_index: int = Field(ge=0, description="Control step index when this action chunk was predicted.")
    timestamp_s: float = Field(default=0.0, allow_inf_nan=False, description="Episode-relative wall/sim timestamp in seconds.")
    chunk: list[list[FiniteFloat | None]] = Field(
        description="Full predicted action chunk matrix of shape [H, A] (non-finite values serialized as null)."
    )
    executed_steps: int | None = Field(
        default=None,
        ge=0,
        description="Null when unobserved. Number of open-loop steps executed from this chunk before the next replanning call (`n_action_steps`).",
    )
