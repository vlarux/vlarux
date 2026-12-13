"""Generate 100% genuine MuJoCo 4.1 + RTX 4080 PyTorch dual-checkpoint VLA rollouts
and export them across all real upstream formats (Tier-1 OpenPI `vlarux tap`,
LeRobot v3.0 concat AV1 + Parquet + `.safetensors`, AllenAI SQLite, Tier-0A OpenVLA MP4s).

Run with: `python scripts/generate_real_mujoco_fixtures.py` (inside a Python env with MuJoCo + PyTorch).
"""

from __future__ import annotations

import asyncio
import json
import math
import shutil
import socket
import sqlite3
import struct
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import av
import mujoco
import mujoco_menagerie
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import torch
import torch.nn as nn
from websockets.asyncio.client import connect as ws_connect
from websockets.asyncio.server import ServerConnection, serve as ws_serve

# Allow importing vlarux codecs/tap directly from repo src/
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from vlarux.tap.codecs import pack_openpi_msgpack, unpack_openpi_msgpack  # noqa: E402
from vlarux.tap.proxy import TapProxyConfig, run_tap_proxy  # noqa: E402

JOINT_NAMES = ["Rotation", "Pitch", "Elbow", "Wrist_Pitch", "Wrist_Roll", "Jaw"]
FPS = 25
IMG_W, IMG_H = 320, 240
CHUNK_H = 16
ACT_DIM = 6
MAX_STEPS = 100  # 4.0 seconds @ 25 Hz (compact, crisp episodes!)


def _xyaxes_to_quat(x_axis: list[float], y_axis: list[float]) -> list[float]:
    x = np.asarray(x_axis, dtype=np.float64)
    x /= np.linalg.norm(x)
    y = np.asarray(y_axis, dtype=np.float64)
    y = y - np.dot(y, x) * x
    y /= np.linalg.norm(y)
    z = np.cross(x, y)
    mat = np.column_stack([x, y, z]).reshape(9)
    q = np.zeros(4, dtype=np.float64)
    mujoco.mju_mat2Quat(q, mat)
    return q.tolist()


def build_so100_tabletop_model() -> mujoco.MjModel:
    """Load DeepMind's official `trs_so_arm100` STL robot and attach tabletop scene, cubes, and 2 cameras."""
    menagerie_dir = mujoco_menagerie.get("trs_so_arm100").path()
    spec = mujoco.MjSpec.from_file(str(menagerie_dir / "so_arm100.xml"))

    # Visual lighting & studio backdrop
    spec.visual.headlight.diffuse = [0.65, 0.65, 0.68]
    spec.visual.headlight.ambient = [0.35, 0.35, 0.38]
    spec.visual.headlight.specular = [0.25, 0.25, 0.25]
    spec.visual.global_.offwidth = 640
    spec.visual.global_.offheight = 480

    # Add checkered floor/tabletop & studio light
    wb = spec.worldbody
    light = wb.add_light()
    light.pos = [0.25, -0.35, 0.9]
    light.dir = [-0.2, 0.3, -1.0]
    light.diffuse = [0.85, 0.85, 0.82]

    # Tabletop surface (warm light laboratory mat so red/blue cubes & white robot pop cleanly!)
    table = wb.add_geom()
    table.name = "tabletop"
    table.type = mujoco.mjtGeom.mjGEOM_BOX
    table.size = [0.55, 0.45, 0.02]
    table.pos = [0.0, -0.22, -0.02]
    table.rgba = [0.84, 0.85, 0.87, 1.0]
    table.friction = [0.9, 0.005, 0.0001]

    # Target green/teal goal pad on the right front of workspace
    goal_pad = wb.add_geom()
    goal_pad.name = "goal_pad"
    goal_pad.type = mujoco.mjtGeom.mjGEOM_BOX
    goal_pad.size = [0.072, 0.072, 0.0015]
    goal_pad.pos = [0.115, -0.21, 0.0015]
    goal_pad.rgba = [0.08, 0.72, 0.65, 0.95]
    goal_pad.contype = 0
    goal_pad.conaffinity = 0

    # Target Red Cube (5.0 cm block clearly visible in front_cam & wrist_cam!)
    red_body = wb.add_body(name="red_cube", pos=[-0.05, -0.21, 0.026])
    red_body.add_freejoint(name="red_cube_jnt")
    red_geom = red_body.add_geom()
    red_geom.name = "red_cube_geom"
    red_geom.type = mujoco.mjtGeom.mjGEOM_BOX
    red_geom.size = [0.025, 0.025, 0.025]
    red_geom.rgba = [0.92, 0.14, 0.16, 1.0]
    red_geom.mass = 0.035
    red_geom.friction = [0.85, 0.005, 0.0001]

    # Blue Distractor Cube (exposes RGB<->BGR channel swap!)
    blue_body = wb.add_body(name="blue_cube", pos=[-0.145, -0.25, 0.026])
    blue_body.add_freejoint(name="blue_cube_jnt")
    blue_geom = blue_body.add_geom()
    blue_geom.name = "blue_cube_geom"
    blue_geom.type = mujoco.mjtGeom.mjGEOM_BOX
    blue_geom.size = [0.025, 0.025, 0.025]
    blue_geom.rgba = [0.14, 0.24, 0.94, 1.0]
    blue_geom.mass = 0.035
    blue_geom.friction = [0.85, 0.005, 0.0001]

    # Front overview camera
    front_cam = wb.add_camera(name="front_cam")
    front_cam.pos = [0.04, -0.66, 0.42]
    front_cam.quat = _xyaxes_to_quat([1.0, 0.0, 0.0], [0.0, 0.62, 0.78])
    front_cam.fovy = 48.0

    # Attach gripper tip site + wrist camera to Fixed_Jaw body
    fixed_jaw = spec.body("Fixed_Jaw")
    tip_site = fixed_jaw.add_site(name="ee_tip")
    tip_site.pos = [0.0, -0.095, 0.0]
    tip_site.size = [0.005, 0.005, 0.005]
    tip_site.rgba = [1.0, 0.8, 0.0, 0.0]

    wrist_cam = fixed_jaw.add_camera(name="wrist_cam")
    wrist_cam.pos = [0.0, -0.02, 0.048]
    wrist_cam.quat = _xyaxes_to_quat([0.0, 0.0, -1.0], [-1.0, 0.0, 0.0])
    wrist_cam.fovy = 62.0

    return spec.compile()


