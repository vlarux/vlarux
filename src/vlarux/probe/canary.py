from __future__ import annotations

import asyncio
import io
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import numpy as np
from PIL import Image, ImageDraw
from websockets.asyncio.client import connect as ws_connect

from vlarux.tap.codecs import (
    get_wire_codec,
    pack_allenai_msgpack,
    pack_openpi_msgpack,
    unpack_allenai_msgpack,
    unpack_openpi_msgpack,
)


@dataclass
class ProbeConfig:
    target_uri: str
    codec_name: str = "openpi_ws"
    image_width: int = 224
    image_height: int = 224
    state_dim: int = 7
    prompt: str = "pick up the red cube"
    deadline_ms: float = 100.0
    latency_trials: int = 10
    timeout_s: float = 15.0
    api_key: str | None = None
    save_preview: Path | None = None


@dataclass
class CanaryCheck:
    check_id: str
    status: Literal["PASS", "WARN", "FAIL"]
    title: str
    detail: str
    metric_value: float | None = None


@dataclass
class ProbeReport:
    target_uri: str
    codec_name: str
    server_metadata: dict[str, Any] = field(default_factory=dict)
    chunk_shape: tuple[int, int] | None = None
    p50_rtt_ms: float = 0.0
    p95_rtt_ms: float = 0.0
    p99_rtt_ms: float = 0.0
    checks: list[CanaryCheck] = field(default_factory=list)
    preview_path: str | None = None

    @property
    def passed(self) -> bool:
        return not any(c.status == "FAIL" for c in self.checks)


def _make_probe_images(h: int, w: int) -> dict[str, np.ndarray]:
    """Deterministic synthetic robotics scene probes: upright red-left/blue-right, BGR swap, 180 flip, black, white, noise."""
    base = np.full((h, w, 3), (210, 215, 220), dtype=np.uint8)
    # Bright red target block on left-bottom, bright blue distractor on right-top, teal pad bottom-right
    base[int(h * 0.50) : int(h * 0.80), int(w * 0.12) : int(w * 0.38)] = (235, 30, 35)
    base[int(h * 0.18) : int(h * 0.44), int(w * 0.62) : int(w * 0.86)] = (30, 55, 235)
    base[int(h * 0.60) : int(h * 0.85), int(w * 0.60) : int(w * 0.88)] = (20, 185, 165)

    rng = np.random.default_rng(12345)
    return {
        "nominal": base,
        "black": np.zeros((h, w, 3), dtype=np.uint8),
        "white": np.full((h, w, 3), 255, dtype=np.uint8),
        "noise": rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8),
        "bgr_swapped": base[..., ::-1].copy(),
        "rot_180": base[::-1, ::-1, :].copy(),
    }


def _save_contact_sheet(images: dict[str, np.ndarray], dst: Path) -> None:
    """Save labeled 2x2 'Model's-Eye-View' contact sheet (Nominal RGB, BGR Swap, 180 Flip, Noise)."""
    tiles = [
        ("nominal", "1. NOMINAL RGB", (20, 184, 166)),
        ("bgr_swapped", "2. BGR SWAP", (245, 158, 11)),
        ("rot_180", "3. 180-DEG FLIP", (129, 140, 248)),
        ("noise", "4. RANDOM NOISE", (244, 63, 94)),
    ]
    h, w = images["nominal"].shape[:2]
    banner_h = 20
    pad = 2
    tile_h = h + banner_h
    canvas = Image.new("RGB", (w * 2 + pad, tile_h * 2 + pad), (15, 23, 42))
    draw = ImageDraw.Draw(canvas)
    coords = [(0, 0), (w + pad, 0), (0, tile_h + pad), (w + pad, tile_h + pad)]
    for (k, title, accent), (x0, y0) in zip(tiles, coords, strict=True):
        draw.rectangle((x0, y0, x0 + w - 1, y0 + banner_h - 1), fill=(17, 22, 33))
        draw.rectangle((x0, y0, x0 + 3, y0 + banner_h - 1), fill=accent)
        draw.text((x0 + 8, y0 + 5), title, fill=(230, 237, 247))
        canvas.paste(Image.fromarray(images[k]), (x0, y0 + banner_h))
    dst.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(dst)


