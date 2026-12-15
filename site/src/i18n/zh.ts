import type { Dict } from "./en";

export const zh: Dict = {
  "locale": "zh",
  "meta": {
    "homeTitle": "VLARUX · 机器人真机验收与复测",
    "demoTitle": "真机回放 · VLARUX",
    "standardTitle": "VLARUX · 评测输入与记录格式",
    "brandTitle": "品牌资源 · VLARUX"
  },
  "home": {
    "auditorKicker": "文件留在浏览器 · 预设均为合成数据",
    "auditorTitle": "检查归一化参数",
    "auditorLead": "在浏览器里对比两份文件的动作均值与标准差。可读取不超过 16 MiB 的 JSON 或 safetensors 文件头，以及部分小型统计张量。此检查无法验证模型权重和运行时行为。",
    "auditorDropTitle": "拖入一份或两份本地文件",
    "auditorDropHint": "包含 norm_stats 的 JSON 或 .safetensors · 单个统计张量上限 64 KiB",
    "auditorPickA": "选择文件 A",
    "auditorPickB": "选择文件 B",
    "auditorRunALabel": "基线文件 A",
    "auditorRunBLabel": "候选文件 B",
    "auditorClearB": "只查看 A",
    "auditorAddB": "对比两份文件",
    "auditorCliLabel": "命令示例 · 传入两个目录",
    "auditorEmptyOk": "所提供字段未触发阈值。仍需核对预处理方法和评测条件。",
    "auditorParsedPrefix": "本地输入"
  },
  "standard": {
    "title": "哪些数据能放在一起比？",
    "lead": "配对统计要求两边都有唯一的任务与种子组合，以及明确的成败记录。还需人工确认初始条件与评分规则一致。只有视频时可以回放。",
    "tiers": [
      {
        "tier": "评测结果",
        "formats": "LeRobot · eval_info.json",
        "summary": "按任务和种子匹配有评分的回合。种子缺失或重复的记录不计入统计。"
      },
      {
        "tier": "动作与执行记录",
        "formats": "VLARUX trace · Parquet · JSONL",
        "summary": "核对时间戳和执行步数。仅凭模型输出的动作块无法知道控制端执行了几步。"
      },
      {
        "tier": "视频或公开数据集",
        "formats": "MP4 · LeRobot v2.1 / v3.0",
        "summary": "检查能读取的相机与动作通道。行号相同不足以判断实验条件一致。"
      }
    ],
    "layoutTitle": "示例记录目录",
    "layoutFiles": [
      {
        "file": "vlarux_manifest.json",
        "role": "回合路径、任务标签、随机种子和采样设置。"
      },
      {
        "file": "episodes/ep_0000/steps.parquet",
        "role": "时间戳、观测和已记录的动作。"
      },
      {
        "file": "episodes/ep_0000/chunks.jsonl",
        "role": "可选的预测动作块，实际执行步数可能未知。"
      },
      {
        "file": "episodes/ep_0000/*.mp4",
        "role": "可选的相机录像。"
      }
    ]
  },
  "modal": {
    "title": "在本机运行 VLARUX",
    "subtitle": "使用 Python 3.11–3.13。安装命令行工具后，传入两个本地评测目录。",
    "closeLabel": "关闭",
    "copyLabel": "复制",
    "copiedLabel": "已复制",
    "commands": [
      {
        "label": "安装复核工具",
        "code": "python -m pip install vlarux"
      },
      {
        "label": "复核两版评测",
        "code": "vlarux diff ./baseline ./candidate --summary-only --md-out review.md"
      },
      {
        "label": "导出离线 HTML",
        "code": "vlarux bundle ./baseline ./candidate -o report.html"
      },
      {
        "label": "对比两个检查点目录",
        "code": "vlarux ckpt-diff ./ckpt_a ./ckpt_b"
      }
    ],
    "failedLabel": "请手动复制所选命令"
  }
};
