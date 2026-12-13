from __future__ import annotations

import builtins
import concurrent.futures
import io
import json
import struct
from pathlib import Path
from typing import Any

import h5py
import numpy as np
import pytest
from PIL import Image
from typer.testing import CliRunner

from vlarux.adapters.detect import load_run_auto
from vlarux.adapters.hdf5_rollout import load_hdf5_rollout_run
from vlarux.cli import app as cli_app
from vlarux.forensics.engine import build_comparison_report
from vlarux.ir.models import PairCategory, RunFormat
from vlarux.media.proxy import MediaProxyManager


def _jpeg_bytes(rgb: np.ndarray, pad_to: int = 0) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="JPEG", quality=80)
    raw = buf.getvalue()
    if pad_to > len(raw):
        raw = raw + b"\x00" * (pad_to - len(raw))
    return raw


def test_act_aloha_hdf5_uncompressed_and_compressed_jpeg_and_diff(tmp_path: Path) -> None:
    dir_a = tmp_path / "aloha_a"
    dir_b = tmp_path / "aloha_b"
    dir_a.mkdir()
    dir_b.mkdir()

    n_steps = 10
    frames_a = np.zeros((n_steps, 48, 64, 3), dtype=np.uint8)
    frames_b = np.zeros((n_steps, 48, 64, 3), dtype=np.uint8)
    for t in range(n_steps):
        frames_a[t, :, :] = (40 + t * 12, 160, 120)
        frames_b[t, :, :] = (200, 60 + t * 10, 80)

    # Run A: uncompressed RGB cam_high + compressed NUL-padded JPEG cam_wrist
    jpegs_a = [_jpeg_bytes(frames_a[t], pad_to=4096) for t in range(n_steps)]
    comp_arr_a = np.stack([np.frombuffer(b, dtype=np.uint8) for b in jpegs_a], axis=0)
    with h5py.File(str(dir_a / "bimanual_ep0_success.hdf5"), "w") as f:
        f.attrs["fps"] = 25.0
        f.attrs["success"] = True
        f.create_dataset("action", data=np.linspace(0.0, 0.5, n_steps * 14, dtype=np.float32).reshape(n_steps, 14))
        obs = f.create_group("observations")
        obs.create_dataset("qpos", data=np.zeros((n_steps, 14), dtype=np.float32))
        imgs = obs.create_group("images")
        imgs.create_dataset("cam_high", data=frames_a)
        imgs.create_dataset("cam_wrist", data=comp_arr_a)

    # Run B: regressed fail + NaN action injected at step 4
    act_b = np.linspace(0.0, 0.9, n_steps * 14, dtype=np.float32).reshape(n_steps, 14)
    act_b[4, 2] = np.nan
    with h5py.File(str(dir_b / "bimanual_ep0_fail.hdf5"), "w") as f:
        f.attrs["fps"] = 25.0
        f.attrs["success"] = False
        f.create_dataset("action", data=act_b)
        obs = f.create_group("observations")
        obs.create_dataset("qpos", data=np.ones((n_steps, 14), dtype=np.float32) * 0.2)
        imgs = obs.create_group("images")
        imgs.create_dataset("cam_high", data=frames_b)

    la = load_run_auto(dir_a, run_id="a")
    lb = load_run_auto(dir_b, run_id="b")
    assert la.run.detected_format == RunFormat.HDF5_ROLLOUT
    assert len(la.run.episodes) == 1
    assert len(la.run.episodes[0].cameras) == 2  # both uncompressed RGB and compressed JPEG extracted!
    assert la.run.episodes[0].action_dim == 14

    mgr = MediaProxyManager(cache_dir=tmp_path / "proxy_cache")
    rep, _ = build_comparison_report(la, lb, media_mgr=mgr)
    assert len(rep.pairs) == 1
    assert rep.pairs[0].category == PairCategory.REGRESSION
    assert any("NaN" in a.title for a in rep.pairs[0].alerts)


