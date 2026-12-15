"""Measure cue stability if a second system transcodes the public cube example."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from vlarux.acceptance.adaptive import Profile
from vlarux.acceptance.adaptive_cli import adaptive_screen
from vlarux.acceptance.feedback import Evidence
from vlarux.acceptance.models import Batch, Report, digest
from vlarux.acceptance.tracking import Tracker


def events(e: Evidence) -> dict[str, list[tuple[str, int]]]:
    if not e.tracks:
        raise ValueError("Tracking evidence required")
    return {k: [(a.state, a.focus) for a in v.events] for k, v in e.tracks.items()}


def shortlist(report: Report) -> set[str]:
    rows = sorted(report.records, key=lambda t: (-t.score, -t.seconds, int(t.uid)))
    return {t.uid for t in rows[: len(rows) // 4]}


def run(archive: Path, output: Path, widths: list[int], qualities: list[int]) -> None:
    with ZipFile(archive) as z:
        b = Batch.model_validate_json(z.read("batch.json"))
        profile = Profile.model_validate_json(z.read("profile.json"))
        tracker = Tracker.model_validate_json(z.read("tracker.json"))
        expected = Report.model_validate_json(z.read("report.json"))
        reference = Evidence.model_validate_json(z.read("evidence.json"))
        if expected.input_sha256 != digest(reference) or digest(b) != reference.input_hash:
            raise ValueError("Invalid evidence or batch")
        if {t.video for t in b.trials} != {f"cube-{int(t.uid)}.mp4" for t in b.trials}:
            raise ValueError("Expected the unmodified public cube footage")
        output.mkdir(parents=True, exist_ok=False)
        with TemporaryDirectory(dir=output) as tmp:
            src = Path(tmp)
            for t in b.trials:
                z.extract(f"cube-{int(t.uid)}.mp4", src)
            score(src, output, b, profile, tracker, reference, expected, widths, qualities)


def score(
    src: Path,
    output: Path,
    batch: Batch,
    profile: Profile,
    tracker: Tracker,
    reference: Evidence,
    first: Report,
    widths: list[int],
    qualities: list[int],
) -> None:
    before = events(reference)
    selected = shortlist(first)
    base = {k: f for k, seq in before.items() for state, f in seq if state == "fall"}
    with (output / "counts.csv").open("x", encoding="utf8", newline="") as handle:
        table = csv.writer(handle)
        table.writerow(
            [
                "width",
                "crf",
                "bytes",
                "changed_runs",
                "lost_cues",
                "new_cues",
                "unreadable",
                "max_drift_frames",
                "changed_top18",
                "focus_27",
            ]
        )
        for width, crf in [(0, 0), *((w, q) for w in widths for q in qualities)]:
            with TemporaryDirectory(dir=output) as tmp:
                root = Path(tmp) if width else src
                if width:
                    transcode(src, root, width, crf)
                report, evidence = adaptive_screen(batch, profile, root, None, tracker)
                if not width and digest(evidence) != digest(reference):
                    raise ValueError("Reproduction failed before encoding the perturbations")
                after = events(evidence)
                falls = {k: f for k, seq in after.items() for state, f in seq if state == "fall"}
                changed = sum(
                    [s for s, _ in before[k]] != [s for s, _ in seq] for k, seq in after.items()
                )
                invalid = sum(not any(s != "unknown" for s, _ in seq) for seq in after.values())
                delta = max(
                    (abs(base[k] - falls[k]) for k in base.keys() & falls.keys()), default=None
                )
                row = [
                    width or 640,
                    str(crf) if width else "source",
                    sum(p.stat().st_size for p in root.glob("*.mp4")),
                    changed,
                    len(base.keys() - falls.keys()),
                    len(falls.keys() - base.keys()),
                    invalid,
                    delta,
                    len(selected - shortlist(report)),
                    falls.get("27"),
                ]
                table.writerow(row)
                handle.flush()
                print(row, flush=True)
                (output / f"{width}-{crf}.json").write_text(json.dumps(after), encoding="utf8")


def transcode(src: Path, root: Path, width: int, crf: int) -> None:
    def compress(path: Path) -> None:
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-threads",
                "1",
                "-i",
                str(path),
                "-an",
                "-filter_threads",
                "1",
                "-vf",
                f"scale={width}:-2:flags=area",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                str(crf),
                "-preset",
                "medium",
                "-n",
                str(root / path.name),
            ],
            check=True,
        )

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(compress, sorted(src.glob("*.mp4"))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--widths", nargs="+", type=int, default=[640, 480, 320])
    parser.add_argument("--qualities", nargs="+", type=int, default=list(range(21, 43, 3)))
    args = parser.parse_args()
    run(args.archive, args.out, args.widths, args.qualities)
