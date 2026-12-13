from __future__ import annotations

import json
import socket
from pathlib import Path

import numpy as np
import pytest
from websockets.asyncio.server import ServerConnection
from websockets.asyncio.server import serve as ws_serve

from vlarux.adapters.detect import load_run_auto
from vlarux.forensics.engine import build_comparison_report
from vlarux.ir.models import IngestionTier, PairCategory, RunFormat
from vlarux.media.proxy import MediaProxyManager
from vlarux.probe.canary import ProbeConfig, run_live_server_probe
from vlarux.tap.codecs import pack_openpi_msgpack, unpack_openpi_msgpack


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_inspect_robots_evallog_with_chunks_and_diff(tmp_path: Path) -> None:
    def _make_run(root: Path, succ_e0: bool, snap: bool) -> Path:
        root.mkdir(parents=True, exist_ok=True)
        rec_rel = "records/r1/cubepick-e0"
        act_rel = "actions/r1/cubepick-e0.jsonl"
        (root / rec_rel).mkdir(parents=True)
        (root / act_rel).parent.mkdir(parents=True)

        (root / rec_rel / "record.json").write_text(json.dumps({"seed": 77, "record_id": "rec_0"}), encoding="utf-8")
        # Chunks with real latency_s + wall_s
        ch_rows = [
            {"header": True, "action_dim": 4},
            {"t": 0, "actions": [[0.0, 0.1, 0.2, 0.0]] * 8, "latency_s": 0.022, "wall_s": 0.025},
            {
                "t": 4,
                "actions": ([[0.85, -0.5, 0.2, 0.0]] * 8) if snap else ([[0.02, 0.11, 0.2, 0.0]] * 8),
                "latency_s": 0.145 if snap else 0.024,
                "wall_s": 0.155 if snap else 0.027,
            },
        ]
        (root / rec_rel / "chunks.jsonl").write_text("\n".join(json.dumps(r) for r in ch_rows) + "\n", encoding="utf-8")

        act_rows = [{"run_id": "r1", "dim_labels": ["x", "y", "z", "gripper"]}]
        for step in range(8):
            val = [0.85, -0.5, 0.2, 0.0] if (snap and step >= 4) else [0.01 * step, 0.1, 0.2, 0.0]
            act_rows.append({"step": step, "action": val})
        (root / act_rel).write_text("\n".join(json.dumps(r) for r in act_rows) + "\n", encoding="utf-8")

        log_path = root / "cubepick_eval.json"
        log_path.write_text(
            json.dumps(
                {
                    "version": 3,
                    "status": "success",
                    "eval": {
                        "task": "cubepick-reach",
                        "policy": "pi05",
                        "embodiment": "so101",
                        "created": "2026-12-10T00:00:00Z",
                        "inspect_robots_version": "1.0.0",
                        "embodiment_info": {"control_hz": 20},
                    },
                    "results": {"total_scenes": 1, "total_trials": 1, "metrics": {"success": 1.0 if succ_e0 else 0.0}},
                    "stats": {"started_at": "2026-12-10", "completed_at": "2026-12-10", "duration_s": 1.0, "total_steps": 8},
                    "samples": [
                        {
                            "scene_id": "cubepick_0",
                            "status": "success",
                            "instruction": "pick red cube",
                            "epochs": [{"success": 1.0 if succ_e0 else 0.0}],
                            "operator_judgements": ["yes" if succ_e0 else "no"],
                            "trial_metadata": [{"actions": act_rel}],
                            "record_dirs": [rec_rel],
                            "termination_reasons": ["goal_reached" if succ_e0 else "timeout"],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        return log_path

    log_a = _make_run(tmp_path / "ir_a", succ_e0=True, snap=False)
    log_b = _make_run(tmp_path / "ir_b", succ_e0=False, snap=True)

    la = load_run_auto(log_a, run_id="a")
    lb = load_run_auto(log_b, run_id="b")
    assert la.run.detected_format == RunFormat.INSPECT_ROBOTS
    assert la.run.tier == IngestionTier.TIER_1_TAP
    assert la.run.episodes[0].has_chunks is True
    assert la.run.episodes[0].action_names == ["x", "y", "z", "gripper"]

    rep, _ = build_comparison_report(la, lb, media_mgr=MediaProxyManager(cache_dir=tmp_path / "c"))
    assert rep.pairs[0].category == PairCategory.REGRESSION
    assert any("Latency" in a.title or "Deadline" in a.title for a in rep.pairs[0].alerts)
    assert any("Chunk Seam" in a.title for a in rep.pairs[0].alerts)


@pytest.mark.asyncio
async def test_live_server_probe_catches_blind_vision_bypass_and_passes_healthy(tmp_path: Path) -> None:
    port_good = _free_port()
    port_blind = _free_port()

    async def _healthy_srv(ws: ServerConnection) -> None:
        await ws.send(pack_openpi_msgpack({"model": "healthy_vla"}))
        async for raw in ws:
            obs = unpack_openpi_msgpack(raw)
            img = obs["observation/image"].astype(np.float32) / 255.0
            # Depends sensitively on RGB channels AND spatial orientation (left/right/top/bottom)!
            r_left = float(img[img.shape[0] // 2 :, : img.shape[1] // 2, 0].mean())
            b_top = float(img[: img.shape[0] // 2, img.shape[1] // 2 :, 2].mean())
            st = obs["observation/state"]
            base_act = np.array([r_left - 0.5, b_top - 0.5, float(st[0]), 0.1, 0.0, 0.2, 0.5], dtype=np.float32)
            chunk = np.tile(base_act, (16, 1))
            await ws.send(pack_openpi_msgpack({"actions": chunk}))

    async def _blind_srv(ws: ServerConnection) -> None:
        await ws.send(pack_openpi_msgpack({"model": "blind_transformers_bug"}))
        async for raw in ws:
            _ = unpack_openpi_msgpack(raw)
            # Mimics openvla#346: returns identical plausible constant action regardless of image!
            chunk = np.tile(np.array([0.096, 0.107, -0.002, 0.0, 0.0, 0.0, 1.0], dtype=np.float32), (8, 1))
            await ws.send(pack_openpi_msgpack({"actions": chunk}))

    preview_png = tmp_path / "preview.png"
    async with ws_serve(_healthy_srv, "127.0.0.1", port_good, compression=None, max_size=None):
        rep_good = await run_live_server_probe(
            ProbeConfig(target_uri=f"ws://127.0.0.1:{port_good}", latency_trials=5, save_preview=preview_png)
        )
        assert rep_good.passed is True
        assert rep_good.chunk_shape == (16, 7)
        assert preview_png.exists()

    async with ws_serve(_blind_srv, "127.0.0.1", port_blind, compression=None, max_size=None):
        rep_blind = await run_live_server_probe(
            ProbeConfig(target_uri=f"ws://127.0.0.1:{port_blind}", latency_trials=4)
        )
        assert rep_blind.passed is False
        vb = next(c for c in rep_blind.checks if c.check_id == "vision_bypass")
        assert vb.status == "FAIL"
