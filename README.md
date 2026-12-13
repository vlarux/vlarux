# VLARUX (`vlarux`)

[![CI](https://github.com/vlarux/vlarux/actions/workflows/ci.yml/badge.svg)](https://github.com/vlarux/vlarux/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/license-Apache--2.0-green.svg)](https://github.com/vlarux/vlarux/blob/main/LICENSE)

**Paired regression diff and 60fps browser oscilloscope for closed-loop robot policy evaluations.** — [vlarux.com](https://vlarux.com)

Point `vlarux diff` at two evaluation runs (bare MP4s, LeRobot eval/v3.0/v2.1 including embedded Parquet image columns, NVIDIA GR00T, Unitree G1, Mobile ALOHA, AgiBot World, AllenAI SQLite, `inspect-robots` EvalLogs, ACT/ALOHA/RoboMimic HDF5, or `.vlarux` traces). It pairs matched episodes, ranks `PASS→FAIL` regressions first with exact small-sample statistics, pins the first divergence frame, flags runtime root causes, and opens a local 60fps frame-accurate comparator in your browser. Zero PyTorch, zero Node.js, zero changes to your policy code.

![VLARUX SO-ARM100 paired regression oscilloscope](https://raw.githubusercontent.com/vlarux/vlarux/main/docs/assets/vlarux_hero_dark.png)

**Try the zero-install interactive demo:** download and double-click [`demo/vlarux_so100_demo.html`](https://github.com/vlarux/vlarux/blob/main/demo/vlarux_so100_demo.html) ([raw download](https://raw.githubusercontent.com/vlarux/vlarux/main/demo/vlarux_so100_demo.html)) — a real 6-episode dual-camera MuJoCo SO-ARM100 regression report running 100% offline from `file://`.

---

## Install

Requires Python 3.11+ on Linux, macOS, or Windows. Installs as a pure-Python wheel with the Vite SPA prebuilt inside.

```bash
# Try the built-in 6-episode dual-cam oscilloscope demo in 3 seconds (zero downloads)
uvx vlarux demo

# Or install via pip (add [hdf5] for ACT / ALOHA / RoboMimic .hdf5 rollouts)
pip install vlarux
pip install "vlarux[hdf5]"
```

Installing from source:

```bash
git clone https://github.com/vlarux/vlarux.git
cd vlarux
pip install -e ".[dev]"
```

Optional: having `ffmpeg` on `PATH` speeds up short-GOP H.264 proxy transcoding (and enables `--nvenc` on NVIDIA GPUs). When `ffmpeg` is absent, `vlarux` falls back automatically to bundled PyAV (`av`).

---

## 60-Second Quickstart

### 1. Diff two evaluation runs (interactive 60fps UI + terminal report)

```bash
# Works on bare MP4 folders, LeRobot eval/v3/v2.1, AllenAI SQLite, inspect-robots JSON, ACT/ALOHA HDF5, or .vlarux traces
vlarux diff ./eval_ckpt_a ./eval_ckpt_b

# Optional: attach checkpoint directories for zero-torch .safetensors / norm_stats contract diffing
vlarux diff ./run_a.vlarux ./run_b.vlarux \
  --ckpt-a ./ckpt_a \
  --ckpt-b ./ckpt_b \
  --deadline-ms 100
```

### 2. Gate PRs and nightly evals in CI

```bash
vlarux diff ./baseline_eval ./candidate_eval \
  --ci-gate \
  --max-regression-pp 5.0 \
  --md-out pr_regression_summary.md
```

Exits with code `2` when success rate drops past `--max-regression-pp`, when exact paired McNemar `p < 0.05` shows a significant regression, or when a `CRITICAL` forensic alert fires (disable with `--no-fail-on-critical`).

### 3. Share a single-file offline HTML report (`file://` safe)

```bash
vlarux bundle ./eval_ckpt_a ./eval_ckpt_b -o regression_report.html
```

Embeds compact short-GOP Baseline H.264 proxy clips and full telemetry into one portable HTML file (`<25 MB` guardrail). Opens directly from `file://`, GitHub Pages, or Slack attachments with zero CORS errors, zero Canvas2D taint, and local workspace paths redacted to basenames by default.

### 4. Record full `[H, A]` Action Chunk Whiskers with zero code edits (`vlarux tap`)

```bash
# Sit transparently between your eval client and an OpenPI or AllenAI WebSocket policy server
vlarux tap \
  --target ws://127.0.0.1:8000 \
  --listen 127.0.0.1:8001 \
  --codec openpi_ws \
  -o candidate.vlarux
```

Raw-byte-first async forwarding proxies incoming frames immediately before background decoding, adding `<0.1 ms` median (`<0.25 ms` p99) overhead on localhost.

### 5. Pre-flight canary a live policy server in 5 seconds (`vlarux probe`)

```bash
vlarux probe \
  --target ws://127.0.0.1:8000 \
  --codec openpi_ws \
  --state-dim 6 \
  --save-preview models_eye_view.png
```

Catches silent vision-tower bypass (`openvla#346`), RGB↔BGR / 180° orientation insensitivity, NaN/saturation outputs, 2-chunk seam discontinuities, and p50/p95/p99 latency deadline misses before spending GPU hours on full rollouts.

### 6. Audit checkpoint contracts in ~1ms before running rollouts (`vlarux ckpt-diff`)

```bash
vlarux ckpt-diff ./ckpt_baseline ./ckpt_candidate --ci-gate
```

Detects open-loop `n_action_steps == chunk_size` cliffs (`lerobot#4614`), `norm_mode` mismatches, and `norm_stats` mean (`>=0.35σ` warn / `>=0.75σ` critical) and std scale (`>=1.25×` warn / `>=1.5×` critical) drift across LeRobot, OpenPI, and GR00T checkpoints with zero PyTorch.

### 7. Emit native `.vlarux` traces from custom eval loops (`TraceRecorder`)

```python
from vlarux import TraceRecorder

with TraceRecorder("run_a.vlarux", fps=20.0, action_names=["j0", "j1", "gripper"]) as rec:
    with rec.episode(task_name="pick_cube", seed=0) as ep:
        ep.log_step(action=act, state=obs_state, images={"front": rgb}, chunk=chunk_hxA, total_rtt_ms=18.2)
        ep.set_outcome(success=True)
```

See runnable scripts in [`examples/emit_vlarux_trace.py`](https://github.com/vlarux/vlarux/blob/main/examples/emit_vlarux_trace.py) and [`examples/lerobot_eval_hook.py`](https://github.com/vlarux/vlarux/blob/main/examples/lerobot_eval_hook.py).

---

## Supported Formats and Signal Tiers

`vlarux` auto-detects the highest available signal tier for each run:

| Tier | Format | Signals Unlocked |
| :--- | :--- | :--- |
| **Tier 1** | `.vlarux` (`vlarux tap` or `TraceRecorder` SDK), `robocurve/inspect-robots` EvalLog (`v1`/`v2`/`v3` + `chunks.jsonl`) | Multi-cam 60fps video, executed actions/states, full `[H, A]` Action Chunk Prediction Whiskers, per-step RTT + inference Latency Waterfall |
| **Tier 0B** | Hugging Face LeRobot `v3.0` (`meta/info.json` + concat MP4 `from_timestamp` + sharded Parquet), LeRobot `v2.1` + NVIDIA GR00T N1.7 (`modality.json`), `allenai/vla-evaluation-harness` (`recording-*.sqlite` WAL-safe snapshot + `N+1` frame offset), ACT / Mobile ALOHA & RoboMimic HDF5 (`vlarux[hdf5]`), generic `.parquet`/`.csv`/`.jsonl` + sibling `.mp4` | Multi-cam 60fps video, exact paired McNemar & stratified hypergeometric tests, Benjamini-Hochberg per-task FDR `q`, Sakoe-Chiba DTW, auto-ranked Top-K DoF waveforms, executed jerk & actuator health |
| **Tier 0A** | Bare `.mp4`/`.mov`/`.mkv`/`.webm` files or folders, OpenVLA MP4 + `.txt` logs, OpenPI rollout MP4s, GR00T rollout MP4s, `lerobot-eval` (`recording=False`) | Synchronized Side-by-Side / Wipe / Pixel-Diff Heatmap, Visual Divergence (`1-SSIM` + L1), Motion Energy, frozen-camera detection, RGB↔BGR channel swap detection |

Checkpoint contract auditing (`--ckpt-a` / `--ckpt-b`) reads LeRobot `config.json` (`chunk_size` / Diffusion `horizon`) + `.safetensors` normalizer stats (pure-Python reader, zero `torch`), OpenPI `norm_stats.json`, and GR00T N1.7 `processor_config.json` + 4-level `statistics.json`.

---

## Keyboard Shortcuts

| Key | Action |
| :--- | :--- |
| `Space` / `Shift+Space` | Play / Pause (`1×` or `0.25×` slow-motion) |
| `←` / `→` (`Shift` for `±10`) | Frame-accurate backward / forward step |
| `J` / `K` | Next / Previous episode in filtered Triage Queue |
| `D` | Snap directly to First Divergence Frame |
| `A` | Jump to next Forensic Alert pin |
| `1` / `2` / `3` | Side-by-Side / Wipe Slider / Pixel-Diff Heatmap |
| `W` | Cycle Action Chunk Prediction Whiskers (`playhead` / `trail` / `off`) |
| `[` / `]` | Mark DAgger failure-slice start & end (export JSONL manifest) |
| `Shift+[` / `Shift+]` | Nudge Run B frame offset `±1f` for unaligned real-robot trials |
| `R` / `L` | Toggle A-B Loop (`±20f` or active slice) / Copy shareable deep-link (`#pair=...&f=...`) |
| `S` / `T` / `?` | Open Stats & Contract Modal / Toggle Triage Rail / Shortcuts Help |

---

## Measured Benchmarks

Measured on native Windows 11 (Intel i7-13700KF, Python 3.13.12, CPU-only; reproducible via `python scripts/benchmark_full_matrix.py` — see [full benchmark matrix](https://github.com/vlarux/vlarux/blob/main/docs/benchmarks.md)):

- **Paired ingest + DTW + exact McNemar/CMH + BH-FDR scaling**: **0.116 s** (50 eps / 5k rows) · **2.393 s** (500 eps / 80k rows, 14-DoF) · **3.280 s** (1,000 eps / 100k rows, 32-DoF)
- **WebSocket `vlarux tap` forwarding overhead** (200 live calls with 224×224 textured frames + H.264 recording): **0.081 ms** p50 / **0.222 ms** p99 (`openpi_ws`), **0.035 ms** p50 / **0.199 ms** p99 (`allenai_ws`)
- **Zero-torch `ckpt-diff`**: **1.05 ms** avg · **`TraceRecorder` SDK** (dual-cam 320×240 textured H.264): **2,664 frames/sec**
- **Offline single-file HTML bundle** (6 matched dual-camera SO-ARM100 episodes): **3.30 MB**, 10/10 unique backward WebCodecs frames on `file://` across Chrome and Edge

---

## Documentation & Open Trace Standard

- [`.vlarux` v1 Open Closed-Loop Trace Specification](https://github.com/vlarux/vlarux/blob/main/docs/trace-format-v1.md) (plus `vlarux schema --target trace` and `vlarux validate <run>`)
- [Ecosystem Adapters & Checkpoint Contract Matrix](https://github.com/vlarux/vlarux/blob/main/docs/adapters.md)
- [Architecture, Video Engine & Forensic Verification Contract](https://github.com/vlarux/vlarux/blob/main/docs/architecture.md)
- [CI & Nightly Evaluation Regression Gating](https://github.com/vlarux/vlarux/blob/main/docs/ci-integration.md)
- [Reproducible CPU & Wire-Tap Benchmarks](https://github.com/vlarux/vlarux/blob/main/docs/benchmarks.md)

## Building the Frontend Locally

End users never need Node.js. If you modify `web/`:

```bash
cd web
npm ci
npm test        # runs ISOBMFF parser unit tests via Node built-in test runner
npm run build   # runs `tsc --noEmit && vite build` -> src/vlarux/static/
```

See [CONTRIBUTING.md](https://github.com/vlarux/vlarux/blob/main/CONTRIBUTING.md) for development checks and adapter guidelines.

## License

[Apache-2.0](https://github.com/vlarux/vlarux/blob/main/LICENSE)
