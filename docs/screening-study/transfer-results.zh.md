# 换到陌生工位，能多找到几次重试？

**这轮没跑赢按时长抽查。** 三个公开采集项目有 316 条真机记录，能直接回答这个问题的只有 42 条。它们都最终成功，作者标了 5 次重试。分任务各看前四分之一，共看 10 条，联合排序找出 3 条，先看最长的能找出 4 条。新工位建议保留时长排序。遇到遮挡，先验证视角，再讨论权重。

[事先写下的检验方法与数据版本](transfer-protocol.zh.md) · [每组纳入与排除](transfer/coverage.csv) · [逐项原始计分](transfer/metrics.csv) · [逐条目标](transfer/labels.csv)

## 同一批录像，同样的回看名额

2026-12-15，核对 [SoTac](https://huggingface.co/datasets/Jingyi-Z/sotac/tree/7d1afea96bfa96290d339690c5440e67baa700fc) 发布者已复核的记录。每个任务取前 5 条成功记录作参考。标定后，先对余下录像打分并留存文件摘要，再与发布者的尝试次数对照。名额向下取整，平分时先看更长的录像，再用来源散列值破相同名次。

| 最终成功 | 查几条 | 已知重试 | 最长优先 | 只看开度 | 开度和画面 | 加入跟踪 | 加入跟踪后漏掉的记录 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| [红球 16 条](transfer/so0.csv) | 4 | 1 | 1 | 1 | 1 | 1 | 无 |
| [橙球 16 条](transfer/so1.csv) | 4 | 2 | 2 | 1 | 1 | 1 | 81 |
| [红杯 10 条](transfer/so2.csv) | 2 | 2 | 1 | 1 | 1 | 1 | 104 |

与最长优先对比，联合排序独有的命中为 0，最长优先独有 1，单侧精确检验 p = 1。和原有开度加画面的方法没有命中差异。没有达到预设门槛。仅在同一来源的三个任务上比较，不能推出其他机位的输赢。

- 48 条有最终结果的测试中，另有 6 条未成功。按预先写好的次要目标，把重试或未成功同时计入，11 条有问题，查 11 条，两种排序各命中 5 条。这组和上一组有重叠。
- 顶置相机下，48 条里没有一条给出明确的物体跟踪结论。夹爪合拢时找不到目标、可见运动不足或轨迹中断。程序仍能用开度和图像变化排队。没看到物体移动，不能据此判为没有失手。
- 第 100 和 104 条杯子记录均被作者标为尝试两次。事后对照[未剪辑的同源记录](https://huggingface.co/datasets/Jingyi-Z/sotac_raw)，两条都只能切出一个明显的合爪区间。保留原标注。看过答案后分析原因，不能当作独立验证。

## 其余记录能证明什么

| 来源 | 总数 | 可用参考 | 评分 | 未评分的其余记录 | 至少一次动作得到明确跟踪状态 |
| --- | ---: | ---: | ---: | --- | ---: |
| SoTac | 163 | 15 | 48 | 100 条未经复核 | 0 |
| [R3](https://huggingface.co/datasets/ted88168/rollout_colorlogo_r3_grasp_stability_v1/tree/d576d5885dd38b521c34050f4ecdb3ee230cca74) | 25 | 10 | 12 | 3 条所在组太小 | 6 |
| [SO-101](https://huggingface.co/datasets/ddduk/so101_pick_place_unified_success_v3/tree/33b8b358b94a30040fbd86aa668854d74529d84c) | 128 | 25 | 102 | 1 条所在组太小 | 1 |

162 条已评分记录中，7 条至少一个动作得到了明确跟踪状态。这个数字说明能否给提示，无法说明判断准确与否。R3 看最终失败和人工接管，两组分别取 1 和 2 条。4 条失败里两种排序各命中 1 条。3 条有接管的记录里，联合排序命中 1 条，按时长命中 2 条。SO-101 的 102 条筛选过的成功录像缺乏逐次重试真值，只用于检验能否读取和跟踪。

[首轮摘要](transfer/lock.json)锁定计分程序和逐条结果。事后发现连续相同的开度低值会重复切出同一动作。合并重复区间后[第二次运行](transfer/recheck-lock.json)只有 R3 第 18 条从 [5 个看不清区间](transfer/r32.csv)变成 [4 个](transfer/recheck-r32.csv)，分数、名次和命中均未变。以上摘要均为本地记录。

## 样例换个框，或再压缩一次

对[官网的 74 条方块录像](../../site/public/examples/cube-74.zip)，分别把目标框和夹爪框平移、放大、缩小 1 至 3 像素。图像宽 320 像素，变体要求边长至少为 3。[35 次变动](transfer/cube-boxes.csv)都保住了同样的六条掉落提示，第 27 条仍定位在第 132 帧。其他动作没有这么稳定。夹爪框向右挪 2 像素，有 6 条录像的状态变化。更少的“看不清”不保证结果更准确。

[24 种转码](transfer/codec.csv)在第 27 条上仍定位到同一帧。另一些记录的掉落提示会变。宽 640、CRF 36 有一条提示消失，宽 320、CRF 33 多出三条。参考和测试都应保留原片。上述重复运行不增加样本数。

## 重算

安装项目的 tracking 和开发依赖。以下命令从仓库根目录运行。第一条离线核对两组得分表摘要并按公开逐条目标重算。第二条会按数据源锁定版本下载并校验缺失的必要材料，约 1.3 GB，各来源条款以原站为准。输出目录须为新路径。

```text
python scripts/verify_transfer.py
python scripts/verify_transfer.py --fetch
python scripts/transfer_bench.py score fixtures_real/replay-transfer
python scripts/transfer_bench.py compare fixtures_real/replay-transfer
python scripts/marking_study.py fixtures_real/replay-boxes
python scripts/transfer_codec.py site/public/examples/cube-74.zip fixtures_real/replay-codec
```

框选检查只重跑已知方块样例。转码检查还需带 libx264 的 FFmpeg，解码器和编码器差异可能影响像素。新版本有变更时，应单独保存新分数和运行环境。
