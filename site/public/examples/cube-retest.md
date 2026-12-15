# 红色方块入盒 · 第 27 条的复测计划

## 这次看见了什么

从侧面看，第 118 帧（3.93 秒）红色方块随夹爪升起，第 132 帧（4.40 秒）方块向下掉。方块最后落在盒外。

## 下一轮怎么做

1. 标记原来的方块位置、朝向和盒子位置。保留同一侧机位、光照和录像帧率。新一轮用独立记录编号。
2. 用原版本和候选版本各跑相同次数，交替测试。开跑前由负责人写下次数、允许的重试次数和时限。
3. 同步保存侧面录像、实测开度和控制器发出的张爪指令。如有另一相机，保留看得见盒口的画面。
4. 看方块第一次离开桌面的时刻，接着看它何时脱离夹爪。核对当时方块是否已到盒口、是否发出了张爪指令。看不清就记录缺少哪一段证据。

## 怎样算这一次通过

建议本项要求一次夹起，运送途中不脱离，在盒口上方释放，方块最终留在盒内，未超时且无人接手。具体要求由团队在测试前确认。先分别记下是否掉落、是否重抓和最终是否进盒，再判断能否交付。两位工程师先独立复核，负责人处理分歧。

| 版本 | 记录编号 | 抬起时间 | 脱离时间 | 张爪指令时间 | 当时在盒口上方吗 | 途中掉落 | 重抓 | 最终进盒 | 需要补测什么 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 原版本 | | | | | | | | | |
| 候选版本 | | | | | | | | | |

# Retest plan for run 27

Mark the starting pose and the box position. Keep the same side camera, lighting and frame rate. Agree on the number of repeats, allowed attempts and deadline before testing. Alternate versions and use fresh recording IDs.

Synchronize video, measured aperture and release commands. Record lift-off, separation and release times. Was the block over the box when it left the gripper? Record any early drop, retry, intervention and final outcome separately. If visibility is poor, specify the view needed.

A proposed pass requires one pickup, transport without loss, release above the box, the block staying inside, no intervention and completion within the agreed time. Two engineers review independently. A lead resolves disagreements and checks whether the issue recurs.
