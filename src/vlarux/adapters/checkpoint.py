from __future__ import annotations

import json
import math
import struct
from pathlib import Path
from typing import Any

import numpy as np

from vlarux.adapters.base import load_json_tolerant, safe_resolve_under
from vlarux.ir.models import CheckpointContract, NormStatSummary

_SAFETENSORS_DTYPE_MAP: dict[str, np.dtype[Any]] = {
    "F64": np.dtype("<f8"),
    "F32": np.dtype("<f4"),
    "F16": np.dtype("<f2"),
    "I64": np.dtype("<i8"),
    "I32": np.dtype("<i4"),
    "I16": np.dtype("<i2"),
    "I8": np.dtype("<i1"),
    "U8": np.dtype("<u1"),
    "BOOL": np.dtype("?"),
}


_MAX_STATS_SAFETENSORS_BYTES = 64 * 1024 * 1024  # 64 MB cap for normalizer/stats safetensors


def read_safetensors_numpy(path: Path) -> dict[str, np.ndarray]:
    """Zero-torch, pure-Python `.safetensors` reader with strict size/bounds/shape validation."""
    file_size = path.stat().st_size
    if file_size < 8:
        raise ValueError(f"Invalid safetensors file (too short): {path.name}")
    if file_size > _MAX_STATS_SAFETENSORS_BYTES:
        raise ValueError(
            f"Refusing to load oversized safetensors ({file_size / (1024 * 1024):.1f} MB > 64 MB stats cap): {path.name}"
        )
    data = path.read_bytes()
    header_len = struct.unpack("<Q", data[:8])[0]
    header_end = 8 + header_len
    if header_end > len(data):
        raise ValueError(f"Corrupted safetensors header length in {path.name}")
    raw_header = json.loads(data[8:header_end].decode("utf-8"))
    if not isinstance(raw_header, dict):
        raise ValueError(f"Invalid safetensors JSON header (expected object): {path.name}")
    header: dict[str, Any] = raw_header
    payload = memoryview(data)[header_end:]
    payload_len = len(payload)

    tensors: dict[str, np.ndarray] = {}
    for key, meta in header.items():
        if key == "__metadata__" or not isinstance(meta, dict):
            continue
        dtype_tag = str(meta.get("dtype", ""))
        raw_shape = meta.get("shape")
        raw_offsets = meta.get("data_offsets")
        if (
            not isinstance(raw_shape, list)
            or len(raw_shape) > 32
            or not isinstance(raw_offsets, list)
            or len(raw_offsets) != 2
        ):
            continue
        if any(isinstance(d, bool) or not isinstance(d, int) or d < 0 for d in raw_shape):
            raise ValueError(f"Invalid tensor dimension in safetensors key '{key}': {raw_shape}")
        if any(isinstance(o, bool) or not isinstance(o, int) for o in raw_offsets):
            raise ValueError(f"Invalid data_offsets in safetensors key '{key}': {raw_offsets}")
        shape = tuple(int(d) for d in raw_shape)
        start, end = int(raw_offsets[0]), int(raw_offsets[1])
        if start < 0 or end < start or end > payload_len:
            raise ValueError(f"Out-of-bounds safetensors offsets for '{key}': [{start}, {end}] > {payload_len}")

        num_elems = 1
        for d in shape:
            num_elems *= d
            if num_elems > 64_000_000:
                raise ValueError(f"Oversized tensor shape in safetensors key '{key}': {shape}")
        if dtype_tag == "BF16":
            elem_size = 2
            if (end - start) != num_elems * elem_size:
                raise ValueError(f"Byte-length mismatch for BF16 tensor '{key}': {end - start} != {num_elems * elem_size}")
            raw = payload[start:end]
            u16 = np.frombuffer(raw, dtype="<u2")
            u32 = u16.astype("<u4") << 16
            arr = u32.view("<f4").reshape(shape).copy()
        elif dtype_tag in _SAFETENSORS_DTYPE_MAP:
            dt = _SAFETENSORS_DTYPE_MAP[dtype_tag]
            if (end - start) != num_elems * dt.itemsize:
                raise ValueError(f"Byte-length mismatch for tensor '{key}': {end - start} != {num_elems * dt.itemsize}")
            raw = payload[start:end]
            arr = np.frombuffer(raw, dtype=dt).reshape(shape).copy()
        else:
            continue
        tensors[key] = arr.astype(np.float64)
    return tensors


