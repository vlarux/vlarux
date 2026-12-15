"""Evidence, independent review and follow-up share one set of decision rules."""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from typing import Literal, NamedTuple

import numpy as np

from .benchmark import budget, eligible
from .models import Ballot, Batch, Finding, Judgment, Record, Report, Trial, Verdict, digest
from .signals import priority, rank_key, retry_events, spans


def trace_id(t: Trial) -> str | None:
    # Very short, static or quantized binary traces are insufficient evidence of copying.
    if not t.gripper or len(t.gripper) < t.fps or len(set(t.gripper)) < 12:
        return None
    return hashlib.sha256(np.asarray(t.gripper, dtype="<f8").tobytes()).hexdigest()


def screen(batch: Batch, *, scores: dict[str, int] | None = None) -> Report:
    p = batch.protocol
    training = set(batch.training_sources or [])
    sources = Counter(t.source for t in batch.trials if t.source)
    ids = {t.uid: trace_id(t) for t in batch.trials}
    traces = Counter(i for i in ids.values() if i)
    rows: list[Record] = []
    by_condition: dict[str, list[Record]] = defaultdict(list)
    for t in batch.trials:
        duration = t.frames / t.fps
        events = retry_events(t.gripper, t.fps, p.grip) if t.gripper and p.grip else []
        interventions = (
            None if t.control is None else [list(pair) for pair in spans(np.asarray(t.control))]
        )
        flags: list[Finding] = []
        if t.success is None:
            flags.append("outcome_missing")
        if t.success is False:
            flags.append("failed")
        if p.require_autonomy and interventions is None:
            flags.append("control_missing")
        if interventions:
            flags.append("assisted")
        if p.limit_s is not None and duration > p.limit_s:
            flags.append("late")
        if t.attempts is not None and t.attempts > 1:
            flags.append("retry_logged")
        if (
            p.grip
            and (
                not t.gripper
                or len(set(t.gripper)) < 2
                or max(t.gripper) < p.grip.opened
                or duration <= p.grip.reset_s + p.grip.hold_s
            )
        ) or (p.first_try and t.attempts is None and not p.grip):
            flags.append("signal_missing")
        if not t.source and (batch.training_sources is not None or p.require_origin):
            flags.append("source_missing")
        if t.source in training:
            flags.append("training_overlap")
        if t.source and sources[t.source] > 1:
            flags.append("duplicate_source")
        fingerprint = ids[t.uid]
        if fingerprint and traces[fingerprint] > 1:
            flags.append("duplicate_trace")
        r = Record(
            uid=t.uid,
            condition=t.condition,
            trace=fingerprint,
            source=t.source,
            seconds=duration,
            success=t.success,
            attempts=t.attempts,
            fps=t.fps,
            findings=flags,
            interventions=interventions,
            events=[i for i, _ in events],
            score=priority(events) if scores is None else scores[t.uid],
            lane="required" if flags else "remaining",
            video=t.video,
            offset_s=t.offset_s,
        )
        rows.append(r)
        if t.success:
            by_condition[t.condition].append(r)

    for group in by_condition.values():
        for i, r in enumerate(sorted(group, key=lambda a: rank_key(0, a.seconds, a.uid)), 1):
            r.duration_rank = i
        for i, r in enumerate(sorted(group, key=lambda a: rank_key(a.score, a.seconds, a.uid)), 1):
            r.signal_rank = i
        # Hard exceptions never consume the budget for ostensibly clean successes.
        pool = [r for r in group if eligible(r)]
        size = budget(len(pool), p.fraction)
        pool.sort(key=lambda r: r.signal_rank if p.mode == "signals" else r.duration_rank)
        for r in pool[:size]:
            r.lane = "priority"
        sample = sorted(
            pool[size:], key=lambda r: hashlib.sha256(f"{batch.batch}/{r.uid}".encode()).digest()
        )
        for r in sample[: p.audit]:
            r.lane = "audit"
        # Require both sides of an equal-budget comparison, including the records the chosen ranker missed.
        if p.grip:
            other = sorted(
                pool, key=lambda r: r.duration_rank if p.mode == "signals" else r.signal_rank
            )
            for r in other[:size]:
                if r.lane == "remaining":
                    r.lane = "audit"
    rows.sort(
        key=lambda r: (
            ("required", "priority", "audit", "remaining").index(r.lane),
            r.signal_rank if p.mode == "signals" else r.duration_rank,
            r.uid,
        )
    )
    return Report(
        batch=batch.batch,
        version=batch.version,
        protocol=p,
        input_sha256=digest(batch),
        training_checked=batch.training_sources is not None,
        records=rows,
    )


