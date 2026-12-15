"""Find one review window by comparing motion with complete nominal demonstrations."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import median_filter, uniform_filter1d
from scipy.signal import find_peaks
from scipy.spatial import cKDTree

FPS = 30
STRIDE = 3
WINDOW = 2 * FPS
METHODS = ("frames", "closes", "speed", "grip", "pose", "context")


@dataclass(frozen=True)
class Record:
    q: np.ndarray
    u: np.ndarray

    def __post_init__(self) -> None:
        if (
            self.q.ndim != 2
            or self.q.shape != self.u.shape
            or self.q.shape[1] != 6
            or len(self.q) < WINDOW
        ):
            raise ValueError("Expected at least two seconds of 6 joint readings and commands")
        if not np.isfinite(self.q).all() or not np.isfinite(self.u).all():
            raise ValueError("Non-finite readings")


@dataclass(frozen=True)
class Match:
    peak: float
    focus: int


@dataclass(frozen=True)
class Scale:
    value: np.ndarray
    lag: np.ndarray

    @classmethod
    def from_reference(cls, train: list[Record]) -> Scale:
        q = np.concatenate([x.q for x in train])
        drift = np.abs(q - np.concatenate([x.u for x in train]))
        scale = np.maximum(8.0, np.percentile(q, 95, axis=0) - np.percentile(q, 5, axis=0))
        err = np.maximum(1.0, np.percentile(drift, 95, axis=0))
        return cls(scale, err)

    def encode(self, r: Record) -> dict[str, np.ndarray]:
        q = median_filter(r.q, size=(5, 1))
        p = q / self.value
        p[:, 5] *= 1.5
        ticks = np.arange(0, len(p), STRIDE)
        # Center, approach and departure. Preserve early movements up to and including a failed close.
        lo = p[np.maximum(0, ticks - FPS // 2)]
        hi = p[np.minimum(len(p) - 1, ticks + FPS // 2)]
        center = p[ticks]
        path = np.cumsum(np.abs(np.diff(p, axis=0, prepend=p[:1])), axis=0)
        length = (
            path[np.minimum(len(p) - 1, ticks + FPS // 2)] - path[np.maximum(0, ticks - FPS // 2)]
        )
        err = uniform_filter1d((r.q - r.u) / self.lag, 9, axis=0, mode="nearest")[ticks]
        blocks = (center, 0.5 * lo, 0.5 * hi, 0.35 * length, 0.14 * err)
        return {
            "pose": center,
            "grip": np.column_stack([b[:, 5] for b in blocks]),
            "context": np.column_stack(blocks),
        }


@dataclass(frozen=True)
class Neighbors:
    tree: cKDTree
    typical: float
    high: float

    @classmethod
    def fit(cls, groups: list[np.ndarray]) -> Neighbors:
        if len(groups) < 5:
            raise ValueError("Use at least five independent references")
        held = []
        for index, values in enumerate(groups):
            other = np.concatenate([v for i, v in enumerate(groups) if i != index])
            held.append(cls.distances(cKDTree(other), values))
        base, high = np.percentile(np.concatenate(held), [50, 95])
        return cls(cKDTree(np.concatenate(groups)), float(base), max(1e-6, float(high - base)))

    @staticmethod
    def distances(tree: cKDTree, values: np.ndarray) -> np.ndarray:
        dist, _ = tree.query(values, k=3)
        return np.asarray(uniform_filter1d(dist.mean(axis=1), 5, mode="nearest"))

    def score(self, values: np.ndarray) -> Match:
        dist = (self.distances(self.tree, values) - self.typical) / self.high
        index = int(np.argmax(dist))
        return Match(float(dist[index]), index * STRIDE)


@dataclass(frozen=True)
class Library:
    scale: Scale
    indexes: dict[str, Neighbors]

    @classmethod
    def fit(cls, records: list[Record]) -> Library:
        if len(records) < 5:
            raise ValueError("Insufficient reference demonstrations")
        scale = Scale.from_reference(records)
        train = [scale.encode(r) for r in records]
        return cls(scale, {k: Neighbors.fit([r[k] for r in train]) for k in train[0]})

    def screen(self, r: Record) -> dict[str, Match]:
        features = self.scale.encode(r)
        by_method = {k: idx.score(features[k]) for k, idx in self.indexes.items()}
        q = median_filter(r.q, size=(5, 1))
        velocity = np.linalg.norm(
            np.diff(q / self.scale.value, axis=0, prepend=q[:1] / self.scale.value), axis=1
        )
        speed = uniform_filter1d(velocity, 9, mode="nearest")
        contractions = find_peaks(
            -q[:, 5], prominence=0.2 * self.scale.value[5], distance=FPS // 2
        )[0]
        return {
            **by_method,
            "speed": Match(float(speed.max()), int(speed.argmax())),
            "closes": Match(float(len(contractions)), -1),
            "frames": Match(float(len(q)), -1),
        }
