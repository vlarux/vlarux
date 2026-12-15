"""A web handoff must carry the chosen evidence or fail visibly."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vlarux.adapters.detect import load_run_auto
from vlarux.forensics.engine import build_comparison_report
from vlarux.media.proxy import MediaProxyManager
from vlarux.server.app import ComparisonSession, create_app


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    for side in ("baseline", "candidate"):
        folder = tmp_path / side
        folder.mkdir()
        episodes = [
            {"episode_ix": i, "seed": 10 + i, "success": i != 8 or side == "baseline"}
            for i in range(10)
        ]
        data = {"per_task": [{"task_group": "pick", "task_id": 1, "metrics": {"per_episode": episodes}}]}
        (folder / "eval_info.json").write_text(json.dumps(data), encoding="utf-8")
    mgr = MediaProxyManager(cache_dir=tmp_path / "cache")
    report, tel = build_comparison_report(
        load_run_auto(tmp_path / "baseline", run_id="a"),
        load_run_auto(tmp_path / "candidate", run_id="b"),
        media_mgr=mgr,
    )
    return TestClient(create_app(ComparisonSession(report, tel, mgr)))


def test_handoff_starts_on_selected_ninth_pair(client: TestClient) -> None:
    original = client.get("/api/comparison").json()
    ids = [original["pairs"][i]["pair_id"] for i in (8, 2, 4)]
    result = client.post("/api/bundle", json={"pair_ids": ids})
    assert result.status_code == 200
    payload, _ = json.JSONDecoder().raw_decode(result.text.split("window.__VLARUX_BUNDLE__=", 1)[1])
    report = payload["report"]
    assert report["default_pair_id"] == ids[0]
    assert [p["pair_id"] for p in report["pairs"]] == ids
    assert report["stats"] == original["stats"]
    assert client.get("/api/comparison").json() == original


@pytest.mark.parametrize("selection", [[], ["missing"], ["pair_0000"] * 2, ["pair_0000", "pair_0001"]])
def test_invalid_or_oversize_selection_never_silently_truncated(client: TestClient, selection: list[str]) -> None:
    result = client.post("/api/bundle", json={"pair_ids": selection, "max_episodes": 1})
    assert result.status_code == 422
    assert result.json()["detail"]
