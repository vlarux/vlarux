# 用同样的复核名额，能多找出几次失手？

2026-12-15 · 本地开发版 0.3.0.dev2 · [使用指南](../tracking.zh.md) · [留出方案](tracking-protocol.zh.md)

**在两项新方块任务上，先看 36 条，最长优先找到 26 条抓取阶段异常，原算法和加跟踪后都找到 36 条。** 引入跟踪的直接价值，是把复核者带到手离开、物体没动或突然下落的位置。本轮没有证明增加跟踪能稳定多捞出异常，也没有证明能跨工位识别所有滑落。建议在固定机位用作复核辅助，保留原排序和随机抽查。

## 一次抓取，三个可以回放的判断

[RoboFAC](https://huggingface.co/datasets/MINT-SJTU/RoboFAC-dataset) 真实设备部分的方块入盒任务，侧面相机 rightfront，第 27 条。合爪窗口始于第 101 帧，约 3.37 秒。第 118 帧，约 3.93 秒，可以看到方块随手上升。第 132 帧，4.40 秒，方块向下而手在上方。软件把这一帧标成掉落疑点。第 3 条的第 140 帧则是手离开，方块留在桌上。第 65 条的第 88 帧开始有跟随移动的证据。

[侧面逐条结果](tracking-side-checked-pick_cube_in_box.csv)可以复查这三个编号。跟踪的是画面中的区域，不测接触力。开度曲线也不能替代控制器指令。正常放开、提前张爪、夹持力不够都可能出现下落。单凭这几帧无法断言是摩擦不足。

## 先锁规则，再比较待看清单

本次涉及 426 条原始记录。280 条 SO100、77 条 UR7e 和 69 条转台。参考片、已知答案的开发回放和留出片分开。第二相机重复观察同一事件，不重复计条数。没有使用仿真片段。各场景的目标不同，不能加成一个“全局准确率”。

SO100 取 RoboFAC 的 above 相机和发布者标注，动作来自 sixpigs1 的[入盒](https://huggingface.co/datasets/sixpigs1/so100_pick_cube_in_box_error)、[叠放](https://huggingface.co/datasets/sixpigs1/so100_stack_cube_error)、[插圆柱](https://huggingface.co/datasets/sixpigs1/so100_insert_cylinder_error)。两库 280 条 above 视频逐条 SHA-256 一致，检查了帧数、帧率和原始记录编号。每项第 0 条用于标记外观，再取 5 条标为成功的参考。测评片按全体打分，输入中的结果留空。发布方定位在伸手抓取阶段的异常算命中，包括对不准、没抓紧。该分数衡量抓取异常优先级，不等于在已成功记录中发现重抓的能力。

每个任务只选前四分之一，向下取整。留出集没有用来改首轮排序。标注类别、总体分布和部分文字事先可见，属于本地留出，未做第三方盲测。相同机器人体系下的不同任务不能当成三个独立客户。

| 任务 | 参评 | 目标数 | 先看 | 最长优先 | 最小开度 | 位移最小 | 原动作加画面 | 加跟踪 | 有跟踪判断 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [方块入盒](tracking-pick_cube_in_box.csv) | 74 | 39 | 18 | 11 | 18 | 18 | 18 | 18 | 42 |
| [方块叠放](tracking-stack_cube.csv) | 74 | 39 | 18 | 15 | 18 | 18 | 18 | 18 | 50 |
| [插圆柱，补测](tracking-insert_cylinder.csv) | 114 | 39 | 28 | 14 | 25 | 28 | 21 | 24 | 55 |

“位移最小”按物体相对首个可见位置的最大像素位移升序排列，依赖同一物体定位器。“最小开度”只取局部合爪窗口内的最小值。没有判断的记录仍占名额，沿用原动作和画面评分。没有用全片成败和人工标注时间帮助筛选。

- 初次严格运行中，插圆柱第 24 条触发开度范围保护，整项拒绝。原计划的三项通过条件**没有达到**。两组方块合计 148 条，按命中集合算独有命中 24 对 14，单侧精确检验 p = 0.0717。对原算法没有增加前列命中。首轮两项的全序平均精度分别从 0.8559、0.9170 提高到 0.9292、0.9417。
- 补测保留所有圆柱记录。参考上开度的高分位约 21.8，个别放置动作能开到 75 以上。根据 [LeRobot 对 SO 系列夹爪的 0–100 标度定义](https://github.com/huggingface/lerobot/blob/main/src/lerobot/robots/so_follower/so_follower.py)，增加可选的设备读数上限 100。未改跟踪阈值、动作阈值或排名公式。全序平均精度从原算法 0.7993 降至 0.7344，简单位移为 0.9322。
- 加上补测，合计 262 条，查看 64 条时，按时长、原算法、加跟踪、最小开度、位移最小分别命中 40、57、60、61、64 条。跟踪与时长的独有命中 39 对 19，p = 0.0060。跟踪与原算法 17 对 14，p = 0.3601。此为补充分析。各条可能共享采集条件，检验没有校正场次聚类和多次比较。不能把补测当成首轮通过。
- 加上补测后，选中文件的总时长约 586 秒，最长优先约 660 秒。差值是片长，没有实测工程师操作时间或客户成本。

## 为什么掉落要单独验

在 [20 条双视角抽查](tracking-audit.csv)中，俯视图里已经分开的手和物体，有的从侧面看根本没离开桌面。侧视模式要求看见抬升，随后是物体快速下落、手和物体分开。用已有开度估算张开时刻，不能据此推断指令。

两项方块任务共 40 条标为 Grasping error。前一次双视角抽查包含其中 14 条。对余下 26 条重新打乱，抽等间距画面，隐藏原编号、总时长和算法排名，先记下观察再核对输出。[抽帧判断](tracking-audit-side.csv)来自单个 AI，含 9 条明显抬起后掉下、4 条短暂抬起后掉下、11 条未见抬起、2 条看不清。不是工程师双人逐帧真值。

| 版本 | 13 条可见掉落中找到 | 11 条未见抬起中报掉落 | 已知问题 |
| --- | ---: | ---: | --- |
| [第一次侧视运行](tracking-side-pick_cube_in_box.csv)与[叠放](tracking-side-stack_cube.csv) | 8 | 0 | 另有入盒第 65、68 条，正常降低时跟踪点跳走，误报掉落 |
| [收紧连续性](tracking-side-final-pick_cube_in_box.csv)与[叠放](tracking-side-final-stack_cube.csv) | 5 | 0 | 白色印字被识别成手指，漏掉一部分真掉落 |
| [排除物体内部印字](tracking-side-checked-pick_cube_in_box.csv)与[叠放](tracking-side-checked-stack_cube.csv) | 7 | 0 | 前两条正常入盒误报消失。叠放第 40 条在张爪附近下落，属于放置阶段，不能算抓取阶段命中 |

后两行已经根据这组录像改过规则，只能评价回归。最终侧视版本在 148 条里发出 12 次下落提示。两项各看 18 条，侧视分别命中抓取异常 18、17 条。它与主表使用不同相机，不能挑高分拼成绩。下一批需要独立标明“抬离桌面”“第一次失去接触”“主动松开”和“正常落位”，才适合检验掉落时刻及原因。

## 最终成功里找重抓，以及一个反例

[Bigenlight 胡萝卜入锅](https://huggingface.co/datasets/Bigenlight/carrot_in_pot_lerobot_v3) 发布说明写出了第 13、37、38 条。用前 5 条参考，在[其余 49 条](tracking-carrot.csv)里，这三条的时长名次为 7、11、15，旧算法为 8、7、10，加入跟踪后为 2、1、3。开发中看过答案，不能算陌生工位验证。[同团队的方块入杯](tracking-cube.csv)另有 18 条对照，18 条均未得出有效跟踪判断。不能将其解释成零误报。

[另一个团队的 SO101 旋转台](https://huggingface.co/datasets/ewinchell07/so101-spinning-table-all)共 69 条。5 场各留最后 5 条作参考，另排除最先见过的 0 和 25。发布说明已知第 18、40、43 条被碰出台面，目标是最终失败，和成功后复查重试不同。[初次检查](tracking-turntable.csv)绿色组因暗色夹爪带色偏而拒绝。校正黑色判定后[全部 42 条](tracking-turntable-final.csv)按场次看前四分之一，共 9 个名额。最长优先找到了第 43 条，原算法和加跟踪都没找到。三个失败的跟踪结果全是看不清。运动台面上的目标本来就在动，静态工位假设不成立。这类工位应保留原有按时长抽查。

## 可复核性与上线范围

- [主输入清单](tracking-inputs.tsv)和[新增相机与转台清单](tracking-extra-inputs.tsv)共 761 个文件。源数据留在本机，没有打进软件包。运行 `python scripts/verify_tracking.py` 可仅用仓库内逐条 CSV 重算名次、配对差异和侧视命中。加 `--inputs` 核对本地来源，或加 `--fetch` 从清单指定版本下载缺少的文件。请在已安装本地项目和 tracking 依赖的环境运行。
- [首轮锁定](tracking-lock.sha256)、[补测锁定](tracking-supplement.sha256)、[侧视锁定](tracking-side.sha256)为本地文件摘要。工作副本若需回看历史实现，在独立副本中按顺序应用 `tracking-before-checks.patch`、`tracking-before-side.patch`、`tracking-restore.patch` 可逐级核验。三次还原已在临时目录验证。
- 现版重算命令为 `python scripts/tracking_bench.py run pick_cube_in_box stack_cube carrot cube`、`python scripts/tracking_bench.py so100 insert_cylinder`，然后用 `python scripts/tracking_bench.py score pick_cube_in_box stack_cube insert_cylinder` 和 `python scripts/tracking_bench.py score carrot cube` 生成主表。侧面和转台使用 `python scripts/side_check.py`、`python scripts/turntable_check.py` 对照逐条文件。原始上限检查用 `run insert_cylinder` 可复现第 24 条拒绝。
- 上述排名使用基础规则，没有真实客户完整双审意见。八项特征进入本地候选学习的代码链路经过测试，没有生成或启用客户策略。保留旧版配置和审批记录。[使用和回退说明](../tracking.zh.md)。
