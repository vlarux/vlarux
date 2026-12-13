from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from vlarux.adapters.base import (
    TABLE_EXTENSIONS,
    clean_float_or,
    parse_outcome_from_filename,
    parse_telemetry_float,
)
from vlarux.adapters.mp4_folder import TelemetryLoader
from vlarux.ir.models import (
    CameraSource,
    EpisodeRecord,
    EpisodeTelemetry,
    IngestionTier,
    RunFormat,
    RunRecord,
)
from vlarux.media.proxy import probe_video


def _read_table_rows(path: Path) -> list[dict[str, Any]]:
    suf = path.suffix.lower()
    if suf == ".parquet":
        return [dict(r) for r in pq.read_table(path).to_pylist()]
    if suf == ".jsonl":
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if suf == ".csv":
        with path.open("r", encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))
    raise ValueError(f"Unsupported generic table file: {path}")


def _resolve_indexed_cols(rows: list[dict[str, Any]], prefix: str) -> list[str]:
    """Find numeric-indexed columns (`action_0`, `action_2`, `action_10`) sorted numerically."""
    pat = re.compile(rf"^{re.escape(prefix)}[_. ]?(\d+)$")
    found: dict[int, str] = {}
    for row in rows:
        for k in row:
            m = pat.fullmatch(str(k))
            if m:
                found[int(m.group(1))] = str(k)
    return [found[idx] for idx in sorted(found.keys())]


def _extract_vec(row: dict[str, Any], prefix: str, indexed_cols: list[str]) -> list[float]:
    if prefix in row and isinstance(row[prefix], list):
        return [parse_telemetry_float(x) for x in row[prefix]]
    if not indexed_cols:
        return []
    return [parse_telemetry_float(row.get(k)) for k in indexed_cols]


def load_generic_table_run(path: Path, label: str, run_id: str) -> tuple[RunRecord, TelemetryLoader]:
    """Fallback adapter for generic Parquet/CSV/JSONL trajectories + optional sibling MP4s."""
    files = (
        [path]
        if path.is_file()
        else sorted(
            p
            for p in path.rglob("*")
            if p.is_file()
            and p.suffix.lower() in TABLE_EXTENSIONS
            and not p.name.startswith(".")
            and "vlarux_cache" not in p.parts
        )
    )
    if not files:
        raise ValueError(f"No Parquet/CSV/JSONL files found under {path}")

    episodes: list[EpisodeRecord] = []
    cache: dict[str, EpisodeTelemetry] = {}
    seen_pair_keys: set[str] = set()

    for seq_idx, fpath in enumerate(files):
        rows = _read_table_rows(fpath)
        if not rows:
            continue
        outcome, succ, task_name, parsed_idx = parse_outcome_from_filename(fpath.name)
        ep_idx = parsed_idx if parsed_idx is not None else seq_idx

        act_cols = _resolve_indexed_cols(rows, "action")
        st_cols = _resolve_indexed_cols(rows, "state") or _resolve_indexed_cols(rows, "observation.state")

        ts = [clean_float_or(r.get("timestamp"), i / 30.0) for i, r in enumerate(rows)]
        actions = [_extract_vec(r, "action", act_cols) for r in rows]
        actions = [a for a in actions if a]
        states = [
            _extract_vec(r, "state", st_cols) or _extract_vec(r, "observation.state", st_cols)
            for r in rows
        ]
        states = [s for s in states if s]
        rewards = [clean_float_or(r.get("reward"), 0.0) for r in rows if r.get("reward") not in ("", None)]

        cameras: list[CameraSource] = []
        sib_mp4 = fpath.with_suffix(".mp4")
        fps = 30.0
        if sib_mp4.is_file():
            pr = probe_video(sib_mp4)
            fps = pr.fps
            cameras.append(
                CameraSource(
                    camera_key="primary",
                    video_path=str(sib_mp4),
                    fps=pr.fps,
                    width=pr.width,
                    height=pr.height,
                    frame_count=pr.frame_count,
                    codec=pr.codec,
                )
            )

        action_dim = len(actions[0]) if actions else 0
        state_dim = len(states[0]) if states else 0
        base_pair_key = f"{task_name}::ep{ep_idx:04d}"
        pair_key = base_pair_key
        dup_n = 1
        while pair_key in seen_pair_keys:
            pair_key = f"{base_pair_key}#{dup_n}"
            dup_n += 1
        seen_pair_keys.add(pair_key)
        uid = f"{run_id}::{pair_key}"
        cache[uid] = EpisodeTelemetry(
            episode_uid=uid,
            timestamps=ts,
            states=states,
            actions=actions,
            rewards=rewards,
            action_names=[f"action_{i}" for i in range(action_dim)],
            state_names=[f"state_{i}" for i in range(state_dim)],
        )
        episodes.append(
            EpisodeRecord(
                episode_uid=uid,
                pair_key=pair_key,
                task_name=task_name,
                episode_index=ep_idx,
                outcome=outcome,
                success=succ,
                num_steps=len(rows),
                fps=fps,
                duration_s=(len(rows) / fps) if fps > 0 else 0.0,
                cameras=cameras,
                has_actions=action_dim > 0,
                has_states=state_dim > 0,
                action_dim=action_dim,
                state_dim=state_dim,
                action_names=[f"action_{i}" for i in range(action_dim)],
                state_names=[f"state_{i}" for i in range(state_dim)],
            )
        )

    def _loader(uid: str) -> EpisodeTelemetry:
        return cache.get(uid, EpisodeTelemetry(episode_uid=uid))

    return (
        RunRecord(
            run_id=run_id,
            label=label,
            source_path=str(path.resolve()),
            detected_format=RunFormat.GENERIC_TABLE,
            tier=IngestionTier.TIER_0B_STRUCTURED,
            episodes=episodes,
        ),
        _loader,
    )
