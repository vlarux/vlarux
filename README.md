# VLARUX

Review robot pick-and-place tests locally. VLARUX lines up gripper readings and video, flags possible missed picks, retries or drops, and lets two reviewers inspect the same moment. A lead resolves disagreements and checks which issues return on the next run.

[Watch a real block drop at 4.40 s](https://vlarux.com/en#recordings) · [Download 74 runs and an offline review desk](site/public/examples/cube-74.zip) · [中文指南](docs/tracking.zh.md)

Open the extracted `review.html` in a browser. Six clips are embedded. To inspect the rest, select their local MP4 files. To reproduce the results with Python 3.11–3.13, run `python -m pip install ".[tracking]"` from the checkout, then run this in the extracted sample directory.

```sh
vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json -o rerun
```

To check whether the view is usable, inspect six reference recordings first. The second command tests sensitivity to camera and gripper timing on the other 74 runs. It preserves every score and rank.

```sh
vlarux check-view reference.json profile.json tracker.json --video-root . --jitter-px 2 -o view.html
vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json --timing-frames 3 -o sync
```

[View the reference frames](https://vlarux.com/examples/cube-view-en.html) · [Watch run 49 at 5.93 s](https://vlarux.com/examples/cube-timing.html?lang=en&event=timing#49) · [Sensitivity study](docs/screening-study/station.zh.md)

In `sync/review.html`, choose **Check timing**. Five cues change when we shift the aperture readings by up to three frames in either direction. The check cannot tell you which clock is correct. Use the original timestamps to investigate. A new evidence hash keeps these reviews separate from the original batch.

For a new fixed camera, mark the object and one finger in a reference frame with the offline mouse or touch picker. Keep the longest-first queue until a fresh comparison shows a benefit. On 42 successful runs from another setup, the combined ranking surfaced 3 of 5 known retries in ten slots. Duration found 4. [Study and per-run results](docs/screening-study/transfer-results.zh.md)

Try tracking while keeping the longest runs first. In the extracted sample directory, run the following commands. Reviewers also check any other runs picked by signals, so the full review can be larger than either list.

```sh
vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json --keep-duration -o compare
# Review compare/review.html independently. The lead saves panel.json in compare/.
vlarux decide compare/report.json compare/panel.json -o compared
```

Read `compared/summary.txt` for the retest count, overlapping selections, confirmed misses and unresolved cases. Add `--lang zh` to `decide` for Chinese. Logged retries and other mandatory checks are excluded from the ranking comparison. The tables separate retries from missed pickups or drops. Footage length cannot tell you how much time reviewers saved. Keep the same queue option for a retest.

## Batch acceptance in the development build

Use Python 3.11–3.13 and install this checkout with `python -m pip install .`. The commands below require the development build. Download the [100-run example](site/public/examples/basket-100.zip) and extract it into its own folder. From that folder run

```sh
vlarux screen batch.json -o first
# Open first/review.html. Two reviewers export their judgments independently.
# A lead imports both, rules on conflicts and downloads panel.json.
vlarux decide first/report.json panel.json -o before
# Collect new runs for the setups in before/retest.csv under the same protocol.
vlarux screen batch-next.json --review-all -o second
# Repeat independent review and save the new lead decision as second/panel.json.
vlarux decide second/report.json second/panel.json -o after
vlarux retest before/decision.json after/decision.json -o followup --check
```

`--review-all` queues every run for both reviewers without changing the sampling budget or ranking. Check `followup/followup.csv` for missing setups, insufficient runs and repeated issues. `followup/pending.csv` identifies individual runs still open or excluded from the retest. A missing setup may have no run IDs at all.

The example uses gripper motion calibrated for that task. For new stations the default is longest first. Compare equal review budgets before switching. A flag is a cue to inspect evidence. Unreviewed records remain unreviewed. Use `vlarux lineage` on combined recordings to detect exact copies and subclips before splitting training and evaluation data.

Use `vlarux calibrate` with a separate reference batch. Passing `--profile` to `screen` selects calibrated ranking unless you add `--keep-duration`. Add `--video-root` to inspect time-aligned camera evidence. With complete team decisions, `learn` fits a local candidate, `challenge` measures it on a separate batch, and `approve` lets the decision owner save a versioned policy. Only an explicit `--policy` applies that policy. Keep the old file to roll back.

[中文接入与验收指南](docs/acceptance.zh.md) · [标定、影像与反馈](docs/adaptive.zh.md) · [Evidence and limits](docs/screening-study/adaptive-results.zh.md)

The 0.3.0.dev2 development build adds opt-in fixed-camera tracking. Install the `tracking` extra, mark the target and jaw on one reference frame with `vlarux target`, then pass `--tracker` and `--video-root` to `screen`. A side view can flag a rapid descent after lifting. The cue cannot establish grip force or the cause of a release. [Setup and replay](docs/tracking.zh.md) · [Real recordings, comparisons and negative results](docs/screening-study/tracking-results.zh.md)

## Compare two policy evaluations

Start with two LeRobot evaluation directories and find the episodes that went from success to failure. Check which trials are comparable before drawing conclusions.

[Sample report](https://vlarux.com/en/demo) · [中文样例](https://vlarux.com/zh/demo) · [Input formats](https://github.com/vlarux/vlarux/blob/main/docs/adapters.md) · [CI rules](https://github.com/vlarux/vlarux/blob/main/docs/ci-integration.md)

## Run a review

Use Python 3.11–3.13. The package includes the local viewer. FFmpeg is recommended for video processing.

```bash
python -m pip install "vlarux>=0.2.0"
vlarux demo
```

The demo generates synthetic inputs. For your own comparison, point the CLI at the directories containing your two `eval_info.json` files.

```bash
vlarux diff ./baseline ./candidate --summary-only --md-out review.md --json-out review.json
vlarux diff ./baseline ./candidate
vlarux bundle ./baseline ./candidate -o review.html
vlarux ckpt-diff ./checkpoint_a ./checkpoint_b --ci-gate
```

The interactive command opens a local server. The HTML export contains selected replays, with statistics over the full comparison. Inspect it before sharing. Path redaction does not remove images, task text, actions or all sensitive metadata.

## How to read the result

1. Check scored coverage, exclusions and evaluation settings. A unique task and seed are necessary for paired statistics. Matching keys alone cannot verify an identical reset, environment version or scoring rule.
2. Compare the paired success-rate change with the descriptive whole-run change. They can even have opposite signs. Inspect individual losses and gains. A large p-value does not establish that two policies are equivalent.
3. Use recordings to inspect candidate explanations. A sustained signal change is a review marker. Check clocks, camera calibration and channel units before interpreting it. A proxy can observe predictions without knowing which commands were executed.
4. Re-run missing trials and confirm proposed fixes with controlled experiments. The CLI does not authorize hardware deployment.

The [SO100 example](https://vlarux.com/demos/vlarux_so100_demo.html) uses injected changes in MuJoCo. Twelve pairs contribute scores, six pairs include replays. Five losses and zero gains give a two-sided exact McNemar p-value of 0.0625. The baseline configuration says eight steps while the recorded chunks show four. Establish the client behavior before attributing losses to weights.

## Work with us

We offer a paid, hands-on evaluation review for teams comparing LeRobot or LIBERO runs regularly. We review one past comparison and one new comparison in your environment. You receive a written report, a review meeting and a prioritized list of reruns. We agree the scope and fee before starting.

Contact [hello@vlarux.com](mailto:hello@vlarux.com) with your evaluation stack and frequency. Keep private data and credentials out of email and [the public pilot thread](https://github.com/vlarux/vlarux/issues/2). The CLI is open source under [Apache-2.0](https://github.com/vlarux/vlarux/blob/main/LICENSE).

## Further reading

- [Recorded traces](https://github.com/vlarux/vlarux/blob/main/docs/trace-format-v1.md) and [comparison rules](https://github.com/vlarux/vlarux/blob/main/docs/architecture.md)
- [Benchmark setup and limitations](https://github.com/vlarux/vlarux/blob/main/docs/benchmarks.md)
- [Release changes](https://github.com/vlarux/vlarux/blob/main/CHANGELOG.md) and [contributing](https://github.com/vlarux/vlarux/blob/main/CONTRIBUTING.md)
