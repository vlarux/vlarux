import csv
import json
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from typer.testing import CliRunner

from vlarux.acceptance.commands import export_review, export_verdict, read
from vlarux.acceptance.engine import decide, followup, screen
from vlarux.acceptance.lerobot import Selection, from_lerobot
from vlarux.acceptance.lineage import Origins, audit_sources, exact_parents
from vlarux.acceptance.models import (
    Ballot,
    Batch,
    Judgment,
    Panel,
    Protocol,
    Report,
    Transfer,
    Trial,
    Verdict,
    digest,
)
from vlarux.acceptance.signals import Grip, retry_events
from vlarux.cli import app

PROFILE = Grip(closed=4, opened=8)
RULES = Protocol(
    station="SO101", task="basket", procedure="Take one box", mode="signals", grip=PROFILE
)
CLEAN = [12.0] * 20 + [6.0] * 15 + [14.0] * 12 + [2.0] * 10
RETRY = [12.0] * 20 + [2.0] * 6 + [11.0] * 6 + [6.0] * 15 + [12.0] * 7


def trial(i: int, values: list[float] = CLEAN, condition: str = "left") -> Trial:
    return Trial(
        uid=str(i),
        source=f"raw/{i}",
        condition=condition,
        success=True,
        fps=20,
        frames=len(values),
        gripper=values,
    )


def batch(*items: Trial, protocol: Protocol = RULES, name: str = "A") -> Batch:
    return Batch(
        format="vlarux.batch/1", batch=name, version="v1", protocol=protocol, trials=list(items)
    )


def votes(report: Report) -> list[Ballot]:
    return [
        Ballot(
            report_sha256=digest(report),
            reviewer=name,
            votes={r.uid: Judgment(result="clear", note="viewed") for r in report.records},
        )
        for name in ["A", "B"]
    ]


def clear(b: Batch) -> Verdict:
    r = screen(b)
    return decide(r, votes(r), "C", {})


def test_screen_finds_short_recovery_and_keeps_audit() -> None:
    data = batch(trial(1, RETRY), *[trial(i, [12.0] * 60 + CLEAN) for i in range(2, 9)])
    report = screen(data)
    r = report.records[0]
    assert r.uid == "1" and r.events == [20] and r.duration_rank == 8 and r.signal_rank == 1
    assert sum(r.lane == "audit" for r in report.records) >= 1
    assert all(
        r.lane != "remaining" for r in report.records if min(r.signal_rank, r.duration_rank) <= 2
    )
    assert sum(r.lane == "priority" for r in report.records) == 2
    assert digest(report) == digest(screen(data))
    assert retry_events([10.0] * 5 + [1.0] * 30 + [10.0] * 6, 20, PROFILE) == []
    assert retry_events(CLEAN, 20, PROFILE) == []


def test_rebuild_from_serialized_batch_matches_report_and_embedded_data(tmp_path: Path) -> None:
    direct = batch(trial(1, RETRY))
    from_json = Batch.model_validate_json(direct.model_dump_json())
    export_review(screen(direct), tmp_path / "direct")
    export_review(screen(from_json), tmp_path / "rerun")
    for name in ("report.json", "review.html", "queue.csv"):
        assert (tmp_path / "direct" / name).read_bytes() == (tmp_path / "rerun" / name).read_bytes()


@pytest.mark.parametrize(
    "key,value",
    [
        ("frames", 10),
        ("gripper", [float("nan")] * 57),
        ("fps", 0),
        ("success", "false"),
        ("control", [0] * 57),
        ("uid", "  "),
    ],
)
def test_reject_bad_telemetry(key: str, value: object) -> None:
    record = trial(1).model_dump()
    record[key] = value
    with pytest.raises(ValueError):
        Trial.model_validate(record)


