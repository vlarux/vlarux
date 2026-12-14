import type { Dict } from "./en";

export const zh: Dict = {
  "locale": "zh",
  "meta": {
    "homeTitle": "VLARUX · 机器人策略本地复核",
    "demoTitle": "VLARUX · 评测回放样例",
    "standardTitle": "VLARUX · 评测输入与记录格式",
    "brandTitle": "VLARUX · 品牌规范与视觉设计系统"
  },
  "nav": {
    "home": "首页",
    "archive": "样例",
    "standard": "接入",
    "brand": "品牌手册",
    "langToggle": "EN",
    "langTarget": "/en",
    "cliLabel": "vlarux demo",
    "copied": "已复制",
    "copy": "复制"
  },
  "home": {
    "heroKicker": "机器人策略本地复核 · LeRobot + LIBERO",
    "heroLine1": "策略更新后，",
    "heroLine2": "哪里变差了？",
    "heroLead": "在本机对比两版评测。按任务和随机种子配对，回看原本能成功、这次却失败的回合，找出需要补跑的实验。",
    "heroCtaPrimary": "咨询付费复核",
    "heroCtaSecondary": "查看样例报告",
    "telemetry": {
      "shearLabel": "SO100 仿真 · 配对",
      "divergenceLabel": "成功 → 失败",
      "tapLabel": "McNemar 双侧 p 值",
      "driftLabel": "可回放配对"
    },
    "chronoKicker": "注入故障样例 · MuJoCo · 种子 1001",
    "chronoTitle": "配置写了 8 步，基线日志只记了 4 步。",
    "chronoBody": "先查控制端多久重新请求一次动作，再判断是否要重训。拖动下方游标，查看两次仿真的动作差值。背景图为示意图。",
    "chronoRunA": "A · 基线",
    "chronoRunB": "B · 注入差异",
    "chronoPinNote": "读数为各动作通道的绝对差，采用原始记录单位。算法在第 32 帧标出持续偏离，原因需要结合前后画面和日志复核。",
    "chronoAlt": "深克莱因蓝展厅中透明磨砂玻璃机械臂的频闪运动切片雕塑，在中后段优雅分岔为冰白与钴蓝双轨迹",
    "auditorKicker": "文件留在浏览器 · 预设均为合成数据",
    "auditorTitle": "检查归一化参数",
    "auditorLead": "在浏览器里对比两份文件的动作均值与标准差。可读取不超过 16 MiB 的 JSON 或 safetensors 文件头，以及部分小型统计张量。此检查无法验证模型权重和运行时行为。",
    "auditorDropTitle": "拖入一份或两份本地文件",
    "auditorDropHint": "包含 norm_stats 的 JSON 或 .safetensors · 单个统计张量上限 64 KiB",
    "auditorPickA": "选择 Run A 文件",
    "auditorPickB": "选择 Run B 文件",
    "auditorRunALabel": "RUN A · 基线契约 / 权重表头",
    "auditorRunBLabel": "RUN B · 候选契约 / 权重表头（选填对照）",
    "auditorClearB": "切换单权重体检",
    "auditorAddB": "开启双权重对比",
    "auditorCliLabel": "命令示例 · 传入两个目录",
    "auditorEmptyOk": "所提供字段未触发阈值。仍需核对预处理方法和评测条件。",
    "auditorParsedPrefix": "本地输入",
    "archiveKicker": "离线报告",
    "archiveTitle": "一组对照实验，四份数据回放。",
    "archiveLead": "SO100 展示在仿真中人为加入的差异。其余样例左右播放同一个公开回合，只演示能读取哪些记录。",
    "archiveOpenAction": "全屏示波台",
    "archiveInspectAction": "进入档案详情",
    "proofKicker": "SO100 · 人为注入差异的仿真样例",
    "proofTitle": "先看这五次新增失败。",
    "proofCards": [
      {
        "label": "配对回合",
        "unit": " 对",
        "detail": "统计覆盖 12 对任务和种子一致的回合。离线文件收录其中 6 对的视频和动作。"
      },
      {
        "label": "配对成功率变化",
        "unit": " 个百分点",
        "detail": "基线通过 12 次，候选通过 7 次。这是人为设置的仿真情景。"
      },
      {
        "label": "McNemar 双侧检验",
        "unit": "",
        "detail": "5 次转差，0 次转好。双侧 p 值高于 0.05，样本不足以判定等效，也无法据此归因。"
      }
    ],
    "tiersHeading": "手上的数据能复核什么？",
    "benchKicker": "本机运行",
    "benchTitle": "先用现有评测记录。",
    "benchBody": "从两个评测目录开始。需要核实实际执行步数时，再补控制端日志。离线报告可能包含视频和任务描述，分享前请检查敏感内容。",
    "benchAlt": "极简冷白展厅中哑光白瓷机械臂与环绕流动的半透明克莱因蓝空气动力学丝绸涡流雕塑",
    "benchCtaCli": "打开 CLI 速查",
    "benchCtaSpec": "查看输入格式",
    "benchCtaBrand": "查看品牌规范手册",
    "waitlistKicker": "付费试点 · 本地交付",
    "waitlistTitle": "一起复核下一次策略更新。",
    "waitlistLead": "适合经常用 LeRobot 或 LIBERO 做评测的团队。选一组历史对照和一组新对照，在你们的环境中交付一份差异报告，复盘哪些实验值得补跑。首次联系只需说明评测工具和频次，开始前确认范围与报价。",
    "footerLeft": "VLARUX · 机器人策略本地复核",
    "footerRight": "CLI · Apache-2.0 · support@vlarux.com",
    "pilotSubject": "咨询本地策略复核试点",
    "pilotMessage": "我们使用的评测工具是……，每周对比约……次。上次最难判断的问题是……",
    "pilotAction": "邮件联系",
    "pilotGithub": "在 GitHub 公开提问"
  },
  "demo": {
    "eyebrow": "本地 HTML 报告",
    "title": "一组对照实验，四份数据回放。",
    "lead": "SO100 展示在仿真中人为加入的差异。其余样例左右播放同一个公开回合，只演示能读取哪些记录。",
    "loadBtn": "加载回放",
    "openFullTab": "打开完整报告",
    "sourceLabel": "数据来源",
    "sourceBadges": {
      "real-hardware": "真机数据 · 仅回放",
      "sim-regression": "MuJoCo · 人为注入差异",
      "sim-benchmark": "仿真数据 · 仅回放"
    },
    "formatLabel": "数据格式",
    "kinematicsLabel": "自由度与采样",
    "camerasLabel": "视觉通道",
    "codecLabel": "编解码路径",
    "findingLabel": "解读范围",
    "sizeLabel": "离线单包体积",
    "loadedBanner": "已在下方加载报告",
    "idleHint": "点击加载，或在新标签页查看完整报告。"
  },
  "standard": {
    "eyebrow": "VLARUX 项目记录格式 · V1",
    "title": "哪些数据能放在一起比？",
    "lead": "配对统计要求两边都有唯一的任务与种子组合，以及明确的成败记录。还需人工确认初始条件与评分规则一致。只有视频时可以回放。",
    "tiersTitle": "手上的数据能复核什么？",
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
    ],
    "benchHeading": "SO100 · 人为注入差异的仿真样例",
    "cliHeading": "本地命令行速查",
    "cliButton": "复制命令"
  },
  "brand": {
    "eyebrow": "品牌规范 · IDENTITY MANUAL V1",
    "title": "午夜克莱因蓝中的精密游标美学。",
    "lead": "VLARUX 的每一寸视觉比例都源自同一物理意象：两条闭环轨迹沿 18° 剪切平面清晰分岔。",
    "markHeading": "V-Split 游标几何徽标",
    "markBody": "构建于严格的 64×64 工程网格之上。右侧下肢沿 18° 平面与基准脊线切分错位，并由 6×2 游标桥锚定。纯扁平 2D 几何矢量确保从 16px 标签页图标到展厅丝印始终锐利。",
    "toggleGridOn": "隐藏 64×64 网格构造线",
    "toggleGridOff": "显示 64×64 网格构造线",
    "downloadSvg": "下载 SVG 矢量标",
    "lockupDark": "午夜克莱因主场",
    "lockupLight": "冷白画廊浅版",
    "lockupKlein": "克莱因蓝海报版",
    "paletteHeading": "单源色彩设计令牌",
    "paletteLead": "全站样式由 src/tokens/tokens.json 单源编译，点击任意色块即可复制对应 CSS 变量。",
    "typeHeading": "字体与等宽数字规范",
    "typeLead": "展示标题采用中等字重 Space Grotesk（400–600、紧凑负字距），配合 JetBrains Mono 等宽数字（tabular-nums），确保帧号与漂移读数高速刷新时纹丝不动。",
    "rulesHeading": "审美红线与使用准则",
    "dosTitle": "品牌推荐用法",
    "dontsTitle": "严格禁用项",
    "dos": [
      "克莱因蓝流动雕塑语言，抽象而清晰地唤起具身关节运动链联想。",
      "1px 精密分割线、等宽遥测读数与诚实可复现的单机实测指标。",
      "纯扁平几何 V-Split 徽标搭配充足呼吸留白。",
      "深邃午夜靛蓝主场与清澈冷白画廊区块形成利落明暗节奏。"
    ],
    "donts": [
      "具象人形机械手、拟人面孔或布满螺丝齿轮的工业零件目录风。",
      "800–900 廉价超粗海报字重，或黑底荧光紫霓虹玻璃棱镜套壳。",
      "无意义的装饰性工程眉标、假实时经纬度时钟或浮夸宣传口号。",
      "对 V-Split 徽标施加渐变、投影或拉伸变形。"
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
        "code": "python -m pip install \"vlarux>=0.2.0\""
      },
      {
        "label": "合成样例",
        "code": "vlarux demo"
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
    ]
  }
};
