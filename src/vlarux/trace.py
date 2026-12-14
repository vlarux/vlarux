from __future__ import annotations

import contextlib
import json
import math
import os
import re
import shutil
import threading
import uuid
import warnings
import weakref
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import TracebackType
from typing import Any

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from PIL import Image

from vlarux.json_utils import sanitize_json_value

_MAX_IMAGE_DIM = 4096
_MAX_IMAGE_PIXELS = 16_777_216
_WINDOWS_RESERVED_STEMS = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_CTRL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_RECORDING_MARKER = ".vlarux_recording"


def _reject_bool_numeric(val: Any, name: str) -> None:
    if isinstance(val, bool):
        raise ValueError(f"{name} must be a number, not bool (got {val!r}).")


def _validate_fps(val: Any, name: str = "fps") -> float:
    _reject_bool_numeric(val, name)
    try:
        fv = float(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a positive finite number (got {val!r}).") from exc
    if not math.isfinite(fv) or fv < 0.1 or fv > 1000.0:
        raise ValueError(f"{name} must be a finite number in [0.1, 1000.0] (got {val!r}).")
    return fv


def _validate_nonneg_int(val: Any, name: str) -> int:
    _reject_bool_numeric(val, name)
    if isinstance(val, float) and (not math.isfinite(val) or not val.is_integer()):
        raise ValueError(f"{name} must be an integer >= 0 (got {val!r}).")
    try:
        iv = int(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer >= 0 (got {val!r}).") from exc
    if iv < 0:
        raise ValueError(f"{name} must be >= 0 (got {iv}).")
    return iv


def _validate_name_list(names: Sequence[str] | None, field_name: str) -> list[str] | None:
    if names is None:
        return None
    if isinstance(names, (str, bytes, bytearray)):
        raise ValueError(f"{field_name} must be a sequence of strings, not a single str/bytes.")
    return [str(x) for x in names]


def _safe_camera_stem(name: str) -> str:
    cleaned = "".join(ch if (ch.isascii() and (ch.isalnum() or ch in ("_", "-"))) else "_" for ch in name.strip())
    cleaned = cleaned.strip("_-")[:64]
    if not cleaned:
        cleaned = "cam"
    if cleaned.upper() in _WINDOWS_RESERVED_STEMS:
        cleaned = f"cam_{cleaned}"
    return cleaned


def _to_float_list(vec: Sequence[float] | np.ndarray, *, field_name: str = "vector") -> list[float]:
    if isinstance(vec, (str, bytes, bytearray, bool)):
        raise ValueError(f"{field_name} must be a 1D numeric sequence/array (got {type(vec).__name__}).")
    arr = np.asarray(vec)
    if arr.dtype.kind not in ("f", "i", "u"):
        raise ValueError(f"{field_name} must contain real numeric values (got dtype={arr.dtype}).")
    if arr.ndim != 1 or arr.size == 0:
        raise ValueError(f"{field_name} must be a non-empty 1D numeric array (got shape={arr.shape}).")
    return [float(x) for x in arr.astype(np.float64, copy=False).tolist()]


def _to_2d_float_matrix(mat: Sequence[Sequence[float]] | np.ndarray) -> list[list[float]]:
    if isinstance(mat, (str, bytes, bytearray, bool)):
        raise ValueError(f"chunk must be a non-empty 1D or 2D numeric array (got {type(mat).__name__}).")
    arr = np.asarray(mat)
    if arr.dtype.kind not in ("f", "i", "u"):
        raise ValueError(f"chunk must contain real numeric values (got dtype={arr.dtype}).")
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    if arr.ndim != 2 or arr.shape[0] == 0 or arr.shape[1] == 0:
        raise ValueError(f"chunk must be a non-empty 1D or 2D numeric array (got shape={arr.shape}).")
    return [[float(v) for v in row] for row in arr.astype(np.float64, copy=False).tolist()]


def _prepare_rgb_frame(cam_key: str, img: Any) -> np.ndarray:
    """Validate and convert an HxWx3/4 uint8 or float RGB image into contiguous HxWx3 uint8."""
    arr = np.asarray(img)
    if arr.dtype.kind in ("b", "c", "O", "U", "S", "V"):
        raise ValueError(f"Camera '{cam_key}' frame has unsupported dtype={arr.dtype}; expected uint8 or float RGB.")
    if arr.ndim == 3 and arr.shape[0] in (3, 4) and arr.shape[2] > 4:
        raise ValueError(
            f"Camera '{cam_key}' frame shape={arr.shape} looks like CHW; transpose to HxWx3 (HWC) before logging."
        )
    if arr.ndim != 3 or arr.shape[0] < 2 or arr.shape[1] < 2 or arr.shape[2] not in (3, 4):
        raise ValueError(f"Camera '{cam_key}' frame must be HxWx3 or HxWx4 RGB/RGBA >= 2x2 (got shape={arr.shape}).")
    h, w = int(arr.shape[0]), int(arr.shape[1])
    if h > _MAX_IMAGE_DIM or w > _MAX_IMAGE_DIM or (h * w) > _MAX_IMAGE_PIXELS:
        raise ValueError(
            f"Camera '{cam_key}' frame {w}x{h} exceeds safe limit ({_MAX_IMAGE_DIM}px max edge, {_MAX_IMAGE_PIXELS}px area)."
        )

    rgb_raw = arr[:, :, :3]
    if rgb_raw.dtype == np.uint8:
        return np.ascontiguousarray(rgb_raw, dtype=np.uint8)
    if np.issubdtype(rgb_raw.dtype, np.floating):
        arr_f = np.nan_to_num(rgb_raw.astype(np.float64, copy=False), nan=0.0, posinf=255.0, neginf=0.0)
        lo = float(np.min(arr_f))
        hi = float(np.max(arr_f))
        if lo >= 0.0 and hi <= 1.0:
            scaled = np.rint(arr_f * 255.0)
        else:
            scaled = np.rint(np.clip(arr_f, 0.0, 255.0))
        return np.ascontiguousarray(scaled, dtype=np.uint8)
    raise ValueError(
        f"Camera '{cam_key}' frame has integer dtype={rgb_raw.dtype}; convert to uint8 [0, 255] or float [0.0, 1.0]."
    )


def _close_container_safely(container: Any) -> None:
    with contextlib.suppress(Exception):
        container.close()


class _StreamingH264CameraWriter:
    """Memory-bounded streaming short-GOP Baseline H.264 writer (`-g 10 -bf 0 +faststart`) for SDK recording."""

    def __init__(self, dst: Path, width: int, height: int, fps: float, crf: int = 24) -> None:
        self.dst = dst
        self.width = max(2, int(width) - (int(width) % 2))
        self.height = max(2, int(height) - (int(height) % 2))
        self.fps = max(1, min(240, int(round(fps)))) if (math.isfinite(fps) and fps > 0) else 20
        self.crf = max(0, min(51, int(crf)))
        self.frame_count = 0
        self._closed = False
        self.dst.parent.mkdir(parents=True, exist_ok=True)
        self._container = av.open(str(self.dst), mode="w", options={"movflags": "+faststart"})
        try:
            self._stream = self._container.add_stream("libx264", rate=self.fps)
            self._stream.width = self.width
            self._stream.height = self.height
            self._stream.pix_fmt = "yuv420p"
            self._stream.options = {
                "profile": "baseline",
                "preset": "ultrafast",
                "crf": str(self.crf),
                "g": "10",
                "keyint_min": "10",
                "sc_threshold": "0",
                "bf": "0",
            }
        except BaseException:
            _close_container_safely(self._container)
            self.dst.unlink(missing_ok=True)
            raise
        self._finalizer = weakref.finalize(self, _close_container_safely, self._container)

    def write_rgb_prepared(self, rgb: np.ndarray) -> None:
        if self._closed:
            raise RuntimeError(f"Camera writer for '{self.dst.name}' is already closed.")
        if rgb.shape[0] != self.height or rgb.shape[1] != self.width:
            rgb = np.asarray(
                Image.fromarray(rgb).resize((self.width, self.height), Image.Resampling.BILINEAR),
                dtype=np.uint8,
            )
        vf = av.VideoFrame.from_ndarray(np.ascontiguousarray(rgb, dtype=np.uint8), format="rgb24")
        for pkt in self._stream.encode(vf):
            self._container.mux(pkt)
        self.frame_count += 1

    def write_rgb(self, img: np.ndarray) -> None:
        self.write_rgb_prepared(_prepare_rgb_frame(self.dst.stem, img))

    def abort(self) -> None:
        if not self._closed:
            self._closed = True
            self._finalizer.detach()
            _close_container_safely(self._container)
        self.dst.unlink(missing_ok=True)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._finalizer.detach()
        try:
            for pkt in self._stream.encode():
                self._container.mux(pkt)
        finally:
            self._container.close()


def _is_symlink_or_junction(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junc = getattr(path, "is_junction", None)
    return bool(callable(is_junc) and is_junc())


def _guard_safe_output_dir(output_dir: Path, *, overwrite: bool) -> None:
    if _is_symlink_or_junction(output_dir):
        raise ValueError(f"Refusing to write into symlink/junction path: {output_dir}")
    if output_dir.exists() and not output_dir.is_dir():
        raise ValueError(f"output_dir exists and is not a directory: {output_dir}")

    if not output_dir.exists():
        return

    is_non_empty = any(output_dir.iterdir())
    if not is_non_empty:
        return

    if not overwrite:
        raise FileExistsError(
            f"Output directory already exists and is non-empty: {output_dir}. "
            "Pass overwrite=True to replace an existing .vlarux trace."
        )

    resolved = output_dir.resolve()
    cwd = Path.cwd().resolve()
    home = Path.home().resolve()
    if resolved == resolved.parent or resolved in (home, cwd) or cwd.is_relative_to(resolved):
        raise ValueError(f"Refusing to delete protected directory: {resolved}")

    is_trace_dir = (output_dir / "vlarux_manifest.json").is_file() or (output_dir / _RECORDING_MARKER).is_file()
    if not is_trace_dir:
        raise ValueError(
            f"Refusing to delete non-trace directory '{output_dir}' "
            "(missing vlarux_manifest.json). Point TraceRecorder at a dedicated *.vlarux directory."
        )
    shutil.rmtree(output_dir)


class EpisodeRecorder:
    """Context-managed episode recorder writing `steps.parquet`, `chunks.jsonl`, and camera MP4s."""

    def __init__(
        self,
        parent: TraceRecorder,
        *,
        ep_seq: int,
        task_name: str,
        episode_index: int,
        seed: int | None,
        prompt: str | None,
        fps: float,
        action_names: list[str] | None,
        state_names: list[str] | None,
        crf: int,
    ) -> None:
        self._parent = parent
        self._ep_seq = ep_seq
        self._ep_rel = f"episodes/ep_{ep_seq:04d}"
        self._ep_dir = parent.output_dir / self._ep_rel
        self._ep_dir.mkdir(parents=True, exist_ok=True)

        self.task_name = str(task_name or "default")
        self.episode_index = episode_index
        self.seed = seed
        self.prompt = str(prompt) if prompt is not None else None
        self.fps = float(fps)
        self.action_names = list(action_names) if action_names is not None else None
        self.state_names = list(state_names) if state_names is not None else None
        self._crf = crf

        eff_act_names = self.action_names if self.action_names is not None else parent.action_names
        eff_st_names = self.state_names if self.state_names is not None else parent.state_names
        self._expected_action_dim: int | None = len(eff_act_names) if eff_act_names else None
        self._expected_state_dim: int | None = len(eff_st_names) if eff_st_names else None

        self._success: bool | None = None
        self._total_reward_override: float | None = None
        self._max_reward_override: float | None = None

        self._step_indices: list[int] = []
        self._timestamps: list[float] = []
        self._states: list[list[float] | None] = []
        self._actions: list[list[float] | None] = []
        self._rewards: list[float | None] = []
        self._dones: list[bool] = []
        self._rtts: list[float | None] = []
        self._policy_ms: list[float | None] = []
        self._server_ms: list[float | None] = []
        self._prev_ms: list[float | None] = []

        self._has_any_state = False
        self._has_any_action = False
        self._has_any_reward = False
        self._has_any_latency = False
        self._chunks_lines: list[str] = []

        self._cam_writers: dict[str, _StreamingH264CameraWriter] = {}
        self._cam_map: dict[str, str] = {}
        self._used_mp4_names_lower: set[str] = set()
        self._lock = threading.Lock()
        self._closed = False

    def __enter__(self) -> EpisodeRecorder:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if exc_type is not None and len(self._step_indices) == 0:
            self.abort()
            return
        self.close()

    def set_outcome(
        self,
        *,
        success: bool | None,
        total_reward: float | None = None,
        max_reward: float | None = None,
    ) -> None:
        """Record final binary success outcome (and optional reward aggregates)."""
        with self._lock:
            if self._closed or self._parent._closed:
                raise RuntimeError("Cannot call set_outcome() after EpisodeRecorder or TraceRecorder is closed.")
            self._success = bool(success) if success is not None else None
            if total_reward is not None:
                _reject_bool_numeric(total_reward, "total_reward")
                tr = float(total_reward)
                if math.isfinite(tr):
                    self._total_reward_override = tr
            if max_reward is not None:
                _reject_bool_numeric(max_reward, "max_reward")
                mr = float(max_reward)
                if math.isfinite(mr):
                    self._max_reward_override = mr

    def abort(self) -> None:
        """Discard this episode without registering it and remove any partial episode files."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            writers = list(self._cam_writers.values())
            self._cam_writers.clear()
            self._cam_map.clear()
        for w in writers:
            w.abort()
        shutil.rmtree(self._ep_dir, ignore_errors=True)
        self._parent._unregister_active(self)

    def log_step(
        self,
        *,
        action: Sequence[float] | np.ndarray | None = None,
        state: Sequence[float] | np.ndarray | None = None,
        images: Mapping[str, np.ndarray] | None = None,
        chunk: Sequence[Sequence[float]] | np.ndarray | None = None,
        executed_steps: int | None = None,
        reward: float | None = None,
        done: bool = False,
        timestamp_s: float | None = None,
        total_rtt_ms: float | None = None,
        policy_infer_ms: float | None = None,
        server_infer_ms: float | None = None,
        prev_total_ms: float | None = None,
    ) -> None:
        """Atomically validate and log a single closed-loop control step."""
        with self._lock:
            if self._closed or self._parent._closed:
                raise RuntimeError("Cannot call log_step() after EpisodeRecorder or TraceRecorder is closed.")

            # --- Phase 1: Validate & parse ALL inputs into locals before mutating ANY state ---
            step_idx = len(self._step_indices)
            if timestamp_s is not None:
                _reject_bool_numeric(timestamp_s, "timestamp_s")
                raw_ts = float(timestamp_s)
                if not math.isfinite(raw_ts):
                    raise ValueError(f"timestamp_s must be finite (got {timestamp_s!r}).")
                ts = raw_ts
            else:
                ts = round(step_idx / max(self.fps, 1e-6), 5)

            parsed_state: list[float] | None = None
            next_expected_state_dim = self._expected_state_dim
            if state is not None:
                parsed_state = _to_float_list(state, field_name="state")
                if next_expected_state_dim is None:
                    next_expected_state_dim = len(parsed_state)
                elif len(parsed_state) != next_expected_state_dim:
                    raise ValueError(
                        f"Inconsistent state dimension at step {step_idx}: expected {next_expected_state_dim}, got {len(parsed_state)}."
                    )

            parsed_action: list[float] | None = None
            next_expected_action_dim = self._expected_action_dim
            if action is not None:
                parsed_action = _to_float_list(action, field_name="action")
                if next_expected_action_dim is None:
                    next_expected_action_dim = len(parsed_action)
                elif len(parsed_action) != next_expected_action_dim:
                    raise ValueError(
                        f"Inconsistent action dimension at step {step_idx}: expected {next_expected_action_dim}, got {len(parsed_action)}."
                    )

            parsed_reward: float | None = None
            if reward is not None:
                _reject_bool_numeric(reward, "reward")
                rv = float(reward)
                if math.isfinite(rv):
                    parsed_reward = rv

            def _parse_opt_ms(v: float | None, field: str) -> float | None:
                if v is None:
                    return None
                _reject_bool_numeric(v, field)
                fv = float(v)
                if not math.isfinite(fv):
                    raise ValueError(f"{field} must be finite when provided (got {v!r}).")
                if fv < 0.0:
                    raise ValueError(f"{field} must be >= 0 (got {fv}).")
                return fv

            rtt_v = _parse_opt_ms(total_rtt_ms, "total_rtt_ms")
            p_v = _parse_opt_ms(policy_infer_ms, "policy_infer_ms")
            s_v = _parse_opt_ms(server_infer_ms, "server_infer_ms")
            prev_v = _parse_opt_ms(prev_total_ms, "prev_total_ms")
            step_has_latency = any(x is not None for x in (rtt_v, p_v, s_v, prev_v))
            if step_has_latency and rtt_v is None:
                rtt_v = s_v if s_v is not None else p_v

            chunk_line: str | None = None
            if chunk is not None:
                exec_n = None if executed_steps is None else _validate_nonneg_int(executed_steps, "executed_steps")
                mat = _to_2d_float_matrix(chunk)
                if next_expected_action_dim is None:
                    next_expected_action_dim = len(mat[0])
                elif len(mat[0]) != next_expected_action_dim:
                    raise ValueError(
                        f"Inconsistent chunk action width at step {step_idx}: expected {next_expected_action_dim}, got {len(mat[0])}."
                    )
                chunk_rec = sanitize_json_value(
                    {
                        "step_index": step_idx,
                        "timestamp_s": ts,
                        "executed_steps": exec_n,
                        "chunk": mat,
                    }
                )
                chunk_line = json.dumps(chunk_rec, allow_nan=False)

            prepared_images: list[tuple[str, np.ndarray]] = []
            if images:
                seen_keys: set[str] = set()
                for raw_ckey, img in images.items():
                    if not isinstance(raw_ckey, str):
                        raise ValueError(f"Camera key must be str (got {type(raw_ckey).__name__}: {raw_ckey!r}).")
                    ckey = raw_ckey.strip()
                    if not ckey or _CTRL_CHAR_RE.search(ckey):
                        raise ValueError(f"Camera key must be a non-empty printable string (got {raw_ckey!r}).")
                    if ckey in seen_keys:
                        raise ValueError(f"Duplicate camera key '{ckey}' in single log_step() call.")
                    seen_keys.add(ckey)
                    prepared_images.append((ckey, _prepare_rgb_frame(ckey, img)))

            # --- Phase 2: Encode camera frames (rollback any newly opened writers if frame 0 fails) ---
            newly_opened: list[tuple[str, str, _StreamingH264CameraWriter]] = []
            temp_used_lower = set(self._used_mp4_names_lower)
            try:
                for ckey, rgb in prepared_images:
                    writer_obj = self._cam_writers.get(ckey)
                    if writer_obj is None:
                        stem = _safe_camera_stem(ckey)
                        mp4_name = f"{stem}.mp4"
                        suffix = 1
                        while mp4_name.lower() in temp_used_lower:
                            mp4_name = f"{stem}_{suffix}.mp4"
                            suffix += 1
                        temp_used_lower.add(mp4_name.lower())
                        writer_obj = _StreamingH264CameraWriter(
                            dst=self._ep_dir / mp4_name,
                            width=int(rgb.shape[1]),
                            height=int(rgb.shape[0]),
                            fps=self.fps,
                            crf=self._crf,
                        )
                        newly_opened.append((ckey, mp4_name, writer_obj))
                    writer_obj.write_rgb_prepared(rgb)
            except BaseException:
                for _ckey, _mp4_name, w_obj in newly_opened:
                    w_obj.abort()
                raise

            # --- Phase 3: Commit all validated buffers & new camera registrations ---
            for ckey, mp4_name, w_obj in newly_opened:
                self._used_mp4_names_lower.add(mp4_name.lower())
                self._cam_map[ckey] = mp4_name
                self._cam_writers[ckey] = w_obj

            self._expected_state_dim = next_expected_state_dim
            self._expected_action_dim = next_expected_action_dim
            self._step_indices.append(step_idx)
            self._timestamps.append(ts)
            self._states.append(parsed_state)
            self._actions.append(parsed_action)
            if parsed_state is not None:
                self._has_any_state = True
            if parsed_action is not None:
                self._has_any_action = True
            self._rewards.append(parsed_reward)
            if parsed_reward is not None:
                self._has_any_reward = True
            self._dones.append(bool(done))
            if step_has_latency:
                self._has_any_latency = True
            self._rtts.append(rtt_v)
            self._policy_ms.append(p_v)
            self._server_ms.append(s_v)
            self._prev_ms.append(prev_v)
            if chunk_line is not None:
                self._chunks_lines.append(chunk_line)

    def close(self) -> dict[str, Any]:
        """Flush camera MP4s, `steps.parquet`, and `chunks.jsonl`, and register episode in parent manifest."""
        with self._lock:
            if self._closed:
                return {}
            self._closed = True

            try:
                flush_errors: list[tuple[str, Exception]] = []
                cam_frame_counts: dict[str, int] = {}
                try:
                    for ckey, writer_obj in list(self._cam_writers.items()):
                        cam_frame_counts[ckey] = writer_obj.frame_count
                        try:
                            writer_obj.close()
                        except Exception as exc:
                            flush_errors.append((ckey, exc))
                            self._cam_map.pop(ckey, None)
                            writer_obj.dst.unlink(missing_ok=True)
                finally:
                    self._cam_writers.clear()

                n_steps = len(self._step_indices)
                if flush_errors:
                    err_msg = "; ".join(f"{k}: {e}" for k, e in flush_errors)
                    raise RuntimeError(f"Failed flushing camera MP4 stream(s) for '{self._ep_rel}': {err_msg}")

                if n_steps == 0 and not self._cam_map:
                    shutil.rmtree(self._ep_dir, ignore_errors=True)
                    self._parent._unregister_active(self)
                    return {}

                for ckey, fcount in cam_frame_counts.items():
                    if n_steps > 0 and fcount != n_steps:
                        warnings.warn(
                            f"Camera '{ckey}' in '{self._ep_rel}' recorded {fcount} frame(s) across {n_steps} step(s); "
                            "video frame indices may drift relative to step_index.",
                            UserWarning,
                            stacklevel=2,
                        )

                cols: dict[str, pa.Array] = {
                    "step_index": pa.array(self._step_indices, type=pa.int64()),
                    "timestamp_s": pa.array(self._timestamps, type=pa.float64()),
                    "done": pa.array(self._dones, type=pa.bool_()),
                }
                if self._has_any_state:
                    cols["state"] = pa.array(self._states, type=pa.list_(pa.float64()))
                if self._has_any_action:
                    cols["action"] = pa.array(self._actions, type=pa.list_(pa.float64()))
                if self._has_any_reward:
                    cols["reward"] = pa.array(self._rewards, type=pa.float64())
                if self._has_any_latency:
                    cols["total_rtt_ms"] = pa.array(self._rtts, type=pa.float64())
                    cols["policy_infer_ms"] = pa.array(self._policy_ms, type=pa.float64())
                    cols["server_infer_ms"] = pa.array(self._server_ms, type=pa.float64())
                    cols["prev_total_ms"] = pa.array(self._prev_ms, type=pa.float64())

                if n_steps > 0:
                    pq_dst = self._ep_dir / "steps.parquet"
                    pq_tmp = self._ep_dir / f".steps.{os.getpid()}.{uuid.uuid4().hex[:8]}.parquet.tmp"
                    try:
                        pq.write_table(pa.table(cols), pq_tmp)
                        os.replace(pq_tmp, pq_dst)
                    except BaseException:
                        pq_tmp.unlink(missing_ok=True)
                        raise

                if self._chunks_lines:
                    ch_dst = self._ep_dir / "chunks.jsonl"
                    ch_tmp = self._ep_dir / f".chunks.{os.getpid()}.{uuid.uuid4().hex[:8]}.jsonl.tmp"
                    try:
                        ch_tmp.write_text("\n".join(self._chunks_lines) + "\n", encoding="utf-8")
                        os.replace(ch_tmp, ch_dst)
                    except BaseException:
                        ch_tmp.unlink(missing_ok=True)
                        raise

                action_dim = next((len(a) for a in self._actions if a is not None), 0)
                state_dim = next((len(s) for s in self._states if s is not None), 0)
                finite_rewards = [r for r in self._rewards if r is not None]
                total_rew = (
                    self._total_reward_override
                    if self._total_reward_override is not None
                    else (round(sum(finite_rewards), 5) if finite_rewards else None)
                )
                max_rew = (
                    self._max_reward_override
                    if self._max_reward_override is not None
                    else (round(max(finite_rewards), 5) if finite_rewards else None)
                )

                entry: dict[str, Any] = {
                    "dir": self._ep_rel,
                    "task_name": self.task_name,
                    "episode_index": self.episode_index,
                    "seed": self.seed,
                    "prompt": self.prompt,
                    "success": self._success,
                    "total_reward": total_rew,
                    "max_reward": max_rew,
                    "num_steps": n_steps,
                    "fps": self.fps,
                    "action_dim": action_dim,
                    "state_dim": state_dim,
                    "cameras": dict(self._cam_map),
                    "has_chunks": len(self._chunks_lines) > 0,
                    "has_latency": self._has_any_latency,
                }
                if self.action_names is not None:
                    entry["action_names"] = self.action_names
                if self.state_names is not None:
                    entry["state_names"] = self.state_names
            except BaseException:
                self._parent._unregister_active(self)
                raise

        self._parent._register_episode(self._ep_seq, entry, episode_obj=self)
        return entry


class TraceRecorder:
    """Zero-torch, streaming Python producer for `.vlarux` v1 Open Closed-Loop Trace Bundles.

    Example:
        ```python
        from vlarux import TraceRecorder

        with TraceRecorder("candidate.vlarux", fps=20.0, action_names=["j0", "j1", "gripper"]) as rec:
            with rec.episode(task_name="pick_red_cube", seed=42) as ep:
                ep.log_step(action=[0.1, 0.2, 0.8], state=[0.0, 0.1, 0.9], images={"front": rgb}, chunk=chunk_hx3, executed_steps=8, total_rtt_ms=18.2)
                ep.set_outcome(success=True)
        ```
    """

    def __init__(
        self,
        output_dir: str | Path,
        *,
        fps: float = 30.0,
        control_hz: float | None = None,
        codec: str = "custom",
        producer: str = "vlarux-sdk",
        action_names: Sequence[str] | None = None,
        state_names: Sequence[str] | None = None,
        crf: int = 24,
        overwrite: bool = True,
    ) -> None:
        valid_fps = _validate_fps(fps, "fps")
        valid_hz = _validate_fps(control_hz, "control_hz") if control_hz is not None else valid_fps
        valid_crf = _validate_nonneg_int(crf, "crf")
        if valid_crf > 51:
            raise ValueError(f"crf must be in [0, 51] (got {valid_crf}).")
        act_names = _validate_name_list(action_names, "action_names")
        st_names = _validate_name_list(state_names, "state_names")

        self.output_dir = Path(output_dir)
        _guard_safe_output_dir(self.output_dir, overwrite=overwrite)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        (self.output_dir / _RECORDING_MARKER).write_text("recording\n", encoding="utf-8")

        self.fps = valid_fps
        self.control_hz = valid_hz
        self.codec = str(codec or "custom")
        self.producer = str(producer or "vlarux-sdk")
        self.action_names = act_names if act_names is not None else []
        self.state_names = st_names if st_names is not None else []
        self._crf = valid_crf

        self._episodes_by_seq: list[tuple[int, dict[str, Any]]] = []
        self._active_episodes: set[EpisodeRecorder] = set()
        self._task_ep_counts: dict[str, int] = {}
        self._seq = 0
        self._lock = threading.Lock()
        self._closed = False

    def __enter__(self) -> TraceRecorder:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def episode(
        self,
        *,
        task_name: str = "default",
        episode_index: int | None = None,
        seed: int | None = None,
        prompt: str | None = None,
        fps: float | None = None,
        action_names: Sequence[str] | None = None,
        state_names: Sequence[str] | None = None,
    ) -> EpisodeRecorder:
        """Start recording a new episode inside this trace bundle."""
        ep_fps = _validate_fps(fps, "fps") if fps is not None else self.fps
        ep_act_names = _validate_name_list(action_names, "action_names")
        ep_st_names = _validate_name_list(state_names, "state_names")
        valid_seed: int | None = None
        if seed is not None:
            _reject_bool_numeric(seed, "seed")
            valid_seed = int(seed)

        with self._lock:
            if self._closed:
                raise RuntimeError("Cannot start a new episode on a closed TraceRecorder.")
            tname = str(task_name or "default")
            if episode_index is None:
                ep_idx = self._task_ep_counts.get(tname, 0)
                self._task_ep_counts[tname] = ep_idx + 1
            else:
                ep_idx = _validate_nonneg_int(episode_index, "episode_index")
                self._task_ep_counts[tname] = max(self._task_ep_counts.get(tname, 0), ep_idx + 1)
            seq = self._seq
            self._seq += 1
            ep_obj = EpisodeRecorder(
                self,
                ep_seq=seq,
                task_name=tname,
                episode_index=ep_idx,
                seed=valid_seed,
                prompt=prompt,
                fps=ep_fps,
                action_names=ep_act_names,
                state_names=ep_st_names,
                crf=self._crf,
            )
            self._active_episodes.add(ep_obj)
            return ep_obj

    def _unregister_active(self, episode_obj: EpisodeRecorder) -> None:
        with self._lock:
            self._active_episodes.discard(episode_obj)

    def _register_episode(self, ep_seq: int, entry: dict[str, Any], *, episode_obj: EpisodeRecorder) -> None:
        with self._lock:
            self._active_episodes.discard(episode_obj)
            if self._closed:
                raise RuntimeError("Cannot register episode after TraceRecorder is closed.")
            self._episodes_by_seq.append((ep_seq, entry))
            self._episodes_by_seq.sort(key=lambda item: item[0])
            self._write_manifest_locked()

    def _write_manifest_locked(self) -> None:
        manifest = sanitize_json_value(
            {
                "schema_version": "1.0",
                "producer": self.producer,
                "codec": self.codec,
                "fps": self.fps,
                "control_hz": self.control_hz,
                "action_names": self.action_names,
                "state_names": self.state_names,
                "episodes": [entry for _seq, entry in self._episodes_by_seq],
            }
        )
        dst = self.output_dir / "vlarux_manifest.json"
        tmp = self.output_dir / f".vlarux_manifest.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
        try:
            tmp.write_text(json.dumps(manifest, indent=2, allow_nan=False) + "\n", encoding="utf-8")
            os.replace(tmp, dst)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

    def close(self) -> Path:
        """Close any remaining active episodes and atomically write `vlarux_manifest.json`."""
        while True:
            with self._lock:
                if self._closed:
                    return self.output_dir / "vlarux_manifest.json"
                leaked = list(self._active_episodes)
                self._active_episodes.clear()
            if not leaked:
                break
            warnings.warn(
                f"TraceRecorder.close() auto-closing {len(leaked)} unclosed EpisodeRecorder(s).",
                ResourceWarning,
                stacklevel=2,
            )
            for ep_obj in leaked:
                ep_obj.close()

        with self._lock:
            if not self._closed:
                self._write_manifest_locked()
                (self.output_dir / _RECORDING_MARKER).unlink(missing_ok=True)
                self._closed = True
        return self.output_dir / "vlarux_manifest.json"
