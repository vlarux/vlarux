"""Explicit LeRobot v3 selection. Missing episodes must not silently change the denominator."""

import json
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from pydantic import Field

from .lineage import Origins
from .models import Batch, Model, Protocol, Text, Trial


class Selection(Model):
    batch: Text
    version: Text
    protocol: Protocol
    task_name: Text
    condition: Text
    episodes: list[int] = Field(min_length=1)
    source_namespace: Text
    camera: Text = "front"
    training_sources: list[Text] | None = None


def _outcome(row: dict[str, object]) -> bool | None:
    if row.get("policy_type") == "teleoperated":
        raise ValueError("Exclude teleoperated demonstrations before screening")
    labels: list[bool] = []
    if "episode_success" in row:
        v = row["episode_success"]
        if isinstance(v, bool):
            labels.append(v)
        elif v in ("success", "failure"):
            labels.append(v == "success")
        elif v is not None:
            raise ValueError(f"Unknown episode_success {v}")
    if row.get("success_class") is not None:
        tag = row["success_class"]
        if tag not in ("successful", "failure", "suboptimal"):
            raise ValueError(f"Unknown success_class {tag}")
        labels.append(tag == "successful")
    v = row.get("success")
    if v is not None:
        if not isinstance(v, (int, bool)) or v not in (0, 1):
            raise ValueError("Invalid success label")
        labels.append(bool(v))
    if len(set(labels)) > 1:
        raise ValueError("Conflicting success labels")
    return labels[0] if labels else None


def from_lerobot(root: Path, s: Selection, origins: Origins | None = None) -> Batch:
    info = json.loads((root / "meta/info.json").read_text(encoding="utf8"))
    names = info["features"]["observation.state"]["names"]
    if names.count("gripper.pos") != 1:
        raise ValueError("Expected one calibrated gripper.pos channel")
    channel = names.index("gripper.pos")
    wanted = set(s.episodes)
    if origins and (origins.namespace != s.source_namespace or s.training_sources is not None):
        raise ValueError("Use matching source namespaces and one training manifest")
    if s.protocol.require_origin and not origins:
        raise ValueError("Provide --origins when requiring source verification")
    if min(wanted) < 0 or len(wanted) != len(s.episodes):
        raise ValueError("Expected unique nonnegative episode IDs")
    camera = "observation.images." + s.camera
    prefix = "videos/" + camera + "/"
    entries = pq.read_table(root / "meta/episodes").to_pylist()
    meta = {r["episode_index"]: r for r in entries if r["episode_index"] in wanted}
    if set(meta) != wanted or len(meta) != sum(r["episode_index"] in wanted for r in entries):
        raise ValueError("Missing or repeated episode metadata")
    shards: dict[Path, list[int]] = {}
    for i, row in meta.items():
        if row["tasks"] != [s.task_name]:
            raise ValueError(f"Episode {i}: task mismatch")
        path = (
            root
            / f"data/chunk-{int(row['data/chunk_index']):03d}/file-{int(row['data/file_index']):03d}.parquet"
        )
        shards.setdefault(path, []).append(i)
    trials = []
    for path, ids in sorted(shards.items()):
        schema = pq.read_schema(path).names
        flags = [k for k in ("complementary_info.is_intervention", "intervention") if k in schema]
        columns = ["episode_index", "frame_index", "observation.state", *flags]
        if "next.success" in schema:
            columns.append("next.success")
        table = pq.read_table(path, columns=columns)
        episode = table["episode_index"].to_numpy()
        for i in ids:
            r = meta[i]
            t = table.filter(episode == i)
            if len(t) != r["length"] or t["frame_index"].to_pylist() != list(range(len(t))):
                raise ValueError(f"Episode {i}: incomplete or unordered frames")
            success = _outcome(r)
            if "next.success" in columns:
                frames = [x for x in t["next.success"].to_pylist() if x is not None]
                if not all(isinstance(v, bool) for v in frames):
                    raise ValueError("Expected boolean next.success")
                if frames:
                    if success is not None and success != any(frames):
                        raise ValueError(f"Episode {i}: conflicting next.success")
                    success = any(frames)
            controls = None
            for k in flags:
                raw = t[k].to_pylist()
                if any(x not in (0, 1) for x in raw):
                    raise ValueError(f"Invalid {k}")
                current = [bool(v) for v in raw]
                if controls is not None and current != controls:
                    raise ValueError("Conflicting intervention labels")
                controls = current
            video = None
            start = 0.0
            if prefix + "file_index" in r:
                video = f"videos/{camera}/chunk-{int(r[prefix + 'chunk_index']):03d}/file-{int(r[prefix + 'file_index']):03d}.mp4"
                start = r[prefix + "from_timestamp"]
            trials.append(
                Trial(
                    uid=str(i),
                    condition=s.condition,
                    source=(origins.origins[str(i)] if i not in origins.short_or_static else None)
                    if origins
                    else f"{s.source_namespace}/{i}",
                    fps=info["fps"],
                    frames=len(t),
                    success=success,
                    control=controls,
                    gripper=np.stack(t["observation.state"].to_numpy())[:, channel].tolist(),
                    video=video,
                    offset_s=start,
                )
            )
    return Batch(
        format="vlarux.batch/1",
        batch=s.batch,
        protocol=s.protocol,
        version=s.version,
        training_sources=origins.training_sources if origins else s.training_sources,
        trials=trials,
    )
