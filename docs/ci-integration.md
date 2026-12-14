# CI review of paired robot evaluations

Use fixed task lists, seeds, environment versions, initial states and success predicates. Save the planned trial list outside both evaluations. Check it independently. If both runs omit the same planned episode, comparing their folders cannot discover it.

```bash
vlarux diff baseline candidate --ci-gate --max-regression-pp 5 --json-out review.json --md-out review.md
vlarux ckpt-diff checkpoint_a checkpoint_b --ci-gate
```

| Exit | Interpretation | Action |
| --- | --- | --- |
| 0 | No configured threshold was crossed on eligible evidence | Review uncertainty and remaining risks |
| 2 | Regression rule or critical alert triggered | Investigate the failed checks |
| 3 | Incomplete evidence | Inspect exclusions, correct records or rerun |
| Other nonzero | Invalid input, CLI usage or analysis failure | Correct the invocation or input |

Treat all nonzero statuses as blocking. Invalid CLI syntax can also return 2. Review the message. Without `--ci-gate`, successful report generation says nothing about release quality.

The default outcome check blocks a net paired decline **strictly greater** than 5 percentage points, or an excess of losses with two-sided exact McNemar p < 0.05. A drop of exactly five points is within the effect threshold. The significance and critical alert rules still apply. The option `--no-fail-on-critical` disables only the critical alert rule in `diff`.

Outcome checks require scored, unique task/seed pairs throughout both inputs and distinct source paths. An index-only match is for replay. Conflicting recorded protocol, control rate, frame rate or initial state also disqualifies a pair. Missing metadata on both sides cannot be checked. Verify it independently. Outcome checks return 3 for coverage gaps before evaluating alert thresholds. See the report for remaining alerts.

Checkpoint checks inspect the supplied configuration and normalizer metadata. Empty or unmatched statistics, missing action statistics, incompatible mean/std lengths and incomplete parsing cannot pass. Critical checkpoint alerts return 2 even if other fields are incomplete. Non-finite data can fail parsing outright.

The paired interval assumes independent, identically distributed trial pairs. Repeated environments and correlated task families require a separate analysis. Define sufficient sample size and acceptable uncertainty before a release. Exit 0 cannot establish non-inferiority or safety.
