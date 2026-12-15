# 用一批真机记录决定下一轮重测什么

源码开发版支持[自动标定、相机证据和裁决学习](adaptive.zh.md)。普通 `screen` 仍可沿用原有输入，不会自动加载新规则。

测试表只记了最后有没有完成任务。要判断能否交付，团队还得知道中途有没有多试一次、谁接过手、有没有超时。VLARUX 先把值得看的录像和时间点列出来。工程师看证据，负责人裁决，下一批再看同样的位置是否仍会出错。

## 先看一条

解压 [100 条真机样例](../site/public/examples/basket-100.zip)，直接双击 `review.html`。搜 1743，选择 `eye-1743.mp4`，会跳到第 3 秒。也可以多选全部 eye 文件。选取同名片段时请用单文件模式核对完整路径。正面视角另见 `basket-1743.mp4`。第 4.70 秒，手已经到了篮子上方，药盒却还在台架上。

25 条优先记录外还有 3 条对照和抽查记录，工作台显示 28 条待办。切换「显示全部」可以核对其余 72 条。样例混合了多个策略，只供检验筛查和工作流程，不能比较版本好坏。[五批真机结果](screening-study/transfer.zh.md)列出了信号排序的改进和退步。

## 从自己的记录生成报告

在 Python 3.11 至 3.13 独立环境里，从仓库根目录安装开发版。使用旧版前可运行 `vlarux screen --help` 确认是否包含新命令。以下命令创建新目录，已有输出不会被覆盖。

```sh
python -m pip install .
# 切换到解压目录或自己的数据目录
vlarux screen batch.json -o first
```

一份 `batch.json` 对应同一工位的一项任务。以下是检查字段和命令用的最小输入。真实验收时换成实际数据，保留全部记录，包括失败和缺失结果。

```json
{
  "format": "vlarux.batch/1",
  "batch": "lot-01",
  "version": "policy-01",
  "protocol": {
    "station": "bench-A",
    "task": "药盒入篮",
    "procedure": "相机固定，盒子直立，离开台架时须夹住盒子",
    "first_try": true,
    "limit_s": 12,
    "repeats": 3,
    "fraction": 0.25,
    "audit": 1
  },
  "trials": [
    {
      "uid": "001", "condition": "左侧", "source": "raw/session-01/001",
      "frames": 237, "fps": 20, "success": true, "attempts": 2, "video": "001.mp4"
    }
  ]
}
```

- `uid` 是批内唯一字符串。`source` 是原始采集编号，同一条原片重新导出、改名、切片都要保留来源。不要用模型版本号当来源。复测必须提供新来源。
- `condition` 是需要复现的具体摆位、负载或环境。相同名称代表相同条件。首次验收前先约定，不能把不同摆位合成一条。复测时用新的 `batch` 和实际 `version`，保持整份 `protocol` 相同。设计新的摆位实验请另开一批建立基准。
- `success` 为 true、false 或 null。`attempts` 为记录到的实际尝试次数。`video` 指向本地文件，长视频用 `offset_s` 标出本次开始的秒数。界面只读取主动选择的文件。无录像时需在其他原始记录中复核，有疑问选「证据不足」。
- `control` 是与 `frames` 等长的布尔数组，true 表示该帧由人接管。要求自主完成时设 `protocol.require_autonomy` 为 true，缺控制权记录会留下未解决项。没有这个要求仍会列出实际记录的接管。
- `gripper` 是与 `frames` 等长的夹爪开度读数。用自己的工位标定 `protocol.grip`，例如 `{"closed":4,"opened":8}`。阈值只适用于读数越大越开的设备。要求一次完成却没有尝试次数或标定信号时会提示缺过程证据。默认按时长，设 `protocol.mode` 为 `signals` 才改为夹爪动作优先。
- `training_sources` 是批次根字段，填写训练集原始来源编号。缺省表示未对照，空数组表示确知训练集为空。设 `protocol.require_origin` 为 true 时必须给出这份清单。

### 从 LeRobot v3 接入

```sh
vlarux screen selection.json --lerobot ./dataset -o first
```

样例包内有 `selection.json`。用自己的任务名、工位、相机、来源命名空间和明确的 episode 列表替换。此入口只读同一条件、单一任务、含 `observation.state` 的 `gripper.pos` 和连续帧号的分片。校验 episode 元数据、长度、标签冲突和遥操作标记。实际数据只有视频或不同结构时，请先整理成上述批次格式，不能从视频文件名猜测是否接管。

### 防止训练用过的片段混入验收

对包含训练和评测记录的同一份合集运行，`--fps` 填实际帧率。每个 `--training` 指定一条训练记录，可重复传入。下例假定第 0、2 条是全部训练来源。没有训练列表时可单独做去重检查。

```sh
vlarux lineage ./combined --namespace station-A --fps 30 --training 0 --training 2 -o sources.json
vlarux screen selection.json --lerobot ./combined --origins sources.json -o checked-sources
```

`source_namespace` 必须与来源表一致。在同一合集上生成并使用这份表。来源检查按原始 float32 状态与动作逐帧匹配完整连续片段，不跨记录拼接。少于一秒或全程静止的记录不做同源推断。重新采样、加噪、只复制视频都可能查不出。普通批次还检查来源编号与足够长且有变化的整条夹爪曲线。重复曲线是核查线索，不能单凭它断言抄用。

