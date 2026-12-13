# CI & Nightly Evaluation Regression Gating

`vlarux` is designed to drop cleanly into GitHub Actions, GitLab CI, or Buildkite pipelines with **zero PyTorch** and **zero Node.js** on the CI runner.

---

## 1. Pre-Rollout Checkpoint Gate (~1 ms, CPU-Only)

Run `vlarux ckpt-diff --ci-gate` immediately after training finishes — before allocating GPU eval workers — to catch `n_action_steps == chunk_size` warnings and `norm_stats` mean/scale drift:

```yaml
- name: Gate checkpoint contract before rollout
  run: |
    pip install vlarux
    vlarux ckpt-diff ./checkpoints/baseline ./checkpoints/candidate --ci-gate
```

Exits `0` if clean, `2` if any `CRITICAL` contract drift fires (`norm_mode` mismatch, zero-variance `norm_stats`, `>=0.75σ` mean drift, or `>=1.5×` std scale drift; `>=0.35σ` mean drift, `>=1.25×` scale drift, and `n_action_steps == chunk_size` emit `WARNING`).

---

## 2. Nightly / PR Closed-Loop Regression Gate + HTML Artifact

Drop this job into `.github/workflows/policy-eval-gate.yml` after your simulator or robot evaluation uploads `baseline_eval/` and `candidate_eval/`:

```yaml
name: Policy Regression Gate

on:
  workflow_dispatch:
  pull_request:

jobs:
  vlarux-gate:
    runs-on: ubuntu-latest
    permissions:
      pull-requests: write
    steps:
      - name: Install vlarux (zero-torch, zero-Node wheel)
        run: pip install vlarux

      # Replace with your artifact download / S3 / HF Hub fetch
      - name: Download baseline & candidate eval runs
        run: |
          echo "Fetch ./baseline_eval and ./candidate_eval here"

      - name: Run statistical regression gate & PR summary
        id: gate
        continue-on-error: true
        run: |
          vlarux diff ./baseline_eval ./candidate_eval \
            --ckpt-a ./ckpt_baseline \
            --ckpt-b ./ckpt_candidate \
            --deadline-ms 100 \
            --ci-gate \
            --max-regression-pp 5.0 \
            --md-out vlarux_pr_summary.md \
            --json-out vlarux_report.json

      - name: Build zero-install offline HTML debug bundle
        if: always()
        run: |
          vlarux bundle ./baseline_eval ./candidate_eval \
            --ckpt-a ./ckpt_baseline \
            --ckpt-b ./ckpt_candidate \
            --max-episodes 8 \
            --max-mb 25 \
            -o vlarux_regression_bundle.html

      - name: Upload offline oscilloscope HTML bundle
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: vlarux-regression-bundle
          path: |
            vlarux_regression_bundle.html
            vlarux_pr_summary.md
            vlarux_report.json

      - name: Post Markdown summary to PR
        if: github.event_name == 'pull_request' && always()
        uses: marocchino/sticky-pull-request-comment@v2
        with:
          header: vlarux-regression
          path: vlarux_pr_summary.md

      - name: Enforce regression gate exit code
        if: steps.gate.outcome == 'failure'
        run: exit 1
```

---

## 3. Live Policy Server Pre-Flight Canary (`vlarux probe`)

Before launching a 500-episode LIBERO or real-robot evaluation against an OpenPI or AllenAI WebSocket server, gate server health in 5 seconds:

```bash
vlarux probe \
  --target ws://127.0.0.1:8000 \
  --codec openpi_ws \
  --state-dim 7 \
  --deadline-ms 100 \
  --save-preview models_eye_view.png
```

Exits `0` if no canary reports `FAIL` (`WARN` is non-blocking; latency fails when `p95 > 1.5× --deadline-ms` and warns when `p95 > --deadline-ms`), or `2` on any `FAIL`.

---

## 4. Validate Custom `.vlarux` v1 Trace Producers in CI

```bash
vlarux validate ./emitted_trace.vlarux --strict --json
```
