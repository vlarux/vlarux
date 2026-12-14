from __future__ import annotations

import asyncio
import io
import socket
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from typer.testing import CliRunner
from websockets.asyncio.client import connect as ws_connect
from websockets.asyncio.server import ServerConnection
from websockets.asyncio.server import serve as ws_serve

from vlarux.adapters.detect import load_run_auto
from vlarux.cli import app as cli_app
from vlarux.forensics.engine import _audit_checkpoint_contracts, _compute_chunk_seam_metrics
from vlarux.ir.models import (
    ActionChunkRecord,
    CheckpointContract,
    EpisodeTelemetry,
    IngestionTier,
    NormStatSummary,
)
from vlarux.media.xpl_rgb1 import XPL_RGB1_SEGMENT, has_xpl_rgb1_marker
from vlarux.tap.codecs import pack_allenai_msgpack, unpack_allenai_msgpack
from vlarux.tap.proxy import TapProxyConfig, run_tap_proxy


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_xpl_rgb1_marker_scanner_and_nul_padding() -> None:
    buf = io.BytesIO()
    Image.fromarray(np.full((16, 16, 3), 128, dtype=np.uint8)).save(buf, format="JPEG")
    plain_jpeg = buf.getvalue()
    assert has_xpl_rgb1_marker(plain_jpeg) is False

    # Insert exact 12-byte XPL-RGB1 COM segment right after SOI (FF D8) + add HDF5 NUL padding!
    marked = plain_jpeg[:2] + XPL_RGB1_SEGMENT + plain_jpeg[2:] + b"\x00\x00\x00\x00"
    assert has_xpl_rgb1_marker(marked) is True
    assert has_xpl_rgb1_marker(b"not a jpeg\x00\x00") is False


def test_hf_bookkeeping_zero_std_suppressed_real_action_flagged() -> None:
    ckpt = CheckpointContract(
        path="mock",
        ecosystem="lerobot",
        norm_stats={
            "task_index": NormStatSummary(feature_key="task_index", mean=[0.0], std=[0.0], zero_std_dims=[0]),
            "episode_index": NormStatSummary(feature_key="episode_index", mean=[0.0], std=[0.0], zero_std_dims=[0]),
            "action": NormStatSummary(feature_key="action", mean=[0.0, 0.0], std=[0.5, 0.0], zero_std_dims=[1]),
        },
    )
    alerts = _audit_checkpoint_contracts(ckpt, None)
    titles = [a.title for a in alerts]
    assert not any("task_index" in t or "episode_index" in t for t in titles)
    assert any("`action`" in t and "[1]" in t for t in titles)


def test_overlap_chunk_seam_zero_fp_on_gripper_open_and_detects_real_snap() -> None:
    # Normal clean policy: 1-frame gripper transition where overlap steps agree closely
    clean_chunks = [
        ActionChunkRecord(
            step_index=0,
            timestamp_s=0.0,
            executed_steps=4,
            chunk=[
                [0.0, 0.0, 0.1],
                [0.02, 0.0, 0.1],
                [0.04, 0.0, 0.1],
                [0.06, 0.0, 0.1],
                [0.08, 0.0, 0.1],
                [0.10, 0.0, 0.85],
                [0.12, 0.0, 0.85],
                [0.14, 0.0, 0.85],
            ],
        ),
        ActionChunkRecord(
            step_index=4,
            timestamp_s=0.2,
            executed_steps=4,
            chunk=[
                [0.08, 0.0, 0.85],
                [0.10, 0.0, 0.85],
                [0.12, 0.0, 0.85],
                [0.14, 0.0, 0.85],
            ],
        ),
    ]
    _, clean_alerts = _compute_chunk_seam_metrics(EpisodeTelemetry(episode_uid="a", chunks=clean_chunks), "A", "p0")
    assert len(clean_alerts) == 0

    # Broken policy: sustained multimodal snap across full overlap horizon
    broken_chunks = [
        ActionChunkRecord(
            step_index=0,
            timestamp_s=0.0,
            executed_steps=4,
            chunk=[[0.0, 0.0, 0.0]] * 8,
        ),
        ActionChunkRecord(
            step_index=4,
            timestamp_s=0.2,
            executed_steps=4,
            chunk=[[0.65, -0.45, 0.0]] * 8,
        ),
    ]
    _, bad_alerts = _compute_chunk_seam_metrics(EpisodeTelemetry(episode_uid="b", chunks=broken_chunks), "B", "p0")
    assert len(bad_alerts) == 1


