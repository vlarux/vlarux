from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import json
import sqlite3
import struct
from pathlib import Path

import av
import numpy as np
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner
from websockets.asyncio.client import connect as ws_connect
from websockets.asyncio.server import ServerConnection
from websockets.asyncio.server import serve as ws_serve

from vlarux.adapters.base import load_json_tolerant
from vlarux.adapters.checkpoint import inspect_checkpoint, read_safetensors_numpy
from vlarux.adapters.detect import load_run_auto
from vlarux.adapters.mp4_folder import _parse_openvla_txt_outcomes
from vlarux.bundle.exporter import export_static_html_bundle
from vlarux.cli import app as cli_app
from vlarux.forensics.engine import (
    _audit_checkpoint_contracts,
    _compute_chunk_seam_metrics,
    build_comparison_report,
)
from vlarux.ir.models import (
    ActionChunkRecord,
    CheckpointContract,
    EpisodeOutcome,
    EpisodePairSummary,
    EpisodeRecord,
    EpisodeTelemetry,
    IngestionTier,
    NormStatSummary,
    PairCategory,
    RunFormat,
    RunRecord,
)
from vlarux.media.proxy import MediaProxyManager, probe_video
from vlarux.probe.canary import ProbeConfig, run_live_server_probe
from vlarux.server.app import ComparisonSession, create_app
from vlarux.stats.regression import (
    compute_statistical_verdict,
    exact_mcnemar_p,
    stratified_conditional_hypergeom_p,
)
from vlarux.tap.codecs import _safe_ndarray_from_wire, pack_openpi_msgpack, unpack_openpi_msgpack
from vlarux.tap.proxy import TapProxyConfig, run_tap_proxy


def _make_tiny_mp4(path: Path, n_frames: int = 12, color: tuple[int, int, int] = (200, 40, 40)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(path), mode="w") as container:
        stream = container.add_stream("libx264", rate=20)
        stream.width = 96
        stream.height = 64
        stream.pix_fmt = "yuv420p"
        for i in range(n_frames):
            img = np.zeros((64, 96, 3), dtype=np.uint8)
            img[:, :] = color
            x0 = min(80, 4 + i * 5)
            img[16:40, x0 : x0 + 12] = (240, 240, 240)
            frame = av.VideoFrame.from_ndarray(img, format="rgb24")
            for pkt in stream.encode(frame):
                container.mux(pkt)
        for pkt in stream.encode():
            container.mux(pkt)


def test_spa_and_media_proxy_path_traversal_and_cors_and_range_suffix(tmp_path: Path) -> None:
    secret_txt = tmp_path / "secret.txt"
    secret_txt.write_text("TOP_SECRET_MARKER", encoding="utf-8")
    secret_mp4 = tmp_path / "secret.mp4"
    secret_mp4.write_bytes(b"0123456789")

    vid_a = tmp_path / "run_a" / "ep0.mp4"
    vid_b = tmp_path / "run_b" / "ep0.mp4"
    _make_tiny_mp4(vid_a, n_frames=8, color=(200, 40, 40))
    _make_tiny_mp4(vid_b, n_frames=8, color=(40, 200, 40))

    cache_dir = tmp_path / "sub" / "cache"
    mgr = MediaProxyManager(cache_dir=cache_dir)
    la = load_run_auto(vid_a.parent, run_id="a")
    lb = load_run_auto(vid_b.parent, run_id="b")
    rep, tel = build_comparison_report(la, lb, media_mgr=mgr)

    app = create_app(ComparisonSession(report=rep, telemetry_cache=tel, media_mgr=mgr))
    client = TestClient(app)

    # 1. Arbitrary absolute path / Windows drive path traversal MUST be rejected
    abs_posix = secret_txt.resolve().as_posix()
    resp_abs = client.get(f"/{abs_posix}")
    assert resp_abs.status_code in (400, 403, 404)
    assert "TOP_SECRET_MARKER" not in resp_abs.text

    # 2. Percent-encoded backslash traversal on /api/videos/{video_id}.mp4 MUST return 404
    resp_vid_trav = client.get("/api/videos/..%5C..%5Csecret.mp4")
    assert resp_vid_trav.status_code == 404
    assert b"0123456789" not in resp_vid_trav.content

    # 3. CORS blocks untrusted origins while permitting localhost
    r_evil = client.get("/api/health", headers={"Origin": "https://evil.example.com"})
    assert r_evil.status_code == 200
    assert "access-control-allow-origin" not in {k.lower() for k in r_evil.headers}

    r_local = client.get("/api/health", headers={"Origin": "http://127.0.0.1:8765"})
    assert r_local.status_code == 200
    assert r_local.headers.get("access-control-allow-origin") == "http://127.0.0.1:8765"

    # 4. RFC 9110 suffix range `Range: bytes=-4` serves last 4 bytes
    vid_id = rep.pairs[0].episode_a.cameras[0].proxy_video_id  # type: ignore[union-attr]
    assert vid_id is not None
    proxy_p = mgr.resolve_proxy_path(vid_id)
    raw_bytes = proxy_p.read_bytes()
    r_suf = client.get(f"/api/videos/{vid_id}.mp4", headers={"Range": "bytes=-4"})
    assert r_suf.status_code == 206
    assert r_suf.content == raw_bytes[-4:]
    assert r_suf.headers["content-range"] == f"bytes {len(raw_bytes) - 4}-{len(raw_bytes) - 1}/{len(raw_bytes)}"

    # 5. BundleRequest parameter bounds reject invalid CRF / max_episodes
    r_bad_bundle = client.post("/api/bundle", json={"crf": 999, "max_episodes": 0})
    assert r_bad_bundle.status_code == 422