## 复核与裁决

1. 看 `first/queue.csv` 或 `first/review.html`。已失败、超时、接管、重试日志、缺项和来源异常单独必查。其余成功记录按条件分组，每组按 `fraction` 向下取整，非空至少一条，再从未入选记录确定性抽查 `audit` 条。提供标定时还会补齐两种排序前列的差集，防止只给自己选中的记录打分。
2. 至少两位不同复核者各自打开原始 HTML，选择录像，记录判断和依据，分别导出意见。回来时在「恢复我的意见」选回自己的 JSON 文件，会定位到待办中第一条还没评完的记录。文件读取期间若又写了意见，页面会保留新输入。若有人额外检查了某条，其余人也须检查该条。页面不上传数据，关页前务必导出。
3. 第三位负责人选择「负责人裁决」，一次导入所有复核文件，逐项裁决分歧，导出 `panel.json`。未导入文件时，或查看两人都没评过的记录时，只能回看录像。若希望裁决这条，请两位同事先在同一份报告里各自补充意见。报告摘要用于防止串批。姓名由当事人填写，没有身份认证或数字签名。请在受控目录保留原件与各人意见。

```sh
vlarux decide first/report.json panel.json -o before --lang zh
```

先读 `before/summary.txt`。它列出要复测、证据不足、已核对和还没看的记录数。原始失败、超时、违反禁止接管或一次完成要求的记录进入复测。缺证据、同源或仍有疑问的记录留待处理。没看过的保留 `not_reviewed`。负责人不能用「未见重试」消除原始硬性失败。

### 如果只能看 25 条，换个顺序能多找到问题吗？

在前面的 100 条药盒记录中，两种办法各选 25 条，其中 23 条重合。想知道谁漏了什么，至少要看 27 条不同的录像。再加一条抽查，工作台显示 28 条待办。按下载包里一次 AI 抽帧检查的标注，两边各找到 21 条疑似重试，全在重合的名单里。两份名单以外还有一条看不清。本例不能证明换顺序有帮助。可用 `python -m pytest -q scripts/test_sample_budget.py` 复算选片和计数，试验标签没有经过团队裁决。

- `decisions.csv` 里查 `comparison`。两边都选了记作 `both`，只有一边选了是 `signals` 或 `duration`，都没选是 `neither`。必查项等不在比较范围里的记录是 `excluded`。原始名次覆盖所有成功记录，比较时会跳过必查项。
- `benchmark.csv` 比较确认重试的条数。有物体跟踪时，`transport_benchmark.csv` 另算抓空或掉落。一次掉落后重新抓起，可能在两张表里各出现一次，不能把两列加起来。
- 已有重试日志、接管、超时、缺证据等必查记录先单独处理。各条件只从剩余的成功记录中按相同比例取名额。`shared_slots` 是名单重合数。`outside_confirmed` 是双方都漏选、经复核确认有问题的条数。`outside_unclear` 是名单之外还未看过或无法判断的条数。
- 没有标定、没有名额或入选项没判清时，`winner` 为 `unverified`。如果名额边缘有并列项，程序也报告各自命中数可能的上下限。只要调换并列顺序可能抹去领先，就不判胜。单批结果只描述这次复核。换排序前需要[再拿一批做检验](adaptive.zh.md)。
- `signal_seconds` 和 `duration_seconds` 是各自选中的整段录像总秒数。跳播、暂停和裁决都会影响实际耗时。请单独记录人工时间。

## 复测与自动检查

按照 `before/retest.csv` 复测，每个条件至少满足约定次数与原问题条数中的较大值。新批次保持原工位和协议，不能拿原片再交一次。复测时给 `screen` 加上 `--review-all`，所有新记录都会列入两位同事的待办。复核后由负责人导出新裁决。这个选项把原来未抽中的记录补入 `audit`，保留排序、对照名额和验收条件。复核范围变化后要用新报告收集意见。

```sh
vlarux screen batch-next.json --review-all -o second
vlarux decide second/report.json panel-next.json -o after --lang zh
vlarux retest before/decision.json after/decision.json -o followup --check
```

先打开 `followup/followup.csv` 核对每个工况。缺工况为 `missing`，再次未达到要求为 `failed_again`，次数不足、复用旧证据、没有来源或尚未查完为 `incomplete`。全部满足要求仅表示 `checked_this_round`。两次都经人确认的抓空、掉落、重试见 `repeat_issues`。两轮日志都出现的任务失败、接管、超时、多次尝试单列在 `repeat_logged`。同一个工况下发生过相同现象，不能据此断定原因相同。

再看 `followup/pending.csv` 的具体编号。它列出新一批里还要复测、证据不足、尚未复核的记录，以及不能计入原工况复测的记录。后一类即使单条已核对，`excluded_by` 仍会标明原因。比如 `prior_source` 表示沿用了上批来源，`prior_trace` 表示完整开度曲线与上批重复。没有原始编号、同批重复、训练集重叠也不能计入。文件里没有记录时仍要核对工况表，没录过的测试没有编号。

使用 `--check` 时，只有存在原问题、所有原问题本轮均满足要求、新批次每条都复核通过才返回 0。空清单、漏测、未复核或未解决项返回 1。输入错误返回 2。不加选项只输出追踪结果。这个检查不会证明机器人永远可靠或自动批准交付。
