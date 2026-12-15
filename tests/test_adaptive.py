"""Contract fixtures exercise approval paths, not evidence for ranking quality."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from rich.text import Text
from typer.testing import CliRunner

from vlarux.acceptance.adaptive import attempts, calibrate
from vlarux.acceptance.adaptive_cli import adaptive_screen
from vlarux.acceptance.commands import read
from vlarux.acceptance.engine import decide
from vlarux.acceptance.feedback import Candidate, Evidence, Policy, approve, challenge, learn
from vlarux.acceptance.models import (
    Ballot,
    Batch,
    Judgment,
    Protocol,
    Report,
    Trial,
    Verdict,
    digest,
)
from vlarux.acceptance.visual import read_views, revisit
from vlarux.cli import app


def lot(name: str, size: int = 40, scale: float = 1.0) -> Batch:
    trials = []
    for i in range(size):
        g = (
            [10.0] * 30
            + [0.0] * 25
            + [10.0] * 12
            + [4.0] * 22
            + [10.0] * 15
            + [10.0] * (0 if i < size // 2 else 70)
        )
        g[1] = 9 + (ord(name) - 95) / 10 + i / 1000
        trials.append(
            Trial(
                uid=str(i),
                condition="left",
                source=name + "/" + str(i),
                frames=len(g),
                fps=20,
                gripper=[scale * v for v in g],
                success=True,
            )
        )
    return Batch(
        format="vlarux.batch/1",
        batch=name,
        version=name,
        protocol=Protocol(station="A", task="load", procedure="one lift"),
        trials=trials,
    )


def adjudicate(r: Report, reverse: bool = False) -> Verdict:
    votes = {
        x.uid: Judgment(
            result="retry" if (int(x.uid) < len(r.records) // 2) != reverse else "clear",
            note="test",
        )
        for x in r.records
    }
    a = Ballot(reviewer="one", report_sha256=digest(r), votes=votes)
    b = a.model_copy(deep=True, update={"reviewer": "two"})
    b.votes["0"] = Judgment(result="uncertain", note="review")
    return decide(r, [a, b], "lead", {"0": votes["0"]})


def test_station_calibration_units_rejection_and_transfer() -> None:
    ref = lot("a", 6)
    a = calibrate(ref, "wrist")
    b = calibrate(lot("a", 6, 0.001), "wrist")
    assert a.grip.closed == pytest.approx(1000 * b.grip.closed)
    assert attempts(lot("b").trials[0], a) == attempts(lot("b", scale=0.001).trials[0], b)
    with pytest.raises(ValueError, match="Independent"):
        adaptive_screen(ref, a, None, None)
    with pytest.raises(ValueError, match="five"):
        calibrate(lot("a", 4), "wrist")
    wrong = lot("b")
    wrong.protocol.station = "B"
    with pytest.raises(ValueError, match="different station"):
        adaptive_screen(wrong, a, None, None)
    ref.trials[2].source = ref.trials[0].source
    with pytest.raises(ValueError, match="Repeated"):
        calibrate(ref, "wrist")
    frozen = lot("c", 6)
    for i, t in enumerate(frozen.trials):
        t.gripper = [float(i)] * t.frames
    with pytest.raises(ValueError, match="five"):
        calibrate(frozen, "wrist")


def test_revisit_requires_change_and_return_and_explicit_video(tmp_path: Path) -> None:
    a = np.zeros((24, 32, 3), dtype=np.uint8)
    b = a.copy()
    b[:10] = 254
    assert revisit(a, a, a) == 0
    assert revisit(a, b, b) == 0
    assert revisit(a, a + 40, a) == 0
    assert revisit(a, b, a) > 0.8
    t = lot("c").trials[0]
    with pytest.raises(ValueError, match="video required"):
        read_views(tmp_path, [(t, {1})])
    t.video = "../outside.mp4"
    with pytest.raises((ValueError, FileNotFoundError)):
        read_views(tmp_path, [(t, {1})])


def test_feedback_rejects_contamination_and_no_gain() -> None:
    p = calibrate(lot("a", 6), "wrist")
    r, e = adaptive_screen(lot("b"), p, None, None)
    v = adjudicate(r)
    c = learn(e, v)
    with pytest.raises(ValueError, match="reused"):
        challenge(c, e, v)
    with pytest.raises(ValueError, match="reused"):
        learn(e, v, c)
    other = lot("c")
    other.trials[1].gripper = lot("b").trials[3].gripper
    rr, ee = adaptive_screen(other, p, None, None)
    with pytest.raises(ValueError, match="reused"):
        challenge(c, ee, adjudicate(rr))
    rr, ee = adaptive_screen(lot("d"), p, None, None)
    bad = adjudicate(rr, True)
    check = challenge(c, ee, bad)
    assert not check.accepted
    with pytest.raises(ValueError, match="Approval"):
        approve(c, ee, bad, check, "lead")
    with pytest.raises(ValueError, match="same review"):
        learn(e, bad)
    ee.features["0"].time = 123
    with pytest.raises(ValueError, match="same review"):
        learn(ee, bad)


def test_transport_learning_is_bound_to_one_reference_and_old_evidence_is_stable(
    tmp_path: Path,
) -> None:
    from vlarux.acceptance.commands import export_review
    from vlarux.acceptance.feedback import compatible
    from vlarux.acceptance.tracking import Trace, Tracker, Transport

    p = calibrate(lot("a", 6), "front")
    image = np.full((240, 320, 3), 120, np.uint8)
    image[100:120, 90:110] = [200, 25, 25]
    image[65:99, 82:92] = 250
    tracker = Tracker.build(digest(p), "0", 0, image, (90, 100, 20, 20), (82, 65, 10, 34))

    def batch(name: str) -> tuple[Report, Evidence]:
        r, e = adaptive_screen(lot(name), p, None, None)
        assert "tracker" not in e.model_dump() and "tracks" not in e.model_dump()
        e.tracker = tracker
        e.format = "vlarux.observations/2"
        e.tracks = {}
        for i, (uid, v) in enumerate(e.features.items()):
            v.view_hash = "abc"
            a = Transport(
                start=32, end=50, focus=41, reason="test", state="miss" if i < 20 else "carried"
            )
            e.tracks[uid] = Trace(pixels=uid, points=[], unstable=False, events=[a])
        r.input_sha256 = digest(e)
        return r, Evidence.model_validate_json(e.model_dump_json())

    first, e = batch("b")
    export_review(first, tmp_path / "prepared", e)
    page = (tmp_path / "prepared" / "review.html").read_text(encoding="utf8")
    assert '"state": "miss"' in page and "疑似空合后再抓" not in page
    c = learn(e, adjudicate(first))
    assert len(c.weights) == 8 and c.weights[5] > 3 and c.weights[7] < -1
    second, other = batch("c")
    test = challenge(c, other, adjudicate(second))
    assert test.accepted
    assert approve(c, other, adjudicate(second), test, "lead").approved_by == "lead"
    other.tracker = tracker.model_copy(update={"pixels": "different"})
    with pytest.raises(ValueError, match="Calibration"):
        compatible(c, other)
    with pytest.raises(ValueError, match="Calibration"):
        compatible(c, adaptive_screen(lot("d"), p, None, None)[1])
    assert e.tracks
    e.tracks["0"].events[0].state = "unknown"
    with pytest.raises(ValueError, match="evidence"):
        export_review(first, tmp_path / "tampered", e)
    with pytest.raises(ValueError, match="same review"):
        learn(e, adjudicate(first))


def test_incompatible_aperture_units_cannot_silently_change_ranking() -> None:
    p = calibrate(lot("a", 6), "wrist")
    with pytest.raises(ValueError, match="aperture"):
        adaptive_screen(lot("b", scale=1000), p, None, None)


def test_device_limit_separates_release_travel_from_reference_motion() -> None:
    ref = lot("a", 6)
    p = calibrate(ref, "front")
    lot2 = lot("b")
    lot2.trials[0].gripper = [40.0 if g == 10 else g for g in (lot2.trials[0].gripper or [])]
    with pytest.raises(ValueError, match="aperture"):
        adaptive_screen(lot2, p, None, None)
    spec = calibrate(ref, "front", sensor_max=100.0)
    assert digest(spec) != digest(p) and spec.grip == p.grip
    adaptive_screen(lot2, spec, None, None)
    with pytest.raises(ValueError, match="aperture"):
        adaptive_screen(lot("b", scale=1000), spec, None, None)
    with pytest.raises(ValueError, match="maximum"):
        calibrate(ref, "front", sensor_max=8.0)


def test_uncertain_label_and_changed_evidence_block_learning() -> None:
    p = calibrate(lot("a", 6), "wrist")
    r, e = adaptive_screen(lot("b"), p, None, None)
    v = adjudicate(r)
    unsure = decide(r, v.reviewers, "lead", {"0": Judgment(result="uncertain", note="blocked")})
    with pytest.raises(ValueError, match="incomplete"):
        learn(e, unsure)
    c = learn(e, v)
    rr, ee = adaptive_screen(lot("c"), p, None, None)
    other = adjudicate(rr)
    result = challenge(c, ee, other)
    assert result.accepted
    policy = approve(c, ee, other, result, "lead")
    with pytest.raises(ValueError, match="reused"):
        adaptive_screen(lot("c"), p, None, policy)
    policy.candidate.weights[0] = 999
    with pytest.raises(ValueError, match="digest"):
        adaptive_screen(lot("d"), p, None, policy)


def test_reference_boxes_bind_to_calibration_and_exact_pixels(tmp_path: Path) -> None:
    import json

    from vlarux.acceptance.marking import Marking, write_picker
    from vlarux.acceptance.visual import fingerprint

    image = np.full((240, 320, 3), 118, dtype=np.uint8)
    image[110:130, 90:110] = [215, 25, 25]
    image[65:99, 82:92] = 250
    page = tmp_path / "mark.html"
    uid = "run</script><script>bad()</script>"
    write_picker(page, "abc", uid, 0, image, side_view=True)
    text = page.read_text(encoding="utf8")
    assert uid not in text and "data:image/png;base64," in text
    identity = json.loads(text.split('id="identity">')[1].split("</script>")[0])
    assert identity["pixels"] == fingerprint({0: image})
    with pytest.raises(FileExistsError):
        write_picker(page, "abc", uid, 0, image, side_view=True)
    boxes = Marking.model_validate(
        dict(identity, object_box=[90, 110, 20, 20], jaw_box=[82, 65, 10, 34])
    )
    result = boxes.build("abc", uid, 0, image)
    assert result.format == "vlarux.side/1" and result.object_box == (90, 110, 20, 20)
    for profile, name, frame in (("other", uid, 0), ("abc", "other", 0), ("abc", uid, 1)):
        with pytest.raises(ValueError, match="reference"):
            boxes.build(profile, name, frame, image)
    image[0, 0, 0] = 0
    with pytest.raises(ValueError, match="reference"):
        boxes.build("abc", uid, 0, image)


def test_view_check_never_treats_occlusion_or_an_empty_cycle_as_a_pass() -> None:
    from vlarux.acceptance.tracking import Trace, Transport
    from vlarux.acceptance.view_check import summarize

    ref = lot("a", 5)
    seen = Transport(start=10, end=25, focus=14, state="carried", reason="co_motion_until_open")
    hidden = seen.model_copy(update={"state": "unknown", "reason": "target_not_visible_at_close"})
    tracks = {
        t.uid: Trace(pixels=t.uid, points=[], unstable=False, events=[hidden]) for t in ref.trials
    }
    tracks["0"] = tracks["0"].model_copy(update={"events": []})
    report = summarize(ref, tracks, "tracker", [])
    assert report.recommendation == "change_view"
    assert report.unresolved == {"no_complete_contraction": 1, "target_not_visible_at_close": 4}
    assert report.carried == report.readable == 0
    assert report.trials[1].inspect_frames == [14]
    tracks["1"] = tracks["1"].model_copy(update={"events": [hidden, seen]})
    partial = summarize(ref, tracks, "tracker", [])
    assert partial.carried == partial.readable == 1
    assert partial.recommendation == "inspect"
    assert partial.unresolved["target_not_visible_at_close"] == 4
    for t in tracks.values():
        t.events = [seen]
    assert summarize(ref, tracks, "tracker", []).recommendation == "compare"
    alert = seen.model_copy(update={"state": "fall", "reason": "descent_before_open"})
    tracks["3"].events = [alert, seen]
    # A successful final outcome can hide a drop earlier in that same run.
    assert summarize(ref, tracks, "tracker", []).recommendation == "inspect"
    tracks["3"].events = [seen]
    ref.trials[4].success = False
    tracks["4"].events = []
    report = summarize(ref, tracks, "tracker", [])
    assert report.successes == report.carried == 4
    assert report.recommendation == "inspect"


def test_view_check_uses_original_pixels_and_keeps_the_ranking_separate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from vlarux.acceptance.tracking import Tracker

    ref = lot("a", 5)
    movie = tmp_path / "ref.mp4"
    import av

    rgb = np.full((240, 320, 3), 130, dtype=np.uint8)
    rgb[90:112, 80:100] = [214, 17, 31]
    rgb[90:101, 80:100] = [230, 29, 41]
    rgb[38:73, 90:96] = 248
    with av.open(str(movie), "w") as container:
        stream = container.add_stream("mpeg4", rate=20)
        stream.width, stream.height, stream.pix_fmt = 320, 240, "yuv420p"
        for _ in range(max(t.frames for t in ref.trials)):
            for packet in stream.encode(av.VideoFrame.from_ndarray(rgb, format="rgb24")):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    for trial in ref.trials:
        trial.video = movie.name
    p = calibrate(ref, "front")
    images: dict[int, np.ndarray] = {}
    read_views(tmp_path, [(ref.trials[0], {0})], consume=lambda _, frames: images.update(frames))
    tracker = Tracker.build(digest(p), "0", 0, images[0], (80, 90, 20, 22), (90, 38, 6, 35))
    paths = [tmp_path / name for name in ["ref.json", "profile.json", "tracker.json"]]
    for file, obj in zip(paths, [ref, p, tracker], strict=True):
        file.write_text(obj.model_dump_json(), encoding="utf8")
    out = tmp_path / "view.json"
    command = [
        "check-view",
        *map(str, paths),
        "--video-root",
        str(tmp_path),
        "--jitter-px",
        "1",
        "-o",
        str(out),
    ]
    from unittest.mock import Mock

    from vlarux.acceptance import tracking

    reader = Mock(wraps=tracking.read_views)
    monkeypatch.setattr(tracking, "read_views", reader)
    runner = CliRunner()
    result = runner.invoke(app, command)
    assert result.exit_code == 0, result.output
    assert reader.call_count == 1
    report = json.loads(out.read_bytes())
    assert report["recommendation"] == "change_view" and report["carried"] == 0
    assert report["tracker"] == digest(tracker) and len(report["shifts"]) == 8
    assert not (tmp_path / "policy.json").exists()
    assert runner.invoke(app, command).exit_code != 0
    for lang, label in [("zh", "机位检查"), ("en", "Camera check")]:
        page = tmp_path / f"check-{lang}.html"
        rc = runner.invoke(app, [*command[:-1], str(page), "--lang", lang])
        assert rc.exit_code == 0, rc.output
        html = page.read_text(encoding="utf8")
        assert label in html and digest(tracker) in html and "data:image/" in html
        assert str(tmp_path) not in html and "<script" not in html
        assert html.count("<details") == len(ref.trials)
        assert "http:" not in html and "https:" not in html
        assert report["trials"][0]["pixels"] in html
    assert reader.call_count == 3
    tracker.pixels = "wrong"
    paths[-1].write_text(tracker.model_dump_json(), encoding="utf8")
    command[-1] = str(tmp_path / "wrong.json")
    bad = runner.invoke(app, command)
    assert bad.exit_code != 0 and "reference" in bad.output.lower()
    assert not Path(command[-1]).exists()


def test_video_requires_aligned_monotone_camera_frames(tmp_path: Path) -> None:
    import av

    video = tmp_path / "camera.mp4"
    with av.open(str(video), mode="w") as f:
        stream = f.add_stream("mpeg4", rate=20)
        stream.width, stream.height, stream.pix_fmt = 64, 48, "yuv420p"
        for i in range(32):
            data = np.zeros((48, 64, 3), dtype=np.uint8)
            data[:16, :, 0] = i * 7
            for packet in stream.encode(av.VideoFrame.from_ndarray(data, format="rgb24")):
                f.mux(packet)
        for packet in stream.encode():
            f.mux(packet)
    item = Trial(
        uid="1", condition="a", fps=20, frames=12, success=True, video="camera.mp4", offset_s=0.5
    )
    views = read_views(tmp_path, [(item, {7})])
    assert set(views["1"]) == {0, 7, 11}
    with av.open(str(video)) as ref:
        frame17 = next(frame for n, frame in enumerate(ref.decode(video=0)) if n == 17)
        expected = frame17.reformat(width=32, height=24, format="rgb24", interpolation="AREA")
        assert np.array_equal(views["1"][7], expected.to_ndarray())
    item.offset_s = 0.52
    with pytest.raises(ValueError, match="not aligned"):
        read_views(tmp_path, [(item, set())])
    item.offset_s = 1.5
    with pytest.raises(ValueError, match="missing requested"):
        read_views(tmp_path, [(item, set())])
    item.fps = 30
    with pytest.raises(ValueError, match="rates differ"):
        read_views(tmp_path, [(item, set())])


def test_cli_owner_only_approval_then_explicit_rollback(tmp_path: Path) -> None:
    runner = CliRunner()

    def run(*args: str, code: int = 0) -> None:
        result = runner.invoke(app, list(args))
        assert result.exit_code == code, (result.output, result.exception)

    def file(name: str) -> str:
        return str(tmp_path / name)

    for name in "abcd":
        Path(file(name + ".json")).write_text(lot(name).model_dump_json())
    profile = file("profile.json")
    run("calibrate", file("a.json"), "--camera", "wrist", "-o", profile)
    for name in "bc":
        run("screen", file(name + ".json"), "--profile", profile, "-o", file(name))
        assert Path(file(name + "/coverage.json")).is_file()
        r = read(Path(file(name + "/report.json")), Report)
        assert digest(read(Path(file(name + "/evidence.json")), Evidence)) == r.input_sha256
        Path(file(name + "/decision.json")).write_text(adjudicate(r).model_dump_json())
    candidate = file("candidate.json")
    run("learn", file("b/evidence.json"), file("b/decision.json"), "-o", candidate)
    args = [candidate, file("c/evidence.json"), file("c/decision.json")]
    test = file("test.json")
    run("challenge", *args, "-o", test)
    policy = file("policy.json")
    run("approve", *args, test, "--owner", "wrong", "-o", policy, code=2)
    assert not Path(policy).exists()
    run("approve", *args, test, "--owner", "lead", "-o", policy)
    run("approve", *args, test, "--owner", "lead", "-o", policy, code=2)
    opts = ["screen", file("d.json"), "--profile", profile]
    run(*opts, "--policy", candidate, "-o", file("invalid"), code=2)
    run(*opts, "--policy", policy, "-o", file("live"))
    run(*opts, "-o", file("base"))
    live = read(Path(file("live/report.json")), Report)
    base = read(Path(file("base/report.json")), Report)
    assert int(live.records[0].uid) < 20 <= int(base.records[0].uid)
    assert live.input_sha256 != base.input_sha256
    assert read(Path(policy), Policy).challenge.accepted
    run(
        "learn",
        file("c/evidence.json"),
        file("c/decision.json"),
        "--previous",
        candidate,
        "-o",
        file("next.json"),
    )
    assert read(Path(file("next.json")), Candidate).parent == digest(
        read(Path(candidate), Candidate)
    )


def test_already_logged_retry_is_not_an_extra_hit_in_the_challenge() -> None:
    p = calibrate(lot("a", 6), "wrist")
    train = lot("b")
    train.trials[0].attempts = 2
    r, e = adaptive_screen(train, p, None, None)
    c = learn(e, adjudicate(r))
    assert {row.uid for row in c.history[0].rows} == {str(i) for i in range(1, 40)}
    test = lot("c")
    for t in test.trials[:11]:
        t.attempts = 2
    rr, ee = adaptive_screen(test, p, None, None)
    result = challenge(c, ee, adjudicate(rr))
    assert len(result.validation.rows) == 29 and result.against_duration.budget == 7
    assert not result.accepted


def test_duration_first_retains_evidence_but_keeps_approval_separate() -> None:
    p = calibrate(lot("a", 6), "wrist")
    b = lot("b")
    active, e = adaptive_screen(b, p, None, None)
    report, ev = adaptive_screen(b, p, None, None, keep_duration=True)
    assert report.protocol.mode == "duration" and active.protocol.mode == "signals"
    assert ev.protocol_hash == digest(report.protocol)
    assert active.input_sha256 != report.input_sha256
    assert all(e.vector(uid) == ev.vector(uid) for uid in ev.features)
    with pytest.raises(ValueError, match="same review"):
        learn(ev, adjudicate(active))
    c = learn(ev, adjudicate(report))
    v, data = adaptive_screen(lot("c"), p, None, None, keep_duration=True)
    verdict = adjudicate(v)
    trial = challenge(c, data, verdict)
    assert trial.accepted
    policy = approve(c, data, verdict, trial, "lead")
    default, _ = adaptive_screen(lot("d"), p, None, policy)
    unchanged, _ = adaptive_screen(lot("d"), p, None, policy, keep_duration=True)
    assert int(default.records[0].uid) < 20 <= int(unchanged.records[0].uid)
    assert {r.uid: r.score for r in default.records} == {r.uid: r.score for r in unchanged.records}
    altered = lot("e")
    altered.protocol.audit += 1
    with pytest.raises(ValueError, match="protocol"):
        adaptive_screen(altered, p, None, policy, keep_duration=True)


def test_keep_duration_requires_a_profile(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        app, ["screen", "batch.json", "--keep-duration", "-o", str(tmp_path / "out")]
    )
    assert result.exit_code == 2 and "requires --profile" in Text.from_ansi(result.output).plain
    assert not (tmp_path / "out").exists()
