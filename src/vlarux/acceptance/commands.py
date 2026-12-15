"""File handoff. Inputs are never overwritten. Verify judgments again on follow-up."""

from __future__ import annotations

import csv
import json
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, TypeVar

import typer
from pydantic import BaseModel

from .benchmark import Result, samples
from .engine import Pending, decide, retest_details, screen
from .lerobot import Selection, from_lerobot
from .lineage import Origins, audit_sources
from .models import Batch, Panel, Report, Verdict, digest
from .summary import summary

if TYPE_CHECKING:
    from .feedback import Evidence

T = TypeVar("T", bound=BaseModel)


def read(path: Path, model: type[T]) -> T:
    def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError(f"{path.name}: duplicate JSON key")
        return data

    return model.model_validate(
        json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    )


def write_table(path: Path, header: Sequence[str], rows: Iterable[Iterable[object]]) -> None:
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        for row in rows:
            w.writerow(
                [
                    "'" + v
                    if isinstance(v, str) and v.lstrip().startswith(("=", "-", "+", "@"))
                    else v
                    for v in row
                ]
            )


def export_review(r: Report, out: Path, evidence: Evidence | None = None) -> None:
    if evidence is not None and r.input_sha256 != digest(evidence):
        raise ValueError("Review and camera evidence do not match")
    transport = (
        {
            uid: [{"state": a.state, "frame": a.focus, "reason": a.reason} for a in t.events]
            for uid, t in evidence.tracks.items()
        }
        if evidence and evidence.tracks
        else None
    )
    payload: dict[str, object] = {
        "report": r.model_dump(mode="json"),
        "hash": digest(r),
        "transport": transport,
    }
    if evidence and evidence.tracks and evidence.timing:
        payload["timing"] = {
            uid: test.model_dump() for uid, test in evidence.timing.alerts(evidence.tracks).items()
        }
    data = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
    )
    html = Path(__file__).with_name("review.html").read_text(encoding="utf8")
    out.mkdir(parents=True, exist_ok=False)
    (out / "review.html").write_text(
        html.replace("__PAYLOAD__", data.replace("<", r"\u003c")), encoding="utf8"
    )
    (out / "report.json").write_text(r.model_dump_json(indent=2), encoding="utf8")
    write_table(
        out / "queue.csv",
        [
            "id",
            "condition",
            "lane",
            "success",
            "seconds",
            "signal_rank",
            "duration_rank",
            "events_s",
            "interventions_s",
            "findings",
            "source",
            "video",
            "offset_s",
        ],
        (
            (
                x.uid,
                x.condition,
                x.lane,
                x.success,
                round(x.seconds, 4),
                x.signal_rank,
                x.duration_rank,
                " ".join(f"{i / x.fps:.3f}" for i in x.events),
                "unknown"
                if x.interventions is None
                else " ".join(f"{a / x.fps:.3f}-{b / x.fps:.3f}" for a, b in x.interventions),
                " ".join(x.findings),
                x.source,
                x.video,
                x.offset_s,
            )
            for x in r.records
        ),
    )


