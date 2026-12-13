from __future__ import annotations

import io
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import msgpack
import numpy as np
from PIL import Image


def _pack_openpi_array(obj: Any) -> Any:
    if isinstance(obj, np.ndarray):
        if obj.dtype.kind in ("V", "O", "c"):
            raise ValueError(f"Unsupported ndarray dtype for OpenPI wire codec: {obj.dtype}")
        return {
            b"__ndarray__": True,
            b"data": obj.tobytes(),
            b"dtype": obj.dtype.str,
            b"shape": obj.shape,
        }
    if isinstance(obj, np.generic):
        return {
            b"__npgeneric__": True,
            b"data": obj.item(),
            b"dtype": obj.dtype.str,
        }
    return obj


def _safe_ndarray_from_wire(raw_buf: Any, raw_dtype: Any, raw_shape: Any) -> np.ndarray | None:
    """Safely materialize an untrusted msgpack ndarray with strict numeric dtype, shape, and length checks."""
    if not isinstance(raw_buf, (bytes, bytearray, memoryview)):
        return None
    if not isinstance(raw_shape, (list, tuple)) or len(raw_shape) > 32:
        return None
    try:
        dt = np.dtype(raw_dtype)
    except Exception:
        return None
    # Restrict strictly to numeric/bool dtypes with positive itemsize (blocks U0/S0 0-byte->1GB RAM DoS!)
    if dt.kind not in ("b", "i", "u", "f") or dt.itemsize <= 0:
        return None
    max_elems = (256 * 1024 * 1024) // dt.itemsize
    shape: list[int] = []
    for d in raw_shape:
        if isinstance(d, bool) or not isinstance(d, int) or d < 0 or d > max_elems:
            return None
        shape.append(d)
    expected_elems = 1
    for d in shape:
        expected_elems *= d
        if expected_elems > max_elems:
            return None
    if len(raw_buf) != expected_elems * dt.itemsize:
        return None
    try:
        return np.ndarray(buffer=raw_buf, dtype=dt, shape=tuple(shape)).copy()
    except (ValueError, OverflowError):
        return None


def _unpack_openpi_array(obj: Any) -> Any:
    if isinstance(obj, dict):
        if b"__ndarray__" in obj:
            arr = _safe_ndarray_from_wire(obj.get(b"data"), obj.get(b"dtype"), obj.get(b"shape"))
            if arr is not None:
                return arr
            return obj
        if b"__npgeneric__" in obj and b"dtype" in obj and b"data" in obj:
            try:
                dt = np.dtype(obj[b"dtype"])
                if dt.kind not in ("O", "V"):
                    return dt.type(obj[b"data"])
            except Exception:
                return obj
    return obj


def _pack_allenai_array(obj: Any) -> Any:
    if isinstance(obj, np.ndarray):
        return {
            "__ndarray__": True,
            "data": obj.tobytes(),
            "dtype": obj.dtype.str,
            "shape": list(obj.shape),
        }
    return obj


def _unpack_allenai_array(obj: Any) -> Any:
    if isinstance(obj, dict) and obj.get("__ndarray__") is True:
        arr = _safe_ndarray_from_wire(obj.get("data"), obj.get("dtype"), obj.get("shape"))
        if arr is not None:
            return arr
    return obj


def pack_openpi_msgpack(payload: Any) -> bytes:
    """Byte-for-byte compatible with `Physical-Intelligence/openpi` `msgpack_numpy.Packer`."""
    return bytes(msgpack.packb(payload, default=_pack_openpi_array, use_bin_type=True))


def unpack_openpi_msgpack(raw: bytes) -> Any:
    """Byte-for-byte compatible with `Physical-Intelligence/openpi` `msgpack_numpy.unpackb`."""
    return msgpack.unpackb(raw, object_hook=_unpack_openpi_array, raw=False)


def pack_allenai_msgpack(payload: Any) -> bytes:
    """Compatible with `allenai/vla-evaluation-harness` (commit e7aba1ba) `str`-keyed msgpack codec."""
    return bytes(msgpack.packb(payload, default=_pack_allenai_array, use_bin_type=True))