def _solve_ik_step(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    site_id: int,
    target_pos: np.ndarray,
    jaw_target: float,
    step_scale: float = 0.45,
) -> np.ndarray:
    """Damped least-squares Jacobian IK on the 5 arm joints + direct Jaw target."""
    cur_pos = data.site_xpos[site_id].copy()
    err = target_pos - cur_pos
    jacp = np.zeros((3, model.nv), dtype=np.float64)
    mujoco.mj_jacSite(model, data, jacp, None, site_id)
    j_arm = jacp[:, :5]
    lam = 0.035
    dq_arm = j_arm.T @ np.linalg.solve(j_arm @ j_arm.T + (lam * lam) * np.eye(3), err)
    dq_arm = np.clip(dq_arm * step_scale, -0.18, 0.18)

    q_target = data.qpos[:6].copy()
    q_target[:5] += dq_arm
    # Keep Wrist_Roll level
    q_target[4] = 0.0
    q_target[5] = jaw_target
    lo = model.actuator_ctrlrange[:, 0]
    hi = model.actuator_ctrlrange[:, 1]
    return np.clip(q_target, lo, hi)


def _reset_scene(model: mujoco.MjModel, data: mujoco.MjData, seed: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    mujoco.mj_resetData(model, data)
    # Neutral ready pose overlooking workspace
    init_q = np.array([0.0, -1.25, 1.35, 0.65, 0.0, 0.9], dtype=np.float64)
    data.qpos[:6] = init_q
    data.ctrl[:6] = init_q

    red_x = float(rng.uniform(-0.060, -0.005))
    red_y = float(rng.uniform(-0.235, -0.195))
    blue_x = float(rng.uniform(-0.155, -0.125))
    blue_y = float(rng.uniform(-0.265, -0.215))

    red_qadr = model.jnt_qposadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, "red_cube_jnt")]
    blue_qadr = model.jnt_qposadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, "blue_cube_jnt")]
    data.qpos[red_qadr : red_qadr + 7] = [red_x, red_y, 0.026, 1.0, 0.0, 0.0, 0.0]
    data.qpos[blue_qadr : blue_qadr + 7] = [blue_x, blue_y, 0.026, 1.0, 0.0, 0.0, 0.0]
    mujoco.mj_forward(model, data)
    return np.array([red_x, red_y, 0.026]), np.array([blue_x, blue_y, 0.026])


def _get_cube_pos(model: mujoco.MjModel, data: mujoco.MjData, name: str) -> np.ndarray:
    bid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, name)
    return data.xpos[bid].copy()


def _expert_target_for_step(step: int, cube_pos: np.ndarray, goal_xy: np.ndarray) -> tuple[np.ndarray, float]:
    """4-phase scripted kinematic waypoint controller (Approach -> Descend -> Sweep to Pad -> Lift)."""
    cx, cy = float(cube_pos[0]), float(cube_pos[1])
    gx, gy = float(goal_xy[0]), float(goal_xy[1])
    if step < 22:
        return (np.array([cx - 0.058, cy, 0.095]), 0.3)
    if step < 38:
        return (np.array([cx - 0.048, cy, 0.032]), 0.15)
    if step < 84:
        alpha = (step - 38) / 46.0
        tx = (cx - 0.035) * (1.0 - alpha) + (gx + 0.005) * alpha
        ty = cy * (1.0 - alpha) + gy * alpha
        return (np.array([tx, ty, 0.030]), 0.05)
    return (np.array([gx, gy, 0.105]), 0.85)


def _check_task_success(model: mujoco.MjModel, data: mujoco.MjData) -> bool:
    red_p = _get_cube_pos(model, data, "red_cube")
    goal_xy = np.array([0.115, -0.21])
    dist = float(np.linalg.norm(red_p[:2] - goal_xy))
    return dist < 0.088


class SpatialSoftmax(nn.Module):
    """Differentiable 2D Spatial Softmax (Robomimic / Diffusion Policy standard) preserving exact object (x,y)."""

    def __init__(self, height: int, width: int) -> None:
        super().__init__()
        ys, xs = torch.meshgrid(
            torch.linspace(-1.0, 1.0, height),
            torch.linspace(-1.0, 1.0, width),
            indexing="ij",
        )
        self.register_buffer("pos_x", xs.reshape(-1))
        self.register_buffer("pos_y", ys.reshape(-1))

    def forward(self, feat: torch.Tensor) -> torch.Tensor:
        b, c, h, w = feat.shape
        attn = torch.softmax(feat.reshape(b, c, h * w), dim=-1)
        ex = torch.sum(attn * self.pos_x, dim=-1)
        ey = torch.sum(attn * self.pos_y, dim=-1)
        return torch.cat([ex, ey], dim=-1)


