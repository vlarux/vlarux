"""Run locked comparisons on the local real-data fixtures. No labels go into scoring."""

import csv
import json
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pyarrow.parquet as pq

from vlarux.acceptance.signals import Grip, priority, rank_key, retry_events

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "fixtures_real/screening_lab"
ARM = LAB / "armnetbench_v01_lerobot_so101"
OUT = ROOT / "docs/screening-study"
PROFILE = Grip(closed=4, opened=8)


class Result(NamedTuple):
    episode: int
    duration: float
    score: int
    events: str
    label: str


def labels(name: str) -> dict[int, str]:
    file = {"bolt": "wrist"}.get(name, name)
    data = json.loads((OUT / f"{file}-review.json").read_text(encoding="utf8"))
    return {int(i): k for k in ("visible", "uncertain", "not_observed") for i in data[k]}


def readings(root: Path, ids: set[int]) -> dict[int, list[float]]:
    out: dict[int, list[float]] = {}
    for part in sorted((root / "data").rglob("*.parquet")):
        t = pq.read_table(part, columns=["episode_index", "frame_index", "observation.state"])
        ep = t["episode_index"].to_numpy()
        frames = t["frame_index"].to_numpy()
        jaw = np.stack(t["observation.state"].to_numpy())[:, 5]
        for i in ids.intersection(ep.tolist()):
            v = jaw[ep == i]
            assert i not in out and np.array_equal(frames[ep == i], np.arange(len(v)))
            out[i] = v.tolist()
    assert set(out) == ids
    return out


def score(name: str) -> list[Result]:
    tags = labels(name)
    root = LAB / "so101-bolt-insert-hil" if name.startswith("bolt") else ARM
    if name == "ring":
        wrist = "videos/observation.images.wrist/file_index"
        rows = pq.read_table(
            root / "meta/episodes",
            columns=["tasks", "policy_type", "success_class", wrist, "episode_index"],
        ).to_pylist()
        expected = {
            r["episode_index"]
            for r in rows
            if r["policy_type"] != "teleoperated"
            and r["success_class"] == "successful"
            and "ring into" in r["tasks"][0]
            and r[wrist] != 0
        }
        assert len(expected) == 76 and set(tags) == expected
    fps = json.loads((root / "meta/info.json").read_text())["fps"]
    out = []
    for i, x in readings(root, set(tags)).items():
        events = retry_events(x, fps, PROFILE)
        out.append(
            Result(i, len(x) / fps, priority(events), " ".join(str(a) for a, _ in events), tags[i])
        )
    return out


def compare(name: str) -> None:
    results = score(name)
    output: list[tuple[str | int | float, ...]] = []
    for signal in [False, True]:
        method = "signals" if signal else "duration"
        ranked = sorted(
            results, key=lambda x: rank_key(x.score if signal else 0, x.duration, str(x.episode))
        )
        positives = sum(r.label == "visible" for r in ranked)
        confirmed = [r for r in ranked if r.label != "uncertain"]
        ranks = [i for i, r in enumerate(confirmed, 1) if r.label == "visible"]
        ap = sum(j / k for j, k in enumerate(ranks, 1)) / positives
        print(name, method, "AP", round(ap, 4), "visible", positives)
        for k in sorted({5, 10, len(ranked) // 4}):
            sel = ranked[:k]
            print(
                k,
                sum(r.label == "visible" for r in sel),
                "uncertain",
                sum(r.label == "uncertain" for r in sel),
                "s",
                round(sum(r.duration for r in sel), 2),
            )
        output.extend((method, i, *r) for i, r in enumerate(ranked, 1))
    with (OUT / f"ranking-{name}.csv").open("w", encoding="utf8", newline="") as f:
        w = csv.writer(f, lineterminator=chr(10))
        w.writerow(("method", "rank", *Result._fields))
        w.writerows(output)


if __name__ == "__main__":
    for name in ("basket", "shelf", "bolt", "ring", "bolt1"):
        compare(name)
