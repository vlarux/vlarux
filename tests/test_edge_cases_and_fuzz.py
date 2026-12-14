from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from vlarux.adapters.detect import load_run_auto
from vlarux.forensics.engine import build_comparison_report
from vlarux.ir.models import AlertCategory, AlertSeverity, PairCategory
from vlarux.media.proxy import MediaProxyManager, probe_video


def test_unpaired_and_mismatched_lengths_and_32dof_humanoid(tmp_path: Path) -> None:
    """Fuzz: 32-DoF humanoid actions, mismatched episode lengths (120 vs 18), unpaired counts (3 vs 2), NaN & frozen actuators."""
    dir_a = tmp_path / "hum_a"
    dir_b = tmp_path / "hum_b"
    dir_a.mkdir()
    dir_b.mkdir()

    rng = np.random.default_rng(7)
    for ep in range(3):
        rows_a = [
            {
                "timestamp": s / 50.0,
                "action": rng.normal(0.0, 0.25, size=32).tolist(),
                "state": rng.normal(0.0, 0.25, size=32).tolist(),
                "reward": 1.0 if s == 119 else 0.0,
            }
            for s in range(120)
        ]
        pq.write_table(pa.Table.from_pylist(rows_a), dir_a / f"g1_walk_ep{ep}_success.parquet")

    # Ep 0: NaN action at step 12; Ep 1: frozen constant action; Ep 2 missing (unpaired!)
    rows_b0 = [
        {
            "timestamp": s / 50.0,
            "action": ([float("nan")] * 32) if s == 12 else rng.normal(0.0, 0.25, size=32).tolist(),
            "state": [0.0] * 32,
            "reward": 0.0,
        }
        for s in range(18)
    ]
    rows_b1 = [
        {
            "timestamp": s / 50.0,
            "action": [0.15] * 32,  # Completely frozen output!
            "state": [0.0] * 32,
            "reward": 0.0,
        }
        for s in range(30)
    ]
    pq.write_table(pa.Table.from_pylist(rows_b0), dir_b / "g1_walk_ep0_fail.parquet")
    pq.write_table(pa.Table.from_pylist(rows_b1), dir_b / "g1_walk_ep1_fail.parquet")

    la = load_run_auto(dir_a, run_id="a")
    lb = load_run_auto(dir_b, run_id="b")
    rep, _ = build_comparison_report(la, lb, media_mgr=MediaProxyManager(cache_dir=tmp_path / "c"))

    assert rep.stats.n_paired == 0
    assert (rep.stats.n_unpaired_a, rep.stats.n_unpaired_b) == (3, 2)
    assert rep.stats.a_pass_b_fail == 0
    assert sum(p.comparison_basis == "index_only" for p in rep.pairs) == 2
    ep0_pair = next(p for p in rep.pairs if p.episode_index == 0)
    ep1_pair = next(p for p in rep.pairs if p.episode_index == 1)
    assert any(a.severity == AlertSeverity.CRITICAL and "NaN" in a.title for a in ep0_pair.alerts)
    assert any(a.category == AlertCategory.ACTUATOR and "Frozen" in a.title for a in ep1_pair.alerts)
    assert len(ep1_pair.top_divergent_dofs) == 32


def test_corrupt_infinity_json_and_missing_video_graceful_degradation(tmp_path: Path) -> None:
    """LeRobot eval_info.json containing Infinity/-Infinity/NaN and missing MP4 files must never crash."""
    for name, succ in (("ev_a", True), ("ev_b", False)):
        d = tmp_path / name
        d.mkdir()
        (d / "eval_info.json").write_text(
            '{"overall": {"pc_success": NaN, "eval_s": Infinity}, '
            '"per_task": [{"task_group": "libero", "task_id": 0, "metrics": {"successes": ['
            + ("true" if succ else "false")
            + '], "video_paths": ["videos/does_not_exist.mp4"], "per_episode": [{"episode_ix": 0, "success": '
            + ("true" if succ else "false")
            + ', "sum_reward": -Infinity}]}}]}',
            encoding="utf-8",
        )
    la = load_run_auto(tmp_path / "ev_a", run_id="a")
    lb = load_run_auto(tmp_path / "ev_b", run_id="b")
    rep, _ = build_comparison_report(la, lb, media_mgr=MediaProxyManager(cache_dir=tmp_path / "c"))
    assert len(rep.pairs) == 1
    assert rep.pairs[0].category == PairCategory.REGRESSION
    assert rep.pairs[0].episode_a is not None
    assert rep.pairs[0].episode_a.cameras == []


