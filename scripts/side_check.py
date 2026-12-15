"""Second-view diagnostics on the same RoboFAC events, never additional trials."""

import json
from pathlib import Path

import av
import numpy as np
from tracking_bench import LAB, STUDY, lot, sha
from verify_tracking import compare_table

from vlarux.acceptance.adaptive import calibrate
from vlarux.acceptance.adaptive_cli import adaptive_screen
from vlarux.acceptance.models import digest
from vlarux.acceptance.tracking import Tracker
from vlarux.acceptance.visual import read_views


def run(task: str) -> None:
    ref, batch = lot(task, True), lot(task, False)
    source = json.loads((LAB / f"sixpigs1--so100_{task}_error.json").read_bytes())
    hashes = {v["rfilename"]: v["lfs"]["sha256"] for v in source["siblings"] if "lfs" in v}
    for trial in ref.trials + batch.trials:
        assert trial.video
        trial.video = trial.video.replace(".above/", ".rightfront/")
        path = LAB / trial.video
        assert sha(path) == hashes[Path(*Path(trial.video).parts[-4:]).as_posix()]
        with av.open(str(path)) as f:
            assert (
                f.streams.video[0].frames == trial.frames and f.streams.video[0].average_rate == 30
            )
    p = calibrate(ref, "rightfront")
    images: dict[int, np.ndarray] = {}
    read_views(LAB, [(ref.trials[0], {0})], consume=lambda _, x: images.update(x))
    target = Tracker.build(
        digest(p),
        "0",
        0,
        images[0],
        (184, 124, 19, 18) if task.startswith("pick") else (158, 114, 18, 18),
        (186, 58, 7, 12),
    )
    target.format = "vlarux.side/1"
    print(task, target.target, target.jaw, flush=True)
    report, e = adaptive_screen(batch, p, LAB, None, target)
    dest = LAB / ("side-" + task)
    dest.mkdir(exist_ok=True)
    for name, model in [
        ("reference", ref),
        ("batch", batch),
        ("tracker", target),
        ("profile", p),
        ("evidence", e),
        ("report", report),
    ]:
        (dest / (name + ".json")).write_text(model.model_dump_json(), encoding="utf8")
    assert e.tracks
    compare_table(
        STUDY / f"tracking-side-checked-{task}.csv",
        ["uid", "states", "reasons", "focus", "seconds", "score"],
        (
            (
                r.uid,
                " ".join(a.state for a in t.events) or "unknown",
                " ".join(a.reason for a in t.events),
                " ".join(str(a.focus) for a in t.events),
                r.seconds,
                r.score,
            )
            for r in report.records
            for t in [e.tracks[r.uid]]
        ),
    )


if __name__ == "__main__":
    for task in ("pick_cube_in_box", "stack_cube"):
        run(task)
