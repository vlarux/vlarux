"""Reproducible cross-format & scale benchmark suite for `vlarux`.

Measures real wall-clock performance on CPU:
1. Paired Ingest + DTW + Exact/CMH Stats scaling (50 -> 1,000 episodes, 7/14/32-DoF).
2. Live localhost WebSocket `vlarux tap` forwarding overhead (`openpi_ws` & `allenai_ws`, p50/p95/p99).
3. `TraceRecorder` streaming dual-camera H.264 + Parquet + JSONL write speed.
4. Optional ACT/ALOHA compressed-JPEG HDF5 ingestion + MP4 extraction speed.
5. Zero-torch `inspect_checkpoint` + `_audit_checkpoint_contracts` latency (ms).
"""

from __future__ import annotations

import asyncio
import io
import json
import platform
import socket
import struct
import sys
import tempfile
import time
from pathlib import Path

try:
    import h5py
except ImportError:
    h5py = None
import numpy as np
from PIL import Image
from websockets.asyncio.client import connect as ws_connect
from websockets.asyncio.server import ServerConnection
from websockets.asyncio.server import serve as ws_serve

from vlarux import TraceRecorder
from vlarux.adapters.checkpoint import inspect_checkpoint
from vlarux.adapters.detect import LoadedRun
from vlarux.adapters.hdf5_rollout import load_hdf5_rollout_run
from vlarux.forensics.engine import _audit_checkpoint_contracts, build_comparison_report
from vlarux.ir.models import (
    EpisodeOutcome,
    EpisodeRecord,
    EpisodeTelemetry,
    IngestionTier,
    RunFormat,
    RunRecord,
)
from vlarux.media.proxy import MediaProxyManager
from vlarux.tap.codecs import (
    pack_allenai_msgpack,
    pack_openpi_msgpack,
    unpack_allenai_msgpack,
    unpack_openpi_msgpack,
)
from vlarux.tap.proxy import TapProxyConfig, run_tap_proxy


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def bench_scaling(n_episodes: int, n_steps: int, dof: int, n_tasks: int) -> dict[str, float | int | str]:
    rng = np.random.default_rng(42)
    eps_a: list[EpisodeRecord] = []
    eps_b: list[EpisodeRecord] = []
    tel_a: dict[str, EpisodeTelemetry] = {}
    tel_b: dict[str, EpisodeTelemetry] = {}
    ts = [round(i * 0.05, 4) for i in range(n_steps)]
    anames = [f"j_{d}" for d in range(dof)]

    base_wave = np.sin(np.linspace(0, 3.0, n_steps)[:, None] + np.arange(dof)[None, :] * 0.25)
    for i in range(n_episodes):
        tname = f"task_{i % n_tasks:02d}"
        pkey = f"{tname}::seed{i}"
        sa = bool((i % 5) != 0)
        sb = sa if (i % 7 != 0) else False
        u_a, u_b = f"a::{pkey}", f"b::{pkey}"
        act_a = (base_wave + rng.normal(0.0, 0.02, (n_steps, dof))).tolist()
        act_b = (base_wave + rng.normal(0.0, 0.02 if sb else 0.18, (n_steps, dof))).tolist()
        eps_a.append(
            EpisodeRecord(
                episode_uid=u_a,
                pair_key=pkey,
                task_name=tname,
                episode_index=i,
                seed=i,
                outcome=EpisodeOutcome.SUCCESS if sa else EpisodeOutcome.FAIL,
                success=sa,
                num_steps=n_steps,
                fps=20.0,
                has_actions=True,
                action_dim=dof,
                action_names=anames,
            )
        )
        eps_b.append(
            EpisodeRecord(
                episode_uid=u_b,
                pair_key=pkey,
                task_name=tname,
                episode_index=i,
                seed=i,
                outcome=EpisodeOutcome.SUCCESS if sb else EpisodeOutcome.FAIL,
                success=sb,
                num_steps=n_steps,
                fps=20.0,
                has_actions=True,
                action_dim=dof,
                action_names=anames,
            )
        )
        tel_a[u_a] = EpisodeTelemetry(episode_uid=u_a, timestamps=ts, actions=act_a, action_names=anames)
        tel_b[u_b] = EpisodeTelemetry(episode_uid=u_b, timestamps=ts, actions=act_b, action_names=anames)

    la = LoadedRun(
        run=RunRecord(run_id="a", label="A", source_path="a", detected_format=RunFormat.VLARUX_TAP, tier=IngestionTier.TIER_0B_STRUCTURED, episodes=eps_a),
        load_telemetry=lambda uid: tel_a[uid],
    )
    lb = LoadedRun(
        run=RunRecord(run_id="b", label="B", source_path="b", detected_format=RunFormat.VLARUX_TAP, tier=IngestionTier.TIER_0B_STRUCTURED, episodes=eps_b),
        load_telemetry=lambda uid: tel_b[uid],
    )

    with tempfile.TemporaryDirectory() as td:
        mgr = MediaProxyManager(cache_dir=Path(td))
        t0 = time.perf_counter()
        rep, _ = build_comparison_report(la, lb, media_mgr=mgr)
        dt = time.perf_counter() - t0
    return {
        "episodes": n_episodes,
        "steps_per_ep": n_steps,
        "total_rows": n_episodes * n_steps,
        "dof": dof,
        "tasks": n_tasks,
        "elapsed_s": round(dt, 3),
        "verdict": rep.stats.verdict_label,
    }


