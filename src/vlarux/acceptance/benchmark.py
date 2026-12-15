"""Measure additional issues found among apparent successes, after mandatory checks."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple

from .models import Judgment, Record, Report, Verdict


class Result(NamedTuple):
    condition: str
    budget: int
    signal_hits: int
    duration_hits: int
    unjudged_or_unclear: int
    winner: str
    eligible_successes: int
    required_successes: int
    shared_slots: int
    signal_only_hits: int
    duration_only_hits: int
    outside_confirmed: int
    outside_unclear: int
    signal_seconds: float
    duration_seconds: float
    signal_min_hits: int
    signal_max_hits: int
    duration_min_hits: int
    duration_max_hits: int


def budget(size: int, fraction: float) -> int:
    return max(1, int(size * fraction)) if size else 0


def eligible(row: Record) -> bool:
    return row.success is True and not row.findings and row.lane != "required"


def limits(ranked: list[tuple[int, float, bool | None]], k: int) -> tuple[int, int]:
    """Possible hits if the final tied block is reordered. Unjudged rows may be positive."""
    if not k:
        return 0, 0
    boundary = ranked[k - 1][:2]
    fixed = [flag for score, seconds, flag in ranked if (score, seconds) > boundary]
    tied = [flag for score, seconds, flag in ranked if (score, seconds) == boundary]
    take = k - len(fixed)
    return (
        fixed.count(True) + max(0, take - (len(tied) - tied.count(True))),
        len(fixed) - fixed.count(False) + min(take, len(tied) - tied.count(False)),
    )


def label(judgment: Judgment | None, transfer: bool) -> bool | None:
    if judgment is None:
        return None
    if transfer:
        t = judgment.transfer
        return None if not t or t.state == "unclear" else t.state in ("miss", "drop")
    return None if judgment.result == "uncertain" else judgment.result == "retry"


@dataclass(frozen=True)
class Sample:
    condition: str
    excluded: int
    signals: list[Record]
    duration: list[Record]
    k: int

    @property
    def selections(self) -> tuple[set[str], set[str]]:
        return ({x.uid for x in self.signals[: self.k]}, {x.uid for x in self.duration[: self.k]})

    def membership(self) -> dict[str, str]:
        a, b = self.selections
        labels = {
            (True, True): "both",
            (True, False): "signals",
            (False, True): "duration",
            (False, False): "neither",
        }
        return {x.uid: labels[x.uid in a, x.uid in b] for x in self.signals}

    def result(self, v: Verdict, *, transfer: bool = False) -> Result:
        a, b = self.selections
        actual = {
            x.uid: label(v.rulings.get(x.uid, v.reviewers[0].votes.get(x.uid)), transfer)
            for x in self.signals
        }
        positive = {uid for uid, value in actual.items() if value}
        missing = {uid for uid, value in actual.items() if value is None}
        unknown = len((a | b) & missing)
        lo, hi = limits([(x.score, x.seconds, actual[x.uid]) for x in self.signals], self.k)
        low, high = limits([(0, x.seconds, actual[x.uid]) for x in self.duration], self.k)
        winner = "unverified"
        if self.k and not unknown:
            if lo > high:
                winner = "signals"
            elif low > hi:
                winner = "duration"
            elif len(a & positive) == len(b & positive):
                winner = "tie"
        return Result(
            self.condition,
            self.k,
            len(a & positive),
            len(b & positive),
            unknown,
            winner,
            len(self.signals),
            self.excluded,
            len(a & b),
            len((a - b) & positive),
            len((b - a) & positive),
            len(positive - (a | b)),
            len(missing - (a | b)),
            round(sum(x.seconds for x in self.signals[: self.k]), 3),
            round(sum(x.seconds for x in self.duration[: self.k]), 3),
            lo,
            hi,
            low,
            high,
        )


def samples(report: Report) -> Iterable[Sample]:
    groups: dict[str, list[Record]] = defaultdict(list)
    for r in report.records:
        if r.success:
            groups[r.condition].append(r)
    for condition, group in sorted(groups.items()):
        pool = [r for r in group if eligible(r)]
        yield Sample(
            condition,
            len(group) - len(pool),
            sorted(pool, key=lambda r: r.signal_rank),
            sorted(pool, key=lambda r: r.duration_rank),
            budget(len(pool), report.protocol.fraction) if report.protocol.grip else 0,
        )
