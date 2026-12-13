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
}

export const MEASURED_BENCHMARKS = {
  scale1000Sec: 3.28,
  scale1000Rows: 100000,
  scale1000Dof: 32,
  scale500Sec: 2.393,
  tapOpenpiP50Ms: 0.081,
  tapAllenaiP50Ms: 0.035,
  tapConcurrentFrames: 900,
  tapDroppedFrames: 0,
  ckptDiffMs: 1.05,
  traceWriteFps: 2664.4,
  demoBundleMb: 3.3,
  openLoopAlertTitle: "n_action_steps == chunk_size (100)",
} as const;

export const VENDOR_MATRIX: VendorSpec[] = [
  {
    id: "unitree",
    vendor: "Unitree Robotics G1",
    robot: "28-DoF Dexterous Humanoid",
    sourceKind: "real-hardware",
    format: "LeRobot v3.0 concat MP4",
    dof: 28,
    fps: 30,
    cameras: ["cam_left_high", "cam_right_high"],
    codec: "AV1 -> WebCodecs H.264",
    bundleMb: 2.35,
    demoHref: "/demos/unitree_g1_humanoid.html",
    previewImg: "/assets/previews/unitree.jpg",
    finding: "Slices 620-frame concat video shards by exact from_timestamp without PyTorch.",
  },
  {
    id: "agibot",
    vendor: "AgiBot World",
    robot: "22-DoF Bimanual Manipulator",
    sourceKind: "real-hardware",
    format: "LeRobot v3.0",
    dof: 22,
    fps: 30,
    cameras: ["top_head", "hand_left"],
    codec: "AV1 -> WebCodecs H.264",
    bundleMb: 3.72,
    demoHref: "/demos/agibot_world_v30.html",
    previewImg: "/assets/previews/agibot.jpg",
    finding: "Extracts multi-camera top & wrist kinematics at zero extra memory overhead.",
  },
  {
    id: "aloha",
    vendor: "Stanford Mobile ALOHA",
    robot: "14-DoF Bimanual Mobile",
    sourceKind: "real-hardware",
    format: "LeRobot v3.0 + HDF5",
    dof: 14,
    fps: 50,
    cameras: ["cam_high", "cam_left_wrist", "cam_right_wrist"],
    codec: "AV1 50Hz -> WebCodecs H.264",
    bundleMb: 3.35,
    demoHref: "/demos/stanford_mobile_aloha.html",
    previewImg: "/assets/previews/aloha.jpg",
    finding: "Synchronizes 3 cameras at 50Hz across 1,500 frames per episode cleanly.",
  },
  {
    id: "groot",
    vendor: "NVIDIA Isaac-GR00T N1.7",
    robot: "6-DoF cube_to_bowl_5",
    sourceKind: "real-hardware",
    format: "LeRobot v2.1 + modality.json",
    dof: 6,
    fps: 30,
    cameras: ["front", "wrist"],
    codec: "AV1 -> WebCodecs H.264",
    bundleMb: 1.32,
    demoHref: "/demos/nvidia_groot_n17.html",
    previewImg: "/assets/previews/groot.jpg",
    finding: "Resolves modality.json semantics (single_arm[0..4], gripper) automatically.",
  },
  {
    id: "so100",
    vendor: "VLARUX SO-ARM100",
    robot: "6-DoF MuJoCo Closed-Loop",
    sourceKind: "sim-regression",
    format: ".vlarux v1 (Tier 1)",
    dof: 6,
    fps: 20,
    cameras: ["front", "wrist"],
    codec: "H.264 Short-GOP",
    bundleMb: 3.3,
    demoHref: "/demos/vlarux_so100_demo.html",
    previewImg: "/assets/previews/so100.jpg",
    finding: "Detects f37 elbow divergence, 3.96σ norm_stats drift, and 169ms p99 spike.",
  },
  {
    id: "libero",
    vendor: "HuggingFaceVLA LIBERO",
    robot: "7-DoF Manipulation Benchmark",
    sourceKind: "sim-benchmark",
    format: "LeRobot v3.0 Parquet PNG",
    dof: 7,
    fps: 10,
    cameras: ["image", "image2"],
    codec: "Parquet PNG -> H.264",
    bundleMb: 0.99,
    demoHref: "/demos/hf_libero.html",
    previewImg: "/assets/previews/libero.jpg",
    finding: "Transcodes embedded Parquet byte structs on the fly with deterministic cache keys.",
  },
];
