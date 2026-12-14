# Local review data flow

An adapter reads run metadata and exposes a telemetry loader. The comparison engine registers available media, pairs episodes, computes diagnostics and returns a `vlarux.comparison.v2` report. The CLI, local FastAPI viewer and exported HTML use the same result.

## Matching and coverage

A unique task/seed match with compatible identifiers and observed boolean outcomes on both sides can contribute to inference. Duplicate keys are left separate. Unseeded records with matching indices may appear side by side for playback. The `comparison_basis` field distinguishes task/seed matches, index-only views, conflicts and unmatched records. A matched key may still lack a score.

- `n_paired` counts eligible scored pairs. `n_unpaired_a` and `n_unpaired_b` count all remaining episodes.
- `delta_pp` is 100 × (gains − losses) / paired count. `overall_delta_pp` describes B minus A over all scored episodes on each side.
- The two-sided exact McNemar test conditions on discordant outcomes. The conservative paired 95% interval subtracts simultaneous 97.5% Clopper–Pearson bounds for gains and losses using Bonferroni. The model assumes independent identically distributed pairs. Per-task p-values include Benjamini–Hochberg adjusted q-values.
- Unavailable paired effects, intervals and p-values are null. Read `evidence_gaps` before using the result. See [CI behavior](ci-integration.md).

## Signals and replay

Trajectory subtraction compares shared samples in recorded order with compatible clocks, dimensions and channel labels. No resampling or unit conversion is performed. The DTW distance is a separate summary. Sustained changes and visual differences suggest frames to inspect. Neither proves the cause of a failed trial. Review camera alignment, time origin, action semantics and units manually.

A tap can record a prediction and timing. Client execution needs independent evidence. Unobserved execution counts remain null. A client log that disagrees with configured step counts warrants investigation. Matching the full prediction horizon by itself is not a defect.

Exported HTML embeds the viewer, selected telemetry and media. Scored counts cover the entire input. The default export selects up to six pairs within its size budget. The service binds to loopback by default. Keep it local and review the contents of every exported file.
