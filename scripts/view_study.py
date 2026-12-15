"""Measure sensitivity to the marked reference and the camera/aperture clock on the public data."""

from __future__ import annotations

import argparse
import csv
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from transfer_bench import BOXES, REPOS, cohorts

from vlarux.acceptance.adaptive import Profile, calibrate
from vlarux.acceptance.feedback import Evidence
from vlarux.acceptance.models import Batch, digest
from vlarux.acceptance.timing import shifted_events
from vlarux.acceptance.tracking import Tracker
from vlarux.acceptance.view_check import ViewCheck, check_view
from vlarux.acceptance.visual import Frames, read_views

ARCHIVE = Path(__file__).resolve().parents[1] / "site/public/examples/cube-74.zip"


def offsets(archive: Path, dest: Path) -> None:
    """Hold every decoded video frame fixed. Shift only the measured aperture, padding at edges."""
    with ZipFile(archive) as z:
        data = Batch.model_validate_json(z.read("batch.json"))
        ev = Evidence.model_validate_json(z.read("evidence.json"))
    if (
        not ev.tracks
        or not ev.tracker
        or ev.tracker.format != "vlarux.side/1"
        or ev.input_hash != digest(data)
    ):
        raise ValueError("Batch and tracking evidence disagree")
    width = ev.profile.high - ev.profile.low
    with (dest / "clock.csv").open("x", encoding="utf8", newline="") as handle:
        writer = csv.writer(handle, lineterminator=chr(10))
        writer.writerow(
            [
                "delay_frames",
                "records",
                "state_changed",
                "focus_only",
                "unreadable",
                "added_fall",
                "lost_fall",
                "frame_27",
            ]
        )
        for delay in (0, -1, 1, -2, 2, -3, 3, -6, 6, -9, 9):
            changed = timing = unreadable = 0
            added = []
            lost = []
            marker = None
            for trial in data.trials:
                if not trial.gripper or trial.fps != 30:
                    raise ValueError("Incomplete sensor data")
                track = ev.tracks[trial.uid]
                events = shifted_events(trial, track, width, True, delay)
                if not delay and events != track.events:
                    raise ValueError(f"Baseline events no longer reproduce for {trial.uid}")
                initial = [e.state for e in track.events]
                current = [e.state for e in events]
                if initial != current:
                    changed += 1
                elif [e.focus for e in track.events] != [e.focus for e in events]:
                    timing += 1
                if not any(s != "unknown" for s in current):
                    unreadable += 1
                if "fall" in initial and "fall" not in current:
                    lost.append(trial.uid)
                if "fall" in current and "fall" not in initial:
                    added.append(trial.uid)
                if trial.uid == "27":
                    marker = next((e.focus for e in events if e.state == "fall"), None)
            writer.writerow(
                [
                    delay,
                    len(data.trials),
                    changed,
                    timing,
                    unreadable,
                    " ".join(added),
                    " ".join(lost),
                    marker,
                ]
            )


def sources(folder: Path) -> Iterator[tuple[str, Path, Batch, Profile, Tracker]]:
    with ZipFile(ARCHIVE) as z, TemporaryDirectory(dir=folder) as tmp:
        ref = Batch.model_validate_json(z.read("reference.json"))
        cfg = Tracker.model_validate_json(z.read("tracker.json"))
        profile = Profile.model_validate_json(z.read("profile.json"))
        for t in ref.trials:
            if t.video != f"cube-{int(t.uid)}.mp4":
                raise ValueError("Unexpected reference path")
            (Path(tmp) / t.video).write_bytes(z.read(t.video))
        yield "cube", Path(tmp), ref, profile, cfg
    for group in REPOS:
        for c in cohorts(group):
            if c.key not in BOXES:
                continue
            ref = c.load(True)
            profile = calibrate(ref, c.camera, sensor_max=100)
            t = ref.trials[0]
            frames: Frames = {}

            def capture(_: str, imgs: Frames, dst: Frames = frames) -> None:
                dst.update(imgs)

            read_views(c.root, [(t, {0})], consume=capture)
            cfg = Tracker.build(digest(profile), t.uid, 0, frames[0], *BOXES[c.key])
            yield c.key, c.root, ref, profile, cfg


def scan(folder: Path) -> None:
    folder.mkdir(exist_ok=False, parents=True)
    for name, root, ref, p, cfg in sources(folder):
        for distance in (2, 1, 3, 0):
            summary = check_view(root, ref, p, cfg, jitter_px=distance)
            (folder / f"{name}-{distance}.json").write_text(
                summary.model_dump_json(indent=2), encoding="utf8"
            )
            print(name, distance, summary.recommendation, flush=True)


def summarize(folder: Path, marks: Path, dest: Path) -> None:
    with (dest / "coverage.csv").open("x", encoding="utf8", newline="") as handle:
        writer = csv.writer(handle, lineterminator=chr(10))
        writer.writerow(
            [
                "group",
                "reference",
                "successful",
                "visibly_carried",
                "any_cue",
                "2px_recommendation",
                "perturbed",
                "reference_changes",
                "reference_timing_only",
                "reference_rejected",
                "held",
                "held_with_cue",
                "new_marks",
                "new_marks_rejected",
                "held_state_changes",
                "max_records_changed",
                "held_timing_changes",
                "lost_falls",
                "added_falls",
            ]
        )
        for key in ["cube", *BOXES]:
            batches = {
                i: ViewCheck.model_validate_json((folder / f"{key}-{i}.json").read_bytes())
                for i in (0, 1, 2, 3)
            }
            ref = batches[2]
            if any(
                (r.reference_hash, r.tracker, r.trials)
                != (ref.reference_hash, ref.tracker, ref.trials)
                or len(r.shifts) != (8 if dist else 0)
                for dist, r in batches.items()
            ):
                raise ValueError(f"Inconsistent preflight for {key}")
            shifts = [s for r in batches.values() for s in r.shifts]
            with (marks / f"{key}.csv").open(encoding="utf8", newline="") as fp:
                baseline, *other = csv.DictReader(fp)
            good = [r for r in other if not r["rejected"]]
            if baseline["variant"] != "baseline" or any(
                r["group"] != key or r["trials"] != baseline["trials"] for r in other
            ):
                raise ValueError(f"Inconsistent test group {key}")
            writer.writerow(
                [
                    key,
                    len(ref.trials),
                    ref.successes,
                    ref.carried,
                    ref.readable,
                    ref.recommendation,
                    len(shifts),
                    sum(bool(s.changed) for s in shifts),
                    sum(bool(s.moved_frames) for s in shifts),
                    sum(bool(s.error) for s in shifts),
                    baseline["trials"],
                    int(baseline["trials"]) - int(baseline["unknown"]),
                    len(other),
                    len(other) - len(good),
                    sum(int(r["changed_states"]) > 0 for r in good),
                    max(int(r["changed_states"]) for r in good),
                    sum(int(r["changed_timing"]) > 0 for r in good),
                    sum(int(r["lost_falls"]) for r in good),
                    sum(int(r["added_falls"]) for r in good),
                ]
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path, help="New output folder")
    parser.add_argument("--marks", type=Path, help="Results of marking_study.py --transfer")
    parser.add_argument("--precomputed", type=Path, help="Existing reference sweep, if resuming")
    args = parser.parse_args()
    args.dest.mkdir(exist_ok=False, parents=True)
    offsets(ARCHIVE, args.dest)
    if args.marks:
        folder = args.precomputed or args.dest / "checks"
        if not args.precomputed:
            scan(folder)
        summarize(folder, args.marks, args.dest)


if __name__ == "__main__":
    main()
