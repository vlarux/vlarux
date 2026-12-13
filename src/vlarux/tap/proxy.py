from __future__ import annotations

import asyncio
import contextlib
import json
import threading
import time
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import Any

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import websockets
from websockets.asyncio.client import connect as ws_connect
from websockets.asyncio.server import ServerConnection
from websockets.asyncio.server import serve as ws_serve
from websockets.datastructures import Headers
from websockets.frames import EXTERNAL_CLOSE_CODES
from websockets.http11 import Request, Response

from vlarux.json_utils import sanitize_json_value
from vlarux.tap.codecs import DecodedInferenceExchange, ProtocolCodec, get_wire_codec

_ALLOWED_CLOSE_CODES: frozenset[int] = frozenset(int(c) for c in EXTERNAL_CLOSE_CODES)


@dataclass
class TapProxyConfig:
    target_uri: str
    listen_host: str = "127.0.0.1"
    listen_port: int = 8001
    output_dir: Path = Path("trace.vlarux")
    codec_name: str = "openpi_ws"
    control_hz: float = 30.0
    max_queue_size: int = 256
    episode_gap_s: float = 4.0
    state_jump_reset_l2: float = 1.5
    save_videos: bool = True


@dataclass
class TapSessionStats:
    exchanges_forwarded: int = 0
    exchanges_recorded: int = 0
    exchanges_dropped: int = 0
    episodes_saved: int = 0
    error_frames_forwarded: int = 0
    proxy_overhead_ms_samples: list[float] | None = None


@dataclass
class _QueuedExchange:
    session_id: int
    seq_in_session: int
    t_req_mono: float
    t_resp_mono: float
    req_raw: bytes
    resp_raw: bytes
    rtt_ms: float
    is_session_close: bool = False


class _StreamingMp4Writer:
    """Incrementally encodes RGB camera frames to disk to avoid buffering uncompressed frames in RAM."""

    def __init__(self, dst: Path, width: int, height: int, fps: float) -> None:
        self.dst = dst
        self.out_w = max(2, width & ~1)
        self.out_h = max(2, height & ~1)
        self._container = av.open(str(dst), mode="w", options={"movflags": "+faststart"})
        self._stream = self._container.add_stream("libx264", rate=max(1, int(round(fps))))
        self._stream.width = self.out_w
        self._stream.height = self.out_h
        self._stream.pix_fmt = "yuv420p"
        self._stream.options = {
            "profile": "baseline",
            "preset": "fast",
            "crf": "23",
            "g": "10",
            "keyint_min": "10",
            "sc_threshold": "0",
            "bf": "0",
        }
        self._closed = False

    def write(self, arr: np.ndarray) -> None:
        if self._closed:
            return
        frame = av.VideoFrame.from_ndarray(arr[: self.out_h, : self.out_w, :3], format="rgb24")
        for pkt in self._stream.encode(frame):
            self._container.mux(pkt)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            for pkt in self._stream.encode():
                self._container.mux(pkt)
        finally:
            self._container.close()


class _ActiveEpisode:
    """Per-session active episode buffer so concurrent eval workers never shatter each other."""

    def __init__(self, session_id: int, ep_idx: int, ep_rel: str, ep_dir: Path) -> None:
        self.session_id = session_id
        self.ep_idx = ep_idx
        self.ep_rel = ep_rel
        self.ep_dir = ep_dir
        self.prompt: str | None = None
        self.ep_t0_mono: float = 0.0
        self.last_t_mono: float | None = None
        self.last_state: np.ndarray | None = None
        self.steps: list[dict[str, Any]] = []
        self.chunks: list[dict[str, Any]] = []
        self.cam_writers: dict[str, _StreamingMp4Writer] = {}
        self.cam_map: dict[str, str] = {}
        self.used_mp4_names: set[str] = set()


