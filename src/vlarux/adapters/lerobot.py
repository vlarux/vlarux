from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import threading
import uuid
from pathlib import Path
from typing import Any

import av
import numpy as np
import pyarrow.parquet as pq
from PIL import Image

from vlarux.adapters.base import (
    clean_float,
    clean_float_or,
    load_json_tolerant,
    parse_telemetry_float,
    recorded_seed,
    recorded_success,
    safe_resolve_under,
)
from vlarux.adapters.checkpoint import inspect_checkpoint
from vlarux.adapters.mp4_folder import TelemetryLoader
from vlarux.ir.models import (
    CameraSource,
    CheckpointContract,
    EpisodeOutcome,
    EpisodeRecord,
    EpisodeTelemetry,
    IngestionTier,
    RunFormat,
    RunRecord,
)
from vlarux.media.proxy import probe_video

_MAX_EMBEDDED_IMAGE_EPISODES = 24
_MAX_EMBEDDED_FRAMES_PER_EP = 5000
_MAX_EMBEDDED_IMAGE_DIM = 4096
_PARQUET_IMG_LOCKS_GUARD = threading.Lock()
_PARQUET_IMG_LOCKS: dict[str, threading.Lock] = {}


def _get_parquet_img_lock(key: str) -> threading.Lock:
    with _PARQUET_IMG_LOCKS_GUARD:
        lock = _PARQUET_IMG_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _PARQUET_IMG_LOCKS[key] = lock
        return lock


def _extract_parquet_image_cameras(
    data_path: Path,
    image_keys: list[str],
    *,
    ep_idx: int,
    fps: float,
    filter_by_episode: bool,
    cache_dir: Path | None = None,
) -> list[CameraSource]:
    """Extract HuggingFace/LeRobot embedded Parquet `dtype='image'` struct/bytes columns into cached short-GOP MP4s."""
    if not image_keys or not data_path.is_file():
        return []
    schema_names = set(pq.read_schema(data_path).names)
    present_keys = [k for k in image_keys if k in schema_names]
    if not present_keys:
        return []

    st = data_path.stat()
    out_dir = cache_dir if cache_dir is not None else (Path.home() / ".cache" / "vlarux" / "parquet_img_cache")
    out_dir.mkdir(parents=True, exist_ok=True)
    enc_fps = max(1, min(240, int(round(fps)))) if fps > 0 else 20

    # Determine which keys are still missing from disk cache so we only read Parquet once for uncached columns
    target_paths: dict[str, tuple[str, Path]] = {}
    uncached_keys: list[str] = []
    for ik in present_keys:
        digest = hashlib.sha256(
            f"{data_path.resolve()}|{st.st_size}|{st.st_mtime_ns}|{ep_idx}|{ik}".encode()
        ).hexdigest()[:20]
        dst = out_dir / f"{digest}.mp4"
        target_paths[ik] = (digest, dst)
        if not (dst.is_file() and dst.stat().st_size > 256):
            uncached_keys.append(ik)

    if uncached_keys:
        filters = [("episode_index", "==", ep_idx)] if (filter_by_episode and "episode_index" in schema_names) else None
        tbl = pq.read_table(data_path, columns=uncached_keys, filters=filters)
        cols = tbl.to_pydict()
        for ik in uncached_keys:
            digest, dst = target_paths[ik]
            with _get_parquet_img_lock(digest):
                if dst.is_file() and dst.stat().st_size > 256:
                    continue
                items = cols.get(ik, [])
                if not items:
                    continue
                tmp = out_dir / f".{digest}.{os.getpid()}.{uuid.uuid4().hex[:8]}.mp4"
                container = None
                wrote = 0
                try:
                    stream = None
                    target_w = 0
                    target_h = 0
                    for raw_item in items[:_MAX_EMBEDDED_FRAMES_PER_EP]:
                        raw_bytes: bytes | None = None
                        if isinstance(raw_item, dict) and isinstance(raw_item.get("bytes"), (bytes, bytearray, memoryview)):
                            raw_bytes = bytes(raw_item["bytes"])
                        elif isinstance(raw_item, (bytes, bytearray, memoryview)):
                            raw_bytes = bytes(raw_item)
                        if not raw_bytes:
                            continue
                        with Image.open(io.BytesIO(raw_bytes)) as im:
                            im_rgb = im.convert("RGB")
                            w0, h0 = im_rgb.size
                            if w0 < 2 or h0 < 2 or w0 > _MAX_EMBEDDED_IMAGE_DIM or h0 > _MAX_EMBEDDED_IMAGE_DIM:
                                continue
                            if container is None:
                                target_w = max(2, w0 - (w0 % 2))
                                target_h = max(2, h0 - (h0 % 2))
                                container = av.open(str(tmp), mode="w", options={"movflags": "+faststart"})
                                stream = container.add_stream("libx264", rate=enc_fps)
                                stream.width = target_w
                                stream.height = target_h
                                stream.pix_fmt = "yuv420p"
                                stream.options = {
                                    "profile": "baseline",
                                    "preset": "ultrafast",
                                    "crf": "24",
                                    "g": "10",
                                    "keyint_min": "10",
                                    "sc_threshold": "0",
                                    "bf": "0",
                                }
                            if w0 != target_w or h0 != target_h:
                                im_rgb = im_rgb.resize((target_w, target_h), Image.Resampling.BILINEAR)
                            arr = np.ascontiguousarray(np.asarray(im_rgb, dtype=np.uint8))
                        assert container is not None and stream is not None
                        vf = av.VideoFrame.from_ndarray(arr, format="rgb24")
                        for pkt in stream.encode(vf):
                            container.mux(pkt)
                        wrote += 1
                    if container is not None and stream is not None:
                        for pkt in stream.encode():
                            container.mux(pkt)
                        container.close()
                        container = None
                    if wrote > 0 and tmp.is_file() and tmp.stat().st_size > 256:
                        os.replace(tmp, dst)
                    else:
                        tmp.unlink(missing_ok=True)
                except Exception:
                    if container is not None:
                        with contextlib.suppress(Exception):
                            container.close()
                    tmp.unlink(missing_ok=True)

    cameras: list[CameraSource] = []
    for ik in present_keys:
        _digest, dst = target_paths[ik]
        if dst.is_file() and dst.stat().st_size > 256:
            pr = probe_video(dst)
            cameras.append(
                CameraSource(
                    camera_key=ik.replace("observation.images.", ""),
                    video_path=str(dst),
                    fps=pr.fps,
                    width=pr.width,
                    height=pr.height,
                    frame_count=pr.frame_count,
                    codec=pr.codec,
                )
            )
    return cameras


