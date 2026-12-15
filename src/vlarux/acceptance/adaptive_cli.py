"""Apply a fixed profile without modifying it. Candidate files are never executable policies."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Annotated

import numpy as np
import typer
from PIL import Image
from pydantic import BaseModel

from .adaptive import Profile, attempts, calibrate, describe, independent, provenance
from .commands import load_batch, read, write_table
from .engine import screen
from .feedback import (
    Candidate,
    Challenge,
    Evidence,
    Policy,
    approve,
    challenge,
    learn,
    score,
    validate_policy,
)
from .marking import Marking, write_picker
from .models import Batch, Report, Verdict, digest
from .timing import check_timing
from .tracking import Box, Tracker, track_batch
from .view_check import ViewPictures, check_view
from .visual import read_views

Output = Annotated[Path, typer.Option("--out", "-o")]


def save(data: BaseModel, path: Path) -> None:
    with path.open("x", encoding="utf8") as handle:
        handle.write(data.model_dump_json(indent=2))
    typer.echo(f"{path} | sha256 {digest(data)}")


def adaptive_screen(
    batch: Batch,
    profile: Profile,
    root: Path | None,
    policy: Policy | None,
    tracker: Tracker | None = None,
    *,
    timing_frames: int | None = None,
    keep_duration: bool = False,
) -> tuple[Report, Evidence]:
    p = batch.protocol
    if (p.station, p.task, p.procedure) != (profile.station, profile.task, profile.procedure):
        raise ValueError("Calibration belongs to a different station, task or procedure")
    if p.grip and p.grip != profile.grip:
        raise ValueError("Remove manual grip settings before applying a different calibration")
    if timing_frames is not None:
        if tracker is None:
            raise ValueError("--timing-frames requires --tracker")
        if not 1 <= timing_frames < min(t.frames for t in batch.trials):
            raise ValueError("--timing-frames must be positive and shorter than every run")
    origin = provenance(batch)
    independent(profile.reference, origin)
    if (
        profile.high <= profile.low
        or profile.typical_seconds <= 0
        or not profile.low < profile.grip.closed < profile.grip.opened < profile.high
    ):
        raise ValueError("Invalid calibration range or timing")
    width = profile.high - profile.low
    for trial in batch.trials:
        if not trial.gripper:
            raise ValueError(f"{trial.uid}: gripper trace missing")
        low, high = np.percentile(trial.gripper, [5, 95])
        if (
            (
                high > profile.high + 2 * width
                if profile.sensor_max is None
                else profile.sensor_max < profile.high or max(trial.gripper) > profile.sensor_max
            )
            or low < profile.low - 2 * width
            or (high - low < width / 10 and high < profile.grip.closed)
        ):
            raise ValueError(f"{trial.uid}: aperture outside calibrated range, check sensor units")
    # Scores are available for comparison even when the active queue stays longest first.
    protocol = p.model_copy(
        update={"grip": profile.grip, "mode": "duration" if keep_duration else "signals"}
    )
    events = {t.uid: attempts(t, profile) for t in batch.trials}
    views = (
        read_views(root, ((t, {i for e in events[t.uid] for i in e.samples}) for t in batch.trials))
        if root
        else {}
    )
    features = {t.uid: describe(t, profile, events[t.uid], views.get(t.uid)) for t in batch.trials}
    if tracker and root is None:
        raise ValueError("Tracking requires --video-root")
    tracks = track_batch(root, batch, profile, tracker) if tracker and root else None
    timing = (
        check_timing(batch, tracks, width, tracker.format == "vlarux.side/1", timing_frames)
        if tracker and tracks and timing_frames is not None
        else None
    )
    e = Evidence(
        format="vlarux.observations/3"
        if timing
        else "vlarux.observations/2"
        if tracker
        else "vlarux.observations/1",
        timing=timing,
        tracker=tracker,
        tracks=tracks,
        profile=profile,
        protocol_hash=digest(protocol),
        input_hash=digest(batch),
        origin=origin,
        policy=digest(policy) if policy else None,
        features=features,
    )
    if policy:
        validate_policy(policy, e, protocol=protocol)
    scores = {
        k: score(policy.candidate.weights, e.vector(k))
        if policy
        else round(e.combined(k) * 1_000_000)
        for k in features
    }
    report = screen(batch.model_copy(update={"protocol": protocol}), scores=scores)
    if tracker:
        report.format = "vlarux.review/2"
    for row in report.records:
        observed = features[row.uid]
        if observed.cycle_score is None:
            row.events = [a.start for a in observed.attempts if a.empty_seconds > 0]
        if tracks:
            focus = [
                a.focus
                for a in tracks[row.uid].events
                if a.state in ("miss", "separated", "retry", "stationary", "fall")
            ]
            row.events = list(dict.fromkeys(focus + row.events))
    report.input_sha256 = digest(e)
    return report, e


def export_evidence(e: Evidence, r: Report, out: Path) -> None:
    save(e, out / "evidence.json")
    successes = [e.features[row.uid] for row in r.records if row.success]
    cycles = sum(bool(f.attempts) for f in successes)
    changed = sum(f.visual > 0 for f in successes)
    summary: dict[str, object] = {
        "evidence": digest(e),
        "profile": digest(e.profile),
        "approved_policy": e.policy,
        "successes": len(successes),
        "complete_cycle": cycles,
        "priority_order": r.protocol.mode,
        "camera_requested": any(f.view_hash for f in e.features.values()),
        "nonzero_visual_feature": changed,
        "no_complete_cycle": [
            row.uid for row in r.records if row.success and not e.features[row.uid].attempts
        ],
    }
    if e.tracks:
        if e.timing:
            alerts = e.timing.alerts(e.tracks)
            summary["timing_frames"] = e.timing.frames
            summary["timing_alerts"] = {uid: test.delay_frames for uid, test in alerts.items()}
            typer.echo(
                f"Check camera/aperture timing: {len(alerts)}/{len(e.tracks)} runs change interpretation"
            )
            write_table(
                out / "timing.csv",
                [
                    "id",
                    "delay_frames",
                    "change",
                    "original_states",
                    "shifted_states",
                    "original_reasons",
                    "shifted_reasons",
                    "original_focus",
                    "shifted_focus",
                ],
                e.timing.rows(e.tracks),
            )
        summary["tracker"] = e.calibration()
        summary["tracking_states"] = dict(
            Counter(a.state for t in e.tracks.values() for a in t.events)
        )
        unclear = [
            k for k, t in e.tracks.items() if not any(a.state != "unknown" for a in t.events)
        ]
        summary["no_tracking_decision"] = sorted(unclear)
        summary["tracking_unresolved_reasons"] = dict(
            Counter(
                reason
                for uid in unclear
                for reason in sorted(
                    {a.reason for a in e.tracks[uid].events} or {"no_complete_contraction"}
                )
            )
        )
        typer.echo(f"Runs with a tracking cue: {len(e.tracks) - len(unclear)}/{len(e.tracks)}")
        if len(unclear) == len(e.tracks):
            typer.echo(
                "No usable tracking cues. Check visibility at closure, colors and measured opening. "
                "These rankings do not confirm transport.",
                err=True,
            )
        write_table(
            out / "transport.csv",
            [
                "id",
                "close_s",
                "open_s",
                "followed_s",
                "focus_s",
                "state",
                "reason",
                "rank_adjustment_before_policy",
            ],
            (
                (
                    row.uid,
                    round(a.start / row.fps, 3) if a else None,
                    round(a.end / row.fps, 3) if a else None,
                    round(a.followed_at / row.fps, 3) if a and a.followed_at is not None else None,
                    round(a.focus / row.fps, 3) if a else None,
                    a.state if a else "unknown",
                    a.reason if a else "no_complete_contraction",
                    t.adjustment(),
                )
                for row in r.records
                for t in [e.tracks[row.uid]]
                for a in (tuple(t.events) or (None,))
            ),
        )
        write_table(
            out / "trajectory.csv",
            ["id", "frame", "seconds", "object_x", "object_y", "jaw_x", "jaw_y", "camera_shift"],
            (
                (
                    row.uid,
                    s.frame,
                    round(s.frame / row.fps, 3),
                    *(s.target or ("", "")),
                    *(s.jaw or ("", "")),
                    t.unstable,
                )
                for row in r.records
                for t in [e.tracks[row.uid]]
                for s in t.points
            ),
        )
    (out / "coverage.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf8"
    )
    typer.echo(f"Successes: {len(successes)} | complete cycle: {cycles} | visual signal: {changed}")
    if successes and not cycles:
        typer.echo(
            "No complete grasp cycle observed. Do not infer clean runs from this ranking.", err=True
        )
    write_table(
        out / "evidence.csv",
        [
            "id",
            "event_start_s",
            "reopen_s",
            "near_closed_s",
            "partial_hold_s",
            "camera_times_s",
            "return_score",
            "visual_feature",
            "motion",
            "combined",
            "focus_first_s",
            "rank_score",
            "camera",
            "policy",
        ],
        (
            (
                row.uid,
                round(a.start / row.fps, 3) if a else None,
                round(a.end / row.fps, 3) if a else None,
                a.empty_seconds if a else None,
                a.held_seconds if a else None,
                " ".join(f"{i / row.fps:.3f}" for i in a.samples) if a and f.view_hash else "",
                a.return_score if a and f.view_hash else None,
                f.visual if f.view_hash else None,
                f.motion(),
                e.combined(row.uid),
                round(row.events[0] / row.fps, 3) if row.events else None,
                row.score,
                e.profile.camera if f.view_hash else "",
                e.policy or "base",
            )
            for row in r.records
            for f in [e.features[row.uid]]
            for a in (tuple(f.attempts) or (None,))
        ),
    )


def register_adaptive(app: typer.Typer) -> None:
    @app.command("target")
    def target_cmd(
        batch: Path,
        profile: Path,
        uid: str,
        frame: int,
        out: Output,
        video_root: Annotated[Path, typer.Option("--video-root")],
        object_box: str | None = None,
        jaw_box: str | None = None,
        boxes: Annotated[
            Path | None, typer.Option("--boxes", help="Selection from the offline HTML picker.")
        ] = None,
        side_view: Annotated[
            bool,
            typer.Option(
                "--side-view", help="Enable vertical descent checks on an upright side camera."
            ),
        ] = False,
        lerobot: Path | None = None,
        origins: Path | None = None,
    ) -> None:
        """Write a .png or offline .html picker. Apply --boxes or two x,y,width,height boxes."""

        def parse(s: str) -> Box:
            x, y, w, h = map(int, s.split(","))
            return x, y, w, h

        try:
            p = read(profile, Profile)
            ref = load_batch(batch, lerobot, origins, p.camera)
            if p.reference_hash != digest(ref):
                raise ValueError("Use the original calibration batch")
            if bool(object_box) != bool(jaw_box):
                raise ValueError("Provide both --object-box and --jaw-box")
            if boxes is not None and (object_box or jaw_box or side_view):
                raise ValueError(
                    "--boxes includes the camera view and both boxes. Do not also pass manual settings"
                )
            if (object_box or boxes is not None) and out.suffix.lower() in {".png", ".html"}:
                raise ValueError("Use a JSON output file for the tracker")
            trial = next((t for t in ref.trials if t.uid == uid), None)
            if trial is None:
                raise ValueError("Unknown reference ID")
            images: dict[int, np.ndarray] = {}
            read_views(
                video_root, [(trial, {frame})], consume=lambda _, frames: images.update(frames)
            )
            if boxes is not None:
                marked = read(boxes, Marking)
                save(marked.build(digest(p), uid, frame, images[frame]), out)
            elif object_box and jaw_box:
                target = Tracker.build(
                    digest(p), uid, frame, images[frame], parse(object_box), parse(jaw_box)
                )
                if side_view:
                    target.format = "vlarux.side/1"
                save(target, out)
            elif out.suffix.lower() == ".html":
                write_picker(out, digest(p), uid, frame, images[frame], side_view=side_view)
            else:
                if out.suffix.lower() != ".png" or side_view:
                    raise ValueError("Use a .png reference, an .html picker, or supply both boxes")
                with out.open("xb") as handle:
                    Image.fromarray(images[frame]).save(handle, format="PNG")
        except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
            raise typer.BadParameter(str(exc)) from exc

    @app.command("check-view")
    def check_view_cmd(
        batch: Path,
        profile: Path,
        tracker: Path,
        video_root: Annotated[Path, typer.Option("--video-root")],
        out: Output,
        jitter_px: Annotated[
            int,
            typer.Option(
                min=0, max=3, help="Shift each mark in four directions, in reference pixels."
            ),
        ] = 0,
        lerobot: Path | None = None,
        origins: Path | None = None,
        lang: Annotated[str, typer.Option(help="Language for .html reports (en or zh).")] = "en",
    ) -> None:
        """Check references only. Write .json or a local .html report with reference stills."""
        try:
            if out.exists():
                raise ValueError(f"Output already exists: {out}")
            p = read(profile, Profile)
            ref = load_batch(batch, lerobot, origins, p.camera)
            from .view_report import write_view_report

            if lang not in {"zh", "en"} or out.suffix.lower() not in {".html", ".json"}:
                raise ValueError("Choose .json or .html output, with --lang en or zh")
            samples = ViewPictures() if out.suffix.lower() == ".html" else None
            cfg = read(tracker, Tracker)
            result = check_view(video_root, ref, p, cfg, jitter_px, samples=samples)
            if samples is None:
                save(result, out)
            else:
                write_view_report(out, ref, p, cfg, result, samples, zh=lang == "zh")
                typer.echo(f"{out} | check sha256 {digest(result)}")
            typer.echo(
                f"Visible carries on successful references: {result.carried}/{result.successes}"
            )
            typer.echo(f"Any tracking cue: {result.readable}/{len(result.trials)}")
            if result.review_successes:
                typer.echo(
                    "Review extra events in successful runs: " + ", ".join(result.review_successes)
                )
            if result.duplicate_images:
                typer.echo(
                    "Check for duplicate frames or incorrect video offsets: "
                    + ", ".join(result.duplicate_images)
                )
            for reason, count in result.unresolved.items():
                typer.echo(f"{reason}: {count}")
            if result.shifts:
                issues = sum(bool(s.error or s.changed) for s in result.shifts)
                moved = sum(bool(s.moved_frames) for s in result.shifts)
                typer.echo(f"Box shifts moving review times: {moved}/{len(result.shifts)}")
                typer.echo(f"Box shifts rejected or changing states: {issues}/{len(result.shifts)}")
            if result.recommendation == "change_view":
                typer.echo(
                    "No visible carries. Check aperture, occlusion and camera position before using tracking."
                )
            elif result.recommendation == "inspect":
                typer.echo("Inspect the reference frames and box placement before using tracking.")
            else:
                typer.echo(
                    "Compare with duration on fresh runs. Visibility alone does not establish accuracy."
                )
        except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
            raise typer.BadParameter(str(exc)) from exc

    @app.command("calibrate")
    def calibration_cmd(
        batch: Path,
        camera: Annotated[str, typer.Option("--camera")],
        out: Output,
        sensor_max: Annotated[
            float | None,
            typer.Option(help="Documented maximum physical aperture reading in sensor units."),
        ] = None,
        lerobot: Path | None = None,
        origins: Path | None = None,
    ) -> None:
        """Estimate thresholds from a separate, same-station reference batch."""
        try:
            data = load_batch(batch, lerobot, origins, camera)
            result = calibrate(data, camera, sensor_max=sensor_max)
            save(result, out)
            typer.echo(
                f"closed <= {result.grip.closed:.5g} | open >= {result.grip.opened:.5g} | narrow={result.narrow}"
            )
        except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
            raise typer.BadParameter(str(exc)) from exc

    @app.command("learn")
    def learn_cmd(
        evidence: Path, decision: Path, out: Output, previous: Path | None = None
    ) -> None:
        """Build a candidate from independent reviews. Never changes the live ranking."""
        try:
            model = learn(
                read(evidence, Evidence),
                read(decision, Verdict),
                read(previous, Candidate) if previous else None,
            )
            save(model, out)
        except (ValueError, OSError) as exc:
            raise typer.BadParameter(str(exc)) from exc

    @app.command("challenge")
    def challenge_cmd(candidate: Path, evidence: Path, decision: Path, out: Output) -> None:
        """Compare against duration and current ranker on an unseen, fully reviewed batch."""
        try:
            test = challenge(
                read(candidate, Candidate), read(evidence, Evidence), read(decision, Verdict)
            )
            save(test, out)
            typer.echo(
                f"eligible={test.accepted} | proposed={test.against_duration.hits} | duration={test.against_duration.baseline_hits} | current={test.against_current.baseline_hits}"
            )
            if not test.accepted:
                if len(test.validation.rows) < 30:
                    typer.echo("Need 30 eligible successes after mandatory reviews.")
                for name, result in [
                    ("duration", test.against_duration),
                    ("current", test.against_current),
                ]:
                    if not result.passes():
                        typer.echo(
                            f"Against {name}: p={result.p_value:.4g}, "
                            f"conditions with fewer hits={len(result.degraded)}"
                        )
                        tie = result.tie_check
                        if tie:
                            typer.echo(
                                f"Reordering ties: minimum gain={tie.minimum_gain}, "
                                f"p upper bound={tie.p_upper:.4g}, "
                                f"possible regressions={len(tie.possible_regression)}"
                            )
                raise typer.Exit(1)
        except (ValueError, OSError) as exc:
            raise typer.BadParameter(str(exc)) from exc

    @app.command("approve")
    def approve_cmd(
        candidate: Path,
        evidence: Path,
        decision: Path,
        comparison: Path,
        owner: Annotated[str, typer.Option("--owner")],
        out: Output,
    ) -> None:
        """Recompute the comparison and save a separate policy for explicit use with --policy."""
        try:
            policy = approve(
                read(candidate, Candidate),
                read(evidence, Evidence),
                read(decision, Verdict),
                read(comparison, Challenge),
                owner,
            )
            save(policy, out)
        except (ValueError, OSError) as exc:
            raise typer.BadParameter(str(exc)) from exc
