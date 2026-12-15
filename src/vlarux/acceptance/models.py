"""Versioned data contracts for offline screening and retest."""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    model_serializer,
    model_validator,
)

from .signals import Grip

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Vote = Literal["retry", "clear", "uncertain"]
Finding = Literal[
    "failed",
    "outcome_missing",
    "assisted",
    "control_missing",
    "late",
    "retry_logged",
    "signal_missing",
    "source_missing",
    "training_overlap",
    "duplicate_source",
    "duplicate_trace",
]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Protocol(Model):
    station: Text
    task: Text
    procedure: Text
    grip: Grip | None = None
    mode: Literal["duration", "signals"] = "duration"
    limit_s: float | None = Field(default=None, gt=0)
    require_autonomy: bool = False
    first_try: bool = True
    require_origin: bool = False
    repeats: int = Field(default=1, ge=1)
    fraction: float = Field(default=0.25, gt=0, le=1)
    audit: int = Field(default=1, ge=0)

    @model_validator(mode="after")
    def check(self) -> Protocol:
        if self.mode == "signals" and not self.grip:
            raise ValueError("Signal ranking requires calibrated gripper thresholds")
        return self


class Trial(Model):
    uid: Text
    condition: Text
    source: Text | None = None
    success: bool | None
    fps: float = Field(gt=0, le=10000)
    frames: int = Field(ge=1)
    gripper: list[float] | None = None
    control: list[bool] | None = None
    attempts: int | None = Field(default=None, ge=1)
    video: Text | None = None
    offset_s: float = Field(default=0, ge=0)

    @model_validator(mode="after")
    def check(self) -> Trial:
        for key, data in [("gripper", self.gripper), ("control", self.control)]:
            if data is not None and len(data) != self.frames:
                raise ValueError(f"{self.uid}: {key} length must equal frames")
        if self.offset_s and not self.video:
            raise ValueError("offset_s requires video")
        return self


class Batch(Model):
    format: Literal["vlarux.batch/1"]
    batch: Text
    version: Text
    protocol: Protocol
    training_sources: list[Text] | None = None
    trials: list[Trial] = Field(min_length=1)

    @model_validator(mode="after")
    def check(self) -> Batch:
        if len({t.uid for t in self.trials}) != len(self.trials):
            raise ValueError("Trial IDs must be unique")
        if self.protocol.require_origin and self.training_sources is None:
            raise ValueError("Provide the training source manifest, even if empty")
        return self


class Record(Model):
    uid: Text
    source: Text | None
    trace: Text | None
    condition: Text
    success: bool | None
    seconds: float
    fps: float
    attempts: int | None
    interventions: list[list[int]] | None
    findings: list[Finding]
    events: list[int]
    score: int
    lane: Literal["required", "priority", "audit", "remaining"]
    video: Text | None
    offset_s: float
    duration_rank: int = 0
    signal_rank: int = 0


class Report(Model):
    format: Literal["vlarux.review/1", "vlarux.review/2"] = "vlarux.review/1"
    batch: Text
    version: Text
    protocol: Protocol
    training_checked: bool
    input_sha256: str
    records: list[Record]


class Transfer(Model):
    """First observed loss of control, independent of any retry or final outcome."""

    state: Literal["drop", "miss", "held", "unclear"]
    frame: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def check(self) -> Transfer:
        if (self.frame is not None) != (self.state in {"drop", "miss"}):
            raise ValueError("Only a witnessed drop or miss requires a frame")
        return self


class Judgment(Model):
    result: Vote
    note: Text
    transfer: Transfer | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        # Legacy ballot and verdict hashes must survive a round trip.
        data: dict[str, object] = handler(self)
        if self.transfer is None:
            data.pop("transfer", None)
        return data


class Ballot(Model):
    report_sha256: Text
    reviewer: Text
    votes: dict[Text, Judgment]


class Panel(Model):
    reviewers: list[Ballot]
    owner: Text
    rulings: dict[Text, Judgment]


class Verdict(Panel):
    report: Report
    results: dict[str, Literal["retest", "checked", "unresolved", "not_reviewed"]]


def digest(model: BaseModel) -> str:
    value = json.dumps(
        model.model_dump(mode="json"),
        sort_keys=True,
        allow_nan=False,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(value.encode()).hexdigest()
