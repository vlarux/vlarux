from __future__ import annotations

import json
import math
import os
import shutil
import struct
import uuid
from dataclasses import dataclass
from pathlib import Path

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from PIL import Image, ImageDraw

ACTION_NAMES = [
    "shoulder_pan",
    "shoulder_lift",
    "elbow",
    "wrist_pitch",
    "wrist_roll",
    "gripper",
]


@dataclass(slots=True)
class DemoWorkspacePaths:
    root: Path
    run_a: Path
    run_b: Path
    ckpt_a: Path
    ckpt_b: Path


def _write_safetensors(path: Path, tensors: dict[str, np.ndarray]) -> None:
    header: dict[str, dict[str, object]] = {}
    chunks: list[bytes] = []
    offset = 0
    for key, arr in tensors.items():
        f32 = np.ascontiguousarray(arr, dtype="<f4")
        raw = f32.tobytes()
        header[key] = {"dtype": "F32", "shape": list(f32.shape), "data_offsets": [offset, offset + len(raw)]}
        chunks.append(raw)
        offset += len(raw)
    hdr_bytes = json.dumps(header).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<Q", len(hdr_bytes)) + hdr_bytes + b"".join(chunks))


def _write_demo_checkpoint(
    ckpt_dir: Path,
    *,
    chunk_size: int,
    n_action_steps: int,
    action_mean: list[float],
    action_std: list[float],
) -> None:
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    (ckpt_dir / "config.json").write_text(
        json.dumps(
            {
                "type": "act",
                "chunk_size": chunk_size,
                "n_action_steps": n_action_steps,
                "input_features": {
                    "observation.state": {"type": "STATE", "shape": [6]},
                    "observation.images.front": {"type": "VISUAL", "shape": [3, 240, 320]},
                    "observation.images.wrist": {"type": "VISUAL", "shape": [3, 240, 320]},
                },
                "output_features": {"action": {"type": "ACTION", "shape": [6]}},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    sf_name = "policy_preprocessor_step_0_normalizer_processor.safetensors"
    _write_safetensors(
        ckpt_dir / sf_name,
        {
            "action.mean": np.array(action_mean, dtype=np.float32),
            "action.std": np.array(action_std, dtype=np.float32),
            "observation.state.mean": np.zeros(6, dtype=np.float32),
            "observation.state.std": np.ones(6, dtype=np.float32),
        },
    )
    (ckpt_dir / "policy_preprocessor.json").write_text(
        json.dumps(
            {
                "steps": [
                    {
                        "registry_name": "normalizer_processor",
                        "state_file": sf_name,
                        "config": {
                            "norm_map": {"ACTION": "MEAN_STD", "STATE": "MEAN_STD"},
                            "features": {
                                "action": {"type": "ACTION"},
                                "observation.state": {"type": "STATE"},
                            },
                        },
                    }
                ]
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def _render_front_frame(
    arm_xy: tuple[float, float],
    cube_xy: tuple[float, float],
    goal_xy: tuple[float, float],
    gripper: float,
    cube_rgb: tuple[int, int, int],
    step_idx: int,
    label_tag: str,
) -> np.ndarray:
    w, h = 320, 240
    img = Image.new("RGB", (w, h), (18, 22, 30))
    draw = ImageDraw.Draw(img)

    # Tabletop surface + subtle calibration grid
    draw.rectangle((16, 18, w - 16, h - 18), fill=(30, 36, 48), outline=(56, 66, 84), width=2)
    for grid_x in range(40, w - 20, 40):
        draw.line((grid_x, 20, grid_x, h - 20), fill=(38, 46, 60), width=1)
    for grid_y in range(40, h - 20, 40):
        draw.line((18, grid_y, w - 18, grid_y), fill=(38, 46, 60), width=1)

    # Teal goal pad
    gx, gy = goal_xy
    draw.rounded_rectangle((gx - 24, gy - 20, gx + 24, gy + 20), radius=6, fill=(16, 82, 80), outline=(20, 184, 166), width=2)
    draw.text((gx - 14, gy - 5), "GOAL", fill=(153, 246, 228))

    # Manipulated object cube with subtle drop shadow
    cx, cy = cube_xy
    draw.rectangle((cx - 12, cy - 9, cx + 16, cy + 15), fill=(12, 16, 22))
    draw.rectangle((cx - 14, cy - 12, cx + 14, cy + 12), fill=cube_rgb, outline=(248, 250, 252), width=2)

    # 2-link robotic arm from table base (160, 222) to end-effector (ax, ay)
    bx, by = 160.0, 222.0
    ax, ay = arm_xy
    mid_x = (bx + ax) * 0.5 - 24.0 * math.sin((ax - bx) * 0.012)
    mid_y = (by + ay) * 0.5 + 14.0
    draw.ellipse((bx - 12, by - 12, bx + 12, by + 12), fill=(71, 85, 105), outline=(148, 163, 184), width=2)
    draw.line((bx, by, mid_x, mid_y), fill=(203, 213, 225), width=10)
    draw.line((mid_x, mid_y, ax, ay), fill=(226, 232, 240), width=8)
    draw.ellipse((mid_x - 7, mid_y - 7, mid_x + 7, mid_y + 7), fill=(245, 158, 11), outline=(15, 23, 42), width=2)

    # Parallel jaw gripper opening scaled by gripper command
    jaw = 5.0 + max(0.0, min(1.0, gripper)) * 11.0
    draw.line((ax - jaw, ay - 8, ax - jaw, ay + 6), fill=(56, 189, 248), width=3)
    draw.line((ax + jaw, ay - 8, ax + jaw, ay + 6), fill=(56, 189, 248), width=3)
    draw.ellipse((ax - 5, ay - 5, ax + 5, ay + 5), fill=(20, 184, 166), outline=(15, 23, 42), width=1)

    # Place subtle step stamp at bottom-left so it never overlaps the comparator's top-left HUD pill
    draw.text((24, h - 32), f"{label_tag} · t={step_idx:02d}", fill=(148, 163, 184))
    return np.asarray(img, dtype=np.uint8)


def _render_wrist_frame(
    arm_xy: tuple[float, float],
    cube_xy: tuple[float, float],
    goal_xy: tuple[float, float],
    gripper: float,
    cube_rgb: tuple[int, int, int],
) -> np.ndarray:
    w, h = 320, 240
    img = Image.new("RGB", (w, h), (22, 28, 38))
    draw = ImageDraw.Draw(img)

    # Relative object & goal positions in wrist-mounted camera frame
    dx_c = (cube_xy[0] - arm_xy[0]) * 1.85 + w * 0.5
    dy_c = (cube_xy[1] - arm_xy[1]) * 1.85 + h * 0.48
    dx_g = (goal_xy[0] - arm_xy[0]) * 1.85 + w * 0.5
    dy_g = (goal_xy[1] - arm_xy[1]) * 1.85 + h * 0.48

    draw.rounded_rectangle((dx_g - 38, dy_g - 32, dx_g + 38, dy_g + 32), radius=8, fill=(14, 72, 70), outline=(20, 184, 166), width=2)
    draw.rectangle((dx_c - 22, dy_c - 22, dx_c + 22, dy_c + 22), fill=cube_rgb, outline=(248, 250, 252), width=2)

    # Gripper fingers anchored at bottom edges of wrist camera
    jaw_offset = 18 + int(max(0.0, min(1.0, gripper)) * 42)
    draw.polygon([(w // 2 - jaw_offset - 22, h), (w // 2 - jaw_offset, h - 78), (w // 2 - jaw_offset + 10, h - 78), (w // 2 - jaw_offset - 6, h)], fill=(148, 163, 184))
    draw.polygon([(w // 2 + jaw_offset + 22, h), (w // 2 + jaw_offset, h - 78), (w // 2 + jaw_offset - 10, h - 78), (w // 2 + jaw_offset + 6, h)], fill=(148, 163, 184))
    draw.line((w // 2 - 8, h // 2, w // 2 + 8, h // 2), fill=(100, 116, 139), width=1)
    draw.line((w // 2, h // 2 - 8, w // 2, h // 2 + 8), fill=(100, 116, 139), width=1)
    return np.asarray(img, dtype=np.uint8)


def _encode_short_gop_mp4(path: Path, frames: list[np.ndarray], fps: int = 20) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(path), mode="w", options={"movflags": "+faststart"}) as container:
        stream = container.add_stream("libx264", rate=fps)
        stream.width = frames[0].shape[1]
        stream.height = frames[0].shape[0]
        stream.pix_fmt = "yuv420p"
        stream.options = {
            "profile": "baseline",
            "preset": "ultrafast",
            "crf": "24",
            "g": "10",
            "keyint_min": "10",
            "sc_threshold": "0",
            "bf": "0",
        }
        for arr in frames:
            vf = av.VideoFrame.from_ndarray(arr, format="rgb24")
            for pkt in stream.encode(vf):
                container.mux(pkt)
        for pkt in stream.encode():
            container.mux(pkt)


def _generate_episode(
    bundle_dir: Path,
    *,
    ep_idx: int,
    task_name: str,
    seed: int,
    success: bool,
    cube_rgb: tuple[int, int, int],
    goal_xy: tuple[float, float],
    cube_start: tuple[float, float],
    inject_seam_and_latency: bool,
    label_tag: str,
    fps: int = 20,
    n_steps: int = 64,
    exec_horizon: int = 8,
) -> dict[str, object]:
    ep_rel = f"episodes/ep_{ep_idx:04d}"
    ep_dir = bundle_dir / ep_rel
    ep_dir.mkdir(parents=True, exist_ok=True)

    rng = np.random.default_rng(seed + (1000 if inject_seam_and_latency else 0))
    arm_x, arm_y = 160.0, 196.0
    cube_x, cube_y = cube_start
    gx, gy = goal_xy

    states: list[list[float]] = []
    actions: list[list[float]] = []
    rewards: list[float] = []
    dones: list[bool] = []
    rtts: list[float] = []
    infer_ms_list: list[float] = []
    server_ms_list: list[float] = []
    chunks_out: list[dict[str, object]] = []
    front_frames: list[np.ndarray] = []
    wrist_frames: list[np.ndarray] = []

    for t in range(n_steps):
        phase = t / max(1, n_steps - 1)
        if phase < 0.35:
            u = phase / 0.35
            tgt_x = 160.0 + (cube_start[0] - 160.0) * u
            tgt_y = 196.0 + (cube_start[1] - 196.0) * u
            grip = 0.85
        elif phase < 0.48:
            tgt_x, tgt_y = cube_start
            grip = 0.85 - ((phase - 0.35) / 0.13) * 0.72
        else:
            u = (phase - 0.48) / 0.52
            if success:
                tgt_x = cube_start[0] + (gx - cube_start[0]) * u
                tgt_y = cube_start[1] + (gy - cube_start[1]) * u
                grip = 0.12 if u < 0.88 else 0.75
            else:
                # Candidate diverges at replanning boundary and veers away from goal pad!
                drift_x = (46.0 if inject_seam_and_latency else 32.0) * (u ** 1.2)
                drift_y = -28.0 * math.sin(u * math.pi)
                tgt_x = cube_start[0] + (gx - cube_start[0]) * u * 0.35 + drift_x
                tgt_y = cube_start[1] + (gy - cube_start[1]) * u * 0.30 + drift_y
                grip = 0.72 if u > 0.2 else 0.18

        seam_kick = 0.0
        if inject_seam_and_latency and t in (24, 32, 40):
            seam_kick = 0.42 if t == 32 else 0.24

        arm_x = float(np.clip(tgt_x + rng.normal(0.0, 0.7) + seam_kick * 28.0, 32.0, 288.0))
        arm_y = float(np.clip(tgt_y + rng.normal(0.0, 0.7) - seam_kick * 14.0, 32.0, 218.0))

        # Cube moves with gripper once grasped on successful trials
        if phase >= 0.46 and grip < 0.35 and math.hypot(arm_x - cube_x, arm_y - cube_y) < 22.0:
            cube_x = arm_x
            cube_y = arm_y

        j0 = (arm_x - 160.0) / 130.0
        j1 = (196.0 - arm_y) / 150.0
        j2 = 0.45 * math.sin(phase * math.pi) + seam_kick
        j3 = -0.30 * j1
        j4 = 0.15 * math.cos(phase * math.pi)
        j5 = float(np.clip(grip, 0.0, 1.0))

        state_vec = [round(v, 4) for v in (j0, j1, j2, j3, j4, j5)]
        act_vec = [
            round(float(np.clip(state_vec[k] + (0.04 if k < 3 else 0.0) + (seam_kick if k == 2 else 0.0), -1.0, 1.0)), 4)
            for k in range(6)
        ]
        states.append(state_vec)
        actions.append(act_vec)

        dist = math.hypot(cube_x - gx, cube_y - gy)
        rew = 1.0 if (success and dist < 24.0) else round(max(0.0, 1.0 - dist / 180.0) * 0.4, 3)
        rewards.append(rew)
        dones.append(t == n_steps - 1)

        if inject_seam_and_latency and t in (24, 32):
            inf = 118.4 if t == 32 else 96.2
            srv = inf + 6.5
            rtt = srv + 19.8
        else:
            inf = float(14.5 + rng.uniform(0.0, 4.5))
            srv = inf + 1.8
            rtt = srv + float(rng.uniform(1.5, 4.0))
        infer_ms_list.append(round(inf, 2))
        server_ms_list.append(round(srv, 2))
        rtts.append(round(rtt, 2))

        front_frames.append(_render_front_frame((arm_x, arm_y), (cube_x, cube_y), goal_xy, grip, cube_rgb, t, label_tag))
        wrist_frames.append(_render_wrist_frame((arm_x, arm_y), (cube_x, cube_y), goal_xy, grip, cube_rgb))

    # Build [H=16, A=6] Action Chunk Whiskers at every replanning step!
    horizon = 16
    for t in range(0, n_steps, exec_horizon):
        mat: list[list[float]] = []
        for k in range(horizon):
            src_idx = min(n_steps - 1, t + k)
            row = list(actions[src_idx])
            if inject_seam_and_latency and t in (12, 24, 36):
                # Smoothly growing open-loop drift across chunk horizon -> sharp replanning seam snap at next chunk!
                ramp = (k / float(horizon - 1))
                row[2] = round(float(np.clip(row[2] - 0.58 * ramp, -1.0, 1.0)), 4)
                row[0] = round(float(np.clip(row[0] + 0.36 * ramp, -1.0, 1.0)), 4)
            mat.append(row)
        chunks_out.append(
            {
                "step_index": t,
                "timestamp_s": round(t / fps, 4),
                "executed_steps": exec_horizon,
                "chunk": mat,
            }
        )

    _encode_short_gop_mp4(ep_dir / "front.mp4", front_frames, fps=fps)
    _encode_short_gop_mp4(ep_dir / "wrist.mp4", wrist_frames, fps=fps)

    pq.write_table(
        pa.table(
            {
                "step_index": list(range(n_steps)),
                "timestamp_s": [round(i / fps, 4) for i in range(n_steps)],
                "state": states,
                "action": actions,
                "reward": rewards,
                "done": dones,
                "total_rtt_ms": rtts,
                "policy_infer_ms": infer_ms_list,
                "server_infer_ms": server_ms_list,
            }
        ),
        ep_dir / "steps.parquet",
    )
    (ep_dir / "chunks.jsonl").write_text(
        "\n".join(json.dumps(c) for c in chunks_out) + "\n",
        encoding="utf-8",
    )

    return {
        "dir": ep_rel,
        "task_name": task_name,
        "episode_index": ep_idx,
        "seed": seed,
        "prompt": f"move the {'red cube' if task_name == 'slide_red_cube' else 'blue block'} onto the teal goal pad",
        "success": success,
        "total_reward": round(sum(rewards), 3),
        "max_reward": round(max(rewards), 3),
        "num_steps": n_steps,
        "fps": float(fps),
        "action_dim": 6,
        "state_dim": 6,
        "cameras": {"front": "front.mp4", "wrist": "wrist.mp4"},
        "has_chunks": True,
        "has_latency": True,
    }


def generate_builtin_demo(root: Path, *, force: bool = False) -> DemoWorkspacePaths:
    """Synthesize a realistic 6-episode dual-camera Tier-1 `.vlarux` demo workspace in ~1s (zero external files)."""
    run_a = root / "baseline.vlarux"
    run_b = root / "candidate.vlarux"
    ckpt_a = root / "ckpt_baseline"
    ckpt_b = root / "ckpt_candidate"
    marker = root / ".demo_v1_ready"

    sf_name = "policy_preprocessor_step_0_normalizer_processor.safetensors"

    def _ep_files_ok(bundle_dir: Path, idx: int) -> bool:
        ep_dir = bundle_dir / "episodes" / f"ep_{idx:04d}"
        front = ep_dir / "front.mp4"
        wrist = ep_dir / "wrist.mp4"
        return (
            (ep_dir / "steps.parquet").is_file()
            and (ep_dir / "chunks.jsonl").is_file()
            and front.is_file()
            and front.stat().st_size > 256
            and wrist.is_file()
            and wrist.stat().st_size > 256
        )

    def _cache_complete() -> bool:
        if not (
            marker.is_file()
            and (run_a / "vlarux_manifest.json").is_file()
            and (run_b / "vlarux_manifest.json").is_file()
            and (ckpt_a / "config.json").is_file()
            and (ckpt_a / "policy_preprocessor.json").is_file()
            and (ckpt_a / sf_name).is_file()
            and (ckpt_b / "config.json").is_file()
            and (ckpt_b / "policy_preprocessor.json").is_file()
            and (ckpt_b / sf_name).is_file()
        ):
            return False
        return all(_ep_files_ok(run_a, i) and _ep_files_ok(run_b, i) for i in range(6))

    if not force and _cache_complete():
        return DemoWorkspacePaths(root=root, run_a=run_a, run_b=run_b, ckpt_a=ckpt_a, ckpt_b=ckpt_b)

    root.mkdir(parents=True, exist_ok=True)
    stage_root = root / f".stage_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    stage_root.mkdir(parents=True, exist_ok=True)
    st_run_a = stage_root / "baseline.vlarux"
    st_run_b = stage_root / "candidate.vlarux"
    st_ckpt_a = stage_root / "ckpt_baseline"
    st_ckpt_b = stage_root / "ckpt_candidate"

    try:
        _write_demo_checkpoint(
            st_ckpt_a,
            chunk_size=16,
            n_action_steps=8,
            action_mean=[0.02, 0.10, 0.15, -0.05, 0.01, 0.45],
            action_std=[0.35, 0.30, 0.25, 0.20, 0.15, 0.35],
        )
        _write_demo_checkpoint(
            st_ckpt_b,
            chunk_size=16,
            n_action_steps=16,  # Triggers open-loop chunk trap warning!
            action_mean=[0.04, 0.12, 0.98, -0.05, 0.01, 0.45],  # 3.32σ mean drift on elbow!
            action_std=[0.35, 0.44, 0.25, 0.20, 0.15, 0.35],  # 1.47x scale drift on shoulder_lift!
        )

        specs = [
            # 4 slide_red_cube episodes: Baseline 4/4 -> Candidate 1/4 (3 PASS->FAIL regressions!)
            ("slide_red_cube", 0, 101, True, False, (220, 58, 58), (242.0, 72.0), (110.0, 134.0)),
            ("slide_red_cube", 1, 102, True, False, (220, 58, 58), (248.0, 82.0), (96.0, 122.0)),
            ("slide_red_cube", 2, 103, True, False, (220, 58, 58), (236.0, 68.0), (124.0, 140.0)),
            ("slide_red_cube", 3, 104, True, True, (220, 58, 58), (240.0, 76.0), (114.0, 128.0)),
            # 2 align_blue_block episodes: Baseline 1/2 -> Candidate 2/2 (1 FAIL->PASS improvement!)
            ("align_blue_block", 0, 201, False, True, (59, 130, 246), (82.0, 72.0), (206.0, 132.0)),
            ("align_blue_block", 1, 202, True, True, (59, 130, 246), (86.0, 78.0), (196.0, 138.0)),
        ]

        eps_a: list[dict[str, object]] = []
        eps_b: list[dict[str, object]] = []
        for task_name, _task_ep, seed, succ_a, succ_b, rgb, goal_xy, start_xy in specs:
            eps_a.append(
                _generate_episode(
                    st_run_a,
                    ep_idx=len(eps_a),
                    task_name=task_name,
                    seed=seed,
                    success=succ_a,
                    cube_rgb=rgb,
                    goal_xy=goal_xy,
                    cube_start=start_xy,
                    inject_seam_and_latency=False,
                    label_tag="RUN A",
                    exec_horizon=8,
                )
            )
            eps_b.append(
                _generate_episode(
                    st_run_b,
                    ep_idx=len(eps_b),
                    task_name=task_name,
                    seed=seed,
                    success=succ_b,
                    cube_rgb=rgb,
                    goal_xy=goal_xy,
                    cube_start=start_xy,
                    inject_seam_and_latency=(succ_a and not succ_b),
                    label_tag="RUN B",
                    exec_horizon=12 if (succ_a and not succ_b) else 8,
                )
            )

        for bundle_dir, eps, producer_tag in (
            (st_run_a, eps_a, "vlarux-demo-baseline"),
            (st_run_b, eps_b, "vlarux-demo-candidate"),
        ):
            (bundle_dir / "vlarux_manifest.json").write_text(
                json.dumps(
                    {
                        "schema_version": "1.0",
                        "producer": producer_tag,
                        "codec": "openpi_ws",
                        "fps": 20.0,
                        "control_hz": 20.0,
                        "action_names": ACTION_NAMES,
                        "state_names": ACTION_NAMES,
                        "episodes": eps,
                    },
                    indent=2,
                    allow_nan=False,
                ),
                encoding="utf-8",
            )

        # Swap staged subdirs cleanly after removing readiness marker so concurrent/partial reads never see torn state
        marker.unlink(missing_ok=True)
        for src_dir, dst_dir in (
            (st_ckpt_a, ckpt_a),
            (st_ckpt_b, ckpt_b),
            (st_run_a, run_a),
            (st_run_b, run_b),
        ):
            if dst_dir.exists():
                shutil.rmtree(dst_dir, ignore_errors=True)
            shutil.move(str(src_dir), str(dst_dir))
        marker.write_text("ok\n", encoding="utf-8")
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)

    return DemoWorkspacePaths(root=root, run_a=run_a, run_b=run_b, ckpt_a=ckpt_a, ckpt_b=ckpt_b)
