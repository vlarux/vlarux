from __future__ import annotations

import json
import sqlite3
import struct
from pathlib import Path

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from fastapi.testclient import TestClient

from vlarux.adapters.checkpoint import inspect_checkpoint, read_safetensors_numpy
from vlarux.adapters.detect import load_run_auto
from vlarux.adapters.lerobot import load_lerobot_dataset
from vlarux.bundle.exporter import export_static_html_bundle
from vlarux.forensics.engine import build_comparison_report
from vlarux.ir.models import AlertCategory, IngestionTier, PairCategory, RunFormat
from vlarux.media.proxy import MediaProxyManager, probe_video
from vlarux.server.app import ComparisonSession, create_app


def _write_test_mp4(
    path: Path,
    n_frames: int = 24,
    fps: int = 20,
    color_rgb: tuple[int, int, int] = (200, 40, 40),
    swap_after: int | None = None,
    bgr_swap_all: bool = False,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(path), mode="w") as container:
        stream = container.add_stream("libx264", rate=fps)
        stream.width = 160
        stream.height = 120
        stream.pix_fmt = "yuv420p"
        for f in range(n_frames):
            img = np.zeros((120, 160, 3), dtype=np.uint8)
            img[:, :] = (35, 45, 70)
            cx = 20 + f * 4
            col = color_rgb
            if swap_after is not None and f >= swap_after:
                col = (40, 200, 60)
                cx = 120 - (f - swap_after) * 3
            img[30:90, max(0, min(110, cx)) : max(40, min(160, cx + 44))] = col
            if bgr_swap_all:
                img = img[..., ::-1].copy()
            frame = av.VideoFrame.from_ndarray(img, format="rgb24")
            for pkt in stream.encode(frame):
                container.mux(pkt)
        for pkt in stream.encode():
            container.mux(pkt)


def _write_safetensors(path: Path, tensors: dict[str, np.ndarray]) -> None:
    header: dict[str, object] = {}
    body_parts: list[bytes] = []
    offset = 0
    for k, arr in tensors.items():
        a32 = np.ascontiguousarray(arr, dtype="<f4")
        raw = a32.tobytes()
        header[k] = {"dtype": "F32", "shape": list(a32.shape), "data_offsets": [offset, offset + len(raw)]}
        body_parts.append(raw)
        offset += len(raw)
    hdr_bytes = json.dumps(header).encode("utf-8")
    path.write_bytes(struct.pack("<Q", len(hdr_bytes)) + hdr_bytes + b"".join(body_parts))