def test_unknown_never_silently_passes_and_hard_failures_survive_owner() -> None:
    examples = [trial(i) for i in range(8)]
    for t in examples:
        t.control = [False] * t.frames
    examples[0].success = None
    examples[1].success = False
    examples[2].control = None
    examples[3].control = [True] * examples[3].frames
    examples[4].attempts = 2
    examples[5].gripper = None
    examples[6].gripper = [0.0] * examples[6].frames
    b = batch(*examples, protocol=RULES.model_copy(update={"require_autonomy": True}))
    v = clear(b)
    assert list(v.results[str(i)] for i in range(8)) == [
        "unresolved",
        "retest",
        "unresolved",
        "retest",
        "retest",
        "unresolved",
        "unresolved",
        "checked",
    ]
    assert next(r for r in v.report.records if r.uid == "3").interventions == [[0, 57]]


def test_origin_integrity_and_identical_inputs() -> None:
    x, y, z = trial(1, list(range(40))), trial(2, list(range(40))), trial(3)
    y.source = x.source
    b = batch(x, y, z)
    b.training_sources = ["raw/3"]
    assert set(clear(b).results.values()) == {"unresolved"}
    assert {"duplicate_trace", "duplicate_source"} <= set(
        next(r for r in screen(b).records if r.uid == "1").findings
    )
    with pytest.raises(ValueError):
        batch(x, x)
    with pytest.raises(ValueError):
        batch(x, protocol=RULES.model_copy(update={"require_origin": True}))


def test_independent_review_and_owner_ruling() -> None:
    report = screen(batch(trial(1, RETRY)))
    a, b = votes(report)
    b.votes["1"] = Judgment(result="retry", note="empty")
    for group in [
        [a],
        [a, a],
        [a, b],
        [a, b.model_copy(update={"votes": {}})],
        [a, b.model_copy(update={"report_sha256": "bad"})],
    ]:
        with pytest.raises(ValueError):
            decide(report, group, "owner", {})
    ruling = {"1": Judgment(result="retry", note="verified at 1 second")}
    with pytest.raises(ValueError):
        decide(report, [a, b], "a", ruling)
    assert decide(report, [a, b], "owner", ruling).results == {"1": "retest"}
    assert (
        decide(
            report, [a, b], "owner", {"1": Judgment(result="uncertain", note="blocked")}
        ).results["1"]
        == "unresolved"
    )


def test_followup_requires_new_evidence_and_unchanged_protocol() -> None:
    original = trial(1)
    original.success = False
    first = clear(batch(original))
    with pytest.raises(ValueError):
        followup(first, first)
    with pytest.raises(ValueError):
        followup(
            first,
            clear(batch(trial(2), name="B", protocol=RULES.model_copy(update={"limit_s": 1.0}))),
        )
    assert followup(first, clear(batch(trial(1), name="B")))[0]["status"] == "incomplete"
    assert (
        followup(first, clear(batch(trial(2, condition="right"), name="B")))[0]["status"]
        == "missing"
    )
    second = trial(2)
    second.success = False
    assert followup(first, clear(batch(second, name="B")))[0]["status"] == "failed_again"
    final = clear(batch(trial(2), name="C"))
    assert followup(first, final)[0]["status"] == "checked_this_round"
    final.results["2"] = "retest"
    with pytest.raises(ValueError):
        followup(first, final)


