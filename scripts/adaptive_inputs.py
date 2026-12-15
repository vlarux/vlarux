"""Pinned, label-free feature extraction for the real camera test. See adaptive-protocol.zh.md."""

from __future__ import annotations

import io
import json
from pathlib import Path

import av
import h5py
import pyarrow.parquet as pq
from PIL import Image

from vlarux.acceptance.adaptive import Features, Profile, attempts, calibrate, describe
from vlarux.acceptance.lerobot import Selection, from_lerobot
from vlarux.acceptance.models import Batch, Protocol, Trial
from vlarux.acceptance.signals import priority, retry_events
from vlarux.acceptance.visual import Frames, read_views, thumbnail

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "fixtures_real/adaptive"
STACK = LAB / "so101-stack-blocks-failure-correction"
VF = LAB / "ViFailback-Dataset"
STUDY = ROOT / "docs/screening-study"
tasks = [
    "grasp_bottle_place_bowl",
    "grasp_coke_can_put_tray",
    "grasp_filter_place_juicer",
    "grasp_marker_place_in_cup",
    "grasp_spatula_put_pot",
    "grasp_test_tube_place_bowl",
]
LEFT = {"grasp_bottle_place_bowl", "grasp_filter_place_juicer"}


def lines(name: str) -> list[dict]:
    return [
        json.loads(x) for x in (STACK / "annotations" / (name + ".jsonl")).read_bytes().splitlines()
    ]


def sessions() -> list[list[int]]:
    rs = [r for r in lines("rollouts") if r["outcome"] == "success"]
    assert len(rs) == 99 and all(len(r["episodes"]) == 1 for r in rs)
    return [
        sorted(r["episodes"][0] for r in rs if r["session_id"] == s)
        for s in sorted({r["session_id"] for r in rs})
    ]


def robot(root: Path, name: str, ids: list[int], camera: str) -> Batch:
    tasks_by_id = {
        x["episode_index"]: x["tasks"][0]
        for x in pq.read_table(
            root / "meta/episodes", columns=["tasks", "episode_index"]
        ).to_pylist()
    }
    selection = Selection(
        batch=name,
        version="study",
        protocol=Protocol(station=root.name, task=name, procedure="inspect grasp"),
        task_name=tasks_by_id[ids[0]],
        condition=name,
        episodes=ids,
        source_namespace=root.name,
        camera=camera,
    )
    batch = from_lerobot(root, selection)
    for t in batch.trials:
        if root == STACK:
            t.success = True  # External rollout inclusion only.
        assert t.success
        t.control = None
    return batch


def extract(
    batch: Batch, ref: Batch, camera: str, root: Path | None
) -> tuple[Profile, dict[str, Features]]:
    profile = calibrate(ref, camera)
    events = {t.uid: attempts(t, profile) for t in batch.trials}
    pairs = [(t, {pos for event in events[t.uid] for pos in event.samples}) for t in batch.trials]
    if root:
        views = read_views(root, pairs)
    else:
        views = {}
        for t, wanted in pairs:
            images: Frames = {}
            with h5py.File(
                VF / "raw_data" / batch.batch / ("episode_" + t.uid + ".hdf5"), "r"
            ) as f:
                for i in sorted(wanted | {0, t.frames - 1}):
                    encoded = f["observations/images/" + camera][i].tobytes()
                    with Image.open(io.BytesIO(encoded)) as image:
                        images[i] = thumbnail(av.VideoFrame.from_image(image.convert("RGB")))
            views[t.uid] = images
    return profile, {t.uid: describe(t, profile, events[t.uid], views[t.uid]) for t in batch.trials}


def save(batch: Batch, ref: Batch, camera: str, root: Path | None) -> None:
    profile, x = extract(batch, ref, camera, root)
    rows = []
    for t in batch.trials:
        assert t.gripper
        old = priority(retry_events(t.gripper, t.fps, profile.grip))
        rows.append(
            dict(
                uid=t.uid,
                seconds=t.frames / t.fps,
                legacy=old,
                features=x[t.uid].model_dump(mode="json"),
            )
        )
    data = dict(profile=profile.model_dump(mode="json"), rows=rows)
    (LAB / (batch.batch + ".features.json")).write_text(
        json.dumps(data, sort_keys=True), encoding="utf8"
    )
    print(batch.batch, len(rows), round(profile.low, 5), round(profile.high, 5), flush=True)


def stress(name: str) -> None:
    left = name in LEFT
    trials = []
    for file in sorted((VF / "raw_data" / name).glob("episode_*.hdf5")):
        with h5py.File(file, "r") as f:
            assert not bool(f.attrs["sim"])
            q = f["observations/qpos"][:, 6 if left else 13]
            trials.append(
                Trial(
                    uid=file.stem.split("_")[1],
                    source=file.stem,
                    condition=name,
                    success=True,
                    fps=25,
                    frames=len(q),
                    gripper=q.tolist(),
                )
            )
    trials.sort(key=lambda t: int(t.uid))
    assert [int(t.uid) for t in trials] == list(
        range(dict(zip(tasks, [15, 16, 20, 20, 15, 16], strict=True))[name])
    )
    # These are motion-only examples, not delivery verdicts. All labels are held separately.
    batch = Batch(
        format="vlarux.batch/1",
        batch=name,
        version="study",
        protocol=Protocol(station="ViFailback", task=name, procedure="stage 2"),
        trials=trials[5:],
    )
    ref = batch.model_copy(update={"batch": "ref-" + name, "trials": trials[:5]})
    save(batch, ref, "cam_left_wrist" if left else "cam_right_wrist", None)


def main(name: str) -> None:
    if name == "stack":
        groups = sessions()
        assert list(map(len, groups)) == [25, 24, 9, 24, 17]
        batch = robot(STACK, name, sum(groups, []), "top")
        ref = batch.model_copy(
            update={
                "batch": "reference",
                "trials": [t for t in batch.trials if int(t.uid) in groups[0] + groups[1]],
            }
        )
        save(batch, ref, "top", STACK)
    elif name in ("ring", "basket", "shelf", "bolt", "bolt1"):
        root = (
            ROOT
            / "fixtures_real/screening_lab"
            / (
                "so101-bolt-insert-hil"
                if name.startswith("bolt")
                else "armnetbench_v01_lerobot_so101"
            )
        )
        ids = json.loads(
            (STUDY / (("wrist" if name == "bolt" else name) + "-review.json")).read_text(
                encoding="utf8"
            )
        )
        batch = robot(
            root, name, sorted(ids["visible"] + ids["uncertain"] + ids["not_observed"]), "wrist"
        )
        save(batch, batch, "wrist", root)
    else:
        stress(name)


if __name__ == "__main__":
    import sys

    failures: dict[str, str] = {}
    for name in sys.argv[1:]:
        try:
            main(name)
        except ValueError as exc:
            if (
                name not in tasks
                or str(exc) != "Insufficient opening and closing cycles in reference"
            ):
                raise
            failures[name] = str(exc)
            print(name, "unavailable:", exc)
    if set(tasks) <= set(sys.argv[1:]):
        (LAB / "stress-rejections.json").write_text(
            json.dumps(failures, sort_keys=True), encoding="utf8"
        )