def test_robomimic_hdf5_multi_demo_natural_sort_and_missing_h5py_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h5_p = tmp_path / "lift_rollouts.hdf5"
    with h5py.File(str(h5_p), "w") as f:
        data = f.create_group("data")
        data.attrs["env_args"] = json.dumps({"env_name": "LiftCube"})
        for demo_num, rew_max in ((0, 1.0), (2, 0.0), (10, 1.0)):
            d = data.create_group(f"demo_{demo_num}")
            d.create_dataset("actions", data=np.full((8, 7), 0.1 * demo_num, dtype=np.float32))
            rews = np.zeros(8, dtype=np.float32)
            rews[-1] = rew_max
            d.create_dataset("rewards", data=rews)
            d.create_dataset("dones", data=np.array([0, 0, 0, 0, 0, 0, 0, 1], dtype=np.int8))
            obs = d.create_group("obs")
            obs.create_dataset("robot0_eef_pos", data=np.zeros((8, 3), dtype=np.float32))
            obs.create_dataset("agentview_image", data=np.full((8, 64, 64, 3), 80 + demo_num * 10, dtype=np.uint8))

    run, loader = load_hdf5_rollout_run(h5_p, label="rm", run_id="rm", video_cache_dir=tmp_path / "vcache")
    assert [ep.episode_index for ep in run.episodes] == [0, 2, 10]  # Natural numeric sort!
    assert [ep.success for ep in run.episodes] == [True, False, True]
    assert run.episodes[0].task_name == "LiftCube"
    assert run.episodes[0].cameras[0].camera_key == "agentview"
    tel0 = loader(run.episodes[0].episode_uid)
    assert tel0.state_names == ["robot0_eef_pos[0]", "robot0_eef_pos[1]", "robot0_eef_pos[2]"]

    # Missing h5py raises actionable install hint
    real_import = builtins.__import__

    def _block_h5py(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "h5py":
            raise ImportError("No module named 'h5py'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _block_h5py)
    with pytest.raises(RuntimeError, match=r"pip install 'vlarux\[hdf5\]'"):
        load_hdf5_rollout_run(h5_p, label="rm", run_id="rm")


def test_cli_demo_and_ckpt_diff_end_to_end(tmp_path: Path) -> None:
    runner = CliRunner()
    demo_dir = tmp_path / "demo_ws"
    bundle_html = tmp_path / "demo_report.html"

    # 1. `vlarux demo --bundle-out` synthesizes runs + exports self-contained HTML bundle cleanly
    r_demo = runner.invoke(cli_app, ["demo", "--dir", str(demo_dir), "--bundle-out", str(bundle_html)])
    assert r_demo.exit_code == 0, r_demo.output
    assert bundle_html.is_file() and bundle_html.stat().st_size > 100_000
    assert "Action Chunk Seam Discontinuity" in r_demo.output
    assert "Inference Deadline Miss" in r_demo.output
    html_text = bundle_html.read_text(encoding="utf-8")
    assert str(tmp_path) not in html_text  # Default path redaction works!

    # 2. `vlarux ckpt-diff --ci-gate` exits 2 on critical 3.32σ norm_stats drift, and 0 on identical ckpt
    r_drift = runner.invoke(
        cli_app,
        ["ckpt-diff", str(demo_dir / "ckpt_baseline"), str(demo_dir / "ckpt_candidate"), "--ci-gate", "--json"],
    )
    assert r_drift.exit_code == 2
    diff_data = json.loads(r_drift.output)
    assert diff_data["critical_count"] >= 1

    r_same = runner.invoke(
        cli_app,
        ["ckpt-diff", str(demo_dir / "ckpt_baseline"), str(demo_dir / "ckpt_baseline"), "--ci-gate"],
    )
    assert r_same.exit_code == 0


def test_r4_hdf5_memory_bombs_external_link_softlink_concurrency_and_dotfile(tmp_path: Path) -> None:
    # 1. Sparse chunked multi-TiB HDF5 memory bomb MUST be rejected pre-read (<100ms, 0 OOM!)
    bomb_h5 = tmp_path / "bomb.hdf5"
    with h5py.File(str(bomb_h5), "w") as f:
        f.attrs["fps"] = np.array([20.0, 30.0])  # multi-element ndarray attr (no ambiguous truth crash!)
        f.attrs["task_name"] = np.bytes_(b"aloha_peg")
        f.create_dataset("action", shape=(10, 10_000, 10_000, 10_000), chunks=(1, 1, 1, 1), dtype="f4")
        f.create_dataset("dones", shape=(10**14,), chunks=(1024,), dtype="i1")
        f.create_dataset("rewards", data=np.array([b"not_a_float"], dtype="S16"))
        obs = f.create_group("observations")
        imgs = obs.create_group("images")
        imgs.create_dataset("huge_4d_f32", shape=(1, 10**7, 10**7, 3), chunks=(1, 1, 1, 3), dtype="f4")
        imgs.create_dataset("huge_2d_u8", shape=(1, 10**14), chunks=(1, 1024), dtype="u1")

    run_bomb, _ = load_hdf5_rollout_run(bomb_h5, label="bomb", run_id="bomb", video_cache_dir=tmp_path / "vc1")
    assert len(run_bomb.episodes) == 1
    assert run_bomb.episodes[0].task_name == "aloha_peg"
    assert run_bomb.episodes[0].cameras == []
    assert run_bomb.episodes[0].num_steps == 0

    # 2. ExternalLink blocked + dangling SoftLink degraded cleanly (zero out-of-tree read, zero KeyError!)
    secret_h5 = tmp_path / "outside_secret.hdf5"
    with h5py.File(str(secret_h5), "w") as sf:
        sf.create_dataset("secret_act", data=np.ones((5, 3), dtype=np.float32) * 99.0)

    link_h5 = tmp_path / "links.hdf5"
    with h5py.File(str(link_h5), "w") as lf:
        lf["action"] = h5py.ExternalLink(str(secret_h5), "/secret_act")
        lf["rewards"] = h5py.SoftLink("/does_not_exist")

    run_links, loader_links = load_hdf5_rollout_run(link_h5, label="lnk", run_id="lnk", video_cache_dir=tmp_path / "vc2")
    assert any("Blocked external HDF5 link" in w for w in run_links.warnings)
    assert loader_links(run_links.episodes[0].episode_uid).actions == []

    # 3. 8 concurrent threads extracting the same HDF5 camera MUST all succeed (0 dropped cameras!)
    conc_h5 = tmp_path / "concurrent_ep0.hdf5"
    with h5py.File(str(conc_h5), "w") as cf:
        cf.attrs["fps"] = 20.0
        cf.create_dataset("action", data=np.zeros((6, 4), dtype=np.float32))
        imgs = cf.create_group("observations").create_group("images")
        imgs.create_dataset("cam_high", data=np.full((6, 48, 64, 3), 120, dtype=np.uint8))

    shared_cache = tmp_path / "shared_vcache"
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(
            pool.map(
                lambda _: load_hdf5_rollout_run(conc_h5, label="c", run_id="c", video_cache_dir=shared_cache)[0],
                range(8),
            )
        )
    assert [len(r.episodes[0].cameras) for r in results] == [1] * 8

    # Corrupt cached MP4 (>256 bytes) is detected and re-extracted cleanly
    cached_mp4 = Path(results[0].episodes[0].cameras[0].video_path)
    cached_mp4.write_bytes(b"CORRUPT_MP4_BYTES_" * 40)
    run_repaired, _ = load_hdf5_rollout_run(conc_h5, label="c", run_id="c", video_cache_dir=shared_cache)
    assert len(run_repaired.episodes[0].cameras) == 1

    # 4. Dotfile `._episode_0.hdf5` inside CSV folder MUST NOT misroute into HDF5 loader!
    csv_dir = tmp_path / "csv_with_appledouble"
    csv_dir.mkdir()
    (csv_dir / "._episode_0.hdf5").write_bytes(b"macOS AppleDouble junk")
    (csv_dir / "ep0_success.csv").write_text("timestamp,action_0,action_1\n0.0,0.1,0.2\n0.1,0.2,0.3\n", encoding="utf-8")
    loaded_csv = load_run_auto(csv_dir, run_id="csv")
    assert loaded_csv.run.detected_format == RunFormat.GENERIC_TABLE


def test_r4_cli_ckpt_diff_markup_validate_strict_schema_and_oserror_guards(tmp_path: Path) -> None:
    runner = CliRunner()

    # 1. Rich MarkupError & extreme 1e308 RFC 8259 JSON & regular-file rejection in `ckpt-diff`
    ck_a = tmp_path / "ck_a"
    ck_b = tmp_path / "ck_b"
    ck_a.mkdir()
    ck_b.mkdir()
    (ck_a / "config.json").write_text(json.dumps({"type": "act[/bold]", "chunk_size": {"bad": 1}, "n_action_steps": 0}), encoding="utf-8")
    (ck_b / "config.json").write_text(json.dumps({"type": "act[/cyan]", "chunk_size": 16, "n_action_steps": 8}), encoding="utf-8")
    # Write safetensors with markup-like key & huge 1e308 mean drift
    hdr_a = json.dumps({"action[/cyan].mean": {"dtype": "F64", "shape": [1], "data_offsets": [0, 8]}, "action[/cyan].std": {"dtype": "F64", "shape": [1], "data_offsets": [8, 16]}}).encode("utf-8")
    (ck_a / "s.safetensors").write_bytes(struct.pack("<Q", len(hdr_a)) + hdr_a + np.array([1e308, 1.0], dtype="<f8").tobytes())
    (ck_a / "policy_preprocessor.json").write_text(json.dumps({"steps": [{"registry_name": "normalizer_processor", "state_file": "s.safetensors", "config": {}}]}), encoding="utf-8")
    hdr_b = json.dumps({"action[/cyan].mean": {"dtype": "F64", "shape": [1], "data_offsets": [0, 8]}, "action[/cyan].std": {"dtype": "F64", "shape": [1], "data_offsets": [8, 16]}}).encode("utf-8")
    (ck_b / "s.safetensors").write_bytes(struct.pack("<Q", len(hdr_b)) + hdr_b + np.array([-1e308, 1.0], dtype="<f8").tobytes())
    (ck_b / "policy_preprocessor.json").write_text(json.dumps({"steps": [{"registry_name": "normalizer_processor", "state_file": "s.safetensors", "config": {}}]}), encoding="utf-8")

    r_term = runner.invoke(cli_app, ["ckpt-diff", str(ck_a), str(ck_b)])
    assert r_term.exit_code == 0, r_term.output
    r_json = runner.invoke(cli_app, ["ckpt-diff", str(ck_a), str(ck_b), "--json"])
    assert r_json.exit_code == 0, r_json.output
    # Strict RFC 8259 check: no Infinity / NaN tokens!
    json.loads(r_json.output, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))

    r_file = runner.invoke(cli_app, ["ckpt-diff", str(ck_a / "config.json"), str(ck_b)])
    assert r_file.exit_code == 1
    assert "must be a checkpoint directory" in r_file.output

    # 2. `vlarux validate` rejects corrupt parquet, schema-invalid manifest, Infinity, and corrupt chunks.jsonl!
    bad_tr = tmp_path / "bad_trace.vlarux"
    (bad_tr / "episodes" / "ep0").mkdir(parents=True)
    (bad_tr / "episodes" / "ep0" / "steps.parquet").write_bytes(b"NOT_A_PARQUET_FILE")
    (bad_tr / "episodes" / "ep0" / "chunks.jsonl").write_text('{"step_index": -5, "chunk": "broken"}\n', encoding="utf-8")
    (bad_tr / "vlarux_manifest.json").write_text(
        '{"schema_version": "1.0", "fps": Infinity, "episodes": [{"dir": "episodes/ep0", "episode_index": -1, "has_chunks": true}]}',
        encoding="utf-8",
    )
    rv_bad = runner.invoke(cli_app, ["validate", str(bad_tr), "--json"])
    assert rv_bad.exit_code == 2
    v_obj = json.loads(rv_bad.output)
    assert v_obj["valid"] is False
    assert len(v_obj["errors"]) >= 2

    # 3. CLI filesystem OSError catches on `demo --dir <file>` and `schema -o <dir>`
    blocker_file = tmp_path / "blocker_file"
    blocker_file.write_text("x", encoding="utf-8")
    r_demo_err = runner.invoke(cli_app, ["demo", "--dir", str(blocker_file), "--summary-only"])
    assert r_demo_err.exit_code == 1
    r_schema_err = runner.invoke(cli_app, ["schema", "-o", str(tmp_path)])
    assert r_schema_err.exit_code == 1


def test_r5_hdf5_chained_softlink_vds_cycle_1d_bomb_and_validate_utf8_and_demo_repair(tmp_path: Path) -> None:
    import shutil

    from vlarux.demo_gen import generate_builtin_demo

    # 1. Chained SoftLink -> ExternalLink, Virtual Dataset (VDS), cyclic SoftLink, and 1D S2000000000 / subarray bombs!
    ext_h5 = tmp_path / "ext_secret.hdf5"
    with h5py.File(str(ext_h5), "w") as sf:
        sf.create_dataset("secret", data=np.ones((4, 3), dtype=np.float32) * 77.0)

    evil_h5 = tmp_path / "r5_evil.hdf5"
    with h5py.File(str(evil_h5), "w") as ef:
        # Chained SoftLink -> ExternalLink
        ef["pivot"] = h5py.ExternalLink(str(ext_h5), "/secret")
        ef["action"] = h5py.SoftLink("/pivot")
        # Cyclic SoftLink
        ef["loop_a"] = h5py.SoftLink("/loop_b")
        ef["loop_b"] = h5py.SoftLink("/loop_a")
        ef["rewards"] = h5py.SoftLink("/loop_a")
        # External Virtual Dataset
        obs = ef.create_group("observations")
        layout = h5py.VirtualLayout(shape=(4, 3), dtype="f4")
        layout[:] = h5py.VirtualSource(str(ext_h5), "secret", shape=(4, 3))
        obs.create_virtual_dataset("qpos", layout)
        # 1D sparse fixed-string bomb & subarray bomb
        imgs = obs.create_group("images")
        imgs.create_dataset("bomb_s2g", shape=(1,), chunks=(1,), dtype="S200000000")
        imgs.create_dataset("bomb_subarr", shape=(1,), chunks=(1,), dtype=np.dtype(("u1", (10000, 10000))))

    run_evil, loader_evil = load_hdf5_rollout_run(evil_h5, label="ev", run_id="ev", video_cache_dir=tmp_path / "vc_r5")
    tel_evil = loader_evil(run_evil.episodes[0].episode_uid)
    assert tel_evil.actions == []
    assert tel_evil.states == []
    assert run_evil.episodes[0].cameras == []
    assert any("Blocked external HDF5 link" in w for w in run_evil.warnings)
    assert any("Blocked HDF5 virtual dataset" in w for w in run_evil.warnings)
    assert any("Blocked cyclic HDF5 SoftLink" in w for w in run_evil.warnings)
    assert sum("oversized 1D HDF5 image dataset" in w for w in run_evil.warnings) == 2

    # 1b. Same-file VDS -> ExternalLink, intermediate SoftLink cycle, and exponential SoftLink DAG bomb!
    dag_h5 = tmp_path / "r6_dag_vds.hdf5"
    with h5py.File(str(dag_h5), "w") as df:
        # Same-file VDS pointing to an ExternalLink inside the same file
        df["pivot_ext"] = h5py.ExternalLink(str(ext_h5), "/secret")
        v_layout = h5py.VirtualLayout(shape=(4, 3), dtype="f4")
        v_layout[:] = h5py.VirtualSource(".", "/pivot_ext", shape=(4, 3))
        df.create_virtual_dataset("action", v_layout)
        # Intermediate SoftLink cycle: a -> /b/x, b -> /a/y
        df["cyc_a"] = h5py.SoftLink("/cyc_b/x")
        df["cyc_b"] = h5py.SoftLink("/cyc_a/y")
        df["rewards"] = h5py.SoftLink("/cyc_a/z")
        # SoftLink DAG bomb (depth 12, fanout 4 -> 4^12 = 16M without budget!)
        df["g"] = h5py.SoftLink("/")
        for lvl in range(12):
            nxt = f"s_{lvl + 1}" if lvl < 11 else "g"
            df[f"s_{lvl}"] = h5py.SoftLink(f"/{nxt}/{nxt}/{nxt}/{nxt}")
        df["dones"] = h5py.SoftLink("/s_0/leaf")

    run_dag, loader_dag = load_hdf5_rollout_run(dag_h5, label="dag", run_id="dag", video_cache_dir=tmp_path / "vc_r6")
    assert len(run_dag.episodes) == 1
    assert loader_dag(run_dag.episodes[0].episode_uid).actions == []
    assert any("Blocked HDF5 virtual dataset" in w for w in run_dag.warnings)
    assert any("Blocked cyclic HDF5 SoftLink" in w for w in run_dag.warnings)
    assert any("exceeding total step budget" in w for w in run_dag.warnings)

    # 1c. Extreme std scale-drift (1e308 vs 1e-6) produces zero RuntimeWarning and finite/null JSON
    import warnings as py_warnings

    from vlarux.forensics.engine import _audit_checkpoint_contracts
    from vlarux.ir.models import CheckpointContract, NormStatSummary

    with py_warnings.catch_warnings():
        py_warnings.simplefilter("error", RuntimeWarning)
        ck1 = CheckpointContract(path="a", ecosystem="lerobot", norm_stats={"action": NormStatSummary(feature_key="action", dim=1, mean=[0.0], std=[1e308])})
        ck2 = CheckpointContract(path="b", ecosystem="lerobot", norm_stats={"action": NormStatSummary(feature_key="action", dim=1, mean=[0.0], std=[1e-6])})
        r6_alerts = _audit_checkpoint_contracts(ck1, ck2)
        assert any(">1e300x std" in a.title and a.metric_value is None for a in r6_alerts)

    # 2. `vlarux validate` handles non-UTF-8 binary chunks.jsonl cleanly (valid JSON output, exit 2)
    bin_tr = tmp_path / "bin_chunks.vlarux"
    (bin_tr / "episodes" / "ep0").mkdir(parents=True)
    (bin_tr / "episodes" / "ep0" / "chunks.jsonl").write_bytes(b"\xff\xfe\x00\x80INVALID_UTF8")
    (bin_tr / "vlarux_manifest.json").write_text(
        json.dumps({"schema_version": "1.0", "fps": 20.0, "episodes": [{"dir": "episodes/ep0", "episode_index": 0, "has_chunks": True}]}),
        encoding="utf-8",
    )
    runner = CliRunner()
    rv_bin = runner.invoke(cli_app, ["validate", str(bin_tr), "--json"])
    assert rv_bin.exit_code == 2
    parsed_bin = json.loads(rv_bin.output)
    assert parsed_bin["valid"] is False
    assert any("Failed reading" in e for e in parsed_bin["errors"])

    # 3. `generate_builtin_demo` restores deleted episode dir AND deleted checkpoint `.safetensors`
    demo_dir = tmp_path / "demo_repair"
    paths1 = generate_builtin_demo(demo_dir)
    ep0_dir = paths1.run_a / "episodes" / "ep_0000"
    sf_file = paths1.ckpt_a / "policy_preprocessor_step_0_normalizer_processor.safetensors"
    assert ep0_dir.is_dir() and sf_file.is_file()
    shutil.rmtree(ep0_dir)
    sf_file.unlink()
    generate_builtin_demo(demo_dir)
    assert (ep0_dir / "steps.parquet").is_file() and sf_file.is_file()