def test_cli_roundtrip_and_html_injection(tmp_path: Path) -> None:
    runner = CliRunner()

    def run(*args: str) -> int:
        result = runner.invoke(app, list(args))
        assert not result.exception or isinstance(result.exception, SystemExit), result.exception
        return result.exit_code

    for i in (1, 2):
        t = trial(i)
        t.success = i == 2
        t.condition = "</script><script>alert(1)</script>"
        source = tmp_path / f"batch{i}.json"
        data = batch(t, name=str(i))
        source.write_text(data.model_dump_json(), encoding="utf8")
        dest = tmp_path / str(i)
        assert run("screen", str(source), "-o", str(dest)) == 0
        assert run("screen", str(source), "-o", str(dest)) != 0
        assert t.condition not in (dest / "review.html").read_text(encoding="utf8")
        report = read(dest / "report.json", Report)
        team = Panel(owner="C", rulings={}, reviewers=votes(report))
        panel = dest / "panel.json"
        panel.write_text(team.model_dump_json(), encoding="utf8")
        assert run("decide", str(dest / "report.json"), str(panel), "-o", str(dest / "final")) == 0
    out = tmp_path / "tracking"
    assert (
        run(
            "retest",
            str(tmp_path / "1/final/decision.json"),
            str(tmp_path / "2/final/decision.json"),
            "-o",
            str(out),
            "--check",
        )
        == 0
    )
    assert (
        json.loads((out / "followup.json").read_text(encoding="utf8"))["conditions"][0]["checked"]
        == 1
    )
    with (out / "pending.csv").open(encoding="utf-8-sig", newline="") as f:
        assert not list(csv.DictReader(f))
    bad = tmp_path / "bad.json"
    bad.write_text('{"batch":"a","batch":"b"}')
    with pytest.raises(ValueError, match="duplicate"):
        read(bad, Batch)


def test_exact_match_preserves_trailing_bytes_and_normalizes_signed_zero() -> None:
    original = np.arange(40, dtype=np.float32)[:, None]
    samples = np.vstack([original, original[4:36], original[4:36]])
    actions = np.zeros_like(samples)
    actions[40] = -0.0
    actions[72] = np.nextafter(np.float32(0), np.float32(1))
    assert exact_parents(samples, actions, np.array([0, 40, 72])).tolist() == [0, 0, 2]


def test_lerobot_lineage_protects_acceptance_and_checks_metadata(tmp_path: Path) -> None:
    meta = tmp_path / "meta/episodes"
    data = tmp_path / "data/chunk-000"
    for folder in (meta, data):
        folder.mkdir(parents=True)
    info = {"fps": 20, "features": {"observation.state": {"names": ["joint", "gripper.pos"]}}}
    (tmp_path / "meta/info.json").write_text(json.dumps(info))
    # The middle 35 frames of training trial 0 were re-exported under a new ID.
    indices = [*range(len(CLEAN)), *range(5, 40)]
    length = len(indices)
    vectors = pa.list_(pa.float32(), 2)
    table = pa.table(
        {
            "episode_index": [0] * len(CLEAN) + [1] * 35,
            "frame_index": [*range(len(CLEAN)), *range(35)],
            "observation.state": pa.array([[i, CLEAN[i]] for i in indices], type=vectors),
            "action": pa.array([[i, -i] for i in indices], type=vectors),
            "intervention": [False] * (length - 1) + [True],
        }
    )
    path = data / "file-000.parquet"
    pq.write_table(table, path)
    key = "videos/observation.images.front/"
    row = {
        "episode_index": 1,
        "tasks": ["pick"],
        "data/chunk_index": 0,
        "data/file_index": 0,
        "length": 35,
        "success_class": "successful",
        key + "file_index": 5,
        key + "chunk_index": 0,
        key + "from_timestamp": 12.25,
    }
    pq.write_table(pa.Table.from_pylist([row]), meta / "file.parquet")
    selection = Selection(
        batch="new",
        version="v2",
        protocol=RULES.model_copy(update={"require_origin": True}),
        condition="left",
        episodes=[1],
        task_name="pick",
        source_namespace="rig",
    )
    with pytest.raises(ValueError, match="origins"):
        from_lerobot(tmp_path, selection)
    selection_path = tmp_path / "input.json"
    selection_path.write_text(selection.model_dump_json())
    manifest = tmp_path / "sources.json"
    out = tmp_path / "queue"
    runner = CliRunner()
    result = runner.invoke(
        app,
        [
            "lineage",
            str(tmp_path),
            "--namespace",
            "rig",
            "--fps",
            "20",
            "--training",
            "0",
            "-o",
            str(manifest),
        ],
    )
    assert result.exit_code == 0, result.output
    origins = read(manifest, Origins)
    assert origins.training_sources == ["rig/0"]
    result = runner.invoke(
        app,
        [
            "screen",
            str(selection_path),
            "--lerobot",
            str(tmp_path),
            "--origins",
            str(manifest),
            "-o",
            str(out),
        ],
    )
    assert result.exit_code == 0, result.output
    report = read(out / "report.json", Report)
    (r,) = report.records
    assert r.source == "rig/0" and r.interventions == [[34, 35]] and r.offset_s == 12.25
    assert r.success and r.lane == "required" and "training_overlap" in r.findings
    assert decide(report, votes(report), "lead", {}).results == {"1": "unresolved"}
    with pytest.raises(ValueError, match="task mismatch"):
        from_lerobot(tmp_path, selection.model_copy(update={"task_name": "other"}), origins)
    pq.write_table(table.slice(0, length - 1), path)
    with pytest.raises(ValueError, match="incomplete"):
        from_lerobot(tmp_path, selection, origins)
    with pytest.raises(ValueError, match="missing source"):
        audit_sources(tmp_path, "rig", [10], 20)