def _make_norm_summary(
    feature_key: str,
    stats: dict[str, list[float]],
    norm_mode: str = "unknown",
) -> NormStatSummary:
    mean = stats.get("mean", [])
    std = stats.get("std", [])
    min_val = stats.get("min", [])
    max_val = stats.get("max", [])
    q01 = stats.get("q01", [])
    q99 = stats.get("q99", [])
    dim = max(len(mean), len(std), len(min_val), len(max_val), len(q01), len(q99), 0)
    zero_std = [i for i, v in enumerate(std) if abs(v) < 1e-7]
    if not zero_std and min_val and max_val and len(min_val) == len(max_val):
        zero_std = [i for i, (lo, hi) in enumerate(zip(min_val, max_val, strict=True)) if abs(hi - lo) < 1e-7]
    return NormStatSummary(
        feature_key=feature_key,
        norm_mode=norm_mode,
        dim=dim,
        mean=mean,
        std=std,
        min_val=min_val,
        max_val=max_val,
        q01=q01,
        q99=q99,
        zero_std_dims=zero_std,
    )


def _flatten_1d_floats(val: Any) -> list[float]:
    arr = np.atleast_1d(np.asarray(val, dtype=np.float64))
    if arr.ndim == 3 and arr.shape[1] == 1 and arr.shape[2] == 1:
        arr = arr[:, 0, 0]
    else:
        arr = arr.reshape(-1)
    # Preserve dimension index alignment even when a single entry is non-finite
    return [float(x) if np.isfinite(x) else 0.0 for x in arr.tolist()]


def _safe_opt_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        if isinstance(val, float) and not math.isfinite(val):
            return None
        return int(val)
    if isinstance(val, str):
        try:
            return int(val.strip())
        except ValueError:
            return None
    return None


