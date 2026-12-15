# 如何复现这次筛查

[跨任务结果](transfer.zh.md) · [实验约定和查看顺序](protocol.zh.md) · [源码](../../scripts/screening_study.py) · [输入文件列表](inputs.tsv)

这是针对固定数据版本的本地研究。脚本按原作者的字段、工位和单位读取文件。[开发版](../acceptance.zh.md) 已能在本地筛查、复核与追踪复测。研究脚本保留了初版规则，正式排序见[跨任务对照](transfer.zh.md)。

## 先准备环境

在项目根目录用独立环境运行。实测为 Windows、Python 3.13.12、NumPy 2.5.5、PyArrow 26.0.1 和 PyAV 19.0.2。使用本地源码，开发依赖已列在 [pyproject.toml](../../pyproject.toml)。已有项目环境可跳过前两步。

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[dev]"
.venv/Scripts/python.exe -m pytest -q tests scripts/test_screening_study.py
.venv/Scripts/ruff.exe check src tests examples scripts/screening_study.py scripts/test_screening_study.py
.venv/Scripts/python.exe -m mypy src/vlarux
.venv/Scripts/python.exe -m mypy --explicit-package-bases scripts/screening_study.py scripts/test_screening_study.py
```

## 准备数据

[inputs.tsv](inputs.tsv) 每行都含固定版本下载地址、相对路径、字节数和 SHA-256。路径相对项目的 `fixtures_real/`。已将本地文件逐个和上游该版本的文件摘要核对。只按下列范围取用，省去下载完整数据集。请先查看各数据集的条款，尤其是 MoAIBo 标明的 other 授权。输入文件不随项目分发。

- required 共 132 个文件，约 352 MB，可重跑程序输出。含两段用于检查亮灯的原始录像。
- manual 另有 49 个文件，共 5,869,565,705 字节，供人工核实腕部或正面画面。未包含全部任务视频。端锅规则只用动作数据，另查正面录像时见原始数据页。
- 本机已备齐。另一台机器可在项目根目录用下列 Python 片段依照清单取用。默认只取 required。已有文件只检查，不覆盖。

```python
from pathlib import Path
from urllib.request import urlopen
import csv, hashlib

root = Path("fixtures_real").resolve()
with Path("docs/screening-study/inputs.tsv").open(encoding="utf8") as f:
    for row in csv.DictReader(f, delimiter=chr(9)):
        if row["purpose"] != "required":
            continue
        dest = (root / row["path"]).resolve()
        if not dest.is_relative_to(root) or not row["url"].startswith("https://huggingface.co/datasets/"):
            raise ValueError(row["path"])
        if dest.exists():
            with dest.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != row["sha256"]:
                raise ValueError(dest)
            continue
        with urlopen(row["url"], timeout=180) as response:
            data = response.read(int(row["bytes"]) + 1)
        if len(data) != int(row["bytes"]) or hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise ValueError(dest)
        dest.parent.mkdir(exist_ok=True, parents=True)
        with dest.open("xb") as stream:
            stream.write(data)