@pytest.mark.asyncio
async def test_allenai_ws_tap_codec_and_episode_reset_split(tmp_path: Path) -> None:
    up_port = _free_port()
    tap_port = _free_port()

    async def _mock_allenai_srv(ws: ServerConnection) -> None:
        async for raw in ws:
            msg = unpack_allenai_msgpack(raw)
            mtype = msg.get("type")
            if mtype in ("episode_start", "reset"):
                await ws.send(pack_allenai_msgpack({"type": "episode_ready", "payload": {}, "seq": msg["seq"], "timestamp": 0.0}))
            else:
                chunk = np.full((8, 7), 0.25, dtype=np.float32)
                await ws.send(
                    pack_allenai_msgpack(
                        {"type": "action", "payload": {"actions": chunk, "infer_ms": 14.2}, "seq": msg["seq"], "timestamp": 0.1}
                    )
                )

    trace_dir = tmp_path / "allenai_tap.vlarux"
    stop_ev = asyncio.Event()
    ready_ev = asyncio.Event()

    buf = io.BytesIO()
    Image.fromarray(np.full((64, 64, 3), 90, dtype=np.uint8)).save(buf, format="PNG")
    png_bytes = buf.getvalue()

    async with ws_serve(_mock_allenai_srv, "127.0.0.1", up_port, compression=None, max_size=None):
        tap_task = asyncio.create_task(
            run_tap_proxy(
                TapProxyConfig(
                    target_uri=f"ws://127.0.0.1:{up_port}",
                    listen_host="127.0.0.1",
                    listen_port=tap_port,
                    output_dir=trace_dir,
                    codec_name="allenai_ws",
                    control_hz=20.0,
                ),
                stop_event=stop_ev,
                ready_event=ready_ev,
            )
        )
        await ready_ev.wait()

        async with ws_connect(f"ws://127.0.0.1:{tap_port}", compression=None, max_size=None) as cli:
            for ep in range(2):
                reset_type = "episode_start" if ep == 0 else "reset"
                await cli.send(pack_allenai_msgpack({"type": reset_type, "payload": {"task": f"task_{ep}"}, "seq": ep * 10, "timestamp": 0.0}))
                _ = await cli.recv()
                for s in range(3):
                    req = {
                        "type": "observation",
                        "payload": {
                            "prompt": f"task_{ep}",
                            "state": np.zeros((7,), dtype=np.float32),
                            "images": {"front": {"format": "png", "data": png_bytes}},
                        },
                        "seq": ep * 10 + s + 1,
                        "timestamp": s * 0.05,
                    }
                    await cli.send(pack_allenai_msgpack(req))
                    resp = unpack_allenai_msgpack(await cli.recv())
                    assert resp["payload"]["actions"].shape == (8, 7)

        stop_ev.set()
        stats = await tap_task

    assert stats.episodes_saved == 2
    loaded = load_run_auto(trace_dir, run_id="ai_tap")
    assert loaded.run.tier == IngestionTier.TIER_1_TAP
    assert len(loaded.run.episodes) == 2
    assert loaded.run.episodes[0].has_chunks is True
    assert len(loaded.run.episodes[0].cameras) == 1


