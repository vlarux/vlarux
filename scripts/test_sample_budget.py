"""Reproduce the public queue counts. The basket study has a single set of AI labels."""

import json
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

import marking_study
import pytest

from vlarux.acceptance.adaptive import Profile
from vlarux.acceptance.benchmark import samples
from vlarux.acceptance.engine import decide, screen
from vlarux.acceptance.feedback import Evidence
from vlarux.acceptance.models import Ballot, Batch, Judgment, Report, digest
from vlarux.acceptance.tracking import Tracker

EXAMPLES = Path(__file__).resolve().parents[1] / "site/public/examples"


def test_two_lists_of_twenty_five_need_twenty_seven_distinct_recordings() -> None:
    with ZipFile(EXAMPLES / "basket-100.zip") as z:
        batch = Batch.model_validate_json(z.read("batch.json"))
        published = Report.model_validate_json(z.read("report.json"))
        labels = json.loads(z.read("study-labels.json"))
    report = screen(batch)
    assert report == published
    assert Counter(row.lane for row in report.records) == {
        "priority": 25,
        "audit": 3,
        "remaining": 72,
    }
    (sample,) = samples(report)
    assert Counter(sample.membership().values()) == {
        "both": 23,
        "signals": 2,
        "duration": 2,
        "neither": 73,
    }
    # Exercise the exporter with one annotation duplicated for testing only.
    votes = {
        str(uid): Judgment(
            result="retry" if key == "visible" else "uncertain" if key == "uncertain" else "clear",
            note="Public test label",
        )
        for key in ("visible", "not_observed", "uncertain")
        for uid in labels[key]
    }
    ballots = [
        Ballot(report_sha256=digest(report), reviewer=name, votes=votes)
        for name in ("test1", "test2")
    ]
    result = sample.result(decide(report, ballots, "test", {}))
    assert (result.signal_hits, result.duration_hits, result.winner) == (21, 21, "tie")
    assert (result.outside_confirmed, result.outside_unclear) == (0, 1)
    assert (result.signal_seconds, result.duration_seconds) == (342.9, 345.65)


def test_cube_report_compares_only_the_fifteen_apparent_successes() -> None:
    with ZipFile(EXAMPLES / "cube-74.zip") as z:
        report = Report.model_validate_json(z.read("report.json"))
    (sample,) = samples(report)
    assert (len(report.records), len(sample.signals), sample.k) == (74, 15, 3)
    assert sample.selections[0] == sample.selections[1]


def test_production_exports_are_identical_when_recordings_finish_out_of_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from collections.abc import Callable, Iterable

    from vlarux.acceptance import tracking
    from vlarux.acceptance.adaptive_cli import adaptive_screen, export_evidence
    from vlarux.acceptance.commands import export_review
    from vlarux.acceptance.models import Trial
    from vlarux.acceptance.visual import Frames, read_views

    # Use a deliberate non-numeric order. All workers see the same pixels.
    ids = ["27", "1", "65", "49"]
    with ZipFile(EXAMPLES / "cube-74.zip") as z:
        batch = Batch.model_validate_json(z.read("batch.json"))
        profile = Profile.model_validate_json(z.read("profile.json"))
        tracker = Tracker.model_validate_json(z.read("tracker.json"))
        lookup = {t.uid: t for t in batch.trials}
        batch.trials = [lookup[uid] for uid in ids]
        for uid in ids:
            name = f"cube-{uid}.mp4"
            (tmp_path / name).write_bytes(z.read(name))

    def sequential(
        root: Path,
        requests: Iterable[tuple[Trial, set[int]]],
        *,
        consume: Callable[[str, Frames], None],
    ) -> None:
        ordered = list(requests)
        for item in reversed(ordered) if reverse else ordered:
            read_views(root, [item], consume=consume)

    monkeypatch.setattr(tracking, "read_views", sequential)
    results = []
    for reverse in (False, True):
        report, e = adaptive_screen(batch, profile, tmp_path, None, tracker, timing_frames=3)
        dest = tmp_path / str(reverse)
        export_review(report, dest, e)
        export_evidence(e, report, dest)
        results.append({p.name: p.read_bytes() for p in dest.iterdir()})
    assert results[0]["report.json"] == results[1]["report.json"]
    assert [k for k in results[0] if results[0][k] != results[1][k]] == []
    assert list(json.loads(results[1]["evidence.json"])["tracks"]) == ids


def test_study_output_is_independent_of_video_worker_completion_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with ZipFile(EXAMPLES / "cube-74.zip") as z:
        ref = Batch.model_validate_json(z.read("reference.json"))
        batch = Batch.model_validate_json(z.read("batch.json"))
        profile = Profile.model_validate_json(z.read("profile.json"))
        tracker = Tracker.model_validate_json(z.read("tracker.json"))
        traces = Evidence.model_validate_json(z.read("evidence.json")).tracks
        (tmp_path / "cube-0.mp4").write_bytes(z.read("cube-0.mp4"))
    assert traces
    boxes = tracker.object_box, tracker.jaw_box
    monkeypatch.setattr(marking_study, "variants", lambda _: [("baseline", *boxes)])
    for key, entries in [("first", traces), ("second", dict(reversed(list(traces.items()))))]:
        monkeypatch.setattr(marking_study, "track_batch", lambda *args, entries=entries: entries)
        marking_study.measure(tmp_path, key, tmp_path, ref, batch, profile, boxes, tracker)
    assert (tmp_path / "first-baseline.json").read_bytes() == (
        tmp_path / "second-baseline.json"
    ).read_bytes()


@pytest.mark.parametrize(("task", "runs"), [("basket", 100), ("cube", 74)])
def test_downloads_use_the_current_review_desk(task: str, runs: int) -> None:
    template = (EXAMPLES.parents[2] / "src/vlarux/acceptance/review.html").read_text(
        encoding="utf8"
    )
    standalone = (EXAMPLES / f"{task}-review.html").read_text(encoding="utf8")
    with ZipFile(EXAMPLES / f"{task}-{runs}.zip") as archive:
        embedded = archive.read("review.html").decode().splitlines()
        report = Report.model_validate_json(archive.read("report.json"))
    assert embedded == standalone.splitlines()
    payload = standalone.split('id="data">', 1)[1].split("</script>", 1)[0]
    assert json.loads(payload)["hash"] == digest(report)
    assert standalone == template.replace("__PAYLOAD__", payload)
