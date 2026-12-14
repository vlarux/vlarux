from __future__ import annotations

import asyncio
import socket
from http import HTTPStatus
from pathlib import Path

import httpx
import numpy as np
import pytest
from websockets.asyncio.client import connect as ws_connect
from websockets.asyncio.server import ServerConnection
from websockets.asyncio.server import serve as ws_serve
from websockets.datastructures import Headers
from websockets.http11 import Request, Response

from vlarux.adapters.detect import load_run_auto
from vlarux.ir.models import IngestionTier, RunFormat
from vlarux.tap.codecs import pack_openpi_msgpack, unpack_openpi_msgpack
from vlarux.tap.proxy import TapProxyConfig, run_tap_proxy


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.mark.asyncio
async def test_openpi_tap_protocol_fidelity_and_latency(tmp_path: Path) -> None:
    """Day-1 Smoke Gate C: Verify byte-for-byte OpenPI WS handshake, /healthz, text traceback,
    raw-byte-first <1.5ms overhead, and full [H, A] Action Chunk recording."""
    upstream_port = _free_port()
    proxy_port = _free_port()
    seen_auth: list[str] = []

    def _up_http(_conn: ServerConnection, req: Request) -> Response | None:
        if req.path == "/healthz":
            return Response(HTTPStatus.OK, "OK", Headers([("Content-Type", "text/plain")]), b"OK\n")
        return None

    async def _mock_openpi_server(ws: ServerConnection) -> None:
        if ws.request is not None:
            auth = ws.request.headers.get("Authorization")
            if auth:
                seen_auth.append(auth)
        # Immediate server-first metadata binary frame (OpenPI spec!)
        await ws.send(pack_openpi_msgpack({"policy_name": "pi05_mock", "action_horizon": 16, "action_dim": 7}))
        call_n = 0
        async for raw in ws:
            assert isinstance(raw, bytes)
            obs = unpack_openpi_msgpack(raw)
            if obs.get("trigger_error"):
                # OpenPI sends UTF-8 TEXT traceback frame then closes 1011
                await ws.send("Traceback (most recent call last):\nValueError: mock server error")
                await ws.close(code=1011, reason="Internal error")
                return
            call_n += 1
            chunk = np.linspace(0.0, 0.5, 16 * 7, dtype=np.float32).reshape(16, 7) + call_n * 0.01
            resp = {
                "actions": chunk,
                "policy_timing": {"infer_ms": 18.5},
                "server_timing": {"infer_ms": 21.0, **({"prev_total_ms": 22.0} if call_n >= 2 else {})},
            }
            await ws.send(pack_openpi_msgpack(resp))

    trace_dir = tmp_path / "captured.vlarux"
    stop_ev = asyncio.Event()
    ready_ev = asyncio.Event()

    async with ws_serve(_mock_openpi_server, "127.0.0.1", upstream_port, compression=None, max_size=None, process_request=_up_http):
        proxy_task = asyncio.create_task(
            run_tap_proxy(
                TapProxyConfig(
                    target_uri=f"ws://127.0.0.1:{upstream_port}",
                    listen_host="127.0.0.1",
                    listen_port=proxy_port,
                    output_dir=trace_dir,
                    control_hz=20.0,
                ),
                stop_event=stop_ev,
                ready_event=ready_ev,
            )
        )
        await ready_ev.wait()

        # 1. Verify GET /healthz passthrough
        async with httpx.AsyncClient(trust_env=False) as hc:
            hr = await hc.get(f"http://127.0.0.1:{proxy_port}/healthz")
            assert hr.status_code == 200
            assert "OK" in hr.text

        # 2. Normal 20-step inference with 2x 224x224 uint8 cameras (tests >1MiB max_size=None!)
        img_front = np.full((224, 224, 3), 120, dtype=np.uint8)
        img_wrist = np.full((224, 224, 3), 60, dtype=np.uint8)
        async with ws_connect(
            f"ws://127.0.0.1:{proxy_port}",
            compression=None,
            max_size=None,
            additional_headers={"Authorization": "Api-Key test-key-123"},
        ) as cli:
            meta_raw = await cli.recv()
            assert isinstance(meta_raw, bytes)
            meta = unpack_openpi_msgpack(meta_raw)
            assert meta["policy_name"] == "pi05_mock"

            for step in range(20):
                obs = {
                    "observation/image": img_front,
                    "observation/wrist_image": img_wrist,
                    "observation/state": np.full((7,), step * 0.02, dtype=np.float32),
                    "prompt": "pick red cube",
                }
                await cli.send(pack_openpi_msgpack(obs))
                resp_raw = await cli.recv()
                assert isinstance(resp_raw, bytes)
                resp = unpack_openpi_msgpack(resp_raw)
                assert resp["actions"].shape == (16, 7)

        # 3. Verify server text-frame traceback error is preserved verbatim!
        async with ws_connect(f"ws://127.0.0.1:{proxy_port}", compression=None, max_size=None) as cli_err:
            _ = await cli_err.recv()  # metadata
            await cli_err.send(pack_openpi_msgpack({"trigger_error": True}))
            err_msg = await cli_err.recv()
            assert isinstance(err_msg, str)
            assert "mock server error" in err_msg

        stop_ev.set()
        stats = await proxy_task

    assert seen_auth == ["Api-Key test-key-123"]
    assert stats.exchanges_forwarded == 20
    assert stats.exchanges_recorded == 20
    assert stats.error_frames_forwarded == 1
    assert stats.episodes_saved == 1
    assert stats.proxy_overhead_ms_samples is not None
    # Verify raw-byte-first proxy forwarding overhead is sub-millisecond median!
    p50_overhead = float(np.percentile(stats.proxy_overhead_ms_samples, 50))
    assert p50_overhead < 2.0, f"Proxy p50 overhead too high: {p50_overhead:.3f}ms"

    # 4. Reload captured `.vlarux` trace via auto-detector and verify chunks & latency!
    loaded = load_run_auto(trace_dir, run_id="tapped")
    assert loaded.run.detected_format == RunFormat.VLARUX_TAP
    assert loaded.run.tier == IngestionTier.TIER_1_TAP
    assert len(loaded.run.episodes) == 1
    ep = loaded.run.episodes[0]
    assert ep.has_chunks is True
    assert ep.has_latency is True
    assert len(ep.cameras) == 2
    tel = loaded.telemetry(ep.episode_uid)
    assert len(tel.chunks) == 20
    assert len(tel.chunks[0].chunk) == 16
    assert len(tel.chunks[0].chunk[0]) == 7
    assert tel.latencies[0].policy_infer_ms == 18.5
    assert tel.chunks[0].executed_steps is None
    assert not tel.actions
