"""BotFails, original 30 Hz data. Run as python -m scripts.context_bench <stage>."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import numpy as np
import pyarrow.parquet as pq
from scipy.stats import binomtest
from scripts.action_context import FPS, METHODS, WINDOW, Library, Record
from scripts.recovery_bench import fetch_missing, source_hash, tie_limits

ROOT = Path(__file__).resolve().parents[1]
REPO = "kantine/BotFails"
REV = "3478e49d91e1737eb76dfee2d81bb22617039c13"
INPUT = ROOT / "fixtures_real/ops/holdout/kantine--BotFails"
PLAN = ROOT / "docs/screening-study/context-protocol.zh.md"
TIMED = METHODS[2:]


def verify(root: Path, *, download: bool, labels: bool) -> None:
    meta = root.with_suffix(".json")
    fetch_missing(
        meta, f"https://huggingface.co/api/datasets/{REPO}/revision/{REV}?blobs=true", download
    )
    manifest = json.loads(meta.read_bytes())
    if manifest["id"] != REPO or manifest["sha"] != REV:
        raise ValueError("Unexpected source release")
    expected = {}
    for f in manifest["siblings"]:
        name = f["rfilename"]
        if not name.startswith("BotFails/") or not name.endswith(
            (".parquet", "info.json", "labels.csv")
        ):
            continue
        if not labels and name.endswith("labels.csv"):
            continue
        path = root / name
        if not path.resolve().is_relative_to(root.resolve()) or name in expected:
            raise ValueError("Unexpected source path")
        expected[name] = f["size"], f["lfs"]["sha256"] if "lfs" in f else f["blobId"]
    if len(expected) != (487 if labels else 343):
        raise ValueError("Unexpected file count")

    def check(name: str) -> None:
        path = root / name
        fetch_missing(
            path, f"https://huggingface.co/datasets/{REPO}/resolve/{REV}/{quote(name)}", download
        )
        data = path.read_bytes()
        size, key = expected[name]
        sha = (
            hashlib.sha256(data)
            if len(key) == 64
            else hashlib.sha1(b"blob " + str(len(data)).encode() + bytes(1) + data)
        )
        if size != len(data) or sha.hexdigest() != key:
            raise ValueError(f"Wrong bytes for {name}")

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(check, sorted(expected)))
    for ext in ["*.parquet", "info.json"] + (["*labels.csv"] if labels else []):
        if any(
            p.relative_to(root).as_posix() not in expected for p in (root / "BotFails").rglob(ext)
        ):
            raise ValueError(f"Unexpected file for {ext}")


def manifest(dest: Path) -> dict[str, str]:
    return {
        "source": REV,
        "protocol": source_hash(PLAN),
        "scoring": source_hash(Path(__file__)),
        "method": source_hash(Path(__file__).with_name("action_context.py")),
        "helpers": source_hash(Path(__file__).with_name("recovery_bench.py")),
        "scores": source_hash(dest / "scores.csv"),
    }


def read_record(path: Path, seen: set[str]) -> Record:
    obs = "observation.state"
    data = pq.read_table(path, columns=["frame_index", "timestamp", obs, "action"])
    n = len(data)
    if data["frame_index"].to_pylist() != list(range(n)) or not np.allclose(
        np.arange(n) / FPS, data["timestamp"].to_numpy(), atol=0.001, rtol=0
    ):
        raise ValueError(f"Clock mismatch in {path}")
    q, u = (np.asarray(data[k].to_pylist(), dtype=float) for k in [obs, "action"])
    sha = hashlib.sha256(q.tobytes()).hexdigest()
    if sha in seen:
        raise ValueError(f"Duplicated state in {path}")
    seen.add(sha)
    return Record(q, u)


def paths(base: Path) -> list[Path]:
    config = json.loads((base / "meta/info.json").read_bytes())
    keys = ("observation.state", "action")
    if (
        config["fps"] != FPS
        or config["robot_type"] != "so100"
        or not all(
            config["features"][k]["names"]
            == [
                "main_shoulder_pan",
                "main_shoulder_lift",
                "main_elbow_flex",
                "main_wrist_flex",
                "main_wrist_roll",
                "main_gripper",
            ]
            for k in keys
        )
    ):
        raise ValueError(f"Unexpected channels in {base}")
    return sorted(base.glob("data/*/*.parquet"))


def score(root: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=False)
    total = held = 0
    seen: set[str] = set()
    with (dest / "scores.csv").open("x", encoding="utf8", newline="") as handle:
        writer = csv.writer(handle, lineterminator=chr(10))
        writer.writerow(["task", "episode", "source", *METHODS, *[k + "_at" for k in TIMED]])
        for ref in sorted((root / "BotFails/normal_train").glob("*_expert")):
            name = ref.name.removesuffix("_expert")
            files = paths(ref)
            if name == "domotic_setTheTable":
                short = next(x for x in files if x.stem == "episode_000007")
                if pq.read_metadata(short).num_rows != 35:
                    raise ValueError("Unexpected length for the truncated expert demonstration")
                files.remove(short)
            train = [read_record(x, seen) for x in files]
            print(name, len(train), flush=True)
            index = Library.fit(train)
            total += len(train)
            for path in paths(root / "BotFails/test" / (name + "_anomaly")):
                record = read_record(path, seen)
                scores = index.screen(record)
                key = hashlib.sha256(
                    f"{REPO}@{REV}/{path.relative_to(root).as_posix()}".encode()
                ).hexdigest()
                writer.writerow(
                    [
                        name,
                        path.stem,
                        key,
                        *[scores[k].peak for k in METHODS],
                        *[scores[k].focus for k in TIMED],
                    ]
                )
                held += 1
    if (total, held) != (177, 145):
        raise ValueError("Unexpected number of recordings")
    lock = manifest(dest)
    (dest / "lock.json").write_bytes((json.dumps(lock, indent=2) + chr(10)).encode())
    print(lock)


def start(at: int, n: int) -> int:
    if n < WINDOW or not 0 <= at < n:
        raise ValueError("Invalid focus time")
    return max(0, min(n - WINDOW, at - WINDOW // 2))


def random_rate(anomaly: np.ndarray) -> float:
    if len(anomaly) < WINDOW:
        raise ValueError("Need a full review window")
    first = np.r_[0, np.cumsum(anomaly)]
    return float(np.mean((first[WINDOW:] - first[:-WINDOW]) > 0))


def tail_probability(rates: list[float], count: int) -> float:
    distribution = np.array([1.0])
    for p in rates:
        if not 0 <= p <= 1:
            raise ValueError("Invalid probability")
        distribution = np.convolve(distribution, [1 - p, p])
    return min(1.0, float(distribution[count:].sum()))


def corrected(a: set[int], b: set[int]) -> float:
    x, y = len(a - b), len(b - a)
    return min(1.0, 2 * float(binomtest(x, x + y, alternative="greater").pvalue)) if x + y else 1.0


def compare(root: Path, dest: Path) -> None:
    if manifest(dest) != json.loads((dest / "lock.json").read_bytes()):
        raise ValueError("Scoring or protocol changed since lock")
    with (dest / "scores.csv").open(encoding="utf8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != 145 or len({r["source"] for r in rows}) != 145:
        raise ValueError("Incomplete scores")
    held: dict[str, list[int]] = defaultdict(list)
    rejected = []
    truth: set[int] = set()
    hits = {k: set[int]() for k in TIMED}
    center = {k: set[int]() for k in TIMED}
    early = {k: set[int]() for k in TIMED}
    rates: dict[int, float] = {}
    fractions = []
    for i, r in enumerate(rows):
        task, episode = r["task"], r["episode"]
        n = int(float(r["frames"]))
        path = root / "BotFails/labels" / (task + "_anomaly") / (episode + "_labels.csv")
        if not path.exists():
            if (task, episode) != ("domotic_setTheTable", "episode_000007"):
                raise ValueError(f"Missing {path}")
            rejected.append(path.name + " " + task + " missing")
            continue
        flag = np.loadtxt(path, dtype=float, delimiter=",")
        if not np.isin(flag, [0, 1]).all():
            raise ValueError("Expected binary annotations")
        if flag.shape != (n,):
            if (task, episode, len(flag)) != ("industrial_screws_sorting", "episode_000007", n - 1):
                raise ValueError(f"Unexpected label length {path}")
            rejected.append(path.name + " " + task + " short")
            continue
        held[task].append(i)
        if not np.any(flag):
            continue
        truth.add(i)
        rates[i] = random_rate(flag)
        fractions.append(float(flag.mean()))
        onset = int(np.flatnonzero(flag)[0])
        for k in TIMED:
            frame = int(r[k + "_at"])
            lo = start(frame, n)
            if np.any(flag[lo : lo + WINDOW]):
                hits[k].add(i)
            if flag[frame]:
                center[k].add(i)
            if abs(frame - onset) <= FPS:
                early[k].add(i)

    if len(rejected) != 2 or len(held) != 10 or sum(map(len, held.values())) != 143:
        raise ValueError("Annotation coverage changed")
    tasks = []
    better = 0
    counts: dict[str, int | float] = defaultdict(int)
    for task, ids in held.items():
        budget = len(ids) // 4
        lengths = {j: int(float(rows[j]["frames"])) for j in ids}
        overlap = len(set(ids) & truth)
        lower, upper = tie_limits(lengths, truth, budget)
        random = sum(rates.get(i, 0.0) for i in ids)
        metrics: dict[str, int | float] = {
            "n": len(ids),
            "marked": overlap,
            "budget": budget,
            "duration_min": lower,
            "duration_max": upper,
            "random_count": budget * overlap / len(ids),
            "random_windows": random,
        }
        for k in METHODS:
            ranked = sorted(ids, key=lambda j: (-float(rows[j][k]), -lengths[j], rows[j]["source"]))
            top = set(ranked[:budget])
            metrics[k + "_count"] = len(top & truth)
            if k in TIMED:
                metrics[k + "_windows"] = len(set(ids) & hits[k])
                metrics[k + "_top_windows"] = len(top & hits[k])
        for key, val in metrics.items():
            counts[key] += val
        better += int(metrics["context_windows"] > random + 1e-10)
        tasks.append({"task": task, **metrics})
    with (dest / "tasks.csv").open("w", encoding="utf8", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(tasks[0]), lineterminator=chr(10))
        out.writeheader()
        out.writerows(tasks)
    p_random = min(1.0, 2 * tail_probability(list(rates.values()), len(hits["context"])))
    p_speed = corrected(hits["context"], hits["speed"])
    result = {
        "total": dict(counts),
        "skipped": rejected,
        "mean_positive_fraction": float(np.mean(fractions)) if fractions else None,
        "at_center": {k: len(v) for k, v in center.items()},
        "near_first_onset": {k: len(v) for k, v in early.items()},
        "context_only": len(hits["context"] - hits["speed"]),
        "speed_only": len(hits["speed"] - hits["context"]),
        "wins_over_random": better,
        "adjusted_random_p": p_random,
        "adjusted_speed_p": p_speed,
        "passed": better >= 6 and max(p_random, p_speed) < 0.05,
    }
    data = json.dumps(result, indent=2, sort_keys=True)
    (dest / "results.json").write_bytes((data + chr(10)).encode())
    print(data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["fetch", "score", "compare"])
    parser.add_argument("dest", type=Path, nargs="?")
    parser.add_argument("--source", type=Path, default=INPUT)
    args = parser.parse_args()
    if args.stage != "fetch" and args.dest is None:
        parser.error("Supply output folder")
    verify(args.source, download=args.stage == "fetch", labels=args.stage != "score")
    if args.stage == "score":
        score(args.source, args.dest)
    if args.stage == "compare":
        compare(args.source, args.dest)


if __name__ == "__main__":
    main()
