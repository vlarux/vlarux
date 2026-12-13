from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from vlarux.adapters.base import clean_float, load_json_tolerant, safe_resolve_under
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


def is_inspect_robots_log(path: Path) -> bool:
    """Sniff whether a JSON file (or directory containing one) is a `robocurve/inspect-robots` EvalLog."""
    target = _resolve_log_json(path)
    if target is None:
        return False
    try:
        data = load_json_tolerant(target)
    except Exception:
        return False
    return (
        isinstance(data, dict)
        and isinstance(data.get("eval"), dict)
        and "inspect_robots_version" in data["eval"]
        and isinstance(data.get("samples"), list)
    )


def _resolve_log_json(path: Path) -> Path | None:
    if path.is_file() and path.suffix.lower() == ".json":
        return path
    if path.is_dir():
        for cand in sorted(path.glob("*.json")):
            if cand.name in ("eval_info.json", "vlarux_manifest.json", "config.json", "norm_stats.json"):
                continue
            try:
                head = cand.read_text(encoding="utf-8", errors="ignore")[:2048]
                if "inspect_robots_version" in head:
                    return cand
            except OSError:
                continue
    return None


def _parse_float_or_nan(val: Any) -> float:
    if isinstance(val, bool):
        return float("nan")
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low == "nan":
            return float("nan")
        if low in ("inf", "+inf", "infinity"):
            return float("inf")
        if low in ("-inf", "-infinity"):
            return float("-inf")
        try:
            return float(low)
        except ValueError:
            return float("nan")
    return float("nan")


def _extract_trial_success(
    epoch_scores: dict[str, Any],
    judgement: str | None,
) -> tuple[EpisodeOutcome, bool | None, float | None]:
    if isinstance(judgement, str):
        low = judgement.strip().lower()
        if low in ("yes", "pass", "success", "true"):
            return (EpisodeOutcome.SUCCESS, True, 1.0)
        if low in ("no", "fail", "false"):
            return (EpisodeOutcome.FAIL, False, 0.0)

    if not isinstance(epoch_scores, dict) or not epoch_scores:
        return (EpisodeOutcome.UNKNOWN, None, None)

    # Prefer explicit success scorer, otherwise first numeric score
    score_val: float | None = None
    for k, v in epoch_scores.items():
        if "success" in k.lower() and v is not None:
            score_val = clean_float(v)
            break
    if score_val is None:
        for v in epoch_scores.values():
            cf = clean_float(v)
            if cf is not None:
                score_val = cf
                break
    if score_val is None:
        return (EpisodeOutcome.UNKNOWN, None, None)
    succ = score_val >= 0.5
    return (EpisodeOutcome.SUCCESS if succ else EpisodeOutcome.FAIL, succ, score_val)


