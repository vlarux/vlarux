"""Build randomized, equally sized inspection strips before merging blinded labels."""

from __future__ import annotations

import hashlib
import json
import sys
from collections import defaultdict

import av
import pyarrow.parquet as pq
from adaptive_inputs import LAB, STUDY, save
from PIL import Image

from vlarux.acceptance.lerobot import Selection, from_lerobot
from vlarux.acceptance.models import Batch, Protocol


def groups() -> dict[str, Batch]:
    result = {}
    for source, keys in [
        ("eval_insert_colorful_rings", ["nine", "six"]),
        ("ring-on-peg", ["blue", "peg"]),
    ]:
        root = LAB / source
        entries = pq.read_table(root / "meta/episodes").to_pylist()
        tasks: dict[str, list[int]] = defaultdict(list)
        for r in entries:
            if r.get("success", True):
                tasks[r["tasks"][0]].append(r["episode_index"])
        assert len(tasks) == 2
        for name, task in zip(keys, sorted(tasks), strict=True):
            selection = Selection(
                batch=name,
                version="original",
                protocol=Protocol(station=source, task=task, procedure="grasp"),
                task_name=task,
                condition=name,
                episodes=sorted(tasks[task]),
                source_namespace=source,
                camera="wrist",
            )
            data = from_lerobot(root, selection)
            data.trials.sort(key=lambda t: int(t.uid))
            result[name] = data
    assert {k: len(b.trials) for k, b in result.items()} == {
        "six": 17,
        "nine": 9,
        "blue": 16,
        "peg": 34,
    }
    return result


def strips(data: dict[str, Batch]) -> None:
    keys = [(name, t.uid) for name, b in data.items() for t in b.trials[5:]]
    keys.sort(key=lambda k: hashlib.sha256(("vlarux/1/" + "/".join(k)).encode()).digest())
    (LAB / "blind-index.json").write_text(json.dumps(keys), encoding="utf8")
    boards = [Image.new("RGB", (8 * 141, 8 * 98)) for _ in range(14)]
    for name, b in data.items():
        requests: dict[str, dict[int, tuple[int, int]]] = defaultdict(dict)
        for t in b.trials[5:]:
            assert t.video
            for j in range(16):
                frame = round(t.offset_s * t.fps) + round((t.frames - 1) * j / 15)
                requests[t.video][frame] = (keys.index((name, t.uid)), j)
        for video, wanted in requests.items():
            with av.open(str(LAB / b.protocol.station / video)) as file:
                for i, frame in enumerate(file.decode(video=0)):
                    if i in wanted:
                        idx, j = wanted.pop(i)
                        small = frame.reformat(
                            width=139, height=94, format="rgb24", interpolation="AREA"
                        )
                        boards[idx // 4].paste(
                            small.to_image(), (j % 8 * 141, idx % 4 * 196 + (j // 8) * 96)
                        )
                    if not wanted:
                        break
            assert not wanted
    for i, board in enumerate(boards):
        board.save(LAB / f"inspect-{i:02d}.jpg", quality=93)


def assess(data: dict[str, Batch]) -> None:
    from adaptive_bench import evaluate, load

    keys = json.loads((LAB / "blind-index.json").read_bytes())
    codes = json.loads((STUDY / "new-ring-review.json").read_bytes())
    assert len(codes) == len(keys) == 56 and set(codes) <= {"visible", "not_observed", "uncertain"}
    for name, b in data.items():
        # Unlabelled movement transfer, never issue a verdict for this data.
        ref = b.model_copy(
            update={
                "batch": "ref-" + name,
                "trials": [t.model_copy(update={"success": True}) for t in b.trials[:5]],
            }
        )
        save(b.model_copy(update={"trials": b.trials[5:]}), ref, "wrist", LAB / b.protocol.station)
        tags = {int(k): code for (n, k), code in zip(keys, codes, strict=True) if n == name}
        evaluate(name, load(name), tags)


if __name__ == "__main__":
    if "--score" in sys.argv:
        assess(groups())
    else:
        strips(groups())
