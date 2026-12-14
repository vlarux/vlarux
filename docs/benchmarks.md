# Local measurements

One run of `python scripts/benchmark_full_matrix.py` on Windows, Python 3.13, during the 0.2.0 review. Re-run on representative data and machines. These timings are observations from a development machine, with no service-level promise.

| Workload | Elapsed or proxy overhead |
| --- | --- |
| 50 × 100 steps per side, 7 channels | 0.281 s |
| 200 × 150, 14 channels | 0.893 s |
| 500 × 160, 14 channels | 2.471 s |
| 1,000 × 100, 32 channels | 3.425 s |
| OpenPI proxy, 200 sequential local calls | p50 0.087 ms, p95 0.210 ms, p99 0.259 ms |
| AllenAI proxy, 200 sequential local calls | p50 0.046 ms, p95 0.181 ms, p99 0.269 ms |
| Two synthetic checkpoint directories, 50 repetitions | 1.31 ms mean |

The scaling timer starts after synthetic episodes and telemetry are constructed in memory. It measures report construction without video. At the largest size each side has 100,000 rows. The proxy records its own overhead with a loopback mock upstream. This experiment did not measure network inference latency, concurrent cameras or dropped frames. The checkpoint fixture uses two small 14-dimensional statistic vectors per directory. It does not read full model weights.

To reproduce, install the project development dependencies with HDF5 support, install FFmpeg and run the script from the repository root. The output includes separate trace-writing and HDF5 fixture timings.
