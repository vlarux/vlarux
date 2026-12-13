"""Minimal runnable example: record paired Baseline vs Candidate runs with `TraceRecorder`.

Usage:
    python examples/emit_vlarux_trace.py --out ./example_traces
    vlarux validate ./example_traces/baseline.vlarux --strict
    vlarux diff ./example_traces/baseline.vlarux ./example_traces/candidate.vlarux
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from vlarux import TraceRecorder


def _make_frame(step: int, total: int, color: tuple[int, int, int]) -> np.ndarray:
    img = np.full((120, 160, 3), (20, 26, 36), dtype=np.uint8)
    x = int(20 + (step / max(1, total - 1)) * 100)
    img[45:75, x : x + 24] = color
    return img


def record_pair(out_root: Path) -> tuple[Path, Path]:
    action_names = ["shoulder_pan", "shoulder_lift", "elbow", "wrist_pitch", "wrist_roll", "gripper"]
    run_a = out_root / "baseline.vlarux"
    run_b = out_root / "candidate.vlarux"

    for bundle_path, is_candidate in ((run_a, False), (run_b, True)):
        with TraceRecorder(
            bundle_path,
            fps=20.0,
            control_hz=20.0,
            producer="vlarux-example",
            action_names=action_names,
            state_names=action_names,
        ) as rec:
            for ep_i, seed in enumerate((101, 102, 103)):
                regressed = is_candidate and ep_i < 2
                with rec.episode(
                    task_name="pick_red_cube",
                    episode_index=ep_i,
                    seed=seed,
                    prompt="pick up the red cube",
                ) as ep:
                    n_steps = 32
                    for t in range(n_steps):
                        base = np.sin(t * 0.12 + np.arange(6) * 0.4) * 0.4
                        act = base.copy()
                        if regressed and t >= 16:
                            act[2] += 0.45
                        chunk = None
                        if t % 8 == 0:
                            chunk = np.stack([act + 0.02 * k for k in range(16)], axis=0)
                            if regressed and t == 16:
                                chunk[8:, 2] -= 0.55  # Replanning seam snap
                        rtt = 138.0 if (regressed and t == 16) else 19.5
                        ep.log_step(
                            action=act,
                            state=base * 0.95,
                            images={"front": _make_frame(t, n_steps, (220, 60, 60) if regressed else (20, 184, 166))},
                            chunk=chunk,
                            executed_steps=8,
                            reward=1.0 if (not regressed and t == n_steps - 1) else 0.0,
                            done=(t == n_steps - 1),
                            total_rtt_ms=rtt,
                            policy_infer_ms=rtt * 0.8,
                            server_infer_ms=rtt * 0.85,
                        )
                    ep.set_outcome(success=not regressed)
    return run_a, run_b


def main() -> None:
    parser = argparse.ArgumentParser(description="Emit a pair of `.vlarux` v1 trace bundles using TraceRecorder.")
    parser.add_argument("--out", type=Path, default=Path("example_traces"), help="Output directory")
    args = parser.parse_args()
    run_a, run_b = record_pair(args.out)
    print(f"Wrote paired traces:\n  Run A: {run_a}\n  Run B: {run_b}")
    print(f"Inspect now:\n  vlarux diff {run_a} {run_b}")


if __name__ == "__main__":
    main()
