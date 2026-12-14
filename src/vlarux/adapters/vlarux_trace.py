from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from vlarux.adapters.base import (
    clean_float,
    clean_float_or,
    load_json_tolerant,
    parse_telemetry_float,
    recorded_seed,
    safe_resolve_under,
)
from vlarux.adapters.checkpoint import inspect_checkpoint
from vlarux.adapters.mp4_folder import TelemetryLoader
from vlarux.ir.models import (
    ActionChunkRecord,
    CameraSource,
    EpisodeOutcome,
    EpisodeRecord,
    EpisodeTelemetry,
    IngestionTier,
    LatencyPoint,
    RunFormat,
    RunRecord,
)
from vlarux.media.proxy import probe_video


def load_vlarux_trace(trace_root: Path, label: str, run_id: str) -> tuple[RunRecord, TelemetryLoader]:
    """Tier-1 adapter for `.vlarux` trace bundles created by `vlarux tap` or native producers.

    Layout:
      <trace_dir>/
        vlarux_manifest.json
        episodes/<ep_id>/
          steps.parquet          # timestamp_s, step_index, state, action, reward, done,
                                 # total_rtt_ms, policy_infer_ms, server_infer_ms, prev_total_ms
          chunks.jsonl           # {"step_index": int, "timestamp_s": float, "chunk": [[...]], "executed_steps": int}
          <cam_key>.mp4
    """
    manifest = load_json_tolerant(trace_root / "vlarux_manifest.json")
    manifest_dict = manifest if isinstance(manifest, dict) else {}
    prediction_only = manifest_dict.get("producer") == "vlarux-tap"
    ep_entries = manifest_dict.get("episodes", [])
    if not isinstance(ep_entries, list):
        ep_entries = []
    raw_act_names = manifest_dict.get("action_names")
    action_names_default = [str(x) for x in raw_act_names] if isinstance(raw_act_names, list) else []
    raw_st_names = manifest_dict.get("state_names")
    state_names_default = [str(x) for x in raw_st_names] if isinstance(raw_st_names, list) else []
    raw_fps_default = clean_float_or(manifest_dict.get("fps"), 30.0)
    fps_default = raw_fps_default if raw_fps_default > 0.0 else 30.0

    def _safe_int(val: Any, default: int) -> int:
        if isinstance(val, bool) or val is None:
            return default
        try:
            return int(val)
        except (TypeError, ValueError):
            return default

    episodes: list[EpisodeRecord] = []
    ep_dirs: dict[str, Path] = {}
    warnings: list[str] = []
    if prediction_only:
        warnings.append("Tap records predictions per request. Client execution and outcomes are unknown.")

    for idx, entry in enumerate(ep_entries):
        if not isinstance(entry, dict):
            continue
        raw_ep_dir = str(entry.get("dir") or f"episodes/ep_{idx:04d}")
        try:
            ep_dir = safe_resolve_under(trace_root, raw_ep_dir)
        except ValueError as exc:
            warnings.append(f"Blocked unsafe episode dir in vlarux_manifest.json: {exc}")
            continue
        task_name = str(entry.get("task_name") or "default")
        ep_idx = _safe_int(entry.get("episode_index"), idx)
        seed = recorded_seed(entry.get("seed"))
        succ = entry["success"] if isinstance(entry.get("success"), bool) else None
        outcome = (
            EpisodeOutcome.SUCCESS
            if succ is True
            else (EpisodeOutcome.FAIL if succ is False else EpisodeOutcome.UNKNOWN)
        )
        raw_fps = clean_float(entry.get("fps", fps_default))
        fps = raw_fps if (raw_fps is not None and raw_fps > 0.0) else fps_default
        raw_ep_acts = entry.get("action_names")
        action_names = [str(x) for x in raw_ep_acts] if isinstance(raw_ep_acts, list) else list(action_names_default)
        raw_ep_sts = entry.get("state_names")
        state_names = [str(x) for x in raw_ep_sts] if isinstance(raw_ep_sts, list) else list(state_names_default)

        cameras: list[CameraSource] = []
        cam_map = entry.get("cameras", {})
        if isinstance(cam_map, dict) and cam_map:
            for ckey, rel_mp4 in cam_map.items():
                mp4_p: Path | None = None
                try:
                    cand = safe_resolve_under(ep_dir, str(rel_mp4))
                    if cand.is_file():
                        mp4_p = cand
                except ValueError:
                    mp4_p = None
                if mp4_p is None:
                    try:
                        cand2 = safe_resolve_under(trace_root, str(rel_mp4))
                        if cand2.is_file():
                            mp4_p = cand2
                    except ValueError as exc:
                        warnings.append(f"Blocked unsafe camera video path for '{ckey}': {exc}")
                        continue
                if mp4_p is not None:
                    pr = probe_video(mp4_p)
                    cameras.append(
                        CameraSource(
                            camera_key=str(ckey),
                            video_path=str(mp4_p),
                            fps=pr.fps,
                            width=pr.width,
                            height=pr.height,
                            frame_count=pr.frame_count,
                            codec=pr.codec,
                        )
                    )
        elif ep_dir.is_dir():
            for mp4_p in sorted(ep_dir.glob("*.mp4")):
                pr = probe_video(mp4_p)
                cameras.append(
                    CameraSource(
                        camera_key=mp4_p.stem,
                        video_path=str(mp4_p),
                        fps=pr.fps,
                        width=pr.width,
                        height=pr.height,
                        frame_count=pr.frame_count,
                        codec=pr.codec,
                    )
                )

        num_steps = max(0, _safe_int(entry.get("num_steps"), cameras[0].frame_count if cameras else 0))
        action_dim = max(0, _safe_int(entry.get("action_dim"), len(action_names)))
        state_dim = max(0, _safe_int(entry.get("state_dim"), len(state_names)))
        has_chunks = (ep_dir / "chunks.jsonl").exists() or bool(entry.get("has_chunks", False))
        has_latency = bool(entry.get("has_latency", False))

        pair_key = f"{task_name}::seed{seed}" if seed is not None else f"{task_name}::ep{ep_idx:04d}"
        base_uid = f"{run_id}::{pair_key}"
        ep_uid = base_uid
        dup_n = 1
        while ep_uid in ep_dirs:
            ep_uid = f"{base_uid}#dup{dup_n}"
            dup_n += 1
        ep_dirs[ep_uid] = ep_dir

        episodes.append(
            EpisodeRecord(
                episode_uid=ep_uid,
                pair_key=pair_key,
                task_name=task_name,
                episode_index=ep_idx,
                seed=seed,
                source_meta={"initial_state_id":entry.get("initial_state_id")},
                prompt=str(entry["prompt"]) if entry.get("prompt") else None,
                outcome=outcome,
                success=succ,
                total_reward=clean_float(entry.get("total_reward")),
                max_reward=clean_float(entry.get("max_reward")),
                num_steps=num_steps,
                fps=fps,
                duration_s=(num_steps / fps) if fps > 0 else 0.0,
                cameras=cameras,
                has_actions=action_dim > 0 and not prediction_only,
                has_states=state_dim > 0,
                has_chunks=has_chunks,
                has_latency=has_latency,
                action_dim=action_dim,
                state_dim=state_dim,
                action_names=action_names or [f"action_{i}" for i in range(action_dim)],
                state_names=state_names or [f"state_{i}" for i in range(state_dim)],
            )
        )

    ep_lookup = {ep.episode_uid: ep for ep in episodes}

    def _loader(uid: str) -> EpisodeTelemetry:
        ep_dir = ep_dirs.get(uid)
        ep = ep_lookup.get(uid)
        if not ep_dir or not ep_dir.is_dir():
            return EpisodeTelemetry(episode_uid=uid)

        timestamps: list[float] = []
        states: list[list[float]] = []
        actions: list[list[float]] = []
        rewards: list[float] = []
        dones: list[bool] = []
        latencies: list[LatencyPoint] = []
        chunks: list[ActionChunkRecord] = []

        steps_pq = ep_dir / "steps.parquet"
        if steps_pq.exists():
            cols = pq.read_table(steps_pq).to_pydict()
            n = len(cols.get("step_index", cols.get("timestamp_s", [])))
            ep_fps = ep.fps if (ep and ep.fps > 0) else 30.0
            if "timestamp_s" in cols:
                timestamps = [clean_float_or(x, i / ep_fps) for i, x in enumerate(cols["timestamp_s"])]
            else:
                timestamps = [i / ep_fps for i in range(n)]
            if "state" in cols:
                states = [[parse_telemetry_float(v) for v in row] for row in cols["state"] if row is not None]
            if "action" in cols and not prediction_only:
                actions = [[parse_telemetry_float(v) for v in row] for row in cols["action"] if row is not None]
            if "reward" in cols:
                rewards = [clean_float(v) or 0.0 for v in cols["reward"]]
            if "done" in cols:
                dones = [bool(v) for v in cols["done"]]
            if "total_rtt_ms" in cols:
                for i in range(n):
                    rtt = clean_float(cols["total_rtt_ms"][i])
                    if rtt is None:
                        continue
                    p_ms = clean_float(cols["policy_infer_ms"][i]) if "policy_infer_ms" in cols else None
                    s_ms = clean_float(cols["server_infer_ms"][i]) if "server_infer_ms" in cols else None
                    prev_ms = clean_float(cols["prev_total_ms"][i]) if "prev_total_ms" in cols else None
                    wire_ms = max(0.0, rtt - s_ms) if s_ms is not None else None
                    latencies.append(
                        LatencyPoint(
                            step_index=int(cols["step_index"][i]) if "step_index" in cols else i,
                            timestamp_s=timestamps[i] if i < len(timestamps) else 0.0,
                            total_rtt_ms=rtt,
                            policy_infer_ms=p_ms,
                            server_infer_ms=s_ms,
                            prev_total_ms=prev_ms,
                            wire_overhead_ms=wire_ms,
                        )
                    )

        chunks_jsonl = ep_dir / "chunks.jsonl"
        if chunks_jsonl.exists():
            for line in chunks_jsonl.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    raw_obj = json.loads(line, parse_constant=lambda _c: None)
                except json.JSONDecodeError:
                    continue
                if not isinstance(raw_obj, dict):
                    continue
                raw_chunk = raw_obj.get("chunk")
                if isinstance(raw_chunk, list) and raw_chunk and isinstance(raw_chunk[0], list):
                    chunks.append(
                        ActionChunkRecord(
                            step_index=max(0, _safe_int(raw_obj.get("step_index"), 0)),
                            timestamp_s=clean_float(raw_obj.get("timestamp_s")) or 0.0,
                            chunk=[
                                [parse_telemetry_float(v) for v in row]
                                for row in raw_chunk
                                if isinstance(row, list)
                            ],
                            executed_steps=(raw_obj["executed_steps"] if not prediction_only and type(raw_obj.get("executed_steps")) is int and 0 <= raw_obj["executed_steps"] <= len(raw_chunk) else None),
                        )
                    )

        return EpisodeTelemetry(
            episode_uid=uid,
            timestamps=timestamps,
            states=states,
            actions=actions,
            rewards=rewards,
            dones=dones,
            chunks=chunks,
            latencies=latencies,
            action_names=ep.action_names if ep else [],
            state_names=ep.state_names if ep else [],
        )

    ckpt = None
    if (trace_root / "config.json").exists() or (trace_root / "norm_stats.json").exists():
        ckpt = inspect_checkpoint(trace_root)
    elif isinstance(manifest_dict.get("checkpoint_path"), str) and manifest_dict["checkpoint_path"]:
        # Enforce containment inside trace_root to prevent untrusted trace manifests from reading host files
        try:
            cp_safe = safe_resolve_under(trace_root, manifest_dict["checkpoint_path"])
            if cp_safe.exists():
                ckpt = inspect_checkpoint(cp_safe)
        except ValueError as exc:
            warnings.append(
                f"Ignored external checkpoint_path in manifest ({exc}). Pass `--ckpt-a`/`--ckpt-b` explicitly."
            )

    raw_control_hz = clean_float_or(manifest_dict.get("control_hz"), fps_default)
    control_hz = raw_control_hz if raw_control_hz > 0.0 else fps_default

    run = RunRecord(
        run_id=run_id,
        label=label,
        source_path=str(trace_root.resolve()),
        detected_format=RunFormat.VLARUX_TAP,
        tier=IngestionTier.TIER_1_TAP,
        episodes=episodes,
        checkpoint=ckpt,
        warnings=warnings,
        metadata={
            "codec": str(manifest_dict.get("codec") or "openpi_ws"),
            "control_hz": control_hz,
            "protocol_id": manifest_dict.get("protocol_id"),
        },
    )
    return run, _loader
