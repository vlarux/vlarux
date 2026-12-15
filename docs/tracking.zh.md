# 在真机录像里复核抓取动作

适用本地开发版 0.3.0.dev2。[查看真机对照和失败案例](screening-study/tracking-results.zh.md) · [新工位上的可见性与漏检](screening-study/transfer-results.zh.md)

**一条记录可能最终成功，中途却抓了两次。** 复核者需要知道第一次合爪时物体有没有离开原处，第二次才移动，还是拿起来以后又掉下去了。打开复核页，选中本机原片，点击带时间的按钮就能跳到相应位置。系统只提请复核，是否重测仍由团队决定。

## 先检查工位

- 固定相机须同时看见一件有辨识度的彩色物体和夹爪。选择能看清整个搬运过程的相机。想复核掉落，优先用竖直方向朝上的侧面画面。俯拍适合看桌上位置变化。只拍到手腕、多件同色物体交叉、光照剧变和移动底座容易丢轨。
- 录像和实测开度要逐帧对齐，同一帧率，开度越大表示张得越开。反向传感器先转为这个约定。侧视分析要求至少 12 fps，建议使用 30 fps 原片。只有命令、没有实测值时，无法核对物理开合。
- 按[接入指南](acceptance.zh.md)准备参考批次和独立待测批次。参考批次至少 5 条，至少 80% 是有可用开度变化的成功记录。固定工位、任务、规程和机位。指定每条记录的原片相对路径、起始秒数和来源标识。视频不出本机。

## 首次设置

在项目环境中安装可选依赖。以下命令沿用同一套前置标定。示例坐标来自 RoboFAC 方块入盒的 rightfront 相机，第 0 条第 0 帧。换现场时应按自己的参考图取框。

```text
python -m pip install -e ".[tracking]"
vlarux calibrate reference.json --camera rightfront -o profile.json
vlarux target reference.json profile.json 0 0 --video-root ./media --side-view -o reference.html
vlarux target reference.json profile.json 0 0 --video-root ./media --boxes boxes.json -o tracker.json
vlarux screen batch.json --profile profile.json --video-root ./media --tracker tracker.json -o result
```

`target` 后两个位置参数为参考记录 ID 和从零开始的帧号。打开离线的 `reference.html`，用鼠标或触控依次框出目标和一侧夹指，保存 `boxes.json` 后运行下一条命令。取框文件绑定本次标定、记录号、帧号和图像摘要。尽量框满可见的有色区域，夹爪框选靠近指尖、与物体颜色不同的区域。需要脚本复现时，先用 `-o reference.png` 导出宽 320 像素的参考图，再把 `--boxes boxes.json` 替换为 `--object-box 184,124,19,18 --jaw-box 186,58,7,12 --side-view`。

普通固定视角去掉 `--side-view`。以后只需最后一条命令，使用新的输出目录。可按原接入流程传入 `--lerobot` 和 `--origins`。换视角或物体后重新框选。若设备说明给出可信的最大开度读数，可在标定时指定 `--sensor-max`。它只界定传感器上限，不改变动作阈值。不要按测试集极值填这个参数。

## 先试几条，再处理整批

```sh
vlarux check-view reference.json profile.json tracker.json --video-root ./media --jitter-px 2 --lang zh -o view.html
```

打开 `view.html` 检查取框和每条参考录像的关键画面。报告含参考截图，请按原录像的要求保管。要供脚本处理，改成 `-o view.json`。省略 `--jitter-px` 只看原框，设为 1 至 3 时，分别把两个框上下左右挪动指定的像素数，共八次，使用宽 320 像素的参考图。

- 成功记录里全都没看到物体跟随，先查开度单位、物体颜色、夹爪遮挡或机位。标定和参考图像不匹配时须先核实原始输入。
- 成功记录里同时有失手提示、取样像素重复、运动中断或稍微挪框结果就变了，先逐条看原片。相同的像素可能来自重复录像或错误的片段起点。
- 能看清跟随，只说明具备核对动作的条件。还要在另一批记录上比较排序。

## 画面和开度相差几帧会怎样？

以下命令在[方块样例包](../site/public/examples/cube-74.zip)解压目录中运行。自己的原片放在 media 目录时改为 `--video-root ./media`。

```sh
vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json --timing-frames 3 -o sync
```