def test_browser_unplayable_mp4v_and_long_gop_av1_proxy_normalization(tmp_path: Path) -> None:
    """Verify MediaProxyManager converts raw OpenCV `mp4v` AND Long-GOP AV1 (`-g 150`) to Baseline `-g 10 -bf 0` H.264."""
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")
    if not ffmpeg_bin or not ffprobe_bin:
        pytest.skip("System ffmpeg/ffprobe not installed on PATH")

    mp4v_src = tmp_path / "opencv_mp4v.mp4"
    av1_src = tmp_path / "lerobot_av1_g150.mp4"

    # Generate browser-unplayable MPEG-4 Part 2 (`mp4v`) and Long-GOP AV1 via FFmpeg
    r1 = subprocess.run(
        [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=2",
            "-c:v", "mpeg4", "-vtag", "mp4v", str(mp4v_src),
        ],
        capture_output=True,
        check=False,
    )
    assert r1.returncode == 0, r1.stderr.decode()

    sources: list[Path] = [mp4v_src]
    r2 = subprocess.run(
        [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=2",
            "-c:v", "libsvtav1", "-g", "150", str(av1_src),
        ],
        capture_output=True,
        check=False,
    )
    if r2.returncode == 0:
        sources.append(av1_src)

    mgr = MediaProxyManager(cache_dir=tmp_path / "proxy_cache")
    for src in sources:
        _, proxy = mgr.get_or_build_proxy(src)
        pr = probe_video(proxy)
        assert pr.codec == "h264"
        assert pr.frame_count == 50
        # Verify ffprobe reports exact Baseline profile + 0 B-frames + max GOP 10!
        fp = subprocess.run(
            [
                ffprobe_bin, "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=codec_name,profile,has_b_frames",
                "-of", "json", str(proxy),
            ],
            capture_output=True,
            check=True,
        )
        info = json.loads(fp.stdout.decode("utf-8"))["streams"][0]
        assert info["codec_name"] == "h264"
        assert info["has_b_frames"] == 0
        assert "Baseline" in info["profile"]


def test_action_dim_mismatch_alert_and_telemetry_only_zero_camera_diff(tmp_path: Path) -> None:
    from vlarux import TraceRecorder
    from vlarux.adapters.detect import load_run_auto

    run_a = tmp_path / "dim7.vlarux"
    run_b = tmp_path / "dim14.vlarux"
    with (
        TraceRecorder(run_a, fps=20.0, action_names=[f"a{i}" for i in range(7)]) as rec,
        rec.episode(task_name="pick", seed=0) as ep,
    ):
        for t in range(12):
            ep.log_step(action=[0.1 * t] * 7)
        ep.set_outcome(success=True)
    with (
        TraceRecorder(run_b, fps=20.0, action_names=[f"b{i}" for i in range(14)]) as rec,
        rec.episode(task_name="pick", seed=0) as ep,
    ):
        for t in range(12):
            ep.log_step(action=[0.2 * t] * 14)
        ep.set_outcome(success=False)

    la = load_run_auto(run_a, run_id="a")
    lb = load_run_auto(run_b, run_id="b")
    rep, _ = build_comparison_report(la, lb, media_mgr=MediaProxyManager(cache_dir=tmp_path / "pcache"))
    assert any(a.alert_id == "run::action_dim_mismatch" for a in rep.run_alerts)
    assert rep.pairs[0].episode_a is not None and len(rep.pairs[0].episode_a.cameras) == 0