def test_full_retest_queue_preserves_protocol_and_comparison(tmp_path: Path) -> None:
    source = tmp_path / "batch.json"
    data = batch(*(trial(i) for i in range(10)), name="new")
    source.write_text(data.model_dump_json(), encoding="utf8")
    sample = screen(data)
    extra = {r.uid for r in sample.records if r.lane == "remaining"}
    assert extra
    dest = tmp_path / "review"
    outcome = CliRunner().invoke(app, ["screen", str(source), "--review-all", "-o", str(dest)])
    assert outcome.exit_code == 0, outcome.output
    full = read(dest / "report.json", Report)
    assert digest(full) != digest(sample)
    assert all(r.lane != "remaining" for r in full.records)
    assert full.protocol == sample.protocol
    assert full.input_sha256 == sample.input_sha256
    for x, y in zip(sample.records, full.records, strict=True):
        assert y == (x.model_copy(update={"lane": "audit"}) if x.uid in extra else x)
    ballots = votes(full)
    with pytest.raises(ValueError, match="wrong report hash"):
        decide(full, votes(sample), "lead", {})
    for ballot in ballots:
        for uid in extra:
            del ballot.votes[uid]
    with pytest.raises(ValueError, match="missing reviews"):
        decide(full, ballots, "lead", {})
    first = trial(20)
    first.success = False
    final = decide(full, votes(full), "lead", {})
    assert followup(clear(batch(first)), final)[0]["status"] == "checked_this_round"
    export_verdict(final, dest / "all")
    export_verdict(clear(data), dest / "sample")
    assert (dest / "all/benchmark.csv").read_bytes() == (dest / "sample/benchmark.csv").read_bytes()


def test_followup_explains_incomplete_retests_and_new_issues(tmp_path: Path) -> None:
    first = trial(1)
    first.attempts = 2
    before = clear(batch(first))
    current = [trial(i) for i in range(1, 11)]
    current[1].attempts = 2
    current[2].source = None
    current[3].success = None
    current[4].condition = "right"
    current[4].success = False
    report = screen(batch(*current, name="again"))
    team = votes(report)
    for b in team:
        b.votes = {r.uid: b.votes[r.uid] for r in report.records if r.lane != "remaining"}
    after = decide(report, team, "lead", {})
    pending = {r.uid for r in report.records if r.lane == "remaining"}
    assert pending
    paths = [tmp_path / "before.json", tmp_path / "after.json"]
    for path, v in zip(paths, [before, after], strict=True):
        path.write_text(v.model_dump_json(), encoding="utf8")
    out = tmp_path / "result"
    outcome = CliRunner().invoke(app, ["retest", *map(str, paths), "-o", str(out), "--check"])
    assert outcome.exit_code == 1
    with (out / "followup.csv").open(encoding="utf-8-sig", newline="") as f:
        (row,) = csv.DictReader(f)
    assert row["status"] == "failed_again" and row["excluded"] == "2"
    assert row["repeat_logged"] == "retry_logged" and row["repeat_issues"] == ""
    with (out / "pending.csv").open(encoding="utf-8-sig", newline="") as f:
        blocked = {x["id"]: x for x in csv.DictReader(f)}
    assert set(blocked) == pending | {"1", "2", "3", "4", "5"}
    assert blocked["1"]["excluded_by"] == "prior_source"
    assert blocked["3"]["excluded_by"] == "source_missing"
    assert blocked["2"]["result"] == "retest"
    assert blocked["4"]["result"] == "unresolved"
    assert blocked["5"]["condition"] == "right" and blocked["5"]["findings"] == "failed"
    assert all(blocked[uid]["result"] == "not_reviewed" for uid in pending)