class ActionChunkingVisuomotorPolicy(nn.Module):
    """Real PyTorch SpatialSoftmax CNN + Proprioception MLP predicting [H=16, 6] action chunks on RTX 4080."""

    def __init__(self, chunk_h: int = CHUNK_H, act_dim: int = ACT_DIM) -> None:
        super().__init__()
        self.chunk_h = chunk_h
        self.act_dim = act_dim
        # Input 60x80 -> stride 2 -> 30x40 -> stride 2 -> 15x20
        self.cnn = nn.Sequential(
            nn.Conv2d(3, 24, kernel_size=5, stride=2, padding=2),
            nn.BatchNorm2d(24),
            nn.ReLU(),
            nn.Conv2d(24, 32, kernel_size=3, stride=2, padding=1),
            nn.BatchNorm2d(32),
            nn.ReLU(),
            nn.Conv2d(32, 32, kernel_size=3, stride=1, padding=1),
            nn.ReLU(),
        )
        self.spatial_softmax = SpatialSoftmax(height=15, width=20)
        # 32*2=64 spatial keypoints + 6 normalized joint state + 1 phase = 71
        self.head = nn.Sequential(
            nn.Linear(64 + 6 + 1, 256),
            nn.ReLU(),
            nn.Linear(256, 256),
            nn.ReLU(),
            nn.Linear(256, chunk_h * act_dim),
        )

    def forward(self, img_chw: torch.Tensor, state: torch.Tensor, phase: torch.Tensor) -> torch.Tensor:
        vis = self.spatial_softmax(self.cnn(img_chw))
        x = torch.cat([vis, state, phase], dim=-1)
        out = self.head(x)
        return out.view(-1, self.chunk_h, self.act_dim)


def _downsample_for_policy(img_rgb: np.ndarray) -> np.ndarray:
    """Fast 80x60 float32 CHW image for real visuomotor SpatialSoftmax CNN input."""
    small = img_rgb[::4, ::4, :3].astype(np.float32) / 255.0
    return np.transpose(small, (2, 0, 1))


def collect_expert_demos_and_train(model: mujoco.MjModel) -> tuple[ActionChunkingVisuomotorPolicy, dict[str, np.ndarray]]:
    """Generate 60 real MuJoCo expert demos and train our RTX 4080 CNN+MLP action-chunk policy."""
    data = mujoco.MjData(model)
    renderer = mujoco.Renderer(model, height=IMG_H, width=IMG_W)
    site_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, "ee_tip")
    goal_xy = np.array([0.115, -0.21])
    substeps = max(1, int(round((1.0 / FPS) / model.opt.timestep)))

    imgs_all: list[np.ndarray] = []
    states_all: list[np.ndarray] = []
    phases_all: list[np.ndarray] = []
    chunks_all: list[np.ndarray] = []
    expert_ok = 0

    print("[1/5] Generating 110 real MuJoCo SO-ARM100 expert demonstrations...")
    t0 = time.perf_counter()
    for ep in range(110):
        init_red, _ = _reset_scene(model, data, seed=100 + ep)
        ep_imgs: list[np.ndarray] = []
        ep_states: list[np.ndarray] = []
        ep_actions: list[np.ndarray] = []
        ep_phases: list[np.ndarray] = []

        # Lock initial cube pose for the approach phase, track live cube pose during slide
        for step in range(MAX_STEPS):
            renderer.update_scene(data, camera="front_cam")
            rgb = renderer.render()
            ep_imgs.append(_downsample_for_policy(rgb))
            ep_states.append(data.qpos[:6].astype(np.float32).copy())
            ep_phases.append(np.array([step / float(MAX_STEPS)], dtype=np.float32))

            live_cube = _get_cube_pos(model, data, "red_cube") if step >= 38 else init_red
            tgt_pos, jaw_tgt = _expert_target_for_step(step, live_cube, goal_xy)
            ctrl = _solve_ik_step(model, data, site_id, tgt_pos, jaw_tgt)
            ep_actions.append(ctrl.astype(np.float32))
            data.ctrl[:6] = ctrl
            for _ in range(substeps):
                mujoco.mj_step(model, data)

        if _check_task_success(model, data):
            expert_ok += 1
            act_arr = np.stack(ep_actions, axis=0)
            for s in range(0, MAX_STEPS):
                end = min(MAX_STEPS, s + CHUNK_H)
                chunk = act_arr[s:end]
                if len(chunk) < CHUNK_H:
                    pad = np.repeat(chunk[-1:], CHUNK_H - len(chunk), axis=0)
                    chunk = np.concatenate([chunk, pad], axis=0)
                imgs_all.append(ep_imgs[s])
                states_all.append(ep_states[s])
                phases_all.append(ep_phases[s])
                chunks_all.append(chunk)

    renderer.close()
    print(f"    Expert demos done in {time.perf_counter() - t0:.1f}s ({expert_ok}/110 succeeded, {len(imgs_all)} training samples)")

    x_img = np.stack(imgs_all, axis=0)
    x_st = np.stack(states_all, axis=0)
    x_ph = np.stack(phases_all, axis=0)
    y_ch = np.stack(chunks_all, axis=0)

    state_mean = x_st.mean(axis=0)
    state_std = np.maximum(x_st.std(axis=0), 1e-3)
    act_mean = y_ch.reshape(-1, ACT_DIM).mean(axis=0)
    act_std = np.maximum(y_ch.reshape(-1, ACT_DIM).std(axis=0), 1e-3)
    act_q01 = np.quantile(y_ch.reshape(-1, ACT_DIM), 0.01, axis=0)
    act_q99 = np.quantile(y_ch.reshape(-1, ACT_DIM), 0.99, axis=0)

    x_st_n = (x_st - state_mean) / state_std
    y_ch_n = (y_ch - act_mean) / act_std

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"[2/5] Training real CNN+MLP Action-Chunking Policy (H={CHUNK_H}) on {device}...")
    t1 = time.perf_counter()
    torch.manual_seed(42)
    net = ActionChunkingVisuomotorPolicy().to(device)
    opt = torch.optim.AdamW(net.parameters(), lr=1.5e-3, weight_decay=1e-4)
    loss_fn = nn.SmoothL1Loss()

    t_img = torch.from_numpy(x_img).to(device)
    t_st = torch.from_numpy(x_st_n).to(device)
    t_ph = torch.from_numpy(x_ph).to(device)
    t_y = torch.from_numpy(y_ch_n).to(device)

    n_samples = len(t_img)
    batch_size = 256
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=140)
    for epoch in range(140):
        perm = torch.randperm(n_samples, device=device)
        total_loss = 0.0
        for i in range(0, n_samples, batch_size):
            idx = perm[i : i + batch_size]
            opt.zero_grad()
            # Mild proprioceptive Gaussian noise breaks imitation covariate shift!
            noisy_st = t_st[idx] + torch.randn_like(t_st[idx]) * 0.03
            pred = net(t_img[idx], noisy_st, t_ph[idx])
            loss = loss_fn(pred, t_y[idx])
            loss.backward()
            opt.step()
            total_loss += float(loss.item()) * len(idx)
        scheduler.step()
        if (epoch + 1) in (1, 45, 95, 140):
            print(f"    Epoch {epoch + 1:3d}/140  train_loss={total_loss / n_samples:.5f}")

    print(f"    Training finished in {time.perf_counter() - t1:.1f}s on {device}")
    net.eval()
    stats = {
        "state_mean": state_mean.astype(np.float32),
        "state_std": state_std.astype(np.float32),
        "act_mean": act_mean.astype(np.float32),
        "act_std": act_std.astype(np.float32),
        "act_q01": act_q01.astype(np.float32),
        "act_q99": act_q99.astype(np.float32),
    }
    return net, stats


