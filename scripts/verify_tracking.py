"""Verify the public inputs and compare all rankings. No network access without --fetch."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from tempfile import TemporaryDirectory

from scipy.stats import binomtest

from vlarux.acceptance.commands import write_table

ROOT = Path(__file__).resolve().parents[1]
STUDY = ROOT / "docs/screening-study"
LAB = ROOT / "fixtures_real/tracking"


def read(name: str, delimiter: str = ",") -> list[dict[str, str]]:
    with (STUDY / ("tracking-" + name)).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=delimiter))


def compare_table(path: Path, header: Sequence[str], rows: Iterable[Iterable[object]]) -> None:
    with TemporaryDirectory() as folder:
        rerun = Path(folder) / path.name
        write_table(rerun, header, rows)
        if rerun.read_text(encoding="utf-8-sig") != path.read_text(encoding="utf-8-sig"):
            raise ValueError(f"Recomputed results differ from {path.name}")
        print("Reproduced", path.name, flush=True)


def verify(fetch: bool) -> None:
    inputs = read("inputs.tsv", "\t") + read("extra-inputs.tsv", "\t")
    revisions = {}
    LAB.mkdir(exist_ok=True, parents=True)
    for entry in inputs:
        repo, rev, name = entry["repository"], entry["revision"], entry["file"]
        if repo not in revisions:
            manifest = LAB / (repo.replace("/", "--") + ".json")
            if not manifest.exists() and fetch:
                url = f"https://huggingface.co/api/datasets/{repo}/revision/{rev}?blobs=true"
                with urllib.request.urlopen(url, timeout=90) as response:
                    source = response.read()
                assert json.loads(source)["sha"] == rev
                manifest.write_bytes(source)
            revisions[repo] = json.loads(manifest.read_bytes())["sha"]
        if revisions[repo] != rev:
            raise ValueError(f"Wrong revision for {repo}")
        path = LAB / repo.split("/")[-1] / name
        if not path.resolve().is_relative_to(LAB.resolve()):
            raise ValueError(f"Invalid file path {name}")
        if not path.exists() and fetch:
            url = f"https://huggingface.co/datasets/{repo}/resolve/{rev}/" + urllib.parse.quote(
                name
            )
            with urllib.request.urlopen(url, timeout=180) as response:
                data = response.read()
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise ValueError(f"Download mismatch {name}")
            path.parent.mkdir(exist_ok=True, parents=True)
            with path.open("xb") as out:
                out.write(data)
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError(f"Input mismatch {path}")
    print(len(inputs), "input files verified")


def check_ranks() -> None:
    methods = ["longest", "motion", "old", "minimum", "still", "tracking"]
    comparisons: dict[str, list[int]] = {m: [0, 0] for m in methods[:-1]}
    for task in ["pick_cube_in_box", "stack_cube", "insert_cylinder", "carrot", "cube"]:
        rows = read(task + ".csv")
        n = len(rows)
        k = n // 4
        assert len({r["id"] for r in rows}) == n
        # UR7e episodes are contiguous offsets in one shared camera file.
        assert len({r["tie"] for r in rows}) == (1 if task in {"carrot", "cube"} else n)
        hits = {}
        for method in methods:
            order = sorted(rows, key=lambda r: (-float(r[method]), -float(r["longest"]), r["tie"]))
            assert all(int(r[method + "_rank"]) == i for i, r in enumerate(order, 1))
            hits[method] = {r["id"] for r in order[:k] if r["positive"] == "True"}
        print(task, n, k, {m: len(v) for m, v in hits.items()})
        if task in {"carrot", "cube"}:
            continue
        for name, tally in comparisons.items():
            tally[0] += len(hits["tracking"] - hits[name])
            tally[1] += len(hits[name] - hits["tracking"])
    for name, (wins, losses) in comparisons.items():
        print(
            name,
            wins,
            losses,
            binomtest(wins, wins + losses, alternative="greater").pvalue if wins + losses else 1.0,
        )


def audit() -> None:
    for mode in ["", "checked-"]:
        results = {}
        for task in ["pick_cube_in_box", "stack_cube"]:
            rows = read("side-" + mode + task + ".csv")
            assert len(rows) == 74
            for r in rows:
                key = (f"so100_{task}_error", int(r["uid"]))
                results[key] = "fall" in r["states"].split()
        counts: Counter[tuple[str, bool]] = Counter()
        for r in read("audit-side.csv"):
            file = Path(r["rightfront"])
            counts[(r["review"], results[file.parts[0], int(file.stem[8:])])] += 1
        assert sum(counts.values()) == 26
        print(mode or "initial", counts)
    results_tt = read("turntable-final.csv")
    assert len(results_tt) == 42
    for field in ["seconds", "old", "tracking"]:
        selected: set[int] = set()
        for group in {r["session"] for r in results_tt}:
            batch = [r for r in results_tt if r["session"] == group]
            batch.sort(key=lambda r: (-float(r[field]), -float(r["seconds"]), int(r["id"])))
            selected.update(int(r["id"]) for r in batch[: len(batch) // 4])
        print("turntable", field, len(selected), selected & {18, 40, 43})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--inputs", action="store_true")
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    if args.inputs or args.fetch:
        verify(args.fetch)
    check_ranks()
    audit()