def test_no_relabelling_same_motion_or_substituting_unreviewed_trials(tmp_path: Path) -> None:
    motion = [float(i) for i in range(25)] + RETRY
    t = trial(1, motion)
    t.success = False
    first = clear(batch(t))
    other = clear(batch(trial(99, motion), name="B"))
    assert followup(first, other)[0]["excluded"] == 1
    paths = [tmp_path / "before.json", tmp_path / "after.json"]
    for path, v in zip(paths, [first, other], strict=True):
        path.write_text(v.model_dump_json())
    outcome = CliRunner().invoke(
        app, ["retest", *map(str, paths), "-o", str(tmp_path / "tracking"), "--check"]
    )
    assert outcome.exit_code == 1
    assert (tmp_path / "tracking" / "followup.csv").is_file()
    with (tmp_path / "tracking/pending.csv").open(encoding="utf-8-sig", newline="") as f:
        (excluded,) = csv.DictReader(f)
    assert excluded["id"] == "99" and excluded["excluded_by"] == "prior_trace"
    assert excluded["result"] == "checked"
    report = screen(batch(*(trial(i) for i in range(10)), name="C"))
    group = votes(report)
    for b in group:
        b.votes = {r.uid: b.votes[r.uid] for r in report.records if r.lane != "remaining"}
    partial = decide(report, group, "owner", {})
    assert "not_reviewed" in partial.results.values()
    assert followup(first, partial)[0]["status"] == "incomplete"


def test_tracked_reviews_cannot_mistake_no_retry_for_a_clean_transfer(tmp_path: Path) -> None:

    report = screen(batch(trial(1)))
    report.format = "vlarux.review/2"
    a, b = votes(report)
    with pytest.raises(ValueError, match="transport"):
        decide(report, [a, b], "lead", {})
    lost = Transfer(state="drop", frame=20)
    for ballot in (a, b):
        ballot.votes["1"].transfer = lost
    v = decide(report, [a, b], "lead", {})
    assert v.results == {"1": "retest"}
    export_verdict(v, tmp_path / "result")
    line = (tmp_path / "result/decisions.csv").read_text(encoding="utf-8-sig").splitlines()[1]
    assert "clear," in line and "drop,20,1.000" in line
    b.votes["1"].transfer = Transfer(state="held")
    with pytest.raises(ValueError, match="Owner ruling"):
        decide(report, [a, b], "lead", {})
    with pytest.raises(ValueError, match="transport"):
        decide(report, [a, b], "lead", {"1": Judgment(result="clear", note="ignored")})
    uncertain = Judgment(result="clear", transfer=Transfer(state="unclear"), note="occluded")
    assert decide(report, [a, b], "lead", {"1": uncertain}).results["1"] == "unresolved"
    b.votes["1"].transfer = Transfer(state="drop", frame=22)
    with pytest.raises(ValueError, match="Owner ruling"):
        decide(report, [a, b], "lead", {})
    assert decide(report, [a, b], "lead", a.votes).results["1"] == "retest"
    b.votes["1"].transfer = Transfer(state="drop", frame=len(CLEAN))
    with pytest.raises(ValueError, match="frame"):
        decide(report, [a, b], "lead", a.votes)