def decide(
    report: Report, reviewers: list[Ballot], owner: str, rulings: dict[str, Judgment]
) -> Verdict:
    owner = owner.strip()
    if (
        not owner
        or len(reviewers) < 2
        or len({b.reviewer.casefold() for b in reviewers} | {owner.casefold()})
        != len(reviewers) + 1
    ):
        raise ValueError("A distinct owner and two or more different reviewers are required")
    required = {r.uid for r in report.records if r.lane != "remaining"}
    all_ids = {r.uid for r in report.records}
    scope = set(required)
    sha = digest(report)
    for b in reviewers:
        if b.report_sha256 != sha:
            raise ValueError(f"{b.reviewer}: wrong report hash")
        scope.update(b.votes)
    if not scope <= all_ids or not rulings.keys() <= scope:
        raise ValueError("Unknown trial or ruling without review")
    for b in reviewers:
        if scope != b.votes.keys():
            raise ValueError(f"{b.reviewer}: missing reviews {sorted(scope - b.votes.keys())}")
    p = report.protocol
    results: dict[str, Literal["retest", "checked", "unresolved", "not_reviewed"]] = {}
    for row in report.records:
        uid = row.uid
        if uid not in scope:
            results[uid] = "not_reviewed"
            continue
        votes = [b.votes[uid] for b in reviewers]
        final = rulings.get(uid, votes[0])
        for vote in [*votes, final]:
            observation = vote.transfer
            if (observation is not None) != (report.format == "vlarux.review/2"):
                raise ValueError(f"{uid}: transport judgment does not match review format")
            if (
                observation
                and observation.frame is not None
                and not 0 <= observation.frame < round(row.seconds * row.fps)
            ):
                raise ValueError(f"{uid}: transport frame outside recording")
        if uid not in rulings and any(
            (v.result, v.transfer) != (final.result, final.transfer) for v in votes
        ):
            raise ValueError(f"Owner ruling required for {uid}")
        state = final.transfer.state if final.transfer else None
        hard = {"failed", "late"}
        if p.require_autonomy:
            hard.add("assisted")
        if p.first_try:
            hard.add("retry_logged")
        if hard.intersection(row.findings) or (
            p.first_try and (final.result == "retry" or state in {"drop", "miss"})
        ):
            results[uid] = "retest"
        elif (
            final.result == "uncertain"
            or state == "unclear"
            or set(row.findings).intersection(
                {
                    "outcome_missing",
                    "control_missing",
                    "signal_missing",
                    "training_overlap",
                    "source_missing",
                    "duplicate_source",
                    "duplicate_trace",
                }
            )
        ):
            results[uid] = "unresolved"
        else:
            results[uid] = "checked"
    return Verdict(
        report=report, reviewers=reviewers, owner=owner, rulings=rulings, results=results
    )


def verify(v: Verdict) -> None:
    if decide(v.report, v.reviewers, v.owner, v.rulings) != v:
        raise ValueError("Decision disagrees with recorded evidence")


def confirmed_issues(v: Verdict, records: list[Record]) -> set[str]:
    """Never treat a machine cue, an unreadable recording or a task failure as a drop."""
    issues: set[str] = set()
    for row in records:
        vote = v.rulings.get(row.uid, v.reviewers[0].votes.get(row.uid))
        if not vote:
            continue
        if vote.transfer and vote.transfer.state in {"miss", "drop"}:
            issues.add(vote.transfer.state)
        if vote.result == "retry":
            issues.add("retry")
    return issues


class Pending(NamedTuple):
    id: str
    condition: str
    result: str
    excluded_by: str
    findings: str


def logged(records: list[Record]) -> set[str]:
    """Facts in the test log, kept apart from what people saw in the video."""
    return {
        f
        for r in records
        for f in r.findings
        if f in {"failed", "assisted", "late", "retry_logged"}
    }


def retest_details(
    first: Verdict, next_run: Verdict
) -> tuple[list[dict[str, str | int]], list[Pending]]:
    verify(first)
    verify(next_run)
    a, b = first.report, next_run.report
    if a.format != b.format or a.protocol != b.protocol or a.training_checked != b.training_checked:
        raise ValueError("Station, protocol or source checks changed. Open a separate review.")
    if a.batch == b.batch:
        raise ValueError("Use a different batch for retest")
    prior_sources = {r.source for r in a.records if r.source}
    prior_traces = {r.trace for r in a.records if r.trace}
    needs = Counter(
        r.condition for r in a.records if first.results[r.uid] in ("retest", "unresolved")
    )
    groups: dict[str, list[Record]] = defaultdict(list)
    excluded: set[str] = set()
    pending: list[Pending] = []
    for r in b.records:
        groups[r.condition].append(r)
        reasons: list[str] = []
        if r.condition in needs:
            if not r.source:
                reasons.append("source_missing")
            elif r.source in prior_sources:
                reasons.append("prior_source")
            if r.trace in prior_traces:
                reasons.append("prior_trace")
            reasons.extend(
                f
                for f in r.findings
                if f in {"duplicate_source", "duplicate_trace", "training_overlap"}
            )
        if reasons:
            excluded.add(r.uid)
        result = next_run.results[r.uid]
        if reasons or result != "checked":
            pending.append(
                Pending(r.uid, r.condition, result, " ".join(reasons), " ".join(r.findings))
            )
    output: list[dict[str, str | int]] = []
    for condition, count in sorted(needs.items()):
        rows = groups[condition]
        usable = [r for r in rows if r.uid not in excluded]
        passed = sum(next_run.results[r.uid] == "checked" for r in usable)
        repeats = sum(next_run.results[r.uid] == "retest" for r in usable)
        minimum = max(a.protocol.repeats, count)
        original = [
            r
            for r in a.records
            if r.condition == condition and first.results[r.uid] in {"retest", "unresolved"}
        ]
        before = confirmed_issues(first, original)
        after = confirmed_issues(next_run, usable)
        if not rows:
            status = "missing"
        elif repeats:
            status = "failed_again"
        elif len(usable) != len(rows) or passed != len(rows) or passed < minimum:
            status = "incomplete"
        else:
            status = "checked_this_round"
        output.append(
            dict(
                condition=condition,
                required=minimum,
                recorded=len(rows),
                checked=passed,
                failed=repeats,
                excluded=len(rows) - len(usable),
                status=status,
                original_ids=" | ".join(r.uid for r in original),
                retest_ids=" | ".join(r.uid for r in rows),
                original_issues=" ".join(sorted(before)),
                next_issues=" ".join(sorted(after)),
                repeat_issues=" ".join(sorted(before & after)),
                repeat_logged=" ".join(sorted(logged(original) & logged(usable))),
            )
        )
    return output, pending


def followup(first: Verdict, next_run: Verdict) -> list[dict[str, str | int]]:
    return retest_details(first, next_run)[0]