打开 `sync/review.html`，点「核对同步」。5 条记录的提示会随时间差变化。选第 49 条，载入本地的 `cube-49.mp4`，对照 3.87 秒和 5.93 秒，注意夹爪张开时方块在盒子的哪一侧。也可以[直接看第 49 条](https://vlarux.com/examples/cube-timing.html?lang=zh&event=timing#49)。

程序保持录像不动，把实测开度分别提前和推迟 1、2、3 帧，首尾用最近的读数补齐。数值必须小于每条录像的长度。它不估算真实延迟，不自动改时钟、分数或排序。复核前请对照原始时间戳。

- `coverage.json` 中 `timing_alerts` 给出最小触发偏移，同样大小时先报告负向。正号表示把读数往后移。网页只提醒动作状态或判断依据有变化的记录。
- `timing.csv` 的每行对应一条记录的一种偏移，记录前后状态、依据和帧号。依次区分状态改变、依据改变、无法判断、仅提示帧改变和三者均相同。机位不稳的记录不会被当成通过检查。
- 只有启用此选项时才写入 `vlarux.observations/3`，证据摘要随之改变。两位复核人须用同一份报告，不能混用原始版本的意见。未启用时沿用原格式。[完整对照数据和复算方法](screening-study/station.zh.md)。

## 保留原来的复核顺序

如果之前先看最长的录像，可以继续这样做，同时核对信号会多选出什么。两名复核人各自打开 `compare/review.html`。负责人合并意见后，将 `panel.json` 存入 `compare` 目录。

```sh
vlarux screen batch.json --profile profile.json --video-root . --tracker tracker.json --keep-duration -o compare
vlarux decide compare/report.json compare/panel.json -o compared --lang zh
```

打开 `compared/summary.txt`。两份名单中有不同的录像，都需要检查。已有日志的重试、接管等单列必查。成功录像里，确认重试和确认抓空或掉落分开计数。在这 74 条方块录像里，15 条标为成功，其中两种办法选中的前 3 条完全重合。这批适合看如何定位一帧，不能据此说排序更好。[怎么核对两份名单](acceptance.zh.md)

## 看报告时先分清三件事

| 画面提示 | 对应文件状态 | 可核对的现象 |
| --- | --- | --- |
| 抓空疑点 | `miss` | 手接近后离开，物体仍在原处 |
| 位置核对 | `stationary` | 整段位移很小，有夹爪接近。证据弱于直接看到夹爪空手离开 |
| 重抓疑点 | `retry` | 前一次合爪后物体留在原处，后一次才一起移动 |
| 跟随移动 | `carried` | 画面里的物体和夹爪持续靠近、同向移动。放置结果另查 |
| 分离疑点 | `separated` | 先随手移动，后在检测到张开之前持续分开 |
| 掉落疑点 | `fall` | 侧面看到先抬高、再快速下落并远离夹爪。若在张爪附近，先看放置位置 |
| 看不清 | `unknown` | 遮挡、相机移动、没找到完整动作等。不能据此认定抓稳 |

`review.html` 供独立复核和裁决，英文界面加 `?lang=en`。每位复核人按同一批次判断搬运结果，另记尝试次数与依据。筛选只改变当前列表，不能跳过必查项。负责人裁决后，`decisions.csv` 保留搬运结论和发生时刻，复测时对照上次的问题是否复发。`transport.csv` 每次夹取一行，含合爪、张开、跟随、复核时间和原因。`trajectory.csv` 对应取样帧和两条轨迹，单位为参考图像素，空值表示未定位到。夹爪点取接近目标的可见区域，不能用作机械臂坐标。`coverage.json` 列出没有可用判定的记录。`evidence.json` 保留配置、取样图像摘要、特征和时间点。

## 让裁决影响下一轮

沿用[标定、影像与反馈](adaptive.zh.md)的两人独立复核、负责人裁决和审批步骤。学习器仍学习“最终成功的记录是否发生重试”。在原有五个特征上加入抓空或重抓、分离或下落、全程跟随三项。只改变排序权重，不能从一次重试意见中学会重新分割物体。证据不足、来源污染、重复批次不进入学习。

`learn` 只生成候选。`challenge` 要求未用过的另一批剔除必查项后至少 30 条完整裁决的成功记录，同时超过时长和当前方法，单侧配对检验均不高于 0.05，各条件无退步，且调换并列记录后仍然达标。通过后由该批负责人 `approve`，下一批显式传 `--policy` 才生效。换框、换视角或改量程后旧策略失配。回退时恢复原配置和原策略文件，或省略策略使用基础排序。复核人身份沿用本地文件签名字段，没有接入企业账号认证。
