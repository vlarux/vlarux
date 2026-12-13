# Architecture & Forensic Verification Contract

`vlarux` is built as a **zero-torch, zero-Node, pure-Python wheel** bundling a precompiled 60fps Vite + React + TypeScript oscilloscope SPA (available in both **Dark Instrument** and publication-ready **Paper Light** themes).

![vlarux Paper Light multi-task oscilloscope with Latency Waterfall](https://raw.githubusercontent.com/vlarux/vlarux/main/docs/assets/vlarux_hero_light.png)

```text
  Run A / Run B (MP4 | LeRobot | AllenAI | inspect-robots | HDF5 | .vlarux)
          │
          ▼
  ┌─────────────────────────┐     ┌──────────────────────────────┐
  │ Format Auto-Detector    │────▶│ Checkpoint Contract Auditor  │
  │ (8 Adapters, Zero-Torch)│     │ (Pure-Python .safetensors)   │
  └───────────┬─────────────┘     └──────────────┬───────────────┘
              │                                  │
              ▼                                  ▼
  ┌──────────────────────────────────────────────────────────────┐
  │ Forensic & Statistical Engine                                │
  │ • Exact Pairing + McNemar + Stratified Hypergeom / CMH + FDR │
  │ • Sakoe-Chiba DTW + Top-K Divergent DoFs + First Divergence  │
  │ • 7 Inline Root-Cause Detectors (Seam, Latency, RGB/BGR...)  │
  └───────────┬──────────────────────────────────┬───────────────┘
              │                                  │
              ▼                                  ▼
  ┌──────────────────────────┐       ┌───────────────────────────┐
  │ Media Proxy Pipeline     │       │ FastAPI Local Server  OR  │
  │ Short-GOP Baseline H.264 │──────▶│ Single-File HTML Exporter │
  │ (-g 10 -bf 0 faststart)  │       │ (file:// safe, redacted)  │
  └──────────────────────────┘       └────────────┬──────────────┘
                                                  │
                                                  ▼
                                     ┌───────────────────────────┐
                                     │ 60fps Browser Oscilloscope│
                                     │ Tier 1: WebCodecs+ISOBMFF │
                                     │ Tier 2: Blob + <video>    │
                                     │ Tier 3: PyAV WebP fallback│
                                     └───────────────────────────┘
```

---

## 1. Three-Tier Zero-Black-Frame Video Engine

Standard HTML5 `<video>` fails on frame-accurate backward scrubbing (keyframe stalls) and taints Canvas2D under `file://` URLs. `vlarux` guarantees frame-accurate playback across localhost, LAN HTTP, and offline `file://` HTML bundles:

1. **Short-GOP Proxy Normalization (`src/vlarux/media/proxy.py`)**:
   - Normalizes arbitrary codecs (`av1`, `mp4v`, `hevc`, long-GOP H.264, LeRobot v3.0 concatenated clips) into `-profile:v baseline -g 10 -bf 0 -movflags +faststart` MP4 proxies via `ffmpeg` (optional `--nvenc`) or bundled PyAV fallback.
2. **Tier 1 — WebCodecs + Zero-Dep ISOBMFF Parser (`web/src/video/isobmff.ts`, `VideoEngine.ts`)**:
   - Parses `moov/trak/mdia/minf/stbl` (`stsd/avcC`, `stsz`, `stts`, `stco`/`co64`, `stsc`, `stss`) in ~280 LOC (avoiding 2.4 MB `mp4box`).
   - Reuses a single `VideoDecoder` per source, enforces reference-counted `LeasedFrame` handles on a 32-frame `ImageBitmap` LRU cache, and cancels stale scrub requests via per-request `AbortSignal` (keeping `srcA === srcB` self-diffs and shared cameras race-free).
3. **Tier 2 — `Blob` URL + Attached Offscreen `<video>` + `rVFC`**:
   - Activates automatically on plain LAN HTTP (`isSecureContext === false`), B-frame/fragmented MP4s, or browsers without WebCodecs H.264. Using an in-memory `Blob` URL eliminates `file://` Canvas2D taint so `3-Diff` pixel heatmaps still work offline.
4. **Tier 3 — Server-Side PyAV WebP (`/api/videos/{id}/frame/{idx}.webp`)**:
   - Ultimate fallback when client-side H.264 decoding is completely unavailable.

---

## 2. Statistical Regression Contract (`src/vlarux/stats/regression.py`)

Small-sample robotics evaluations (typically `N = 10–50` per task) frequently mislead teams using naive unpaired percentage deltas. `vlarux` computes:

- **95% Wilson Score CI** for each run's overall success rate.
- **Exact Paired 2×2 Contingency Table** (`A✓B✓`, `A✓B✗` regressions, `A✗B✓` improvements, `A✗B✗`).
- **Two-Sided Exact McNemar `p`** computed in log-space via `math.lgamma` (overflow-safe for any `N`).
- **Exact Conditional Stratified Hypergeometric `p`** across multi-task strata via dynamic-programming PMF convolution (automatically switching to continuity-corrected Cochran-Mantel-Haenszel normal approximation when total DP span exceeds 2,000).
- **Benjamini-Hochberg FDR `q`** across per-task McNemar `p`-values to control false discovery on 10–50 task suites (e.g., LIBERO / RoboCasa).
- **Duplicate-Eval Fingerprinting**: Flags identical `(pair_key, outcome, num_steps)` sets across scored runs so accidental double-comparisons of the same checkpoint never slip into PR reports.

---

## 3. Inline Forensic Detectors (`src/vlarux/forensics/engine.py`)

| Detector | Signal Tier | Failure Mode Caught |
| :--- | :---: | :--- |
| **Checkpoint Contract & `norm_stats` Diff** | Any (`--ckpt-a`/`--ckpt-b` or `ckpt-diff`) | Open-loop `n_action_steps == chunk_size`, `norm_mode` mismatch, `>=0.35σ`/`>=0.75σ` (WARN/CRIT) mean drift, or `>=1.25×`/`>=1.5×` (WARN/CRIT) std scale drift |
| **Overlap-4 Replanning Chunk-Seam Snap** | Tier 1 | High discontinuity between abandoned chunk suffix and fresh chunk prefix (`p90` ratio, 0% false positive on intentional gripper flips) |
| **Latency Waterfall Deadline Misses** | Tier 1 | Inference RTT exceeding `--deadline-ms`, separated into `policy_infer_ms` vs `wire_overhead_ms` |
| **Actuator NaN / Inf & Bound Saturation** | Tier 0B / 1 | Non-finite policy outputs (`CRITICAL`) and sustained `±1.0` clipping |
| **RGB ↔ BGR Channel Swap Heuristic** | Tier 0A / 0B / 1 | First-10-frame L1 error drops >45% (`L1(A_rgb, B_bgr) < 0.55 * L1(A_rgb, B_rgb)`) with non-trivial R-B chroma; fires `CRITICAL` when normalized reduction `>=0.30` |
| **Frozen Camera / Frame Drop** | Tier 0A / 0B / 1 | Sustained near-zero inter-frame luminance delta while episode continues |
| **Live Server Pre-Flight Canaries (`vlarux probe`)** | Live WS | Blind vision bypass (`openvla#346`), RGB↔BGR / 180° flip insensitivity, NaN outputs, 2-chunk discontinuity, p95/p99 latency violations |
