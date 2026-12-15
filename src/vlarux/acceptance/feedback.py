"""Local, versioned re-ranking. Only a separate owner-approved challenge can promote a fit."""

from __future__ import annotations

from collections import defaultdict
from typing import Literal

import numpy as np
from pydantic import Field, SerializerFunctionWrapHandler, model_serializer, model_validator
from scipy.optimize import minimize
from scipy.special import expit
from scipy.stats import binomtest

from .adaptive import PRIOR, Features, Origin, Profile, independent
from .engine import verify
from .models import Model, Text, Verdict, digest
from .timing import TimingTest
from .tracking import TRANSPORT_PRIOR, Trace, Tracker


class Evidence(Model):
    format: Literal["vlarux.observations/1", "vlarux.observations/2", "vlarux.observations/3"] = (
        "vlarux.observations/1"
    )
    profile: Profile
    protocol_hash: Text
    input_hash: Text
    origin: Origin
    policy: str | None
    features: dict[str, Features]
    tracker: Tracker | None = None
    tracks: dict[str, Trace] | None = None
    timing: TimingTest | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        # Preserve the exact hash of existing evidence and ballots.
        data: dict[str, object] = handler(self)
        if self.tracker is None:
            data.pop("tracker", None)
            data.pop("tracks", None)
        if self.timing is None:
            data.pop("timing", None)
        return data

    @model_validator(mode="after")
    def aligned(self) -> Evidence:
        if (self.format == "vlarux.observations/3") != (self.timing is not None):
            raise ValueError("Only observations/3 requires timing checks")
        if self.timing and (not self.tracks or self.timing.runs.keys() != self.tracks.keys()):
            raise ValueError("Incomplete timing checks for tracked batch")
        if self.format == "vlarux.observations/1":
            if self.tracker or self.tracks is not None:
                raise ValueError("Tracking requires observations/2")
        elif (
            not self.tracker
            or not self.tracks
            or self.tracker.profile != digest(self.profile)
            or self.tracks.keys() != self.features.keys()
            or any(x.view_hash is None for x in self.features.values())
        ):
            raise ValueError("Incomplete or mismatched tracking evidence")
        return self

    def calibration(self) -> str:
        return digest(self.tracker or self.profile)

    def vector(self, uid: str) -> list[float]:
        return self.features[uid].vector() + (self.tracks[uid].vector() if self.tracks else [])

    def combined(self, uid: str) -> float:
        return self.features[uid].fusion() + (self.tracks[uid].adjustment() if self.tracks else 0.0)


class Example(Model):
    uid: Text
    vector: list[float] = Field(min_length=5, max_length=8)
    positive: bool
    seconds: float
    condition: Text
    current: int


class History(Model):
    evidence: Text
    verdict: Text
    origin: Origin
    rows: list[Example]


class Candidate(Model):
    format: Literal["vlarux.candidate/1"] = "vlarux.candidate/1"
    profile: Text
    protocol: Text
    vision: bool
    parent: str | None
    history: list[History] = Field(min_length=1)
    weights: list[float] = Field(min_length=5, max_length=8)

    @model_validator(mode="after")
    def dimensions(self) -> Candidate:
        if len(self.weights) not in (5, 8) or any(
            len(r.vector) != len(self.weights) for h in self.history for r in h.rows
        ):
            raise ValueError("Incompatible ranking features")
        return self


class Comparison(Model):
    wins: int
    losses: int
    hits: int
    baseline_hits: int
    budget: int
    p_value: float
    degraded: list[str]


class Challenge(Model):
    candidate: Text
    control: str | None
    validation: History
    against_duration: Comparison
    against_current: Comparison
    accepted: bool
    owner: Text


class Policy(Model):
    format: Literal["vlarux.policy/1"] = "vlarux.policy/1"
    candidate: Candidate
    challenge: Challenge
    approved_by: Text
    seal: Text


def fit(rows: list[Example]) -> list[float]:
    """Regularized logistic ranker. No source ID, intervention or outcome predictors."""
    y = np.asarray([r.positive for r in rows], dtype=float)
    if len(rows) < 12 or min(y.sum(), len(y) - y.sum()) < 3:
        raise ValueError("Need at least 12 reviewed successes including three of each class")
    x = np.asarray([r.vector for r in rows])
    x = x - x.mean(axis=0)
    # Retain a weak prior for motion when examples are scarce.
    if x.shape[1] not in (5, 8):
        raise ValueError("Unexpected ranking feature count")
    prior = np.asarray(PRIOR + TRANSPORT_PRIOR if x.shape[1] == 8 else PRIOR)

    def loss(w: np.ndarray) -> tuple[float, np.ndarray]:
        z = x @ w[1:] + w[0]
        d = w[1:] - prior
        err = expit(z) - y
        return float(np.sum(np.logaddexp(0, z) - y * z) + 0.5 * d @ d), np.r_[
            err.sum(), x.T @ err + d
        ]

    result = minimize(loss, np.r_[0.0, prior], jac=True, method="L-BFGS-B")
    if not result.success or not np.isfinite(result.x).all():
        raise ValueError(f"Ranker did not converge: {result.message}")
    return [round(float(w), 10) for w in result.x[1:]]


