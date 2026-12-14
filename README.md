# VLARUX

Review a robot policy change locally. Start with two LeRobot evaluation directories and find the episodes that went from success to failure. Check which trials are comparable before drawing conclusions.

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
