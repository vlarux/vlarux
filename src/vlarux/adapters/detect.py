from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from vlarux.adapters.allenai_sqlite import load_allenai_sqlite
from vlarux.adapters.base import TABLE_EXTENSIONS, VIDEO_EXTENSIONS
from vlarux.adapters.checkpoint import inspect_checkpoint
from vlarux.adapters.generic_table import load_generic_table_run
from vlarux.adapters.hdf5_rollout import HDF5_EXTENSIONS, load_hdf5_rollout_run
from vlarux.adapters.inspect_robots import is_inspect_robots_log, load_inspect_robots_log
from vlarux.adapters.lerobot import load_lerobot_dataset, load_lerobot_eval_dir
from vlarux.adapters.mp4_folder import TelemetryLoader, load_mp4_run
from vlarux.adapters.vlarux_trace import load_vlarux_trace
from vlarux.ir.models import EpisodeTelemetry, RunRecord


@dataclass
class LoadedRun:
    run: RunRecord
    load_telemetry: TelemetryLoader

    def telemetry(self, episode_uid: str) -> EpisodeTelemetry:
        return self.load_telemetry(episode_uid)


def load_run_auto(
    source: str | Path,
    run_id: str,
    label: str | None = None,
    checkpoint_path: str | Path | None = None,
) -> LoadedRun:
    """Zero-code auto-detecting ingest router spanning Tier 1 -> Tier 0B -> Tier 0A."""
    path = Path(source)
    if not path.exists():
        raise FileNotFoundError(f"Run path does not exist: {path}")

    resolved_label = label or path.name

    # 1. Tier-1 `.vlarux` tap trace bundle
    if path.is_dir() and (path / "vlarux_manifest.json").exists():
        run, loader = load_vlarux_trace(path, label=resolved_label, run_id=run_id)
    # 2. Tier-0B/1 robocurve/inspect-robots EvalLog JSON (natively includes full [H, A] chunks!)
    elif is_inspect_robots_log(path):
        run, loader = load_inspect_robots_log(path, label=resolved_label, run_id=run_id)
    # 3. Tier-0B AllenAI vla-evaluation-harness SQLite
    elif (path.is_file() and path.suffix.lower() in {".sqlite", ".db"}) or (
        path.is_dir() and (list(path.glob("recording-*.sqlite")) or list(path.glob("*.sqlite")))
    ):
        run, loader = load_allenai_sqlite(path, label=resolved_label, run_id=run_id)
    # 3. Tier-0B HuggingFace `lerobot-eval` directory (`eval_info.json`)
    elif path.is_dir() and (path / "eval_info.json").exists():
        run, loader = load_lerobot_eval_dir(path, label=resolved_label, run_id=run_id)
    # 4. Tier-0B LeRobot Dataset v3.0 or v2.1 (`meta/info.json`)
    elif path.is_dir() and (path / "meta" / "info.json").exists():
        run, loader = load_lerobot_dataset(path, label=resolved_label, run_id=run_id)
    # 5. Optional Tier-0B ACT / Mobile ALOHA & RoboMimic / MimicGen HDF5 rollouts (`vlarux[hdf5]`)
    elif (path.is_file() and path.suffix.lower() in HDF5_EXTENSIONS) or (
        path.is_dir()
        and any(
            p.is_file()
            and p.suffix.lower() in HDF5_EXTENSIONS
            and not p.name.startswith(".")
            and "vlarux_cache" not in p.parts
            for p in path.rglob("*")
        )
    ):
        run, loader = load_hdf5_rollout_run(path, label=resolved_label, run_id=run_id)
    # 6. Generic Parquet / CSV / JSONL trajectories (checked before bare MP4s so sibling MP4s attach!)
    elif (path.is_file() and path.suffix.lower() in TABLE_EXTENSIONS) or (
        path.is_dir()
        and any(
            p.is_file()
            and p.suffix.lower() in TABLE_EXTENSIONS
            and not p.name.startswith(".")
            and "vlarux_cache" not in p.parts
            for p in path.rglob("*")
        )
    ):
        run, loader = load_generic_table_run(path, label=resolved_label, run_id=run_id)
    # 7. Tier-0A Universal video file or folder (OpenVLA / OpenPI / GR00T / Bare MP4/MOV/MKV/WEBM)
    elif (path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS) or (
        path.is_dir()
        and any(
            p.is_file()
            and p.suffix.lower() in VIDEO_EXTENSIONS
            and not p.name.startswith(".")
            and "vlarux_cache" not in p.parts
            for p in path.rglob("*")
        )
    ):
        run, loader = load_mp4_run(path, label=resolved_label, run_id=run_id)
    else:
        raise ValueError(
            f"Unrecognized or empty run directory/file: {path}\n"
            "Supported formats: .vlarux tap trace, inspect-robots EvalLog (.json), "
            "AllenAI recording-*.sqlite, LeRobot eval_info.json or meta/info.json, "
            "ACT/ALOHA or RoboMimic HDF5 (.hdf5/.h5), "
            "video files (.mp4/.mov/.mkv/.webm), or trajectory tables (.parquet/.csv/.jsonl)."
        )

    if checkpoint_path is not None:
        run.checkpoint = inspect_checkpoint(checkpoint_path)

    return LoadedRun(run=run, load_telemetry=loader)