def test_nan_telemetry_never_500s_api_and_flags_actuator_alert(tmp_path: Path) -> None:
    dir_a = tmp_path / "a"
    dir_b = tmp_path / "b"
    dir_a.mkdir()
    dir_b.mkdir()
    (dir_a / "task_ep0_success.jsonl").write_text(
        "\n".join(json.dumps({"timestamp": i * 0.05, "action": [0.1 * i, 0.2]}) for i in range(15)) + "\n",
        encoding="utf-8",
    )
    # Include NaN / Inf in Run B actions
    b_lines = []
    for i in range(15):
        if i == 5:
            b_lines.append('{"timestamp": 0.25, "action": [NaN, Infinity]}')
        else:
            b_lines.append(json.dumps({"timestamp": i * 0.05, "action": [0.1 * i + 0.5, -0.2]}))
    (dir_b / "task_ep0_fail.jsonl").write_text("\n".join(b_lines) + "\n", encoding="utf-8")

    mgr = MediaProxyManager(cache_dir=tmp_path / "cache")
    rep, tel = build_comparison_report(load_run_auto(dir_a, "a"), load_run_auto(dir_b, "b"), media_mgr=mgr)
    assert any("NaN" in a.title for a in rep.pairs[0].alerts)

    app = create_app(ComparisonSession(report=rep, telemetry_cache=tel, media_mgr=mgr))
    client = TestClient(app)

    r_comp = client.get("/api/comparison")
    assert r_comp.status_code == 200
    parsed_comp = json.loads(r_comp.text)
    assert parsed_comp["pairs"][0]["peak_divergence_score"] >= 0.0

    pair_id = rep.pairs[0].pair_id
    r_tel = client.get(f"/api/pairs/{pair_id}/telemetry")
    assert r_tel.status_code == 200
    parsed_tel = json.loads(r_tel.text)
    assert parsed_tel["b"]["actions"][5] == [None, None]


@pytest.mark.asyncio
async def test_tap_proxy_backpressure_no_deadlock_concurrent_clients_and_close_1006(tmp_path: Path) -> None:
    # Upstream mock OpenPI server that supports concurrent clients & abnormal disconnect on flag
    async def mock_policy(ws: ServerConnection) -> None:
        await ws.send(pack_openpi_msgpack({"policy": "mock_concurrent"}))
        async for raw in ws:
            req = unpack_openpi_msgpack(bytes(raw))
            if req.get("trigger_abrupt_drop"):
                # Force unclean TCP drop (code 1006 on client)
                if ws.transport is not None:
                    ws.transport.abort()
                return
            resp = {
                "actions": np.zeros((4, 3), dtype=np.float32),
                "policy_timing": {"infer_ms": 2.0},
                "server_timing": {"infer_ms": 2.1, "prev_total_ms": 2.5},
            }
            await ws.send(pack_openpi_msgpack(resp))

    upstream = await ws_serve(mock_policy, "127.0.0.1", 0, compression=None, max_size=None)
    up_port = upstream.sockets[0].getsockname()[1]

    # Pick free tap port
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        tap_port = s.getsockname()[1]

    stop_ev = asyncio.Event()
    ready_ev = asyncio.Event()
    trace_dir = tmp_path / "concurrent.vlarux"
    cfg = TapProxyConfig(
        target_uri=f"ws://127.0.0.1:{up_port}",
        listen_host="127.0.0.1",
        listen_port=tap_port,
        output_dir=trace_dir,
        codec_name="openpi_ws",
        max_queue_size=2,  # Force aggressive backpressure drops!
        save_videos=True,
    )
    proxy_task = asyncio.create_task(run_tap_proxy(cfg, stop_event=stop_ev, ready_event=ready_ev))
    await asyncio.wait_for(ready_ev.wait(), timeout=5.0)

    async def _run_client(client_idx: int, n_steps: int, trigger_drop: bool = False) -> None:
        async with ws_connect(f"ws://127.0.0.1:{tap_port}", compression=None, max_size=None) as ws:
            _meta = await ws.recv()
            img = np.full((32, 32, 3), 50 + client_idx * 40, dtype=np.uint8)
            for step in range(n_steps):
                req = {
                    "prompt": f"worker_{client_idx}",
                    "observation/image": img,
                    "observation/state": np.full((3,), step * 0.02, dtype=np.float32),
                }
                await ws.send(pack_openpi_msgpack(req))
                _ = await ws.recv()
            if trigger_drop:
                await ws.send(pack_openpi_msgpack({"trigger_abrupt_drop": True}))
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(ws.recv(), timeout=2.0)

    try:
        # Run 2 concurrent workers simultaneously + 1 abrupt-drop client
        await asyncio.gather(_run_client(0, 6), _run_client(1, 6))
        await _run_client(2, 2, trigger_drop=True)
    finally:
        stop_ev.set()
        stats = await asyncio.wait_for(proxy_task, timeout=10.0)
        upstream.close()
        await upstream.wait_closed()

    # Must terminate cleanly without deadlock and produce <= 3 intact episodes (NOT 12 shattered 1-step eps!)
    assert stats.exchanges_forwarded == 14
    assert 1 <= stats.episodes_saved <= 3


def test_media_proxy_concurrent_build_custom_width_and_pyav_crf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "src.mp4"
    _make_tiny_mp4(src, n_frames=12)

    mgr = MediaProxyManager(cache_dir=tmp_path / "cache")
    vid_id = mgr.register_video(src, max_width=64, crf=30)

    # Concurrent threads resolving the same unbuilt video_id must never collide or leave .tmp.mp4 files
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        paths = list(pool.map(lambda _: mgr.resolve_proxy_path(vid_id), range(6)))

    assert len({p.resolve() for p in paths}) == 1
    pr = probe_video(paths[0])
    assert pr.width <= 64
    assert not list((tmp_path / "cache").glob("*.tmp.mp4"))

    # Test PyAV fallback respects custom crf when ffmpeg is absent
    monkeypatch.setattr("vlarux.media.proxy._find_ffmpeg", lambda: None)
    mgr_pyav = MediaProxyManager(cache_dir=tmp_path / "cache_pyav")
    _, pyav_out = mgr_pyav.get_or_build_proxy(src, max_width=64, crf=34)
    assert pyav_out.is_file()
    assert probe_video(pyav_out).width <= 64