async def bench_tap_overhead(codec_name: str, n_calls: int = 60) -> dict[str, float | str]:
    chunk = np.zeros((16, 7), dtype=np.float32)

    async def upstream_srv(ws: ServerConnection) -> None:
        if codec_name == "openpi_ws":
            await ws.send(pack_openpi_msgpack({"policy": "bench"}))
        async for raw in ws:
            if codec_name == "openpi_ws":
                _ = unpack_openpi_msgpack(bytes(raw))
                await ws.send(pack_openpi_msgpack({"actions": chunk, "policy_timing": {"infer_ms": 0.5}}))
            else:
                _ = unpack_allenai_msgpack(bytes(raw))
                await ws.send(pack_allenai_msgpack({"type": "action", "payload": {"actions": chunk, "infer_ms": 0.5}}))

    srv = await ws_serve(upstream_srv, "127.0.0.1", 0, compression=None, max_size=None)
    up_port = srv.sockets[0].getsockname()[1]
    tap_port = _free_port()

    rng_img = np.random.default_rng(7)
    yy, xx = np.mgrid[0:224, 0:224]
    base_rgb = np.stack(
        [
            ((xx * 255) // 224).astype(np.uint8),
            ((yy * 255) // 224).astype(np.uint8),
            (((xx + yy) * 127) // 224).astype(np.uint8),
        ],
        axis=-1,
    )
    rgb = np.clip(base_rgb.astype(np.int16) + rng_img.integers(-12, 13, size=(224, 224, 3)), 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="JPEG", quality=80)
    jpg = buf.getvalue()
    state = np.zeros((7,), dtype=np.float32)

    with tempfile.TemporaryDirectory() as td:
        stop_ev = asyncio.Event()
        ready_ev = asyncio.Event()
        cfg = TapProxyConfig(
            target_uri=f"ws://127.0.0.1:{up_port}",
            listen_host="127.0.0.1",
            listen_port=tap_port,
            output_dir=Path(td) / "tap.vlarux",
            codec_name=codec_name,
            save_videos=True,
        )
        tap_task = asyncio.create_task(run_tap_proxy(cfg, stop_event=stop_ev, ready_event=ready_ev))
        await asyncio.wait_for(ready_ev.wait(), timeout=5.0)
        try:
            async with ws_connect(f"ws://127.0.0.1:{tap_port}", compression=None, max_size=None) as ws:
                if codec_name == "openpi_ws":
                    _ = await ws.recv()
                for i in range(n_calls):
                    if codec_name == "openpi_ws":
                        payload = pack_openpi_msgpack({"prompt": "bench", "observation/image": rgb, "observation/state": state})
                    else:
                        payload = pack_allenai_msgpack({"type": "step", "payload": {"images": {"front": {"format": "jpeg", "data": jpg}}, "state": state, "instruction": "bench"}})
                    await ws.send(payload)
                    _ = await ws.recv()
        finally:
            stop_ev.set()
            stats = await asyncio.wait_for(tap_task, timeout=15.0)
            srv.close()
            await srv.wait_closed()

    samples = np.asarray(stats.proxy_overhead_ms_samples, dtype=np.float64)
    return {
        "codec": codec_name,
        "calls": n_calls,
        "p50_ms": round(float(np.percentile(samples, 50)), 3),
        "p95_ms": round(float(np.percentile(samples, 95)), 3),
        "p99_ms": round(float(np.percentile(samples, 99)), 3),
    }


def bench_trace_recorder_and_hdf5_and_ckpt() -> dict[str, object]:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        # 1. TraceRecorder streaming dual-cam 320x240 textured moving frames -> H.264 + Parquet + JSONL (10 eps x 60 steps = 600 steps, 1200 frames)
        rng = np.random.default_rng(99)
        yy, xx = np.mgrid[0:240, 0:320]
        base = np.stack(
            [
                ((xx * 255) // 320).astype(np.uint8),
                ((yy * 255) // 240).astype(np.uint8),
                (((xx ^ yy) & 0xFF)).astype(np.uint8),
            ],
            axis=-1,
        )
        frames: list[np.ndarray] = []
        for s in range(60):
            frame = base.copy()
            cx = 20 + (s * 4) % 240
            cy = 40 + (s * 3) % 140
            frame[cy : cy + 44, cx : cx + 56] = (230, 80, 45)
            noise = rng.integers(-8, 9, size=(240, 320, 3), dtype=np.int16)
            frames.append(np.clip(frame.astype(np.int16) + noise, 0, 255).astype(np.uint8))

        chunk = np.zeros((16, 6), dtype=np.float32)
        t0 = time.perf_counter()
        tr_dir = tmp / "rec.vlarux"
        with TraceRecorder(tr_dir, fps=20.0, action_names=[f"j{i}" for i in range(6)]) as rec:
            for e in range(10):
                with rec.episode(task_name="bench", seed=e) as ep:
                    for s in range(60):
                        ep.log_step(
                            action=[0.1] * 6,
                            state=[0.1] * 6,
                            images={"front": frames[s], "wrist": frames[(s * 2) % 60]},
                            chunk=chunk if s % 8 == 0 else None,
                            executed_steps=8,
                            total_rtt_ms=18.0,
                        )
                    ep.set_outcome(success=True)
        dt_rec = time.perf_counter() - t0
        total_bytes = sum(p.stat().st_size for p in tr_dir.rglob("*") if p.is_file())

        # 2. ACT/ALOHA compressed-JPEG HDF5 load + MP4 extraction (optional vlarux[hdf5])
        dt_h5: float | None = None
        if h5py is not None:
            h5_dir = tmp / "aloha"
            h5_dir.mkdir()
            jpg_list: list[bytes] = []
            for s in range(60):
                buf = io.BytesIO()
                Image.fromarray(frames[s]).save(buf, format="JPEG", quality=80)
                jpg_list.append(buf.getvalue())
            max_len = max(len(b) for b in jpg_list)
            pad_len = ((max_len + 63) // 64) * 64
            comp_cam = np.zeros((60, pad_len), dtype=np.uint8)
            for s, b in enumerate(jpg_list):
                comp_cam[s, : len(b)] = np.frombuffer(b, dtype=np.uint8)
            for e in range(5):
                with h5py.File(str(h5_dir / f"ep{e}_success.hdf5"), "w") as f:
                    f.attrs["fps"] = 20.0
                    f.create_dataset("action", data=np.zeros((60, 14), dtype=np.float32))
                    obs = f.create_group("observations")
                    obs.create_dataset("qpos", data=np.zeros((60, 14), dtype=np.float32))
                    imgs = obs.create_group("images")
                    imgs.create_dataset("cam_high", data=comp_cam)
                    imgs.create_dataset("cam_wrist", data=comp_cam)
            t1 = time.perf_counter()
            load_hdf5_rollout_run(h5_dir, label="aloha", run_id="aloha", video_cache_dir=tmp / "h5cache")
            dt_h5 = round(time.perf_counter() - t1, 3)

        # 3. Zero-torch checkpoint contract diff latency (100 iterations average)
        ck_a = tmp / "ck_a"
        ck_b = tmp / "ck_b"
        for ck, mean_val in ((ck_a, 0.1), (ck_b, 0.9)):
            ck.mkdir()
            (ck / "config.json").write_text(json.dumps({"type": "act", "chunk_size": 16, "n_action_steps": 8}), encoding="utf-8")
            hdr = json.dumps({"action.mean": {"dtype": "F32", "shape": [14], "data_offsets": [0, 56]}, "action.std": {"dtype": "F32", "shape": [14], "data_offsets": [56, 112]}}).encode("utf-8")
            payload = np.full(14, mean_val, dtype="<f4").tobytes() + np.ones(14, dtype="<f4").tobytes()
            (ck / "s.safetensors").write_bytes(struct.pack("<Q", len(hdr)) + hdr + payload)
            (ck / "policy_preprocessor.json").write_text(json.dumps({"steps": [{"registry_name": "normalizer_processor", "state_file": "s.safetensors", "config": {}}]}), encoding="utf-8")
        t2 = time.perf_counter()
        for _ in range(50):
            ca = inspect_checkpoint(ck_a)
            cb = inspect_checkpoint(ck_b)
            _audit_checkpoint_contracts(ca, cb)
        dt_ckpt_ms = ((time.perf_counter() - t2) / 50.0) * 1000.0

        return {
            "trace_recorder_10ep_dualcam_s": round(dt_rec, 3),
            "trace_recorder_frames_per_sec": round(1200.0 / dt_rec, 1),
            "trace_recorder_kb_per_ep": round((total_bytes / 1024.0) / 10.0, 1),
            "hdf5_aloha_5ep_dualcam_s": dt_h5,
            "ckpt_diff_avg_ms": round(dt_ckpt_ms, 2),
        }


def main() -> None:
    print(f"Host: {platform.system()} {platform.release()} | Python {sys.version.split()[0]}")
    scaling = [
        bench_scaling(50, 100, 7, 5),
        bench_scaling(200, 150, 14, 10),
        bench_scaling(500, 160, 14, 10),
        bench_scaling(1000, 100, 32, 20),
    ]
    tap_openpi = asyncio.run(bench_tap_overhead("openpi_ws", 200))
    tap_allenai = asyncio.run(bench_tap_overhead("allenai_ws", 200))
    io_stats = bench_trace_recorder_and_hdf5_and_ckpt()

    out = {
        "host": f"{platform.system()} {platform.release()} (Python {sys.version.split()[0]})",
        "scaling": scaling,
        "tap_overhead": [tap_openpi, tap_allenai],
        "io_and_contracts": io_stats,
    }
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
