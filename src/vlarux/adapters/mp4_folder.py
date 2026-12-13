from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from vlarux.adapters.base import VIDEO_EXTENSIONS, load_json_tolerant, parse_outcome_from_filename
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

TelemetryLoader = Callable[[str], EpisodeTelemetry]


def _extract_camera_role(stem: str) -> tuple[str, str]:
    """Split optional camera suffix (`_front`, `_wrist`, `_top`) from episode stem."""
    m = re.search(r"^(.*?)[_-](front|wrist|top|head|left|right|cam\d+|exterior)(?:[_-]?cam)?$", stem, re.I)
    if m:
        return (m.group(1), m.group(2).lower())
    return (stem, "primary")


def _parse_openvla_txt_outcomes(folder: Path) -> dict[int, tuple[bool, str]]:
    """Parse OpenVLA eval `.txt` logs (`Episode 7 ... Task: ... Success: True`) if present."""
    outcomes: dict[int, tuple[bool, str]] = {}
    for txt in sorted(folder.glob("*.txt")):
        text = txt.read_text(encoding="utf-8", errors="replace")
        blocks = re.split(r"(?=Episode\s+\d+)", text, flags=re.I)
        for blk in blocks:
            m_ep = re.search(r"Episode\s+(\d+)", blk, re.I)
            m_succ = re.search(r"Success:\s*(True|False)", blk, re.I)
            if not (m_ep and m_succ):
                continue
            m_task = re.search(r"Task:\s*([^\n]+)", blk, re.I)
            ep_idx = int(m_ep.group(1))
            task = m_task.group(1).strip() if m_task else "default"
            succ = m_succ.group(1).lower() == "true"
            outcomes[ep_idx] = (succ, task)
    return outcomes


def _parse_generic_results_json(folder: Path) -> dict[str, dict[str, object]]:
    """Optional `results.json` / `metrics.json` sidecar mapping episode name/idx to outcome."""
    out: dict[str, dict[str, object]] = {}
    for fname in ("results.json", "metrics.json", "outcomes.json"):
        p = folder / fname
        if not p.exists():
            continue
        data = load_json_tolerant(p)
        if isinstance(data, list):
            for idx, item in enumerate(data):
                if isinstance(item, dict):
                    key = str(item.get("episode_id", item.get("episode", idx)))
                    out[key] = item
        elif isinstance(data, dict):
            eps = data.get("episodes")
            if isinstance(eps, list):
                for idx, item in enumerate(eps):
                    if isinstance(item, dict):
                        key = str(item.get("episode_id", item.get("episode", idx)))
                        out[key] = item
    return out


def load_mp4_run(path: Path, label: str, run_id: str) -> tuple[RunRecord, TelemetryLoader]:
    """Tier-0A universal adapter for bare MP4 files/folders, OpenVLA, OpenPI, and GR00T MP4s."""
    warnings: list[str] = []
    is_single_file = path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS
    if is_single_file:
        mp4_files = [path]
        root = path.parent
    else:
        root = path
        mp4_files = sorted(
            p
            for p in root.rglob("*")
            if p.is_file()
            and p.suffix.lower() in VIDEO_EXTENSIONS
            and not p.name.startswith(".")
            and "vlarux_cache" not in p.parts
        )

    if not mp4_files:
        raise ValueError(f"No video files ({', '.join(sorted(VIDEO_EXTENSIONS))}) found under {path}")

    # Detect dialect
    fmt = RunFormat.MP4_FOLDER
    sample_names = [p.name.lower() for p in mp4_files[:20]]
    if any("--success=" in n and "--episode=" in n for n in sample_names):
        fmt = RunFormat.OPENVLA_MP4
    elif any(re.search(r"[0-9a-f]{8,}_s[01](?:_|\.)", n) for n in sample_names):
        fmt = RunFormat.GROOT_MP4
        warnings.append(
            "Detected NVIDIA GR00T rollout MP4 naming (`<uuid>_s{0|1}*.mp4`). Note: GR00T "
            "`rollout_policy.py` defaults to `steps_per_render=2` (half simulation frame rate) "
            "and may write extra unscored episodes when `n_envs > 1`."
        )
    elif any(n.startswith("rollout_") for n in sample_names):
        fmt = RunFormat.OPENPI_MP4

    # Only scan sibling outcome logs when given a directory (never scrape ~/Downloads for a single MP4!)
    txt_outcomes = _parse_openvla_txt_outcomes(root) if (not is_single_file and root.is_dir()) else {}
    json_results = _parse_generic_results_json(root) if (not is_single_file and root.is_dir()) else {}

    # Group multi-camera videos belonging to the same episode
    grouped: dict[str, list[tuple[str, Path]]] = {}
    for mp4 in mp4_files:
        rel_dir = str(mp4.parent.relative_to(root)) if mp4.parent != root else ""
        base_stem, cam_role = _extract_camera_role(mp4.stem)
        group_key = f"{rel_dir}/{base_stem}" if rel_dir else base_stem
        grouped.setdefault(group_key, []).append((cam_role, mp4))

    episodes: list[EpisodeRecord] = []
    seen_uids: set[str] = set()
    for seq_idx, (group_key, cam_entries) in enumerate(sorted(grouped.items())):
        rep_path = cam_entries[0][1]
        outcome, succ, task_name, parsed_idx = parse_outcome_from_filename(rep_path.name)
        ep_idx = parsed_idx if parsed_idx is not None else seq_idx

        # Prefer subdirectory name as task_name when file itself has generic name
        if task_name == "default" and rep_path.parent != root:
            task_name = rep_path.parent.name

        if succ is None and ep_idx in txt_outcomes:
            succ, txt_task = txt_outcomes[ep_idx]
            outcome = EpisodeOutcome.SUCCESS if succ else EpisodeOutcome.FAIL
            if task_name == "default" and txt_task:
                task_name = txt_task

        if succ is None and str(ep_idx) in json_results:
            rec = json_results[str(ep_idx)]
            if isinstance(rec.get("success"), bool):
                succ = bool(rec["success"])
                outcome = EpisodeOutcome.SUCCESS if succ else EpisodeOutcome.FAIL

        cameras: list[CameraSource] = []
        max_frames = 0
        fps = 30.0
        for cam_role, mp4 in cam_entries:
            probe = probe_video(mp4)
            cameras.append(
                CameraSource(
                    camera_key=cam_role,
                    video_path=str(mp4),
                    fps=probe.fps,
                    width=probe.width,
                    height=probe.height,
                    frame_count=probe.frame_count,
                    codec=probe.codec,
                )
            )
            max_frames = max(max_frames, probe.frame_count)
            fps = probe.fps

        pair_key = f"{task_name}::ep{ep_idx:04d}"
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
                task_id=0,
                episode_index=ep_idx,
                outcome=outcome,
                success=succ,
                num_steps=max_frames,
                fps=fps,
                duration_s=(max_frames / fps) if fps > 0 else 0.0,
                cameras=cameras,
                has_actions=False,
                has_states=False,
                has_chunks=False,
                has_latency=False,
                source_meta={"group_key": group_key},
            )
        )

    def _empty_telemetry(ep_uid: str) -> EpisodeTelemetry:
        return EpisodeTelemetry(episode_uid=ep_uid)

    run = RunRecord(
        run_id=run_id,
        label=label,
        source_path=str(path.resolve()),
        detected_format=fmt,
        tier=IngestionTier.TIER_0A_VIDEO,
        episodes=episodes,
        warnings=warnings,
        metadata={"mp4_count": len(mp4_files)},
    )
    return run, _empty_telemetry