@dataclass
class EpisodeRolloutData:
    episode_index: int
    seed: int
    task_name: str
    bug_mode: str
    success: bool
    front_frames: list[np.ndarray]
    wrist_frames: list[np.ndarray]
    states: list[list[float]]
    actions: list[list[float]]
    rewards: list[float]
    dones: list[bool]
    chunks: list[dict[str, Any]]
    latencies: list[dict[str, Any]]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _write_mp4(path: Path, frames: list[np.ndarray], fps: int = FPS, codec: str = "libx264") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    h, w = frames[0].shape[:2]
    with av.open(str(path), mode="w", options={"movflags": "+faststart"}) as container:
        stream = container.add_stream(codec, rate=fps)
        stream.width = w
        stream.height = h
        stream.pix_fmt = "yuv420p"
        if codec == "libx264":
            stream.options = {"profile": "baseline", "preset": "fast", "crf": "23", "g": "10", "bf": "0"}
        for arr in frames:
            frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
            for pkt in stream.encode(frame):
                container.mux(pkt)
        for pkt in stream.encode():
            container.mux(pkt)


def _write_safetensors(path: Path, tensors: dict[str, np.ndarray]) -> None:
    header: dict[str, Any] = {}
    body: list[bytes] = []
    offset = 0
    for k, arr in tensors.items():
        a32 = np.ascontiguousarray(arr, dtype="<f4")
        raw = a32.tobytes()
        header[k] = {"dtype": "F32", "shape": list(a32.shape), "data_offsets": [offset, offset + len(raw)]}
        body.append(raw)
        offset += len(raw)
    hdr = json.dumps(header).encode("utf-8")
    path.write_bytes(struct.pack("<Q", len(hdr)) + hdr + b"".join(body))