def inspect_checkpoint(ckpt_dir: str | Path) -> CheckpointContract:
    """Zero-torch checkpoint contract inspector across LeRobot v0.7.1, OpenPI, and GR00T N1.7.

    Verified against exact 2026-12-10 upstream source:
    - LeRobot v0.7.1: `config.json` (`chunk_size` ?? `horizon` for Diffusion) +
      `policy_preprocessor.json` / `policy_postprocessor.json` referencing `.safetensors`
      with flat `"{feature}.{stat}"` keys split via `rsplit(".", 1)`.
    - OpenPI: `assets/<id>/norm_stats.json` (or direct `norm_stats.json`) with wrapper
      `{"norm_stats": {"state": {...}, "actions": {...}}}`.
    - NVIDIA GR00T N1.7: `<dir>/` or `<dir>/processor/` with `processor_config.json`,
      4-level `statistics.json`, and `embodiment_id.json`.
    """
    root = Path(ckpt_dir)
    if not root.exists():
        raise FileNotFoundError(f"Checkpoint path does not exist: {root}")

    warnings: list[str] = []
    norm_stats: dict[str, NormStatSummary] = {}
    norm_mapping: dict[str, str] = {}
    ecosystem = "unknown"
    policy_type: str | None = None
    chunk_size: int | None = None
    horizon_field: str | None = None
    n_action_steps: int | None = None
    n_obs_steps: int | None = None
    action_dim: int | None = None
    state_dim: int | None = None
    embodiment_tag: str | None = None

    # 1. Check LeRobot v0.7.1 config.json & policy_preprocessor.json / policy_postprocessor.json
    cfg_path = root / "config.json"
    if cfg_path.exists():
        cfg = load_json_tolerant(cfg_path)
        if isinstance(cfg, dict):
            if "type" in cfg or "input_features" in cfg or "normalization_mapping" in cfg:
                ecosystem = "lerobot"
            policy_type = str(cfg["type"]) if cfg.get("type") else None
            if cfg.get("chunk_size") is not None:
                parsed_cs = _safe_opt_int(cfg.get("chunk_size"))
                if parsed_cs is not None:
                    chunk_size = parsed_cs
                    horizon_field = "chunk_size"
            elif cfg.get("horizon") is not None:
                # Diffusion policy uses `horizon` and has no `chunk_size`!
                parsed_h = _safe_opt_int(cfg.get("horizon"))
                if parsed_h is not None:
                    chunk_size = parsed_h
                    horizon_field = "horizon"
            if cfg.get("n_action_steps") is not None:
                n_action_steps = _safe_opt_int(cfg.get("n_action_steps"))
            if cfg.get("n_obs_steps") is not None:
                n_obs_steps = _safe_opt_int(cfg.get("n_obs_steps"))
            if isinstance(cfg.get("normalization_mapping"), dict):
                norm_mapping = {str(k): str(v) for k, v in cfg["normalization_mapping"].items()}
            if isinstance(cfg.get("output_features"), dict):
                act = cfg["output_features"].get("action")
                if isinstance(act, dict) and isinstance(act.get("shape"), list) and act["shape"]:
                    action_dim = _safe_opt_int(act["shape"][-1])
            if isinstance(cfg.get("input_features"), dict):
                st = cfg["input_features"].get("observation.state")
                if isinstance(st, dict) and isinstance(st.get("shape"), list) and st["shape"]:
                    state_dim = _safe_opt_int(st["shape"][-1])

    for proc_name in ("policy_preprocessor.json", "policy_postprocessor.json"):
        proc_path = root / proc_name
        if not proc_path.exists():
            continue
        ecosystem = "lerobot"
        proc_cfg = load_json_tolerant(proc_path)
        raw_steps = proc_cfg.get("steps") if isinstance(proc_cfg, dict) else None
        steps = raw_steps if isinstance(raw_steps, list) else []
        for step in steps:
            if not isinstance(step, dict):
                continue
            reg = str(step.get("registry_name", ""))
            if "normalizer" not in reg and "unnormalizer" not in reg:
                continue
            step_cfg = step.get("config", {})
            raw_norm_map = step_cfg.get("norm_map") if isinstance(step_cfg, dict) else None
            step_norm_map = raw_norm_map if isinstance(raw_norm_map, dict) else {}
            raw_feat_meta = step_cfg.get("features") if isinstance(step_cfg, dict) else None
            features_meta = raw_feat_meta if isinstance(raw_feat_meta, dict) else {}
            for k, v in step_norm_map.items():
                norm_mapping[str(k)] = str(v)
            state_file = step.get("state_file")
            if isinstance(state_file, str) and state_file:
                try:
                    sf_path = safe_resolve_under(root, state_file)
                except ValueError as exc:
                    warnings.append(f"Blocked unsafe state_file in {proc_name}: {exc}")
                    continue
                if not sf_path.is_file():
                    warnings.append(f"Missing state_file referenced in {proc_name}: {state_file}")
                    continue
                try:
                    tensors = read_safetensors_numpy(sf_path)
                except ValueError as exc:
                    warnings.append(f"Skipped invalid safetensors in {proc_name}: {exc}")
                    continue
                grouped: dict[str, dict[str, list[float]]] = {}
                for flat_key, arr in tensors.items():
                    if "." not in flat_key:
                        continue
                    feat_key, stat_name = flat_key.rsplit(".", 1)
                    grouped.setdefault(feat_key, {})[stat_name] = _flatten_1d_floats(arr)
                for feat_key, st_dict in grouped.items():
                    ftype = ""
                    if isinstance(features_meta, dict) and isinstance(features_meta.get(feat_key), dict):
                        ftype = str(features_meta[feat_key].get("type", ""))
                    mode = str(step_norm_map.get(ftype, norm_mapping.get(ftype, "unknown")))
                    norm_stats[feat_key] = _make_norm_summary(feat_key, st_dict, norm_mode=mode)

    # 2. Check OpenPI norm_stats.json (root or assets/*/norm_stats.json)
    openpi_candidates = [root / "norm_stats.json"]
    if (root / "assets").is_dir():
        openpi_candidates.extend(sorted((root / "assets").glob("*/norm_stats.json")))
    for ns_path in openpi_candidates:
        if not ns_path.exists():
            continue
        raw_ns = load_json_tolerant(ns_path)
        if isinstance(raw_ns, dict) and isinstance(raw_ns.get("norm_stats"), dict):
            ecosystem = "openpi" if ecosystem == "unknown" else ecosystem
            for feat_key, vals in raw_ns["norm_stats"].items():
                if not isinstance(vals, dict):
                    continue
                parsed = {
                    k: _flatten_1d_floats(v)
                    for k, v in vals.items()
                    if v is not None and k in {"mean", "std", "min", "max", "q01", "q99"}
                }
                mode = "QUANTILES" if ("q01" in parsed and "q99" in parsed) else "MEAN_STD"
                norm_stats[str(feat_key)] = _make_norm_summary(str(feat_key), parsed, norm_mode=mode)
                if feat_key in ("actions", "action") and action_dim is None:
                    action_dim = norm_stats[str(feat_key)].dim
                if feat_key in ("state", "observation.state") and state_dim is None:
                    state_dim = norm_stats[str(feat_key)].dim
            break

    # 3. Check NVIDIA GR00T N1.7 (<dir>/ or <dir>/processor/)
    for base in (root, root / "processor"):
        groot_proc = base / "processor_config.json"
        groot_stats = base / "statistics.json"
        groot_emb = base / "embodiment_id.json"
        if groot_proc.exists() or groot_stats.exists():
            ecosystem = "groot"
            if groot_emb.exists():
                emb_data = load_json_tolerant(groot_emb)
                if isinstance(emb_data, dict) and emb_data:
                    embodiment_tag = next(iter(emb_data.keys()))
            if groot_proc.exists():
                pcfg = load_json_tolerant(groot_proc)
                if isinstance(pcfg, dict):
                    kwargs = pcfg.get("processor_kwargs", pcfg)
                    if isinstance(kwargs, dict):
                        if kwargs.get("max_action_horizon") is not None:
                            parsed_mh = _safe_opt_int(kwargs.get("max_action_horizon"))
                            if parsed_mh is not None:
                                chunk_size = parsed_mh
                                horizon_field = "max_action_horizon"
                        if kwargs.get("max_action_dim") is not None:
                            action_dim = _safe_opt_int(kwargs.get("max_action_dim"))
                        if kwargs.get("max_state_dim") is not None:
                            state_dim = _safe_opt_int(kwargs.get("max_state_dim"))
                        if kwargs.get("use_percentiles"):
                            norm_mapping["ACTION"] = "QUANTILES"
                        elif kwargs.get("use_mean_std"):
                            norm_mapping["ACTION"] = "MEAN_STD"
            if groot_stats.exists():
                sdata = load_json_tolerant(groot_stats)
                if isinstance(sdata, dict):
                    # 4-level dict: {embodiment_tag: {state|action|relative_action: {group: stats}}}
                    for emb_key, modalities in sdata.items():
                        if emb_key == "__fingerprints__" or not isinstance(modalities, dict):
                            continue
                        if embodiment_tag is None:
                            embodiment_tag = str(emb_key)
                        for mod_key, groups in modalities.items():
                            if not isinstance(groups, dict):
                                continue
                            for grp_key, grp_stats in groups.items():
                                if not isinstance(grp_stats, dict):
                                    continue
                                parsed = {
                                    sk: _flatten_1d_floats(sv)
                                    for sk, sv in grp_stats.items()
                                    if sv is not None and sk in {"mean", "std", "min", "max", "q01", "q99"}
                                }
                                fk = f"{emb_key}.{mod_key}.{grp_key}"
                                norm_stats[fk] = _make_norm_summary(
                                    fk,
                                    parsed,
                                    norm_mode=norm_mapping.get("ACTION", "QUANTILES"),
                                )
            break

    # 4. Also check dataset-level meta/stats.json if passed a dataset dir as fallback
    meta_stats = root / "meta" / "stats.json"
    if not norm_stats and meta_stats.exists():
        raw_ms = load_json_tolerant(meta_stats)
        if isinstance(raw_ms, dict):
            for feat_key, vals in raw_ms.items():
                if feat_key == "__fingerprints__" or not isinstance(vals, dict):
                    continue
                parsed = {
                    k: _flatten_1d_floats(v)
                    for k, v in vals.items()
                    if v is not None and k in {"mean", "std", "min", "max", "q01", "q99"}
                }
                if parsed:
                    norm_stats[str(feat_key)] = _make_norm_summary(str(feat_key), parsed)

    if chunk_size is not None and n_action_steps is not None and n_action_steps >= chunk_size and chunk_size >= 8:
        warnings.append(
            f"n_action_steps ({n_action_steps}) == {horizon_field or 'chunk_size'} ({chunk_size}): "
            "open-loop full-chunk execution risks -20pp to -55pp closed-loop drop (see lerobot#4614, vla-eval#169)."
        )

    return CheckpointContract(
        path=str(root),
        ecosystem=ecosystem,
        policy_type=policy_type,
        chunk_size=chunk_size,
        horizon_field_name=horizon_field,
        n_action_steps=n_action_steps,
        n_obs_steps=n_obs_steps,
        action_dim=action_dim,
        state_dim=state_dim,
        embodiment_tag=embodiment_tag,
        normalization_mapping=norm_mapping,
        norm_stats=norm_stats,
        warnings=warnings,
    )