def test_stats_large_n_mcnemar_and_unpaired_verdict_and_unscored_dup() -> None:
    # 1. No OverflowError on large N >= 1024
    p_eq = exact_mcnemar_p(512, 513)
    p_skew = exact_mcnemar_p(600, 500)
    assert 0.9 < p_eq <= 1.0
    assert 0.0 < p_skew < 0.01

    # 2. Paired improvement with extra failed unpaired Run B episodes MUST NOT say SIGNIFICANT REGRESSION
    eps_a = [
        EpisodeRecord(episode_uid=f"a::{i}", pair_key=f"t::ep{i:04d}", episode_index=i, outcome=EpisodeOutcome.FAIL, success=False)
        for i in range(10)
    ]
    eps_b = [
        EpisodeRecord(episode_uid=f"b::{i}", pair_key=f"t::ep{i:04d}", episode_index=i, outcome=EpisodeOutcome.SUCCESS, success=True)
        for i in range(10)
    ] + [
        EpisodeRecord(episode_uid=f"b::u{j}", pair_key=f"t::unpaired{j}", episode_index=100 + j, outcome=EpisodeOutcome.FAIL, success=False)
        for j in range(30)
    ]
    # Note: overall SR_A = 0%, SR_B = 10/40 = 25% — let's make overall SR_B < SR_A with 5 A-pass/B-pass + 10 A-fail/B-pass + 30 unpaired B fails
    eps_a2 = [
        EpisodeRecord(episode_uid=f"a::p{i}", pair_key=f"t::p{i}", episode_index=i, outcome=EpisodeOutcome.SUCCESS, success=True)
        for i in range(10)
    ] + [
        EpisodeRecord(episode_uid=f"a::f{i}", pair_key=f"t::f{i}", episode_index=20 + i, outcome=EpisodeOutcome.FAIL, success=False)
        for i in range(10)
    ]
    eps_b2 = [
        EpisodeRecord(episode_uid=f"b::p{i}", pair_key=f"t::p{i}", episode_index=i, outcome=EpisodeOutcome.SUCCESS, success=True)
        for i in range(10)
    ] + [
        EpisodeRecord(episode_uid=f"b::f{i}", pair_key=f"t::f{i}", episode_index=20 + i, outcome=EpisodeOutcome.SUCCESS, success=True)
        for i in range(10)
    ] + [
        EpisodeRecord(episode_uid=f"b::u{j}", pair_key=f"t::u{j}", episode_index=100 + j, outcome=EpisodeOutcome.FAIL, success=False)
        for j in range(50)
    ]
    for episode in eps_a2 + eps_b2:
        episode.seed = episode.episode_index
    pairs2 = [
        EpisodePairSummary(comparison_basis="task_seed", pair_id=f"pp{i}", pair_key=f"t::p{i}", task_name="t", episode_index=i, category=PairCategory.BOTH_PASS, episode_a=eps_a2[i], episode_b=eps_b2[i])
        for i in range(10)
    ] + [
        EpisodePairSummary(comparison_basis="task_seed", pair_id=f"fp{i}", pair_key=f"t::f{i}", task_name="t", episode_index=20 + i, category=PairCategory.IMPROVEMENT, episode_a=eps_a2[10 + i], episode_b=eps_b2[10 + i])
        for i in range(10)
    ]
    ra = RunRecord(run_id="a", label="A", source_path="a", detected_format=RunFormat.MP4_FOLDER, tier=IngestionTier.TIER_0A_VIDEO, episodes=eps_a2)
    rb = RunRecord(run_id="b", label="B", source_path="b", detected_format=RunFormat.MP4_FOLDER, tier=IngestionTier.TIER_0A_VIDEO, episodes=eps_b2)
    verdict = compute_statistical_verdict(ra, rb, pairs2)
    assert verdict.delta_pp == 50
    assert verdict.overall_delta_pp < 0  # overall unpaired delta is negative (20/70 < 10/20)
    assert verdict.a_fail_b_pass == 10 and verdict.a_pass_b_fail == 0
    assert verdict.verdict_label == "SIGNIFICANT IMPROVEMENT"

    # 3. Unscored visual diff never triggers duplicate_outcome_warning
    unscored_a = [EpisodeRecord(episode_uid="ua", pair_key="t::ep0", num_steps=50)]
    unscored_b = [EpisodeRecord(episode_uid="ub", pair_key="t::ep0", num_steps=50)]
    ru_a = RunRecord(run_id="a", label="A", source_path="a", detected_format=RunFormat.MP4_FOLDER, tier=IngestionTier.TIER_0A_VIDEO, episodes=unscored_a)
    ru_b = RunRecord(run_id="b", label="B", source_path="b", detected_format=RunFormat.MP4_FOLDER, tier=IngestionTier.TIER_0A_VIDEO, episodes=unscored_b)
    v_unscored = compute_statistical_verdict(
        ru_a,
        ru_b,
        [EpisodePairSummary(comparison_basis="task_seed", pair_id="p0", pair_key="t::ep0", task_name="t", episode_index=0, category=PairCategory.PARTIAL, episode_a=unscored_a[0], episode_b=unscored_b[0])],
    )
    assert v_unscored.duplicate_outcome_warning is False
    assert v_unscored.verdict_label == "UNSCORED VISUAL DIFF"
    assert eps_a and eps_b