def export_verdict(v: Verdict, out: Path, *, zh: bool = False) -> None:
    r = v.report
    counts = Counter(x.condition for x in r.records if v.results[x.uid] in {"retest", "unresolved"})
    out.mkdir(parents=True, exist_ok=False)
    (out / "decision.json").write_text(v.model_dump_json(indent=2), encoding="utf8")
    write_table(
        out / "retest.csv",
        [
            "condition",
            "minimum_new_trials",
            "original_ids",
            "task",
            "procedure",
            "limit_s",
            "require_autonomy",
            "first_try",
            "owner",
        ],
        (
            (
                c,
                max(n, r.protocol.repeats),
                " | ".join(
                    x.uid
                    for x in r.records
                    if x.condition == c and v.results[x.uid] in {"retest", "unresolved"}
                ),
                r.protocol.task,
                r.protocol.procedure,
                r.protocol.limit_s,
                r.protocol.require_autonomy,
                r.protocol.first_try,
                v.owner,
            )
            for c, n in sorted(counts.items())
        ),
    )
    groups = list(samples(r))
    selected = {uid: choice for group in groups for uid, choice in group.membership().items()}
    write_table(
        out / "decisions.csv",
        [
            "id",
            "condition",
            "result",
            "findings",
            "decision",
            "note",
            "owner",
            "transfer",
            "frame",
            "seconds",
            "comparison",
        ],
        (
            (
                x.uid,
                x.condition,
                v.results[x.uid],
                " ".join(x.findings),
                j.result if j else "",
                j.note if j else "",
                v.owner,
                j.transfer.state if j and j.transfer else "",
                j.transfer.frame if j and j.transfer else None,
                f"{j.transfer.frame / x.fps:.3f}"
                if j and j.transfer and j.transfer.frame is not None
                else "",
                selected.get(x.uid, "excluded"),
            )
            for x in r.records
            for j in [v.rulings.get(x.uid, v.reviewers[0].votes.get(x.uid))]
        ),
    )

    retries = [group.result(v) for group in groups]
    transfers = []
    write_table(out / "benchmark.csv", Result._fields, retries)
    if r.format == "vlarux.review/2":
        transfers = [group.result(v, transfer=True) for group in groups]
        write_table(out / "transport_benchmark.csv", Result._fields, transfers)
    (out / "summary.txt").write_text(summary(v, retries, transfers, zh=zh), encoding="utf-8-sig")


def load_batch(
    batch: Path, lerobot: Path | None, origins: Path | None, camera: str | None = None
) -> Batch:
    if origins and not lerobot:
        raise ValueError("--origins requires --lerobot")
    if not lerobot:
        return read(batch, Batch)
    selection = read(batch, Selection)
    if camera is not None and selection.camera != camera:
        raise ValueError("Selected camera differs from the calibration")
    return from_lerobot(lerobot, selection, read(origins, Origins) if origins else None)