def history(e: Evidence, v: Verdict) -> History:
    verify(v)
    r = v.report
    if (
        r.input_sha256 != digest(e)
        or r.batch != e.origin.batch
        or digest(r.protocol) != e.protocol_hash
    ):
        raise ValueError("Evidence and decision do not belong to the same review")
    if set(e.features) != {x.uid for x in r.records}:
        raise ValueError("Feature IDs do not match the reviewed records")
    rows = []
    for record in r.records:
        if not record.success:
            continue
        uid = record.uid
        if v.results[uid] in ("not_reviewed", "unresolved") or set(record.findings).intersection(
            {
                "signal_missing",
                "duplicate_source",
                "duplicate_trace",
                "training_overlap",
                "source_missing",
                "control_missing",
            }
        ):
            raise ValueError(f"{uid}: incomplete or contaminated success labels")
        vote = v.rulings.get(uid, v.reviewers[0].votes[uid]).result
        if vote == "uncertain" or (vote == "clear" and "retry_logged" in record.findings):
            raise ValueError(f"{uid}: unresolved retry label")
        rows.append(
            Example(
                uid=uid,
                vector=e.vector(uid),
                positive=vote == "retry",
                seconds=record.seconds,
                condition=record.condition,
                current=record.score,
            )
        )
    if not rows:
        raise ValueError("No successful recordings to evaluate")
    return History(evidence=digest(e), verdict=digest(v), origin=e.origin, rows=rows)


def compatible(c: Candidate, e: Evidence) -> None:
    if (
        c.profile != e.calibration()
        or len(c.weights) != (8 if e.tracker else 5)
        or c.protocol != e.protocol_hash
        or any((x.view_hash is not None) != c.vision for x in e.features.values())
    ):
        raise ValueError("Calibration, camera mode or acceptance protocol changed")
    for h in c.history:
        independent(h.origin, e.origin)


def learn(e: Evidence, v: Verdict, previous: Candidate | None = None) -> Candidate:
    hist = []
    if previous:
        compatible(previous, e)
        hist.extend(previous.history)
    hist.append(history(e, v))
    return Candidate(
        profile=e.calibration(),
        protocol=e.protocol_hash,
        vision=all(x.view_hash is not None for x in e.features.values()),
        parent=digest(previous) if previous else None,
        history=hist,
        weights=fit([x for h in hist for x in h.rows]),
    )


def score(weights: list[float], vector: list[float]) -> int:
    return round(sum(x * y for x, y in zip(weights, vector, strict=True)) * 1_000_000)


def compare(
    rows: list[Example], weights: list[float], fraction: float, duration: bool
) -> Comparison:
    by_group: dict[str, list[Example]] = defaultdict(list)
    for r in rows:
        by_group[r.condition].append(r)
    wins = losses = hits = base = budget = 0
    degraded = []
    for condition, group in sorted(by_group.items()):
        k = max(1, int(fraction * len(group)))
        budget += k

        def key(x: Example, proposed: bool) -> tuple[int, float, str]:
            rank = score(weights, x.vector) if proposed else (0 if duration else x.current)
            return -rank, -x.seconds, x.uid.zfill(32) if x.uid.isdecimal() else x.uid

        a = {x.uid for x in sorted(group, key=lambda x: key(x, True))[:k] if x.positive}
        b = {x.uid for x in sorted(group, key=lambda x: key(x, False))[:k] if x.positive}
        if len(a) < len(b):
            degraded.append(condition)
        wins += len(a - b)
        losses += len(b - a)
        hits += len(a)
        base += len(b)
    p = (
        float(binomtest(wins, wins + losses, alternative="greater").pvalue)
        if wins + losses
        else 1.0
    )
    return Comparison(
        wins=wins,
        losses=losses,
        hits=hits,
        baseline_hits=base,
        budget=budget,
        p_value=p,
        degraded=degraded,
    )


def challenge(c: Candidate, e: Evidence, v: Verdict) -> Challenge:
    compatible(c, e)
    h = history(e, v)
    a, b = [compare(h.rows, c.weights, v.report.protocol.fraction, flag) for flag in (True, False)]
    ok = len(h.rows) >= 30 and all(
        x.hits > x.baseline_hits and x.p_value <= 0.05 and not x.degraded for x in [a, b]
    )
    return Challenge(
        candidate=digest(c),
        control=e.policy,
        validation=h,
        against_duration=a,
        against_current=b,
        accepted=ok,
        owner=v.owner,
    )


def approve(c: Candidate, e: Evidence, v: Verdict, test: Challenge, owner: str) -> Policy:
    if test != challenge(c, e, v) or not test.accepted or test.owner != owner.strip():
        raise ValueError(
            "Approval requires a passing independent comparison and its decision owner"
        )
    return Policy(candidate=c, challenge=test, approved_by=owner.strip(), seal=digest(test))


def validate_policy(policy: Policy, e: Evidence) -> None:
    test = policy.challenge
    c = policy.candidate
    if (
        digest(test) != policy.seal
        or digest(c) != test.candidate
        or not test.accepted
        or test.owner != policy.approved_by
    ):
        raise ValueError("Invalid approved policy or comparison digest")
    compatible(c, e)
    independent(test.validation.origin, e.origin)
