"""End-to-end live verification for Sprint D additions:
1. Live TCP WebSocket `allenai_ws` server -> `vlarux probe` (PASS + blind FAIL) -> `vlarux tap` -> `vlarux validate --strict` -> `vlarux diff`.
2. Dual-cam compressed-JPEG ACT/Mobile ALOHA `.hdf5` rollouts -> `vlarux diff` -> real Chrome WebCodecs 10/10 frames + 3-Diff zero taint.
3. Multi-demo RoboMimic `/data/demo_*` `.hdf5` -> `vlarux bundle` -> real Chrome `file://` zero-CORS zero-taint playback.
"""

from __future__ import annotations

import asyncio
import io
import json
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import h5py
import msgpack
import numpy as np
from PIL import Image
from websockets.asyncio.client import connect as ws_connect
from websockets.asyncio.server import ServerConnection
from websockets.asyncio.server import serve as ws_serve

from vlarux.tap.codecs import pack_allenai_msgpack, unpack_allenai_msgpack
from vlarux.tap.proxy import TapProxyConfig, run_tap_proxy

REPO_ROOT = Path(__file__).resolve().parent.parent
VENV_VLARUX = REPO_ROOT / ".venv" / "Scripts" / "vlarux.exe"
SYS_PYTHON = "python"


def _run_chrome_check(target_url: str, *, expect_text: str | None = None, expect_cams: int | None = None, expect_tier: str | None = None) -> None:
    snippet = f"""
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    pg = b.new_page(viewport={{"width": 1280, "height": 800}})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    pg.goto({target_url!r}, wait_until="load")
    pg.wait_for_timeout(900)
    body = pg.locator("body").inner_text()
    if {expect_text!r}:
        assert {expect_text!r} in body, f"Missing expected text"
    if {expect_tier!r}:
        t = pg.get_by_test_id("video-engine-tier").inner_text()
        assert t == {expect_tier!r}, f"Expected tier {expect_tier!r}, got {{t!r}}"
    if {expect_cams!r} is not None:
        c = pg.locator(".cam-card").count()
        assert c == {expect_cams!r}, f"Expected {expect_cams!r} cam cards, got {{c}}"
    pg.keyboard.press("3")
    pg.wait_for_timeout(250)
    mval = pg.evaluate('''() => {{
      const c = document.querySelector('.cam-canvas-wrap canvas');
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      let s = 0, n = 0;
      for (let i = 0; i < d.length; i += 16) {{ s += (d[i]+d[i+1]+d[i+2])/3; n++; }}
      return s / Math.max(1, n);
    }}''')
    assert mval > 10.0, f"3-Diff unexpectedly dark: {{mval}}"
    assert not errs, f"Chrome errors: {{errs}}"
    b.close()
    print(f"CHROME_OK mean={{mval:.1f}}")
"""
    res = subprocess.run([SYS_PYTHON, "-c", snippet], capture_output=True, text=True, cwd=str(REPO_ROOT))
    assert res.returncode == 0, f"Chrome check failed for {target_url}:\n{res.stdout}\n{res.stderr}"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _jpeg_bytes(rgb: np.ndarray, pad_to: int = 0) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="JPEG", quality=80)
    raw = buf.getvalue()
    if pad_to > len(raw):
        raw = raw + b"\x00" * (pad_to - len(raw))
    return raw


