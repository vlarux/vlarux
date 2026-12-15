"""Blind object holdout on a pinned set of two-hand real robot failure episodes."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from scipy.stats import binomtest
from scripts.contact_features import LEARNED, METHODS, contact_delta, features, fit, peak
from scripts.recovery_bench import fetch_missing, source_hash, tie_limits

ROOT = Path(__file__).resolve().parents[1]
REPO = "KGB0/pick_and_place_failure_labeling"
REV = "6ba69839b27ed99d0f214bbbb8c52ca31f2d3bc6"
INPUT = ROOT / "fixtures_real/ops/fingers/pick_and_place_failure_labeling"
PLAN = ROOT / "docs/screening-study/contact-protocol.zh.md"
HISTORY = {1: 28, 2: 31, 3: 19, 4: 22}
HELD = {5: 21, 6: 6, 7: 31, 10: 16, 13: 20}
LABELS = {"slip": 0, "collision": 1, "missed_grasp": 2, "off_target": 3, "wrong_orientation": 4}
TARGET = {0, 2}
EVENTS = "meta/failure_labels.jsonl"
DATA = "data/chunk-000/episode_{:06d}.parquet"


def verify(*, download: bool, events: bool) -> list[str]:
    manifest = INPUT.with_suffix(".json")
    fetch_missing(
        manifest, f"https://huggingface.co/api/datasets/{REPO}/revision/{REV}?blobs=true", download
    )
    source = json.loads(manifest.read_bytes())
    if source["sha"] != REV or source["id"] != REPO:
        raise ValueError("Unexpected input release")
    rows = {r["rfilename"]: r for r in source["siblings"]}
    names = ["meta/info.json", "meta/tasks.jsonl", *(DATA.format(i) for i in range(194))]
    if events:
        names.append(EVENTS)

    def checked(name: str) -> None:
        p = INPUT / name
        r = rows[name]
        fetch_missing(p, f"https://huggingface.co/datasets/{REPO}/resolve/{REV}/{name}", download)
        raw = p.read_bytes()
        if "lfs" in r:
            ok = hashlib.sha256(raw).hexdigest() == r["lfs"]["sha256"]
        else:
            key = hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes(1) + raw).hexdigest()
            ok = key == r["blobId"]
        if len(raw) != r["size"] or not ok:
            raise ValueError(f"Input digest failed for {name}")

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(checked, names))
    info = json.loads((INPUT / "meta/info.json").read_bytes())
    sensors = sorted(k for k in info["features"] if k.startswith("observation.tactiles."))
    if (
        info["fps"] != 30
        or info["total_episodes"] != 194
        or len(sensors) != 34
        or info["robot_type"] != "Unitree_G1_Inspire"
    ):
        raise ValueError("Wrong device, rate or sensors")
    return sensors


def history_target(path: Path, task: int) -> np.ndarray:
    if task not in HISTORY:
        raise ValueError("Only history rows can provide training labels")
    field = "annotation.failure.failure_type_id"
    data = pq.read_table(path, columns=["task_index", field])
    if not np.all(data["task_index"].to_numpy() == task):
        raise ValueError("Unexpected history task")
    y = data[field].to_numpy()
    if not set(y).issubset({-1, *LABELS.values()}):
        raise ValueError("Unexpected history class")
    return np.isin(y, list(TARGET))


def event_mask(uid: int, n: int, events: list[dict[str, int | str]]) -> np.ndarray:
    mask = np.zeros(n, dtype=bool)
    for e in events:
        start = int(e["start_frame"])
        end = int(e["end_frame_exclusive"])
        code = int(e["failure_type_id"])
        if (
            e["episode_index"] != uid
            or e["episode_length_frames"] != n
            or not 0 <= start < end <= n
            or LABELS.get(str(e["failure_type"])) != code
        ):
            raise ValueError(f"{uid}: invalid interval")
        if code in TARGET:
            mask[start:end] = True
    return mask


def example(i: int, sensors: list[str], seen: set[str]) -> tuple[int, dict[str, np.ndarray]]:
    path = INPUT / DATA.format(i)
    fields = [
        "episode_index",
        "frame_index",
        "task_index",
        "timestamp",
        "observation.state",
        "action",
        *sensors,
    ]
    t = pq.read_table(path, columns=fields)
    n = len(t)
    task = int(t["task_index"][0].as_py())
    if (
        task not in HISTORY | HELD
        or not np.all(t["task_index"].to_numpy() == task)
        or not np.all(t["episode_index"].to_numpy() == i)
        or not np.array_equal(t["frame_index"].to_numpy(), np.arange(n))
        or not np.allclose(t["timestamp"].to_numpy(), np.arange(n) / 30, atol=0.001, rtol=0)
    ):
        raise ValueError(f"{i}: clock or identity mismatch")
    q, u = (np.asarray(t[k].to_pylist(), dtype=np.float64) for k in ("observation.state", "action"))
    h = hashlib.sha256(q.tobytes()).hexdigest()
    if h in seen:
        raise ValueError(f"{i}: repeated state sequence")
    seen.add(h)
    pressure = np.column_stack(
        [contact_delta([item["bytes"] for item in t[k].to_pylist()]) for k in sensors]
    )
    return task, features(q, u, pressure)


def lock(dest: Path) -> dict[str, str]:
    return {
        "source": REV,
        "plan": source_hash(PLAN),
        "code": source_hash(Path(__file__)),
        "features": source_hash(Path(__file__).with_name("contact_features.py")),
        "helpers": source_hash(Path(__file__).with_name("recovery_bench.py")),
        "scores": source_hash(dest / "scores.csv"),
    }


def score(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=False)
    sensors = verify(download=False, events=False)
    data = {}
    tasks = {}
    seen: set[str] = set()
    for i in range(194):
        tasks[i], data[i] = example(i, sensors, seen)
        if i % 20 == 19:
            print(i + 1, "episodes read", flush=True)
    if Counter(tasks.values()) != HISTORY | HELD:
        raise ValueError("Task counts differ from the protocol")
    ids = [i for i in data if tasks[i] in HISTORY]
    y = np.concatenate([history_target(INPUT / DATA.format(i), tasks[i]) for i in ids])
    models = {m: fit(np.vstack([data[i][m] for i in ids]), y) for m in LEARNED}
    with (dest / "scores.csv").open("x", encoding="utf8", newline="") as f:
        w = csv.writer(f, lineterminator=chr(10))
        w.writerow(
            ["id", "source", "task", "frames", *(col for m in METHODS for col in (m, m + "_frame"))]
        )
        for i, x in data.items():
            if tasks[i] in HELD:
                source = hashlib.sha256((REV + DATA.format(i)).encode()).hexdigest()
                peaks = [peak(models[m](x[m]) if m in models else x[m]) for m in METHODS]
                w.writerow(
                    [i, source, tasks[i], len(x["speed"]), *(v for pair in peaks for v in pair)]
                )
    (dest / "lock.json").write_text(json.dumps(lock(dest), indent=2) + chr(10), encoding="utf8")


def summarize(
    rows: dict[int, dict[str, str]], masks: dict[int, np.ndarray]
) -> tuple[dict[str, object], list[dict[str, int]]]:
    if (
        not rows
        or masks.keys() != rows.keys()
        or any(int(rows[i]["frames"]) != len(m) for i, m in masks.items())
    ):
        raise ValueError("Scores and event labels must match")
    truth = {i for i, mask in masks.items() if mask.any()}
    methods = ("time", *METHODS)
    chosen: dict[str, set[int]] = {m: set() for m in methods}
    groups = []
    expected = 0.0
    for task in sorted({int(r["task"]) for r in rows.values()}):
        lengths = {i: int(r["frames"]) for i, r in rows.items() if int(r["task"]) == task}
        k = max(1, len(lengths) // 4)
        low, high = tie_limits(lengths, truth, k)
        count = len(truth.intersection(lengths))
        expected += k * count / len(lengths)
        group = {
            "task": task,
            "records": len(lengths),
            "slots": k,
            "targets": count,
            "min_time": low,
            "max_time": high,
        }
        for name in methods:

            def key(
                i: int, method: str = name, frames: dict[int, int] = lengths
            ) -> tuple[float, int, str]:
                return (
                    0 if method == "time" else -float(rows[i][method]),
                    -frames[i],
                    rows[i]["source"],
                )

            s = set(sorted(lengths, key=key)[:k])
            chosen[name] |= s
            group[name] = len(s & truth)
        groups.append(group)
    result: dict[str, object] = {
        "test_records": len(rows),
        "all_targets": len(truth),
        "target_ids": sorted(truth),
        "random_expected": expected,
        "slots": sum(g["slots"] for g in groups),
        "uniform_frame_expected_on_all_targets": sum(float(masks[i].mean()) for i in sorted(truth)),
    }
    for name, s in chosen.items():
        detail: dict[str, object] = {
            "selected": sorted(s),
            "hits": len(s & truth),
            "missed": sorted(truth - s),
            "source_seconds": round(sum(int(rows[i]["frames"]) for i in s) / 30, 3),
        }
        if name != "time":
            frames = {i: int(rows[i][name + "_frame"]) for i in truth}
            inside = {i for i in truth if masks[i][frames[i]]}
            close = {i for i in truth if abs(np.argmax(masks[i]) - frames[i]) <= 30}
            detail.update(
                in_interval=len(inside & s),
                near_first=len(close & s),
                all_in_interval=len(inside),
                all_near_first=len(close),
            )
        result[name] = detail
    ok = True
    for name in ("time", "motion"):
        a = chosen["joint"] & truth
        b = chosen[name] & truth
        gain = len(a - b)
        diff = len(a ^ b)
        p = float(binomtest(gain, diff, 0.5, alternative="greater").pvalue) if diff else 1.0
        deltas = [g["joint"] - g[name] for g in groups]
        p_group = sum(
            sum(x * y for x, y in zip(signs, deltas, strict=True)) >= sum(deltas)
            for signs in product((-1, 1), repeat=len(deltas))
        ) / (2 ** len(deltas))
        result["against_" + name] = {
            "joint_only": sorted(a - b),
            "other_only": sorted(b - a),
            "corrected": min(1.0, 2 * p),
            "by_object": p_group,
        }
        ok &= 2 * p < 0.05 and p_group <= 0.05 and min(deltas) >= 0
    result["passes"] = ok and len(groups) == len(HELD)
    return result, groups


def compare(dest: Path) -> None:
    if json.loads((dest / "lock.json").read_bytes()) != lock(dest):
        raise ValueError("Changed code, protocol or scores")
    verify(download=False, events=True)
    with (dest / "scores.csv").open(encoding="utf8", newline="") as fp:
        rr = list(csv.DictReader(fp))
    rows = {int(r["id"]): r for r in rr}
    if len(rr) != len(rows) or Counter(int(r["task"]) for r in rr) != HELD:
        raise ValueError("Unexpected holdout")
    labels: dict[int, list[dict[str, int | str]]] = defaultdict(list)
    for line in (INPUT / EVENTS).read_text(encoding="utf8").splitlines():
        row = json.loads(line)
        labels[row["episode_index"]].append(row)
    if labels.keys() != set(range(194)) or sum(map(len, labels.values())) != 228:
        raise ValueError("Unexpected label count")
    masks = {i: event_mask(i, int(r["frames"]), labels[i]) for i, r in rows.items()}
    result, groups = summarize(rows, masks)
    with (dest / "tasks.csv").open("x", encoding="utf8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(groups[0]), lineterminator=chr(10))
        w.writeheader()
        w.writerows(groups)
    with (dest / "results.json").open("x", encoding="utf8") as f:
        f.write(json.dumps(result, indent=2) + chr(10))
    print(groups, result["passes"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("fetch", "score", "compare"))
    parser.add_argument("dest", type=Path, nargs="?")
    args = parser.parse_args()
    if args.stage == "fetch":
        verify(download=True, events=True)
    elif args.dest is None:
        parser.error("Provide the score directory")
    elif args.stage == "score":
        score(args.dest)
    else:
        compare(args.dest)
