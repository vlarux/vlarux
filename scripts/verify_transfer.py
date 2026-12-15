"""Recompute the published holdout tables locally. Optional fetch uses pinned HF revisions."""

from __future__ import annotations

import argparse
import hashlib
import json
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

from transfer_bench import LAB, METHODS, REPOS, STUDY, csv_rows, validate

DATA = STUDY / "transfer"


def require(condition: bool, description: str) -> None:
    if not condition:
        raise ValueError(description)


def check() -> None:
    for name in ("lock.json", "recheck-lock.json"):
        for filename, expected in json.loads((DATA / name).read_bytes())["scores"].items():
            path = DATA / (
                "recheck-r32.csv"
                if name.startswith("recheck") and filename == "r32.csv"
                else filename
            )
            actual = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            require(actual == expected, f"Source digest mismatch for {path}")
    labels = csv_rows(DATA / "labels.csv")
    summary = csv_rows(DATA / "metrics.csv")
    require(
        {(r["cohort"], r["target"]) for r in labels}
        == {(r["cohort"], r["target"]) for r in summary},
        "Target list differs",
    )
    totals = Counter[str]()
    for coverage in csv_rows(DATA / "coverage.csv"):
        if coverage["error"]:
            continue
        key = coverage["cohort"]
        scores = {r["id"]: r for r in csv_rows(DATA / (key + ".csv"))}
        require(len(scores) == int(coverage["remaining"]), f"{key}: wrong pool size")
        require(not set(coverage["refs"].split()).intersection(scores), f"{key}: reference overlap")
        visible = {uid for uid, r in scores.items() if set(r["states"].split()) - {"unknown"}}
        totals.update({"held_out": len(scores), "with_cue": len(visible)})
        for entry in [r for r in summary if r["cohort"] == key]:
            selected = [r for r in labels if r["cohort"] == key and r["target"] == entry["target"]]
            pool = {r["id"] for r in selected}
            require(
                pool <= scores.keys() and len(selected) == len(pool), f"{key}: invalid label list"
            )
            truth = {r["id"] for r in selected if r["positive"] == "1"}
            k = max(1, len(pool) // 4)
            values = {
                "eligible": len(pool),
                "positives": len(truth),
                "visible": len(pool & visible),
                "k": k,
            }
            for m in METHODS:

                def order(
                    uid: str, method: str = m, records: dict[str, dict[str, str]] = scores
                ) -> tuple[float, float, str]:
                    r = records[uid]
                    return -float(r[method]), -float(r["duration"]), r["source_hash"]

                picked = set(sorted(pool, key=order)[:k])
                values[m] = len(picked & truth)
                if m == "tracking":
                    require(
                        truth - picked == set(entry["missed_ids"].split()),
                        f"{key}: missed list differs",
                    )
            require(all(str(v) == entry[k0] for k0, v in values.items()), f"{key}: metric differs")
            if entry["target"] == "successful_retry":
                totals.update(values)
    require(
        totals["held_out"] == 162
        and totals["with_cue"] == 7
        and totals["eligible"] == 42
        and totals["positives"] == 5
        and totals["duration"] == 4
        and totals["tracking"] == 3,
        "Summary differs",
    )
    print(dict(totals))


def download(url: str, path: Path) -> None:
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as response:
        data = response.read()
    with path.open("xb") as stream:
        stream.write(data)


def prepare() -> None:
    for key, (repo, rev) in REPOS.items():
        manifest = LAB / (repo.replace("/", "--") + ".json")
        download(f"https://huggingface.co/api/datasets/{repo}/revision/{rev}?blobs=true", manifest)
        doc = json.loads(manifest.read_bytes())
        require(doc["id"] == repo and doc["sha"] == rev, "Unexpected dataset revision")
        for item in doc["siblings"]:
            rel = item["rfilename"]
            if not rel.startswith(
                (
                    "data/",
                    "meta/",
                    "curation/",
                    "videos/observation.images.top/",
                    "videos/observation.images.front/",
                )
            ) and rel not in {"source_manifest.csv", "annotations/episode_annotations.json"}:
                continue
            destination = LAB / repo.split("/")[1] / rel
            require(
                destination.resolve().is_relative_to((LAB / repo.split("/")[1]).resolve()),
                "Invalid dataset path",
            )
            download(
                f"https://huggingface.co/datasets/{repo}/resolve/{rev}/" + urllib.parse.quote(rel),
                destination,
            )
        validate(key)
        print("Verified inputs", repo, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    check()
    if args.fetch:
        prepare()