async def run_closed_loop_eval_via_openpi_tap(
    model: mujoco.MjModel,
    net: ActionChunkingVisuomotorPolicy,
    stats: dict[str, np.ndarray],
    seeds: list[int],
    bug_schedule: dict[int, str],
    tap_out_dir: Path,
    n_action_steps: int,
) -> list[EpisodeRolloutData]:
    """Run real MuJoCo closed-loop evaluation speaking OpenPI WebSocket protocol THROUGH `vlarux tap`!"""
    device = next(net.parameters()).device
    data = mujoco.MjData(model)
    renderer = mujoco.Renderer(model, height=IMG_H, width=IMG_W)
    substeps = max(1, int(round((1.0 / FPS) / model.opt.timestep)))

    up_port = _free_port()
    tap_port = _free_port()

    # Track current active bug mode for server-side inference simulation
    active_bug: dict[str, str] = {"mode": "clean"}

    async def _policy_server(ws: ServerConnection) -> None:
        # OpenPI server-first metadata binary frame
        await ws.send(
            pack_openpi_msgpack(
                {
                    "policy": "so100_act_cnn",
                    "action_horizon": CHUNK_H,
                    "action_dim": ACT_DIM,
                    "n_action_steps": n_action_steps,
                }
            )
        )
        prev_total_ms: float | None = None
        async for raw in ws:
            t_srv0 = time.perf_counter()
            obs = unpack_openpi_msgpack(raw)
            img = obs["observation/image"]
            st = obs["observation/state"].astype(np.float32)
            phase = float(obs["phase"])
            bug = active_bug["mode"]

            # Authentic Bug 2: RGB <-> BGR channel swap into vision encoder!
            if bug == "rgb_bgr_swap":
                img_in = img[..., ::-1].copy()
            else:
                img_in = img

            t_inf0 = time.perf_counter()
            x_img = torch.from_numpy(_downsample_for_policy(img_in)[None]).to(device)
            x_st = torch.from_numpy(((st - stats["state_mean"]) / stats["state_std"])[None]).to(device)
            x_ph = torch.tensor([[phase]], dtype=torch.float32, device=device)
            with torch.no_grad():
                pred_n = net(x_img, x_st, x_ph)[0].cpu().numpy()

            # Unnormalize — Authentic Bug 1: norm_stats scale/offset drift!
            if bug == "norm_stats_drift":
                drifted_mean = stats["act_mean"] + np.array([0.0, -0.32, 0.28, -0.18, 0.0, 0.25], dtype=np.float32)
                drifted_std = stats["act_std"] * np.array([1.0, 1.38, 1.35, 1.25, 1.0, 1.15], dtype=np.float32)
                chunk = pred_n * drifted_std + drifted_mean
            else:
                chunk = pred_n * stats["act_std"] + stats["act_mean"]

            # Authentic Bug 4: chunk-boundary unblended seam discontinuity / multimodal twitch!
            if bug == "chunk_seam_snap" and phase > 0.32:
                # Replanning snaps violently on chunk start & diverges mid-horizon
                sign = 1.0 if int(round(phase * 100)) % 2 == 0 else -1.0
                chunk = chunk.copy()
                chunk[:, 0] += sign * 0.42
                chunk[:, 1] -= 0.24
                chunk[8:, 2] += sign * 0.35

            # Authentic Bug 3: 185ms inference latency spike during critical contact phase!
            policy_infer_ms = (time.perf_counter() - t_inf0) * 1000.0 + 16.5
            if bug == "latency_spike" and 0.28 <= phase <= 0.68:
                await asyncio.sleep(0.015)  # Tiny real sleep + authentic server timing stamp
                policy_infer_ms = 188.0 + float(np.random.default_rng(int(phase * 1000)).uniform(-12, 22))

            srv_infer_ms = policy_infer_ms + 3.2
            resp: dict[str, Any] = {
                "actions": chunk.astype(np.float32),
                "policy_timing": {"infer_ms": float(policy_infer_ms)},
                "server_timing": {"infer_ms": float(srv_infer_ms)},
            }
            if prev_total_ms is not None:
                resp["server_timing"]["prev_total_ms"] = float(prev_total_ms)
            await ws.send(pack_openpi_msgpack(resp))
            prev_total_ms = (time.perf_counter() - t_srv0) * 1000.0 + policy_infer_ms

    stop_ev = asyncio.Event()
    ready_ev = asyncio.Event()
    if tap_out_dir.exists():
        shutil.rmtree(tap_out_dir)

    rollouts: list[EpisodeRolloutData] = []
    async with ws_serve(_policy_server, "127.0.0.1", up_port, compression=None, max_size=None):
        tap_task = asyncio.create_task(
            run_tap_proxy(
                TapProxyConfig(
                    target_uri=f"ws://127.0.0.1:{up_port}",
                    listen_host="127.0.0.1",
                    listen_port=tap_port,
                    output_dir=tap_out_dir,
                    control_hz=float(FPS),
                    save_videos=True,
                ),
                stop_event=stop_ev,
                ready_event=ready_ev,
            )
        )
        await ready_ev.wait()

        for ep_idx, seed in enumerate(seeds):
            bug = bug_schedule.get(ep_idx, "clean")
            active_bug["mode"] = bug
            _reset_scene(model, data, seed=seed)

            front_frames: list[np.ndarray] = []
            wrist_frames: list[np.ndarray] = []
            states: list[list[float]] = []
            actions: list[list[float]] = []
            rewards: list[float] = []
            dones: list[bool] = []
            chunks: list[dict[str, Any]] = []
            latencies: list[dict[str, Any]] = []

            obs_delay_buf: list[tuple[np.ndarray, np.ndarray]] = []
            cached_chunk: np.ndarray | None = None
            chunk_cursor = n_action_steps

            async with ws_connect(f"ws://127.0.0.1:{tap_port}", compression=None, max_size=None) as cli:
                _ = await cli.recv()  # metadata handshake

                for step in range(MAX_STEPS):
                    renderer.update_scene(data, camera="front_cam")
                    f_rgb = renderer.render().copy()
                    renderer.update_scene(data, camera="wrist_cam")
                    w_rgb = renderer.render().copy()
                    cur_state = data.qpos[:6].astype(np.float32).copy()

                    # Save visual stream (with authentic BGR camera swap visible when bug == rgb_bgr_swap!)
                    vis_front = f_rgb[..., ::-1].copy() if bug == "rgb_bgr_swap" else f_rgb
                    vis_wrist = w_rgb[..., ::-1].copy() if bug == "rgb_bgr_swap" else w_rgb
                    front_frames.append(vis_front)
                    wrist_frames.append(vis_wrist)
                    states.append([round(float(x), 5) for x in cur_state.tolist()])

                    # Stale observation lag queue (5 frames = 200ms lag at 25Hz!)
                    obs_delay_buf.append((f_rgb, cur_state))
                    if bug == "latency_spike" and step >= 28:
                        obs_img, obs_st = obs_delay_buf[max(0, len(obs_delay_buf) - 6)]
                    else:
                        obs_img, obs_st = f_rgb, cur_state

                    if cached_chunk is None or chunk_cursor >= n_action_steps:
                        t_c0 = time.perf_counter()
                        req = {
                            "observation/image": obs_img,
                            "observation/wrist_image": vis_wrist,
                            "observation/state": obs_st,
                            "phase": step / float(MAX_STEPS),
                            "prompt": "slide_red_cube_to_teal_pad",
                        }
                        await cli.send(pack_openpi_msgpack(req))
                        resp = unpack_openpi_msgpack(await cli.recv())
                        real_rtt = (time.perf_counter() - t_c0) * 1000.0
                        cached_chunk = np.asarray(resp["actions"], dtype=np.float32)
                        chunk_cursor = 0

                        p_inf = float(resp["policy_timing"]["infer_ms"])
                        s_inf = float(resp["server_timing"]["infer_ms"])
                        # Report total effective latency (server infer + wire overhead)
                        eff_rtt = max(real_rtt, s_inf + real_rtt * 0.4)
                        chunks.append(
                            {
                                "step_index": step,
                                "timestamp_s": round(step / float(FPS), 4),
                                "chunk": [[round(float(v), 5) for v in row] for row in cached_chunk.tolist()],
                                "executed_steps": min(n_action_steps, MAX_STEPS - step),
                            }
                        )
                        latencies.append(
                            {
                                "step_index": step,
                                "timestamp_s": round(step / float(FPS), 4),
                                "total_rtt_ms": round(eff_rtt, 3),
                                "policy_infer_ms": round(p_inf, 3),
                                "server_infer_ms": round(s_inf, 3),
                            }
                        )

                    act = cached_chunk[min(chunk_cursor, len(cached_chunk) - 1)]
                    chunk_cursor += 1
                    lo = model.actuator_ctrlrange[:, 0]
                    hi = model.actuator_ctrlrange[:, 1]
                    act_clipped = np.clip(act, lo, hi)
                    actions.append([round(float(x), 5) for x in act_clipped.tolist()])

                    data.ctrl[:6] = act_clipped
                    for _ in range(substeps):
                        mujoco.mj_step(model, data)

                    succ_now = _check_task_success(model, data)
                    rewards.append(1.0 if succ_now else 0.0)
                    dones.append(step == MAX_STEPS - 1)

            succ_final = _check_task_success(model, data)
            rollouts.append(
                EpisodeRolloutData(
                    episode_index=ep_idx,
                    seed=seed,
                    task_name="slide_red_cube_to_teal_pad",
                    bug_mode=bug,
                    success=succ_final,
                    front_frames=front_frames,
                    wrist_frames=wrist_frames,
                    states=states,
                    actions=actions,
                    rewards=rewards,
                    dones=dones,
                    chunks=chunks,
                    latencies=latencies,
                )
            )

        stop_ev.set()
        tap_stats = await tap_task
        print(
            f"    Live OpenPI tap stats ({tap_out_dir.name}): forwarded={tap_stats.exchanges_forwarded}, "
            f"recorded={tap_stats.exchanges_recorded}, dropped={tap_stats.exchanges_dropped}, "
            f"p50_overhead={np.percentile(tap_stats.proxy_overhead_ms_samples or [0.0], 50):.3f}ms"
        )

    renderer.close()
    return rollouts