def register(app: typer.Typer) -> None:
    from .adaptive_cli import register_adaptive

    register_adaptive(app)

    @app.command("lineage")
    def lineage_cmd(
        root: Path,
        namespace: Annotated[str, typer.Option("--namespace")],
        fps: Annotated[int, typer.Option("--fps")],
        out: Annotated[Path, typer.Option("--out", "-o")],
        training: Annotated[list[int] | None, typer.Option("--training")] = None,
    ) -> None:
        """Link exact subclips in a combined LeRobot collection before splitting it."""
        try:
            manifest = audit_sources(root, namespace, training, fps)
            with out.open("x", encoding="utf8") as f:
                f.write(manifest.model_dump_json(indent=2))
        except (OSError, ValueError, TypeError, KeyError) as e:
            raise typer.BadParameter(str(e)) from e
        typer.echo(
            f"{len(manifest.origins)} recordings | {len(set(manifest.origins.values()))} sources | {len(manifest.short_or_static)} unverified"
        )

    @app.command("screen")
    def screen_cmd(
        batch: Path,
        out: Annotated[Path, typer.Option("--out", "-o")],
        lerobot: Path | None = None,
        origins: Path | None = None,
        profile: Path | None = None,
        video_root: Path | None = None,
        tracker: Path | None = None,
        review_all: Annotated[
            bool,
            typer.Option(
                "--review-all", help="Include every run in both reviewers' queues. Use for retests."
            ),
        ] = False,
        keep_duration: Annotated[
            bool,
            typer.Option(
                "--keep-duration",
                help="Keep the longest runs first while comparing against signal ranking. Requires --profile.",
            ),
        ] = False,
        timing_frames: Annotated[
            int | None,
            typer.Option(
                "--timing-frames",
                min=1,
                help="Check each earlier and later aperture offset up to this many frames. Requires --tracker. Does not change ranking.",
            ),
        ] = None,
        policy: Path | None = None,
    ) -> None:
        """Screen a batch or LeRobot v3 selection. --profile selects calibrated ranking.

        Add --video-root to use camera evidence or --policy to apply an approved model.
        """
        try:
            from .adaptive import Profile
            from .adaptive_cli import adaptive_screen, export_evidence
            from .feedback import Policy
            from .tracking import Tracker

            if keep_duration and not profile:
                raise ValueError("--keep-duration requires --profile")
            if timing_frames is not None and not tracker:
                raise ValueError("--timing-frames requires --tracker")
            if tracker and not (profile and video_root):
                raise ValueError("--tracker requires --profile and --video-root")
            if (video_root or policy) and not profile:
                raise ValueError("--video-root and --policy require --profile")
            calibration = read(profile, Profile) if profile else None
            data = load_batch(batch, lerobot, origins, calibration.camera if calibration else None)
            evidence = None
            if calibration:
                report, evidence = adaptive_screen(
                    data,
                    calibration,
                    video_root,
                    read(policy, Policy) if policy else None,
                    read(tracker, Tracker) if tracker else None,
                    timing_frames=timing_frames,
                    keep_duration=keep_duration,
                )
            else:
                report = screen(data)
            if review_all:
                # Expand the review scope after ranking. Keep both comparison budgets intact.
                for row in report.records:
                    if row.lane == "remaining":
                        row.lane = "audit"
            export_review(report, out, evidence)
            if evidence:
                export_evidence(evidence, report, out)
        except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
            raise typer.BadParameter(str(e)) from e
        typer.echo(
            f"{len(report.records)} trials | {dict(Counter(x.lane for x in report.records))} | {out / 'review.html'}"
        )

    @app.command("decide")
    def decide_cmd(
        report: Path,
        panel: Path,
        out: Annotated[Path, typer.Option("--out", "-o")],
        lang: Annotated[str, typer.Option(help="Language for summary.txt (en or zh).")] = "en",
    ) -> None:
        """Validate independent reviews and lead rulings. Export a retest plan."""
        try:
            if lang not in {"en", "zh"}:
                raise ValueError("--lang must be en or zh")
            team = read(panel, Panel)
            decision = decide(read(report, Report), team.reviewers, team.owner, team.rulings)
            export_verdict(decision, out, zh=lang == "zh")
        except (OSError, ValueError) as e:
            raise typer.BadParameter(str(e)) from e
        typer.echo(
            f"{dict(Counter(decision.results.values()))} | {out / 'summary.txt'} | {out / 'retest.csv'}"
        )

    @app.command("retest")
    def retest_cmd(
        before: Path,
        after: Path,
        out: Annotated[Path, typer.Option("--out", "-o")],
        check: bool = False,
    ) -> None:
        """Compare two verified decisions, grouped by setup. --check fails for incomplete follow-up."""
        try:
            a, b = read(before, Verdict), read(after, Verdict)
            rows, pending = retest_details(a, b)
            out.mkdir(parents=True, exist_ok=False)
            (out / "followup.json").write_text(
                json.dumps(
                    {
                        "before": digest(a),
                        "after": digest(b),
                        "from_version": a.report.version,
                        "to_version": b.report.version,
                        "conditions": rows,
                        "next_batch": dict(Counter(b.results.values())),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf8",
            )
            keys = [
                "condition",
                "required",
                "recorded",
                "checked",
                "failed",
                "excluded",
                "status",
                "original_ids",
                "retest_ids",
                "original_issues",
                "next_issues",
                "repeat_issues",
                "repeat_logged",
            ]
            write_table(out / "followup.csv", keys, ([r[k] for k in keys] for r in rows))
            write_table(out / "pending.csv", Pending._fields, pending)
        except (OSError, ValueError) as e:
            raise typer.BadParameter(str(e)) from e
        typer.echo(
            f"{len(rows)} conditions | {out / 'followup.csv'} | {len(pending)} open runs | {out / 'pending.csv'}"
        )
        if check and (
            not rows
            or any(r["status"] != "checked_this_round" for r in rows)
            or any(s != "checked" for s in b.results.values())
        ):
            raise typer.Exit(1)