def test_transfer_followup_requires_same_review_and_distinguishes_recurrence() -> None:
    def assessed(i: int, t: Transfer) -> Verdict:
        report = screen(batch(trial(i), name=f"run-{i}"))
        report.format = "vlarux.review/2"
        group = votes(report)
        for ballot in group:
            ballot.votes[str(i)].transfer = t
        return decide(report, group, "lead", {})

    dropped = Transfer(state="drop", frame=22)
    first = assessed(1, dropped)
    with pytest.raises(ValueError, match="review"):
        followup(first, clear(batch(trial(2), name="run-2")))
    again = followup(first, assessed(2, dropped))[0]
    assert again["status"] == "failed_again"
    assert again["repeat_issues"] == "drop"
    other = followup(first, assessed(3, Transfer(state="miss", frame=32)))[0]
    assert other["status"] == "failed_again"
    assert other["repeat_issues"] == "" and other["next_issues"] == "miss"
    assert followup(first, assessed(4, Transfer(state="held")))[0]["status"] == "checked_this_round"


def test_transport_frames_and_legacy_decisions() -> None:
    for invalid in (
        {"state": "held", "frame": 1},
        {"state": "drop"},
        {"state": "miss", "frame": -1},
        {"state": "drop", "frame": 1.5},
        {"state": "unclear", "frame": 0},
    ):
        with pytest.raises(ValueError):
            Transfer.model_validate(invalid)
    legacy = Judgment(note="inspected", result="clear")
    assert legacy.model_dump() == {"note": "inspected", "result": "clear"}
    old = screen(batch(trial(1)))
    group = votes(old)
    group[0].votes["1"].transfer = Transfer(state="miss", frame=1)
    with pytest.raises(ValueError, match="transport"):
        decide(old, group, "lead", {})


def comparable_report() -> Report:
    # The longest "success" was known to need a second attempt before the ranking.
    logged = trial(0, [12.0] * 140 + CLEAN)
    logged.attempts = 2
    rules = RULES.model_copy(update={"audit": 0})
    data = batch(logged, *[trial(i, [12.0] * (8 * i) + CLEAN) for i in range(1, 5)], protocol=rules)
    r = screen(data, scores={"0": 100, "1": 90, "2": 60, "3": 20, "4": 10})
    r.format = "vlarux.review/2"
    return r


def compared_votes(r: Report) -> list[Ballot]:
    group = votes(r)
    for b in group:
        for uid, v in b.votes.items():
            if uid in {"0", "1", "3"}:
                v.result = "retry"
            v.transfer = Transfer(state="drop", frame=20) if uid == "4" else Transfer(state="held")
    return group


def csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def test_even_comparison_excludes_known_exceptions_and_audits_both_queues(tmp_path: Path) -> None:
    r = comparable_report()
    assert {x.uid: x.lane for x in r.records} == {
        "0": "required",
        "1": "priority",
        "2": "remaining",
        "3": "remaining",
        "4": "audit",
    }
    b = compared_votes(r)
    v = decide(r, b, "lead", {})
    export_verdict(v, tmp_path / "case")
    (retry,) = csv_rows(tmp_path / "case/benchmark.csv")
    (transfer,) = csv_rows(tmp_path / "case/transport_benchmark.csv")
    assert (retry["budget"], retry["eligible_successes"], retry["required_successes"]) == (
        "1",
        "4",
        "1",
    )
    assert (retry["signal_hits"], retry["duration_hits"], retry["winner"]) == ("1", "0", "signals")
    assert (transfer["signal_hits"], transfer["duration_hits"], transfer["winner"]) == (
        "0",
        "1",
        "duration",
    )
    assert (retry["shared_slots"], retry["outside_confirmed"], retry["outside_unclear"]) == (
        "0",
        "1",
        "0",
    )
    assert float(retry["signal_seconds"]) == 65 / 20 and float(retry["duration_seconds"]) == 89 / 20
    outcomes = csv_rows(tmp_path / "case/decisions.csv")
    assert {o["id"]: o["comparison"] for o in outcomes} == {
        "0": "excluded",
        "1": "signals",
        "2": "neither",
        "3": "neither",
        "4": "duration",
    }
    for ballot in b:
        ballot.votes.pop("2")
        ballot.votes.pop("3")
        ballot.votes["4"].transfer = Transfer(state="unclear")
    export_verdict(decide(r, b, "lead", {}), tmp_path / "partial")
    (retry,) = csv_rows(tmp_path / "partial/benchmark.csv")
    (transfer,) = csv_rows(tmp_path / "partial/transport_benchmark.csv")
    assert retry["outside_confirmed"] == "0" and retry["outside_unclear"] == "2"
    assert retry["winner"] == "signals"
    assert transfer["winner"] == "unverified" and transfer["unjudged_or_unclear"] == "1"


