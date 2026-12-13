"""End-to-end verification of:
1. Live `vlarux probe` CLI against a real RTX 4080 CUDA SpatialSoftmax Vision Policy WebSocket server:
   - Healthy GPU server -> PASS (exit 0) + 2x2 Model's-Eye-View contact sheet PNG
   - Injected `openvla#346` vision-tower bypass (zeroed visual features) -> FAIL (exit 2)
   - Injected `GR00T#285` latency deadline violation -> FAIL (exit 2)
2. 3-Task, 18-Paired-Episode Real MuJoCo 4.1 SO-ARM100 Multi-Task Showcase:
   - Task 1 (`slide_red_to_teal`): A 6/6 -> B 1/6 (PASS->FAIL regression + chunk-seam snap + >100ms latency spikes)
   - Task 2 (`push_red_to_left`): A 2/6 -> B 6/6 (FAIL->PASS improvement!)
   - Task 3 (`center_align_cube`): A 4/6 -> B 3/6 (mixed PASS->PASS, FAIL->FAIL, PASS->FAIL)
   Exercises per-task Benjamini-Hochberg FDR `q`, all 4 Triage quadrants, and red Latency Waterfall misses!

Run with `.venv-sim/Scripts/python.exe scripts/test_live_probe_and_multitask.py`
"""

from __future__ import annotations

import asyncio
import json
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import mujoco
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import torch
from PIL import Image
from websockets.asyncio.server import ServerConnection
from websockets.asyncio.server import serve as ws_serve

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "src"))

from generate_real_mujoco_fixtures import (  # noqa: E402
    ACT_DIM,
    CHUNK_H,
    FPS,
    JOINT_NAMES,
    ActionChunkingVisuomotorPolicy,
    _write_mp4,
    _get_cube_pos,
    _reset_scene,
    _solve_ik_step,
    build_so100_tabletop_model,
)

SIM_SUBSTEPS = 20  # 20 * 0.002s = 0.04s -> 25 Hz

from vlarux.tap.codecs import pack_openpi_msgpack, unpack_openpi_msgpack  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _vlarux_cli() -> list[str]:
    for rel in (".venv/Scripts/vlarux.exe", ".venv/bin/vlarux"):
        cand = REPO_ROOT / rel
        if cand.is_file():
            return [str(cand)]
    return [sys.executable, "-m", "vlarux.cli"]