```

## 运行和核对

```powershell
.venv/Scripts/python.exe scripts/screening_study.py
.venv/Scripts/python.exe scripts/acceptance_bench.py
Get-ChildItem docs/screening-study/*.csv | Get-FileHash -Algorithm SHA256
```

两段脚本合计重写同目录下 10 张原型 CSV、5 张排序对照 CSV 和本地 `fixtures_real/screening_lab/review-windows.csv`。保留 Python 断言，不要用优化参数运行。五份阅片 JSON 是计分输入，重新运行不会重新判断视频。所有编号和帧号从 0 起算。

| 输入 | 实际使用的证据 | 输出 |
| --- | --- | --- |
| [ArmnetBench](https://huggingface.co/datasets/armnet/armnetbench_v01_lerobot_so101) | 2,499 条元数据，含目标记录的 71 份动作分片。515 条成功的策略运行，20 Hz。重点查看 100 条入篮与 59 条放回台架的腕部录像 | [全量动作](armnet.csv)、[入篮](basket.csv)、[放回](shelf.csv) |
| [SO-101 插螺栓](https://huggingface.co/datasets/EdenYeager/so101-bolt-insert-hil) | 150 条，前 50 条为遥操作示范。30 Hz。读 episode_success 与逐帧 is_intervention，重抓规则单独使用第六维夹爪状态 | [控制权与重抓](bolt.csv) |
| [SO-101 咖啡](https://huggingface.co/datasets/nevertmr/so101_coffee_rollouts) | 原始结果表和记录长度核对。用 run、cycle、step_index 还原 150 组。按正面相机原始时间戳检查两盏灯 | [步骤](coffee.csv)、[亮灯](buttons.csv) |
| [Mobile ALOHA](https://huggingface.co/datasets/lerobot/aloha_mobile_cabinet) | 所有 85 条动作序列。第 66 条用于开发 | [端锅候选](pot.csv) |
| [RW-RL-HIL](https://huggingface.co/datasets/BodenAI/RW-RL-HIL-Dataset) | 9 个任务全部元数据，抽 27 条帧级日志。按 15 Hz，区间含起点不含终点 | [接管窗口统计](corrections.csv)，本地另有 5,917 个播放区间 |
| [MoAIBo 双机器人交接](https://huggingface.co/datasets/MoAIBo/so101_tb4_handover_teleop1k_hil_merged_20261026) | 验证每个短片是否与原片的状态和动作连续相等。独立检索时不向匹配函数提供原片编号。50 次模拟按来源或按记录划分，种子从 20261215 到 20261264 | [片段来源](lineage.csv)、[训练与测试重叠](splits.csv) |

## 怎样找到第 1743 号的几秒

入篮和放回两张表按时长排序。candidate 表示工位规则提示，old_rule 表示直接搬用插孔规则。longest 表示全体中耗时最长的四分之一，longest_flagged 表示在提示中取同样数量，both 是最长四分之一与全部提示的交集。review 是独立记录的抽帧判断。event_frames 保留该条中所有合手提示。first_event_s 是从该条开始算的秒数，wrist_start_s 和 wrist_end_s 是对应腕部视频文件内的绝对时间。清单里没有提示的行保留为空。

例如，查 [basket.csv](basket.csv) 第 1743 号。它的第一次提示位于第 60 帧，即第 3 秒。提取的短窗口在腕部 file-117 的 338.15 至 341.15 秒。该条在正面 file-084 的起点也是 336.15 秒，正面第 94 帧即文件内 340.85 秒。打开 [原片画面](stills/basket-1743-94.jpg) 可看到空夹爪。检查第二次取盒需继续播放。各相机时间偏移应逐条从元数据读取。

若要独立重判，先别打开结果 CSV。腕部片从第 0 帧到末帧等间隔取 14 帧，对照 [入篮](basket-review.json) 和 [放回](shelf-review.json) 的抽帧记录。插孔第二轮按每秒约两帧初看，疑点加密核实，保留 [初次判断](wrist-review.json)。套环留出任务每条取 16 帧，插孔第一轮每条取 32 帧，分别见 [套环](ring-review.json) 和 [插孔第一轮](bolt1-review.json)。人工重判建议看完整、多机位的录像，记录与初次判断的差异。不能把同一位助手抽帧所得当成厂商的真实标签。

## 哪些能带回产品

本次修正 [LeRobot v3 读取器](../../src/vlarux/adapters/lerobot.py) 对 episode_success 的处理，补上 [冲突和缺失测试](../../tests/test_adapters_and_forensics.py)。在真实插孔数据里，原来 150 条完成结果全是未知。修正后可读取原作者的结果，仍然不推断自主完成或随机种子。ArmnetBench 使用另一套 success_class 和 policy_type 字段，由研究脚本专门解析。未给所有数据集套同一条规则。