def _flatten_feature_names(feat_meta: dict[str, Any], dim: int, prefix: str) -> list[str]:
    names = feat_meta.get("names")
    if isinstance(names, list) and len(names) == dim:
        return [str(n) for n in names]
    if isinstance(names, dict):
        flat: list[str] = []
        for v in names.values():
            if isinstance(v, list):
                flat.extend(str(x) for x in v)
        if len(flat) == dim:
            return flat
    return [f"{prefix}_{i}" for i in range(dim)]


_SAFE_FMT_SPEC_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)(?::0?(\d{1,2})d)?\}")


def _safe_format_path_template(tpl: str, values: dict[str, Any]) -> str:
    """Safely format untrusted LeRobot path templates (blocks format-width DoS & unknown placeholders)."""
    if len(tpl) > 512:
        raise ValueError("Path template exceeds 512 chars")

    def _sub(match: re.Match[str]) -> str:
        key = match.group(1)
        width_s = match.group(2)
        if key not in values:
            raise ValueError(f"Unknown template key '{key}'")
        val = values[key]
        if width_s is not None:
            width = min(16, int(width_s))
            return f"{int(val):0{width}d}"
        return str(val)

    rendered = _SAFE_FMT_SPEC_RE.sub(_sub, tpl)
    if "{" in rendered or "}" in rendered:
        raise ValueError(f"Unsupported or malformed path template: {tpl}")
    return rendered


def _extract_matrix(col: list[Any], expected_dim: int = 0) -> list[list[float]]:
    """Extract uniform 2D float matrix, avoiding ragged empty rows or raw None/non-finite crashes."""
    inferred_dim = expected_dim
    if inferred_dim <= 0:
        for item in col:
            if isinstance(item, (list, tuple, np.ndarray)) and len(item) > 0:
                inferred_dim = len(item)
                break
            if item is not None and not isinstance(item, (list, tuple, np.ndarray)):
                inferred_dim = 1
                break
    if inferred_dim <= 0:
        return []

    rows: list[list[float]] = []
    for item in col:
        if item is None:
            rows.append([float("nan")] * inferred_dim)
        elif isinstance(item, (list, tuple, np.ndarray)):
            vec = [parse_telemetry_float(x) for x in item]
            if len(vec) < inferred_dim:
                vec.extend([float("nan")] * (inferred_dim - len(vec)))
            rows.append(vec[:inferred_dim])
        else:
            rows.append([parse_telemetry_float(item)] + [float("nan")] * (inferred_dim - 1))
    return rows