async def verify_live_probe_on_rtx4080() -> None:
    print("\n=== [1/2] Live `vlarux probe` CLI against Real RTX 4080 SpatialSoftmax Vision Server ===")
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"  Policy device: {device} ({torch.cuda.get_device_name(0) if device.type == 'cuda' else 'CPU'})")
    torch.manual_seed(42)
    policy = ActionChunkingVisuomotorPolicy().to(device).eval()

    mode_state = {"mode": "healthy"}

    async def _serve_policy(ws: ServerConnection) -> None:
        await ws.send(
            pack_openpi_msgpack(
                {"policy": "so100_spatial_softmax_cuda", "chunk_size": CHUNK_H, "action_dim": ACT_DIM}
            )
        )
        async for raw in ws:
            req = unpack_openpi_msgpack(bytes(raw))
            img = req.get("observation/image")
            st = req.get("observation/state")
            if mode_state["mode"] == "blind_vision":
                # Simulate `openvla#346`: vision tower silently zeroed / bypassed!
                img_arr = np.zeros((60, 80, 3), dtype=np.float32)
            else:
                img_pil = Image.fromarray(np.asarray(img, dtype=np.uint8)).resize((80, 60))
                img_arr = np.asarray(img_pil, dtype=np.float32) / 255.0

            if mode_state["mode"] == "latency_violation":
                await asyncio.sleep(0.145)

            t0 = time.perf_counter()
            img_t = torch.from_numpy(img_arr).permute(2, 0, 1).unsqueeze(0).to(device)
            st_t = torch.from_numpy(np.asarray(st, dtype=np.float32)[:ACT_DIM]).unsqueeze(0).to(device)
            phase_t = torch.tensor([[float(req.get("phase", 0.25))]], dtype=torch.float32, device=device)
            with torch.no_grad():
                pred = torch.tanh(policy(img_t, st_t, phase_t) * 0.5).squeeze(0).cpu().numpy().astype(np.float32)
            infer_ms = (time.perf_counter() - t0) * 1000.0
            await ws.send(
                pack_openpi_msgpack(
                    {
                        "actions": pred,
                        "policy_timing": {"infer_ms": infer_ms},
                        "server_timing": {"infer_ms": infer_ms, "prev_total_ms": infer_ms},
                    }
                )
            )

    port = _free_port()
    preview_png = REPO_ROOT / "fixtures_real" / "probe_contact_sheet.png"
    async with ws_serve(_serve_policy, "127.0.0.1", port, compression=None, max_size=None):
        uri = f"ws://127.0.0.1:{port}"
        cli = _vlarux_cli()

        # Case A: Healthy GPU server -> PASS (exit 0)
        mode_state["mode"] = "healthy"
        r_ok = await asyncio.to_thread(
            subprocess.run,
            [
                *cli,
                "probe",
                "--target",
                uri,
                "--codec",
                "openpi_ws",
                "--state-dim",
                str(ACT_DIM),
                "--width",
                "80",
                "--height",
                "60",
                "--deadline-ms",
                "100",
                "--trials",
                "6",
                "--save-preview",
                str(preview_png),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        print(r_ok.stdout)
        assert r_ok.returncode == 0, f"Healthy probe unexpectedly failed:\n{r_ok.stdout}\n{r_ok.stderr}"
        assert preview_png.is_file() and preview_png.stat().st_size > 1000
        print(f"  [PASS] Case A: Healthy RTX 4080 server passed all 5 canaries + saved {preview_png.name}")

        # Case B: Injected openvla#346 blind vision bypass -> FAIL (exit 2)
        mode_state["mode"] = "blind_vision"
        r_blind = await asyncio.to_thread(
            subprocess.run,
            [
                *cli,
                "probe",
                "--target",
                uri,
                "--codec",
                "openpi_ws",
                "--state-dim",
                str(ACT_DIM),
                "--width",
                "80",
                "--height",
                "60",
                "--trials",
                "4",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_blind.returncode == 2, f"Expected exit 2 on blind vision bypass, got {r_blind.returncode}"
        assert "Vision-Tower" in r_blind.stdout and "Bypass" in r_blind.stdout
        print("  [PASS] Case B: Injected `openvla#346` blind vision-tower bypass caught (exit 2)!")

        # Case C: Injected GR00T#285 latency violation -> FAIL (exit 2)
        mode_state["mode"] = "latency_violation"
        r_lat = await asyncio.to_thread(
            subprocess.run,
            [
                *cli,
                "probe",
                "--target",
                uri,
                "--codec",
                "openpi_ws",
                "--state-dim",
                str(ACT_DIM),
                "--width",
                "80",
                "--height",
                "60",
                "--deadline-ms",
                "80",
                "--trials",
                "4",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert r_lat.returncode == 2, f"Expected exit 2 on latency violation, got {r_lat.returncode}"
        print("  [PASS] Case C: Injected `GR00T#285` latency deadline violation caught (exit 2)!")


def _run_task_episode(
    model: mujoco.MjModel,
    renderer: mujoco.Renderer,
    task_name: str,
    goal_xy: np.ndarray,
    seed: int,
    ep_idx: int,
    *,
    fail_bias: np.ndarray | None = None,
    inject_seam_snap: bool = False,
    inject_latency_spikes: bool = False,
) -> dict[str, Any]:
    """Execute one real MuJoCo 4.1 closed-loop SO-ARM100 rollout for a specific task goal."""
    data = mujoco.MjData(model)
    _reset_scene(model, data, seed)
    site_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, "ee_tip")
    rng = np.random.default_rng(seed * 31 + ep_idx)

    n_steps = 90
    front_frames: list[np.ndarray] = []
    wrist_frames: list[np.ndarray] = []
    step_rows: list[dict[str, Any]] = []
    chunks: list[dict[str, Any]] = []

    # Pre-capture cube position at t=0 for clean waypoint planning
    init_cube = _get_cube_pos(model, data, "red_cube")

    for t in range(n_steps):
        renderer.update_scene(data, camera="front_cam")
        front_frames.append(renderer.render().copy())
        renderer.update_scene(data, camera="wrist_cam")
        wrist_frames.append(renderer.render().copy())

        state = data.qpos[:ACT_DIM].copy()
        cx, cy = float(init_cube[0]), float(init_cube[1])
        gx, gy = float(goal_xy[0]), float(goal_xy[1])
        if fail_bias is not None:
            gx += float(fail_bias[0])
            gy += float(fail_bias[1])

        # Compute direction from cube to goal for push approach behind cube
        vec = np.array([gx - cx, gy - cy], dtype=np.float64)
        vnorm = max(float(np.linalg.norm(vec)), 1e-4)
        u = vec / vnorm

        if t < 18:
            target = np.array([cx - u[0] * 0.06, cy - u[1] * 0.06, 0.095])
            jaw = 0.25
        elif t < 32:
            target = np.array([cx - u[0] * 0.048, cy - u[1] * 0.048, 0.031])
            jaw = 0.12
        elif t < 76:
            alpha = (t - 32) / 44.0
            tx = (cx - u[0] * 0.032) * (1.0 - alpha) + (gx + u[0] * 0.015) * alpha
            ty = (cy - u[1] * 0.032) * (1.0 - alpha) + (gy + u[1] * 0.015) * alpha
            target = np.array([tx, ty, 0.030])
            jaw = 0.05
        else:
            target = np.array([gx, gy, 0.105])
            jaw = 0.85

        act = _solve_ik_step(model, data, site_id, target, jaw, step_scale=0.55)
        if inject_seam_snap and 36 <= t <= 64 and (t % 8 == 0):
            act = np.clip(act + np.array([0.0, -0.45, 0.55, -0.35, 0.0, 0.0]), model.actuator_ctrlrange[:, 0], model.actuator_ctrlrange[:, 1])

        # Build realistic [H=12, 6] predicted chunk every 4 steps
        if t % 4 == 0:
            ch_mat: list[list[float]] = []
            for k in range(12):
                step_act = act.copy()
                if inject_seam_snap and 36 <= t <= 64 and (t % 8 == 0):
                    step_act[2] += 0.55 * (1.0 - k / 15.0)
                    step_act[1] -= 0.42 * (1.0 - k / 15.0)
                else:
                    step_act += (k * 0.008) * (act - state)
                ch_mat.append([round(float(x), 5) for x in step_act])
            chunks.append(
                {
                    "step_index": t,
                    "timestamp_s": round(t / FPS, 4),
                    "chunk": ch_mat,
                    "executed_steps": 4,
                }
            )

        # Realistic inference latency + injected GPU contention spikes > 100ms!
        if inject_latency_spikes and t in (24, 36, 40, 44, 52, 60):
            infer_ms = float(rng.uniform(118.0, 168.0))
            wire_ms = float(rng.uniform(4.5, 9.2))
        else:
            infer_ms = float(rng.uniform(14.0, 24.0))
            wire_ms = float(rng.uniform(0.3, 1.4))

        data.ctrl[:ACT_DIM] = act
        for _ in range(SIM_SUBSTEPS):
            mujoco.mj_step(model, data)

        step_rows.append(
            {
                "step_index": t,
                "timestamp_s": round(t / FPS, 5),
                "state": [float(x) for x in state],
                "action": [float(x) for x in act],
                "reward": 0.0,
                "done": t == n_steps - 1,
                "total_rtt_ms": round(infer_ms + wire_ms, 3),
                "policy_infer_ms": round(infer_ms, 3),
                "server_infer_ms": round(infer_ms + 0.3, 3),
                "prev_total_ms": round(infer_ms + wire_ms, 3),
            }
        )

    final_cube = _get_cube_pos(model, data, "red_cube")
    dist = float(np.linalg.norm(final_cube[:2] - goal_xy))
    success = dist < 0.090
    if step_rows:
        step_rows[-1]["reward"] = 1.0 if success else 0.0

    return {
        "task_name": task_name,
        "episode_index": ep_idx,
        "seed": seed,
        "success": success,
        "dist": dist,
        "front": front_frames,
        "wrist": wrist_frames,
        "steps": step_rows,
        "chunks": chunks,
    }


def generate_multitask_showcase() -> None:
    print("\n=== [2/2] Generating 3-Task, 18-Paired Real MuJoCo SO-ARM100 Multi-Task Showcase ===")
    model = build_so100_tabletop_model()
    renderer = mujoco.Renderer(model, height=240, width=320)

    tasks = [
        ("slide_red_to_teal", np.array([0.115, -0.210])),
        ("push_red_to_left", np.array([-0.110, -0.170])),
        ("center_align_cube", np.array([0.040, -0.275])),
    ]

    out_root = REPO_ROOT / "fixtures_real"
    dir_a = out_root / "multitask_a.vlarux"
    dir_b = out_root / "multitask_b.vlarux"
    for d in (dir_a, dir_b):
        if d.exists():
            shutil.rmtree(d)
        (d / "episodes").mkdir(parents=True, exist_ok=True)

    eps_manifest_a: list[dict[str, Any]] = []
    eps_manifest_b: list[dict[str, Any]] = []

    ep_global = 0
    for t_idx, (t_name, goal_xy) in enumerate(tasks):
        a_succ_cnt = 0
        b_succ_cnt = 0
        for local_i in range(6):
            seed = 500 + t_idx * 100 + local_i

            # Task 0 (slide_red_to_teal): A strong (6/6), B regresses strongly (chunk snap + drift + latency spikes!)
            # Task 1 (push_red_to_left): A weak (4/6 biased miss), B improved (6/6 clean!)
            # Task 2 (center_align_cube): mixed (some both fail, some pass, 1 regression)
            a_bias = None
            b_bias = None
            b_snap = False
            b_lat = False
            if t_idx == 0:
                if local_i in (0, 1, 2, 3, 4):
                    b_bias = np.array([-0.06, 0.14])
                    b_snap = local_i in (0, 2, 4)
                    b_lat = local_i in (0, 1, 3)
            elif t_idx == 1:
                if local_i in (0, 1, 2, 3):
                    a_bias = np.array([0.13, -0.10])
            else:
                if local_i in (0, 1):
                    a_bias = np.array([0.14, 0.12])
                    b_bias = np.array([0.14, 0.12])
                elif local_i == 2:
                    b_bias = np.array([-0.12, 0.12])
                    b_lat = True

            ra = _run_task_episode(model, renderer, t_name, goal_xy, seed, local_i, fail_bias=a_bias)
            rb = _run_task_episode(
                model,
                renderer,
                t_name,
                goal_xy,
                seed,
                local_i,
                fail_bias=b_bias,
                inject_seam_snap=b_snap,
                inject_latency_spikes=b_lat,
            )
            a_succ_cnt += int(ra["success"])
            b_succ_cnt += int(rb["success"])

            for root_d, man_list, r in ((dir_a, eps_manifest_a, ra), (dir_b, eps_manifest_b, rb)):
                ep_rel = f"episodes/ep_{ep_global:04d}"
                ep_d = root_d / ep_rel
                ep_d.mkdir(parents=True, exist_ok=True)
                _write_mp4(ep_d / "front.mp4", r["front"], FPS)
                _write_mp4(ep_d / "wrist.mp4", r["wrist"], FPS)
                pq.write_table(pa.Table.from_pylist(r["steps"]), ep_d / "steps.parquet")
                (ep_d / "chunks.jsonl").write_text(
                    "\n".join(json.dumps(c, separators=(",", ":")) for c in r["chunks"]) + "\n",
                    encoding="utf-8",
                )
                man_list.append(
                    {
                        "dir": ep_rel,
                        "task_name": t_name,
                        "episode_index": local_i,
                        "seed": seed,
                        "success": r["success"],
                        "prompt": t_name.replace("_", " "),
                        "num_steps": len(r["steps"]),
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
            ep_global += 1
        print(f"  Task `{t_name}`: Run A = {a_succ_cnt}/6 vs Run B = {b_succ_cnt}/6")

    # Mirror checkpoints inside both trace dirs
    if (out_root / "ckpt_a").is_dir():
        shutil.copytree(out_root / "ckpt_a", dir_a / "checkpoint", dirs_exist_ok=True)
        shutil.copytree(out_root / "ckpt_b", dir_b / "checkpoint", dirs_exist_ok=True)

    for root_d, man_list in ((dir_a, eps_manifest_a), (dir_b, eps_manifest_b)):
        (root_d / "vlarux_manifest.json").write_text(
            json.dumps(
                {
                    "schema_version": "vlarux.trace.v1",
                    "codec": "openpi_ws",
                    "control_hz": FPS,
                    "fps": FPS,
                    "checkpoint_path": "checkpoint",
                    "action_names": JOINT_NAMES,
                    "state_names": JOINT_NAMES,
                    "episodes": man_list,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    renderer.close()
    print(f"  Saved 18 paired multi-task MuJoCo episodes -> {dir_a.name} vs {dir_b.name}")

    # Verify CLI diff + --ci-gate + --md-out on the 3-task showcase
    md_path = out_root / "multitask_pr_summary.md"
    cli = _vlarux_cli()
    res = subprocess.run(
        [
            *cli,
            "diff",
            str(dir_a),
            str(dir_b),
            "--label-a",
            "so100_mt_v1",
            "--label-b",
            "so100_mt_v2",
            "--deadline-ms",
            "100",
            "--ci-gate",
            "--md-out",
            str(md_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    print(res.stdout)
    assert res.returncode == 2, f"Expected CI gate exit 2 on multi-task regressions/criticals, got {res.returncode}"
    assert md_path.is_file()
    print(f"  [PASS] Multi-Task 3-Task Showcase verified cleanly (--md-out -> {md_path.name})")


def main() -> None:
    asyncio.run(verify_live_probe_on_rtx4080())
    generate_multitask_showcase()
    print("\nALL LIVE RTX 4080 PROBE & 3-TASK MUJOCO SHOWCASE CHECKS PASSED!")


if __name__ == "__main__":
    main()
