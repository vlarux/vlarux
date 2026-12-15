"""Recover copies and exact subclips in a single collection. Never merge near neighbors."""

from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .models import Model, Text


class Origins(Model):
    namespace: Text
    origins: dict[str, Text]
    training_sources: list[Text] | None
    short_or_static: list[int]


def exact_parents(
    observations: np.ndarray, actions: np.ndarray, starts: np.ndarray, min_frames: int = 30
) -> np.ndarray:
    """Find identical or embedded clips without consulting lineage, scores or timestamps.

    Index candidate starts by the exact bytes of the first joint state + action.
    Confirm the entire sequence inside one recording, preferring the longest match.
    Ties go to the earlier record. Do not use constant or subsecond traces as evidence.
    """
    if observations.dtype != np.float32 or actions.dtype != np.float32:
        raise ValueError("Expected raw float32 telemetry. Do not round streams for exact matching.")
    rows = np.ascontiguousarray(np.column_stack((observations, actions)), dtype="<f4")
    if not np.isfinite(rows).all():
        raise ValueError("Nonfinite signals cannot be matched exactly")
    rows[rows == 0] = 0  # normalize negative zero
    ends = np.r_[starts[1:], len(rows)]
    ids = np.arange(len(starts))
    keys = rows.view(np.dtype((np.void, rows.strides[0]))).ravel()
    candidates: dict[bytes, list[int]] = {keys[k].tobytes(): [] for k in starts}
    for pos, key in enumerate(keys):
        hits = candidates.get(key.tobytes())
        if hits is not None:
            hits.append(pos)
    for i, (a, b) in enumerate(zip(starts, ends, strict=True)):
        if b - a < min_frames or np.all(rows[a:b] == rows[a]):
            continue
        for pos in candidates[keys[a].tobytes()]:
            j = int(np.searchsorted(starts, pos, side="right")) - 1
            if pos + b - a > ends[j] or (ends[j] - starts[j], -j) <= (
                ends[ids[i]] - starts[ids[i]],
                -ids[i],
            ):
                continue
            if np.array_equal(rows[a:b], rows[pos : pos + b - a]):
                ids[i] = j
    return ids


def audit_sources(root: Path, namespace: str, training: list[int] | None, fps: int) -> Origins:
    if fps < 1:
        raise ValueError("A positive frame rate is required")
    cols = ["episode_index", "frame_index", "observation.state", "action"]
    parts = [pq.read_table(f, columns=cols) for f in sorted((root / "data").rglob("*.parquet"))]
    if not parts:
        raise ValueError("Expected a data directory with Parquet files")
    data = pa.concat_tables(parts)
    ep = data["episode_index"].to_numpy()
    if not len(ep) or ep.dtype.kind not in "iu" or ep.min() < 0:
        raise ValueError("Nonnegative integer episode indices required")
    starts = np.flatnonzero(np.r_[True, ep[1:] != ep[:-1]])
    ids = ep[starts].tolist()
    if len(set(ids)) != len(ids) or (training and not set(training) <= set(ids)):
        raise ValueError("Non-contiguous or missing source IDs")
    ends = np.r_[starts[1:], len(ep)]
    if not np.array_equal(
        data["frame_index"].to_numpy(), np.arange(len(ep)) - np.repeat(starts, ends - starts)
    ):
        raise ValueError("Missing or reordered source frames")
    signals = []
    for name in cols[2:]:
        array = data[name].combine_chunks()
        if array.null_count or not (
            pa.types.is_list(array.type) or pa.types.is_fixed_size_list(array.type)
        ):
            raise ValueError(f"{name}: expected a complete vector per frame")
        if (
            not pa.types.is_fixed_size_list(array.type)
            and len(set(array.value_lengths().to_pylist())) != 1
        ):
            raise ValueError(f"{name}: inconsistent vector lengths")
        signals.append(array.flatten().to_numpy().reshape(len(ep), -1))
    parents = exact_parents(signals[0], signals[1], starts, fps)
    groups = {str(i): f"{namespace}/{ids[p]}" for i, p in zip(ids, parents, strict=True)}
    skipped = [
        i
        for i, a, b in zip(ids, starts, ends, strict=True)
        if b - a < fps or all(np.all(x[a:b] == x[a]) for x in signals)
    ]
    return Origins(
        namespace=namespace,
        origins=groups,
        training_sources=sorted({groups[str(i)] for i in training})
        if training is not None
        else None,
        short_or_static=skipped,
    )