def test_safetensors_and_checkpoint_contract_lerobot_openpi_groot(tmp_path: Path) -> None:
    # 1. LeRobot v0.7.1 Diffusion (`horizon` fallback + policy_preprocessor.json safetensors)
    ck_a = tmp_path / "ckpt_a"
    ck_a.mkdir()
    (ck_a / "config.json").write_text(
        json.dumps({"type": "diffusion", "horizon": 16, "n_action_steps": 8, "normalization_mapping": {"ACTION": "MEAN_STD"}}),
        encoding="utf-8",
    )
    st_file = "policy_preprocessor_step_0_normalizer_processor.safetensors"
    _write_safetensors(
        ck_a / st_file,
        {
            "action.mean": np.array([0.0, 0.1, -0.2, 0.5], dtype=np.float32),
            "action.std": np.array([0.5, 0.5, 0.5, 0.25], dtype=np.float32),
        },
    )
    (ck_a / "policy_preprocessor.json").write_text(
        json.dumps(
            {
                "name": "policy_preprocessor",
                "steps": [
                    {
                        "registry_name": "normalizer_processor",
                        "config": {"norm_map": {"ACTION": "MEAN_STD"}, "features": {"action": {"type": "ACTION", "shape": [4]}}},
                        "state_file": st_file,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    parsed_a = inspect_checkpoint(ck_a)
    assert parsed_a.ecosystem == "lerobot"
    assert parsed_a.chunk_size == 16
    assert parsed_a.horizon_field_name == "horizon"
    assert "action" in parsed_a.norm_stats
    assert parsed_a.norm_stats["action"].dim == 4

    # Check raw pure-Python reader directly
    raw_t = read_safetensors_numpy(ck_a / st_file)
    assert np.allclose(raw_t["action.mean"], [0.0, 0.1, -0.2, 0.5], atol=1e-5)

    # 2. OpenPI norm_stats.json with drifted mean + zero-std dim
    ck_openpi = tmp_path / "ckpt_openpi"
    (ck_openpi / "assets" / "libero").mkdir(parents=True)
    (ck_openpi / "assets" / "libero" / "norm_stats.json").write_text(
        json.dumps(
            {
                "norm_stats": {
                    "actions": {
                        "mean": [1.5, 0.1, -0.2, 0.5],
                        "std": [0.5, 0.0, 0.5, 0.25],
                        "q01": [-1.0, 0.0, -1.0, 0.0],
                        "q99": [1.0, 0.0, 1.0, 1.0],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    parsed_op = inspect_checkpoint(ck_openpi)
    assert parsed_op.ecosystem == "openpi"
    assert parsed_op.norm_stats["actions"].zero_std_dims == [1]

    # 3. NVIDIA GR00T N1.7 processor/ 4-level statistics.json
    ck_groot = tmp_path / "ckpt_groot"
    (ck_groot / "processor").mkdir(parents=True)
    (ck_groot / "processor" / "embodiment_id.json").write_text(json.dumps({"so100": 1}), encoding="utf-8")
    (ck_groot / "processor" / "processor_config.json").write_text(
        json.dumps({"processor_kwargs": {"max_action_horizon": 16, "max_action_dim": 6, "use_percentiles": True}}),
        encoding="utf-8",
    )
    (ck_groot / "processor" / "statistics.json").write_text(
        json.dumps(
            {
                "__fingerprints__": {"x": "sha256:abc"},
                "so100": {"action": {"arm": {"mean": [0.0] * 6, "std": [1.0] * 6, "q01": [-1.0] * 6, "q99": [1.0] * 6}}},
            }
        ),
        encoding="utf-8",
    )
    parsed_g = inspect_checkpoint(ck_groot)
    assert parsed_g.ecosystem == "groot"
    assert parsed_g.embodiment_tag == "so100"
    assert "so100.action.arm" in parsed_g.norm_stats


def test_allenai_sqlite_dedup_n_plus_1_and_actionless(tmp_path: Path) -> None:
    def _make_allenai_dir(root: Path, fail_ep0: bool, actionless: bool = False) -> None:
        root.mkdir(parents=True, exist_ok=True)
        db = root / "recording-test01.sqlite"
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
        # Insert stale retry + skipped row + canonical latest row for ep 0
        ep_rel = "episodes/libero/task0000_ep0000.jsonl"
        _write_test_mp4(root / "episodes/libero/task0000_ep0000.mp4", n_frames=21, swap_after=10 if fail_ep0 else None)
        conn.execute(
            "INSERT INTO episode_results VALUES ('s0','e_old','ev','pick_cube',0,'error','{}',5,1.0,'{\"task_idx\":0}',?,NULL,NULL)",
            (ep_rel,),
        )
        conn.execute(
            "INSERT INTO episode_results VALUES ('s0','e_skip','ev','pick_cube',0,'skipped','{}',0,0.0,'{\"task_idx\":0}',?,NULL,NULL)",
            (ep_rel,),
        )
        st = "fail" if fail_ep0 else "success"
        conn.execute(
            "INSERT INTO episode_results VALUES ('s0','e_final','ev','pick_cube',0,?,?,?,?,?,?,NULL,NULL)",
            (st, json.dumps({"success": not fail_ep0}), 20, 1.0, json.dumps({"task_idx": 0, "seed": 42}), ep_rel),
        )
        for step in range(20):
            fields: dict[str, object] = {"reward": 1.0 if (not fail_ep0 and step == 19) else 0.0, "done": step == 19, "success": (not fail_ep0 and step == 19)}
            if not actionless:
                delta = 0.8 if (fail_ep0 and step >= 10) else 0.0
                fields["action"] = [0.1 * step / 20.0 + delta, -0.05, 0.2, 0.0]
                fields["state"] = [0.1 * step / 20.0, 0.0, 0.2, 0.0]
            conn.execute("INSERT INTO step_rows VALUES ('s0','e_final',?,?)", (step, json.dumps(fields)))
        conn.commit()
        conn.close()

    _make_allenai_dir(tmp_path / "run_a", fail_ep0=False)
    _make_allenai_dir(tmp_path / "run_b", fail_ep0=True)
    _make_allenai_dir(tmp_path / "run_actionless", fail_ep0=True, actionless=True)

    la = load_run_auto(tmp_path / "run_a", run_id="a")
    lb = load_run_auto(tmp_path / "run_b", run_id="b")
    l_actless = load_run_auto(tmp_path / "run_actionless", run_id="c")

    assert la.run.detected_format == RunFormat.ALLENAI_SQLITE
    assert len(la.run.episodes) == 1  # Deduped retry + excluded skipped!
    assert la.run.episodes[0].cameras[0].frame_offset == 1  # N+1 LIBERO video frames!
    assert l_actless.run.episodes[0].has_actions is False
    assert any("SimplerEnv" in w for w in l_actless.run.warnings)

    mgr = MediaProxyManager(cache_dir=tmp_path / "cache")
    report, tel = build_comparison_report(la, lb, media_mgr=mgr)
    assert report.pairs[0].category == PairCategory.REGRESSION
    assert report.pairs[0].first_divergence_frame is not None
    assert 8 <= report.pairs[0].first_divergence_frame <= 12
    assert report.pairs[0].top_divergent_dofs[0].dim_index == 0


def test_tier0a_bare_mp4_rgb_bgr_and_server_and_bundle(tmp_path: Path) -> None:
    dir_a = tmp_path / "openvla_a"
    dir_b = tmp_path / "openvla_b"
    # Realistic full-frame RGB vs BGR camera pipeline swap -> triggers RGB/BGR forensic alert!
    _write_test_mp4(dir_a / "2026--episode=0--success=True--task=pick_red.mp4", n_frames=20, color_rgb=(230, 30, 30))
    _write_test_mp4(dir_b / "2026--episode=0--success=False--task=pick_red.mp4", n_frames=20, color_rgb=(230, 30, 30), bgr_swap_all=True)

    la = load_run_auto(dir_a, run_id="a")
    lb = load_run_auto(dir_b, run_id="b")
    assert la.run.detected_format == RunFormat.OPENVLA_MP4
    assert la.run.tier == IngestionTier.TIER_0A_VIDEO

    mgr = MediaProxyManager(cache_dir=tmp_path / "cache")
    report, tel = build_comparison_report(la, lb, media_mgr=mgr)
    assert report.pairs[0].category == PairCategory.REGRESSION
    assert report.pairs[0].divergence_source == "visual"
    assert any(a.category == AlertCategory.VISUAL and "RGB" in a.title for a in report.pairs[0].alerts)

    # Test FastAPI server endpoints (Range video stream + Tier-3 WebP frame + Bundle!)
    session = ComparisonSession(report=report, telemetry_cache=tel, media_mgr=mgr)
    client = TestClient(create_app(session))
    assert client.get("/api/health").status_code == 200
    comp = client.get("/api/comparison").json()
    vid_id = comp["pairs"][0]["episode_a"]["cameras"][0]["proxy_video_id"]
    r_range = client.get(f"/api/videos/{vid_id}.mp4", headers={"Range": "bytes=0-1023"})
    assert r_range.status_code == 206
    assert len(r_range.content) == 1024
    r_webp = client.get(f"/api/videos/{vid_id}/frame/5.webp")
    assert r_webp.status_code == 200
    assert r_webp.headers["content-type"] == "image/webp"

    # Test static single-file bundle export
    out_html = tmp_path / "report.html"
    bres = export_static_html_bundle(report, tel, mgr, out_html, max_episodes=2)
    assert bres.output_path.exists()
    assert bres.videos_embedded == 2
    assert "__VLARUX_BUNDLE__" in out_html.read_text(encoding="utf-8")


def test_v3_episode_labels_preserve_failure_unknown_and_conflicts(tmp_path: Path) -> None:
    meta = tmp_path / "meta" / "episodes" / "chunk-000"
    data = tmp_path / "data" / "chunk-000"
    meta.mkdir(parents=True)
    data.mkdir(parents=True)
    (tmp_path / "meta" / "info.json").write_text('{"codebase_version":"v3.0","fps":30}')
    labels = ["success", "failure", "maybe", "false", None, "success", "failure", None]
    pq.write_table(pa.table({
        "episode_index": list(range(len(labels))), "length": [1] * len(labels),
        "episode_success": labels,
    }), meta / "file-000.parquet")
    pq.write_table(pa.table({
        "episode_index": list(range(len(labels))),
        "next.success": [None, None, None, None, None, False, False, True],
    }), data / "file-000.parquet")
    run, _ = load_lerobot_dataset(tmp_path, "batch", "test")
    assert [ep.success for ep in run.episodes] == [True, False, None, None, None, None, False, True]
    assert all(ep.seed is None for ep in run.episodes)
    assert any("episode_success" in msg and "conflict" in msg for msg in run.warnings)


def test_lerobot_v3_concat_mp4_and_eval_info_nan(tmp_path: Path) -> None:
    ds = tmp_path / "lerobot_v3"
    (ds / "meta" / "episodes" / "chunk-000").mkdir(parents=True)
    (ds / "data" / "chunk-000").mkdir(parents=True)
    (ds / "videos" / "observation.images.front" / "chunk-000").mkdir(parents=True)

    # Concatenated 2-episode MP4 (30 frames @ 15fps = 2.0s total: ep0=0..1s, ep1=1..2s)
    concat_mp4 = ds / "videos" / "observation.images.front" / "chunk-000" / "file-000.mp4"
    _write_test_mp4(concat_mp4, n_frames=30, fps=15)
    assert probe_video(concat_mp4).frame_count == 30

    (ds / "meta" / "info.json").write_text(
        json.dumps(
            {
                "codebase_version": "v3.0",
                "fps": 15,
                "features": {
                    "action": {"dtype": "float32", "shape": [2], "names": ["motor_0", "gripper"]},
                    "observation.state": {"dtype": "float32", "shape": [2], "names": ["motor_0", "gripper"]},
                    "observation.images.front": {"dtype": "video", "shape": [120, 160, 3]},
                },
            }
        ),
        encoding="utf-8",
    )
    pq.write_table(
        pa.Table.from_pydict({"task": ["pick_cube"], "task_index": [0]}),
        ds / "meta" / "tasks.parquet",
    )
    pq.write_table(
        pa.Table.from_pylist(
            [
                {
                    "episode_index": 0,
                    "tasks": ["pick_cube"],
                    "length": 15,
                    "data/chunk_index": 0,
                    "data/file_index": 0,
                    "dataset_from_index": 0,
                    "dataset_to_index": 15,
                    "videos/observation.images.front/chunk_index": 0,
                    "videos/observation.images.front/file_index": 0,
                    "videos/observation.images.front/from_timestamp": 0.0,
                    "videos/observation.images.front/to_timestamp": 1.0,
                },
                {
                    "episode_index": 1,
                    "tasks": ["pick_cube"],
                    "length": 15,
                    "data/chunk_index": 0,
                    "data/file_index": 0,
                    "dataset_from_index": 15,
                    "dataset_to_index": 30,
                    "videos/observation.images.front/chunk_index": 0,
                    "videos/observation.images.front/file_index": 0,
                    "videos/observation.images.front/from_timestamp": 1.0,
                    "videos/observation.images.front/to_timestamp": 2.0,
                },
            ]
        ),
        ds / "meta" / "episodes" / "chunk-000" / "file-000.parquet",
    )
    rows = []
    for ep in (0, 1):
        for f in range(15):
            rows.append(
                {
                    "episode_index": ep,
                    "frame_index": f,
                    "timestamp": f / 15.0,
                    "action": [0.1 * f, float(ep)],
                    "observation.state": [0.1 * f, float(ep)],
                    "next.reward": 1.0 if (ep == 0 and f == 14) else 0.0,
                    "next.done": f == 14,
                    "next.success": ep == 0 and f == 14,
                }
            )
    pq.write_table(pa.Table.from_pylist(rows), ds / "data" / "chunk-000" / "file-000.parquet")

    loaded = load_run_auto(ds, run_id="v3")
    assert loaded.run.detected_format == RunFormat.LEROBOT_V3
    assert len(loaded.run.episodes) == 2
    assert loaded.run.episodes[0].success is True
    assert loaded.run.episodes[1].success is False
    assert loaded.run.episodes[1].cameras[0].from_timestamp == 1.0
    tel1 = loaded.telemetry(loaded.run.episodes[1].episode_uid)
    assert len(tel1.actions) == 15

    # Also test LeRobot CLI eval_info.json with bare NaN float
    ev_dir = tmp_path / "lerobot_eval_nan"
    ev_dir.mkdir()
    (ev_dir / "eval_info.json").write_text(
        '{"overall": {"pc_success": NaN}, "per_task": [{"task_group": "pusht", "task_id": 0, '
        '"metrics": {"successes": [true, false], "per_episode": [{"episode_ix": 0, "success": true, "seed": 100}, '
        '{"episode_ix": 1, "success": false, "seed": 101}]}}]}',
        encoding="utf-8",
    )
    ev_loaded = load_run_auto(ev_dir, run_id="ev")
    assert ev_loaded.run.detected_format == RunFormat.LEROBOT_EVAL
    assert len(ev_loaded.run.episodes) == 2
    assert ev_loaded.run.episodes[0].seed == 100


def test_lerobot_v3_embedded_parquet_images_extracted_cleanly(tmp_path: Path) -> None:
    """Verify LeRobot v3 datasets storing `dtype='image'` PNG bytes inside Parquet (e.g. HuggingFaceVLA/libero)."""
    import io

    from PIL import Image

    ds = tmp_path / "libero_embedded"
    (ds / "meta" / "episodes" / "chunk-000").mkdir(parents=True)
    (ds / "data" / "chunk-000").mkdir(parents=True)

    (ds / "meta" / "info.json").write_text(
        json.dumps(
            {
                "codebase_version": "v3.0",
                "fps": 10,
                "features": {
                    "action": {"dtype": "float32", "shape": [2]},
                    "observation.state": {"dtype": "float32", "shape": [2]},
                    "observation.images.image": {"dtype": "image", "shape": [48, 64, 3]},
                },
            }
        ),
        encoding="utf-8",
    )
    pq.write_table(pa.Table.from_pydict({"task": ["put_mug"], "task_index": [0]}), ds / "meta" / "tasks.parquet")
    pq.write_table(
        pa.Table.from_pylist(
            [
                {
                    "episode_index": 0,
                    "tasks": ["put_mug"],
                    "length": 6,
                    "data/chunk_index": 0,
                    "data/file_index": 0,
                    "dataset_from_index": 0,
                    "dataset_to_index": 6,
                }
            ]
        ),
        ds / "meta" / "episodes" / "chunk-000" / "file-000.parquet",
    )
    png_frames = []
    for f in range(6):
        buf = io.BytesIO()
        Image.fromarray(np.full((48, 64, 3), (30 + f * 20, 140, 180), dtype=np.uint8)).save(buf, format="PNG")
        png_frames.append({"bytes": buf.getvalue(), "path": f"frame_{f:04d}.png"})
    pq.write_table(
        pa.Table.from_pylist(
            [
                {
                    "episode_index": 0,
                    "frame_index": f,
                    "timestamp": f * 0.1,
                    "action": [0.1 * f, 0.5],
                    "observation.state": [0.1 * f, 0.5],
                    "observation.images.image": png_frames[f],
                }
                for f in range(6)
            ]
        ),
        ds / "data" / "chunk-000" / "file-000.parquet",
    )

    loaded = load_run_auto(ds, run_id="libero_test")
    assert loaded.run.detected_format == RunFormat.LEROBOT_V3
    assert len(loaded.run.episodes) == 1
    cams = loaded.run.episodes[0].cameras
    assert len(cams) == 1 and cams[0].camera_key == "image"
    assert cams[0].width == 64 and cams[0].height == 48 and cams[0].frame_count == 6