def test_logged_retries_cannot_be_sold_as_new_discoveries(tmp_path: Path) -> None:
    known = trial(8)
    known.attempts = 2
    report = screen(batch(known))
    b = votes(report)
    for ballot in b:
        ballot.votes["8"].result = "retry"
    export_verdict(decide(report, b, "lead", {}), tmp_path / "empty")
    (row,) = csv_rows(tmp_path / "empty/benchmark.csv")
    assert row["budget"] == row["signal_hits"] == row["duration_hits"] == "0"
    assert row["winner"] == "unverified" and row["required_successes"] == "1"
    assert not (tmp_path / "empty/transport_benchmark.csv").exists()


def test_tied_duration_cannot_make_a_convincing_winner(tmp_path: Path) -> None:
    r = screen(batch(*(trial(i) for i in range(1, 5))), scores={str(i): i for i in range(1, 5)})
    b = votes(r)
    for ballot in b:
        ballot.votes["4"].result = "retry"
    export_verdict(decide(r, b, "lead", {}), tmp_path / "tied")
    (row,) = csv_rows(tmp_path / "tied/benchmark.csv")
    assert (row["duration_min_hits"], row["duration_max_hits"]) == ("0", "1")
    assert row["winner"] == "unverified"


def test_local_lead_summary_distinguishes_outcomes_and_files(tmp_path: Path) -> None:
    r = comparable_report()
    ballots = compared_votes(r)
    panel = Panel(reviewers=ballots, owner="qa", rulings={})
    reports = tmp_path / "report.json"
    decisions = tmp_path / "panel.json"
    reports.write_text(r.model_dump_json(), encoding="utf8")
    decisions.write_text(panel.model_dump_json(), encoding="utf8")
    for lang in ["zh", "en", "wrong"]:
        out = tmp_path / lang
        result = CliRunner().invoke(
            app, ["decide", str(reports), str(decisions), "--lang", lang, "-o", str(out)]
        )
        if lang == "wrong":
            assert result.exit_code == 2 and not out.exists()
            continue
        assert result.exit_code == 0, result.output
        body = (out / "summary.txt").read_text(encoding="utf-8-sig")
        assert "retest.csv" in body and "3.25" in body and "4.45" in body
        assert "A" in body and "left" in body
        assert "4 / 5" not in body
        if lang == "zh":
            assert "两种方法各看 1 条" in body and "已列为必查的 1 条" in body
            assert "重试" in body and "抓空或掉落" in body
            assert "两边都没选中" in body
            assert "节省" not in body
        else:
            assert "Missed pickup or drop" in body and "Retry" in body
            assert "reviewer time" in body


def test_no_comparison_without_calibration_and_no_double_counting(tmp_path: Path) -> None:
    p = RULES.model_copy(update={"grip": None, "mode": "duration"})
    single = trial(1)
    single.attempts = 1
    v = clear(batch(single, protocol=p))
    export_verdict(v, tmp_path / "out", zh=True)
    text = (tmp_path / "out/summary.txt").read_text(encoding="utf-8-sig")
    assert "没有标定" in text and "各看" not in text and "抓空或掉落" not in text
    assert "需复测 0 条" in text
