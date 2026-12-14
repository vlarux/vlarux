from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from vlarux.ir.models import EpisodeOutcome
from vlarux.json_utils import sanitize_json_value

VIDEO_EXTENSIONS: frozenset[str] = frozenset({".mp4", ".mov", ".mkv", ".webm"})
TABLE_EXTENSIONS: frozenset[str] = frozenset({".parquet", ".csv", ".jsonl"})


def load_json_tolerant(path: Path) -> Any:
    """Parse JSON converting bare Python NaN/Infinity/-Infinity tokens safely to None."""
    raw = path.read_text(encoding="utf-8")
    return json.loads(raw, parse_constant=lambda _const: None)


def safe_resolve_under(base_dir: Path, rel_path: str | Path) -> Path:
    """Resolve an untrusted relative path strictly within `base_dir` (blocks traversal & absolute paths)."""
    root = base_dir.resolve()
    raw_str = str(rel_path)
    if "\x00" in raw_str:
        raise ValueError(f"Null byte not permitted in metadata path: {rel_path!r}")
    norm = raw_str.replace("\\", "/")
    if norm.startswith("/") or (len(norm) >= 2 and norm[1] == ":"):
        raise ValueError(f"Absolute path not permitted in untrusted metadata: {rel_path}")
    p = Path(norm)
    if p.is_absolute():
        raise ValueError(f"Absolute path not permitted in untrusted metadata: {rel_path}")
    resolved = (root / p).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"Path traversal blocked outside '{root.name}': {rel_path}")
    return resolved


__all__ = [
    "TABLE_EXTENSIONS",
    "VIDEO_EXTENSIONS",
    "clean_float",
    "clean_float_or",
    "is_semantic_channel_name",
    "load_json_tolerant",
    "parse_outcome_from_filename",
    "parse_telemetry_float",
    "safe_resolve_under",
    "sanitize_json_value",
]


def clean_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def clean_float_or(val: Any, default: float = 0.0) -> float:
    res = clean_float(val)
    return default if res is None else res


def parse_telemetry_float(val: Any) -> float:
    """Parse a numeric telemetry element preserving NaN/Inf so actuator health checks detect it."""
    if val is None or isinstance(val, bool):
        return float("nan")
    try:
        return float(val)
    except (TypeError, ValueError):
        return float("nan")


def parse_outcome_from_filename(name: str) -> tuple[EpisodeOutcome, bool | None, str, int | None]:
    """Extract (outcome, success_bool, task_name, episode_index) from standard robotics MP4 names.

    Supports:
    - OpenVLA / OpenVLA-OFT: `2026_12_01--episode=7--success=True--task=pick_the_red_bowl.mp4`
    - NVIDIA GR00T N1.7: `<uuid>_s1_case_2.mp4` or `<uuid>_s0.mp4`
    - AllenAI vla-eval: `task0003_ep0007_success.mp4` / `task0003_ep0007_fail.mp4`
    - LeRobot / OpenPI / Generic: `eval_episode_7.mp4`, `rollout_0_success.mp4`, `ep07_fail.mp4`
    """
    stem = Path(name).stem
    lower = stem.lower()

    # 1. OpenVLA style: --episode=N--success=True--task=...
    m_ovla = re.search(r"episode=(\d+).*?success=(true|false)(?:.*?task=([^/\\]+))?", lower)
    if m_ovla:
        ep_idx = int(m_ovla.group(1))
        succ = m_ovla.group(2) == "true"
        task = (m_ovla.group(3) or "default").strip("_- ")
        return (EpisodeOutcome.SUCCESS if succ else EpisodeOutcome.FAIL, succ, task, ep_idx)

    # 2. AllenAI style: task0003_ep0007_success
    m_allen = re.search(r"(task\d+)[_-]ep(\d+)[_-](success|fail|error)", lower)
    if m_allen:
        task = m_allen.group(1)
        ep_idx = int(m_allen.group(2))
        st = m_allen.group(3)
        if st == "success":
            return (EpisodeOutcome.SUCCESS, True, task, ep_idx)
        if st == "fail":
            return (EpisodeOutcome.FAIL, False, task, ep_idx)
        return (EpisodeOutcome.ERROR, False, task, ep_idx)

    # 3. GR00T style: <uuid>_s1... or _s0...
    m_groot = re.search(r"_s([01])(?:_|$)", lower)
    if m_groot:
        succ = m_groot.group(1) == "1"
        m_case = re.search(r"case_(\d+)", lower)
        task = f"case_{m_case.group(1)}" if m_case else "default"
        return (EpisodeOutcome.SUCCESS if succ else EpisodeOutcome.FAIL, succ, task, None)

    # 4. Generic episode index & outcome tokens
    parsed_ep_idx: int | None = None
    for pat in (r"(?:eval_episode|episode|ep|rollout|trial)[_-]?(\d+)", r"(\d+)$"):
        m = re.search(pat, lower)
        if m:
            parsed_ep_idx = int(m.group(1))
            break

    outcome = EpisodeOutcome.UNKNOWN
    succ_val: bool | None = None
    if re.search(r"(?:^|[_-])(success|pass|passed|ok|win)(?:[_-]|$)", lower):
        outcome = EpisodeOutcome.SUCCESS
        succ_val = True
    elif re.search(r"(?:^|[_-])(fail|failed|failure|crash|timeout)(?:[_-]|$)", lower):
        outcome = EpisodeOutcome.FAIL
        succ_val = False

    # Derive cleaned task name by stripping outcome & episode suffix
    cleaned = re.sub(r"[_-]?(?:eval_episode|episode|ep|rollout|trial)[_-]?\d+", "", lower)
    cleaned = re.sub(r"[_-]?(?:success|pass|passed|fail|failed|failure|error)", "", cleaned)
    cleaned = cleaned.strip("_- ") or "default"
    return (outcome, succ_val, cleaned, parsed_ep_idx)


def is_semantic_channel_name(name: str) -> bool:
    """Return False for placeholder names like `motor_0`, `dim_3`, `joint_0` (70.6% of HF datasets)."""
    low = name.strip().lower()
    if not low:
        return False
    return not bool(re.fullmatch(r"(?:motor|dim|ch|channel|action|state|dof)[_-]?\d+", low))


def recorded_seed(value: object) -> int | None:
    """Do not truncate floats or silently convert booleans to random seeds."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def recorded_success(value: object) -> bool | None:
    return value if isinstance(value, bool) else None