def unpack_allenai_msgpack(raw: bytes) -> Any:
    """Compatible with `allenai/vla-evaluation-harness` (commit e7aba1ba) `str`-keyed msgpack codec."""
    return msgpack.unpackb(raw, object_hook=_unpack_allenai_array, raw=False)


@dataclass
class DecodedInferenceExchange:
    prompt: str | None = None
    state: list[float] | None = None
    images: dict[str, np.ndarray] = field(default_factory=dict)
    actions_chunk: list[list[float]] | None = None
    policy_infer_ms: float | None = None
    server_infer_ms: float | None = None
    prev_total_ms: float | None = None
    is_episode_reset: bool = False
    raw_meta: dict[str, Any] = field(default_factory=dict)


class ProtocolCodec(ABC):
    """Pluggable wire codec interface for `vlarux tap` (`openpi_ws` and `allenai_ws`)."""

    name: str = "base"
    server_first_metadata: bool = False

    @abstractmethod
    def decode_metadata(self, raw: bytes) -> dict[str, Any]:
        ...

    @abstractmethod
    def decode_exchange(self, req_raw: bytes, resp_raw: bytes) -> DecodedInferenceExchange:
        ...


class OpenPIWireCodec(ProtocolCodec):
    """Verified byte-for-byte codec for `Physical-Intelligence/openpi` (commit 215abfb2)."""

    name = "openpi_ws"
    server_first_metadata = True

    def decode_metadata(self, raw: bytes) -> dict[str, Any]:
        obj = unpack_openpi_msgpack(raw)
        return obj if isinstance(obj, dict) else {"metadata": obj}

    def decode_exchange(self, req_raw: bytes, resp_raw: bytes) -> DecodedInferenceExchange:
        req = unpack_openpi_msgpack(req_raw)
        resp = unpack_openpi_msgpack(resp_raw)
        out = DecodedInferenceExchange()

        if isinstance(req, dict):
            if isinstance(req.get("prompt"), str):
                out.prompt = req["prompt"]
            for k, v in req.items():
                ks = str(k)
                if isinstance(v, np.ndarray):
                    if v.ndim == 3 and v.shape[-1] == 3 and v.dtype == np.uint8:
                        cam_key = ks.replace("observation/", "").replace("images/", "")
                        out.images[cam_key] = v
                    elif v.ndim == 1 and (
                        "state" in ks.lower()
                        or "proprio" in ks.lower()
                        or (out.state is None and v.size <= 64)
                    ):
                        out.state = [float(x) for x in v.tolist()]

        if isinstance(resp, dict):
            acts = resp.get("actions")
            if isinstance(acts, np.ndarray):
                if acts.ndim == 1:
                    acts = acts.reshape(1, -1)
                if acts.ndim == 2:
                    out.actions_chunk = [[float(x) for x in row] for row in acts.tolist()]
            elif isinstance(acts, list) and acts:
                if isinstance(acts[0], list):
                    out.actions_chunk = [[float(x) for x in row] for row in acts]
                else:
                    out.actions_chunk = [[float(x) for x in acts]]

            pt = resp.get("policy_timing")
            if isinstance(pt, dict) and pt.get("infer_ms") is not None:
                out.policy_infer_ms = float(pt["infer_ms"])
            st = resp.get("server_timing")
            if isinstance(st, dict):
                if st.get("infer_ms") is not None:
                    out.server_infer_ms = float(st["infer_ms"])
                if st.get("prev_total_ms") is not None:
                    out.prev_total_ms = float(st["prev_total_ms"])

        return out