class _TraceWriter:
    """Async background decoder & `.vlarux` bundle writer isolated from the hot WebSocket pass-through path."""

    def __init__(self, cfg: TapProxyConfig, codec: ProtocolCodec) -> None:
        self.cfg = cfg
        self.codec = codec
        self.output_dir = cfg.output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)
        (self.output_dir / "episodes").mkdir(parents=True, exist_ok=True)
        self._manifest_episodes: list[dict[str, Any]] = []
        self._ep_counter = 0
        self._active_by_session: dict[int, _ActiveEpisode] = {}
        self._lock = threading.Lock()

    def _start_episode(self, session_id: int) -> _ActiveEpisode:
        ep_idx = self._ep_counter
        self._ep_counter += 1
        ep_rel = f"episodes/ep_{ep_idx:04d}"
        ep_dir = self.output_dir / ep_rel
        ep_dir.mkdir(parents=True, exist_ok=True)
        active = _ActiveEpisode(session_id=session_id, ep_idx=ep_idx, ep_rel=ep_rel, ep_dir=ep_dir)
        self._active_by_session[session_id] = active
        return active

    def _should_split_episode(
        self,
        active: _ActiveEpisode,
        item: _QueuedExchange,
        ex: DecodedInferenceExchange,
    ) -> bool:
        if not active.steps:
            return False
        if active.last_t_mono is not None and (item.t_req_mono - active.last_t_mono) > self.cfg.episode_gap_s:
            return True
        if ex.prompt and active.prompt and ex.prompt != active.prompt:
            return True
        if ex.state and active.last_state is not None and len(ex.state) == len(active.last_state):
            jump = float(np.linalg.norm(np.asarray(ex.state) - active.last_state))
            if jump > self.cfg.state_jump_reset_l2 and len(active.steps) >= 5:
                return True
        return False

    def ingest(self, item: _QueuedExchange) -> None:
        with self._lock:
            if item.is_session_close:
                self._flush_session_locked(item.session_id)
                return

            ex = self.codec.decode_exchange(item.req_raw, item.resp_raw)
            if ex.is_episode_reset:
                self._flush_session_locked(item.session_id)
                return

            active = self._active_by_session.get(item.session_id)
            if active is not None and self._should_split_episode(active, item, ex):
                self._flush_session_locked(item.session_id)
                active = None

            if active is None:
                active = self._start_episode(item.session_id)
                active.ep_t0_mono = item.t_req_mono
                active.prompt = ex.prompt

            step_idx = len(active.steps)
            rel_ts = max(0.0, item.t_req_mono - active.ep_t0_mono)
            first_action = ex.actions_chunk[0] if (ex.actions_chunk and len(ex.actions_chunk) > 0) else []

            active.steps.append(
                {
                    "step_index": step_idx,
                    "timestamp_s": round(rel_ts, 5),
                    "state": ex.state or [],
                    "action": first_action,
                    "reward": 0.0,
                    "done": False,
                    "total_rtt_ms": round(item.rtt_ms, 4),
                    "policy_infer_ms": ex.policy_infer_ms,
                    "server_infer_ms": ex.server_infer_ms,
                    "prev_total_ms": ex.prev_total_ms,
                }
            )
            if ex.actions_chunk:
                active.chunks.append(
                    {
                        "step_index": step_idx,
                        "timestamp_s": round(rel_ts, 5),
                        "chunk": ex.actions_chunk,
                        "executed_steps": 1,
                    }
                )
            if self.cfg.save_videos:
                for ckey, img in ex.images.items():
                    if img.ndim != 3 or img.shape[0] < 2 or img.shape[1] < 2:
                        continue
                    writer_obj = active.cam_writers.get(ckey)
                    if writer_obj is None:
                        base_safe = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in ckey) or "cam"
                        mp4_name = f"{base_safe}.mp4"
                        suffix = 1
                        while mp4_name in active.used_mp4_names:
                            mp4_name = f"{base_safe}_{suffix}.mp4"
                            suffix += 1
                        active.used_mp4_names.add(mp4_name)
                        active.cam_map[ckey] = mp4_name
                        writer_obj = _StreamingMp4Writer(
                            dst=active.ep_dir / mp4_name,
                            width=int(img.shape[1]),
                            height=int(img.shape[0]),
                            fps=self.cfg.control_hz,
                        )
                        active.cam_writers[ckey] = writer_obj
                    writer_obj.write(img)

            active.last_t_mono = item.t_req_mono
            if ex.state:
                active.last_state = np.asarray(ex.state, dtype=np.float64)

    def _flush_session_locked(self, session_id: int) -> None:
        active = self._active_by_session.pop(session_id, None)
        if active is None:
            return
        try:
            for writer_obj in active.cam_writers.values():
                with contextlib.suppress(Exception):
                    writer_obj.close()
        finally:
            active.cam_writers.clear()

        if not active.steps:
            return

        # Write steps.parquet
        table = pa.Table.from_pylist(active.steps)
        pq.write_table(table, active.ep_dir / "steps.parquet")

        # Write chunks.jsonl (strict RFC 8259 JSON, no raw NaN/Inf)
        if active.chunks:
            lines = [
                json.dumps(sanitize_json_value(c), separators=(",", ":"), allow_nan=False)
                for c in active.chunks
            ]
            (active.ep_dir / "chunks.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

        action_dim = next((len(s["action"]) for s in active.steps if s["action"]), 0)
        state_dim = next((len(s["state"]) for s in active.steps if s["state"]), 0)
        self._manifest_episodes.append(
            {
                "dir": active.ep_rel,
                "task_name": active.prompt or "live_tap",
                "episode_index": active.ep_idx,
                "prompt": active.prompt,
                "num_steps": len(active.steps),
                "fps": self.cfg.control_hz,
                "action_dim": action_dim,
                "state_dim": state_dim,
                "has_chunks": len(active.chunks) > 0,
                "has_latency": True,
                "cameras": active.cam_map,
            }
        )
        self._write_manifest()

    def flush_session(self, session_id: int) -> None:
        with self._lock:
            self._flush_session_locked(session_id)

    def flush_episode(self) -> None:
        """Flush all active session episodes cleanly (thread-safe across shutdown races)."""
        with self._lock:
            for sid in list(self._active_by_session.keys()):
                self._flush_session_locked(sid)

    def _write_manifest(self) -> None:
        manifest = {
            "schema_version": "1.0",
            "producer": "vlarux-tap",
            "codec": self.codec.name,
            "control_hz": self.cfg.control_hz,
            "fps": self.cfg.control_hz,
            "episodes": sorted(self._manifest_episodes, key=lambda e: int(e.get("episode_index", 0))),
        }
        (self.output_dir / "vlarux_manifest.json").write_text(
            json.dumps(sanitize_json_value(manifest), indent=2, allow_nan=False),
            encoding="utf-8",
        )


async def run_tap_proxy(
    cfg: TapProxyConfig,
    stop_event: asyncio.Event | None = None,
    ready_event: asyncio.Event | None = None,
) -> TapSessionStats:
    """Zero-code transparent OpenPI WebSocket tap with strict raw-byte-first <0.5ms forwarding.

    Guarantees verified against Physical-Intelligence/openpi commit 215abfb2:
    1. `compression=None, max_size=None` on both downstream and upstream WS sockets.
    2. HTTP `GET /healthz` returns 200 OK; `Authorization: Api-Key ...` forwarded upstream.
    3. Immediately proxies server-first metadata binary frame BEFORE client sends request #1.
    4. Preserves text frames (server exception traceback + close 1011) verbatim.
    5. Raw unmodified bytes are ALWAYS forwarded (`await dst.send(raw)`) BEFORE non-blocking
       drop-oldest enqueue to background decode/write task so control loop is NEVER stalled!
    """
    codec: ProtocolCodec = get_wire_codec(cfg.codec_name)
    writer = _TraceWriter(cfg, codec)
    queue: asyncio.Queue[_QueuedExchange] = asyncio.Queue(maxsize=cfg.max_queue_size)
    stats = TapSessionStats(proxy_overhead_ms_samples=[])
    session_counter = 0

    closed_sessions_pending: set[int] = set()

    def _enqueue_nonblocking(item: _QueuedExchange) -> None:
        if queue.full():
            try:
                dropped = queue.get_nowait()
                queue.task_done()
                if dropped.is_session_close:
                    closed_sessions_pending.add(dropped.session_id)
                else:
                    stats.exchanges_dropped += 1
            except asyncio.QueueEmpty:
                pass
        try:
            queue.put_nowait(item)
        except asyncio.QueueFull:
            if item.is_session_close:
                closed_sessions_pending.add(item.session_id)
            else:
                stats.exchanges_dropped += 1

    async def _consumer() -> None:
        while True:
            item = await queue.get()
            try:
                await asyncio.to_thread(writer.ingest, item)
                if not item.is_session_close:
                    stats.exchanges_recorded += 1
                while closed_sessions_pending:
                    sid = closed_sessions_pending.pop()
                    await asyncio.to_thread(writer.flush_session, sid)
            except Exception:
                stats.exchanges_dropped += 1
            finally:
                queue.task_done()

    def _process_request(_conn: ServerConnection, request: Request) -> Response | None:
        if request.path == "/healthz":
            return Response(
                HTTPStatus.OK,
                "OK",
                Headers([("Content-Type", "text/plain")]),
                b"OK\n",
            )
        return None

    async def _handler(client_ws: ServerConnection) -> None:
        nonlocal session_counter
        session_counter += 1
        my_session = session_counter
        seq = 0

        extra_headers: dict[str, str] = {}
        if client_ws.request is not None:
            auth = client_ws.request.headers.get("Authorization")
            if auth:
                extra_headers["Authorization"] = auth

        try:
            async with ws_connect(
                cfg.target_uri,
                compression=None,
                max_size=None,
                additional_headers=extra_headers or None,
            ) as upstream_ws:
                # Step 1: Proxy OpenPI's immediate server-first metadata binary frame when codec expects it!
                if codec.server_first_metadata:
                    meta_frame = await upstream_ws.recv()
                    await client_ws.send(meta_frame)

                # Step 2: Raw-byte-first request/response pass-through loop
                while True:
                    try:
                        req_msg = await client_ws.recv()
                    except websockets.exceptions.ConnectionClosed:
                        break

                    t_req = time.perf_counter()
                    await upstream_ws.send(req_msg)
                    t_after_fwd_req = time.perf_counter()

                    try:
                        resp_msg = await upstream_ws.recv()
                    except websockets.exceptions.ConnectionClosed as exc:
                        # Only forward RFC 6455 valid external close codes (or private 3000..4999)
                        # and truncate close reason by UTF-8 byte length (<= 123 bytes per RFC 6455 §5.5)
                        raw_code = exc.rcvd.code if exc.rcvd is not None else 1011
                        safe_code = (
                            raw_code
                            if (raw_code in _ALLOWED_CLOSE_CODES or 3000 <= raw_code <= 4999)
                            else 1011
                        )
                        raw_reason = exc.rcvd.reason if exc.rcvd is not None else ""
                        reason = raw_reason.encode("utf-8")[:123].decode("utf-8", errors="ignore")
                        with contextlib.suppress(websockets.exceptions.ConnectionClosed):
                            await client_ws.close(code=safe_code, reason=reason)
                        break

                    t_resp = time.perf_counter()
                    # FORWARD RAW UNMODIFIED BYTES IMMEDIATELY (preserving binary vs text traceback!)
                    await client_ws.send(resp_msg)
                    t_after_fwd_resp = time.perf_counter()

                    overhead_ms = ((t_after_fwd_req - t_req) + (t_after_fwd_resp - t_resp)) * 1000.0
                    if stats.proxy_overhead_ms_samples is not None:
                        stats.proxy_overhead_ms_samples.append(overhead_ms)

                    if isinstance(resp_msg, str):
                        stats.error_frames_forwarded += 1
                        continue

                    stats.exchanges_forwarded += 1
                    if isinstance(req_msg, bytes) and isinstance(resp_msg, bytes):
                        seq += 1
                        _enqueue_nonblocking(
                            _QueuedExchange(
                                session_id=my_session,
                                seq_in_session=seq,
                                t_req_mono=t_req,
                                t_resp_mono=t_resp,
                                req_raw=req_msg,
                                resp_raw=resp_msg,
                                rtt_ms=(t_resp - t_req) * 1000.0,
                            )
                        )
        finally:
            if seq > 0:
                _enqueue_nonblocking(
                    _QueuedExchange(
                        session_id=my_session,
                        seq_in_session=seq + 1,
                        t_req_mono=time.perf_counter(),
                        t_resp_mono=time.perf_counter(),
                        req_raw=b"",
                        resp_raw=b"",
                        rtt_ms=0.0,
                        is_session_close=True,
                    )
                )

    consumer_task = asyncio.create_task(_consumer())
    try:
        async with ws_serve(
            _handler,
            cfg.listen_host,
            cfg.listen_port,
            compression=None,
            max_size=None,
            process_request=_process_request,
        ):
            if ready_event is not None:
                ready_event.set()
            if stop_event is not None:
                await stop_event.wait()
            else:
                await asyncio.Future()
    finally:
        if not consumer_task.done():
            with contextlib.suppress(TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(queue.join(), timeout=15.0)
        consumer_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await consumer_task
        writer.flush_episode()
        stats.episodes_saved = len(writer._manifest_episodes)
    return stats
