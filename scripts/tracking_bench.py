"""Reference-only setup, lock scores then join RoboFAC labels. Run with PYTHONPATH=src."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import av
import numpy as np
import pyarrow.parquet as pq
from scipy.stats import binomtest

from vlarux.acceptance.adaptive import calibrate
from vlarux.acceptance.adaptive_cli import adaptive_screen
from vlarux.acceptance.models import Batch, Protocol, Trial, digest
from vlarux.acceptance.tracking import Box, Tracker
from vlarux.acceptance.visual import read_views

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "fixtures_real/tracking"
STUDY = ROOT / "docs/screening-study"
TASKS: dict[str, tuple[int, Box, Box]] = {
    "pick_cube_in_box": (0, (196, 82, 18, 20), (165, 49, 7, 19)),
    "stack_cube": (0, (173, 95, 13, 17), (159, 48, 7, 20)),
    "insert_cylinder": (0, (180, 117, 57, 13), (186, 58, 7, 12)),
    "carrot": (120, (226, 78, 12, 19), (215, 55, 7, 12)),
    "cube": (200, (182, 124, 11, 10), (184, 89, 23, 17)),
}
DEV = {"carrot": "carrot_in_pot_lerobot_v3", "cube": "cube_in_cup_lerobot_v3"}
FAC = "RoboFAC-dataset"
METHODS = ("longest", "shortest", "minimum", "motion", "old", "still", "tracking")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sources() -> None:
    with (STUDY / "tracking-inputs.tsv").open("w", encoding="utf8", newline="") as out:
        w = csv.writer(out, delimiter="\t", lineterminator="\n")
        w.writerow(("repository", "revision", "file", "sha256"))
        for data in sorted(LAB.glob("*.json")):
            if not data.name.startswith(("MINT-SJTU--", "sixpigs1--", "Bigenlight--")):
                continue
            m = json.loads(data.read_bytes())
            folder = LAB / m["id"].split("/")[1]
            if not folder.is_dir():
                continue
            for file in m["siblings"]:
                name = file["rfilename"]
                path = folder / name
                if not path.exists() or (
                    folder.name == FAC and ".mp4" in name and ".above/" not in name
                ):
                    continue
                check = sha(path)
                if "lfs" in file:
                    assert check == file["lfs"]["sha256"]
                w.writerow((m["id"], m["sha"], name, check))


def labels(task: str) -> dict[int, dict]:
    z = {}
    for f in sorted((LAB / FAC / "test_qa_realworld").glob("*.json")):
        for row in json.loads(f.read_bytes()).values():
            video = Path(row["video"])
            if video.parts[0] != f"so100_{task}_error" or not video.parent.name.endswith(".above"):
                continue
            idx = int(video.stem.split("_")[1])
            assert idx not in z
            z[idx] = row["annos"]
    assert len(z) == (120 if task == "insert_cylinder" else 80)
    return z


def fac(task: str, ref: bool) -> list[Trial]:
    ann = labels(task)
    folder = f"so100_{task}_error"
    original = json.loads((LAB / f"sixpigs1--{folder}.json").read_bytes())
    hashes = {v["rfilename"]: v["lfs"]["sha256"] for v in original["siblings"] if "lfs" in v}
    ok = sorted(i for i, r in ann.items() if r["Failure detection"][1]["value"] == "Yes.")[:5]
    assert len(ok) == 5 and 0 not in ok
    trials = []
    for i in sorted(ann):
        if (i in [0, *ok]) != ref:
            continue
        stem = f"episode_{i:06d}"
        v = f"videos/chunk-000/observation.images.above/{stem}.mp4"
        video = Path(FAC) / "realworld_data" / folder / v
        assert sha(LAB / video) == hashes[v]
        data = f"data/chunk-000/{stem}.parquet"
        path = LAB / folder / data
        assert sha(path) == hashes[data]
        table = pq.read_table(path, columns=["frame_index", "observation.state", "episode_index"])
        assert set(table["episode_index"].to_pylist()) == {i}
        assert table["frame_index"].to_pylist() == list(range(len(table)))
        grip = [x[-1] for x in table["observation.state"].to_pylist()]
        with av.open(str(LAB / video)) as f:
            stream = f.streams.video[0]
            assert stream.average_rate == 30 and stream.frames == len(grip)
        trials.append(
            Trial(
                uid=str(i),
                source=hashes[v],
                success=(i in ok) if ref else None,
                condition=task,
                fps=30,
                frames=len(grip),
                gripper=grip,
                video=video.as_posix(),
            )
        )
    assert len({t.source for t in trials}) == len(trials)
    return trials


def dev(task: str, ref: bool) -> list[Trial]:
    folder = Path(DEV[task])
    data = pq.read_table(LAB / folder / "data/chunk-000/file-000.parquet")
    episodes = pq.read_table(LAB / folder / "meta/episodes/chunk-000/file-000.parquet").to_pylist()
    trials = []
    for r in episodes:
        i = r["episode_index"]
        if (i < 5) != ref:
            continue
        g = data["observation.state"].slice(r["dataset_from_index"], r["length"]).to_pylist()
        trials.append(
            Trial(
                uid=str(i),
                source=f"{task}/{i}",
                condition=task,
                success=True,
                fps=30,
                frames=len(g),
                gripper=[1.0 - x[-1] for x in g],
                offset_s=r["videos/observation.images.cam1/from_timestamp"],
                video=(folder / "videos/observation.images.cam1/chunk-000/file-000.mp4").as_posix(),
            )
        )
    return trials


def lot(task: str, ref: bool) -> Batch:
    return Batch(
        format="vlarux.batch/1",
        batch=task + ("-ref" if ref else "-evaluation"),
        protocol=Protocol(
            station="UR7e" if task in DEV else "SO100", procedure="one transfer", task=task
        ),
        version="public",
        trials=(dev if task in DEV else fac)(task, ref),
    )


def run(task: str, setup: bool) -> None:
    ref = lot(task, True)
    camera = "cam1" if task in DEV else "above"
    profile = calibrate(ref, camera, sensor_max=100.0 if sys.argv[1] == "so100" else None)
    index, obj, jaw = TASKS[task]
    rgb: dict[int, np.ndarray] = {}
    read_views(LAB, [(ref.trials[0], {index})], consume=lambda _, frames: rgb.update(frames))
    target = Tracker.build(digest(profile), "0", index, rgb[index], obj, jaw)
    print(
        task,
        "refs",
        [t.uid for t in ref.trials],
        "range",
        round(profile.high - profile.low, 3),
        "narrow",
        profile.narrow,
        "tracker",
        digest(target)[:12],
        flush=True,
    )
    dest = LAB / ("out-" + task)
    dest.mkdir(exist_ok=True)
    for name, model in [("reference", ref), ("profile", profile), ("tracker", target)]:
        (dest / (name + ".json")).write_text(model.model_dump_json(indent=2), encoding="utf8")
    if setup:
        return
    lot2 = lot(task, False)
    (dest / "batch.json").write_text(lot2.model_dump_json(indent=2), encoding="utf8")
    report, e = adaptive_screen(lot2, profile, LAB, None, target)
    (dest / "evidence.json").write_text(e.model_dump_json(), encoding="utf8")
    assert e.tracks
    rows = []
    by_uid = {r.uid: r for r in report.records}
    for t in lot2.trials:
        r = by_uid[t.uid]
        assert r.uid == t.uid and t.video and t.gripper
        track = e.tracks[t.uid]
        coords = np.array([s.target for s in track.points if s.target])
        still = (
            -float(np.linalg.norm(coords - coords[0], axis=1).max())
            if len(coords) >= 3
            else -10000.0
        )
        f = e.features[t.uid]
        rows.append(
            dict(
                id=t.uid,
                tie=hashlib.sha256(t.video.encode()).hexdigest(),
                longest=r.seconds,
                shortest=-r.seconds,
                minimum=-min(
                    (min(t.gripper[a.start : a.end]) for a in track.events), default=max(t.gripper)
                ),
                motion=f.motion(),
                old=f.fusion(),
                still=still,
                tracking=r.score / 1e6,
                visible=len(coords),
                samples=len(track.points),
                unstable=track.unstable,
                events=" ".join(a.state for a in track.events) or "unknown",
                focus=" ".join(str(a.focus) for a in track.events),
            )
        )
    (dest / "scores.json").write_text(json.dumps(rows, indent=2), encoding="utf8")
    print(task, "scores", sha(dest / "scores.json"), flush=True)


def evaluate(task: str) -> tuple[list[int], ...]:
    raw = json.loads((LAB / ("out-" + task) / "scores.json").read_bytes())
    pos = (
        ({13, 37, 38} if task == "carrot" else set())
        if task in DEV
        else {
            i
            for i, r in labels(task).items()
            if "Failure locating" in r and r["Failure locating"][1]["value"].startswith("Reach for")
        }
    )
    for r in raw:
        r["positive"] = int(r["id"]) in pos
    k = len(raw) // 4
    hits: dict[str, set[str]] = {}
    ap = {}
    for method in METHODS:
        count = 0
        scores = []
        hits[method] = set()
        for rank, r in enumerate(
            sorted(raw, key=lambda x: (-x[method], -x["longest"], x["tie"])), 1
        ):
            r[method + "_rank"] = rank
            if r["positive"]:
                count += 1
                scores.append(count / rank)
                if rank <= k:
                    hits[method].add(r["id"])
        ap[method] = round(float(np.mean(scores)), 4) if scores else None
    with (STUDY / f"tracking-{task}.csv").open("w", encoding="utf8", newline="") as out:
        w = csv.DictWriter(out, fieldnames=list(raw[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(raw)
    print(task, len(raw), count, k, [(name, len(hits[name]), ap[name]) for name in METHODS])
    print(
        Counter(a for r in raw for a in r["events"].split()),
        "decided",
        sum(any(x != "unknown" for x in r["events"].split()) for r in raw),
        "unstable",
        sum(x["unstable"] for x in raw),
    )
    return tuple(
        [len(hits["tracking"] - hits[base]), len(hits[base] - hits["tracking"])]
        for base in ("longest", "old")
    )


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "sources":
        sources()
    elif mode == "score":
        counts = np.sum([evaluate(t) for t in sys.argv[2:]], axis=0)
        for wins, losses in counts:
            print(
                wins,
                losses,
                binomtest(wins, wins + losses, alternative="greater").pvalue
                if wins + losses
                else 1.0,
            )
    else:
        for name in sys.argv[2:]:
            run(name, mode == "setup")