def load_inspect_robots_log(path: Path, label: str, run_id: str) -> tuple[RunRecord, TelemetryLoader]:
    """Source-verified adapter for `robocurve/inspect-robots` EvalLog v1/v2/v3 + `record_dirs/chunks.jsonl` + `actions/*.jsonl`."""
    log_path = _resolve_log_json(path)
    if log_path is None:
        raise FileNotFoundError(f"No inspect-robots EvalLog JSON found at {path}")

    log_dir = log_path.parent
    raw = load_json_tolerant(log_path)
    eval_spec = raw.get("eval", {}) if isinstance(raw, dict) else {}
    samples = raw.get("samples", []) if isinstance(raw, dict) else []
    emb_info = eval_spec.get("embodiment_info", {}) if isinstance(eval_spec, dict) else {}
    fps = clean_float(emb_info.get("control_hz") or emb_info.get("fps")) or 20.0

    episodes: list[EpisodeRecord] = []
    telemetry_map: dict[str, EpisodeTelemetry] = {}
    any_chunks = False
    warnings: list[str] = []

    for scene in samples:
        if not isinstance(scene, dict):
            continue
        scene_id = str(scene.get("scene_id", "scene"))
        instruction = str(scene["instruction"]) if scene.get("instruction") else None
        epochs = scene.get("epochs", []) or []
        judgements = scene.get("operator_judgements", []) or []
        trial_metas = scene.get("trial_metadata", []) or []
        record_dirs = scene.get("record_dirs", []) or []
        term_reasons = scene.get("termination_reasons", []) or []

        for ep_i, ep_scores in enumerate(epochs):
            judg = judgements[ep_i] if ep_i < len(judgements) else None
            tmeta = trial_metas[ep_i] if ep_i < len(trial_metas) and isinstance(trial_metas[ep_i], dict) else {}
            rdir_rel = record_dirs[ep_i] if ep_i < len(record_dirs) else None
            term_reason = term_reasons[ep_i] if ep_i < len(term_reasons) else None

            outcome, succ, score_val = _extract_trial_success(ep_scores if isinstance(ep_scores, dict) else {}, judg)

            # 1. Read action sidecar JSONL (`actions/<run_id>/<scene>-e<epoch>.jsonl`)
            actions: list[list[float]] = []
            action_names: list[str] = []
            actions_rel = tmeta.get("actions")
            if isinstance(actions_rel, str) and actions_rel:
                try:
                    act_path = safe_resolve_under(log_dir, actions_rel)
                except ValueError as exc:
                    warnings.append(f"Blocked unsafe actions path in {scene_id}/e{ep_i}: {exc}")
                    act_path = None
                if act_path is not None and act_path.is_file():
                    lines = [ln for ln in act_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
                    if lines:
                        first_obj = json.loads(lines[0])
                        data_lines = lines
                        if isinstance(first_obj, dict) and isinstance(first_obj.get("dim_labels"), list):
                            action_names = [str(x) for x in first_obj["dim_labels"]]
                            data_lines = lines[1:]
                        for ln in data_lines:
                            row = json.loads(ln)
                            vec = row.get("action") if isinstance(row, dict) else row
                            if isinstance(vec, list):
                                actions.append([_parse_float_or_nan(v) for v in vec])

            # 2. Read Trial Record `chunks.jsonl` (`t`, `actions`, `latency_s`, `wall_s`)!
            chunks: list[ActionChunkRecord] = []
            latencies: list[LatencyPoint] = []
            seed: int | None = None
            if isinstance(rdir_rel, str) and rdir_rel:
                try:
                    rdir = safe_resolve_under(log_dir, rdir_rel)
                except ValueError as exc:
                    warnings.append(f"Blocked unsafe record_dir in {scene_id}/e{ep_i}: {exc}")
                    rdir = None
                if rdir is not None:
                    rec_json = rdir / "record.json"
                    if rec_json.is_file():
                        rec_obj = load_json_tolerant(rec_json)
                        if isinstance(rec_obj, dict) and rec_obj.get("seed") is not None:
                            try:
                                seed = int(rec_obj["seed"])
                            except (TypeError, ValueError):
                                seed = None
                    chunks_p = rdir / "chunks.jsonl"
                    if chunks_p.is_file():
                        clines = [ln for ln in chunks_p.read_text(encoding="utf-8").splitlines() if ln.strip()]
                        # Skip header row if it does not contain 't'/'actions'
                        for ln in clines:
                            obj = json.loads(ln)
                            if not isinstance(obj, dict) or "actions" not in obj:
                                continue
                            raw_t = obj.get("t")
                            try:
                                t_step = int(raw_t) if (raw_t is not None and not isinstance(raw_t, bool)) else len(chunks)
                            except (TypeError, ValueError):
                                t_step = len(chunks)
                            raw_acts = obj.get("actions")
                            if isinstance(raw_acts, list) and raw_acts:
                                chunk_mat = (
                                    [[_parse_float_or_nan(v) for v in r] for r in raw_acts]
                                    if isinstance(raw_acts[0], list)
                                    else [[_parse_float_or_nan(v) for v in raw_acts]]
                                )
                                chunks.append(
                                    ActionChunkRecord(
                                        step_index=t_step,
                                        timestamp_s=round(t_step / max(fps, 1.0), 4),
                                        chunk=chunk_mat,
                                        executed_steps=1,
                                    )
                                )
                            lat_s = clean_float(obj.get("latency_s"))
                            wall_s = clean_float(obj.get("wall_s"))
                            if lat_s is not None or wall_s is not None:
                                total_ms = (wall_s if wall_s is not None else lat_s or 0.0) * 1000.0
                                inf_ms = (lat_s * 1000.0) if lat_s is not None else None
                                latencies.append(
                                    LatencyPoint(
                                        step_index=t_step,
                                        timestamp_s=round(t_step / max(fps, 1.0), 4),
                                        total_rtt_ms=round(total_ms, 3),
                                        policy_infer_ms=round(inf_ms, 3) if inf_ms is not None else None,
                                        server_infer_ms=round(inf_ms, 3) if inf_ms is not None else None,
                                    )
                                )
            # Derive executed_steps between consecutive chunk timestamps
            for ci in range(len(chunks) - 1):
                delta_t = chunks[ci + 1].step_index - chunks[ci].step_index
                if delta_t > 0:
                    chunks[ci].executed_steps = delta_t

            if chunks:
                any_chunks = True
                if not actions:
                    # Synthesize executed actions from chunk steps if action sidecar wasn't stored
                    for ch in chunks:
                        for row_v in ch.chunk[: ch.executed_steps]:
                            actions.append(row_v)

            # 3. Look for rendered sibling MP4 videos (created by `inspect-robots video`), regex-escaped
            cameras: list[CameraSource] = []
            vid_pat = re.compile(rf"{re.escape(scene_id)}.*?(?:^|[_-])e{ep_i}(?:\D|$)")
            matched_mp4s = sorted(p for p in log_dir.glob("*.mp4") if vid_pat.search(p.name))
            for cam_idx, cand_mp4 in enumerate(matched_mp4s):
                pr = probe_video(cand_mp4)
                cameras.append(
                    CameraSource(
                        camera_key="primary" if cam_idx == 0 else f"cam_{cam_idx}",
                        video_path=str(cand_mp4),
                        fps=pr.fps,
                        width=pr.width,
                        height=pr.height,
                        frame_count=pr.frame_count,
                        codec=pr.codec,
                    )
                )

            action_dim = len(actions[0]) if actions else (len(chunks[0].chunk[0]) if chunks and chunks[0].chunk else 0)
            if not action_names and action_dim:
                action_names = [f"action_{d}" for d in range(action_dim)]
            num_steps = max(len(actions), cameras[0].frame_count if cameras else 0)
            timestamps = [round(i / max(fps, 1.0), 4) for i in range(num_steps)]

            pair_key = f"{scene_id}::ep{ep_i:04d}"
            base_uid = f"{run_id}::{pair_key}"
            ep_uid = base_uid
            dup_n = 1
            while ep_uid in telemetry_map:
                ep_uid = f"{base_uid}#dup{dup_n}"
                dup_n += 1
            telemetry_map[ep_uid] = EpisodeTelemetry(
                episode_uid=ep_uid,
                timestamps=timestamps,
                actions=actions,
                chunks=chunks,
                latencies=latencies,
                action_names=action_names,
            )

            # Flag non-finite chunk entries gracefully
            has_nan = any(not math.isfinite(v) for row in actions for v in row)
            if has_nan:
                warnings.append(f"Trial {scene_id}/e{ep_i} contains non-finite ('nan'/'inf') action values.")

            episodes.append(
                EpisodeRecord(
                    episode_uid=ep_uid,
                    pair_key=pair_key,
                    task_name=scene_id,
                    episode_index=ep_i,
                    seed=seed,
                    prompt=instruction,
                    outcome=outcome,
                    success=succ,
                    total_reward=score_val,
                    max_reward=score_val,
                    num_steps=num_steps,
                    fps=fps,
                    duration_s=(num_steps / max(fps, 1.0)),
                    cameras=cameras,
                    has_actions=action_dim > 0,
                    has_states=False,
                    has_chunks=len(chunks) > 0,
                    has_latency=len(latencies) > 0,
                    action_dim=action_dim,
                    action_names=action_names,
                    source_meta={"termination_reason": str(term_reason) if term_reason else None},
                )
            )

    tier = IngestionTier.TIER_1_TAP if any_chunks else IngestionTier.TIER_0B_STRUCTURED

    def _loader(uid: str) -> EpisodeTelemetry:
        return telemetry_map.get(uid, EpisodeTelemetry(episode_uid=uid))

    raw_ver = raw.get("version") if isinstance(raw, dict) else 1
    try:
        schema_ver = int(raw_ver) if (raw_ver is not None and not isinstance(raw_ver, bool)) else 1
    except (TypeError, ValueError):
        schema_ver = 1

    run = RunRecord(
        run_id=run_id,
        label=label,
        source_path=str(log_path.resolve()),
        detected_format=RunFormat.INSPECT_ROBOTS,
        tier=tier,
        episodes=episodes,
        warnings=warnings,
        metadata={
            "inspect_robots_version": str(eval_spec.get("inspect_robots_version", "")),
            "policy": str(eval_spec.get("policy", "")),
            "embodiment": str(eval_spec.get("embodiment", "")),
            "schema_version": schema_ver,
        },
    )
    return run, _loader
