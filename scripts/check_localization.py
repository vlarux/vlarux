"""Secondary, post hoc single-cue evaluation. Never use the event windows to pick a cue."""

import csv
from collections import defaultdict

from adaptive_bench import load
from adaptive_inputs import STUDY, lines, sessions

from vlarux.acceptance.cues import focus


def main() -> None:
    data = load("stack")
    ranges: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for e in lines("events"):
        f = e["failure"]
        if f and f["label"]["failure_type"] == "missed_grasp":
            s = f["dataset_span"]
            ranges[s["episode_index"]].append((s["frame_start"], s["frame_end"]))
    groups = sessions()
    with (STUDY / "localization.csv").open("w", encoding="utf8", newline="") as file:
        w = csv.writer(file, lineterminator=chr(10))
        w.writerow(["group", "episode", "method", "frame", "hit", "windows"])
        for name, ids in [("check", groups[2] + groups[3]), ("test", groups[4])]:
            counts: dict[str, int] = defaultdict(int)
            for i in ids:
                f = data[i].features
                first = next(
                    ((a.start + a.end) // 2 for a in f.attempts if a.empty_seconds > 0), None
                )
                methods = {
                    "middle": round(30 * data[i].seconds) // 2,
                    "first": first,
                    "longest": focus(f, vision=False),
                    "visual": focus(f),
                }
                for key, point in methods.items():
                    hit = point is not None and any(a <= point <= b for a, b in ranges[i])
                    counts[key] += int(hit)
                    w.writerow(
                        [name, i, key, point, int(hit), " ".join(f"{a}-{b}" for a, b in ranges[i])]
                    )
            print(name, len(ids), sum(bool(ranges[i]) for i in ids), dict(counts))


if __name__ == "__main__":
    main()
