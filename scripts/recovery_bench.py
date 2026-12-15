"""Evaluate events during recovery on the pinned REBOOT robot. Run score before compare."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

import av
import cv2
import numpy as np
import pyarrow.parquet as pq
from scipy.ndimage import binary_closing, median_filter
from scipy.stats import binomtest, hypergeom

ROOT = Path(__file__).resolve().parents[1]
REPO = "REBOOT26/sample_recovery-demonstration"
REV = "0633573d0438be1185bddebdf1a2c8f5505f7b2a"
PROTOCOL = ROOT / "docs/screening-study/recovery-protocol.zh.md"
CAM = "observation.images.cam_right_wrist"
FPS = 30
METHODS = ("frames", "closes", "contact", "wrist", "combined")
BUDGET = 13
TARGET = (317, 253, 73, 157)
FINGER = (260, 320, 49, 76)


def checksum(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def source_hash(path: Path) -> str:
    return hashlib.sha256(path.read_text(encoding="utf8").encode()).hexdigest()


def fetch_missing(path: Path, url: str, download: bool) -> None:
    if not path.is_file() and download:
        path.parent.mkdir(parents=True, exist_ok=True)
        with urlopen(url, timeout=120) as response, path.open("xb") as out:
            shutil.copyfileobj(response, out)


def verify(root: Path, *, download: bool = False) -> None:
    manifest_path = root.with_suffix(".json")
    fetch_missing(
        manifest_path,
        f"https://huggingface.co/api/datasets/{REPO}/revision/{REV}?blobs=true",
        download,
    )
    manifest = json.loads(manifest_path.read_bytes())
    if manifest["id"] != REPO or manifest["sha"] != REV:
        raise ValueError("Unexpected revision")
    expected: set[Path] = set()
    for item in manifest["siblings"]:
        name = item["rfilename"]
        if not (
            name.startswith(("data/", f"videos/{CAM}/", "meta/episodes/"))
            or name in ("meta/info.json", "meta/phase.json")
        ):
            continue
        path = (root / name).resolve()
        if not path.is_relative_to(root.resolve()) or path in expected:
            raise ValueError(f"Unexpected input path {name}")
        expected.add(path)
        fetch_missing(
            path, f"https://huggingface.co/datasets/{REPO}/resolve/{REV}/{quote(name)}", download
        )
        if "lfs" in item:
            good = checksum(path) == item["lfs"]["sha256"]
        else:
            raw = path.read_bytes()
            good = (
                hashlib.sha1(b"blob " + str(len(raw)).encode() + bytes([0]) + raw).hexdigest()
                == item["blobId"]
            )
        if not good:
            raise ValueError(f"Input hash mismatch {name}")
    for subpath in ["data", "meta/episodes", f"videos/{CAM}"]:
        actual = {p.resolve() for p in (root / subpath).rglob("*") if p.is_file()}
        if not actual or actual - expected:
            raise ValueError(f"Unexpected input in {subpath}")


def spans(mask: np.ndarray, minimum: int) -> list[tuple[int, int]]:
    edges = np.flatnonzero(np.diff(np.r_[0, mask, 0])).reshape(-1, 2)
    return [(int(a), int(b)) for a, b in edges if b - a >= minimum]


def contact_spans(q: np.ndarray, u: np.ndarray, unit: float) -> list[tuple[int, int]]:
    loaded = (q > 0.45 * unit) & (q < 1.55 * unit) & (u < 0.56 * unit) & ((q - u) > 0.40 * unit)
    return spans(binary_closing(loaded, structure=np.ones(4)), 6)


def tracks(
    previous: np.ndarray, current: np.ndarray, box: tuple[int, int, int, int]
) -> tuple[np.ndarray, int]:
    """Median local displacement with a backward consistency check."""
    x, y, w, h = box
    pts = cv2.goodFeaturesToTrack(previous[y : y + h, x : x + w], 50, 0.005, 5)
    if pts is None or len(pts) < 3:
        return np.zeros(2), 0
    pts += np.array([x, y], dtype=np.float32)
    ahead, ok, _ = cv2.calcOpticalFlowPyrLK(
        previous, current, pts, np.empty_like(pts), winSize=(15, 15), maxLevel=2
    )
    back, ok2, _ = cv2.calcOpticalFlowPyrLK(
        current, previous, ahead, np.empty_like(ahead), winSize=(15, 15), maxLevel=2
    )
    keep = (
        (ok.ravel() == 1)
        & (ok2.ravel() == 1)
        & (np.linalg.norm((pts - back).reshape(-1, 2), axis=1) < 1.0)
    )
    delta = (ahead - pts).reshape(-1, 2)[keep]
    if len(delta) < 3:
        return np.zeros(2), 0
    med = np.median(delta, axis=0)
    valid = np.linalg.norm(delta - med, axis=1) < 3
    if valid.sum() < 3:
        return np.zeros(2), 0
    return np.asarray(np.median(delta[valid], axis=0)), int(valid.sum())


def relative(before: np.ndarray, after: np.ndarray) -> float | None:
    # Both boxes were marked on the right wrist camera of reference 0, frame 610.
    target, n = tracks(before, after, TARGET)
    finger, m = tracks(before, after, FINGER)
    if not n or not m:
        return None
    return float(np.linalg.norm(target - finger))


def motion(root: Path, points: dict[int, set[int]]) -> dict[int, dict[int, float]]:
    table = pq.read_table(root / "meta/episodes")
    mapping: dict[Path, dict[int, tuple[int, int]]] = {}
    for row in table.to_pylist():
        uid = row["episode_index"]
        if uid not in points:
            continue
        start = row[f"videos/{CAM}/from_timestamp"] * FPS
        end = row[f"videos/{CAM}/to_timestamp"] * FPS
        if abs(round(start) - start) > 0.05 or abs(end - start - row["length"]) > 0.1:
            raise ValueError("Timestamp does not correspond to episode frames")
        shard = (
            root
            / f"videos/{CAM}/chunk-{row[f'videos/{CAM}/chunk_index']:03d}/file-{row[f'videos/{CAM}/file_index']:03d}.mp4"
        )
        samples = mapping.setdefault(shard, {})
        for offset in points[uid]:
            pos = round(start) + offset
            if pos in samples:
                raise ValueError("Overlapping episodes")
            samples[pos] = (uid, offset)
    out: dict[int, dict[int, float]] = {i: {} for i in points}
    for video, samples in mapping.items():
        last: tuple[int, int, np.ndarray] | None = None
        with av.open(str(video)) as container:
            stream = container.streams.video[0]
            stream.thread_count = 2
            if (stream.width, stream.height, stream.average_rate) != (640, 480, FPS):
                raise ValueError("Unexpected wrist view")
            for frame in container.decode(stream):
                if frame.pts is None or frame.time_base is None:
                    raise ValueError("Missing timestamp")
                tick = float((frame.pts - (stream.start_time or 0)) * frame.time_base) * FPS
                pair = samples.pop(round(tick), None)
                if pair is None:
                    continue
                if abs(tick - round(tick)) > 0.05:
                    raise ValueError("Unexpected clock")
                uid, i = pair
                image = frame.to_ndarray(format="gray")
                if last is not None and last[:2] == (uid, i - 2):
                    drift = relative(last[2], image)
                    if drift is not None:
                        out[uid][i] = drift
                last = (uid, i, image)
        if samples:
            raise ValueError("Missing frame")
    return out


def evidence(
    q: np.ndarray, u: np.ndarray, unit: float, flow: dict[int, float]
) -> list[float | int | None]:
    opens = spans(u > 1.6 * unit, 5)
    closes = sum(
        end < len(q) - 5 and bool(np.any(q[end:stop] < 1.25 * unit))
        for (_, end), stop in zip(opens, [a for a, _ in opens[1:]] + [len(q)], strict=False)
    )
    periods = contact_spans(q, u, unit)
    strongest = vision = combined = 0.0
    selected = None
    for j, (a, b) in enumerate(periods):
        # If the drive still commands closure after a load collapses, no release was requested.
        stop = min(b + 12, len(q))
        slipped = bool(spans((q[b:stop] < 0.32 * unit) & (u[b:stop] < 0.36 * unit), 4))
        follow = any(c > b + 6 for c, _ in periods[j + 1 :])
        early = any(c >= b - 3 and c <= b + 15 for c, _ in opens) and follow
        values = [(v, i) for i, v in flow.items() if a + 4 <= i < b - 1]
        drift, at = max(values, default=(0.0, b))
        movement = min(1.0, drift / 12)
        residual = 3 * float(slipped) + 1 * float(follow) + 0.5 * float(early)
        if slipped or follow:
            residual += 0.25 * max(0, 1 - (b - a) / 150)
        score = residual + movement
        strongest = max(strongest, residual)
        vision = max(vision, movement)
        if score > combined:
            combined = score
            selected = b if residual else at
    return [int(closes), strongest, vision, combined, selected, len(periods), len(flow)]


def score(root: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=False)
    code = source_hash(Path(__file__))
    spec = source_hash(PROTOCOL)
    table = pq.read_table(
        root / "data", columns=["observation.state", "action", "episode_index", "frame_index"]
    )
    meta = pq.read_table(root / "meta/episodes").to_pylist()
    if [m["episode_index"] for m in meta] != list(range(60)):
        raise ValueError("Unexpected source IDs")
    readings = {}
    for m in meta:
        uid = m["episode_index"]
        seg = table.slice(m["dataset_from_index"], m["length"])
        if seg["frame_index"].to_pylist() != list(range(m["length"])) or set(
            seg["episode_index"].to_pylist()
        ) != {uid}:
            raise ValueError("Incorrect sample index")
        q, u = (np.array(seg[key].to_pylist())[:, 13] for key in ["observation.state", "action"])
        if not (np.isfinite(q).all() and np.isfinite(u).all()):
            raise ValueError("Missing aperture")
        readings[uid] = (median_filter(q, 5), median_filter(u, 5))
    vals = [
        q[(q > 0.003) & (q < 0.010) & (u < 0.003) & (q - u > 0.0025)]
        for q, u in (readings[i] for i in range(5))
    ]
    unit = float(np.median(np.concatenate(vals)))
    if not 0.004 < unit < 0.009:
        raise ValueError("Unusable reference")
    take: dict[int, set[int]] = {}
    for i, (q, u) in readings.items():
        if i < 5:
            continue
        take[i] = {k for a, b in contact_spans(q, u, unit) for k in range(a, b, 2)}
    print("Reading right wrist camera", unit, flush=True)
    flow = motion(root, take)
    with (dest / "scores.csv").open("x", newline="", encoding="utf8") as output:
        rows = csv.writer(output, lineterminator=chr(10))
        rows.writerow(["id", "source", *METHODS, "frame", "contacts", "flow_samples"])
        for i, values in flow.items():
            q, u = readings[i]
            key = hashlib.sha256(f"{REPO}@{REV}/{i}".encode()).hexdigest()
            rows.writerow([i, key, len(q), *evidence(q, u, unit, values)])
    if code != source_hash(Path(__file__)) or spec != source_hash(PROTOCOL):
        raise ValueError("Source changed")
    lock = {
        "revision": REV,
        "protocol": spec,
        "code": code,
        "unit": unit,
        "scores": source_hash(dest / "scores.csv"),
    }
    (dest / "lock.json").write_text(json.dumps(lock, indent=2), encoding="utf8")
    print(lock)


def paired(wins: set[int], baseline: set[int]) -> dict[str, float | int]:
    gain = len(wins - baseline)
    loss = len(baseline - wins)
    p = float(binomtest(gain, gain + loss, alternative="greater").pvalue) if gain + loss else 1.0
    return {"gain": gain, "lost": loss, "adjusted_p": min(1.0, p * 2)}


def tie_limits(lengths: dict[int, int], truth: set[int], budget: int) -> tuple[int, int]:
    threshold = sorted(lengths.values(), reverse=True)[budget - 1]
    fixed = {i for i, x in lengths.items() if x > threshold}
    tied = {i for i, x in lengths.items() if x == threshold}
    base = len(fixed & truth)
    slots = budget - len(fixed)
    return base + max(0, slots - len(tied - truth)), base + min(slots, len(tied & truth))


def rank(entries: dict[int, dict[str, str]], method: str) -> list[int]:
    return sorted(
        entries,
        key=lambda i: (
            -float(entries[i][method]),
            -int(entries[i]["frames"]),
            entries[i]["source"],
        ),
    )


def locked_scores(dest: Path) -> dict[int, dict[str, str]]:
    lock = json.loads((dest / "lock.json").read_bytes())
    for key, expected in [
        ("revision", REV),
        ("protocol", source_hash(PROTOCOL)),
        ("code", source_hash(Path(__file__))),
        ("scores", source_hash(dest / "scores.csv")),
    ]:
        if lock[key] != expected:
            raise ValueError(f"Changed after scoring: {key}")
    with (dest / "scores.csv").open(encoding="utf8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    entries = {int(x["id"]): x for x in rows}
    if len(rows) != 55 or set(entries) != set(range(5, 60)):
        raise ValueError("Incomplete score file")
    return entries


def compare(root: Path, dest: Path) -> None:
    entries = locked_scores(dest)
    records = json.loads((root / "meta/phase.json").read_bytes())
    if records["fps"] != FPS or records["task_id"] != "16mm-cylinder-install":
        raise ValueError("Unexpected protocol")
    failures = {int(r["episode_index"]): r["failure"] for r in records["episodes"]}
    if set(failures) != set(range(60)) or len(records["episodes"]) != 60:
        raise ValueError("Unexpected labels")
    modes = ("slip", "premature_release")
    by_kind = {mode: {i for i in entries if failures[i]["failure_mode"] == mode} for mode in modes}
    truth: set[int] = set().union(*by_kind.values())
    lengths = {i: int(r["frames"]) for i, r in entries.items()}
    missing = [
        i
        for i in sorted(truth)
        if type(failures[i].get("induced_at_frame")) is not int
        or not 0 <= failures[i]["induced_at_frame"] < lengths[i]
    ]
    hits: dict[str, set[int]] = {}
    metrics: dict[str, dict[str, object]] = {}
    for method in METHODS:
        chosen = rank(entries, method)[:BUDGET]
        found = set(chosen) & truth
        hits[method] = found
        metrics[method] = {
            "selected": chosen,
            "found": len(found),
            "missed": len(truth - found),
            **{k: len(found & v) for k, v in by_kind.items()},
        }
    localized = [
        i
        for i in sorted(truth)
        if i not in missing
        and entries[i]["frame"]
        and abs(int(entries[i]["frame"]) - failures[i]["induced_at_frame"]) <= FPS
    ]
    timely = set(localized) & hits["combined"]
    p_random = float(hypergeom.sf(len(hits["combined"]) - 1, len(entries), len(truth), BUDGET))
    baselines = {m: paired(hits["combined"], hits[m]) for m in ("frames", "closes")}
    report = {
        "held": len(entries),
        "events": {k: len(v) for k, v in by_kind.items()},
        "budget": BUDGET,
        "methods": metrics,
        "timely_top": {k: len(timely & v) for k, v in by_kind.items()},
        "timely_all": len(localized),
        "unlocatable_labels": missing,
        "no_window": sum(not r["frame"] for r in entries.values()),
        "tie_range": tie_limits(lengths, truth, BUDGET),
        "expected_random": BUDGET * len(truth) / len(entries),
        "random_p": p_random,
        "paired": baselines,
        "passed": p_random < 0.05
        and all(x["adjusted_p"] < 0.05 and x["gain"] > x["lost"] for x in baselines.values()),
    }
    content = json.dumps(report, indent=2, sort_keys=True)
    (dest / "results.json").write_bytes((content + chr(10)).encode())
    print(content)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["fetch", "score", "compare"])
    p.add_argument("source", type=Path, help="Local directory for this exact release")
    p.add_argument(
        "output",
        type=Path,
        nargs="?",
        help="New run directory for score, existing locked directory for compare",
    )
    args = p.parse_args()
    if args.action != "fetch" and args.output is None:
        p.error("output is required")
    cv2.setNumThreads(1)
    verify(args.source, download=args.action == "fetch")
    if args.action == "score":
        score(args.source, args.output)
    elif args.action == "compare":
        compare(args.source, args.output)


if __name__ == "__main__":
    main()
