"""Check click sensitivity on a fixed reference. Perturbations are not new test data."""

from __future__ import annotations

import argparse
import csv
import json
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np
from transfer_bench import BOXES, REPOS, Cohort, cohorts

from vlarux.acceptance.adaptive import Profile, calibrate
from vlarux.acceptance.models import Batch, digest
from vlarux.acceptance.tracking import Box, Tracker, track_batch
from vlarux.acceptance.visual import read_views

Result = dict[str, list[tuple[str, int]]]


def offsets(box: Box) -> Iterator[tuple[str, Box]]:
    x, y, w, h = box
    for distance in (1, 2, 3):
        for axis, dx, dy in [
            ("left", -distance, 0),
            ("right", distance, 0),
            ("up", 0, -distance),
            ("down", 0, distance),
        ]:
            yield f"{axis}{distance}", (x + dx, y + dy, w, h)
        for action, d in [("grow", distance), ("shrink", -distance)]:
            if min(w, h) + 2 * d >= 3:
                yield f"{action}{distance}", (x - d, y - d, w + 2 * d, h + 2 * d)


def variants(boxes: tuple[Box, Box]) -> Iterator[tuple[str, Box, Box]]:
    target, jaw = boxes
    yield "baseline", target, jaw
    for name, b in offsets(target):
        yield "target_" + name, b, jaw
    for name, b in offsets(jaw):
        yield "jaw_" + name, target, b


def measure(
    folder: Path,
    key: str,
    data: Path,
    ref: Batch,
    batch: Batch,
    profile: Profile,
    boxes: tuple[Box, Box],
    expected: Tracker | None = None,
) -> None:
    rgb: dict[int, np.ndarray] = {}
    t = ref.trials[0]
    read_views(data, [(t, {0})], consume=lambda _, matrices: rgb.update(matrices))
    memo: dict[str, Result] = {}
    base: Result = {}
    original: dict[str, int] = {}
    with (folder / (key + ".csv")).open("x", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator=chr(10))
        w.writerow(
            [
                "group",
                "variant",
                "trials",
                "changed_states",
                "changed_timing",
                "unknown",
                "lost_falls",
                "added_falls",
                "focus27",
                "rejected",
            ]
        )
        for label, a, b in variants(boxes):
            try:
                cfg = Tracker.build(digest(profile), t.uid, 0, rgb[0], a, b)
            except ValueError as exc:
                if label == "baseline":
                    raise
                w.writerow([key, label, len(batch.trials), "", "", "", "", "", "", str(exc)])
                continue
            if expected:
                cfg.format = expected.format
                if label == "baseline" and cfg != expected:
                    raise ValueError(
                        "The reference frame did not reproduce the published configuration"
                    )
            # Only color thresholds and area from the chosen boxes are consumed by observe().
            group = json.dumps([cfg.target.model_dump(), cfg.jaw.model_dump(), cfg.area])
            if group not in memo:
                traces = track_batch(data, batch, profile, cfg)
                memo[group] = {
                    uid: [(e.state, e.focus) for e in tr.events] for uid, tr in traces.items()
                }
            current = memo[group]
            if label == "baseline":
                base = current
                original = {
                    i: frame for i, seq in base.items() for state, frame in seq if state == "fall"
                }
            falls = {
                i: frame for i, seq in current.items() for state, frame in seq if state == "fall"
            }
            changed = sum(
                [s for s, _ in seq] != [s for s, _ in base[i]] for i, seq in current.items()
            )
            timing = sum(seq != base[i] for i, seq in current.items()) - changed
            unknown = sum(
                not any(state != "unknown" for state, _ in seq) for seq in current.values()
            )
            w.writerow(
                [
                    key,
                    label,
                    len(current),
                    changed,
                    timing,
                    unknown,
                    len(original.keys() - falls.keys()),
                    len(falls.keys() - original.keys()),
                    falls.get("27") if expected else "",
                    "",
                ]
            )
            f.flush()
            (folder / f"{key}-{label}.json").write_text(
                json.dumps(current, sort_keys=True), encoding="utf8"
            )
            print(key, label, changed, unknown, len(memo), flush=True)


def evaluate(c: Cohort, folder: Path) -> None:
    ref = c.load(True)
    profile = calibrate(ref, c.camera, sensor_max=100)
    measure(folder, c.key, c.root, ref, c.load(False), profile, BOXES[c.key])


def run(output: Path, archive: Path, extra: bool) -> None:
    output.mkdir(exist_ok=False, parents=True)
    with ZipFile(archive) as z, TemporaryDirectory(dir=output) as tmp:
        ref = Batch.model_validate_json(z.read("reference.json"))
        batch = Batch.model_validate_json(z.read("batch.json"))
        profile = Profile.model_validate_json(z.read("profile.json"))
        cfg = Tracker.model_validate_json(z.read("tracker.json"))
        for t in ref.trials + batch.trials:
            if not t.video or t.video != f"cube-{t.uid}.mp4":
                raise ValueError("Unexpected source path in sample")
            (Path(tmp) / t.video).write_bytes(z.read(t.video))
        measure(output, "cube", Path(tmp), ref, batch, profile, (cfg.object_box, cfg.jaw_box), cfg)
    if extra:
        for group in REPOS:
            for c in cohorts(group):
                if c.key in BOXES:
                    evaluate(c, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--archive", type=Path, default=Path("site/public/examples/cube-74.zip"))
    parser.add_argument("--transfer", action="store_true")
    args = parser.parse_args()
    run(args.output, args.archive, args.transfer)
