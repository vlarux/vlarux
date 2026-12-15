# 如何让 VLARUX 适应自己的工位

[普通验收流程](acceptance.zh.md) · [真机对照和不适用场景](screening-study/adaptive-results.zh.md)

开发版 0.3.0.dev1 支持三件可以分开使用的事。用过去的动作估计夹爪开度范围。在可疑动作前后查看相机证据。把工程师的最终判断变成可独立检验的排序候选。所有文件留在本机。新规则只决定先看哪些记录，无权替负责人签字。

## 1　从参考批次估计开度

准备同一工位、同一操作、同一任务的历史成功记录。每条至少两秒，含原始来源编号和逐帧夹爪读数。读数须随夹爪张开而增大。换手、换夹具、换传感器单位，或改测试步骤后重做标定。不要把不同臂的信号揉成一个通道。使用[批次格式](acceptance.zh.md)时，省略手填的 grip 和 mode。

```sh
vlarux calibrate reference.json --camera wrist -o wrist-v1.json
vlarux screen a.json --profile wrist-v1.json -o a
vlarux screen a.json --profile wrist-v1.json --video-root ./camera-a -o a-video
```

LeRobot v3 可将第一项参数替换为选片配置，另传 `--lerobot ./dataset`。标定和筛查都可传 `--origins sources.json`。要用原片，再传 `--video-root ./dataset`。选择文件中的 camera 必须与标定一致。通用 JSON 的相机名和来源由提供者保证。核对实际视角和单位，不能靠文件名验证它们。

每条录像各贡献一次开度的第 5、95 百分位，跨记录取中位数，避免长录像主导结果。至少五条独立记录，至少八成有有效变化，至少四条且不低于有效记录六成有张开和闭合动作。拒绝同源、静止、量程冲突和已知训练重叠。参考与目标批次不得同名、重复来源或整条夹爪曲线相同。校准给出统计阈值，不测量夹持力，也不能确定夹爪里一定有物体。

`--profile` 明确选用标定后的排序，但保留时长对照。不传它时沿用普通筛查。首次接入请先在非交付批次上验证。开度长期贴近闭合位置时，程序以可重复的开合周期为主。其他情况下，区分持续近闭合、重复的长时间部分闭合和短促调整，忽略初始一秒及末尾停驻。动作分始终包含用时。它适用于有张开、合手、再张开过程的任务。

## 2　打开影像证据

相机和夹爪须同帧率、同时间基准，视频起点由 offset_s 指定。每个分片仅解码一次，提取稳定张开结束前、动作中间、下一次靠近前或再次张开后的画面。计算局部变化，扣掉整体亮度差。画面有明显移动又返回相似位置，并且出现近闭合时，才给额外权重。摄像机不动、闪光、物体很小或视角被遮住时，画面的信息有限。算法不能辨认被夹物，也不能仅凭相似画面确认失手。

- `coverage.json` 列出可分析的完整动作数、有非零视觉信号的记录数、缺少完整动作的编号及版本摘要。完整动作很少时优先检查录制范围和传感器，避免把无信号当作成功。
- `evidence.csv` 逐条记录闭合区间、再次张开的时间、三处相机取样时间、画面返回分、动作分、联合分和实际排序分。视觉特征为整条记录的最大值。取样时间相对每条记录起点，长片内定位时再加 offset_s。分数仅用于本工位排序，不能读成概率。
- `review.html`、`queue.csv`、`report.json` 沿用原流程。新报告的 input_sha256 绑定 `evidence.json`，其中 input_hash 对应原始批次。影像摘要只覆盖抽取到的画面，原片请另外留存。
- 明确传入 `--video-root` 后，缺片、越界、帧率冲突或采样时间对不上会报错。可另开纯动作批次，禁止将其冒充相机验证。

## 3　让历史裁决进入下一轮对照

A 是历史批，B 是尚未参与学习的新批，C 是实际应用批。三批和标定参考必须分开。历史批和对照批都须由至少两人独立完成所有成功项，再由另一位负责人处理分歧。仅检查队首会使模型永远不知道漏掉了什么。工作台里选「显示全部」并检查每条成功记录，然后按普通流程生成两份 decision.json。缺失、来源冲突、未复核、证据不足或与尝试日志冲突时禁止学习。

```sh
vlarux decide a-video/report.json a-panel.json -o a-done
vlarux learn a-video/evidence.json a-done/decision.json -o candidate-1.json
vlarux screen b.json --profile wrist-v1.json --video-root ./camera-b -o b
vlarux decide b/report.json b-panel.json -o b-done
vlarux challenge candidate-1.json b/evidence.json b-done/decision.json -o comparison-1.json
```

候选使用带正则化的逻辑回归，输入为相对时长、近闭合持续度、第二次部分闭合持续度、长闭合次数及影像特征。只学习「确认重试」与「未见重试」。接管日志、测试编号和结果不参与拟合。至少需要 12 条合格记录，两类各至少 3 条。后续学习通过 `learn ... --previous candidate-1.json` 追加独立批次，保留来源和前一代摘要，重新拟合。更换阈值、协议或相机使用方式需重做对照。

对照从各条件的成功记录中取相同名额，按 fraction 向下取整，非空组最少一条。至少 30 条已复核的独立成功记录。相对时长和当次使用的规则都要多命中，所有条件都不能退步。只对两种方法分别独有的命中数做单侧精确二项检验，两次均须达到 p ≤ 0.05。这个设计较保守，命中数差距很小或预算太少时不能启用。重复比较同一批、同一来源拆分或多次挑模型会削弱可信度。要替换已启用的规则，B 批次必须通过 `--policy` 指明目前那份规则。

`challenge` 返回 1 表示未达标，仍会保存对照。保持原规则。返回 2 表示输入错误。只有返回 0 后才进入以下步骤。

```sh
vlarux approve candidate-1.json b/evidence.json b-done/decision.json comparison-1.json --owner "负责人姓名" -o policy-1.json
vlarux screen c.json --profile wrist-v1.json --video-root ./camera-c --policy policy-1.json -o c
```

负责人姓名必须与 B 批次裁决一致。批准时重新计算对照。批准文件另存，不能用候选文件代替。以后每次运行都要显式传入批准文件。回退时换回旧版本的 `--policy`，或去掉它回到原标定排序，旧报告保持不变。程序按文件工作，不存在全局自动切换。当前姓名属于本地自报，摘要只防止误混和意外改写，不具备身份认证或防伪签名能力。应在受控目录保存原始记录及批准文件。
