# Changelog

All notable changes to `vlarux` are documented in this file.

## Unreleased

- Resume at the first pending run. Protect edits made while a review file loads. Keep unreviewed runs read-only for the lead so an accidental edit cannot block the entire decision. Both sample downloads retain their original evidence and review hashes.
- Retain the longest-first queue while testing tracking with `screen --profile … --keep-duration`. Read the retest summary in English or Chinese with `decide --lang en` or `--lang zh`.
- Compare equal counts after excluding mandatory reviews. Report overlapping clips, unseen or uncertain cases and footage lengths. Count retries and transport issues separately. Fit and test new ranking policies on eligible successes only. Require any lead to survive ties at the cutoff and check each condition for regressions.

- Review batches offline with independent judgments, a lead decision and a follow-up check against new recordings. Compare rankings under the same review budget.
- Calibrate from separate reference runs. Mark the object and a finger in a fixed view, inspect visible motion and review potential slips. Enable a learned ranking only after a separate comparison and owner approval.
- Check a camera with `vlarux check-view` before a batch. With `screen --tracker`, opt into `--timing-frames N` to see which cues depend on the alignment of the video and aperture signal. This adds observations/3 and preserves the original queue. Existing evidence and ballot hashes remain valid for their original reports.

## [0.2.0] - 2026-12-14

- **Breaking report change** to `vlarux.comparison.v2`. Read `comparison_basis`, `evidence_gaps`, nullable paired effects, intervals and exact p-values. The full-run effect is now `overall_delta_pp`. The old stratified p-value is no longer reported.
- CI returns 3 for incomplete evidence. Equality at the configured regression tolerance is handled consistently. Rebuild old HTML reports to use these checks.
- Separate observed commands from predictions. Unknown execution counts are null. A full prediction horizon alone no longer triggers a projected performance penalty.
- Check signal clocks and channel order, require sustained changes, and compare image probes against repeated identical inputs.
- Reject unknown local viewer routes. Include the tested viewer and use the CI-built distributions for publishing.

## [0.1.0] - 2026-12-10

### Added
- **Zero-instrumentation paired regression diff (`vlarux diff`)**:
  - Auto-detects Tier-1 `.vlarux` tap traces, `robocurve/inspect-robots` EvalLogs (v1/v2/v3 + `chunks.jsonl`), Tier-0B `allenai/vla-evaluation-harness` SQLite (transactional WAL backup + `MAX(rowid)` retry dedup + `N+1` frame offset), Hugging Face `lerobot-eval` (`eval_info.json` bare-`NaN` tolerant) & LeRobot v3.0/v2.1 datasets (including GR00T N1.7 `modality.json`), generic Parquet/CSV/JSONL folders, and Tier-0A bare MP4/MOV/MKV/WEBM folders (OpenVLA, OpenPI, GR00T).
  - Exact paired small-sample statistics: 95% Wilson CIs, log-space exact two-sided McNemar test, exact stratified conditional hypergeometric test, Benjamini-Hochberg per-task FDR `q`-values, duplicate-run outcome fingerprinting, `--ci-gate` exit-code gating, and `--md-out` GitHub PR Markdown export.
  - Inline runtime forensics: Sakoe-Chiba DTW, Kinematic & Visual (`1-SSIM` + L1) First Divergence Frame (`D`), auto-ranked Top-K DoF channels, overlap-horizon Action Chunk Seam detector, inference deadline miss alerts, actuator NaN/frozen/saturation checks, RGB↔BGR inversion detector, zero-torch `.safetensors` / `norm_stats.json` / GR00T `statistics.json` checkpoint contract diffing, plus the `vlarux.media.xpl_rgb1.has_xpl_rgb1_marker` JPEG COM marker utility.
- **60fps browser precision oscilloscope**:
  - 3-tier zero-black-frame, zero-taint video engine: WebCodecs `VideoDecoder` + zero-dep ISOBMFF parser + reference-counted `ImageBitmap` LRU cache -> `Blob` URL `<video>` + `rVFC` -> PyAV WebP fallback.
  - Synchronized Side-by-Side (`1`), Wipe (`2`), and Pixel-Diff Heatmap (`3`) comparator, multi-camera grid, manual Run B frame-offset nudge (`Shift+[/]`), Action Chunk Prediction Whiskers (`W`), Latency Waterfall, zero-re-render Canvas2D hover crosshair, A-B failure-window loop (`R`), shareable URL hash deep-linking (`L`), DAgger failure-slice marking (`[`/`]`) & JSONL export, Human Audit toggles, and Dark Instrument / Paper Light themes.
- **Zero-install single-file HTML bundle (`vlarux bundle`)**:
  - Self-contained, `file://`-safe HTML reports with embedded short-GOP Baseline H.264 proxy MP4s and automatic local path redaction.
- **Zero-code live wire tap (`vlarux tap`)**:
  - Raw-byte-first async WebSocket proxy (`openpi_ws` and `allenai_ws`) with `<0.5 ms` median overhead, concurrent multi-session isolation, and streaming H.264 MP4 recording.
- **5-second live policy server canary (`vlarux probe`)**:
  - Zero-torch pre-flight health check detecting silent vision-tower bypass (`openvla#346`), RGB↔BGR / 180° orientation sensitivity, NaN/saturation, 2-chunk continuity, and p50/p95/p99 latency budgets with optional 2×2 contact-sheet PNG output.
- **Open `.vlarux` v1 trace validation & JSON Schema export (`vlarux validate`, `vlarux schema`)**:
  - Auto-detects and validates any supported evaluation format or `.vlarux` v1 trace bundle (`--strict`, `--json`) and exports machine-readable JSON Schemas for `vlarux_manifest.json`, `chunks.jsonl`, and `ComparisonReport`.
- **Instant built-in demo (`vlarux demo`) & standalone pre-rollout checkpoint diff (`vlarux ckpt-diff`)**:
  - Zero-download 6-episode dual-camera Tier-1 demo generator (`~1s` cold start) and 50ms zero-torch checkpoint contract comparator (`--ci-gate`, `--json`).
- **Official zero-torch producer SDK (`vlarux.TraceRecorder`) & examples**:
  - Streaming `.vlarux` v1 trace writer (`TraceRecorder` / `EpisodeRecorder`) emitting odd-dimension-safe short-GOP Baseline H.264 MP4s, NaN-preserving `steps.parquet`, strict RFC 8259 `chunks.jsonl`, and atomic `vlarux_manifest.json`, plus runnable scripts in `examples/`.
- **Optional ACT / Mobile ALOHA & RoboMimic HDF5 adapter (`vlarux[hdf5]`)**:
  - Lazy-imports `h5py` to ingest uncompressed RGB or ALOHA compressed-JPEG HDF5 rollouts and RoboMimic `/data/demo_*` containers with cached short-GOP H.264 extraction.