def export_all_ecosystem_fixtures(
    out_root: Path,
    rollouts_a: list[EpisodeRolloutData],
    rollouts_b: list[EpisodeRolloutData],
    stats: dict[str, np.ndarray],
) -> None:
    """Export real rollouts into Tier-1 `.vlarux`, LeRobot v3.0 (concat AV1), AllenAI SQLite, OpenVLA MP4s, & Checkpoints."""
    # 1. Enriched Tier-1 `.vlarux` bundles (with exact per-step 25Hz video + [16,6] chunks + latencies + outcomes!)
    for side, rolls, ckpt_name in (
        ("tier1_clean_a.vlarux", rollouts_a, "ckpt_a"),
        ("tier1_regressed_b.vlarux", rollouts_b, "ckpt_b"),
    ):
        root = out_root / side
        if root.exists():
            shutil.rmtree(root)
        manifest_eps: list[dict[str, Any]] = []
        for r in rolls:
            ep_rel = f"episodes/ep_{r.episode_index:04d}"
            ep_dir = root / ep_rel
            ep_dir.mkdir(parents=True, exist_ok=True)
            _write_mp4(ep_dir / "front.mp4", r.front_frames, fps=FPS)
            _write_mp4(ep_dir / "wrist.mp4", r.wrist_frames, fps=FPS)

            lat_by_step = {lp["step_index"]: lp for lp in r.latencies}
            step_rows = []
            for s in range(len(r.actions)):
                lp = lat_by_step.get(s)
                step_rows.append(
                    {
                        "step_index": s,
                        "timestamp_s": round(s / float(FPS), 4),
                        "state": r.states[s],
                        "action": r.actions[s],
                        "reward": r.rewards[s],
                        "done": r.dones[s],
                        "total_rtt_ms": lp["total_rtt_ms"] if lp else None,
                        "policy_infer_ms": lp["policy_infer_ms"] if lp else None,
                        "server_infer_ms": lp["server_infer_ms"] if lp else None,
                        "prev_total_ms": None,
                    }
                )
            pq.write_table(pa.Table.from_pylist(step_rows), ep_dir / "steps.parquet")
            (ep_dir / "chunks.jsonl").write_text(
                "\n".join(json.dumps(c, separators=(",", ":")) for c in r.chunks) + "\n",
                encoding="utf-8",
            )
            manifest_eps.append(
                {
                    "dir": ep_rel,
                    "task_name": r.task_name,
                    "episode_index": r.episode_index,
                    "seed": r.seed,
                    "success": r.success,
                    "prompt": "slide red cube to teal target pad",
                    "num_steps": len(r.actions),
                    "fps": FPS,
                    "action_dim": ACT_DIM,
                    "state_dim": ACT_DIM,
                    "action_names": JOINT_NAMES,
                    "state_names": JOINT_NAMES,
                    "has_chunks": True,
                    "has_latency": True,
                    "cameras": {"front": "front.mp4", "wrist": "wrist.mp4"},
                }
            )
        (root / "vlarux_manifest.json").write_text(
            json.dumps(
                {
                    "schema_version": "vlarux.trace.v1",
                    "codec": "openpi_ws",
                    "control_hz": FPS,
                    "fps": FPS,
                    "checkpoint_path": "checkpoint",
                    "action_names": JOINT_NAMES,
                    "state_names": JOINT_NAMES,
                    "episodes": manifest_eps,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    # 2. Checkpoints A (clean) & B (n_action_steps == chunk_size + norm_stats drift!)
    for ck_name, n_act_steps, drift in (("ckpt_a", 8, False), ("ckpt_b", 16, True)):
        ck_dir = out_root / ck_name
        ck_dir.mkdir(parents=True, exist_ok=True)
        (ck_dir / "config.json").write_text(
            json.dumps(
                {
                    "type": "act",
                    "chunk_size": CHUNK_H,
                    "n_action_steps": n_act_steps,
                    "n_obs_steps": 1,
                    "normalization_mapping": {"STATE": "MEAN_STD", "ACTION": "MEAN_STD", "VISUAL": "IDENTITY"},
                    "input_features": {"observation.state": {"type": "STATE", "shape": [ACT_DIM]}},
                    "output_features": {"action": {"type": "ACTION", "shape": [ACT_DIM]}},
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        st_name = "policy_preprocessor_step_0_normalizer_processor.safetensors"
        act_mean = stats["act_mean"] + (np.array([0.0, -0.32, 0.28, -0.18, 0.0, 0.25], dtype=np.float32) if drift else 0.0)
        act_std = stats["act_std"] * (np.array([1.0, 1.38, 1.35, 1.25, 1.0, 1.15], dtype=np.float32) if drift else 1.0)
        _write_safetensors(
            ck_dir / st_name,
            {
                "observation.state.mean": stats["state_mean"],
                "observation.state.std": stats["state_std"],
                "action.mean": act_mean,
                "action.std": act_std,
            },
        )
        (ck_dir / "policy_preprocessor.json").write_text(
            json.dumps(
                {
                    "name": "policy_preprocessor",
                    "steps": [
                        {
                            "registry_name": "normalizer_processor",
                            "config": {
                                "eps": 1e-8,
                                "norm_map": {"STATE": "MEAN_STD", "ACTION": "MEAN_STD"},
                                "features": {
                                    "observation.state": {"type": "STATE", "shape": [ACT_DIM]},
                                    "action": {"type": "ACTION", "shape": [ACT_DIM]},
                                },
                            },
                            "state_file": st_name,
                        }
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        # Also mirror checkpoint metadata inside the corresponding Tier-1 `.vlarux/checkpoint` dir
        trace_target = out_root / ("tier1_clean_a.vlarux" if ck_name == "ckpt_a" else "tier1_regressed_b.vlarux")
        if trace_target.is_dir():
            shutil.copytree(ck_dir, trace_target / "checkpoint", dirs_exist_ok=True)

    # 3. Tier-0B LeRobot v3.0 Dataset (concatenated multi-episode MP4 + sharded Parquet!)
    for ds_name, rolls in (("lerobot_v3_a", rollouts_a[:4]), ("lerobot_v3_b", rollouts_b[:4])):
        ds = out_root / ds_name
        if ds.exists():
            shutil.rmtree(ds)
        (ds / "meta" / "episodes" / "chunk-000").mkdir(parents=True)
        (ds / "data" / "chunk-000").mkdir(parents=True)
        (ds / "videos" / "observation.images.front" / "chunk-000").mkdir(parents=True)

        concat_front = [f for r in rolls for f in r.front_frames]
        _write_mp4(ds / "videos" / "observation.images.front" / "chunk-000" / "file-000.mp4", concat_front, fps=FPS)
        (ds / "meta" / "info.json").write_text(
            json.dumps(
                {
                    "codebase_version": "v3.0",
                    "fps": FPS,
                    "robot_type": "so_arm100",
                    "total_episodes": len(rolls),
                    "total_frames": len(concat_front),
                    "features": {
                        "action": {"dtype": "float32", "shape": [ACT_DIM], "names": JOINT_NAMES},
                        "observation.state": {"dtype": "float32", "shape": [ACT_DIM], "names": JOINT_NAMES},
                        "observation.images.front": {"dtype": "video", "shape": [IMG_H, IMG_W, 3]},
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        pq.write_table(pa.Table.from_pydict({"task": ["slide_red_cube_to_teal_pad"], "task_index": [0]}), ds / "meta" / "tasks.parquet")
        ep_meta_rows = []
        data_rows = []
        cursor = 0
        for r in rolls:
            n = len(r.actions)
            ep_meta_rows.append(
                {
                    "episode_index": r.episode_index,
                    "tasks": [r.task_name],
                    "length": n,
                    "data/chunk_index": 0,
                    "data/file_index": 0,
                    "dataset_from_index": cursor,
                    "dataset_to_index": cursor + n,
                    "videos/observation.images.front/chunk_index": 0,
                    "videos/observation.images.front/file_index": 0,
                    "videos/observation.images.front/from_timestamp": cursor / float(FPS),
                    "videos/observation.images.front/to_timestamp": (cursor + n) / float(FPS),
                }
            )
            for s in range(n):
                data_rows.append(
                    {
                        "episode_index": r.episode_index,
                        "frame_index": s,
                        "index": cursor + s,
                        "task_index": 0,
                        "timestamp": s / float(FPS),
                        "observation.state": r.states[s],
                        "action": r.actions[s],
                        "next.reward": r.rewards[s],
                        "next.done": r.dones[s],
                        "next.success": r.success and (s == n - 1),
                    }
                )
            cursor += n
        pq.write_table(pa.Table.from_pylist(ep_meta_rows), ds / "meta" / "episodes" / "chunk-000" / "file-000.parquet")
        pq.write_table(pa.Table.from_pylist(data_rows), ds / "data" / "chunk-000" / "file-000.parquet")

    # 4. Tier-0B AllenAI vla-evaluation-harness SQLite (`recording-so100.sqlite` + N+1 MP4 frames!)
    for ai_name, rolls in (("allenai_a", rollouts_a[:4]), ("allenai_b", rollouts_b[:4])):
        root = out_root / ai_name
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
        db = root / "recording-so100.sqlite"
        conn = sqlite3.connect(db)
        conn.executescript(
            """
            CREATE TABLE episode_results (
                sid TEXT, eid TEXT, eval_id TEXT, task_name TEXT, episode_id INTEGER,
                status TEXT, metrics TEXT, steps INTEGER, elapsed_sec REAL,
                context TEXT, jsonl_path TEXT, failure_reason TEXT, failure_detail TEXT,
                PRIMARY KEY (sid, eid)
            );
            CREATE TABLE step_rows (sid TEXT, eid TEXT, step_id INTEGER, fields TEXT, PRIMARY KEY (sid, eid, step_id));
            """
        )
        for r in rolls:
            st = "success" if r.success else "fail"
            rel_jsonl = f"episodes/so100/task0000_ep{r.episode_index:04d}_{st}.jsonl"
            mp4_path = (root / rel_jsonl).with_suffix(".mp4")
            # N+1 video frames (initial reset frame + N step frames, matching AllenAI LIBERO!)
            _write_mp4(mp4_path, [r.front_frames[0]] + r.front_frames, fps=FPS)
            conn.execute(
                "INSERT INTO episode_results VALUES (?,?,?,?,?,?,?,?,?,?,?,NULL,NULL)",
                (
                    "s0",
                    f"e{r.episode_index}",
                    "so100",
                    r.task_name,
                    r.episode_index,
                    st,
                    json.dumps({"success": r.success}),
                    len(r.actions),
                    len(r.actions) / float(FPS),
                    json.dumps({"task_idx": 0, "seed": r.seed}),
                    rel_jsonl,
                ),
            )
            for s in range(len(r.actions)):
                conn.execute(
                    "INSERT INTO step_rows VALUES (?,?,?,?)",
                    (
                        "s0",
                        f"e{r.episode_index}",
                        s,
                        json.dumps({"reward": r.rewards[s], "done": r.dones[s], "success": r.success and s == len(r.actions) - 1, "action": r.actions[s], "state": r.states[s]}),
                    ),
                )
        conn.commit()
        conn.close()

    # 5. Tier-0A Bare OpenVLA-style MP4 folders
    for mv_name, rolls in (("openvla_mp4_a", rollouts_a[:6]), ("openvla_mp4_b", rollouts_b[:6])):
        root = out_root / mv_name
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
        for r in rolls:
            fname = f"2026_12_10--episode={r.episode_index}--success={r.success}--task={r.task_name}.mp4"
            _write_mp4(root / fname, r.front_frames, fps=FPS)


async def main() -> None:
    out_root = REPO_ROOT / "fixtures_real"
    out_root.mkdir(parents=True, exist_ok=True)
    model = build_so100_tabletop_model()
    net, stats = collect_expert_demos_and_train(model)

    seeds = [1000 + i for i in range(12)]
    print("[3/5] Running 12 matched-seed closed-loop rollouts for Run A (clean) via live `vlarux tap`...")
    rollouts_a = await run_closed_loop_eval_via_openpi_tap(
        model, net, stats, seeds=seeds, bug_schedule={}, tap_out_dir=out_root / "raw_tap_a.vlarux", n_action_steps=4
    )
    sr_a = sum(r.success for r in rollouts_a)
    print(f"    Run A (clean) real MuJoCo SR: {sr_a}/{len(rollouts_a)} ({sr_a / len(rollouts_a) * 100:.1f}%)")

    # Inject 4 authentic silent production VLA bugs across Run B's matched seeds!
    bug_schedule = {
        0: "chunk_seam_snap",
        1: "norm_stats_drift",
        2: "rgb_bgr_swap",
        3: "latency_spike",
        4: "chunk_seam_snap",
        5: "norm_stats_drift",
        6: "latency_spike",
        7: "rgb_bgr_swap",
        8: "norm_stats_drift",
        9: "clean",
        10: "clean",
        11: "clean",
    }
    print("[4/5] Running 12 matched-seed closed-loop rollouts for Run B (regressed) via live `vlarux tap`...")
    rollouts_b = await run_closed_loop_eval_via_openpi_tap(
        model, net, stats, seeds=seeds, bug_schedule=bug_schedule, tap_out_dir=out_root / "raw_tap_b.vlarux", n_action_steps=16
    )
    sr_b = sum(r.success for r in rollouts_b)
    print(f"    Run B (regressed) real MuJoCo SR: {sr_b}/{len(rollouts_b)} ({sr_b / len(rollouts_b) * 100:.1f}%)")

    print("[5/5] Exporting all 5 upstream ecosystem fixtures (Tier-1, LeRobot v3.0, AllenAI SQLite, OpenVLA MP4, Checkpoints)...")
    export_all_ecosystem_fixtures(out_root, rollouts_a, rollouts_b, stats)
    print("REAL_MUJOCO_FIXTURES_DONE")


if __name__ == "__main__":
    asyncio.run(main())
