# Ecosystem Adapters & Format Compatibility Matrix

`vlarux` detects the highest-fidelity signal tier available in any folder or file passed to `vlarux diff`, `vlarux bundle`. Use `vlarux validate` for native trace directories.

For a LeRobot comparison, use the evaluation directory containing `eval_info.json`. Prefer `per_task` entries with `task_group`, `task_id` and `metrics.per_episode` rows containing an integer `seed` and boolean `success`. For single-environment `per_episode` records, supply an explicit `task_name`. Unlabeled inputs remain useful for replay. Optional `protocol_id` on the run and `initial_state_id` on a row can expose inconsistent conditions. These are project extensions. See [CI rules](ci-integration.md).

LeRobot v3 episode metadata can also carry a boolean `episode_success` or the exact strings `success` and `failure`. An operator can mark a task successful even when a human helped. The label supplies neither a seed nor evidence of autonomous completion. Where both this field and the frame-level `next.success` outcome are present, conflicting labels become unknown with a warning. Explicit evaluation overrides retain their previous precedence.

## Auto-Detection Priority Order

`vlarux.adapters.detect.load_run_auto()` checks inputs in strict descending richness order:

1. **`.vlarux` Trace Bundle (`Tier 1`)** — Directory containing `vlarux_manifest.json`.
2. **`robocurve/inspect-robots` EvalLog (`Tier 1` / `Tier 0B`)** — `.json` file (or directory containing one) with `eval.inspect_robots_version` and `samples[]`. Reads `record_dirs/*/chunks.jsonl` (`t`, `actions`, `latency_s`, `wall_s`), `actions/*.jsonl` (`dim_labels`), and rendered sibling MP4s.
3. **`allenai/vla-evaluation-harness` SQLite (`Tier 0B` / `Tier 1`)** — `.sqlite`/`.db` file (or directory containing `recording-*.sqlite`).
   - Takes an atomic read-only WAL-safe snapshot via `sqlite3.Connection.backup()` so live mid-run evals are never locked.
   - Replicates upstream `MAX(rowid)` retry deduplication excluding `status = 'skipped'`.
   - Detects LIBERO `N+1` video frames vs `N` step rows and sets `CameraSource.frame_offset = 1` automatically.
   - Gracefully handles actionless benchmarks (SimplerEnv, CALVIN, RoboCasa) by falling back to Visual Divergence + Reward traces.
4. **Hugging Face LeRobot Eval Directory (`Tier 0B` / `Tier 0A`)** — Directory containing `eval_info.json`:
   - When `recordings/` sub-datasets (`--eval.recording=true`) exist, merges all LeRobot v3.0 sub-datasets using task and episode identifiers to join `eval_info.json` outcomes and seeds.
   - When `recording=False` (default), pairs `eval_info.json` outcomes (`per_task` or `per_episode`) with `videos/{group}_{id}/eval_episode_{k}.mp4` and surfaces a reminder on how to unlock Parquet/Chunk traces.
5. **Hugging Face LeRobot `v3.0` / `v2.1` & NVIDIA GR00T N1.7 Dataset (`Tier 0B`)** — Directory containing `meta/info.json`:
   - **v3.0**: Reads `meta/episodes/chunk-*/file-*.parquet`, batches sharded `data/` Parquet reads in `O(S)` via PyArrow row-group filters, and slices concatenated per-chunk MP4s cleanly using `from_timestamp` / `to_timestamp`.
   - **v2.1 + GR00T N1.7**: Reads `meta/episodes.jsonl` (`tasks[]`) and NVIDIA `meta/modality.json` (resolving semantic joint names like `single_arm[0..4]`, `gripper`).
6. **ACT / Mobile ALOHA & RoboMimic / MimicGen HDF5 (`Tier 0B`, optional `pip install "vlarux[hdf5]"`)** — `.hdf5`/`.h5` files or directories:
   - **ACT / Mobile ALOHA**: Reads `/action`, `/observations/qpos`, `/timestamps`, and extracts embedded uncompressed `(T, H, W, 3)` or compressed JPEG `/observations/images/<cam>` frames into cached short-GOP H.264 MP4s.
   - **RoboMimic / MimicGen**: Iterates `/data/demo_*` numerically, reads `actions`/`rewards`/`dones`, concatenates low-dim `obs/*` proprioception, and extracts `obs/*_image` camera streams.
7. **Generic Telemetry Tables (`Tier 0B`)** — `.parquet`, `.csv`, or `.jsonl` files (or directories containing them) + optional sibling `.mp4` videos. Numerically sorts `action_0..action_N` columns and preserves `NaN`/`Inf` floats for actuator-health auditing.
8. **Bare Video Files & Folders (`Tier 0A`)** — Single `.mp4`/`.mov`/`.mkv`/`.webm` file or recursive directory.
   - Auto-detects **OpenVLA** (`--episode=K--success=True.mp4` + `Episode K / Task: / Success:` `.txt` logs), **NVIDIA GR00T** (`<uuid>_s{0|1}*.mp4` with automatic warning about `steps_per_render=2`), **OpenPI** (`rollout_*.mp4`), and multi-camera suffixes (`_front`, `_wrist`, `_top`, `_left`, `_right`).

---

## Zero-Torch Checkpoint Contract Auditors (`--ckpt-a` / `--ckpt-b`)

`vlarux` inspects checkpoint directories without importing PyTorch (`safetensors` headers and tensors are parsed in pure Python + NumPy with a strict 64 MB stats file cap):

| Ecosystem | Files Read | Signals Checked |
| :--- | :--- | :--- |
| **LeRobot** (`ACT`, `Diffusion`, `SmolVLA`, `Pi0`, `VQ-BeT`) | `config.json`, `policy_preprocessor.json`, `policy_postprocessor.json`, `*.safetensors` | `chunk_size` / Diffusion `horizon`, configured `n_action_steps` and observed execution counts when available, `norm_mode` (`MEAN_STD` / `MIN_MAX`), per-DoF mean/std drift (suppressing HF bookkeeping keys like `task_index`) |
| **OpenPI** (`pi0`, `pi0-fast`, `pi0.5`) | `norm_stats.json`, `assets/*/norm_stats.json` | Bidirectional key aliasing (`actions` ↔ `action`, `state` ↔ `observation.state`), mean/std drift and normalization mode |
| **NVIDIA GR00T N1.7** | `processor_config.json`, `statistics.json`, `embodiment_id.json` | 4-level embodiment statistics (`embodiment -> modality -> joint_group -> stat`), `max_action_horizon`, `max_action_dim`/`max_state_dim`, and embodiment tag |

---

## Contributing a New Adapter

1. Add `src/vlarux/adapters/<ecosystem>.py` returning `tuple[RunRecord, TelemetryLoader]`.
2. Route every untrusted metadata path through `safe_resolve_under(root, rel_path)` and preserve non-finite action floats with `parse_telemetry_float()`.
3. Register detection in `src/vlarux/adapters/detect.py` and add a self-contained synthetic test in `tests/`.
4. Verify with `ruff check src tests`, `mypy src/vlarux`, `pytest -v`, and `vlarux validate <sample_dir>`.