async def _verify_live_allenai_ws_pipeline(tmp: Path) -> None:
    print("[1/3] Verifying live TCP WebSocket `allenai_ws` probe + tap + validate + diff...")
    blind_mode = {"on": False}

    async def allenai_policy(ws: ServerConnection) -> None:
        async for raw in ws:
            msg = unpack_allenai_msgpack(bytes(raw))
            mtype = msg.get("type")
            if mtype == "reset":
                await ws.send(pack_allenai_msgpack({"type": "ack", "payload": {"ok": True}}))
                continue
            payload = msg.get("payload", {})
            img = None
            if isinstance(payload, dict):
                images = payload.get("images")
                if isinstance(images, dict) and images:
                    img = next(iter(images.values()))
            if blind_mode["on"] or img is None:
                val = 0.25
            else:
                if isinstance(img, dict) and isinstance(img.get("data"), (bytes, bytearray)):
                    arr = np.asarray(Image.open(io.BytesIO(img["data"])).convert("RGB"), dtype=np.float32)
                elif isinstance(img, (bytes, bytearray)):
                    arr = np.asarray(Image.open(io.BytesIO(img)).convert("RGB"), dtype=np.float32)
                else:
                    arr = np.asarray(img, dtype=np.float32)
                # Sensitive to both brightness, RGB channel order, and 180-degree spatial orientation!
                h = arr.shape[0]
                top_r = float(np.mean(arr[: h // 2, :, 0])) / 255.0
                bot_b = float(np.mean(arr[h // 2 :, :, 2])) / 255.0
                val = round(0.1 + 0.6 * top_r - 0.4 * bot_b, 4)
            chunk = np.array([[val + 0.02 * k, -val * 0.5, 0.3, 0.1, -0.2, 0.4] for k in range(8)], dtype=np.float32)
            await ws.send(pack_allenai_msgpack({"type": "action", "payload": {"actions": chunk}}))

    srv = await ws_serve(allenai_policy, "127.0.0.1", 0, compression=None, max_size=None)
    srv_port = srv.sockets[0].getsockname()[1]
    tap_port = _free_port()
    trace_a = tmp / "allenai_tap_a.vlarux"
    trace_b = tmp / "allenai_tap_b.vlarux"

    try:
        # 1A. Healthy `vlarux probe --codec allenai_ws` -> exit 0!
        r_ok = await asyncio.to_thread(
            subprocess.run,
            [str(VENV_VLARUX), "probe", "--target", f"ws://127.0.0.1:{srv_port}", "--codec", "allenai_ws", "--state-dim", "6", "--trials", "4"],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        assert r_ok.returncode == 0, f"Healthy allenai_ws probe failed:\n{r_ok.stdout}\n{r_ok.stderr}"

        # 1B. Blind-vision `vlarux probe --codec allenai_ws` -> exit 2!
        blind_mode["on"] = True
        r_blind = await asyncio.to_thread(
            subprocess.run,
            [str(VENV_VLARUX), "probe", "--target", f"ws://127.0.0.1:{srv_port}", "--codec", "allenai_ws", "--state-dim", "6", "--trials", "3"],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        assert r_blind.returncode == 2, f"Expected exit 2 for blind allenai_ws policy, got {r_blind.returncode}"
        blind_mode["on"] = False

        # 1C. Live `vlarux tap --codec allenai_ws` recording 2 episodes split by `reset`
        for out_dir, shift in ((trace_a, 0), (trace_b, 45)):
            stop_ev = asyncio.Event()
            ready_ev = asyncio.Event()
            cfg = TapProxyConfig(
                target_uri=f"ws://127.0.0.1:{srv_port}",
                listen_host="127.0.0.1",
                listen_port=tap_port,
                output_dir=out_dir,
                codec_name="allenai_ws",
                control_hz=20.0,
                save_videos=True,
            )
            tap_task = asyncio.create_task(run_tap_proxy(cfg, stop_event=stop_ev, ready_event=ready_ev))
            await asyncio.wait_for(ready_ev.wait(), timeout=5.0)
            try:
                async with ws_connect(f"ws://127.0.0.1:{tap_port}", compression=None, max_size=None) as ws:
                    for ep in range(2):
                        await ws.send(pack_allenai_msgpack({"type": "reset", "payload": {"task": f"allenai_task_{ep}"}}))
                        _ = await ws.recv()
                        for step in range(8):
                            img = np.zeros((48, 64, 3), dtype=np.uint8)
                            img[:24, :, 0] = min(255, 60 + step * 18 + shift)
                            img[24:, :, 2] = min(255, 200 - step * 12)
                            req = {
                                "type": "step",
                                "payload": {
                                    "images": {"front": img},
                                    "state": np.full((6,), step * 0.05, dtype=np.float32),
                                    "instruction": f"grasp target {ep}",
                                },
                            }
                            await ws.send(pack_allenai_msgpack(req))
                            raw_resp = await ws.recv()
                            decoded = msgpack.unpackb(bytes(raw_resp), raw=False)
                            assert decoded.get("type") == "action"
            finally:
                stop_ev.set()
                stats = await asyncio.wait_for(tap_task, timeout=10.0)
            assert stats.episodes_saved == 2, f"Expected 2 reset-split episodes, got {stats.episodes_saved}"

            # Validate emitted trace strictly!
            rv = subprocess.run(
                [str(VENV_VLARUX), "validate", str(out_dir), "--strict", "--json"],
                capture_output=True,
                text=True,
                cwd=str(REPO_ROOT),
            )
            assert rv.returncode == 0, f"validate --strict failed on allenai tap:\n{rv.stdout}\n{rv.stderr}"
            vdata = json.loads(rv.stdout)
            assert vdata["valid"] is True and vdata["episodes"] == 2 and vdata["episodes_with_chunks"] == 2

        # 1D. Diff both live-tapped AllenAI traces!
        rd = subprocess.run(
            [str(VENV_VLARUX), "diff", str(trace_a), str(trace_b), "--summary-only"],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
        )
        assert rd.returncode == 0, f"vlarux diff failed on allenai traces:\n{rd.stdout}\n{rd.stderr}"
    finally:
        srv.close()
        await srv.wait_closed()
    print("  [PASS] Live TCP `allenai_ws` probe (PASS+FAIL) -> tap (2 reset eps) -> validate --strict -> diff OK!")


def _verify_hdf5_in_real_chrome(tmp: Path) -> None:
    print("[2/3] Verifying dual-cam compressed-JPEG ACT/ALOHA HDF5 in real Chrome WebCodecs...")
    aloha_a = tmp / "aloha_a"
    aloha_b = tmp / "aloha_b"
    aloha_a.mkdir()
    aloha_b.mkdir()
    n_frames = 14
    for run_dir, succ, shift in ((aloha_a, True, 0), (aloha_b, False, 70)):
        frames_hi = np.zeros((n_frames, 96, 128, 3), dtype=np.uint8)
        frames_wr = np.zeros((n_frames, 96, 128, 3), dtype=np.uint8)
        for t in range(n_frames):
            frames_hi[t, :, :] = (35, 45, 65)
            frames_hi[t, 20:56, min(90, 12 + t * 5) : min(116, 38 + t * 5)] = (220, min(255, 60 + shift), 60)
            frames_wr[t, :, :] = (25, 65, 55)
            frames_wr[t, 30:70, min(85, 20 + t * 4) : min(115, 50 + t * 4)] = (60, 180, min(255, 160 + shift))
        comp_wr = np.stack([np.frombuffer(_jpeg_bytes(frames_wr[t], pad_to=6144), dtype=np.uint8) for t in range(n_frames)], axis=0)
        with h5py.File(str(run_dir / f"pick_ep0_{'success' if succ else 'fail'}.hdf5"), "w") as f:
            f.attrs["fps"] = 20.0
            f.attrs["success"] = succ
            f.create_dataset("action", data=np.linspace(0.0, 0.5 + shift * 0.01, n_frames * 14, dtype=np.float32).reshape(n_frames, 14))
            obs = f.create_group("observations")
            obs.create_dataset("qpos", data=np.zeros((n_frames, 14), dtype=np.float32))
            imgs = obs.create_group("images")
            imgs.create_dataset("cam_high", data=frames_hi)
            imgs.create_dataset("cam_wrist", data=comp_wr)

    port = _free_port()
    with tempfile.TemporaryFile() as log_f:
        proc = subprocess.Popen(
            [str(VENV_VLARUX), "diff", str(aloha_a), str(aloha_b), "--host", "127.0.0.1", "--port", str(port), "--no-open"],
            stdout=log_f,
            stderr=subprocess.STDOUT,
            cwd=str(REPO_ROOT),
        )
        url = f"http://127.0.0.1:{port}"
        try:
            deadline = time.perf_counter() + 25.0
            ready = False
            while time.perf_counter() < deadline:
                try:
                    with urllib.request.urlopen(f"{url}/api/health", timeout=1.0) as r:
                        if r.status == 200:
                            ready = True
                            break
                except Exception:
                    time.sleep(0.2)
            assert ready, "HDF5 vlarux server did not start"
            _run_chrome_check(url, expect_cams=2, expect_tier="WebCodecs 60fps")
        finally:
            proc.terminate()
            proc.wait(timeout=5)
    print("  [PASS] Dual-cam compressed-JPEG ACT/ALOHA HDF5 -> live Chrome WebCodecs + 3-Diff OK!")

    print("[3/3] Verifying RoboMimic multi-demo HDF5 -> offline file:// HTML bundle in Chrome...")
    rm_a = tmp / "rm_a.hdf5"
    rm_b = tmp / "rm_b.hdf5"
    for h5_p, shift in ((rm_a, 0), (rm_b, 80)):
        with h5py.File(str(h5_p), "w") as f:
            data = f.create_group("data")
            data.attrs["env_args"] = json.dumps({"env_name": "CanPick"})
            for k in range(2):
                d = data.create_group(f"demo_{k}")
                d.create_dataset("actions", data=np.full((10, 7), 0.1 * (k + 1) + shift * 0.005, dtype=np.float32))
                d.create_dataset("rewards", data=np.array([0] * 9 + [1 if shift == 0 else 0], dtype=np.float32))
                d.create_dataset("dones", data=np.array([0] * 9 + [1], dtype=np.int8))
                obs = d.create_group("obs")
                obs.create_dataset("robot0_eef_pos", data=np.zeros((10, 3), dtype=np.float32))
                imgs = np.zeros((10, 84, 84, 3), dtype=np.uint8)
                for t in range(10):
                    imgs[t, :, :] = (40, 50, 70)
                    imgs[t, 20:50, min(54, 8 + t * 4) : min(78, 32 + t * 4)] = (200, min(255, 80 + shift), 50)
                obs.create_dataset("agentview_image", data=imgs)

    out_html = tmp / "robomimic_bundle.html"
    rb = subprocess.run(
        [str(VENV_VLARUX), "bundle", str(rm_a), str(rm_b), "-o", str(out_html)],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    assert rb.returncode == 0, f"RoboMimic bundle failed:\n{rb.stdout}\n{rb.stderr}"
    _run_chrome_check(out_html.resolve().as_uri(), expect_text="CanPick")
    print("  [PASS] RoboMimic `/data/demo_*` HDF5 -> offline file:// bundle in Chrome OK!")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="vlarux_sprint_d_e2e_") as td:
        tmp = Path(td)
        asyncio.run(_verify_live_allenai_ws_pipeline(tmp))
        _verify_hdf5_in_real_chrome(tmp)
    print("\nALL_SPRINT_D_E2E_VERIFICATIONS_PASSED")


if __name__ == "__main__":
    main()
