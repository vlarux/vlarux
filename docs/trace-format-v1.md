# `.vlarux` Open Closed-Loop Trace Format Specification (v1.0)

`vlarux` supports zero-instrumentation ingestion of existing robotics formats (bare MP4s, LeRobot `v3.0`/`v2.1`, AllenAI SQLite, `inspect-robots` EvalLogs). When you want **Tier-1 forensic fidelity** — full `[H, A]` predicted Action Chunk Whiskers plus per-step inference & wire-overhead Latency Waterfalls — `.vlarux` v1.0 provides a minimal, language-agnostic, self-contained directory format.

A `.vlarux` trace bundle can be produced either transparently by `vlarux tap` (zero changes to policy or eval code) or directly by any simulator, robot controller, or custom eval script in ~25 lines of pure Python (no `torch`, no `vlarux` runtime dependency required).

---

## 1. Directory Layout

```text
my_run.vlarux/
├── vlarux_manifest.json          # Required root manifest (JSON, UTF-8)
└── episodes/
    └── ep_0000/                    # Path referenced by manifest `episodes[i].dir`
        ├── steps.parquet           # Optional per-step state/action/reward/latency table
        ├── chunks.jsonl            # Optional [H, A] predicted action chunks (1 JSON object/line)
        ├── front.mp4               # Optional camera videos (H.264 recommended; any FFmpeg codec accepted)
        └── wrist.mp4
```

All paths inside `vlarux_manifest.json` **must be relative** and resolve strictly inside the `.vlarux` bundle root (absolute paths and `..` traversal components are rejected by `vlarux` for security).

---

## 2. `vlarux_manifest.json` Schema

Export the authoritative JSON Schema at any time via:

```bash
vlarux schema --target trace
```

Example minimal manifest:

```json
{
  "schema_version": "1.0",
  "producer": "custom_mujoco_eval",
  "codec": "openpi_ws",
  "fps": 20.0,
  "control_hz": 20.0,
  "action_names": ["shoulder_pan", "shoulder_lift", "elbow", "wrist_pitch", "wrist_roll", "gripper"],
  "state_names": ["shoulder_pan", "shoulder_lift", "elbow", "wrist_pitch", "wrist_roll", "gripper"],
  "episodes": [
    {
      "dir": "episodes/ep_0000",
      "task_name": "pick_red_cube",
      "episode_index": 0,
      "seed": 42,
      "prompt": "pick up the red cube and place it on the teal pad",
      "success": true,
      "total_reward": 1.0,
      "max_reward": 1.0,
      "num_steps": 120,
      "action_dim": 6,
      "state_dim": 6,
      "cameras": {
        "front": "front.mp4",
        "wrist": "wrist.mp4"
      },
      "has_chunks": true,
      "has_latency": true
    }
  ]
}
```

### Pairing Key Rules

When `vlarux diff run_a.vlarux run_b.vlarux` pairs episodes across runs:
- If `seed` is non-null: `pair_key = "<task_name>::seed<seed>"` (exact deterministic seed pairing).
- Otherwise: `pair_key = "<task_name>::ep<episode_index:04d>"`.

---

## 3. `steps.parquet` Columns

Apache Parquet table with one row per executed control step `t ∈ [0, T-1]`. All columns are optional; include whichever signals your controller has:

| Column | Arrow Type | Units / Semantics |
| :--- | :--- | :--- |
| `step_index` | `int64` | 0-based control step index |
| `timestamp_s` | `float64` | Episode-relative timestamp in seconds |
| `state` | `list<float32\|float64>` | Proprioceptive joint/EEF state vector of length `S` |
| `action` | `list<float32\|float64>` | Executed action command vector of length `A` |
| `reward` | `float64` | Step reward |
| `done` | `bool` | Termination / truncation flag |
| `total_rtt_ms` | `float64` | End-to-end client-observed inference RTT in milliseconds |
| `policy_infer_ms` | `float64` | Model forward-pass latency in milliseconds |
| `server_infer_ms` | `float64` | Total server-side processing time in milliseconds (`wire_overhead_ms = max(0, total_rtt_ms - server_infer_ms)`) |
| `prev_total_ms` | `float64` | Previous step total server time reported by OpenPI `server_timing` |

**NaN/Inf Preservation Contract:** Non-finite floats (`NaN`, `±Inf`) in `action` or `state` should be preserved verbatim in Parquet (do not silently replace with `0.0`). `vlarux` detects non-finite actuator spikes as `CRITICAL` forensic alerts before JSON-serializing them as `null` for browser visualization.

---

## 4. `chunks.jsonl` Schema

Newline-delimited JSON (`UTF-8`), one line per policy inference call that returns an action chunk matrix of shape `[H, A]`:

```json
{"step_index": 0, "timestamp_s": 0.0, "executed_steps": 8, "chunk": [[0.12, -0.34, 0.51], [0.14, -0.31, 0.50], [0.16, -0.28, 0.49]]}
{"step_index": 8, "timestamp_s": 0.4, "executed_steps": 8, "chunk": [[0.22, -0.25, 0.44], [0.24, -0.22, 0.42], [0.26, -0.19, 0.41]]}
```

- `chunk[k][d]` is the policy's prediction for relative step `step_index + k` on action channel `d`.
- `executed_steps` (`n_action_steps`) is how many steps were actually executed before the next chunk replaced it. When `executed_steps < H`, `vlarux` computes the exact **Overlap-4 Replanning Seam Ratio** between the abandoned suffix of chunk `i` and the fresh prefix of chunk `i+1`.

Export the chunk line JSON Schema via `vlarux schema --target chunk`.

---

## 5. Python Producer SDK (`TraceRecorder`) & Zero-Dependency Emitter

If `vlarux` is installed in your evaluation environment, use the built-in zero-torch streaming `TraceRecorder` (5 lines of code, streams RGB frames directly into short-GOP H.264 MP4s and produces schema-compliant `.vlarux` v1 bundles that pass `vlarux validate --strict` on finite non-empty runs):

```python
from vlarux import TraceRecorder

with TraceRecorder("candidate.vlarux", fps=20.0, action_names=["j0", "j1", "gripper"]) as rec:
    with rec.episode(task_name="pick_red_cube", seed=42, prompt="pick red cube") as ep:
        ep.log_step(
            action=act, state=obs_state, images={"front": rgb_uint8},
            chunk=pred_chunk_hx3, executed_steps=8, total_rtt_ms=18.2, reward=rew,
        )
        ep.set_outcome(success=True)
```

See runnable examples in [`examples/emit_vlarux_trace.py`](https://github.com/vlarux/vlarux/blob/main/examples/emit_vlarux_trace.py) and [`examples/lerobot_eval_hook.py`](https://github.com/vlarux/vlarux/blob/main/examples/lerobot_eval_hook.py).

If you prefer **zero `vlarux` dependency** inside your simulator container, any evaluation script can emit a valid `.vlarux` v1 bundle using only `json` and `pyarrow`:

```python
import json
import math
from pathlib import Path
import pyarrow as pa
import pyarrow.parquet as pq

def _clean_json(v):
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, list):
        return [_clean_json(x) for x in v]
    if isinstance(v, dict):
        return {k: _clean_json(val) for k, val in v.items()}
    return v

def write_vlarux_episode(
    bundle_dir: Path,
    ep_idx: int,
    task_name: str,
    seed: int,
    success: bool,
    actions: list[list[float]],
    states: list[list[float]],
    chunks: list[dict],   # [{"step_index": t, "timestamp_s": ts, "executed_steps": 8, "chunk": [[...]]}]
    rtts_ms: list[float],
    fps: float = 20.0,
) -> dict:
    ep_rel = f"episodes/ep_{ep_idx:04d}"
    ep_dir = bundle_dir / ep_rel
    ep_dir.mkdir(parents=True, exist_ok=True)

    n = len(actions)
    pq.write_table(
        pa.table({
            "step_index": pa.array(list(range(n)), type=pa.int64()),
            "timestamp_s": pa.array([i / fps for i in range(n)], type=pa.float64()),
            "state": pa.array(states, type=pa.list_(pa.float64())),
            "action": pa.array(actions, type=pa.list_(pa.float64())),
            "total_rtt_ms": pa.array(rtts_ms, type=pa.float64()),
        }),
        ep_dir / "steps.parquet",
    )
    if chunks:
        with (ep_dir / "chunks.jsonl").open("w", encoding="utf-8") as f:
            for ch in chunks:
                f.write(json.dumps(_clean_json(ch), allow_nan=False) + "\n")

    return {
        "dir": ep_rel,
        "task_name": task_name,
        "episode_index": ep_idx,
        "seed": seed,
        "success": success,
        "num_steps": n,
        "action_dim": len(actions[0]) if actions else 0,
        "state_dim": len(states[0]) if states else 0,
        "has_chunks": len(chunks) > 0,
        "has_latency": len(rtts_ms) > 0,
    }

# Finalize by writing vlarux_manifest.json at bundle_dir root:
# (bundle_dir / "vlarux_manifest.json").write_text(
#     json.dumps({"schema_version": "1.0", "fps": 20.0, "episodes": [ep_entry]}, indent=2, allow_nan=False),
#     encoding="utf-8",
# )
```

Validate your emitted bundle immediately with:

```bash
vlarux validate ./my_run.vlarux --strict
```