@pytest.mark.asyncio
async def test_probe_nan_actions_fail_and_invalid_codec_rejected() -> None:
    # 1. Unknown codec fails immediately without connecting
    with pytest.raises(ValueError, match="Unsupported wire codec"):
        await run_live_server_probe(ProbeConfig(target_uri="ws://127.0.0.1:9", codec_name="bogus_codec"))

    # 2. NaN actions must FAIL vision_bypass & two_chunk_continuity (NOT false PASS!)
    async def nan_policy(ws: ServerConnection) -> None:
        await ws.send(pack_openpi_msgpack({"policy": "nan_bug"}))
        async for _ in ws:
            await ws.send(pack_openpi_msgpack({"actions": np.full((4, 3), np.nan, dtype=np.float32)}))

    srv = await ws_serve(nan_policy, "127.0.0.1", 0, compression=None, max_size=None)
    port = srv.sockets[0].getsockname()[1]
    try:
        rep = await run_live_server_probe(
            ProbeConfig(target_uri=f"ws://127.0.0.1:{port}", codec_name="openpi_ws", image_width=32, image_height=32, latency_trials=3)
        )
    finally:
        srv.close()
        await srv.wait_closed()

    by_id = {c.check_id: c.status for c in rep.checks}
    assert by_id["finite_actions"] == "FAIL"
    assert by_id["vision_bypass"] == "FAIL"
    assert by_id["color_orientation_sensitivity"] == "FAIL"
    assert by_id["two_chunk_continuity"] == "FAIL"
    assert rep.passed is False


def test_adapters_hardening_and_edge_cases(tmp_path: Path) -> None:
    # 1. load_json_tolerant handles bare NaN/Infinity/-Infinity without corrupting strings
    jpath = tmp_path / "weird.json"
    jpath.write_text('{"a": NaN, "b": Infinity, "c": -Infinity, "s": "NaN and -Infinity"}', encoding="utf-8")
    parsed = load_json_tolerant(jpath)
    assert parsed == {"a": None, "b": None, "c": None, "s": "NaN and -Infinity"}

    # 2. 0-D scalar safetensors + state_file traversal blocked
    ckpt_dir = tmp_path / "ckpt"
    ckpt_dir.mkdir()
    scalar_bytes = np.array(42.0, dtype="<f4").tobytes()
    header = json.dumps({"action.count": {"dtype": "F32", "shape": [], "data_offsets": [0, 4]}}).encode("utf-8")
    (ckpt_dir / "stats.safetensors").write_bytes(struct.pack("<Q", len(header)) + header + scalar_bytes)
    tensors = read_safetensors_numpy(ckpt_dir / "stats.safetensors")
    assert tensors["action.count"].shape == ()

    (ckpt_dir / "policy_preprocessor.json").write_text(
        json.dumps(
            {
                "steps": [
                    {"registry_name": "normalizer_processor", "state_file": "stats.safetensors", "config": {}},
                    {"registry_name": "normalizer_processor", "state_file": "../../escape.safetensors", "config": {}},
                ]
            }
        ),
        encoding="utf-8",
    )
    contract = inspect_checkpoint(ckpt_dir)
    assert any("Blocked unsafe state_file" in w for w in contract.warnings)

    # 3. AllenAI SQLite inside a '#' path in WAL mode with uncheckpointed rows + traversal blocked
    wal_dir = tmp_path / "eval#1_wal"
    wal_dir.mkdir()
    db_p = wal_dir / "recording-wal.sqlite"
    conn = sqlite3.connect(str(db_p))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE episode_results (sid TEXT, eid TEXT, task_name TEXT, episode_id INT, status TEXT, metrics TEXT, context TEXT, steps INT, elapsed_sec REAL, jsonl_path TEXT, failure_reason TEXT)")
    conn.execute(
        "INSERT INTO episode_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("s1", "e1", "pick", 0, "success", '{"success": true}', '{"task_idx": 0}', 10, 1.0, "../outside.jsonl", None),
    )
    conn.commit()
    try:
        loaded_wal = load_run_auto(wal_dir, run_id="wal")
        assert len(loaded_wal.run.episodes) == 1
        assert loaded_wal.run.episodes[0].success is True
        assert any("Blocked unsafe jsonl_path" in w for w in loaded_wal.run.warnings)
    finally:
        conn.close()

    # 4. Generic table folder with sibling MP4 + action_0..action_10 numeric ordering
    gt_dir = tmp_path / "generic_run"
    gt_dir.mkdir()
    hdr = ["timestamp", "action_name"] + [f"action_{i}" for i in range(11)]
    rows_csv = [",".join(hdr)]
    for t in range(6):
        vals = [f"{t * 0.05:.2f}", "move"] + [str(i + t * 0.1) for i in range(11)]
        rows_csv.append(",".join(vals))
    (gt_dir / "ep0_success.csv").write_text("\n".join(rows_csv) + "\n", encoding="utf-8")
    _make_tiny_mp4(gt_dir / "ep0_success.mp4", n_frames=6)
    loaded_gt = load_run_auto(gt_dir, run_id="gt")
    assert loaded_gt.run.detected_format == RunFormat.GENERIC_TABLE
    assert len(loaded_gt.run.episodes[0].cameras) == 1
    tel_gt = loaded_gt.telemetry(loaded_gt.run.episodes[0].episode_uid)
    assert len(tel_gt.actions[0]) == 11
    # Verify action_2 is at index 2 and action_10 is at index 10 (NOT lexicographical!)
    assert tel_gt.actions[0][2] == pytest.approx(2.0)
    assert tel_gt.actions[0][10] == pytest.approx(10.0)

    # 5. OpenVLA txt parser extracts Task correctly
    ovla_dir = tmp_path / "ovla"
    ovla_dir.mkdir()
    (ovla_dir / "eval.txt").write_text(
        "Episode 3\nTask: pick up the blue mug\nSuccess: True\nEpisode 4\nTask: close drawer\nSuccess: False\n",
        encoding="utf-8",
    )
    parsed_txt = _parse_openvla_txt_outcomes(ovla_dir)
    assert parsed_txt[3] == (True, "pick up the blue mug")
    assert parsed_txt[4] == (False, "close drawer")

    # 6. Forensics: negative executed_steps & bidirectional OpenPI<->LeRobot norm_stats diff
    tel_neg = EpisodeTelemetry(
        episode_uid="u",
        chunks=[
            ActionChunkRecord(step_index=0, timestamp_s=0.0, chunk=[[0.0, 0.0], [0.1, 0.1]], executed_steps=-1),
            ActionChunkRecord(step_index=1, timestamp_s=0.1, chunk=[[0.2, 0.2], [0.3, 0.3]], executed_steps=1),
        ],
    )
    ratio, _ = _compute_chunk_seam_metrics(tel_neg, "B", "p0")
    assert ratio is None  # invalid counts provide no seam evidence

    ck_openpi = CheckpointContract(
        path="a",
        ecosystem="openpi",
        norm_stats={"actions": NormStatSummary(feature_key="actions", norm_mode="MEAN_STD", dim=2, mean=[0.0, 0.0], std=[1.0, 1.0])},
    )
    ck_lerobot = CheckpointContract(
        path="b",
        ecosystem="lerobot",
        norm_stats={"action": NormStatSummary(feature_key="action", norm_mode="MEAN_STD", dim=2, mean=[1.5, 0.0], std=[1.0, 1.0])},
    )
    ck_alerts = _audit_checkpoint_contracts(ck_openpi, ck_lerobot)
    assert any("Mean Drift" in a.title for a in ck_alerts)


