"""A timing tolerance changes the review evidence but never the scores or queue."""

import csv
from pathlib import Path
from zipfile import ZipFile

import pytest
from rich.text import Text
from typer.testing import CliRunner

from vlarux.acceptance.commands import read
from vlarux.acceptance.feedback import Evidence
from vlarux.acceptance.models import Batch, Report, digest
from vlarux.cli import app

ARCHIVE = Path(__file__).resolve().parents[1] / "site/public/examples/cube-74.zip"


@pytest.mark.parametrize("color", [False, True])
def test_timing_option_needs_a_tracker(tmp_path: Path, color: bool) -> None:
    runner = CliRunner()
    case = runner.invoke(
        app, ["screen", "abc.json", "--timing-frames", "3", "-o", str(tmp_path / "no")], color=color
    )
    assert case.exit_code == 2
    assert "--timing-frames requires --tracker" in Text.from_ansi(case.output).plain
    assert not (tmp_path / "no").exists()


def test_shifting_measured_aperture_changes_two_falls_without_altering_ranks(
    tmp_path: Path,
) -> None:
    with ZipFile(ARCHIVE) as z:
        data = Batch.model_validate_json(z.read("batch.json"))
        data.trials = [r for r in data.trials if r.uid in {"27", "49", "52"}]
        for name in ["cube-27.mp4", "cube-49.mp4", "cube-52.mp4", "tracker.json", "profile.json"]:
            (tmp_path / name).write_bytes(z.read(name))
        (tmp_path / "batch.json").write_text(data.model_dump_json(), encoding="utf8")
        old = Evidence.model_validate_json(z.read("evidence.json"))
        published = Report.model_validate_json(z.read("report.json"))
        assert digest(old) == published.input_sha256
        assert "timing" not in old.model_dump()
    base = [
        "screen",
        str(tmp_path / "batch.json"),
        "--tracker",
        str(tmp_path / "tracker.json"),
        "--profile",
        str(tmp_path / "profile.json"),
        "--video-root",
        str(tmp_path),
    ]
    runner = CliRunner()
    destination = tmp_path / "test"
    for extras, out in [([], tmp_path / "base"), (["--timing-frames", "3"], destination)]:
        result = runner.invoke(app, [*base, *extras, "-o", str(out)])
        assert result.exit_code == 0, (result.output, result.exception)
    original = read(tmp_path / "base/report.json", Report)
    checked = read(destination / "report.json", Report)
    evidence = read(destination / "evidence.json", Evidence)
    assert evidence.timing is not None and evidence.timing.frames == 3
    assert checked.input_sha256 == digest(evidence) != original.input_sha256
    assert checked.records == original.records
    assert not (tmp_path / "base/timing.csv").exists()
    with (destination / "timing.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 3 * 6
    gained = {
        r["id"]
        for r in rows
        if int(r["delay_frames"]) == 3
        and r["shifted_states"] == "fall"
        and r["original_states"] != "fall"
    }
    assert gained == {"49", "52"}
    assert all(
        r["shifted_focus"] == "132" and r["shifted_states"] == "fall"
        for r in rows
        if r["id"] == "27"
    )
    assert (destination / "review.html").read_text(encoding="utf8").count('"timing":') >= 1
    with pytest.raises(ValueError, match="timing"):
        Evidence.model_validate(evidence.model_dump() | {"format": "vlarux.observations/2"})
    bad = evidence.model_dump()
    bad["timing"]["runs"].pop("27")
    with pytest.raises(ValueError, match="timing"):
        Evidence.model_validate(bad)