class AllenAIWireCodec(ProtocolCodec):
    """Verified codec for `allenai/vla-evaluation-harness` (commit e7aba1ba).

    Envelope: `{"type": <MessageType>, "payload": dict, "seq": int, "timestamp": float}`
    using `str`-keyed `"__ndarray__"` arrays and optional PNG/JPEG-encoded image dicts.
    """

    name = "allenai_ws"
    server_first_metadata = False

    def decode_metadata(self, raw: bytes) -> dict[str, Any]:
        obj = unpack_allenai_msgpack(raw)
        return obj if isinstance(obj, dict) else {"metadata": obj}

    @staticmethod
    def _decode_encoded_image(val: Any) -> np.ndarray | None:
        if isinstance(val, np.ndarray) and val.ndim == 3 and val.shape[-1] == 3 and val.dtype == np.uint8:
            return val
        if isinstance(val, dict) and isinstance(val.get("data"), (bytes, bytearray)):
            try:
                with Image.open(io.BytesIO(bytes(val["data"]))) as im:
                    return np.asarray(im.convert("RGB"), dtype=np.uint8)
            except Exception:
                return None
        if isinstance(val, (bytes, bytearray)) and len(val) > 16:
            try:
                with Image.open(io.BytesIO(bytes(val))) as im:
                    return np.asarray(im.convert("RGB"), dtype=np.uint8)
            except Exception:
                return None
        return None

    def decode_exchange(self, req_raw: bytes, resp_raw: bytes) -> DecodedInferenceExchange:
        req = unpack_allenai_msgpack(req_raw)
        resp = unpack_allenai_msgpack(resp_raw)
        out = DecodedInferenceExchange()

        req_type = str(req.get("type", "")) if isinstance(req, dict) else ""
        req_payload = req.get("payload", req) if isinstance(req, dict) else {}
        resp_payload = resp.get("payload", resp) if isinstance(resp, dict) else {}

        if req_type in ("episode_start", "episode_end", "reset"):
            out.is_episode_reset = True

        if isinstance(req_payload, dict):
            task_val = req_payload.get("prompt") or req_payload.get("instruction") or req_payload.get("task")
            if isinstance(task_val, str):
                out.prompt = task_val
            elif isinstance(task_val, dict) and isinstance(task_val.get("description"), str):
                out.prompt = task_val["description"]

            imgs = req_payload.get("images")
            if isinstance(imgs, dict):
                for ck, cv in imgs.items():
                    arr = self._decode_encoded_image(cv)
                    if arr is not None:
                        out.images[str(ck)] = arr

            for k, v in req_payload.items():
                ks = str(k)
                if ks == "images":
                    continue
                if isinstance(v, np.ndarray):
                    if v.ndim == 3 and v.shape[-1] == 3 and v.dtype == np.uint8:
                        out.images[ks] = v
                    elif v.ndim == 1 and ("state" in ks.lower() or "proprio" in ks.lower()):
                        out.state = [float(x) for x in v.tolist()]
                elif isinstance(v, list) and ("state" in ks.lower() or "proprio" in ks.lower()) and v and isinstance(v[0], (int, float)):
                    out.state = [float(x) for x in v]

        if isinstance(resp_payload, dict):
            acts = resp_payload.get("actions") if resp_payload.get("actions") is not None else resp_payload.get("action")
            if isinstance(acts, np.ndarray):
                if acts.ndim == 1:
                    acts = acts.reshape(1, -1)
                if acts.ndim == 2:
                    out.actions_chunk = [[float(x) for x in row] for row in acts.tolist()]
            elif isinstance(acts, list) and acts:
                if isinstance(acts[0], list):
                    out.actions_chunk = [[float(x) for x in row] for row in acts]
                elif isinstance(acts[0], (int, float)):
                    out.actions_chunk = [[float(x) for x in acts]]

            lat = resp_payload.get("infer_ms")
            if lat is None:
                lat = resp_payload.get("latency_ms")
            if isinstance(lat, (int, float)) and not isinstance(lat, bool):
                out.policy_infer_ms = float(lat)
                out.server_infer_ms = float(lat)

        return out


def get_wire_codec(name: str) -> ProtocolCodec:
    codecs: dict[str, type[ProtocolCodec]] = {
        "openpi_ws": OpenPIWireCodec,
        "allenai_ws": AllenAIWireCodec,
    }
    cls = codecs.get(name.lower())
    if cls is None:
        raise ValueError(f"Unsupported wire codec '{name}'. Choose from: {', '.join(sorted(codecs))}")
    return cls()
