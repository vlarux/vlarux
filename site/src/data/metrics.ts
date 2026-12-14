export type VendorSourceKind = "real-hardware" | "sim-regression" | "sim-benchmark";

export interface VendorSpec {
  id: string;
  vendor: string;
  robot: string;
  sourceKind: VendorSourceKind;
  format: string;
  dof: number;
  fps: number;
  cameras: string[];
  codec: string;
  bundleMb: number;
  demoHref: string;
  previewImg: string;
  finding: string;
  findingZh: string;
}

export const VENDOR_MATRIX: VendorSpec[] = [
  {
    "id": "so100",
    "vendor": "VLARUX SO-ARM100",
    "robot": "6-DoF MuJoCo simulation",
    "sourceKind": "sim-regression",
    "format": "VLARUX trace v1",
    "dof": 6,
    "fps": 25,
    "cameras": [
      "front",
      "wrist"
    ],
    "codec": "H.264 · MP4",
    "bundleMb": 3.3,
    "demoHref": "/demos/vlarux_so100_demo.html",
    "previewImg": "/assets/previews/so100.jpg",
    "finding": "12 scored pairs, 6 replays. Injected changes. The baseline records 4 steps against a setting of 8.",
    "findingZh": "人为注入差异，12 对计入统计，6 对可回放。基线配置写 8 步，日志记录 4 步。"
  },
  {
    "id": "unitree",
    "vendor": "Unitree Robotics G1",
    "robot": "28-DoF Dexterous Humanoid",
    "sourceKind": "real-hardware",
    "format": "LeRobot v3.0 concat MP4",
    "dof": 28,
    "fps": 30,
    "cameras": [
      "cam_left_high",
      "cam_right_high"
    ],
    "codec": "H.264 · MP4",
    "bundleMb": 2.35,
    "demoHref": "/demos/unitree_g1_humanoid.html",
    "previewImg": "/assets/previews/unitree.jpg",
    "finding": "One unscored episode shown on both sides to inspect the recording. No policy comparison.",
    "findingZh": "左右回放同一段未评分的记录，仅用于检查数据读取。没有比较两版策略。"
  },
  {
    "id": "aloha",
    "vendor": "Stanford Mobile ALOHA",
    "robot": "14-DoF Bimanual Mobile",
    "sourceKind": "real-hardware",
    "format": "LeRobot v3.0",
    "dof": 14,
    "fps": 50,
    "cameras": [
      "cam_high",
      "cam_left_wrist",
      "cam_right_wrist"
    ],
    "codec": "H.264 · MP4",
    "bundleMb": 3.36,
    "demoHref": "/demos/stanford_mobile_aloha.html",
    "previewImg": "/assets/previews/aloha.jpg",
    "finding": "One unscored episode shown on both sides to inspect the recording. No policy comparison.",
    "findingZh": "左右回放同一段未评分的记录，仅用于检查数据读取。没有比较两版策略。"
  },
  {
    "id": "groot",
    "vendor": "NVIDIA GR00T demo data",
    "robot": "6-DoF cube_to_bowl_5",
    "sourceKind": "real-hardware",
    "format": "LeRobot v2.1 + modality.json",
    "dof": 6,
    "fps": 30,
    "cameras": [
      "front",
      "wrist"
    ],
    "codec": "H.264 · MP4",
    "bundleMb": 1.32,
    "demoHref": "/demos/nvidia_groot_n17.html",
    "previewImg": "/assets/previews/groot.jpg",
    "finding": "One unscored episode shown on both sides to inspect the recording. No policy comparison.",
    "findingZh": "左右回放同一段未评分的记录，仅用于检查数据读取。没有比较两版策略。"
  },
  {
    "id": "libero",
    "vendor": "HuggingFaceVLA LIBERO",
    "robot": "7-DoF Manipulation Benchmark",
    "sourceKind": "sim-benchmark",
    "format": "LeRobot v3.0 Parquet PNG",
    "dof": 7,
    "fps": 10,
    "cameras": [
      "image",
      "image2"
    ],
    "codec": "H.264 · MP4",
    "bundleMb": 0.99,
    "demoHref": "/demos/hf_libero.html",
    "previewImg": "/assets/previews/libero.jpg",
    "finding": "One unscored episode shown on both sides to inspect the recording. No policy comparison.",
    "findingZh": "左右回放同一段未评分的记录，仅用于检查数据读取。没有比较两版策略。"
  }
];
