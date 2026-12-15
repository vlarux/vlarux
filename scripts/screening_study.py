"""Small, offline research benchmark. Dataset-specific assumptions in docs/screening-study."""

import csv
import json
from collections import Counter
from collections.abc import Iterable
from itertools import pairwise
from pathlib import Path

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from vlarux.acceptance.lineage import exact_parents as exact_parents
from vlarux.adapters.lerobot import load_lerobot_dataset

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "fixtures_real/screening_lab"
OUT = ROOT / "docs/screening-study"
BOLT = LAB / "so101-bolt-insert-hil"
HIL = LAB / "RW-RL-HIL-Dataset"
HAND = LAB / "so101_tb4_handover_teleop1k_hil_merged_20261026"
POT = ROOT / "fixtures_real/real_vendors/aloha_mobile_cabinet"
Interval = tuple[int, int]  # half open


def save(name: str, fields: str, rows: Iterable[Iterable[object]]) -> None:
    with (OUT / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(fields.split())
        w.writerows(rows)


def runs(flags: np.ndarray) -> list[Interval]:
    if flags.ndim != 1 or not np.isin(flags, [0, 1]).all():
        raise ValueError("Expected a binary frame-level signal")
    edges = np.flatnonzero(np.diff(flags.astype(int), prepend=0, append=0))
    return [(int(a), int(b)) for a, b in edges.reshape(-1, 2)]


def clips(spans: list[Interval], n: int, fps: int, short: bool) -> list[Interval]:
    joined: list[Interval] = []
    end = -1
    for a, b in spans:
        if not end <= a < b <= n:
            raise ValueError(f"Invalid or overlapping span {a}:{b} in {n} frames")
        end = b
        lo, hi = max(0, a - 3 * fps), min(n, (a if short else b) + 2 * fps)
        if joined and lo <= joined[-1][1]:
            lo, prev = joined.pop()
            hi = max(hi, prev)
        joined.append((lo, hi))
    return joined


def width(spans: list[Interval]) -> int:
    return sum(b - a for a, b in spans)


def closures(signal: np.ndarray, opening: float, closing: float, hold: int) -> list[int]:
    if not np.isfinite(signal).all():
        raise ValueError("Invalid gripper reading")
    result = []
    start = 0
    for a, b in runs(signal <= closing):
        if b - a >= hold and np.any(signal[start:a] >= opening):
            result.append(a)
            start = b
    return result


def grasp_events(signal: np.ndarray, fps: int) -> tuple[list[int], bool]:
    """Freeze the bolt rule in seconds, including when transferring to another camera rate."""
    if fps <= 0:
        raise ValueError("Frame rate must be positive")
    c = closures(signal, 8, 4, (fps + 4) // 5)
    return c, any(b - a <= 15 * fps for a, b in pairwise(c))


def empty_then_open(signal: np.ndarray, fps: int) -> list[int]:
    """Basket station only. Ignore initial reset and closures without another sustained opening."""
    c, _ = grasp_events(signal, fps)
    opened = runs(signal >= 8)
    return [
        a
        for a in c
        if a >= fps and any(a < b <= a + fps * 15 and (end - b) * 5 >= fps for b, end in opened)
    ]


EyeRow = tuple[int, int, list[int], bool, int, float]


def report_eye_drops(task: str, batch: list[EyeRow], fps: int) -> None:
    tags = json.loads((OUT / f"{task}-review.json").read_text(encoding="utf8"))
    labels = {
        i: label
        for key, label in [
            ("visible", "yes"),
            ("uncertain", "unclear"),
            ("not_observed", "not_seen"),
        ]
        for i in tags[key]
    }
    assert sorted(r[0] for r in batch) == sorted(labels)
    ranked = sorted(batch, key=lambda r: (-r[1], r[0]))
    k = len(batch) // 4
    picked = [r for r in ranked if r[2]]
    combined = [r for r in ranked[:k] if r[2]]
    for method, subset in [
        ("all", batch),
        ("adjusted", picked),
        ("duration_matched", ranked[: len(picked)]),
        ("longest", ranked[:k]),
        ("longest_flagged", picked[:k]),
        ("both", combined),
        ("duration_same_budget_as_both", ranked[: len(combined)]),
    ]:
        print(
            task,
            method,
            len(subset),
            Counter(labels[r[0]] for r in subset),
            sum(r[1] for r in subset) / fps,
        )
    print(task, "original rule", sum(r[3] for r in batch))
    save(
        task,
        "episode frames review candidate event_frames old_rule longest longest_flagged both wrist_file first_event_s wrist_start_s wrist_end_s",
        (
            (
                i,
                n,
                labels[i],
                bool(hits),
                " ".join(map(str, hits)),
                old,
                row in ranked[:k],
                row in picked[:k],
                row in combined,
                file,
                hits[0] / fps if hits else "",
                round(offset + max(0, hits[0] / fps - 1), 3) if hits else "",
                round(offset + min(n / fps, hits[0] / fps + 2), 3) if hits else "",
            )
            for row in ranked
            for i, n, hits, old, file, offset in (row,)
        ),
    )


def armnet() -> None:
    root = LAB / "armnetbench_v01_lerobot_so101"
    info = json.loads((root / "meta/info.json").read_text(encoding="utf8"))
    fps = info["fps"]
    assert fps == 20 and info["features"]["observation.state"]["names"][5] == "gripper.pos"
    columns = ["episode_index", "tasks", "length", "success", "policy_type", "success_class"]
    wrist = "videos/observation.images.wrist/file_index"
    offset = "videos/observation.images.wrist/from_timestamp"
    meta = pq.read_table(root / "meta/episodes", columns=columns + [wrist, offset]).to_pylist()
    assert len(meta) == 2499
    assert all(int(m["success"]) == int(m["success_class"] == "successful") for m in meta)
    selected = {
        m["episode_index"]: m for m in meta if m["policy_type"] != "teleoperated" and m["success"]
    }
    assert len(selected) == 515
    out: list[tuple[int, str, str, int, int, bool, str]] = []
    eyes: dict[str, list[EyeRow]] = {"basket": [], "shelf": []}
    for part in sorted((root / "data").rglob("*.parquet")):
        t = pq.read_table(part, columns=["episode_index", "frame_index", "observation.state"])
        ep = t["episode_index"].to_numpy()
        frames = t["frame_index"].to_numpy()
        jaw = np.stack(t["observation.state"].to_numpy())[:, 5]
        for i in sorted(set(ep.tolist()) & selected.keys()):
            row = selected[i]
            mask = ep == i
            n = row["length"]
            assert np.array_equal(frames[mask], np.arange(n)) and len(row["tasks"]) == 1
            c, retry = grasp_events(jaw[mask], fps)
            out.append(
                (i, row["tasks"][0], row["policy_type"], n, len(c), retry, " ".join(map(str, c)))
            )
            if row["tasks"] == ["Put the eye drops into the basket"] and row[wrist] not in (
                110,
                123,
            ):
                task = "basket"
            elif row["tasks"] == ["Put the eye drops on the shelf"] and row[wrist] != 105:
                task = "shelf"
            else:
                continue
            hits = empty_then_open(jaw[mask], fps)
            eyes[task].append((i, n, hits, retry, row[wrist], row[offset]))
    assert sorted(r[0] for r in out) == sorted(selected)
    save("armnet", "episode task policy frames closures candidate close_frames", sorted(out))
    assert len(eyes["basket"]) == 100 and len(eyes["shelf"]) == 59
    for task, batch in eyes.items():
        report_eye_drops(task, batch, fps)
    for task in sorted({r[1] for r in out}) + ["total"]:
        group = [r for r in out if task == "total" or r[1] == task]
        print(
            task,
            len(group),
            "no closure",
            sum(r[4] == 0 for r in group),
            "flagged",
            sum(r[5] for r in group),
            "frames",
            sum(r[3] for r in group),
        )


def trial() -> None:
    run, _ = load_lerobot_dataset(BOLT, "bolt", "test")
    table = pq.read_table(BOLT / "data/chunk-000/file-000.parquet")
    assert len(run.episodes) == 150 and all(e.fps == 30 for e in run.episodes)
    tags = json.loads((OUT / "wrist-review.json").read_text(encoding="utf8"))
    vis, unsure = set(tags["visible"]), set(tags["uncertain"])
    data: list[tuple[int, bool, int, int, bool, str, int, int, str, str]] = []
    for ep in run.episodes:
        i = ep.episode_index
        assert ep.success is not None
        if i < 50:
            continue
        t = table.filter(pa.compute.equal(table["episode_index"], i))
        n = len(t)
        assert t["frame_index"].to_pylist() == list(range(n)) and n == ep.num_steps
        g = np.stack(t["observation.state"].to_numpy())[:, 5]
        c, retry = grasp_events(g, 30)
        spans = runs(t["complementary_info.is_intervention"].to_numpy())
        visual = (
            ("unclear" if i in unsure else "yes" if i in vis else "not_seen")
            if i >= 100 and ep.success
            else ""
        )
        data.append(
            (
                i,
                ep.success,
                n,
                width(spans),
                retry,
                visual,
                width(clips(spans, n, 30, True)),
                width(clips(spans, n, 30, False)),
                " ".join(map(str, c)),
                " ".join(f"{a}-{b}" for a, b in spans),
            )
        )
    save(
        "bolt",
        "episode success frames human_frames candidate video_review onset_window_frames full_window_frames close_frames intervention_ranges_exclusive",
        data,
    )
    for subset in [data[:50], data[50:], data]:
        ok = [r for r in subset if r[1]]
        print(
            "Bolt",
            subset[0][0],
            len(ok),
            "assisted",
            sum(r[3] > 0 for r in ok),
            "no takeover",
            sum(r[3] == 0 for r in ok),
            "s incl. all, human, onset, full:",
            [round(sum(int(r[j]) for r in ok) / 30, 2) for j in (2, 3, 6, 7)],
        )
    test = [r for r in data[50:] if r[1]]
    assert sorted(r[0] for r in test) == sorted(
        tags["visible"] + tags["uncertain"] + tags["not_observed"]
    )
    k = sum(r[4] for r in test)
    for label, q in [
        ("gripper", [r for r in test if r[4]]),
        ("duration", sorted(test, key=lambda r: -r[2])[:k]),
    ]:
        print(
            label,
            [r[0] for r in q],
            "takeovers",
            sum(r[3] > 0 for r in q),
            Counter(r[5] for r in q),
        )
    print("confusion", Counter((r[4], r[5]) for r in test))
    all_flags = table["complementary_info.is_intervention"].to_numpy() > 0
    zero = np.all(np.stack(table["complementary_info.policy_action"].to_numpy()) == 0, axis=1)
    print(
        "zero policy output on interventions",
        int((all_flags & zero).sum()),
        "/",
        int(all_flags.sum()),
    )


def pot() -> None:
    t = pq.read_table(
        POT / "data/chunk-000/file-000.parquet",
        columns=["episode_index", "observation.state", "frame_index"],
    )
    events = []
    for i in range(85):
        batch = t.filter(pa.compute.equal(t["episode_index"], i))
        assert batch["frame_index"].to_pylist() == list(range(1500))
        states = np.stack(batch["observation.state"].to_numpy())
        for hand, col in [("left", 6), ("right", 13)]:
            g = states[:, col]
            for a, b in pairwise(closures(g, 0.75, 0.50, 10)):
                if (
                    b + 15 <= len(g)
                    and 40 <= b - a <= 300
                    and g[a : a + 20].min() <= 0.12
                    and np.all((g[b + 5 : b + 15] >= 0.2) & (g[b + 5 : b + 15] <= 0.5))
                ):
                    diff = (states[a] - states[b]).reshape(2, 7)[:, :6]
                    events.append(
                        (i, hand, a, b, a / 50, b / 50, round(float(np.linalg.norm(diff)), 4))
                    )
    events.sort(key=lambda row: row[-1])
    save("pot", "episode hand first_frame second_frame first_s second_s joint_distance", events)
    print("Pot", len(set(row[0] for row in events)), events[:4])


def correction_data() -> None:
    totals: Counter[str] = Counter()
    report = []
    windows: list[tuple[str, int, int, int]] = []
    for meta in sorted(HIL.glob("*/meta/episodes.jsonl")):
        task = meta.parent.parent.name
        rows = [json.loads(line) for line in meta.read_text(encoding="utf8").splitlines()]
        fps = json.loads((meta.parent / "info.json").read_text(encoding="utf8"))["fps"]
        assert fps == 15
        c: Counter[str] = Counter()
        for i, r in enumerate(rows):
            assert r["episode_index"] == i
            spans = [(s["start_frame"], s["end_frame"] + 1) for s in r["intervention_ranges"]]
            n = r["length"]
            assert (
                len(spans) == r["intervention_segments"]
                and width(spans) == r["intervention_frames"]
            )
            assert bool(spans) == r["has_intervention"]
            if i in (0, len(rows) // 2, len(rows) - 1):
                data = pq.read_table(meta.parent.parent / f"data/chunk-000/episode_{i:06d}.parquet")
                assert len(data) == n and data["frame_index"].to_pylist() == list(range(n))
                assert runs(data["intervention"].to_numpy()) == spans
                assert set(data["control_source"].to_pylist()) <= {"policy", "intervention"}
                assert runs(data["control_source"].to_numpy() == "intervention") == spans
                c["verified"] += 1
            review = clips(spans, n, fps, False)
            windows.extend((task, i, a, b) for a, b in review)
            c.update(
                dict(
                    episodes=1,
                    with_human=int(bool(spans)),
                    events=len(spans),
                    frames=n,
                    human=width(spans),
                    full=width(review),
                    short=width(clips(spans, n, fps, True)),
                    returned=sum(
                        next_start - b >= fps * 2
                        for (_, b), next_start in zip(
                            spans, [a for a, _ in spans[1:]] + [n], strict=True
                        )
                    )
                    if spans
                    else 0,
                    at_end=int(bool(spans) and spans[-1][1] == n),
                )
            )
        totals += c
        report.append((task, c))
    assert len(report) == 9
    fields = "episodes with_human events returned at_end frames human full short verified"
    save(
        "corrections",
        "task " + fields,
        ((task, *(c[k] for k in fields.split())) for task, c in report + [("total", totals)]),
    )
    # Keep the full review queue local, outside the repository's published data.
    with (LAB / "review-windows.csv").open("w", encoding="utf8", newline="") as f:
        output = csv.writer(f)
        output.writerow(("task", "episode", "start", "end_exclusive"))
        output.writerows(windows)
    print("review windows", len(windows), "frames at 15fps", dict(totals))


def lineage() -> None:
    rows = json.loads((HAND / "meta/merge_manifest.json").read_text(encoding="utf8"))["episodes"]
    cols = [
        "source",
        "episode_index",
        "source_frame_index",
        "success",
        "intervention",
        "observation.state",
        "action",
    ]
    t = pa.concat_tables(
        [pq.read_table(f, columns=cols) for f in sorted((HAND / "data").rglob("*.parquet"))]
    )
    ep = t["episode_index"].to_numpy()
    starts = np.flatnonzero(np.r_[True, ep[1:] != ep[:-1]])
    ends = np.r_[starts[1:], len(ep)]
    assert np.array_equal(ep[starts], np.arange(len(rows)))
    flags = np.maximum.reduceat(t["intervention"].to_numpy(), starts)
    ok = np.maximum.reduceat(t["success"].to_numpy(), starts)
    assert np.array_equal(ok, np.minimum.reduceat(t["success"].to_numpy(), starts))
    src = t["source"].to_numpy()[starts]
    print(
        "HIL full (success,takeover)",
        Counter(zip(ok[src == 1].tolist(), flags[src == 1].tolist(), strict=True)),
    )
    sf = t["source_frame_index"].to_numpy()
    signals = [t[k].combine_chunks().flatten().to_numpy().reshape(len(ep), -1) for k in cols[-2:]]
    inferred = exact_parents(signals[0], signals[1], starts)
    parent_map = {
        (r["source_repo"], r["source_revision"], r["source_episode"]): r["episode_index"]
        for r in rows
        if r["type"] == "hil_full"
    }
    parent = np.arange(len(rows))
    matches = []
    for i, r in enumerate(rows):
        assert r["episode_index"] == i
        if r["type"] != "hil_chunk":
            continue
        chunk = r["chunk"]
        p = parent_map[chunk["source_repo"], chunk["source_revision"], chunk["source_episode"]]
        parent[i] = p
        child_slice = slice(starts[i], ends[i])
        indices = sf[child_slice] + starts[p]
        assert indices.min() >= starts[p] and indices.max() < ends[p]
        same = all(np.array_equal(v[child_slice], v[indices]) for v in signals)
        matches.append((i, p, r["copy"], sf[starts[i]], sf[ends[i] - 1], same, inferred[i]))
    save(
        "lineage",
        "episode parent copy from_frame last_frame same_states_and_actions inferred_parent",
        matches,
    )
    print(
        "chunks",
        len(matches),
        "verified",
        sum(r[-2] for r in matches),
        "reconstructed",
        sum(r[1] == r[-1] for r in matches),
        "extra links",
        np.count_nonzero((src != 2) & (inferred != np.arange(len(rows)))),
        "parents",
        len({r[1] for r in matches}),
    )
    split_audit(parent, inferred)


def coffee() -> None:
    """Join retries across intervening steps, without treating all repeated instructions as failures."""
    root = LAB / "so101_coffee_rollouts"
    with (root / "episode_labels.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    data = pq.read_table(
        root / "data/chunk-000/file-000.parquet", columns=["episode_index", "frame_index"]
    )
    counts = np.bincount(data["episode_index"].to_numpy())
    assert np.array_equal(np.flatnonzero(counts), np.arange(len(rows))) and len(rows) == 184
    groups: dict[tuple[str, str, str], list[int]] = {}
    for i, row in enumerate(rows):
        assert i == int(row["episode_index"]) and row["outcome"] in {"success", "fail", "unstable"}
        groups.setdefault((row["run"], row["cycle"], row["step_index"]), []).append(i)
    assert len(groups) == 150
    out = []
    for (run, cycle, step), ids in groups.items():
        seq = [rows[i]["outcome"] for i in ids]
        failed = "fail" in seq[:-1]
        success = seq[-1] == "success"
        out.append(
            (
                run,
                cycle,
                int(step),
                " ".join(map(str, ids)),
                " ".join(seq),
                seq[0] == "success",
                success,
                failed and success,
                failed and success and ids[-1] != ids[-2] + 1,
                int(counts[ids].sum()),
            )
        )
    save(
        "coffee",
        "run cycle step episodes labels first_success final_success recovered nonadjacent_recovery frames",
        out,
    )
    for label, slice_rows in [("ALL", out), ("right button", [r for r in out if r[2] == 6])]:
        print(
            "coffee",
            label,
            len(slice_rows),
            "first,final,recovered,nonadjacent,frames",
            [sum(int(r[k]) for r in slice_rows) for k in range(5, 10)],
        )
    print("Runs with failures", len({r["run"] for r in rows if r["outcome"] == "fail"}))


def button() -> None:
    """One fixed camera, two indicator regions. Calibrated on episodes 42-45 only."""
    root = LAB / "so101_coffee_rollouts"
    prefix = "videos/observation.images.front/"
    meta = pq.read_table(root / "meta/episodes/chunk-000/file-000.parquet")
    with (root / "episode_labels.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    results = []
    for i, row in enumerate(rows):
        step = int(row["step_index"])
        if step not in (3, 6):
            continue
        assert int(row["episode_index"]) == i == meta["episode_index"][i].as_py()
        first = meta[prefix + "from_timestamp"][i].as_py()
        idx = meta[prefix + "file_index"][i].as_py()
        n = meta["length"][i].as_py()
        x = 370 if step == 6 else 20
        counts = []
        bright = []
        with av.open(str(root / prefix / "chunk-000" / f"file-{idx:03d}.mp4")) as video:
            st = video.streams.video[0]
            video.seek(int(first / st.time_base), stream=st)
            for pix in video.decode(st):
                frame = round((float(pix.time) - first) * 30)
                if frame >= n:
                    break
                if frame < 0 or frame % 5:
                    continue
                rgb = pix.to_ndarray(format="rgb24")
                region = rgb[14:96, x : x + 140].astype(np.int16)
                # Exploratory after checking episode 4. Do not mix with the original holdout.
                bright.append(int((rgb[35:125, x - 20 : x + 146].mean(axis=2) > 235).sum()))
                red, green, blue = region.transpose(2, 0, 1)
                counts.append(int(((red > 100) & (red - green > 25) & (red - blue > 20)).sum()))
        assert len(counts) == (n + 4) // 5
        active = [a * 5 for a, b in runs(np.array(counts) > 300) if b - a >= 3]
        lit = counts[0] <= 300 and bool(active)
        white = [a * 5 for a, b in runs(np.array(bright) - bright[0] > 500) if b - a >= 3]
        label = row["outcome"]
        results.append(
            (
                i,
                step,
                42 <= i <= 45,
                lit,
                label,
                lit == (label != "fail"),
                counts[0],
                max(counts),
                active[0] if active else "",
                white[0] if white else "",
                bool(white) == (label != "fail"),
            )
        )
    save(
        "buttons",
        "episode step calibration lit outcome agrees start_red peak_red light_frame exploratory_bright_frame exploratory_agrees",
        results,
    )
    print("Brightness (post hoc)", Counter((r[1], r[-1]) for r in results))
    print(
        "Button holdout",
        (Counter((r[1], r[3], r[4]) for r in results if not r[2])),
        [r[0] for r in results if not r[5]],
    )


def split_audit(parent: np.ndarray, inferred: np.ndarray) -> None:
    # Counterfactual splits. Use the published source links to check each split independently.
    def split(v: np.ndarray, seed: int) -> np.ndarray:
        ids = np.random.default_rng(seed).permutation(np.unique(v))
        return np.isin(v, ids[: round(0.2 * len(ids))])

    seed = 20261215
    count = round(0.2 * len(parent))
    rows = []
    for s in range(seed, seed + 50):
        rand = np.zeros(len(parent), dtype=bool)
        rand[np.random.default_rng(s).permutation(len(parent))[-count:]] = True
        for label, mask in [
            ("random", rand),
            ("by_signal", split(inferred, s)),
            ("by_source", split(parent, s)),
        ]:
            over = np.isin(parent[mask], parent[~mask])
            predicted = np.isin(inferred[mask], inferred[~mask])
            rows.append(
                (
                    s,
                    label,
                    int(mask.sum()),
                    int(over.sum()),
                    int(predicted.sum()),
                    int((predicted & ~over).sum()),
                )
            )
    save("splits", "seed method test_rows shared_source detected extra", rows)
    for m in ("random", "by_signal", "by_source"):
        x = [r for r in rows if r[1] == m]
        print(
            m,
            x[0],
            "shared min/median/max",
            np.percentile([r[3] for r in x], [0, 50, 100]),
            "sum shared/test",
            sum(r[3] for r in x),
            sum(r[2] for r in x),
        )


if __name__ == "__main__":
    trial()
    armnet()
    pot()
    correction_data()
    lineage()
    coffee()
    button()
