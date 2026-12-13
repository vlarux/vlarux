from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from vlarux.adapters.base import clean_float, parse_telemetry_float, safe_resolve_under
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


def _find_sqlite_file(path: Path) -> Path:
    if path.is_file() and path.suffix.lower() in {".sqlite", ".db"}:
        return path
    candidates = sorted(path.glob("recording-*.sqlite")) + sorted(path.glob("*.sqlite"))
    if not candidates:
        raise FileNotFoundError(f"No recording-*.sqlite found in {path}")
    return candidates[0]


def load_allenai_sqlite(path: Path, label: str, run_id: str) -> tuple[RunRecord, TelemetryLoader]:
    """Read `allenai/vla-evaluation-harness` `recording-<eval_id>.sqlite` + sibling `.jsonl`/`.mp4`.

    Source-verified exact rules (commit e7aba1ba):
    - Read-only snapshot copy so live mid-run evaluations are never locked.
    - Deduplicates retries via `MAX(rowid)` grouped by `(task_name, episode_id, json_extract(context, '$.task_idx'))`
      excluding `status = 'skipped'`.
    - Resolves sibling MP4 by replacing `.jsonl` -> `.mp4` relative to `db_path.parent`.
    - Handles LIBERO `N+1` video frames vs `N` step rows (`frame_offset = 1` when `video_frames == num_steps + 1`).
    - Gracefully handles actionless benchmarks (SimplerEnv, CALVIN, RoboCasa).
    """
    db_src = _find_sqlite_file(path)
    db_parent = db_src.parent
    warnings: list[str] = []

    # Take an atomic transactional SQLite snapshot via online backup() inside TemporaryDirectory
    # (captures WAL frames safely, URI-encodes special chars like '#', and never leaks temp dirs!)
    with tempfile.TemporaryDirectory(prefix="vlarux_sqlite_") as td:
        snap_path = Path(td) / db_src.name
        src_uri = f"{db_src.resolve().as_uri()}?mode=ro"
        src_conn = sqlite3.connect(src_uri, uri=True, timeout=5.0)
        try:
            dst_conn = sqlite3.connect(str(snap_path))
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
        finally:
            src_conn.close()

        conn = sqlite3.connect(f"{snap_path.resolve().as_uri()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            # Check table existence
            tables = {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if "episode_results" not in tables:
                raise ValueError(f"SQLite file {db_src} is missing `episode_results` table.")

            # Replicate `src/vla_eval/results/export.py` exact deduplication SQL!
            rows = conn.execute(
                """
                SELECT e.*
                FROM episode_results e
                INNER JOIN (
                    SELECT MAX(rowid) AS max_rowid
                    FROM episode_results
                    WHERE status IS NULL OR status != 'skipped'
                    GROUP BY
                        COALESCE(task_name, ''),
                        COALESCE(episode_id, -1),
                        COALESCE(json_extract(context, '$.task_idx'), -1)
                ) latest ON e.rowid = latest.max_rowid
                ORDER BY
                    COALESCE(json_extract(e.context, '$.task_idx'), 0),
                    COALESCE(e.episode_id, 0)
                """
            ).fetchall()

            has_step_rows_table = "step_rows" in tables

            episodes: list[EpisodeRecord] = []
            ep_telemetry_cache: dict[str, EpisodeTelemetry] = {}
            seen_pair_keys: set[str] = set()
            any_has_actions = False
            any_has_chunks = False

            for r in rows:
                sid = str(r["sid"])
                eid = str(r["eid"])
                task_name = str(r["task_name"] or "default")
                ep_idx = int(r["episode_id"] if r["episode_id"] is not None else 0)
                status = str(r["status"] or "unknown").lower()
                raw_metrics = json.loads(r["metrics"]) if r["metrics"] else {}
                metrics = raw_metrics if isinstance(raw_metrics, dict) else {}
                raw_context = json.loads(r["context"]) if r["context"] else {}
                context = raw_context if isinstance(raw_context, dict) else {}
                raw_tidx = context.get("task_idx")
                try:
                    task_idx = int(raw_tidx) if (raw_tidx is not None and not isinstance(raw_tidx, bool)) else 0
                except (TypeError, ValueError):
                    task_idx = 0
                raw_seed = context.get("seed")
                try:
                    seed = int(raw_seed) if (raw_seed is not None and not isinstance(raw_seed, bool)) else None
                except (TypeError, ValueError):
                    seed = None
                steps_reported = int(r["steps"] or 0)
                elapsed_sec = clean_float(r["elapsed_sec"]) or 0.0

                if status == "success" or metrics.get("success") is True:
                    outcome, succ = EpisodeOutcome.SUCCESS, True
                elif status == "fail" or metrics.get("success") is False:
                    outcome, succ = EpisodeOutcome.FAIL, False
                elif status == "error":
                    outcome, succ = EpisodeOutcome.ERROR, False
                else:
                    outcome, succ = EpisodeOutcome.UNKNOWN, None

                # Load step rows (SQLite step_rows first, fallback to sibling .jsonl)
                step_dicts: list[tuple[int, dict[str, Any]]] = []
                if has_step_rows_table:
                    srows = conn.execute(
                        "SELECT step_id, fields FROM step_rows WHERE sid=? AND eid=? ORDER BY step_id ASC",
                        (sid, eid),
                    ).fetchall()
                    for sr in srows:
                        step_dicts.append((int(sr["step_id"]), json.loads(sr["fields"])))

                jsonl_rel = r["jsonl_path"]
                safe_jsonl: Path | None = None
                if jsonl_rel:
                    try:
                        safe_jsonl = safe_resolve_under(db_parent, str(jsonl_rel))
                    except ValueError as exc:
                        warnings.append(f"Blocked unsafe jsonl_path in SQLite row {sid}/{eid}: {exc}")

                if not step_dicts and safe_jsonl is not None and safe_jsonl.is_file():
                    for line in safe_jsonl.read_text(encoding="utf-8").splitlines():
                        if not line.strip():
                            continue
                        obj = json.loads(line)
                        step_dicts.append((int(obj.get("step", len(step_dicts))), obj))

                # Resolve sibling MP4 (`.jsonl` -> `.mp4` relative to db_path.parent)
                cameras: list[CameraSource] = []
                fps = 20.0
                if safe_jsonl is not None:
                    mp4_cand = safe_jsonl.with_suffix(".mp4")
                    if mp4_cand.resolve().is_relative_to(db_parent.resolve()) and mp4_cand.is_file():
                        pr = probe_video(mp4_cand)
                        fps = pr.fps
                        frame_offset = 1 if (steps_reported > 0 and pr.frame_count == steps_reported + 1) else 0
                        cameras.append(
                            CameraSource(
                                camera_key="primary",
                                video_path=str(mp4_cand),
                                fps=pr.fps,
                                width=pr.width,
                                height=pr.height,
                                frame_count=pr.frame_count,
                                codec=pr.codec,
                                frame_offset=frame_offset,
                            )
                        )

                # Parse telemetry arrays cleanly (tolerating actionless Simpler/CALVIN/RoboCasa & None/NaN)
                timestamps: list[float] = []
                states: list[list[float]] = []
                actions: list[list[float]] = []
                rewards: list[float] = []
                dones: list[bool] = []
                chunks: list[ActionChunkRecord] = []
                latencies: list[LatencyPoint] = []

                for step_id, fields in step_dicts:
                    t_s = clean_float(fields.get("timestamp"))
                    timestamps.append(t_s if t_s is not None else step_id / max(fps, 1.0))
                    if isinstance(fields.get("state"), list):
                        states.append([parse_telemetry_float(x) for x in fields["state"]])
                    if isinstance(fields.get("action"), list):
                        actions.append([parse_telemetry_float(x) for x in fields["action"]])
                    rew_val = clean_float(fields.get("reward"))
                    if rew_val is not None:
                        rewards.append(rew_val)
                    if fields.get("done") is not None:
                        dones.append(bool(fields["done"]))
                    # Optional StepRecorder json_patch predicted chunk & latency fields
                    pred_chunk = fields.get("predicted_action_chunk") or fields.get("action_chunk")
                    if isinstance(pred_chunk, list) and pred_chunk and isinstance(pred_chunk[0], list):
                        chunks.append(
                            ActionChunkRecord(
                                step_index=step_id,
                                timestamp_s=timestamps[-1],
                                chunk=[
                                    [parse_telemetry_float(v) for v in row_v]
                                    for row_v in pred_chunk
                                    if isinstance(row_v, list)
                                ],
                            )
                        )
                    lat_ms = clean_float(fields.get("infer_ms") if fields.get("infer_ms") is not None else fields.get("latency_ms"))
                    if lat_ms is not None:
                        latencies.append(
                            LatencyPoint(
                                step_index=step_id,
                                timestamp_s=timestamps[-1],
                                total_rtt_ms=lat_ms,
                                policy_infer_ms=lat_ms,
                            )
                        )

                action_dim = len(actions[0]) if actions else 0
                state_dim = len(states[0]) if states else 0
                if action_dim > 0:
                    any_has_actions = True
                if chunks:
                    any_has_chunks = True

                num_steps = max(steps_reported, len(step_dicts), cameras[0].frame_count if cameras else 0)
                base_pair_key = f"{task_name}::ep{ep_idx:04d}"
                if base_pair_key in seen_pair_keys:
                    pair_key = f"{task_name}::t{task_idx}::ep{ep_idx:04d}"
                else:
                    pair_key = base_pair_key
                seen_pair_keys.add(pair_key)
                base_uid = f"{run_id}::{pair_key}"
                ep_uid = base_uid
                dup_n = 1
                while ep_uid in ep_telemetry_cache:
                    ep_uid = f"{base_uid}#dup{dup_n}"
                    dup_n += 1

                ep_telemetry_cache[ep_uid] = EpisodeTelemetry(
                    episode_uid=ep_uid,
                    timestamps=timestamps,
                    states=states,
                    actions=actions,
                    rewards=rewards,
                    dones=dones,
                    chunks=chunks,
                    latencies=latencies,
                    action_names=[f"action_{i}" for i in range(action_dim)],
                    state_names=[f"state_{i}" for i in range(state_dim)],
                )

                episodes.append(
                    EpisodeRecord(
                        episode_uid=ep_uid,
                        pair_key=pair_key,
                        task_name=task_name,
                        task_id=task_idx,
                        episode_index=ep_idx,
                        seed=seed,
                        outcome=outcome,
                        success=succ,
                        total_reward=float(sum(rewards)) if rewards else None,
                        max_reward=float(max(rewards)) if rewards else None,
                        num_steps=num_steps,
                        fps=fps,
                        duration_s=elapsed_sec if elapsed_sec > 0 else (num_steps / max(fps, 1.0)),
                        cameras=cameras,
                        has_actions=action_dim > 0,
                        has_states=state_dim > 0,
                        has_chunks=len(chunks) > 0,
                        has_latency=len(latencies) > 0,
                        action_dim=action_dim,
                        state_dim=state_dim,
                        action_names=[f"action_{i}" for i in range(action_dim)],
                        state_names=[f"state_{i}" for i in range(state_dim)],
                        source_meta={
                            "sid": sid,
                            "eid": eid,
                            "failure_reason": str(r["failure_reason"]) if r["failure_reason"] else None,
                        },
                    )
                )
        finally:
            conn.close()

    if episodes and not any_has_actions:
        warnings.append(
            "AllenAI `step_rows` contains reward/done/success without `action`/`state` arrays "
            "(normal for SimplerEnv/CALVIN/RoboCasa). Falling back to Visual Divergence + Reward traces."
        )

    tier = IngestionTier.TIER_1_TAP if any_has_chunks else IngestionTier.TIER_0B_STRUCTURED

    def _loader(uid: str) -> EpisodeTelemetry:
        return ep_telemetry_cache.get(uid, EpisodeTelemetry(episode_uid=uid))

    run = RunRecord(
        run_id=run_id,
        label=label,
        source_path=str(db_src.resolve()),
        detected_format=RunFormat.ALLENAI_SQLITE,
        tier=tier,
        episodes=episodes,
        warnings=warnings,
        metadata={"sqlite_file": db_src.name},
    )
    return run, _loader
