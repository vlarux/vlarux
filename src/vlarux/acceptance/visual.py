"""Sample the camera near physical transitions. No labels, audio, or video length as features."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import av
import numpy as np

from .models import Trial

Frames = dict[int, np.ndarray]


def thumbnail(image: av.VideoFrame) -> np.ndarray:
    return image.reformat(width=32, height=24, format="rgb24", interpolation="AREA").to_ndarray()


def scene(image: av.VideoFrame) -> np.ndarray:
    height = round(320 * image.height / image.width)
    if not 64 <= height <= 640:
        raise ValueError("Unexpected scene aspect ratio")
    return image.reformat(
        width=320, height=height, format="rgb24", interpolation="AREA"
    ).to_ndarray()


def read_views(
    root: Path,
    requests: Iterable[tuple[Trial, set[int]]],
    *,
    consume: Callable[[str, Frames], None] | None = None,
) -> dict[str, Frames]:
    """Decode each shard once. Require a real, aligned PTS for every requested frame."""
    groups: dict[Path, list[tuple[Trial, set[int]]]] = {}
    out: dict[str, Frames] = {}
    for t, wanted in requests:
        out[t.uid] = {}
        if not t.video:
            raise ValueError(f"{t.uid}: video required for camera scoring")
        path = (root / t.video).resolve(strict=True)
        if not path.is_relative_to(root.resolve()) or not path.is_file():
            raise ValueError(f"{t.uid}: expected a local video under the video root")
        groups.setdefault(path, []).append((t, wanted | {0, t.frames - 1}))

    def decode(path: Path) -> None:
        items = groups[path]
        remaining = {t.uid: len(positions) for t, positions in items}
        with av.open(str(path), options={"protocol_whitelist": "file"}) as f:
            if len(f.streams.video) != 1:
                raise ValueError(f"{path}: specify a single camera stream")
            stream = f.streams.video[0]
            stream.thread_count = 2
            rate = float(stream.average_rate or 0)
            requests_at: dict[int, list[tuple[str, int]]] = {}
            for trial, positions in items:
                if abs(rate - trial.fps) > 0.001 * trial.fps:
                    raise ValueError(f"{trial.uid}: camera and gripper frame rates differ")
                start = trial.offset_s * rate
                if abs(start - round(start)) > 0.1:
                    raise ValueError(f"{trial.uid}: video start not aligned to a frame")
                for i in positions:
                    if not 0 <= i < trial.frames:
                        raise ValueError(f"{trial.uid}: invalid camera sample")
                    requests_at.setdefault(round(start) + i, []).append((trial.uid, i))
            origin = stream.start_time or 0
            for frame in f.decode(stream):
                if frame.pts is None or frame.time_base is None:
                    raise ValueError(f"{path}: missing presentation time")
                tick = float((frame.pts - origin) * frame.time_base) * rate
                pos = round(tick)
                if pos in requests_at:
                    if abs(tick - pos) > 0.1:
                        raise ValueError(f"{path}: inconsistent frame timing")
                    rgb = scene(frame) if consume else thumbnail(frame)
                    for uid, i in requests_at.pop(pos):
                        out[uid][i] = rgb
                        remaining[uid] -= 1
                        if consume and remaining[uid] == 0:
                            consume(uid, out[uid])
                            out[uid] = {}
                    if not requests_at:
                        break
            if requests_at:
                raise ValueError(f"{path}: missing requested frame {min(requests_at)}")

    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(decode, groups))
    return out


def fingerprint(images: Frames) -> str:
    h = hashlib.sha256()
    for pos, image in sorted(images.items()):
        h.update(pos.to_bytes(8, "big"))
        h.update(image.tobytes())
    return h.hexdigest()


def change(a: np.ndarray, b: np.ndarray) -> float:
    # Compensate global illumination, pool changed regions so a stationary table
    # cannot dominate a moving wrist. Use the same statistic for all cameras.
    delta = a.astype(np.float32) - b
    delta -= np.median(delta, axis=(0, 1))
    tiles = np.abs(delta).reshape(6, 4, 8, 4, 3).mean(axis=(1, 3, 4))
    return float(np.sort(tiles.ravel())[-8:].mean())


def revisit(before: np.ndarray, middle: np.ndarray, after: np.ndarray) -> float:
    """Evidence of returning to a similar view after movement, not object identity."""
    travel = min(change(before, middle), change(after, middle))
    if travel <= 8:
        return 0.0
    return max(0.0, 1.0 - (change(before, after) + 4) / travel)
