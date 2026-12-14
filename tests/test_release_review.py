"""End-to-end counterexamples from the 0.1.0 release review."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner
from websockets.asyncio.server import ServerConnection, serve

from vlarux import TraceRecorder
from vlarux.cli import app
from vlarux.forensics.engine import _detect_first_divergence_index
from vlarux.ir.models import ComparisonReport
from vlarux.probe.canary import ProbeConfig, run_live_server_probe
from vlarux.tap.codecs import pack_openpi_msgpack


def review(root: Path, expected: int) -> ComparisonReport:
    output = root / "report.json"
    res = CliRunner().invoke(
        app,
        [
            "diff",
            str(root / "A"),
            str(root / "B"),
            "--ci-gate",
            "--json-out",
            str(output),
            "--md-out",
            str(root / "review.md"),
        ],
    )
    assert res.exit_code == expected, res.output
    return ComparisonReport.model_validate_json(output.read_bytes())


def dataset(
    root: Path,
    side: str,
    scores: list[bool | None],
    task: int = 0,
    offset: int = 0,
    repeat: bool = False,
) -> None:
    path = root / side
    path.mkdir()
    metrics = {
        "per_episode": [
            dict(episode_ix=i, seed=offset if repeat else offset + i, success=x)
            for i, x in enumerate(scores)
        ]
    }
    (path / "eval_info.json").write_text(
        json.dumps({"per_task": [dict(task_group="test", task_id=task, metrics=metrics)]})
    )


@pytest.mark.parametrize(
    ("task", "offset", "repeat"), [(1, 100, False), (0, 100, False), (0, 0, True)]
)
def test_no_inference_for_unmatched_or_duplicate_keys(
    tmp_path: Path, task: int, offset: int, repeat: bool
) -> None:
    dataset(tmp_path, "A", [True] * 6, repeat=repeat)
    dataset(tmp_path, "B", [False] * 6, task, offset, repeat)
    r = review(tmp_path, 3)
    assert r.stats.n_paired == 0 and not r.stats.a_pass_b_fail
    assert r.stats.mcnemar_exact_p is None and "SIGNIFICANT" not in r.stats.verdict_label
    assert "INSUFFICIENT" in (tmp_path / "review.md").read_text(encoding="utf8")


def test_unscored_cannot_authorize_release(tmp_path: Path) -> None:
    for side in "AB":
        dataset(tmp_path, side, [None] * 6)
    assert review(tmp_path, 3).stats.n_paired == 0


@pytest.mark.parametrize("reverse", [False, True])
def test_partial_coverage_uses_same_denominator(tmp_path: Path, reverse: bool) -> None:
    dataset(tmp_path, "A", [True] * 10 + ([] if reverse else [False] * 10))
    dataset(tmp_path, "B", [True] * 10 + [False] * 10 if reverse else [True] * 5 + [False] * 5)
    s = review(tmp_path, 3).stats
    assert s.n_paired == 10
    assert s.delta_pp == (0 if reverse else -50)
    assert s.overall_delta_pp == (-50 if reverse else 0)


@pytest.mark.parametrize("wins", [19, 20])
def test_exact_five_point_boundary(tmp_path: Path, wins: int) -> None:
    dataset(tmp_path, "A", [True] * wins + [False] * (20 - wins))
    dataset(tmp_path, "B", [True] * (wins - 1) + [False] * (21 - wins))
    assert review(tmp_path, 0).stats.delta_pp == -5


def test_actual_regression(tmp_path: Path) -> None:
    dataset(tmp_path, "A", [True] * 6)
    dataset(tmp_path, "B", [False] * 6)
    assert review(tmp_path, 2).stats.mcnemar_exact_p == pytest.approx(0.03125)


def test_two_empty_ckpts_are_inconclusive(tmp_path: Path) -> None:
    for side in "AB":
        (tmp_path / side).mkdir()
    res = CliRunner().invoke(
        app, ["ckpt-diff", str(tmp_path / "A"), str(tmp_path / "B"), "--ci-gate", "--json"]
    )
    assert res.exit_code == 3
    assert json.loads(res.output)["evidence_gaps"]


def test_single_spike_is_not_a_sustained_divergence() -> None:
    assert _detect_first_divergence_index([0.0] * 8 + [0.001] + [0.0] * 9)[0] is None


def test_distinct_clocks_skip_frame_subtraction(tmp_path: Path) -> None:
    for side, fps in (("A", 20), ("B", 10)):
        with (
            TraceRecorder(tmp_path / side, fps=fps, action_names=["elbow"]) as rec,
            rec.episode(task_name="reach", seed=1) as ep,
        ):
            for i in range(fps + 1):
                ep.log_step(action=[0.5 * i / fps], timestamp_s=i / fps)
            ep.set_outcome(success=True)
    p = review(tmp_path, 3).pairs[0]
    assert p.first_divergence_frame is None and p.dtw_distance is None


async def test_probe_cannot_mistake_call_counter_for_vision() -> None:
    async def mock(ws: ServerConnection) -> None:
        await ws.send(pack_openpi_msgpack({"policy": "ignores_all_images"}))
        n = 0
        async for _ in ws:
            n += 1
            await ws.send(
                pack_openpi_msgpack({"actions": np.full((8, 7), n * 0.001, dtype=np.float32)})
            )

    async with serve(mock, "127.0.0.1", 0, compression=None) as srv:
        report = await run_live_server_probe(
            ProbeConfig(target_uri=f"ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}")
        )
    assert not report.passed
    assert all(
        c.status != "PASS"
        for c in report.checks
        if c.check_id in {"vision_bypass", "color_orientation_sensitivity"}
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("success", "false"),
        ("seed", 0.2),
        ("seed", False),
        ("initial_state_id", "other"),
        ("protocol_id", "other"),
    ],
)
def test_bad_or_conflicting_evidence(tmp_path: Path, field: str, value: object) -> None:
    for side in "AB":
        dataset(tmp_path, side, [True])
    path = tmp_path / "B" / "eval_info.json"
    data = json.loads(path.read_text())
    target = data if field == "protocol_id" else data["per_task"][0]["metrics"]["per_episode"][0]
    target[field] = value
    path.write_text(json.dumps(data))
    assert review(tmp_path, 3).stats.n_paired == 0


def test_full_horizon_is_not_a_measured_drop(tmp_path: Path) -> None:
    from vlarux.adapters.checkpoint import inspect_checkpoint

    (tmp_path / "config.json").write_text('{"chunk_size":50,"n_action_steps":50}')
    contract = inspect_checkpoint(tmp_path)
    assert contract.n_action_steps == contract.chunk_size == 50
    assert not contract.warnings


def test_missing_task_identity_blocks_inference(tmp_path: Path) -> None:
    for side in "AB":
        (tmp_path / side).mkdir()
        (tmp_path / side / "eval_info.json").write_text(
            '{"per_episode":[{"success":true,"seed":1}]}'
        )
    assert review(tmp_path, 3).stats.n_paired == 0


def test_invalid_checkpoint_mean_is_not_zero(tmp_path: Path) -> None:
    for side in "AB":
        (tmp_path / side).mkdir()
        (tmp_path / side / "norm_stats.json").write_text(
            '{"norm_stats":{"actions":{"mean":[null],"std":[1]}}}'
        )
    res = CliRunner().invoke(
        app, ["ckpt-diff", str(tmp_path / "A"), str(tmp_path / "B"), "--ci-gate"]
    )
    assert res.exit_code != 0


def test_disagreeing_labels_cannot_be_scored(tmp_path: Path) -> None:
    for side in "AB":
        dataset(tmp_path, side, [True])
    path = tmp_path / "B" / "eval_info.json"
    content = json.loads(path.read_text())
    content["per_task"][0]["metrics"]["successes"] = [False]
    path.write_text(json.dumps(content))
    assert review(tmp_path, 3).stats.n_paired == 0
