"""Score frozen features against external annotations. No labels in adaptive_inputs."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

from acceptance_bench import labels
from adaptive_inputs import LAB, STUDY, VF, lines, sessions, tasks
from pydantic import BaseModel

from vlarux.acceptance.adaptive import Features, Profile
from vlarux.acceptance.feedback import Example, fit, score


class Row(BaseModel):
    uid: str
    features: Features
    seconds: float
    legacy: int


class Inputs(BaseModel):
    profile: Profile
    rows: list[Row]


def load(name: str) -> dict[int, Row]:
    inputs = Inputs.model_validate_json((LAB / (name + ".features.json")).read_bytes())
    assert len(inputs.rows) == len(set(r.uid for r in inputs.rows))
    return {int(r.uid): r for r in inputs.rows}


def stack_targets(wanted: list[int]) -> dict[int, str]:
    selected = {
        r["rollout_id"]: r["episodes"][0]
        for r in lines("rollouts")
        if r["outcome"] == "success" and r["episodes"][0] in wanted
    }
    assert set(wanted) == set(selected.values())
    events = lines("events")
    return {
        i: (
            "visible"
            if any(
                e["rollout_id"] == key
                and e["failure"]
                and e["failure"]["label"]["failure_type"] == "missed_grasp"
                for e in events
            )
            else "not_observed"
        )
        for key, i in selected.items()
    }


def external(name: str) -> dict[int, str]:
    rs = json.loads((VF / "annotated_data" / name / (name + "_annotations.json")).read_bytes())
    out = {}
    for r in rs:
        i = int(Path(r["video"]).stem.split("_")[1])
        assert i not in out and "grasp" in r["subtasks"][1].lower()
        assert r["failure_detection"] in ("yes", "no")
        stage = r.get("failure_subtask")
        if r["failure_detection"] == "yes":
            assert str(stage).isdigit(), stage
        if i >= 5:
            out[i] = "visible" if str(stage) == "2" else "not_observed"
    return out


def evaluate(
    name: str, rows: dict[int, Row], tags: dict[int, str], weights: list[float] | None = None
) -> None:
    assert set(rows) == set(tags)
    values = {}
    for i, r in rows.items():
        d = {
            "duration": r.seconds,
            "legacy": float(r.legacy),
            "motion": r.features.motion(),
            "fusion": r.features.fusion(),
        }
        if weights is not None:
            d["feedback"] = float(score(weights, r.features.vector()))
        values[i] = d
    k = max(1, len(rows) // 4)
    output = []
    print(
        name,
        "N",
        len(rows),
        "K",
        k,
        "positive",
        sum(v == "visible" for v in tags.values()),
        "camera affected score",
        sum(r.features.visual > 0 for r in rows.values()),
    )
    for key in next(iter(values.values())):
        ranked = sorted(rows, key=lambda i: (-round(values[i][key], 6), -rows[i].seconds, i))
        hits = [
            j + 1
            for j, i in enumerate([i for i in ranked if tags[i] != "uncertain"])
            if tags[i] == "visible"
        ]
        ap = sum((j + 1) / z for j, z in enumerate(hits)) / len(hits) if hits else None
        print(
            key,
            sum(tags[i] == "visible" for i in ranked[:k]),
            "top10",
            sum(tags[i] == "visible" for i in ranked[:10]),
            "ap",
            round(ap, 4) if ap else None,
            "s",
            round(sum(rows[i].seconds for i in ranked[:k]), 2),
        )
        for j, i in enumerate(ranked, 1):
            output.append(
                (key, j, i, tags[i], values[i][key], rows[i].seconds, *rows[i].features.vector())
            )
    with (STUDY / ("adaptive-" + name + ".csv")).open("w", encoding="utf8", newline="") as f:
        w = csv.writer(f, lineterminator=chr(10))
        w.writerow(
            [
                "method",
                "rank",
                "episode",
                "label",
                "score",
                "seconds",
                "time",
                "empty",
                "held",
                "extra",
                "visual",
            ]
        )
        w.writerows(output)


def main(final: bool) -> None:
    groups = sessions()
    stack = load("stack")
    train = stack_targets(groups[0] + groups[1])
    model = fit(
        [
            Example(
                uid=str(i),
                vector=stack[i].features.vector(),
                positive=y == "visible",
                current=0,
                seconds=stack[i].seconds,
                condition="stack",
            )
            for i, y in sorted(train.items())
        ]
    )
    print("weights", model)
    if final:
        tags = stack_targets(groups[-1])
        evaluate("stack-test", {i: stack[i] for i in tags}, tags, model)
        return
    tags = stack_targets(groups[2] + groups[3])
    evaluate("stack-check", {i: stack[i] for i in tags}, tags, model)
    blocked = json.loads((LAB / "stress-rejections.json").read_bytes())
    for name in tasks:
        if name in blocked:
            print(name, "calibration unavailable", blocked[name])
            continue
        evaluate(name, load(name), external(name))
    for name in ["ring", "basket", "shelf", "bolt", "bolt1"]:
        evaluate(name, load(name), labels(name))


if __name__ == "__main__":
    main("--final" in sys.argv)