def _load_lerobot_v3_dataset(
    dataset_root: Path,
    label: str,
    run_id: str,
    task_group_override: str | None = None,
    eval_outcomes: dict[tuple[str, int], tuple[bool | None, int | None, float | None, float | None]] | None = None,
) -> tuple[RunRecord, TelemetryLoader]:
    """Read HuggingFace LeRobot Dataset v3.0 (meta/info.json + tasks.parquet + sharded episodes/data Parquet + concat MP4)."""
    info = load_json_tolerant(dataset_root / "meta" / "info.json")
    warnings: list[str] = []

    if info.get("storage_format") == "lance":
        warnings.append(
            "Dataset uses `storage_format='lance'` (LanceDB backend). v0.1 supports Parquet/MP4 natively; "
            "convert or inspect Parquet mirrors for full step waveforms."
        )

    raw_fps_v3 = clean_float(info.get("fps"))
    fps = raw_fps_v3 if (raw_fps_v3 is not None and raw_fps_v3 > 0.0) else 30.0
    features = info.get("features", {}) if isinstance(info.get("features"), dict) else {}
    data_tpl = str(info.get("data_path") or "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet")
    video_tpl = info.get("video_path") or "videos/{video_key}/chunk-{chunk_index:03d}/file-{file_index:03d}.mp4"

    action_meta = features.get("action", {}) if isinstance(features.get("action"), dict) else {}
    state_meta = features.get("observation.state", {}) if isinstance(features.get("observation.state"), dict) else {}
    action_shape = action_meta.get("shape", [])
    state_shape = state_meta.get("shape", [])
    action_dim = int(action_shape[-1]) if isinstance(action_shape, list) and action_shape else 0
    state_dim = int(state_shape[-1]) if isinstance(state_shape, list) and state_shape else 0
    action_names = _flatten_feature_names(action_meta, action_dim, "action") if action_dim else []
    state_names = _flatten_feature_names(state_meta, state_dim, "state") if state_dim else []

    video_keys = [
        k for k, v in features.items() if isinstance(v, dict) and v.get("dtype") == "video"
    ]
    image_keys = [
        k for k, v in features.items() if isinstance(v, dict) and v.get("dtype") == "image"
    ]
    embedded_img_eps_extracted = 0
    embedded_img_cap_warned = False

    # Read meta/tasks.parquet (index='task' or string column + task_index)
    task_idx_to_name: dict[int, str] = {}
    tasks_pq = dataset_root / "meta" / "tasks.parquet"
    if tasks_pq.exists():
        t_table = pq.read_table(tasks_pq)
        t_dict = t_table.to_pydict()
        # Handle pandas-saved index named 'task' or '__index_level_0__'
        name_col = None
        for cand in ("task", "__index_level_0__", "description"):
            if cand in t_dict:
                name_col = t_dict[cand]
                break
        idx_col = t_dict.get("task_index")
        if name_col is not None and idx_col is not None:
            for ti, tn in zip(idx_col, name_col, strict=True):
                task_idx_to_name[int(ti)] = str(tn)

    # Read sharded meta/episodes/chunk-XXX/file-XXX.parquet
    ep_meta_files = sorted((dataset_root / "meta" / "episodes").rglob("*.parquet"))
    ep_rows: list[dict[str, Any]] = []
    for ef in ep_meta_files:
        tbl = pq.read_table(ef)
        ep_rows.extend(tbl.to_pylist())

    episodes: list[EpisodeRecord] = []
    ep_data_locator: dict[str, tuple[Path, int, int, int]] = {}  # uid -> (parquet_path, ep_idx, from_i, to_i)
    video_probe_cache: dict[str, tuple[float, int, int, int, str]] = {}
    # Batch shard outcome peeks once per unique Parquet shard -> O(S) instead of O(E*N)!
    shard_outcomes_cache: dict[Path, dict[int, tuple[bool | None, float | None, float | None]]] = {}

    def _get_shard_outcomes(shard_path: Path) -> dict[int, tuple[bool | None, float | None, float | None]]:
        if shard_path in shard_outcomes_cache:
            return shard_outcomes_cache[shard_path]
        result: dict[int, tuple[bool | None, float | None, float | None]] = {}
        if not shard_path.is_file():
            shard_outcomes_cache[shard_path] = result
            return result
        schema_names = set(pq.read_schema(shard_path).names)
        cols = [c for c in ("episode_index", "next.success", "next.reward") if c in schema_names]
        if "episode_index" in cols and len(cols) > 1:
            mini = pq.read_table(shard_path, columns=cols).to_pydict()
            ep_col = mini.get("episode_index", [])
            succ_col = mini.get("next.success")
            rew_col = mini.get("next.reward")
            acc_succ: dict[int, bool] = {}
            acc_rew_sum: dict[int, float] = {}
            acc_rew_max: dict[int, float] = {}
            for i, raw_e in enumerate(ep_col):
                if raw_e is None:
                    continue
                ei = int(raw_e)
                if succ_col is not None and isinstance(succ_col[i],bool):
                    acc_succ[ei] = acc_succ.get(ei, False) or bool(succ_col[i])
                if rew_col is not None:
                    rv = clean_float(rew_col[i])
                    if rv is not None:
                        acc_rew_sum[ei] = acc_rew_sum.get(ei, 0.0) + rv
                        acc_rew_max[ei] = max(acc_rew_max.get(ei, rv), rv)
            all_eis = set(acc_succ.keys()) | set(acc_rew_sum.keys())
            for ei in all_eis:
                result[ei] = (
                    acc_succ.get(ei),
                    acc_rew_sum.get(ei),
                    acc_rew_max.get(ei),
                )
        shard_outcomes_cache[shard_path] = result
        return result

    for row in sorted(ep_rows, key=lambda r: int(r.get("episode_index", 0))):
        ep_idx = int(row.get("episode_index", 0))
        length = int(row.get("length", 0))
        tasks_val = row.get("tasks")
        if task_group_override:
            task_name = task_group_override
        elif isinstance(tasks_val, list) and tasks_val:
            task_name = str(tasks_val[0])
        elif isinstance(tasks_val, str) and tasks_val:
            task_name = tasks_val
        else:
            task_name = task_idx_to_name.get(int(row.get("task_index", 0)), "default")

        data_chunk = int(row.get("data/chunk_index", 0))
        data_file = int(row.get("data/file_index", 0))
        try:
            data_path = safe_resolve_under(
                dataset_root,
                _safe_format_path_template(data_tpl, {"chunk_index": data_chunk, "file_index": data_file}),
            )
        except (ValueError, KeyError, IndexError) as exc:
            warnings.append(f"Skipped unsafe LeRobot v3 data_path for ep {ep_idx}: {exc}")
            data_path = dataset_root / "__blocked__"
        from_idx = int(row.get("dataset_from_index", 0))
        to_idx = int(row.get("dataset_to_index", from_idx + length))

        # Check outcome from eval_outcomes override OR cached per-shard Parquet peek
        succ: bool | None = None
        seed: int | None = None
        total_reward: float | None = None
        max_reward: float | None = None
        if eval_outcomes and (task_name, ep_idx) in eval_outcomes:
            succ, seed, total_reward, max_reward = eval_outcomes[(task_name, ep_idx)]
        else:
            shard_map = _get_shard_outcomes(data_path)
            if ep_idx in shard_map:
                succ, total_reward, max_reward = shard_map[ep_idx]
            # Some HIL recordings store the operator verdict only in meta/episodes.
            # A completed task can include human control. Never infer autonomy or a seed.
            verdict = row.get("episode_success")
            label_success = recorded_success(verdict)
            if isinstance(verdict, str) and verdict in ("success", "failure"):
                label_success = verdict == "success"
            if label_success is not None:
                if succ is not None and succ != label_success:
                    warnings.append(f"Episode {ep_idx}: episode_success and next.success conflict, outcome unknown")
                    succ = None
                else:
                    succ = label_success

        outcome = (
            EpisodeOutcome.SUCCESS
            if succ is True
            else (EpisodeOutcome.FAIL if succ is False else EpisodeOutcome.UNKNOWN)
        )

        cameras: list[CameraSource] = []
        if video_tpl:
            for vkey in video_keys:
                vc = row.get(f"videos/{vkey}/chunk_index")
                vf = row.get(f"videos/{vkey}/file_index")
                fts = clean_float(row.get(f"videos/{vkey}/from_timestamp")) or 0.0
                tts = clean_float(row.get(f"videos/{vkey}/to_timestamp"))
                if vc is None or vf is None:
                    continue
                try:
                    vpath = safe_resolve_under(
                        dataset_root,
                        _safe_format_path_template(
                            str(video_tpl),
                            {"video_key": vkey, "chunk_index": int(vc), "file_index": int(vf)},
                        ),
                    )
                except (ValueError, KeyError, IndexError) as exc:
                    warnings.append(f"Skipped unsafe LeRobot v3 video_path for ep {ep_idx}: {exc}")
                    continue
                if not vpath.is_file():
                    continue
                vstr = str(vpath)
                if vstr not in video_probe_cache:
                    pr = probe_video(vpath)
                    video_probe_cache[vstr] = (pr.fps, pr.width, pr.height, pr.frame_count, pr.codec)
                vfps, vw, vh, vfc, vcodec = video_probe_cache[vstr]
                ep_fc = (
                    int(round((tts - fts) * vfps))
                    if (tts is not None and tts > fts)
                    else (length or vfc)
                )
                short_cam = vkey.replace("observation.images.", "")
                cameras.append(
                    CameraSource(
                        camera_key=short_cam,
                        video_path=vstr,
                        fps=vfps,
                        width=vw,
                        height=vh,
                        frame_count=max(1, ep_fc),
                        codec=vcodec,
                        from_timestamp=fts,
                        to_timestamp=tts,
                    )
                )

        if not cameras and image_keys and data_path.is_file():
            if embedded_img_eps_extracted < _MAX_EMBEDDED_IMAGE_EPISODES:
                cameras = _extract_parquet_image_cameras(
                    data_path,
                    image_keys,
                    ep_idx=ep_idx,
                    fps=fps,
                    filter_by_episode=True,
                )
                if cameras:
                    embedded_img_eps_extracted += 1
            elif not embedded_img_cap_warned:
                embedded_img_cap_warned = True
                warnings.append(
                    f"Embedded Parquet image extraction capped to first {_MAX_EMBEDDED_IMAGE_EPISODES} episodes for fast startup."
                )

        pair_key = f"{task_name}::seed{seed}" if seed is not None else f"{task_name}::ep{ep_idx:04d}"
        base_uid = f"{run_id}::{pair_key}"
        ep_uid = base_uid
        dup_n = 1
        while ep_uid in ep_data_locator:
            ep_uid = f"{base_uid}#{dup_n}"
            dup_n += 1
        ep_data_locator[ep_uid] = (data_path, ep_idx, from_idx, to_idx)

        episodes.append(
            EpisodeRecord(
                episode_uid=ep_uid,
                pair_key=pair_key,
                task_name=task_name,
                task_id=0,
                episode_index=ep_idx,
                seed=seed,
                outcome=outcome,
                success=succ,
                total_reward=total_reward,
                max_reward=max_reward,
                num_steps=length,
                fps=fps,
                duration_s=(length / fps) if fps > 0 else 0.0,
                cameras=cameras,
                has_actions=action_dim > 0,
                has_states=state_dim > 0,
                has_chunks=False,
                has_latency=False,
                action_dim=action_dim,
                state_dim=state_dim,
                action_names=action_names,
                state_names=state_names,
            )
        )

    def _load_telemetry(ep_uid: str) -> EpisodeTelemetry:
        loc = ep_data_locator.get(ep_uid)
        if not loc or not loc[0].is_file():
            return EpisodeTelemetry(episode_uid=ep_uid)
        dpath, ep_idx, _, _ = loc
        schema_names = set(pq.read_schema(dpath).names)
        want = [
            c
            for c in ("episode_index", "timestamp", "observation.state", "action", "next.reward", "next.done")
            if c in schema_names
        ]
        if not want:
            return EpisodeTelemetry(episode_uid=ep_uid)
        if "episode_index" in schema_names:
            tbl = pq.read_table(dpath, columns=want, filters=[("episode_index", "==", ep_idx)])
        else:
            tbl = pq.read_table(dpath, columns=want)
        cols = tbl.to_pydict()
        n = len(cols.get("timestamp", cols.get("action", cols.get("observation.state", []))))
        if n == 0:
            return EpisodeTelemetry(episode_uid=ep_uid)

        ts = (
            [clean_float_or(x, i / fps) for i, x in enumerate(cols["timestamp"])]
            if "timestamp" in cols
            else [i / fps for i in range(n)]
        )
        states = _extract_matrix(cols["observation.state"], expected_dim=state_dim) if "observation.state" in cols else []
        actions = _extract_matrix(cols["action"], expected_dim=action_dim) if "action" in cols else []
        rewards = [clean_float(x) or 0.0 for x in cols["next.reward"]] if "next.reward" in cols else []
        dones = [bool(x) for x in cols["next.done"]] if "next.done" in cols else []

        return EpisodeTelemetry(
            episode_uid=ep_uid,
            timestamps=ts,
            states=states,
            actions=actions,
            rewards=rewards,
            dones=dones,
            action_names=action_names,
            state_names=state_names,
        )

    ckpt: CheckpointContract | None = None
    if (dataset_root / "meta" / "stats.json").exists():
        ckpt = inspect_checkpoint(dataset_root)

    run = RunRecord(
        run_id=run_id,
        label=label,
        source_path=str(dataset_root.resolve()),
        detected_format=RunFormat.LEROBOT_V3,
        tier=IngestionTier.TIER_0B_STRUCTURED,
        episodes=episodes,
        checkpoint=ckpt,
        warnings=warnings,
        metadata={
            "codebase_version": str(info.get("codebase_version", "v3.0")),
            "robot_type": str(info.get("robot_type") or ""),
            "fps": fps,
        },
    )
    return run, _load_telemetry


