"""Stress test on a moving turntable. Final outcome only. No assumed retry annotations."""

from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from verify_tracking import compare_table

from vlarux.acceptance.adaptive import calibrate
from vlarux.acceptance.adaptive_cli import adaptive_screen
from vlarux.acceptance.models import Batch, Protocol, Trial, digest
from vlarux.acceptance.tracking import Box, Tracker
from vlarux.acceptance.visual import read_views

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "fixtures_real/tracking/so101-spinning-table-all"
TABLE = pq.read_table(LAB / "meta/episodes").to_pylist()
KEY = "videos/observation.images.head"
DATA = pq.read_table(LAB / "data")
# Original frame indices 0 and 25 were seen to check camera placement.
GROUPS: list[tuple[int, int, int, float, Box, Box]] = [
    (1, 10, 10, 0.24, (70, 156, 16, 12), (57, 110, 13, 15)),
    (15, 20, 20, 0.30, (94, 28, 13, 15), (110, 5, 12, 14)),
    (26, 35, 50, 0.24, (107, 47, 13, 21), (125, 11, 12, 12)),
    (40, 50, 50, 0.24, (107, 47, 13, 21), (125, 11, 12, 12)),
    (55, 64, 20, 0.30, (94, 28, 13, 15), (110, 5, 12, 14)),
]


def trial(i: int, reference: bool) -> Trial:
    row = TABLE[i]
    offset = row[KEY + "/from_timestamp"]
    g = DATA["observation.state"].slice(row["dataset_from_index"], row["length"]).to_pylist()
    return Trial(
        uid=str(i),
        source=f"all/{i}",
        condition="turntable",
        fps=30,
        frames=len(g),
        gripper=[v[-1] for v in g],
        offset_s=offset,
        success=True if reference else None,
        video=f"{KEY}/chunk-{row[KEY + '/chunk_index']:03d}/file-{row[KEY + '/file_index']:03d}.mp4",
    )


def run(start: int, end: int, index: int, ratio: float, obj: Box, jaw: Box) -> list[tuple]:
    p = Protocol(station="so101", task=str(start), procedure="turntable")
    refs = list(range(end, end + 5))
    if index not in refs:
        refs.append(index)
    ref = Batch(
        format="vlarux.batch/1",
        version="public",
        batch="ref",
        protocol=p,
        trials=[trial(i, True) for i in refs],
    )
    profile = calibrate(ref, "head", sensor_max=100.0)
    t = trial(index, True)
    frame = round(t.frames * ratio)
    images: dict[int, np.ndarray] = {}
    read_views(LAB, [(t, {frame})], consume=lambda _, frames: images.update(frames))
    tracker = Tracker.build(digest(profile), str(index), frame, images[frame], obj, jaw)
    b = Batch(
        format="vlarux.batch/1",
        version="public",
        batch="test",
        protocol=p,
        trials=[trial(i, False) for i in range(start, end)],
    )
    result, e = adaptive_screen(b, profile, LAB, None, tracker)
    assert e.tracks
    rows = []
    for r in result.records:
        rows.append(
            (
                r.uid,
                start,
                r.seconds,
                e.features[r.uid].fusion(),
                r.score,
                " ".join(x.state for x in e.tracks[r.uid].events) or "unknown",
            )
        )
    return rows


if __name__ == "__main__":
    all_rows = []
    for group in GROUPS:
        try:
            records = run(*group)
        except ValueError as exc:
            print(group[0], "rejected", exc, flush=True)
            continue
        k = max(1, len(records) // 4)
        hits = [
            sum(
                int(x[0]) in {18, 40, 43}
                for x in sorted(records, key=lambda r: (-r[key], -r[2], int(r[0])))[:k]
            )
            for key in [2, 3, 4]
        ]
        print(group[0], len(records), k, hits, flush=True)
        all_rows.extend(records)
    compare_table(
        ROOT / "docs/screening-study/tracking-turntable-final.csv",
        ["id", "session", "seconds", "old", "tracking", "states"],
        all_rows,
    )
