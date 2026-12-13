from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import threading
import uuid
from pathlib import Path
from typing import Any

import av
import numpy as np
from PIL import Image

from vlarux.adapters.base import clean_float, parse_outcome_from_filename, parse_telemetry_float
from vlarux.adapters.mp4_folder import TelemetryLoader
from vlarux.ir.models import (
    CameraSource,
    EpisodeOutcome,
    EpisodeRecord,
    EpisodeTelemetry,
    IngestionTier,
    RunFormat,
    RunRecord,
)
from vlarux.media.proxy import probe_video

HDF5_EXTENSIONS = frozenset({".hdf5", ".h5"})
_MAX_EXTRACT_FRAMES = 2000
_MAX_EXTRACT_DIM = 640
_MAX_TIMESTEPS = 200_000
_MAX_CHANNELS = 4096
_MAX_MATRIX_ELEMS = 16_000_000
_MAX_IMAGE_EDGE = 4096
_MAX_IMAGE_PIXELS = 16_777_216
_MAX_COMPRESSED_FRAME_BYTES = 16 * 1024 * 1024

_CACHE_LOCKS_GUARD = threading.Lock()
_CACHE_LOCKS: dict[str, threading.Lock] = {}


def _get_cache_lock(key: str) -> threading.Lock:
    with _CACHE_LOCKS_GUARD:
        lk = _CACHE_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _CACHE_LOCKS[key] = lk
        return lk


def _import_h5py() -> Any:
    try:
        import h5py
    except ImportError as exc:
        raise RuntimeError(
            "Detected HDF5 robotics rollouts (*.hdf5/*.h5), which requires optional `h5py`. "
            "Install optional HDF5 support via: pip install 'vlarux[hdf5]'"
        ) from exc
    return h5py


def _natural_demo_sort_key(name: str) -> tuple[int, str]:
    m = re.search(r"(\d+)$", name)
    return (int(m.group(1)) if m else 10**9, name)


def _safe_h5_get(
    group: Any,
    key: str,
    h5py_mod: Any,
    warnings: list[str],
    context: str = "",
    *,
    _budget: list[int] | None = None,
    _active: set[tuple[str, str]] | None = None,
) -> Any | None:
    """Safely look up an HDF5 child while blocking ExternalLinks, all VDS, cyclic SoftLinks, and SoftLink DAG DoS."""
    loc = f"{context}/{key}" if context else key
    budget = _budget if _budget is not None else [64]
    active = _active if _active is not None else set()
    root_file = group.file
    cur_group = group
    cur_key = key
    pushed: list[tuple[str, str]] = []

    try:
        while True:
            if budget[0] <= 0:
                warnings.append(f"Blocked HDF5 SoftLink traversal exceeding total step budget at '{loc}'.")
                return None
            budget[0] -= 1

            state = (str(cur_group.name), cur_key)
            if state in active:
                warnings.append(f"Blocked cyclic HDF5 SoftLink at '{loc}'.")
                return None
            active.add(state)
            pushed.append(state)

            try:
                link = cur_group.get(cur_key, getlink=True)
            except (KeyError, OSError, ValueError, RuntimeError) as exc:
                warnings.append(f"Skipped unreadable HDF5 link '{loc}': {exc}")
                return None
            if link is None:
                return None
            if isinstance(link, h5py_mod.ExternalLink):
                warnings.append(f"Blocked external HDF5 link at '{loc}' (out-of-tree reads are disallowed).")
                return None
            if isinstance(link, h5py_mod.SoftLink):
                raw_target = str(link.path or "").strip()
                if not raw_target:
                    return None
                parts = [p for p in raw_target.split("/") if p and p != "."]
                if not parts:
                    return root_file
                step_grp = root_file if raw_target.startswith("/") else cur_group
                # Walk intermediate path components with shared step budget & cycle tracking
                for comp in parts[:-1]:
                    if comp == "..":
                        step_grp = step_grp.parent
                        continue
                    inter = _safe_h5_get(
                        step_grp,
                        comp,
                        h5py_mod,
                        warnings,
                        loc,
                        _budget=budget,
                        _active=active,
                    )
                    if not isinstance(inter, h5py_mod.Group):
                        return None
                    step_grp = inter
                cur_group = step_grp
                cur_key = parts[-1]
                continue

            # HardLink (or other local link): safe to dereference now
            try:
                obj = cur_group[cur_key]
            except (KeyError, OSError, ValueError, RuntimeError) as exc:
                warnings.append(f"Skipped unreadable/dangling HDF5 entry '{loc}': {exc}")
                return None

            # Defense-in-depth: confirm target lives strictly in the same HDF5 file
            if getattr(obj, "file", None) != root_file:
                warnings.append(f"Blocked cross-file HDF5 object at '{loc}'.")
                return None

            # Block all HDF5 Virtual Datasets (prevents direct AND same-file VDS -> ExternalLink/VDS reads)
            if isinstance(obj, h5py_mod.Dataset) and getattr(obj, "is_virtual", False):
                warnings.append(f"Blocked HDF5 virtual dataset at '{loc}' (VDS is disallowed for untrusted files).")
                return None
            return obj
    finally:
        for st in pushed:
            active.discard(st)