def _load_lerobot_v21_dataset(
    dataset_root: Path,
    label: str,
    run_id: str,
) -> tuple[RunRecord, TelemetryLoader]:
    """Read LeRobot v2.1 (used by NVIDIA Isaac-GR00T N1.7: episodes.jsonl, tasks.jsonl, per-episode Parquet/MP4 + optional modality.json)."""
    info = load_json_tolerant(dataset_root / "meta" / "info.json")
    warnings: list[str] = []
    raw_fps_v21 = clean_float(info.get("fps"))
    fps = raw_fps_v21 if (raw_fps_v21 is not None and raw_fps_v21 > 0.0) else 30.0
    chunks_size = max(1, int(info.get("chunks_size", 1000) or 1000))
    features = info.get("features", {}) if isinstance(info.get("features"), dict) else {}
    data_tpl = str(info.get("data_path", "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet"))
    video_tpl = info.get("video_path", "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4")

    # Check GR00T meta/modality.json for semantic action/state slice names!
    action_names: list[str] = []
    state_names: list[str] = []
    modality_path = dataset_root / "meta" / "modality.json"
    if modality_path.exists():
        mod = load_json_tolerant(modality_path)
        if isinstance(mod, dict):
            for kind, target_list in (("action", action_names), ("state", state_names)):
                section = mod.get(kind, {})
                if isinstance(section, dict) and section:
                    dict_specs = [v for v in section.values() if isinstance(v, dict)]
                    if dict_specs:
                        max_end = max(0, max(int(v.get("end", 0)) for v in dict_specs))
                        buf = [f"{kind}_{i}" for i in range(max_end)]
                        for grp, spec in section.items():
                            if isinstance(spec, dict) and "start" in spec and "end" in spec:
                                s = max(0, int(spec["start"]))
                                e = min(len(buf), int(spec["end"]))
                                for j in range(s, e):
                                    buf[j] = f"{grp}[{j - s}]" if (e - s) > 1 else str(grp)
                        target_list.extend(buf)

    action_meta = features.get("action", {}) if isinstance(features.get("action"), dict) else {}
    state_meta = features.get("observation.state", {}) if isinstance(features.get("observation.state"), dict) else {}
    action_dim = int(action_meta.get("shape", [0])[-1]) if action_meta.get("shape") else len(action_names)
    state_dim = int(state_meta.get("shape", [0])[-1]) if state_meta.get("shape") else len(state_names)
    if not action_names and action_dim:
        action_names = _flatten_feature_names(action_meta, action_dim, "action")
    if not state_names and state_dim:
        state_names = _flatten_feature_names(state_meta, state_dim, "state")

    video_keys = [k for k, v in features.items() if isinstance(v, dict) and v.get("dtype") == "video"]
    image_keys = [k for k, v in features.items() if isinstance(v, dict) and v.get("dtype") == "image"]
    embedded_img_eps_extracted = 0
    embedded_img_cap_warned = False

    ep_rows: list[dict[str, Any]] = []
    ep_jsonl = dataset_root / "meta" / "episodes.jsonl"
    if ep_jsonl.exists():
        for line in ep_jsonl.read_text(encoding="utf-8").splitlines():
            if line.strip():
                ep_rows.append(json.loads(line))

    episodes: list[EpisodeRecord] = []
    ep_files: dict[str, Path] = {}

    for row in sorted(ep_rows, key=lambda r: int(r.get("episode_index", 0))):
        ep_idx = int(row.get("episode_index", 0))
        length = int(row.get("length", 0))
        tasks_val = row.get("tasks", [])
        task_name = str(tasks_val[0]) if isinstance(tasks_val, list) and tasks_val else "default"
        ep_chunk = ep_idx // chunks_size

        try:
            dpath = safe_resolve_under(
                dataset_root,
                _safe_format_path_template(data_tpl, {"episode_chunk": ep_chunk, "episode_index": ep_idx}),
            )
        except (ValueError, KeyError, IndexError) as exc:
            warnings.append(f"Skipped unsafe LeRobot v2.1 data_path for ep {ep_idx}: {exc}")
            dpath = dataset_root / "__blocked__"
        succ: bool | None = None
        if isinstance(row.get("success"), bool):
            succ = bool(row["success"])
        elif dpath.is_file():
            schema_names = set(pq.read_schema(dpath).names)
            if "next.success" in schema_names:
                vals = pq.read_table(dpath, columns=["next.success"]).to_pydict()["next.success"]
                succ = any(bool(v) for v in vals)

        outcome = (
            EpisodeOutcome.SUCCESS
            if succ is True
            else (EpisodeOutcome.FAIL if succ is False else EpisodeOutcome.UNKNOWN)
        )

        cameras: list[CameraSource] = []
        if video_tpl:
            for vkey in video_keys:
                try:
                    vpath = safe_resolve_under(
                        dataset_root,
                        _safe_format_path_template(
                            str(video_tpl),
                            {"episode_chunk": ep_chunk, "video_key": vkey, "episode_index": ep_idx},
                        ),
                    )
                except (ValueError, KeyError, IndexError) as exc:
                    warnings.append(f"Skipped unsafe LeRobot v2.1 video_path for ep {ep_idx}: {exc}")
                    continue
                if not vpath.is_file():
                    continue
                pr = probe_video(vpath)
                cameras.append(
                    CameraSource(
                        camera_key=vkey.replace("observation.images.", ""),
                        video_path=str(vpath),
                        fps=pr.fps,
                        width=pr.width,
                        height=pr.height,
                        frame_count=pr.frame_count,
                        codec=pr.codec,
                    )
                )

        if not cameras and image_keys and dpath.is_file():
            if embedded_img_eps_extracted < _MAX_EMBEDDED_IMAGE_EPISODES:
                cameras = _extract_parquet_image_cameras(
                    dpath,
                    image_keys,
                    ep_idx=ep_idx,
                    fps=fps,
                    filter_by_episode=False,
                )
                if cameras:
                    embedded_img_eps_extracted += 1
            elif not embedded_img_cap_warned:
                embedded_img_cap_warned = True
                warnings.append(
                    f"Embedded Parquet image extraction capped to first {_MAX_EMBEDDED_IMAGE_EPISODES} episodes for fast startup."
                )

        pair_key = f"{task_name}::ep{ep_idx:04d}"
        base_uid = f"{run_id}::{pair_key}"
        ep_uid = base_uid
        dup_n = 1
        while ep_uid in ep_files:
            ep_uid = f"{base_uid}#{dup_n}"
            dup_n += 1
        ep_files[ep_uid] = dpath

        episodes.append(
            EpisodeRecord(
                episode_uid=ep_uid,
                pair_key=pair_key,
                task_name=task_name,
                episode_index=ep_idx,
                outcome=outcome,
                success=succ,
                num_steps=length,
                fps=fps,
                duration_s=(length / fps) if fps > 0 else 0.0,
                cameras=cameras,
                has_actions=action_dim > 0,
                has_states=state_dim > 0,
                action_dim=action_dim,
                state_dim=state_dim,
                action_names=action_names,
                state_names=state_names,
            )
        )

    def _load_telemetry(ep_uid: str) -> EpisodeTelemetry:
        dpath = ep_files.get(ep_uid)
        if not dpath or not dpath.is_file():
            return EpisodeTelemetry(episode_uid=ep_uid)
        schema_names = set(pq.read_schema(dpath).names)
        want = [
            c
            for c in ("frame_index", "timestamp", "observation.state", "action", "next.reward", "next.done")
            if c in schema_names
        ]
        cols = pq.read_table(dpath, columns=want).to_pydict() if want else {}
        n = len(cols.get("frame_index", cols.get("timestamp", cols.get("action", []))))
        ts = (
            [clean_float_or(x, i / fps) for i, x in enumerate(cols["timestamp"])]
            if "timestamp" in cols
            else [i / fps for i in range(n)]
        )
        states = _extract_matrix(cols["observation.state"], expected_dim=state_dim) if "observation.state" in cols else []
        actions = _extract_matrix(cols["action"], expected_dim=action_dim) if "action" in cols else []
        rewards = [clean_float(x) or 0.0 for x in cols["next.reward"]] if "next.reward" in cols else []
        dones = [bool(x) for x in cols["next.done"]] if "next.done" in cols else []
        return EpisodeTelemetry(
            episode_uid=ep_uid,
            timestamps=ts,
            states=states,
            actions=actions,
            rewards=rewards,
            dones=dones,
            action_names=action_names,
            state_names=state_names,
        )

    ckpt = inspect_checkpoint(dataset_root) if (dataset_root / "meta" / "stats.json").exists() else None
    run = RunRecord(
        run_id=run_id,
        label=label,
        source_path=str(dataset_root.resolve()),
        detected_format=RunFormat.LEROBOT_V21,
        tier=IngestionTier.TIER_0B_STRUCTURED,
        episodes=episodes,
        checkpoint=ckpt,
        warnings=warnings,
        metadata={"codebase_version": str(info.get("codebase_version", "v2.1")), "has_groot_modality": modality_path.exists()},
    )
    return run, _load_telemetry


