"""Drop-in LeRobot / Gymnasium eval-loop wrapper emitting Tier-1 `.vlarux` v1 traces.

Copy the `run_eval_with_vlarux` helper into your existing eval loop to capture full
`[H, A]` predicted Action Chunk Whiskers and exact wall-clock inference latency without
modifying your model weights or training code.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from vlarux import TraceRecorder


def run_eval_with_vlarux(
    env: Any,
    policy_predict_chunk: Callable[[dict[str, Any]], np.ndarray],
    output_trace: Path,
    *,
    task_name: str,
    seeds: Sequence[int],
    n_action_steps: int = 8,
    max_steps: int = 200,
    fps: float = 20.0,
    action_names: Sequence[str] | None = None,
    state_names: Sequence[str] | None = None,
) -> Path:
    """Execute a closed-loop evaluation while streaming a `.vlarux` v1 bundle."""
    if n_action_steps < 1:
        raise ValueError(f"n_action_steps must be >= 1 (got {n_action_steps}).")
    if max_steps < 1:
        raise ValueError(f"max_steps must be >= 1 (got {max_steps}).")

    with TraceRecorder(
        output_trace,
        fps=fps,
        control_hz=fps,
        producer="lerobot-eval-hook",
        action_names=action_names,
        state_names=state_names,
    ) as rec:
        for ep_idx, seed in enumerate(seeds):
            obs, info = env.reset(seed=int(seed))
            action_queue: list[np.ndarray] = []
            success = False

            with rec.episode(
                task_name=task_name,
                episode_index=ep_idx,
                seed=int(seed),
                prompt=str(info.get("prompt")) if isinstance(info, Mapping) and info.get("prompt") else None,
            ) as ep:
                for _t in range(max_steps):
                    predicted_chunk: np.ndarray | None = None
                    executed_horizon = 1
                    rtt_ms: float | None = None

                    if not action_queue:
                        t0 = time.perf_counter()
                        raw_chunk = np.asarray(policy_predict_chunk(obs), dtype=np.float32)
                        rtt_ms = (time.perf_counter() - t0) * 1000.0
                        if raw_chunk.ndim == 3 and raw_chunk.shape[0] == 1:
                            raw_chunk = raw_chunk[0]
                        elif raw_chunk.ndim == 1:
                            raw_chunk = raw_chunk[None, :]
                        if raw_chunk.ndim != 2 or raw_chunk.shape[0] == 0 or raw_chunk.shape[1] == 0:
                            raise ValueError(
                                f"policy_predict_chunk must return (A,), (H, A), or (1, H, A) (got {raw_chunk.shape})."
                            )
                        predicted_chunk = raw_chunk
                        executed_horizon = min(n_action_steps, int(raw_chunk.shape[0]))
                        action_queue = [raw_chunk[k] for k in range(executed_horizon)]

                    act = action_queue.pop(0)
                    next_obs, reward, terminated, truncated, step_info = env.step(act)
                    done = bool(terminated or truncated)
                    if isinstance(step_info, Mapping) and step_info.get("is_success"):
                        success = True

                    images = obs.get("images") if isinstance(obs, Mapping) else None
                    state = obs.get("state") if isinstance(obs, Mapping) else None
                    ep.log_step(
                        action=act,
                        state=state,
                        images=images if isinstance(images, Mapping) else None,
                        chunk=predicted_chunk,
                        executed_steps=executed_horizon,
                        reward=float(reward),
                        done=done,
                        total_rtt_ms=rtt_ms,
                        policy_infer_ms=rtt_ms,
                    )
                    obs = next_obs
                    if done:
                        break
                ep.set_outcome(success=success)
    return output_trace
