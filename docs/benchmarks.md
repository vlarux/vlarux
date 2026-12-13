# Reproducible Benchmarks (`vlarux` v0.1.0)

All measurements below are reproducible on CPU with zero PyTorch and zero GPU (install optional `vlarux[hdf5]` to include the ACT/ALOHA HDF5 benchmark row):

```bash
python scripts/benchmark_full_matrix.py
```

## Test Environment

- **OS:** Windows 11 (native, no WSL)
- **CPU:** 13th Gen Intel Core i7-13700KF
- **RAM:** 63.8 GB
- **Python:** 3.13.12 (`.venv`, pure-Python wheel + `pyarrow`, `numpy`, `av`, `h5py` optional extra)

---

## 1. Paired Ingest + Forensics + Exact Statistics Scaling

Full `build_comparison_report()` end-to-end wall-clock latency (episode pairing, Sakoe-Chiba DTW, first kinematic divergence pinning, actuator NaN/saturation/jerk forensics, Wilson CIs, exact two-sided McNemar, stratified conditional hypergeometric / CMH tests, and Benjamini-Hochberg per-task FDR `q`):

| Episodes (paired) | Steps / Episode | Total Step Rows | Action DoF | Tasks | Wall-Clock Time | Verdict |
| ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| 50 | 100 | 5,000 | 7 | 5 | **0.116 s** | `SIGNIFICANT REGRESSION` |
| 200 | 150 | 30,000 | 14 | 10 | **0.871 s** | `SIGNIFICANT REGRESSION` |
| 500 | 160 | 80,000 | 14 | 10 | **2.393 s** | `SIGNIFICANT REGRESSION` |
| 1,000 | 100 | 100,000 | 32 | 20 | **3.280 s** | `SIGNIFICANT REGRESSION` |

Scaling is roughly linear in `(episodes × steps × DoF)`: 1,000 paired 32-DoF episodes (100,000 step rows across 20 tasks) complete in **3.28 s** on a single desktop CPU without PyTorch.

---

## 2. Live WebSocket `vlarux tap` Forwarding Overhead

Measured over **200 sequential closed-loop policy calls** per codec on localhost (`127.0.0.1`), carrying textured 224×224 RGB/JPEG frames + 7-DoF state + 16×7 float32 action chunks with `save_videos=True` (streaming short-GOP H.264 recording active in the background):

| Wire Codec | Calls | p50 Overhead | p95 Overhead | p99 Overhead |
| :--- | ---: | ---: | ---: | ---: |
| `openpi_ws` | 200 | **0.081 ms** | **0.163 ms** | **0.222 ms** |
| `allenai_ws` | 200 | **0.035 ms** | **0.151 ms** | **0.199 ms** |

Because `vlarux tap` forwards raw wire bytes immediately on the asyncio loop before scheduling msgpack decoding and PyAV H.264 encoding off the hot path, added control-loop latency stays sub-millisecond even at p99 (`< 0.25 ms`).

---

## 3. Producer SDK, Optional HDF5 Ingestion & Zero-Torch Contracts

Measured with realistic moving textured camera frames + sensor noise (not solid-color synthetic frames):

| Workload | Details | Measured Result |
| :--- | :--- | :--- |
| **`TraceRecorder` SDK** | 10 episodes × 60 steps × 2 cams (`320×240` textured moving frames) -> short-GOP Baseline H.264 MP4 + `steps.parquet` + `chunks.jsonl` + atomic `vlarux_manifest.json` | **0.450 s** total (**2,664.4 frames/sec**, **273.5 KB/episode**) |
| **ACT / ALOHA HDF5 (`vlarux[hdf5]`)** | 5 episodes × 60 textured JPEG-compressed frames × 2 cams + 14-DoF `qpos`/`action` -> cached short-GOP H.264 MP4 extraction | **0.451 s** total (**90 ms/episode**) |
| **Zero-torch `ckpt-diff`** | 50-run average of `inspect_checkpoint` (`.safetensors` header-only byte-range parse) + `_audit_checkpoint_contracts` | **1.05 ms** average |
| **Single-file offline HTML bundle** | 6 matched dual-camera MuJoCo SO-ARM100 episodes (`demo/vlarux_so100_demo.html`) | **3.30 MB**, 10/10 unique backward WebCodecs frames on `file://` |

---

## Notes on Reproducibility

- Hardware video transcoding (`--nvenc`) is disabled in these CPU-only measurements; enabling `--nvenc` accelerates high-resolution multi-camera Tier-0A/0B proxy transcoding further on NVIDIA GPUs.
- `vlarux tap` numbers measure proxy forwarding delta (`t_forwarded - t_received`) isolating proxy overhead from policy inference latency.