def load_lerobot_dataset(dataset_root: Path, label: str, run_id: str) -> tuple[RunRecord, TelemetryLoader]:
    """Auto-route LeRobot Dataset v3.0 vs v2.1 based on `meta/info.json` and layout."""
    info = load_json_tolerant(dataset_root / "meta" / "info.json")
    ver = str(info.get("codebase_version", ""))
    if ver.startswith("v3") or (dataset_root / "meta" / "episodes").is_dir():
        return _load_lerobot_v3_dataset(dataset_root, label, run_id)
    return _load_lerobot_v21_dataset(dataset_root, label, run_id)


def _eval_success(pe: dict[str, Any], outcomes: list[object], index: int) -> bool | None:
    if index >= len(outcomes):
        return recorded_success(pe.get("success"))
    summary = recorded_success(outcomes[index])
    if "success" in pe and recorded_success(pe["success"]) != summary:
        return None
    return summary


def load_lerobot_eval_dir(eval_root: Path, label: str, run_id: str) -> tuple[RunRecord, TelemetryLoader]:
    """Read HuggingFace `lerobot-eval` output (`eval_info.json` CLI or API shape + `videos/` or `recordings/` v3.0)."""
    eval_info = load_json_tolerant(eval_root / "eval_info.json")
    task_descs: dict[str, str] = {}
    td_path = eval_root / "task_descriptions.json"
    if td_path.exists():
        raw_td = load_json_tolerant(td_path)
        if isinstance(raw_td, dict):
            task_descs = {str(k): str(v) for k, v in raw_td.items()}

    # If `--eval.recording=true`, recordings/<group>_<id>/ contains full LeRobot v3.0 datasets!
    meta = {"protocol_id":eval_info.get("protocol_id"), "control_hz":eval_info.get("control_hz")} if isinstance(eval_info,dict) else {}
    recordings_dir = eval_root / "recordings"
    if recordings_dir.is_dir():
        sub_datasets = sorted(p.parent.parent for p in recordings_dir.rglob("meta/info.json"))
        if sub_datasets:
            initial_states: dict[tuple[str,int],str|int|None] = {}
            # Build lookup of eval outcomes from eval_info.json
            outcome_map: dict[tuple[str, int], tuple[bool | None, int | None, float | None, float | None]] = {}
            for pt in eval_info.get("per_task", []) if isinstance(eval_info, dict) else []:
                t_key = f"{pt.get('task_group', 'default')}_{pt.get('task_id', 0)}"
                t_name = task_descs.get(t_key, t_key)
                metrics = pt.get("metrics", {})
                for index, pe in enumerate(metrics.get("per_episode", [])):
                    key = (t_name, int(pe.get("episode_ix", index)))
                    if key in outcome_map:
                        raise ValueError(f"Duplicate evaluation index: {key}")
                    initial_states[key] = pe.get("initial_state_id")
                    outcome_map[key] = (
                        _eval_success(pe,metrics.get("successes",[]),index),
                        recorded_seed(pe.get("seed")),
                        clean_float(pe.get("sum_reward")),
                        clean_float(pe.get("max_reward")),
                    )

            all_episodes: list[EpisodeRecord] = []
            loaders: dict[str, tuple[TelemetryLoader, str]] = {}
            all_warnings: list[str] = []
            for ds_dir in sub_datasets:
                rel_key = ds_dir.name
                t_name = task_descs.get(rel_key, rel_key)
                sub_run, sub_loader = _load_lerobot_v3_dataset(
                    ds_dir, label=label, run_id=run_id, task_group_override=t_name, eval_outcomes=outcome_map
                )
                all_warnings.extend(sub_run.warnings)
                for ep in sub_run.episodes:
                    orig_uid = ep.episode_uid
                    uid = orig_uid
                    dup_n = 1
                    while uid in loaders:
                        uid = f"{orig_uid}#sub{dup_n}"
                        dup_n += 1
                    if uid != orig_uid:
                        ep = ep.model_copy(update={"episode_uid": uid})
                    ep.source_meta["initial_state_id"] = initial_states.get((t_name,ep.episode_index))
                    all_episodes.append(ep)
                    loaders[uid] = (sub_loader, orig_uid)

            def _dispatch(uid: str) -> EpisodeTelemetry:
                entry = loaders.get(uid)
                if not entry:
                    return EpisodeTelemetry(episode_uid=uid)
                sub_loader, orig_uid = entry
                tel = sub_loader(orig_uid)
                return tel if tel.episode_uid == uid else tel.model_copy(update={"episode_uid": uid})

            ckpt = inspect_checkpoint(eval_root) if (eval_root / "config.json").exists() else None
            return (
                RunRecord(
                    run_id=run_id,
                    label=label,
                    source_path=str(eval_root.resolve()),
                    metadata=meta,
                    detected_format=RunFormat.LEROBOT_V3,
                    tier=IngestionTier.TIER_0B_STRUCTURED,
                    episodes=all_episodes,
                    checkpoint=ckpt,
                    warnings=all_warnings,
                ),
                _dispatch,
            )

    # Standard `lerobot-eval` (`recording=False`): `eval_info.json` + `videos/{group}_{id}/eval_episode_{k}.mp4`
    episodes: list[EpisodeRecord] = []
    seen_uids: set[str] = set()
    warnings: list[str] = []

    def _resolve_video(raw_p: str, group_key: str, ep_ix: int) -> Path | None:
        root_resolved = eval_root.resolve()
        if raw_p and "\x00" not in raw_p:
            # Allow only paths contained inside eval_root (blocks untrusted metadata traversal)
            try:
                rel = safe_resolve_under(eval_root, raw_p)
                if rel.is_file():
                    return rel
            except ValueError:
                p = Path(raw_p)
                if p.is_absolute():
                    resolved_abs = p.resolve()
                    if resolved_abs.is_relative_to(root_resolved) and resolved_abs.is_file():
                        return resolved_abs
        for rel_cand in (
            f"videos/{group_key}/eval_episode_{ep_ix}.mp4",
            f"videos/eval_episode_{ep_ix}.mp4",
        ):
            try:
                cand = safe_resolve_under(eval_root, rel_cand)
            except ValueError:
                continue
            if cand.is_file():
                return cand
        return None

    if isinstance(eval_info, dict) and "per_task" in eval_info:
        # CLI `eval_policy_all()` shape
        for pt in eval_info.get("per_task", []):
            grp = str(pt.get("task_group", "default"))
            tid = int(pt.get("task_id", 0))
            gkey = f"{grp}_{tid}"
            task_name = task_descs.get(gkey, gkey) if pt.get("task_group") and "task_id" in pt else "default"
            metrics = pt.get("metrics", {})
            per_ep = metrics.get("per_episode", [])
            vpaths = metrics.get("video_paths", [])
            successes = metrics.get("successes", [])
            sum_rews = metrics.get("sum_rewards", [])
            max_rews = metrics.get("max_rewards", [])

            count = max(len(per_ep), len(successes))
            for i in range(count):
                pe = per_ep[i] if i < len(per_ep) else {}
                ep_ix = int(pe.get("episode_ix", i))
                succ = _eval_success(pe,successes,i)
                seed = recorded_seed(pe.get("seed"))
                s_rew = clean_float(pe.get("sum_reward", sum_rews[i] if i < len(sum_rews) else None))
                m_rew = clean_float(pe.get("max_reward", max_rews[i] if i < len(max_rews) else None))

                cameras: list[CameraSource] = []
                n_frames = 0
                fps = 30.0
                raw_vp = vpaths[i] if i < len(vpaths) else ""
                resolved = _resolve_video(str(raw_vp), gkey, ep_ix)
                if resolved is not None:
                    pr = probe_video(resolved)
                    cameras.append(
                        CameraSource(
                            camera_key="primary",
                            video_path=str(resolved),
                            fps=pr.fps,
                            width=pr.width,
                            height=pr.height,
                            frame_count=pr.frame_count,
                            codec=pr.codec,
                        )
                    )
                    n_frames = pr.frame_count
                    fps = pr.fps

                pair_key = f"{task_name}::seed{seed}" if seed is not None else f"{task_name}::ep{ep_ix:04d}"
                base_uid = f"{run_id}::{pair_key}"
                ep_uid = base_uid
                dup_n = 1
                while ep_uid in seen_uids:
                    ep_uid = f"{base_uid}#dup{dup_n}"
                    dup_n += 1
                seen_uids.add(ep_uid)
                episodes.append(
                    EpisodeRecord(
                        episode_uid=ep_uid,
                        pair_key=pair_key,
                        task_name=task_name,
                        task_id=tid,
                        episode_index=ep_ix,
                        seed=seed,
                        source_meta={"initial_state_id":pe.get("initial_state_id")},
                        prompt=task_descs.get(gkey),
                        outcome=(
                            EpisodeOutcome.SUCCESS
                            if succ is True
                            else (EpisodeOutcome.FAIL if succ is False else EpisodeOutcome.UNKNOWN)
                        ),
                        success=succ,
                        total_reward=s_rew,
                        max_reward=m_rew,
                        num_steps=n_frames,
                        fps=fps,
                        duration_s=(n_frames / fps) if fps > 0 else 0.0,
                        cameras=cameras,
                    )
                )
    elif isinstance(eval_info, dict) and "per_episode" in eval_info:
        # Single-env Python API `eval_policy()` shape
        vpaths = eval_info.get("video_paths", [])
        for i, pe in enumerate(eval_info.get("per_episode", [])):
            ep_ix = int(pe.get("episode_ix", i))
            succ = _eval_success(pe,eval_info.get("successes",[]),i)
            task = pe.get("task_name") or eval_info.get("task_name")
            name = task.strip() if isinstance(task,str) and task.strip() else "default"
            seed = recorded_seed(pe.get("seed"))
            cameras = []
            n_frames = 0
            fps = 30.0
            raw_vp = vpaths[i] if i < len(vpaths) else ""
            resolved = _resolve_video(str(raw_vp), "default", ep_ix)
            if resolved is not None:
                pr = probe_video(resolved)
                cameras.append(
                    CameraSource(
                        camera_key="primary",
                        video_path=str(resolved),
                        fps=pr.fps,
                        width=pr.width,
                        height=pr.height,
                        frame_count=pr.frame_count,
                        codec=pr.codec,
                    )
                )
                n_frames = pr.frame_count
                fps = pr.fps
            pair_key = f"{name}::seed{seed}" if seed is not None else f"{name}::ep{ep_ix:04d}"
            base_uid = f"{run_id}::{pair_key}"
            ep_uid = base_uid
            dup_n = 1
            while ep_uid in seen_uids:
                ep_uid = f"{base_uid}#dup{dup_n}"
                dup_n += 1
            seen_uids.add(ep_uid)
            episodes.append(
                EpisodeRecord(
                    episode_uid=ep_uid,
                    pair_key=pair_key,
                    task_name=name,
                    episode_index=ep_ix,
                    seed=seed,
                    source_meta={"initial_state_id":pe.get("initial_state_id")},
                    outcome=(
                        EpisodeOutcome.SUCCESS
                        if succ is True
                        else (EpisodeOutcome.FAIL if succ is False else EpisodeOutcome.UNKNOWN)
                    ),
                    success=succ,
                    total_reward=clean_float(pe.get("sum_reward")),
                    max_reward=clean_float(pe.get("max_reward")),
                    num_steps=n_frames,
                    fps=fps,
                    duration_s=(n_frames / fps) if fps > 0 else 0.0,
                    cameras=cameras,
                )
            )

    if episodes and all(not ep.has_actions for ep in episodes):
        warnings.append(
            "LeRobot `eval_info.json` was recorded with default `recording=False` (MP4 + metrics only). "
            "Pass `--eval.recording=true` for Parquet telemetry or use `vlarux tap` for full [H, A] Action Chunk Whiskers."
        )

    ckpt = inspect_checkpoint(eval_root) if (eval_root / "config.json").exists() else None

    def _empty(uid: str) -> EpisodeTelemetry:
        return EpisodeTelemetry(episode_uid=uid)

    return (
        RunRecord(
            run_id=run_id,
            label=label,
            source_path=str(eval_root.resolve()),
                    metadata=meta,
            detected_format=RunFormat.LEROBOT_EVAL,
            tier=IngestionTier.TIER_0A_VIDEO,
            episodes=episodes,
            checkpoint=ckpt,
            warnings=warnings,
        ),
        _empty,
    )