def _check_ds_budget(
    ds: Any,
    *,
    allowed_ndims: tuple[int, ...],
    max_rows: int = _MAX_TIMESTEPS,
    max_cols: int = _MAX_CHANNELS,
    max_elems: int = _MAX_MATRIX_ELEMS,
    numeric_only: bool = True,
) -> bool:
    """Pre-read shape/dtype/element budget check preventing sparse HDF5 multi-GiB/TiB OOM bombs."""
    shape = getattr(ds, "shape", None)
    dtype = getattr(ds, "dtype", None)
    if not isinstance(shape, tuple) or dtype is None:
        return False
    if len(shape) not in allowed_ndims or len(shape) == 0:
        return False
    if numeric_only and dtype.kind not in ("b", "i", "u", "f"):
        return False
    if shape[0] <= 0 or shape[0] > max_rows:
        return False
    if len(shape) >= 2 and shape[1] > max_cols:
        return False
    elems = 1
    for d in shape:
        if d < 0:
            return False
        elems *= int(d)
        if elems > max_elems:
            return False
    return elems > 0


def _dataset_to_2d_floats(ds: Any) -> list[list[float]]:
    if not _check_ds_budget(ds, allowed_ndims=(1, 2), max_rows=_MAX_TIMESTEPS, max_cols=_MAX_CHANNELS, max_elems=_MAX_MATRIX_ELEMS):
        return []
    arr = np.asarray(ds[...], dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[:, None]
    if arr.ndim != 2 or arr.shape[1] == 0:
        return []
    return [[parse_telemetry_float(v) for v in row] for row in arr.tolist()]


def _dataset_to_1d_floats(ds: Any) -> list[float]:
    if not _check_ds_budget(ds, allowed_ndims=(1, 2), max_rows=_MAX_TIMESTEPS, max_cols=1, max_elems=_MAX_TIMESTEPS):
        return []
    arr = np.asarray(ds[...], dtype=np.float64).reshape(-1)
    return [clean_float(v) or 0.0 for v in arr.tolist()]


def _dataset_to_1d_bools(ds: Any) -> list[bool]:
    if not _check_ds_budget(ds, allowed_ndims=(1, 2), max_rows=_MAX_TIMESTEPS, max_cols=1, max_elems=_MAX_TIMESTEPS):
        return []
    arr = np.asarray(ds[...]).reshape(-1)
    return [bool(x) for x in arr.tolist()]


def _attr_scalar_str(attrs: Any, *names: str) -> str | None:
    for key in names:
        if key not in attrs:
            continue
        val = attrs[key]
        if isinstance(val, np.ndarray):
            if val.size != 1:
                continue
            val = val.item()
        if isinstance(val, (bytes, bytearray, np.bytes_)):
            decoded = bytes(val).decode("utf-8", errors="replace").strip()
            if decoded:
                return decoded
        elif isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _attr_positive_fps(attrs: Any, *names: str, default: float) -> float:
    for key in names:
        if key not in attrs:
            continue
        val = attrs[key]
        if isinstance(val, np.ndarray):
            if val.size != 1:
                continue
            val = val.item()
        parsed = clean_float(val)
        if parsed is not None and math.isfinite(parsed) and 0.1 <= parsed <= 1000.0:
            return parsed
    return default


def _parse_bool_attr(attrs: Any, *names: str) -> bool | None:
    for key in names:
        if key not in attrs:
            continue
        val = attrs[key]
        if isinstance(val, np.ndarray):
            if val.size != 1:
                continue
            val = val.item()
        if isinstance(val, (bool, np.bool_)):
            return bool(val)
        if isinstance(val, (int, np.integer)):
            return bool(int(val))
    return None


def _extract_hdf5_images_to_mp4(
    h5_path: Path,
    dataset_path: str,
    ds: Any,
    *,
    fps: float,
    cache_dir: Path,
    warnings: list[str],
) -> Path | None:
    """Extract embedded RGB `(T, H, W, 3)` or ALOHA compressed JPEG HDF5 frames into a cached H.264 MP4."""
    shape = getattr(ds, "shape", None)
    dtype = getattr(ds, "dtype", None)
    if not isinstance(shape, tuple) or dtype is None or len(shape) == 0 or shape[0] <= 0:
        return None

    is_rgb_4d = len(shape) == 4 and int(shape[-1]) in (3, 4) and dtype == np.uint8
    is_compressed_1d_2d = len(shape) in (1, 2)
    if is_rgb_4d:
        h_raw, w_raw = int(shape[1]), int(shape[2])
        if h_raw < 2 or w_raw < 2 or h_raw > _MAX_IMAGE_EDGE or w_raw > _MAX_IMAGE_EDGE or (h_raw * w_raw) > _MAX_IMAGE_PIXELS:
            warnings.append(f"Skipped oversized/invalid HDF5 image tensor '{dataset_path}' with shape {shape}.")
            return None
    elif is_compressed_1d_2d:
        if len(shape) == 1:
            if (
                dtype.subdtype is not None
                or dtype.names is not None
                or dtype.kind not in ("S", "O", "V")
                or int(dtype.itemsize) > _MAX_COMPRESSED_FRAME_BYTES
            ):
                warnings.append(
                    f"Skipped unsupported/oversized 1D HDF5 image dataset '{dataset_path}' ({dtype}, {shape})."
                )
                return None
        elif len(shape) == 2 and (dtype != np.uint8 or int(shape[1]) > _MAX_COMPRESSED_FRAME_BYTES):
            warnings.append(f"Skipped unsupported/oversized 2D HDF5 image dataset '{dataset_path}' ({dtype}, {shape}).")
            return None
    else:
        # Reject unsupported 4D float32/CHW or 3D/5D tensors cleanly before reading any bytes!
        warnings.append(f"Skipped unsupported HDF5 image dataset '{dataset_path}' (dtype={dtype}, shape={shape}).")
        return None

    st = h5_path.stat()
    safe_fps = fps if (math.isfinite(fps) and 0.1 <= fps <= 1000.0) else 20.0
    key_raw = f"hdf5_v2|{h5_path.resolve()}|{st.st_mtime_ns}|{st.st_size}|{dataset_path}|{safe_fps:.3f}"
    vid_hash = hashlib.sha1(key_raw.encode("utf-8")).hexdigest()[:20]
    cache_dir.mkdir(parents=True, exist_ok=True)
    dst = cache_dir / f"{vid_hash}.mp4"
    lock = _get_cache_lock(vid_hash)

    with lock:
        if dst.is_symlink():
            dst.unlink(missing_ok=True)
        elif dst.is_file() and dst.stat().st_size > 256:
            try:
                pr = probe_video(dst)
                if pr.frame_count > 0 and pr.width > 0 and pr.height > 0:
                    return dst
            except (OSError, ValueError):
                dst.unlink(missing_ok=True)

        n_frames = min(int(shape[0]), _MAX_EXTRACT_FRAMES)

        def _read_rgb_frame(idx: int) -> np.ndarray | None:
            if is_rgb_4d:
                raw = np.asarray(ds[idx], dtype=np.uint8)
                rgb = raw[:, :, :3]
            else:
                raw_item = ds[idx]
                raw_bytes = raw_item.tobytes() if hasattr(raw_item, "tobytes") else bytes(raw_item)
                if not raw_bytes or len(raw_bytes) > _MAX_COMPRESSED_FRAME_BYTES:
                    return None
                raw_bytes = raw_bytes.rstrip(b"\x00")
                if not raw_bytes:
                    return None
                with Image.open(io.BytesIO(raw_bytes)) as pil_img:
                    if pil_img.width < 2 or pil_img.height < 2:
                        return None
                    if pil_img.width > _MAX_IMAGE_EDGE or pil_img.height > _MAX_IMAGE_EDGE or (pil_img.width * pil_img.height) > _MAX_IMAGE_PIXELS:
                        return None
                    rgb = np.asarray(pil_img.convert("RGB"), dtype=np.uint8)
            h, w = int(rgb.shape[0]), int(rgb.shape[1])
            if h < 2 or w < 2:
                return None
            out_w, out_h = w, h
            if max(out_w, out_h) > _MAX_EXTRACT_DIM:
                scale = _MAX_EXTRACT_DIM / float(max(out_w, out_h))
                out_w = max(2, int(round(out_w * scale)))
                out_h = max(2, int(round(out_h * scale)))
            out_w = max(2, out_w - (out_w % 2))
            out_h = max(2, out_h - (out_h % 2))
            if out_w != w or out_h != h:
                rgb = np.asarray(Image.fromarray(rgb).resize((out_w, out_h), Image.Resampling.BILINEAR), dtype=np.uint8)
            return np.ascontiguousarray(rgb, dtype=np.uint8)

        tmp = cache_dir / f"{vid_hash}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp.mp4"
        encoded = 0
        skipped_frames = 0
        try:
            first_idx = -1
            first: np.ndarray | None = None
            for i in range(n_frames):
                try:
                    cand = _read_rgb_frame(i)
                except Exception:
                    cand = None
                if cand is not None:
                    first = cand
                    first_idx = i
                    break
                skipped_frames += 1

            if first is None:
                return None

            enc_h, enc_w = int(first.shape[0]), int(first.shape[1])
            rate = max(1, min(240, int(round(safe_fps))))
            with av.open(str(tmp), mode="w") as container:
                stream = container.add_stream("libx264", rate=rate)
                stream.width = enc_w
                stream.height = enc_h
                stream.pix_fmt = "yuv420p"
                stream.options = {"profile": "baseline", "preset": "ultrafast", "crf": "25", "g": "10", "bf": "0"}
                for i in range(first_idx, n_frames):
                    try:
                        arr = first if i == first_idx else _read_rgb_frame(i)
                    except Exception:
                        arr = None
                    if arr is None:
                        skipped_frames += 1
                        continue
                    if arr.shape[0] != enc_h or arr.shape[1] != enc_w:
                        arr = np.asarray(
                            Image.fromarray(arr).resize((enc_w, enc_h), Image.Resampling.BILINEAR),
                            dtype=np.uint8,
                        )
                    vf = av.VideoFrame.from_ndarray(arr, format="rgb24")
                    for pkt in stream.encode(vf):
                        container.mux(pkt)
                    encoded += 1
                for pkt in stream.encode():
                    container.mux(pkt)

            if encoded == 0 or not tmp.is_file():
                tmp.unlink(missing_ok=True)
                return None
            if skipped_frames > 0:
                warnings.append(f"Skipped {skipped_frames} corrupt image frame(s) in '{dataset_path}'.")
            try:
                os.replace(tmp, dst)
            except PermissionError:
                tmp.unlink(missing_ok=True)
                if dst.is_file():
                    pr = probe_video(dst)
                    if pr.frame_count > 0:
                        return dst
                return None
            return dst
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            warnings.append(f"Failed to extract HDF5 video '{dataset_path}': {exc}")
            return None


def load_hdf5_rollout_run(
    path: Path,
    label: str,
    run_id: str,
    *,
    video_cache_dir: Path | None = None,
) -> tuple[RunRecord, TelemetryLoader]:
    """Optional Tier-0B adapter for ACT / Mobile ALOHA (`episode_*.hdf5`) and RoboMimic / MimicGen (`/data/demo_*`)."""
    h5py = _import_h5py()
    warnings: list[str] = []
    if path.is_file():
        h5_files = [path]
    else:
        root_resolved = path.resolve()
        h5_files = []
        for p in sorted(path.rglob("*")):
            if (
                not p.is_file()
                or p.suffix.lower() not in HDF5_EXTENSIONS
                or p.name.startswith(".")
                or "vlarux_cache" in p.parts
            ):
                continue
            resolved_p = p.resolve()
            if not resolved_p.is_relative_to(root_resolved):
                warnings.append(f"Blocked out-of-tree HDF5 symlink: {p.name}")
                continue
            h5_files.append(p)

    if not h5_files:
        raise ValueError(f"No HDF5 files (*.hdf5, *.h5) found under {path}")

    cache_dir = video_cache_dir or (Path.home() / ".cache" / "vlarux" / "hdf5_videos")
    episodes: list[EpisodeRecord] = []
    telemetry_map: dict[str, EpisodeTelemetry] = {}
    dialect_seen = "act_aloha"

    for file_seq, h5_path in enumerate(h5_files):
        try:
            f = h5py.File(str(h5_path), "r")
        except Exception as exc:
            warnings.append(f"Skipped unreadable HDF5 file '{h5_path.name}': {exc}")
            continue

        try:
            with f:
                data_obj = _safe_h5_get(f, "data", h5py, warnings, h5_path.name)
                # Dialect B: RoboMimic / MimicGen multi-demo container (`/data/demo_*`)
                if data_obj is not None and isinstance(data_obj, h5py.Group) and any(k.startswith("demo_") for k in data_obj):
                    dialect_seen = "robomimic"
                    env_task = h5_path.stem
                    raw_env_args = _attr_scalar_str(data_obj.attrs, "env_args")
                    if raw_env_args:
                        try:
                            parsed_env = json.loads(raw_env_args)
                            if isinstance(parsed_env, dict) and parsed_env.get("env_name"):
                                env_task = str(parsed_env["env_name"])
                        except Exception:
                            pass

                    demo_keys = sorted(
                        (k for k in data_obj if k.startswith("demo_")),
                        key=_natural_demo_sort_key,
                    )
                    for demo_seq, dkey in enumerate(demo_keys):
                        dgrp = _safe_h5_get(data_obj, dkey, h5py, warnings, f"{h5_path.name}/data")
                        if not isinstance(dgrp, h5py.Group):
                            continue
                        m_idx = re.search(r"(\d+)$", dkey)
                        ep_idx = int(m_idx.group(1)) if m_idx else demo_seq
                        fps = _attr_positive_fps(dgrp.attrs, "fps", default=_attr_positive_fps(data_obj.attrs, "fps", default=20.0))

                        act_ds = _safe_h5_get(dgrp, "actions", h5py, warnings, f"data/{dkey}")
                        actions = _dataset_to_2d_floats(act_ds) if isinstance(act_ds, h5py.Dataset) else []
                        rew_ds = _safe_h5_get(dgrp, "rewards", h5py, warnings, f"data/{dkey}")
                        rewards = _dataset_to_1d_floats(rew_ds) if isinstance(rew_ds, h5py.Dataset) else []
                        done_ds = _safe_h5_get(dgrp, "dones", h5py, warnings, f"data/{dkey}")
                        dones = _dataset_to_1d_bools(done_ds) if isinstance(done_ds, h5py.Dataset) else []

                        states: list[list[float]] = []
                        state_names: list[str] = []
                        cameras: list[CameraSource] = []

                        obs_grp = _safe_h5_get(dgrp, "obs", h5py, warnings, f"data/{dkey}")
                        if isinstance(obs_grp, h5py.Group):
                            lowdim_parts: list[np.ndarray] = []
                            total_state_cols = 0
                            for ok in sorted(obs_grp.keys()):
                                ds = _safe_h5_get(obs_grp, ok, h5py, warnings, f"data/{dkey}/obs")
                                if not isinstance(ds, h5py.Dataset):
                                    continue
                                is_img_candidate = (ds.ndim == 4) or ("image" in ok.lower())
                                if is_img_candidate:
                                    mp4_p = _extract_hdf5_images_to_mp4(
                                        h5_path,
                                        f"data/{dkey}/obs/{ok}",
                                        ds,
                                        fps=fps,
                                        cache_dir=cache_dir,
                                        warnings=warnings,
                                    )
                                    if mp4_p is not None:
                                        try:
                                            pr = probe_video(mp4_p)
                                            cameras.append(
                                                CameraSource(
                                                    camera_key=ok.replace("_image", ""),
                                                    video_path=str(mp4_p),
                                                    fps=pr.fps,
                                                    width=pr.width,
                                                    height=pr.height,
                                                    frame_count=pr.frame_count,
                                                    codec=pr.codec,
                                                )
                                            )
                                        except (OSError, ValueError) as exc:
                                            warnings.append(f"Skipped corrupt extracted video for '{ok}': {exc}")
                                elif _check_ds_budget(
                                    ds,
                                    allowed_ndims=(1, 2),
                                    max_rows=_MAX_TIMESTEPS,
                                    max_cols=_MAX_CHANNELS,
                                    max_elems=_MAX_MATRIX_ELEMS,
                                ):
                                    sub = np.asarray(ds[...], dtype=np.float64)
                                    if sub.ndim == 1:
                                        sub = sub[:, None]
                                    if sub.shape[0] == 0 or sub.shape[1] == 0:
                                        continue
                                    if total_state_cols + sub.shape[1] > _MAX_CHANNELS:
                                        continue
                                    if not lowdim_parts or sub.shape[0] == lowdim_parts[0].shape[0]:
                                        lowdim_parts.append(sub)
                                        total_state_cols += sub.shape[1]
                                        for c_i in range(sub.shape[1]):
                                            state_names.append(f"{ok}[{c_i}]" if sub.shape[1] > 1 else ok)
                            if lowdim_parts:
                                merged = np.concatenate(lowdim_parts, axis=1)
                                states = [[parse_telemetry_float(v) for v in row] for row in merged.tolist()]

                        succ = _parse_bool_attr(dgrp.attrs, "success", "is_success")
                        if succ is None and rewards:
                            succ = max(rewards) >= 1.0
                        outcome = (
                            EpisodeOutcome.SUCCESS
                            if succ is True
                            else (EpisodeOutcome.FAIL if succ is False else EpisodeOutcome.UNKNOWN)
                        )
                        num_steps = max(len(actions), len(states), cameras[0].frame_count if cameras else 0)
                        timestamps = [round(i / max(fps, 1.0), 4) for i in range(num_steps)]
                        action_dim = len(actions[0]) if actions else 0
                        state_dim = len(states[0]) if states else 0

                        pair_key = f"{env_task}::ep{ep_idx:04d}"
                        base_uid = f"{run_id}::{pair_key}"
                        ep_uid = base_uid
                        dup_n = 1
                        while ep_uid in telemetry_map:
                            ep_uid = f"{base_uid}#dup{dup_n}"
                            dup_n += 1

                        action_names = [f"action_{i}" for i in range(action_dim)]
                        telemetry_map[ep_uid] = EpisodeTelemetry(
                            episode_uid=ep_uid,
                            timestamps=timestamps,
                            states=states,
                            actions=actions,
                            rewards=rewards,
                            dones=dones,
                            action_names=action_names,
                            state_names=state_names or [f"state_{i}" for i in range(state_dim)],
                        )
                        episodes.append(
                            EpisodeRecord(
                                episode_uid=ep_uid,
                                pair_key=pair_key,
                                task_name=env_task,
                                episode_index=ep_idx,
                                outcome=outcome,
                                success=succ,
                                total_reward=float(sum(rewards)) if rewards else None,
                                max_reward=float(max(rewards)) if rewards else None,
                                num_steps=num_steps,
                                fps=fps,
                                duration_s=(num_steps / max(fps, 1.0)),
                                cameras=cameras,
                                has_actions=action_dim > 0,
                                has_states=state_dim > 0,
                                action_dim=action_dim,
                                state_dim=state_dim,
                                action_names=action_names,
                                state_names=state_names or [f"state_{i}" for i in range(state_dim)],
                                source_meta={"dialect": "robomimic", "demo_key": dkey},
                            )
                        )
                    continue

                # Dialect A: ACT / Mobile ALOHA single-episode HDF5 (`episode_0.hdf5`)
                fn_outcome, fn_succ, fn_task, fn_idx = parse_outcome_from_filename(h5_path.name)
                ep_idx = fn_idx if fn_idx is not None else file_seq
                attr_task = _attr_scalar_str(f.attrs, "task_name")
                task_name = attr_task or (
                    h5_path.parent.name if fn_task == "default" and path.is_dir() and h5_path.parent != path else fn_task
                )
                fps = _attr_positive_fps(f.attrs, "fps", "control_hz", default=50.0)

                actions = []
                for akey in ("action", "actions"):
                    act_obj = _safe_h5_get(f, akey, h5py, warnings, h5_path.name)
                    if isinstance(act_obj, h5py.Dataset):
                        actions = _dataset_to_2d_floats(act_obj)
                        break

                states = []
                cameras = []
                obs_obj = _safe_h5_get(f, "observations", h5py, warnings, h5_path.name)
                if isinstance(obs_obj, h5py.Group):
                    qpos_obj = _safe_h5_get(obs_obj, "qpos", h5py, warnings, f"{h5_path.name}/observations")
                    if isinstance(qpos_obj, h5py.Dataset):
                        states = _dataset_to_2d_floats(qpos_obj)
                    else:
                        st_obj = _safe_h5_get(obs_obj, "state", h5py, warnings, f"{h5_path.name}/observations")
                        if isinstance(st_obj, h5py.Dataset):
                            states = _dataset_to_2d_floats(st_obj)
                    img_grp = _safe_h5_get(obs_obj, "images", h5py, warnings, f"{h5_path.name}/observations")
                    if isinstance(img_grp, h5py.Group):
                        for cam_key in sorted(img_grp.keys()):
                            ds = _safe_h5_get(img_grp, cam_key, h5py, warnings, f"{h5_path.name}/observations/images")
                            if not isinstance(ds, h5py.Dataset):
                                continue
                            mp4_p = _extract_hdf5_images_to_mp4(
                                h5_path,
                                f"observations/images/{cam_key}",
                                ds,
                                fps=fps,
                                cache_dir=cache_dir,
                                warnings=warnings,
                            )
                            if mp4_p is not None:
                                try:
                                    pr = probe_video(mp4_p)
                                    cameras.append(
                                        CameraSource(
                                            camera_key=str(cam_key),
                                            video_path=str(mp4_p),
                                            fps=pr.fps,
                                            width=pr.width,
                                            height=pr.height,
                                            frame_count=pr.frame_count,
                                            codec=pr.codec,
                                        )
                                    )
                                except (OSError, ValueError) as exc:
                                    warnings.append(f"Skipped corrupt extracted video for '{cam_key}': {exc}")

                rew_obj = _safe_h5_get(f, "rewards", h5py, warnings, h5_path.name)
                rewards = _dataset_to_1d_floats(rew_obj) if isinstance(rew_obj, h5py.Dataset) else []
                done_obj = _safe_h5_get(f, "dones", h5py, warnings, h5_path.name)
                dones = _dataset_to_1d_bools(done_obj) if isinstance(done_obj, h5py.Dataset) else []

                succ = _parse_bool_attr(f.attrs, "success", "is_success")
                if succ is None:
                    succ = fn_succ
                if succ is None and rewards:
                    succ = max(rewards) >= 1.0
                outcome = (
                    EpisodeOutcome.SUCCESS
                    if succ is True
                    else (EpisodeOutcome.FAIL if succ is False else fn_outcome)
                )

                num_steps = max(len(actions), len(states), cameras[0].frame_count if cameras else 0)
                ts_obj = _safe_h5_get(f, "timestamps", h5py, warnings, h5_path.name)
                if isinstance(ts_obj, h5py.Dataset):
                    timestamps = _dataset_to_1d_floats(ts_obj)
                else:
                    timestamps = [round(i / max(fps, 1.0), 4) for i in range(num_steps)]

                action_dim = len(actions[0]) if actions else 0
                state_dim = len(states[0]) if states else 0
                action_names = [f"action_{i}" for i in range(action_dim)]
                state_names = [f"qpos_{i}" for i in range(state_dim)]

                pair_key = f"{task_name}::ep{ep_idx:04d}"
                base_uid = f"{run_id}::{pair_key}"
                ep_uid = base_uid
                dup_n = 1
                while ep_uid in telemetry_map:
                    ep_uid = f"{base_uid}#dup{dup_n}"
                    dup_n += 1

                telemetry_map[ep_uid] = EpisodeTelemetry(
                    episode_uid=ep_uid,
                    timestamps=timestamps,
                    states=states,
                    actions=actions,
                    rewards=rewards,
                    dones=dones,
                    action_names=action_names,
                    state_names=state_names,
                )
                episodes.append(
                    EpisodeRecord(
                        episode_uid=ep_uid,
                        pair_key=pair_key,
                        task_name=task_name,
                        episode_index=ep_idx,
                        outcome=outcome,
                        success=succ,
                        total_reward=float(sum(rewards)) if rewards else None,
                        max_reward=float(max(rewards)) if rewards else None,
                        num_steps=num_steps,
                        fps=fps,
                        duration_s=(num_steps / max(fps, 1.0)),
                        cameras=cameras,
                        has_actions=action_dim > 0,
                        has_states=state_dim > 0,
                        action_dim=action_dim,
                        state_dim=state_dim,
                        action_names=action_names,
                        state_names=state_names,
                        source_meta={"dialect": "act_aloha", "file": h5_path.name},
                    )
                )
        except (KeyError, OSError, ValueError, TypeError, RuntimeError) as exc:
            warnings.append(f"Skipped malformed HDF5 file '{h5_path.name}': {exc}")

    def _loader(uid: str) -> EpisodeTelemetry:
        return telemetry_map.get(uid, EpisodeTelemetry(episode_uid=uid))

    run = RunRecord(
        run_id=run_id,
        label=label,
        source_path=str(path.resolve()),
        detected_format=RunFormat.HDF5_ROLLOUT,
        tier=IngestionTier.TIER_0B_STRUCTURED,
        episodes=episodes,
        warnings=warnings,
        metadata={"hdf5_dialect": dialect_seen, "hdf5_files": len(h5_files)},
    )
    return run, _loader