async def run_live_server_probe(cfg: ProbeConfig) -> ProbeReport:
    """Zero-torch 5-second live WebSocket inference contract canary probe.

    Catches the top real-world silent VLA serving failures before wasting GPU-hours:
      1. Vision-tower silent bypass (`openvla#346`: real vs black vs white vs noise identical output)
      2. RGB <-> BGR color-channel sensitivity (`openpi#293`, `GR00T#136`)
      3. 180-degree image flip spatial sensitivity (`lerobot#3830`, `openvla#295`)
      4. Action chunk shape, NaN/Inf, ±1.0 saturation & 2-chunk continuity
      5. p50/p95/p99 RTT latency vs control-loop deadline (`openpi#906`, `GR00T#285`)
    """
    # Validate codec upfront before opening any network connection
    codec = get_wire_codec(cfg.codec_name)
    is_allenai = codec.name == "allenai_ws"

    probes = _make_probe_images(cfg.image_height, cfg.image_width)
    if cfg.save_preview is not None:
        _save_contact_sheet(probes, cfg.save_preview)

    headers = {"Authorization": f"Api-Key {cfg.api_key}"} if cfg.api_key else None
    state_vec = np.zeros((cfg.state_dim,), dtype=np.float32)

    server_meta: dict[str, Any] = {}
    outputs: dict[str, np.ndarray] = {}
    rtts_ms: list[float] = []
    seq = 0

    async def _recv_with_timeout(ws: Any) -> Any:
        try:
            return await asyncio.wait_for(ws.recv(), timeout=cfg.timeout_s)
        except TimeoutError as exc:
            raise TimeoutError(
                f"Timed out after {cfg.timeout_s:.1f}s waiting for policy server response "
                f"(verify `--codec {codec.name}` matches target server)."
            ) from exc

    async def _infer_once(ws: Any, img: np.ndarray, st: np.ndarray) -> tuple[np.ndarray, float]:
        nonlocal seq
        seq += 1
        t0 = time.perf_counter()
        if is_allenai:
            buf = io.BytesIO()
            Image.fromarray(img).save(buf, format="PNG")
            req = {
                "type": "observation",
                "payload": {
                    "prompt": cfg.prompt,
                    "state": st,
                    "images": {"front": {"format": "png", "data": buf.getvalue()}},
                },
                "seq": seq,
                "timestamp": seq * 0.05,
            }
            await ws.send(pack_allenai_msgpack(req))
            raw = await _recv_with_timeout(ws)
            dt = (time.perf_counter() - t0) * 1000.0
            if isinstance(raw, str):
                raise RuntimeError(f"Server returned text error frame: {raw[:300]}")
            resp = unpack_allenai_msgpack(raw)
            raw_payload = resp.get("payload", resp) if isinstance(resp, dict) else {}
            payload = raw_payload if isinstance(raw_payload, dict) else {}
            acts = payload.get("actions") if payload.get("actions") is not None else payload.get("action")
        else:
            req = {
                "observation/image": img,
                "observation/wrist_image": img,
                "observation/state": st,
                "phase": 0.25,
                "prompt": cfg.prompt,
            }
            await ws.send(pack_openpi_msgpack(req))
            raw = await _recv_with_timeout(ws)
            dt = (time.perf_counter() - t0) * 1000.0
            if isinstance(raw, str):
                raise RuntimeError(f"Server returned text error frame: {raw[:300]}")
            resp = unpack_openpi_msgpack(raw)
            acts = resp.get("actions") if isinstance(resp, dict) else None

        if acts is None:
            raise RuntimeError("Policy server response missing 'actions' field.")
        try:
            arr = np.asarray(acts, dtype=np.float64)
        except (TypeError, ValueError) as exc:
            raise RuntimeError(f"Non-numeric action payload from policy server: {exc}") from exc
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        if arr.ndim != 2 or arr.shape[0] == 0 or arr.shape[1] == 0:
            raise RuntimeError(f"Invalid action chunk shape from policy server: {arr.shape}")
        return arr, dt

    async with ws_connect(
        cfg.target_uri,
        compression=None,
        max_size=None,
        open_timeout=cfg.timeout_s,
        additional_headers=headers,
    ) as ws:
        if not is_allenai:
            meta_raw = await _recv_with_timeout(ws)
            if isinstance(meta_raw, bytes):
                m = unpack_openpi_msgpack(meta_raw)
                if isinstance(m, dict):
                    server_meta = m
        else:
            await ws.send(
                pack_allenai_msgpack({"type": "episode_start", "payload": {"task": cfg.prompt}, "seq": 0, "timestamp": 0.0})
            )
            _ = await _recv_with_timeout(ws)

        # Run visual canary probes
        for key in np.random.default_rng(31).permutation(["nominal", "black", "white", "noise", "bgr_swapped", "rot_180"]):
            arr, _ = await _infer_once(ws, probes[key], state_vec)
            outputs[key] = arr

        # Randomized repeats distinguish image response from drift between calls.
        repeats: dict[str, np.ndarray] = {}
        for key in np.random.default_rng(9).permutation(list(outputs)):
            repeats[str(key)], _ = await _infer_once(ws, probes[str(key)], state_vec)

        # Second call with tiny state perturbation for 2-chunk continuity check
        arr_next, _ = await _infer_once(ws, probes["nominal"], state_vec + 0.01)
        outputs["nominal_next"] = arr_next

        # Latency benchmark (measured calls on nominal obs)
        for _ in range(max(3, cfg.latency_trials)):
            _, dt = await _infer_once(ws, probes["nominal"], state_vec)
            rtts_ms.append(dt)

    nom = outputs["nominal"]
    chunk_shape = (int(nom.shape[0]), int(nom.shape[1])) if nom.ndim == 2 else (1, int(nom.size))
    checks: list[CanaryCheck] = []

    # Canary 1: NaN / Inf & Saturation check
    if not np.all(np.isfinite(nom)):
        checks.append(
            CanaryCheck(
                check_id="finite_actions",
                status="FAIL",
                title="Non-Finite (NaN/Inf) Action Output",
                detail="Policy server emitted NaN or Inf values on a valid uint8 observation.",
            )
        )
    else:
        sat_frac = float(np.mean(np.abs(nom) >= 0.995))
        checks.append(
            CanaryCheck(
                check_id="finite_actions",
                status="WARN" if sat_frac >= 0.4 else "PASS",
                title=f"Action Finite & Bounds Check (shape {chunk_shape[0]}×{chunk_shape[1]})",
                detail=f"All values finite; {sat_frac * 100:.1f}% of entries on ±1.0 bounds.",
                metric_value=round(sat_frac, 4),
            )
        )

    vis_sens = d_bgr = d_rot = 0.0
    # Canary 2: Vision-Tower Silent Bypass Canary (`openvla#346`)
    if (
        outputs["black"].shape != nom.shape
        or outputs["white"].shape != nom.shape
        or outputs["noise"].shape != nom.shape
    ):
        checks.append(
            CanaryCheck(
                check_id="vision_bypass",
                status="FAIL",
                title="CRITICAL: Inconsistent Action Chunk Shape Across Vision Probes",
                detail=(
                    f"Nominal shape {nom.shape} differed from black={outputs['black'].shape}, "
                    f"white={outputs['white'].shape}, noise={outputs['noise'].shape}."
                ),
                metric_value=None,
            )
        )
    else:
        d_black = float(np.linalg.norm(nom - outputs["black"]))
        d_white = float(np.linalg.norm(nom - outputs["white"]))
        d_noise = float(np.linalg.norm(nom - outputs["noise"]))
        all_vis_finite = bool(np.isfinite(d_black) and np.isfinite(d_white) and np.isfinite(d_noise))
        vis_sens = max(d_black, d_white, d_noise) if all_vis_finite else float("nan")
        if not all_vis_finite:
            checks.append(
                CanaryCheck(
                    check_id="vision_bypass",
                    status="FAIL",
                    title="CRITICAL: Non-Finite Action Delta Under Vision Perturbation",
                    detail="One or more vision canary probes produced NaN/Inf action tensors.",
                    metric_value=None,
                )
            )
        elif vis_sens < 1e-4:
            checks.append(
                CanaryCheck(
                    check_id="vision_bypass",
                    status="FAIL",
                    title="No measurable response to image probes",
                    detail=(
                        f"Max L2 action change across real vs black/white/noise images is {vis_sens:.2e} (<1e-4). "
                        "Check visual preprocessing and inference with representative observations."
                    ),
                    metric_value=vis_sens,
                )
            )
        else:
            checks.append(
                CanaryCheck(
                    check_id="vision_bypass",
                    status="PASS",
                    title=f"Vision Sensitivity Active (max Δ={vis_sens:.4f})",
                    detail=f"Action L2 delta vs black={d_black:.4f}, white={d_white:.4f}, noise={d_noise:.4f}.",
                    metric_value=round(vis_sens, 5),
                )
            )

    # Canary 3: Color-Channel (RGB <-> BGR) & 180° Orientation Sensitivity
    if outputs["bgr_swapped"].shape != nom.shape or outputs["rot_180"].shape != nom.shape:
        checks.append(
            CanaryCheck(
                check_id="color_orientation_sensitivity",
                status="FAIL",
                title="RGB↔BGR / 180° Flip Probe Returned Inconsistent Chunk Shape",
                detail=(
                    f"Nominal shape {nom.shape} vs bgr={outputs['bgr_swapped'].shape}, "
                    f"rot_180={outputs['rot_180'].shape}."
                ),
                metric_value=None,
            )
        )
    else:
        d_bgr = float(np.linalg.norm(nom - outputs["bgr_swapped"]))
        d_rot = float(np.linalg.norm(nom - outputs["rot_180"]))
        if not (np.isfinite(d_bgr) and np.isfinite(d_rot)):
            checks.append(
                CanaryCheck(
                    check_id="color_orientation_sensitivity",
                    status="FAIL",
                    title="RGB↔BGR / 180° Flip Probe Returned Non-Finite Actions",
                    detail="Color or orientation canary produced NaN/Inf outputs.",
                    metric_value=None,
                )
            )
        else:
            checks.append(
                CanaryCheck(
                    check_id="color_orientation_sensitivity",
                    status="PASS" if (d_bgr > 1e-4 and d_rot > 1e-4) else "WARN",
                    title=f"RGB↔BGR (Δ={d_bgr:.4f}) & 180° Flip (Δ={d_rot:.4f}) Sensitivity",
                    detail=(
                        "Policy responds to both color channels and 180° orientation; "
                        "inspect `--save-preview` contact sheet to confirm upright RGB order."
                        if (d_bgr > 1e-4 and d_rot > 1e-4)
                        else "Very weak color or orientation response — double-check image preprocessing/crop."
                    ),
                    metric_value=round(d_bgr, 5),
                )
            )

    stable = all(np.isfinite(old).all() and old.shape == repeats[key].shape and np.isfinite(repeats[key]).all()
                 for key,old in outputs.items() if key in repeats)
    noise = max(float(np.linalg.norm(outputs[k] - v)) for k,v in repeats.items()) if stable else math.inf
    for check in checks:
        if check.check_id in {"vision_bypass","color_orientation_sensitivity"} and check.status == "PASS":
            response = vis_sens if check.check_id == "vision_bypass" else min(d_bgr, d_rot)
            if not stable or not math.isfinite(noise) or response <= 2 * noise:
                check.status = "FAIL"
                check.title = "Inconclusive image response"
                check.detail = "Identical inputs vary too much. Reset policy state or fix sampling randomness before retrying."

    # Canary 4: 2-Chunk Continuity Check
    if outputs["nominal_next"].shape[1] != nom.shape[1]:
        checks.append(
            CanaryCheck(
                check_id="two_chunk_continuity",
                status="FAIL",
                title="2-Chunk Seam Continuity Failed (Action Dim Mismatch)",
                detail=f"Action dimension changed from {nom.shape[1]} to {outputs['nominal_next'].shape[1]}.",
                metric_value=None,
            )
        )
    else:
        seam_delta = float(np.linalg.norm(outputs["nominal_next"][0] - nom[min(1, len(nom) - 1)]))
        if not np.isfinite(seam_delta):
            checks.append(
                CanaryCheck(
                    check_id="two_chunk_continuity",
                    status="FAIL",
                    title="2-Chunk Seam Continuity Failed (Non-Finite Delta)",
                    detail="Consecutive action chunks contained NaN/Inf entries.",
                    metric_value=None,
                )
            )
        else:
            checks.append(
                CanaryCheck(
                    check_id="two_chunk_continuity",
                    status="WARN" if seam_delta > 0.75 else "PASS",
                    title=f"2-Chunk Seam Continuity (L2 Δ={seam_delta:.4f})",
                    detail="Measured boundary delta across consecutive calls under 0.01 state perturbation.",
                    metric_value=round(seam_delta, 5),
                )
            )

    # Canary 5: Latency Budget Benchmark
    p50 = float(np.percentile(rtts_ms, 50))
    p95 = float(np.percentile(rtts_ms, 95))
    p99 = float(np.percentile(rtts_ms, 99))
    checks.append(
        CanaryCheck(
            check_id="latency_budget",
            status="FAIL" if p95 > cfg.deadline_ms * 1.5 else ("WARN" if p95 > cfg.deadline_ms else "PASS"),
            title=f"Inference Latency p50={p50:.1f}ms · p95={p95:.1f}ms · p99={p99:.1f}ms",
            detail=f"Control deadline budget: {cfg.deadline_ms:.1f}ms across {len(rtts_ms)} measured calls.",
            metric_value=round(p95, 2),
        )
    )

    return ProbeReport(
        target_uri=cfg.target_uri,
        codec_name=cfg.codec_name,
        server_metadata=server_meta,
        chunk_shape=chunk_shape,
        p50_rtt_ms=round(p50, 2),
        p95_rtt_ms=round(p95, 2),
        p99_rtt_ms=round(p99, 2),
        checks=checks,
        preview_path=str(cfg.save_preview) if cfg.save_preview else None,
    )
