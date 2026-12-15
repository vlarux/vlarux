"""Tactile and movement features for an offline, held-out object study."""

from __future__ import annotations

import io
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from PIL import Image
from scipy.ndimage import uniform_filter1d
from scipy.optimize import minimize
from scipy.special import expit

METHODS = ("speed", "loss", "motion", "touch", "joint")
LEARNED = ("motion", "touch", "joint")


def contact_delta(images: list[bytes]) -> np.ndarray:
    """One changing contact surface. Never add unsigned sensor bytes before casting."""

    @lru_cache(256)
    def decode(raw: bytes) -> np.ndarray:
        with Image.open(io.BytesIO(raw)) as im:
            if im.format != "PNG" or im.mode != "RGB" or max(im.size) > 32:
                raise ValueError("Check tactile encoding")
            return np.asarray(im, dtype=np.float32).reshape(-1)

    pixels = np.stack([decode(raw) for raw in images])
    delta = pixels - np.median(pixels[:12], axis=0)
    return np.max(np.abs(delta), axis=1).astype(np.float64)


def at(x: np.ndarray, frames: int) -> np.ndarray:
    return x[np.clip(np.arange(len(x)) + frames, 0, len(x) - 1)]


def spread(values: np.ndarray) -> np.ndarray:
    """Preserve weak distributed changes and the most active channels."""
    x = np.sort(np.abs(values), axis=1)
    return np.column_stack([x.mean(axis=1), x[:, -3:].mean(axis=1), x[:, -1]])


def context(x: np.ndarray) -> np.ndarray:
    s = uniform_filter1d(x, 5, axis=0, mode="nearest")
    return np.column_stack([at(s, i) for i in (-15, -6, 0, 6, 15)])


def features(q: np.ndarray, u: np.ndarray, pressure: np.ndarray) -> dict[str, np.ndarray]:
    n = len(q)
    if n < 60 or q.shape != (n, 26) or u.shape != q.shape or pressure.shape != (n, 34):
        raise ValueError("Unexpected sensor shape")
    if not all(np.isfinite(v).all() for v in (q, u, pressure)):
        raise ValueError("Non-finite sensor")
    moving = at(q, 3) - at(q, -3)
    command = at(u, 3) - at(u, -3)
    mismatch = q - u
    motion = context(
        np.column_stack(
            [
                spread(moving),
                spread(command),
                spread(mismatch),
                spread(at(mismatch, 3) - at(mismatch, -3)),
                spread(moving - command),
                spread(at(q, 9) - at(q, -9)),
            ]
        )
    )
    touch = uniform_filter1d(pressure, 5, axis=0, mode="nearest")
    diff = at(touch, 4) - at(touch, -4)
    contact = context(
        np.column_stack(
            [
                spread(touch),
                spread(np.maximum(diff, 0)),
                spread(np.minimum(diff, 0)),
                (touch > 15).sum(axis=1),
                (touch > 50).sum(axis=1),
            ]
        )
    )
    return {
        "motion": motion,
        "touch": contact,
        "joint": np.column_stack([motion, contact]),
        "speed": np.linalg.norm(moving, axis=1),
        "loss": np.maximum(-diff, 0).sum(axis=1),
    }


@dataclass(frozen=True)
class Model:
    mean: np.ndarray
    sd: np.ndarray
    weights: np.ndarray

    def __call__(self, x: np.ndarray) -> np.ndarray:
        z = np.clip((x - self.mean) / self.sd, -6, 6)
        return np.asarray(expit(z @ self.weights[1:] + self.weights[0]))


def fit(x: np.ndarray, y: np.ndarray) -> Model:
    if len(x) != len(y) or y.dtype != bool or not 0 < y.sum() < len(y):
        raise ValueError("Training needs both labels and matching samples")
    mu = x.mean(axis=0)
    sd = x.std(axis=0)
    sd[sd < 1e-6] = 1
    z = np.column_stack([np.ones(len(x)), np.clip((x - mu) / sd, -6, 6)])
    w = np.where(y, 0.5 / y.sum(), 0.5 / (~y).sum())

    def objective(a: np.ndarray) -> tuple[float, np.ndarray]:
        logit = z @ a
        reg = 0.01 * a
        reg[0] = 0
        loss = w @ (np.logaddexp(0, logit) - y * logit) + 0.5 * (reg @ a)
        return float(loss), z.T @ (w * (expit(logit) - y)) + reg

    out = minimize(
        objective,
        np.zeros(z.shape[1]),
        method="L-BFGS-B",
        jac=True,
        options={"ftol": 1e-11, "gtol": 1e-7, "maxiter": 500},
    )
    if not out.success:
        raise ValueError(f"Contact fit did not converge: {out.message}")
    return Model(mu, sd, out.x)


def peak(x: np.ndarray) -> tuple[float, int]:
    v = uniform_filter1d(x, 9, mode="nearest")
    frame = int(np.argmax(v))
    return round(float(v[frame]), 7), frame
