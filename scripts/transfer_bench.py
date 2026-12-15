"""Independent public camera sessions. Prepare references, lock scores, then join labels."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from scipy.stats import binomtest

from vlarux.acceptance.adaptive import calibrate
from vlarux.acceptance.adaptive_cli import adaptive_screen
from vlarux.acceptance.lerobot import Selection, from_lerobot
from vlarux.acceptance.models import Batch, Protocol, digest
from vlarux.acceptance.tracking import Box, Tracker
from vlarux.acceptance.visual import read_views

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "fixtures_real/tracking"
STUDY = ROOT / "docs/screening-study"
REPOS = {
    "so": ("Jingyi-Z/sotac", "7d1afea96bfa96290d339690c5440e67baa700fc"),
    "r3": (
        "ted88168/rollout_colorlogo_r3_grasp_stability_v1",
        "d576d5885dd38b521c34050f4ecdb3ee230cca74",
    ),
    "sessions": (
        "ddduk/so101_pick_place_unified_success_v3",
        "33b8b358b94a30040fbd86aa668854d74529d84c",
    ),
}
BOXES: dict[str, tuple[Box, Box]] = {
    "so0": ((96, 91, 20, 18), (154, 68, 6, 11)),
    "so1": ((153, 100, 17, 17), (174, 68, 8, 13)),
    "so2": ((104, 99, 16, 15), (175, 71, 9, 16)),
    "r30": ((208, 143, 16, 15), (176, 25, 13, 11)),
    "r32": ((209, 139, 17, 16), (176, 25, 13, 11)),
    "sessions0": ((197, 81, 17, 32), (147, 53, 28, 20)),
    "sessions2": ((40, 39, 16, 41), (145, 116, 26, 14)),
    "sessions3": ((132, 52, 44, 13), (137, 118, 27, 14)),
    "sessions4": ((58, 41, 16, 43), (146, 116, 24, 14)),
    "sessions5": ((52, 51, 23, 18), (146, 113, 25, 16)),
}
METHODS = ("duration", "motion", "visual", "tracking", "retry", "minimum")


def sha(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def validate(group: str) -> Path:
    name, rev = REPOS[group]
    manifest = json.loads((LAB / (name.replace("/", "--") + ".json")).read_bytes())
    assert manifest["sha"] == rev and manifest["id"] == name
    root = LAB / name.split("/")[1]
    for item in manifest["siblings"]:
        rel = item["rfilename"]
        if not rel.startswith(
            (
                "data/",
                "meta/",
                "curation/",
                "videos/observation.images.top/",
                "videos/observation.images.front/",
            )
        ) and rel not in {"annotations/episode_annotations.json", "source_manifest.csv"}:
            continue
        p = root / rel
        assert p.stat().st_size == item["size"]
        if "lfs" in item:
            assert sha(p) == item["lfs"]["sha256"]
        else:
            data = p.read_bytes()
            assert (
                hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
                == item["blobId"]
            )
    return root


@dataclass
class Cohort:
    key: str
    root: Path
    title: str
    camera: str
    refs: list[int]
    ids: list[int]
    excluded: int

    def load(self, reference: bool) -> Batch:
        role = "reference" if reference else "test"
        s = Selection(
            batch=role,
            version="pinned",
            protocol=Protocol(task=self.title, station=self.key, procedure=self.title),
            task_name=self.title,
            episodes=self.refs if reference else self.ids,
            condition=self.title,
            source_namespace=self.key,
            camera=self.camera,
        )
        b = from_lerobot(self.root, s)
        for t in b.trials:
            t.success = True if reference else None
            t.control = None
            t.attempts = None
        return b


def csv_rows(p: Path) -> list[dict[str, str]]:
    with p.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def cohorts(group: str) -> list[Cohort]:
    root = validate(group)
    tasks = [
        x[0] for x in pq.read_table(root / "meta/episodes", columns=["tasks"])["tasks"].to_pylist()
    ]
    domains = tasks.copy()
    eligible = set(range(len(tasks)))
    if group == "so":
        a = json.loads((root / "annotations/episode_annotations.json").read_bytes())["episodes"]
        eligible = {int(i) for i, v in a.items() if v["reviewed"]}
        ok = {i for i in eligible if a[str(i)]["result"] == "success"}
    elif group == "r3":
        r = csv_rows(root / "source_manifest.csv")
        ok = {int(v["merged_episode_index"]) for v in r if v["outcome"] == "success"}
    else:
        r = csv_rows(root / "curation/episode_provenance.csv")
        assert [int(v["merged_episode_index"]) for v in r] == list(range(len(tasks)))
        domains = [v["source_repo"] for v in r]
        ok = eligible
    result = []
    for j, name in enumerate(dict.fromkeys(domains)):
        full = [i for i, x in enumerate(domains) if x == name]
        ready = [i for i in full if i in eligible]
        refs = [i for i in ready if i in ok][:5]
        result.append(
            Cohort(
                group + str(j),
                root,
                tasks[full[0]],
                "front" if group == "r3" else "top",
                refs,
                [i for i in ready if i not in refs],
                len(full) - len(ready),
            )
        )
    return result


def evaluate(c: Cohort, output: Path, stage: str) -> None:
    if len(c.refs) != 5 or not c.ids:
        raise ValueError("insufficient references or no evaluated recordings")
    ref = c.load(True)
    p = calibrate(ref, c.camera, sensor_max=100)
    frame: dict[int, np.ndarray] = {}
    t = ref.trials[0]
    read_views(c.root, [(t, {0})], consume=lambda _, imgs: frame.update(imgs))
    target = Tracker.build(digest(p), t.uid, 0, frame[0], *BOXES[c.key])
    if stage == "reference":
        print(c.key, c.refs, "OK", digest(target)[:12], flush=True)
        return
    b = c.load(False)
    report, e = adaptive_screen(b, p, c.root, None, target)
    assert e.tracks
    scores = {x.uid: x.score for x in report.records}
    with (output / (c.key + ".csv")).open("x", encoding="utf8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["id", "source_hash", "states", *METHODS])
        for t in b.trials:
            assert t.gripper and t.source
            desc = e.features[t.uid]
            events = e.tracks[t.uid].events
            states = " ".join(a.state for a in events) or "unknown"
            w.writerow(
                [
                    t.uid,
                    hashlib.sha256(t.source.encode()).hexdigest(),
                    states,
                    t.frames / t.fps,
                    desc.motion(),
                    desc.fusion(),
                    scores[t.uid],
                    int("retry" in states),
                    -min(t.gripper),
                ]
            )
    (output / (c.key + ".json")).write_text(e.model_dump_json(), encoding="utf8")


def truth(group: str, root: Path) -> dict[str, dict[str, bool]]:
    if group == "so":
        a = json.loads((root / "annotations/episode_annotations.json").read_bytes())["episodes"]
        known = {i: v for i, v in a.items() if v["reviewed"] and type(v.get("attempts")) is int}
        return {
            "successful_retry": {
                i: v["attempts"] > 1 for i, v in known.items() if v["result"] == "success"
            },
            "any_issue": {
                i: v["attempts"] > 1 or v["result"] != "success" for i, v in known.items()
            },
        }
    if group == "r3":
        rows = csv_rows(root / "source_manifest.csv")
        assert all(r["intervened"].lower() in {"true", "false"} for r in rows)
        return {
            "failed": {r["merged_episode_index"]: r["outcome"] != "success" for r in rows},
            "assisted": {
                r["merged_episode_index"]: r["intervened"].lower() == "true" for r in rows
            },
        }
    return {}


def compare(output: Path) -> None:
    lock = json.loads((output / "lock.json").read_bytes())
    assert all(sha(output / k) == v for k, v in lock["scores"].items())
    rows = []
    pairs = Counter[str]()
    for group in REPOS:
        for c in cohorts(group):
            path = output / (c.key + ".csv")
            if not path.is_file():
                continue
            scores = csv_rows(path)
            assert set(c.ids) == {int(s["id"]) for s in scores}
            for label, targets in truth(group, c.root).items():
                pool = [r for r in scores if r["id"] in targets]
                k = max(1, len(pool) // 4)
                positives = {r["id"] for r in pool if targets[r["id"]]}
                found = {}
                for m in METHODS:
                    ranked = sorted(
                        pool, key=lambda r: (-float(r[m]), -float(r["duration"]), r["source_hash"])
                    )
                    found[m] = {r["id"] for r in ranked[:k]} & positives
                if label == "successful_retry":
                    for m in ["duration", "visual"]:
                        pairs[m + "_more"] += len(found["tracking"] - found[m])
                        pairs[m + "_less"] += len(found[m] - found["tracking"])
                rows.append(
                    [
                        c.key,
                        label,
                        len(pool),
                        k,
                        len(positives),
                        sum(
                            "unknown" not in r["states"].split()
                            or len(set(r["states"].split())) > 1
                            for r in pool
                        ),
                        *[len(found[m]) for m in METHODS],
                        " ".join(sorted(positives - found["tracking"], key=int)),
                    ]
                )
    with (output / "metrics.csv").open("w", encoding="utf8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            ["cohort", "target", "eligible", "k", "positives", "visible", *METHODS, "missed_ids"]
        )
        w.writerows(rows)
    for m in ["duration", "visual"]:
        a, b = pairs[m + "_more"], pairs[m + "_less"]
        print(m, a, b, binomtest(a, a + b, alternative="greater").pvalue if a + b else 1)
    print((output / "metrics.csv").read_text(encoding="utf8"))


def run(output: Path, stage: str) -> None:
    if stage == "compare":
        compare(output)
        return
    files = [
        Path(__file__),
        STUDY / "transfer-protocol.zh.md",
        *sorted((ROOT / "src/vlarux/acceptance").glob("*.py")),
    ]
    code = {p.name: sha(p) for p in files}
    if stage == "score":
        output.mkdir(parents=True, exist_ok=False)
        (output / "protocol.json").write_text(json.dumps(code, indent=2), encoding="utf8")
    summary = []
    for group in REPOS:
        for c in cohorts(group):
            error = ""
            try:
                evaluate(c, output, stage)
            except ValueError as e:
                error = str(e).replace(str(c.root), "source")
            summary.append([c.key, " ".join(map(str, c.refs)), len(c.ids), c.excluded, error])
            print(c.key, len(c.ids), error or "completed", flush=True)
    if stage == "score":
        with (output / "coverage.csv").open("x", encoding="utf8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["cohort", "refs", "remaining", "pending", "error"])
            w.writerows(summary)
        assert code == {p.name: sha(p) for p in files}
        scores = {p.name: sha(p) for p in sorted(output.glob("*.csv"))}
        (output / "lock.json").write_text(
            json.dumps({"code": code, "scores": scores}, indent=2), encoding="utf8"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["reference", "score", "compare"])
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.output, args.stage)