def test_cli_ci_gate_version_errors_and_bundle_redaction(tmp_path: Path) -> None:
    """Self-contained CLI E2E suite (runs in CI without gitignored fixtures_real/)."""
    import av

    def _tiny_mp4(dst: Path, rgb: tuple[int, int, int]) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        with av.open(str(dst), mode="w") as c:
            s = c.add_stream("libx264", rate=20)
            s.width = 64
            s.height = 48
            s.pix_fmt = "yuv420p"
            for i in range(10):
                arr = np.full((48, 64, 3), rgb, dtype=np.uint8)
                arr[8:24, 4 + i * 3 : 14 + i * 3] = (240, 240, 240)
                for pkt in s.encode(av.VideoFrame.from_ndarray(arr, format="rgb24")):
                    c.mux(pkt)
            for pkt in s.encode():
                c.mux(pkt)

    runner = CliRunner()

    # 1. --version & -V work cleanly
    for flag in ("--version", "-V"):
        r_ver = runner.invoke(cli_app, [flag])
        assert r_ver.exit_code == 0
        assert "vlarux " in r_ver.stdout

    # 2. Nonexistent path & empty folder return exit 1 with friendly error (NO raw traceback!)
    r_miss = runner.invoke(cli_app, ["diff", str(tmp_path / "nope_a"), str(tmp_path / "nope_b"), "--summary-only"])
    assert r_miss.exit_code == 1
    assert "Traceback" not in r_miss.output

    empty_dir = tmp_path / "empty_dir"
    empty_dir.mkdir()
    r_empty = runner.invoke(cli_app, ["diff", str(empty_dir), str(empty_dir), "--summary-only"])
    assert r_empty.exit_code == 1
    assert "Supported formats" in r_empty.output
    assert "Traceback" not in r_empty.output

    # 3. Invalid --codec and bad --listen port fail cleanly before printing listening banner
    r_bad_codec = runner.invoke(cli_app, ["tap", "--target", "ws://127.0.0.1:8000", "--codec", "invalid"])
    assert r_bad_codec.exit_code != 0
    assert "Listening:" not in r_bad_codec.output

    r_bad_port = runner.invoke(cli_app, ["tap", "--target", "ws://127.0.0.1:8000", "--listen", "127.0.0.1:notaport"])
    assert r_bad_port.exit_code == 1
    assert "Listening:" not in r_bad_port.output

    # 4. Scored regression run -> --ci-gate exits 2, --md-out writes valid Markdown, Rich brackets preserved!
    run_a = tmp_path / "ovla_a"
    run_b = tmp_path / "ovla_b"
    for ep in range(4):
        _tiny_mp4(run_a / f"2026--episode={ep}--success=True--task=pick_red.mp4", (230, 35, 35))
        # Swap RGB->BGR on Run B + mark Fail to trigger BOTH regression & CRITICAL [visual_sensor] alert!
        _tiny_mp4(run_b / f"2026--episode={ep}--success=False--task=pick_red.mp4", (35, 35, 230))

    md_out = tmp_path / "pr_summary.md"
    res_fail = runner.invoke(
        cli_app,
        ["diff", str(run_a), str(run_b), "--ci-gate", "--md-out", str(md_out)],
    )
    assert res_fail.exit_code == 3
    assert "INSUFFICIENT" in res_fail.output
    assert "[visual_sensor]" in res_fail.output  # Rich must NOT swallow literal category brackets!
    assert md_out.exists()
    md_text = md_out.read_text(encoding="utf-8")
    assert "## vlarux Regression Diff" in md_text
    assert "PASS→FAIL" in md_text

    # Self-comparison must never satisfy a release check
    res_ok = runner.invoke(
        cli_app,
        ["diff", str(run_a), str(run_a), "--ci-gate", "--no-fail-on-critical"],
    )
    assert res_ok.exit_code == 3

    # 5. Unscored visual diff prints "Unscored" instead of "0.0% (0/0)"
    u_a = tmp_path / "u_a.mp4"
    u_b = tmp_path / "u_b.mp4"
    _tiny_mp4(u_a, (200, 60, 40))
    _tiny_mp4(u_b, (40, 200, 60))
    r_uns = runner.invoke(cli_app, ["diff", str(u_a), str(u_b), "--summary-only"])
    assert r_uns.exit_code == 0
    assert "Unscored" in r_uns.output
    assert "(0/0" not in r_uns.output

    # 6. `vlarux bundle` redacts local workspace paths by default!
    bundle_out = tmp_path / "shareable.html"
    r_bun = runner.invoke(cli_app, ["bundle", str(run_a), str(run_b), "-o", str(bundle_out)])
    assert r_bun.exit_code == 0
    html_text = bundle_out.read_text(encoding="utf-8")
    assert "window.__VLARUX_BUNDLE__=" in html_text
    assert str(tmp_path.resolve()) not in html_text
    assert tmp_path.resolve().as_posix() not in html_text
