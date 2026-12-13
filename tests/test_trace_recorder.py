from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from typer.testing import CliRunner

import vlarux
from vlarux import EpisodeRecorder, TraceRecorder
from vlarux.adapters.detect import load_run_auto
from vlarux.cli import app as cli_app
from vlarux.demo_gen import generate_builtin_demo
from vlarux.forensics.engine import build_comparison_report
from vlarux.ir.models import PairCategory, RunFormat
from vlarux.media.proxy import MediaProxyManager


def test_trace_recorder_streaming_odd_dims_nan_sanitization_and_strict_validate(tmp_path: Path) -> None:
    run_a = tmp_path / "sdk_a.vlarux"
    run_b = tmp_path / "sdk_b.vlarux"

    # Odd camera dimensions (65x49) must auto-align to even dimensions cleanly for yuv420p!
    odd_rgb_a = np.full((49, 65, 3), (30, 180, 160), dtype=np.uint8)
    odd_rgb_b = np.full((49, 65, 3), (220, 60, 60), dtype=np.uint8)

    with (
        TraceRecorder(run_a, fps=20.0, action_names=["j0", "j1", "grip"], state_names=["j0", "j1", "grip"]) as rec,
        rec.episode(task_name="grasp", seed=7, prompt="grasp cube") as ep,
    ):
        for t in range(12):
            ch = np.full((8, 3), 0.1 * t, dtype=np.float32) if t % 4 == 0 else None
            ep.log_step(
                action=[0.1 * t, 0.2, 0.5],
                state=[0.09 * t, 0.2, 0.5],
                images={"cam/front:0": odd_rgb_a},
                chunk=ch,
                executed_steps=4,
                reward=1.0 if t == 11 else 0.0,
                done=(t == 11),
                total_rtt_ms=16.5,
                policy_infer_ms=12.0,
                server_infer_ms=13.0,
            )
        ep.set_outcome(success=True)

    # Run B includes an intentional NaN in action & chunk (Parquet preserves NaN; chunks.jsonl serializes null!)
    with (
        TraceRecorder(run_b, fps=20.0, action_names=["j0", "j1", "grip"]) as rec,
        rec.episode(task_name="grasp", seed=7, prompt="grasp cube") as ep,
    ):
        for t in range(12):
            act = [float("nan"), 0.2, 0.5] if t == 5 else [0.1 * t + 0.3, -0.1, 0.8]
            ch = np.array([[float("nan"), 0.0, 0.0]] * 8) if t == 4 else None
            ep.log_step(
                action=act,
                images={"cam/front:0": odd_rgb_b},
                chunk=ch,
                executed_steps=4,
                total_rtt_ms=140.0 if t == 4 else 18.0,
            )
        ep.set_outcome(success=False)

    # 1. Run A passes `vlarux validate --strict --json` with exit 0!
    runner = CliRunner()
    rv_a = runner.invoke(cli_app, ["validate", str(run_a), "--strict", "--json"])
    assert rv_a.exit_code == 0, rv_a.output
    data_a = json.loads(rv_a.output)
    assert data_a["valid"] is True
    assert data_a["episodes"] == 1
    assert data_a["videos"] == 1
    assert data_a["episodes_with_chunks"] == 1
    assert data_a["episodes_with_latency"] == 1

    # 2. Run B passes non-strict schema validation (RFC 8259 null chunk!), while warning about NaN telemetry
    rv_b = runner.invoke(cli_app, ["validate", str(run_b), "--json"])
    assert rv_b.exit_code == 0, rv_b.output
    data_b = json.loads(rv_b.output)
    assert data_b["valid"] is True and any("non-finite" in w for w in data_b["warnings"])

    # Verify Run B latency columns use explicit float64 schema (never Arrow `null` type!)
    tbl_b = pq.read_table(run_b / "episodes" / "ep_0000" / "steps.parquet")
    assert tbl_b.schema.field("policy_infer_ms").type == pa.float64()
    assert tbl_b.schema.field("server_infer_ms").type == pa.float64()
    assert tbl_b.schema.field("prev_total_ms").type == pa.float64()

    # 3. Full diff catches PASS->FAIL regression, NaN actuator alert, and Latency Deadline Miss!
    la = load_run_auto(run_a, run_id="a")
    lb = load_run_auto(run_b, run_id="b")
    assert la.run.detected_format == RunFormat.VLARUX_TAP
    rep, _ = build_comparison_report(la, lb, media_mgr=MediaProxyManager(cache_dir=tmp_path / "pcache"))
    assert rep.pairs[0].category == PairCategory.REGRESSION
    assert any("NaN" in a.title for a in rep.pairs[0].alerts)
    assert any("Deadline Miss" in a.title for a in rep.pairs[0].alerts)

    # 4. Invalid args raise clean ValueError
    with pytest.raises(ValueError, match="fps must be"):
        TraceRecorder(tmp_path / "bad", fps=0.0)