def test_r2_tap_codecs_zero_itemsize_dos_and_65d_shape_rejected() -> None:
    # 1. Zero-itemsize U0/S0 44-byte -> 1 GB memory amplification DoS MUST return None cleanly
    assert _safe_ndarray_from_wire(b"", "U0", [256_000_000]) is None
    assert _safe_ndarray_from_wire(b"", "S0", [256_000_000]) is None
    # 2. Complex/object/datetime/string dtypes and >32 dims MUST return None (no crash!)
    assert _safe_ndarray_from_wire(b"\x00" * 16, "c16", [1]) is None
    assert _safe_ndarray_from_wire(b"", "f4", [0] * 65) is None
    assert _safe_ndarray_from_wire(b"\x00" * 4, "f4", [True]) is None
    # 3. Valid numeric float32 wire payload succeeds
    valid = np.array([[1.0, 2.0]], dtype=np.float32)
    decoded = _safe_ndarray_from_wire(valid.tobytes(), "<f4", [1, 2])
    assert decoded is not None and decoded.shape == (1, 2)


def test_r2_lerobot_traversal_template_dos_and_checkpoint_missing_state(tmp_path: Path) -> None:
    # 1. LeRobot eval_info.json `task_group` traversal MUST NOT attach out-of-tree video!
    victim_dir = tmp_path / "victim_0"
    _make_tiny_mp4(victim_dir / "eval_episode_0.mp4", n_frames=6)
    eval_dir = tmp_path / "eval_run"
    eval_dir.mkdir()
    (eval_dir / "eval_info.json").write_text(
        json.dumps(
            {
                "per_task": [
                    {
                        "task_group": "../../victim",
                        "task_id": 0,
                        "metrics": {"successes": [True], "sum_rewards": [1.0], "max_rewards": [1.0], "ep_lens": [6]},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    loaded_eval = load_run_auto(eval_dir, run_id="ev")
    assert len(loaded_eval.run.episodes) == 1
    assert loaded_eval.run.episodes[0].cameras == []

    # 2. LeRobot v3.0 malicious data_path template format-width DoS & unknown keys degrade cleanly
    import pyarrow as pa
    import pyarrow.parquet as pq

    v3_dir = tmp_path / "lerobot_bad_tpl"
    (v3_dir / "meta" / "episodes" / "chunk-000").mkdir(parents=True)
    (v3_dir / "meta" / "info.json").write_text(
        json.dumps(
            {
                "codebase_version": "v3.0",
                "fps": 20,
                "data_path": "{chunk_index:1000000000}.parquet",
                "video_path": "{unknown_key}/v.mp4",
                "features": {"observation.images.front": {"dtype": "video", "shape": [64, 96, 3]}},
            }
        ),
        encoding="utf-8",
    )
    pq.write_table(
        pa.table(
            {
                "episode_index": [0],
                "length": [6],
                "data/chunk_index": [0],
                "data/file_index": [0],
                "videos/observation.images.front/chunk_index": [0],
                "videos/observation.images.front/file_index": [0],
                "videos/observation.images.front/from_timestamp": [0.0],
                "videos/observation.images.front/to_timestamp": [0.3],
            }
        ),
        v3_dir / "meta" / "episodes" / "chunk-000" / "file-000.parquet",
    )
    loaded_v3 = load_run_auto(v3_dir, run_id="v3")
    assert len(loaded_v3.run.episodes) == 1
    assert any("Skipped unsafe LeRobot v3" in w for w in loaded_v3.run.warnings)

    # 3. Checkpoint missing state_file on step 1 (no UnboundLocalError) & step 2 (no stale reuse!)
    ckpt = tmp_path / "ckpt_r2"
    ckpt.mkdir()
    vec_bytes = np.array([1.0, 2.0], dtype="<f4").tobytes()
    hdr = json.dumps({"action.mean": {"dtype": "F32", "shape": [2], "data_offsets": [0, 8]}}).encode("utf-8")
    (ckpt / "real_stats.safetensors").write_bytes(struct.pack("<Q", len(hdr)) + hdr + vec_bytes)
    (ckpt / "policy_preprocessor.json").write_text(
        json.dumps(
            {
                "steps": [
                    {"registry_name": "normalizer_processor", "state_file": "missing_first.safetensors", "config": {}},
                    {
                        "registry_name": "normalizer_processor",
                        "state_file": "real_stats.safetensors",
                        "config": {"norm_map": {"ACTION": "MEAN_STD"}, "features": {"action": {"type": "ACTION"}}},
                    },
                    {
                        "registry_name": "normalizer_processor",
                        "state_file": "missing_second.safetensors",
                        "config": {"norm_map": {"ACTION": "MIN_MAX"}, "features": {"action": {"type": "ACTION"}}},
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    contract = inspect_checkpoint(ckpt)
    assert contract.norm_stats["action"].norm_mode == "MEAN_STD"  # Step 3 did NOT overwrite with stale tensors!
    assert sum("Missing state_file" in w for w in contract.warnings) == 2

    # 4. Safetensors non-dict JSON header, >32-dim shape, and oversized shape are handled safely
    bad_list_sf = tmp_path / "list.safetensors"
    b_hdr = b"[]"
    bad_list_sf.write_bytes(struct.pack("<Q", len(b_hdr)) + b_hdr)
    with pytest.raises(ValueError, match="expected object"):
        read_safetensors_numpy(bad_list_sf)

    bad_dim_sf = tmp_path / "dim65.safetensors"
    d_hdr = json.dumps({"x": {"dtype": "F32", "shape": [0] * 65, "data_offsets": [0, 0]}}).encode("utf-8")
    bad_dim_sf.write_bytes(struct.pack("<Q", len(d_hdr)) + d_hdr)
    assert read_safetensors_numpy(bad_dim_sf) == {}

    huge_sf = tmp_path / "huge.safetensors"
    h_hdr = json.dumps({"x": {"dtype": "F32", "shape": [10_000, 10_000], "data_offsets": [0, 0]}}).encode("utf-8")
    huge_sf.write_bytes(struct.pack("<Q", len(h_hdr)) + h_hdr)
    with pytest.raises(ValueError, match="Oversized tensor shape"):
        read_safetensors_numpy(huge_sf)


def test_r2_nullable_json_adapters_and_duplicate_uid_isolation(tmp_path: Path) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    # 1. `.vlarux` trace with null fps/control_hz, null chunk fields, and duplicate pair_key
    tr = tmp_path / "null_trace.vlarux"
    (tr / "episodes" / "ep0").mkdir(parents=True)
    (tr / "episodes" / "ep1").mkdir(parents=True)
    pq.write_table(pa.table({"step_index": [0, 1], "action": [[1.0], [2.0]]}), tr / "episodes" / "ep0" / "steps.parquet")
    pq.write_table(pa.table({"step_index": [0, 1], "action": [[9.0], [8.0]]}), tr / "episodes" / "ep1" / "steps.parquet")
    (tr / "episodes" / "ep0" / "chunks.jsonl").write_text(
        'null\n{"step_index": null, "executed_steps": null, "chunk": [[1.0], [2.0]]}\n',
        encoding="utf-8",
    )
    (tr / "vlarux_manifest.json").write_text(
        json.dumps(
            {
                "fps": None,
                "control_hz": None,
                "episodes": [
                    {"dir": "episodes/ep0", "task_name": "pick", "episode_index": 0, "num_steps": 2, "action_dim": 1},
                    {"dir": "episodes/ep1", "task_name": "pick", "episode_index": 0, "num_steps": 2, "action_dim": 1},
                ],
            }
        ),
        encoding="utf-8",
    )
    loaded_tr = load_run_auto(tr, run_id="tr")
    assert len(loaded_tr.run.episodes) == 2
    uid0, uid1 = loaded_tr.run.episodes[0].episode_uid, loaded_tr.run.episodes[1].episode_uid
    assert uid0 != uid1
    assert loaded_tr.telemetry(uid0).actions == [[1.0], [2.0]]
    assert loaded_tr.telemetry(uid1).actions == [[9.0], [8.0]]
    assert len(loaded_tr.telemetry(uid0).chunks) == 1

    # 2. AllenAI SQLite with `{"task_idx": null}` never crashes
    db_p = tmp_path / "recording-null.sqlite"
    conn = sqlite3.connect(str(db_p))
    conn.execute("CREATE TABLE episode_results (sid TEXT, eid TEXT, task_name TEXT, episode_id INT, status TEXT, metrics TEXT, context TEXT, steps INT, elapsed_sec REAL, jsonl_path TEXT, failure_reason TEXT)")
    conn.execute(
        "INSERT INTO episode_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("s1", "e1", "pick", 0, "success", "[]", '{"task_idx": null, "seed": null}', 5, 1.0, None, None),
    )
    conn.commit()
    conn.close()
    loaded_ai = load_run_auto(db_p, run_id="ai")
    assert len(loaded_ai.run.episodes) == 1
    assert loaded_ai.run.episodes[0].task_id == 0


def test_r2_stats_none_bool_cmh_media_overflow_range416_and_bundle_caps(tmp_path: Path) -> None:
    # 1. Duplicate pair_key with mixed success=True and success=None never raises TypeError in _outcome_fingerprint
    ea = [
        EpisodeRecord(episode_uid="a::0", pair_key="t::ep0000", task_name="t", episode_index=0, outcome=EpisodeOutcome.SUCCESS, success=True, num_steps=10),
        EpisodeRecord(episode_uid="a::1", pair_key="t::ep0000", task_name="t", episode_index=0, outcome=EpisodeOutcome.UNKNOWN, success=None, num_steps=10),
    ]
    eb = [
        EpisodeRecord(episode_uid="b::0", pair_key="t::ep0000", task_name="t", episode_index=0, outcome=EpisodeOutcome.SUCCESS, success=True, num_steps=10),
        EpisodeRecord(episode_uid="b::1", pair_key="t::ep0000", task_name="t", episode_index=0, outcome=EpisodeOutcome.UNKNOWN, success=None, num_steps=10),
    ]
    pairs = [
        EpisodePairSummary(comparison_basis="task_seed", pair_id="p0", pair_key="t::ep0000", task_name="t", episode_index=0, category=PairCategory.BOTH_PASS, episode_a=ea[0], episode_b=eb[0]),
        EpisodePairSummary(comparison_basis="task_seed", pair_id="p1", pair_key="t::ep0000", task_name="t", episode_index=0, category=PairCategory.PARTIAL, episode_a=ea[1], episode_b=eb[1]),
    ]
    ra = RunRecord(run_id="a", label="A", source_path="a", detected_format=RunFormat.MP4_FOLDER, tier=IngestionTier.TIER_0A_VIDEO, episodes=ea)
    rb = RunRecord(run_id="b", label="B", source_path="b", detected_format=RunFormat.MP4_FOLDER, tier=IngestionTier.TIER_0A_VIDEO, episodes=eb)
    verdict = compute_statistical_verdict(ra, rb, pairs)
    assert verdict.duplicate_outcome_warning is True

    # 2. Large-scale stratified CMH normal-approximation fallback (50 strata x 200 eps = 10,000 eps)
    big_strata = [(80, 100, 60, 100) for _ in range(50)]
    p_big = stratified_conditional_hypergeom_p(big_strata)
    assert 0.0 <= p_big < 1e-6

    # 3. HTTP Range RFC 9110 strictness, 416 Content-Range, frame_idx overflow (422), cross-session cache block, and bundle caps
    dir_a = tmp_path / "ra"
    dir_b = tmp_path / "rb"
    for i in range(3):
        _make_tiny_mp4(dir_a / f"task--episode={i}--success=True.mp4", n_frames=8)
        _make_tiny_mp4(dir_b / f"task--episode={i}--success=False.mp4", n_frames=8)

    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    # Plant a pre-existing 20-hex proxy file from a "different session"
    rogue_id = "deadbeef0123456789ab"
    (cache_dir / f"{rogue_id}.mp4").write_bytes(b"ROGUE_SESSION_VIDEO")

    mgr = MediaProxyManager(cache_dir=cache_dir)
    rep, tel = build_comparison_report(load_run_auto(dir_a, "a"), load_run_auto(dir_b, "b"), media_mgr=mgr)
    client = TestClient(create_app(ComparisonSession(report=rep, telemetry_cache=tel, media_mgr=mgr)))

    # Cross-session cache file MUST NOT be served!
    assert client.get(f"/api/videos/{rogue_id}.mp4").status_code == 404

    vid_id = rep.pairs[0].episode_a.cameras[0].proxy_video_id  # type: ignore[union-attr]
    assert vid_id is not None
    # Huge frame_idx MUST return 422 (never HTTP 500!)
    assert client.get(f"/api/videos/{vid_id}/frame/1000000000000000000.webp").status_code == 422

    # Non-RFC-9110 signed Range `+0-3` MUST return 416 with `Content-Range: bytes */<size>`
    r_bad_range = client.get(f"/api/videos/{vid_id}.mp4", headers={"Range": "bytes=+0-3"})
    assert r_bad_range.status_code == 416
    assert r_bad_range.headers.get("content-range", "").startswith("bytes */")

    # Bundle exporter honors max_episodes even when pair_ids has more entries, and skips broken video cleanly
    rep.pairs[0].episode_a.cameras[0].video_path = str(tmp_path / "deleted_video.mp4")  # type: ignore[union-attr]
    rep.pairs[0].episode_a.cameras[0].proxy_video_id = None  # type: ignore[union-attr]
    bundle_res = export_static_html_bundle(
        report=rep,
        telemetry_cache=tel,
        media_mgr=mgr,
        output_path=tmp_path / "out.html",
        pair_ids=[p.pair_id for p in rep.pairs],
        max_episodes=1,
    )
    assert bundle_res.episodes_included == 1
    assert any("Skipped unreadable video" in w for w in bundle_res.warnings)


@pytest.mark.asyncio
async def test_r2_probe_allenai_null_payload_shape_mismatch_and_cli_ws_errors(tmp_path: Path) -> None:
    import msgpack

    # 1. AllenAI server returning `payload: None` raises RuntimeError (NOT AttributeError)
    async def null_payload_srv(ws: ServerConnection) -> None:
        async for _ in ws:
            await ws.send(msgpack.packb({"type": "action", "payload": None}, use_bin_type=True))

    srv1 = await ws_serve(null_payload_srv, "127.0.0.1", 0, compression=None, max_size=None)
    port1 = srv1.sockets[0].getsockname()[1]
    try:
        with pytest.raises(RuntimeError, match="missing 'actions'"):
            await run_live_server_probe(
                ProbeConfig(target_uri=f"ws://127.0.0.1:{port1}", codec_name="allenai_ws", image_width=32, image_height=32, latency_trials=1)
            )
    finally:
        srv1.close()
        await srv1.wait_closed()

    # 2. Inconsistent chunk shapes across calls emit FAIL checks (NOT ValueError broadcast crash!)
    call_n = 0

    async def shape_drift_srv(ws: ServerConnection) -> None:
        nonlocal call_n
        await ws.send(pack_openpi_msgpack({"policy": "shape_drift"}))
        async for _ in ws:
            call_n += 1
            rows = 4 if call_n == 1 else 2
            await ws.send(pack_openpi_msgpack({"actions": np.ones((rows, 3), dtype=np.float32) * call_n}))

    srv2 = await ws_serve(shape_drift_srv, "127.0.0.1", 0, compression=None, max_size=None)
    port2 = srv2.sockets[0].getsockname()[1]
    try:
        rep = await run_live_server_probe(
            ProbeConfig(target_uri=f"ws://127.0.0.1:{port2}", codec_name="openpi_ws", image_width=32, image_height=32, latency_trials=2)
        )
    finally:
        srv2.close()
        await srv2.wait_closed()
    by_id = {c.check_id: c.status for c in rep.checks}
    assert by_id["vision_bypass"] == "FAIL"
    assert by_id["color_orientation_sensitivity"] == "FAIL"
    assert rep.passed is False

    # 3. CLI cleanly catches WebSocketException on http:// URI typo and rejects --deadline-ms <= 0
    runner = CliRunner()
    r_probe = runner.invoke(cli_app, ["probe", "--target", "http://127.0.0.1:8000"])
    assert r_probe.exit_code == 1
    assert r_probe.exception is None or isinstance(r_probe.exception, SystemExit)
    assert "Invalid --target WebSocket URI" in r_probe.output

    r_tap = runner.invoke(cli_app, ["tap", "--target", "http://127.0.0.1:8000", "-o", str(tmp_path / "t.vlarux")])
    assert r_tap.exit_code == 1
    assert "Invalid --target WebSocket URI" in r_tap.output

    r_bad_dl = runner.invoke(cli_app, ["probe", "--target", "ws://127.0.0.1:8000", "--deadline-ms", "0"])
    assert r_bad_dl.exit_code == 2

    # Round-3 CLI check: invalid port / unclosed IPv6 raises ValueError in urlparse -> clean exit 1
    r_bad_port = runner.invoke(cli_app, ["probe", "--target", "ws://127.0.0.1:99999"])
    assert r_bad_port.exit_code == 1
    assert "Invalid --target WebSocket URI" in r_bad_port.output


def test_r3_checkpoint_null_fields_redaction_codecs_zero_axis_and_validate_schema_cli(tmp_path: Path) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    # 1. Zero-first shape [0, 2**61] returns None without uncaught ValueError
    assert _safe_ndarray_from_wire(b"", "<f4", [0, 2**61]) is None
    assert _safe_ndarray_from_wire(b"", "<f4", [0, 2**63]) is None

    # 2. Checkpoint null data_offsets, null norm_map, null steps + basename-only error redaction
    ckpt = tmp_path / "SECRET_LOCAL_DIR_999" / "ckpt"
    ckpt.mkdir(parents=True)
    null_off_hdr = json.dumps({"action.mean": {"dtype": "F32", "shape": [2], "data_offsets": [None, 8]}}).encode("utf-8")
    (ckpt / "bad_off.safetensors").write_bytes(struct.pack("<Q", len(null_off_hdr)) + null_off_hdr + b"\x00" * 8)
    with pytest.raises(ValueError, match="Invalid data_offsets"):
        read_safetensors_numpy(ckpt / "bad_off.safetensors")

    (ckpt / "tiny.safetensors").write_bytes(b"123")
    with pytest.raises(ValueError) as exc_info:
        read_safetensors_numpy(ckpt / "tiny.safetensors")
    assert "SECRET_LOCAL_DIR_999" not in str(exc_info.value)

    vec_bytes = np.array([1.0, 2.0], dtype="<f4").tobytes()
    ok_hdr = json.dumps({"action.mean": {"dtype": "F32", "shape": [2], "data_offsets": [0, 8]}}).encode("utf-8")
    (ckpt / "ok.safetensors").write_bytes(struct.pack("<Q", len(ok_hdr)) + ok_hdr + vec_bytes)
    (ckpt / "policy_preprocessor.json").write_text(
        json.dumps({"steps": [{"registry_name": "normalizer_processor", "state_file": "ok.safetensors", "config": {"norm_map": None}}]}),
        encoding="utf-8",
    )
    (ckpt / "policy_postprocessor.json").write_text(json.dumps({"steps": None}), encoding="utf-8")
    contract = inspect_checkpoint(ckpt)
    assert "action" in contract.norm_stats

    # 3. `vlarux validate` and `vlarux schema` CLI commands
    tr = tmp_path / "valid_trace.vlarux"
    (tr / "episodes" / "ep0").mkdir(parents=True)
    pq.write_table(pa.table({"step_index": [0, 1], "action": [[0.1, 0.2], [0.2, 0.3]]}), tr / "episodes" / "ep0" / "steps.parquet")
    (tr / "episodes" / "ep0" / "chunks.jsonl").write_text(
        json.dumps({"step_index": 0, "timestamp_s": 0.0, "executed_steps": 2, "chunk": [[0.1, 0.2], [0.2, 0.3]]}) + "\n",
        encoding="utf-8",
    )
    (tr / "vlarux_manifest.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "fps": 20.0,
                "control_hz": 20.0,
                "episodes": [
                    {
                        "dir": "episodes/ep0",
                        "task_name": "pick",
                        "episode_index": 0,
                        "success": True,
                        "num_steps": 2,
                        "action_dim": 2,
                        "has_chunks": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    runner = CliRunner()
    rv = runner.invoke(cli_app, ["validate", str(tr), "--strict", "--json"])
    assert rv.exit_code == 0, rv.output
    v_data = json.loads(rv.output)
    assert v_data["valid"] is True
    assert v_data["format"] == "vlarux_tap"
    assert v_data["episodes_with_chunks"] == 1

    for target_name in ("trace", "chunk", "report"):
        rs = runner.invoke(cli_app, ["schema", "--target", target_name])
        assert rs.exit_code == 0, rs.output
        parsed_schema = json.loads(rs.output)
        assert "properties" in parsed_schema and "title" in parsed_schema
