"""vlarux: Zero-instrumentation visual oscilloscope & paired regression diff for robot policies."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

__version__ = "0.1.0"
__all__ = ["__version__", "TraceRecorder", "EpisodeRecorder"]

if TYPE_CHECKING:
    from vlarux.trace import EpisodeRecorder, TraceRecorder


def __getattr__(name: str) -> Any:
    if name in ("TraceRecorder", "EpisodeRecorder"):
        from vlarux import trace as _trace

        val = getattr(_trace, name)
        globals()[name] = val
        return val
    raise AttributeError(f"module 'vlarux' has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