def test_trace_recorder_overwrite_guards_and_safety(tmp_path: Path) -> None:
    # 1. Refuses to delete arbitrary non-trace directory even when overwrite=True!
    non_trace = tmp_path / "important_project"
    non_trace.mkdir()
    secret_file = non_trace / "weights.safetensors"
    secret_file.write_bytes(b"keep-me")
    with pytest.raises(ValueError, match="Refusing to delete non-trace directory"):
        TraceRecorder(non_trace, overwrite=True)
    assert secret_file.exists()

    # 2. Refuses CWD
    with pytest.raises(ValueError, match="Refusing to delete protected directory"):
        TraceRecorder(Path.cwd(), overwrite=True)

    # 3. Valid trace can be overwritten when overwrite=True, and raises FileExistsError when overwrite=False
    valid_trace = tmp_path / "run.vlarux"
    with TraceRecorder(valid_trace, fps=20.0) as rec, rec.episode(task_name="t") as ep:
        ep.log_step(action=[0.1, 0.2])
        ep.set_outcome(success=True)

    with pytest.raises(FileExistsError):
        TraceRecorder(valid_trace, overwrite=False)

    with TraceRecorder(valid_trace, fps=20.0, overwrite=True) as rec, rec.episode(task_name="t2") as ep:
        ep.log_step(action=[0.3, 0.4])
        ep.set_outcome(success=False)
    manifest = json.loads((valid_trace / "vlarux_manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["episodes"]) == 1 and manifest["episodes"][0]["task_name"] == "t2"


def test_trace_recorder_atomicity_float_images_camera_names_and_lifecycle(tmp_path: Path) -> None:
    run_dir = tmp_path / "hardened.vlarux"

    # Float [0, 1] image must auto-scale to bright pixels (NOT pitch-black 0!),
    # Windows reserved names & case collisions must sanitize & disambiguate cleanly.
    float_rgb = np.full((32, 32, 3), 0.75, dtype=np.float32)
    uint8_rgb = np.full((32, 32, 3), (40, 120, 200), dtype=np.uint8)

    with TraceRecorder(run_dir, fps=20.0, action_names=["j0", "j1"]) as rec:
        with rec.episode(task_name="edge", seed=1) as ep:
            ep.log_step(
                action=[0.1, 0.2],
                reward=-1.5,
                images={"CON": float_rgb, "Front": uint8_rgb, "front": uint8_rgb},
                prev_total_ms=14.0,
            )
            # Failed mid-step validation MUST NOT corrupt column lengths or register bogus cameras!
            with pytest.raises(ValueError, match="Inconsistent action dimension"):
                ep.log_step(action=[0.1, 0.2, 0.3], images={"ghost": uint8_rgb})
            with pytest.raises(ValueError, match="looks like CHW"):
                ep.log_step(action=[0.1, 0.2], images={"chw": np.zeros((3, 32, 32), dtype=np.uint8)})
            with pytest.raises(ValueError, match="uint16"):
                ep.log_step(action=[0.1, 0.2], images={"u16": np.zeros((32, 32, 3), dtype=np.uint16)})
            with pytest.raises(ValueError, match="must be >= 0"):
                ep.log_step(action=[0.1, 0.2], total_rtt_ms=-1.0)
            # Sparse None action + None reward step must NOT skew max_reward (-1.2, not 0.0!)
            ep.log_step(action=None, reward=None, images={"CON": float_rgb, "Front": uint8_rgb, "front": uint8_rgb})
            ep.log_step(action=[0.2, 0.3], reward=-1.2, images={"CON": float_rgb, "Front": uint8_rgb, "front": uint8_rgb})
            ep.set_outcome(success=True)

        # Calling set_outcome / log_step after episode close raises RuntimeError
        with pytest.raises(RuntimeError):
            ep.set_outcome(success=False)
        with pytest.raises(RuntimeError):
            ep.log_step(action=[0.0, 0.0])

        # Exception on step 0 aborts episode without creating a 0-step ghost entry
        with pytest.raises(RuntimeError, match="boom"), rec.episode(task_name="aborted"):
            raise RuntimeError("boom")

        # Unclosed episode is auto-closed with ResourceWarning when TraceRecorder closes
        leaked_ep = rec.episode(task_name="unclosed")
        leaked_ep.log_step(action=[0.5, 0.6])
        with pytest.warns(ResourceWarning):
            rec.close()

    # Verify manifest, sanitized filenames, negative max_reward, and non-black float video
    manifest = json.loads((run_dir / "vlarux_manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["episodes"]) == 2
    ep0 = manifest["episodes"][0]
    assert ep0["num_steps"] == 3
    assert ep0["max_reward"] == pytest.approx(-1.2)
    assert ep0["has_latency"] is True
    assert ep0["cameras"]["CON"] == "cam_CON.mp4"
    assert ep0["cameras"]["Front"].lower() != ep0["cameras"]["front"].lower()
    assert "ghost" not in ep0["cameras"]

    # Decode first frame of float-encoded cam_CON.mp4 -> must be bright (~191), NOT 0!
    with av.open(str(run_dir / ep0["dir"] / "cam_CON.mp4")) as container:
        frame0 = next(container.decode(video=0)).to_ndarray(format="rgb24")
        assert float(frame0.mean()) > 150.0

    # Verify missing camera MP4 is caught by `vlarux validate --strict`!
    (run_dir / ep0["dir"] / "cam_CON.mp4").unlink()
    runner = CliRunner()
    rv_missing = runner.invoke(cli_app, ["validate", str(run_dir), "--strict", "--json"])
    assert rv_missing.exit_code == 2
    parsed_missing = json.loads(rv_missing.output)
    assert parsed_missing["valid"] is False and parsed_missing["missing_videos"] >= 1


def test_api_guards_dir_and_demo_cache_integrity(tmp_path: Path) -> None:
    assert "TraceRecorder" in dir(vlarux) and "EpisodeRecorder" in dir(vlarux)
    assert vlarux.EpisodeRecorder is EpisodeRecorder

    with pytest.raises(ValueError, match="not a single str"):
        TraceRecorder(tmp_path / "str_names", action_names="gripper")
    with pytest.raises(ValueError, match="not bool"):
        TraceRecorder(tmp_path / "bool_fps", fps=True)
    with pytest.raises(ValueError, match="crf must be in"):
        TraceRecorder(tmp_path / "bad_crf", crf=99)

    # Demo cache must detect deleted MP4 and regenerate cleanly
    demo_dir = tmp_path / "demo_cache"
    paths = generate_builtin_demo(demo_dir)
    mp4 = paths.run_a / "episodes" / "ep_0000" / "front.mp4"
    assert mp4.is_file() and mp4.stat().st_size > 256
    mp4.unlink()
    generate_builtin_demo(demo_dir)
    assert mp4.is_file() and mp4.stat().st_size > 256


def test_examples_emit_and_lerobot_eval_hook(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    script = repo_root / "examples" / "emit_vlarux_trace.py"
    out_dir = tmp_path / "ex_out"
    res = subprocess.run([sys.executable, str(script), "--out", str(out_dir)], capture_output=True, text=True)
    assert res.returncode == 0, f"{res.stdout}\n{res.stderr}"

    runner = CliRunner()
    for name in ("baseline.vlarux", "candidate.vlarux"):
        rv = runner.invoke(cli_app, ["validate", str(out_dir / name), "--strict", "--json"])
        assert rv.exit_code == 0, rv.output

    # Exercise examples/lerobot_eval_hook.py with batched (1, H, A) chunks and state_dim != action_dim
    hook_path = repo_root / "examples" / "lerobot_eval_hook.py"
    spec = importlib.util.spec_from_file_location("lerobot_eval_hook", hook_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class _MockEnv:
        def __init__(self) -> None:
            self._t = 0

        def reset(self, *, seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
            self._t = 0
            return self._obs(), {"prompt": f"seed-{seed}"}

        def _obs(self) -> dict[str, Any]:
            return {
                "state": np.zeros((5,), dtype=np.float32),  # 5-DoF state != 3-DoF action!
                "images": {"front": np.full((32, 32, 3), 100, dtype=np.uint8)},
            }

        def step(self, action: np.ndarray) -> tuple[dict[str, Any], float, bool, bool, dict[str, Any]]:
            self._t += 1
            done = self._t >= 6
            return self._obs(), 1.0 if done else 0.0, done, False, {"is_success": done}

    hook_trace = tmp_path / "hook.vlarux"
    mod.run_eval_with_vlarux(
        _MockEnv(),
        lambda _obs: np.ones((1, 4, 3), dtype=np.float32) * 0.25,  # batched (1, H=4, A=3)
        hook_trace,
        task_name="mock_pick",
        seeds=[10, 11],
        n_action_steps=8,  # > H=4 -> executed_steps must clamp to 4!
        max_steps=10,
        fps=20.0,
        action_names=["x", "y", "grip"],
        state_names=["s0", "s1", "s2", "s3", "s4"],
    )
    rv_hook = runner.invoke(cli_app, ["validate", str(hook_trace), "--strict", "--json"])
    assert rv_hook.exit_code == 0, rv_hook.output
    chunk0 = json.loads((hook_trace / "episodes" / "ep_0000" / "chunks.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert chunk0["executed_steps"] == 4


def test_trace_recorder_close_no_hang_on_parquet_io_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """R7-N1 regression: OSError during EpisodeRecorder.close() must NOT hang TraceRecorder.__exit__()."""
    from vlarux import trace as trace_mod

    def _boom(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("simulated disk full")

    monkeypatch.setattr(trace_mod.pq, "write_table", _boom)

    out_dir = tmp_path / "disk_full.vlarux"
    with (
        pytest.raises(OSError, match="simulated disk full"),
        TraceRecorder(out_dir, fps=20.0) as rec,
        rec.episode(task_name="fail_io") as ep,
    ):
        ep.log_step(action=[0.1, 0.2])

    assert (out_dir / "vlarux_manifest.json").is_file()
    assert trace_mod._safe_camera_stem("_-CON") == "cam_CON"
