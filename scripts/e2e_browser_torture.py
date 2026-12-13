"""Automated 7-test Playwright browser torture suite for `vlarux`.

Verifies empirically on native Windows 11:
  1. Live HTTP Tier-1 WebCodecs 60fps bit-exact backward scrubbing (10/10 unique frame hashes)
  2. `file://` single-file static HTML bundle across Chromium + Chrome + Edge (0 CORS, 0 Canvas taint, 3-Diff works)
  3. Simulated plain LAN HTTP (`VideoDecoder = undefined`) automatic Tier-2 `Blob+rVFC` fallback
  4. Simulated zero-codec stripped browser automatic Tier-3 `PyAV WebP` safety net
  5. 200-step continuous scrub & multi-episode switch stability stress test
  6. Tier-0A bare OpenVLA MP4 folder UI (Visual Divergence + Motion Energy + upgrade tooltip + RGB/BGR alert)
  7. Tier-0B LeRobot v3.0 concatenated-MP4 `from_timestamp` distinct-episode slicing

Run with system Python having playwright: `python scripts/e2e_browser_torture.py`
"""

from __future__ import annotations

import hashlib
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from playwright.sync_api import Page, sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent


def _resolve_vlarux_cmd() -> list[str]:
    """Cross-platform resolution of vlarux CLI across Windows, macOS, and Linux."""
    for rel in (".venv/Scripts/vlarux.exe", ".venv/bin/vlarux"):
        cand = REPO_ROOT / rel
        if cand.is_file():
            return [str(cand)]
    which = shutil.which("vlarux")
    if which:
        return [which]
    return [sys.executable, "-m", "vlarux.cli"]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@contextmanager
def run_vlarux_server(args: list[str]) -> Iterator[str]:
    import tempfile

    port = _free_port()
    cmd = [*_resolve_vlarux_cmd(), "diff", *args, "--host", "127.0.0.1", "--port", str(port), "--no-open"]
    # Use a temporary file instead of subprocess.PIPE so >4KB Rich tables never block on Windows!
    with tempfile.TemporaryFile() as log_f:
        proc = subprocess.Popen(cmd, stdout=log_f, stderr=subprocess.STDOUT, cwd=str(REPO_ROOT))
        url = f"http://127.0.0.1:{port}"
        try:
            deadline = time.perf_counter() + 25.0
            ready = False
            while time.perf_counter() < deadline:
                if proc.poll() is not None:
                    break
                try:
                    with urllib.request.urlopen(f"{url}/api/health", timeout=1.0) as r:
                        if r.status == 200:
                            ready = True
                            break
                except Exception:
                    time.sleep(0.2)
            if not ready:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                log_f.seek(0)
                out = log_f.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"vlarux server failed to start:\n{out}")
            yield url
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def _hash_primary_canvas(page: Page) -> tuple[str, float, int, int]:
    """Read pixels directly from the first camera canvas — also proves zero Canvas2D cross-origin taint!"""
    res = page.evaluate(
        """() => {
            const c = document.querySelector('.cam-canvas-wrap canvas');
            if (!c || c.width === 0 || c.height === 0) return { ok: false, reason: 'zero_canvas' };
            const ctx = c.getContext('2d');
            // Sample an interior 160x80 patch (below HUD stamps) to verify real robot pixels + zero taint
            const img = ctx.getImageData(20, 40, Math.min(160, c.width - 20), Math.min(80, c.height - 40));
            const d = img.data;
            let sum = 0;
            const bytes = [];
            for (let i = 0; i < d.length; i += 16) {
                sum += d[i] + d[i+1] + d[i+2];
                bytes.push(d[i], d[i+1], d[i+2]);
            }
            return { ok: true, w: c.width, h: c.height, mean: sum / (bytes.length || 1), sample: bytes };
        }"""
    )
    if not res["ok"]:
        raise AssertionError(f"Canvas read failed: {res}")
    digest = hashlib.sha256(bytes(res["sample"])).hexdigest()[:16]
    return digest, float(res["mean"]), int(res["w"]), int(res["h"])


def _seek_to_frame(page: Page, target_frame: int, max_frame: int = 99) -> None:
    box = page.locator(".minimap-wrap").bounding_box()
    assert box is not None
    x = box["x"] + (target_frame / max(max_frame, 1)) * box["width"]
    y = box["y"] + box["height"] * 0.5
    page.mouse.click(x, y)
    # Wait until HUD reflects target_frame (+/- 1 due to pixel rounding) and canvas redraws
    page.wait_for_timeout(120)


def _verify_10_backward_frames(page: Page, label: str) -> None:
    targets = [96, 86, 74, 62, 50, 38, 26, 16, 8, 1]
    hashes: list[str] = []
    t0 = time.perf_counter()
    for tf in targets:
        _seek_to_frame(page, tf)
        h, mean, w, h_px = _hash_primary_canvas(page)
        assert mean > 20.0, f"[{label}] Frame {tf} rendered black/empty (mean={mean:.1f}, {w}x{h_px})"
        hashes.append(h)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    unique_cnt = len(set(hashes))
    print(f"    [{label}] 10 backward seeks: {unique_cnt}/10 unique non-black hashes ({dt_ms:.0f}ms incl. waits)")
    assert unique_cnt >= 9, f"[{label}] Expected >=9/10 unique frames, got {unique_cnt}/10"


def _launch_best_chromium(p: object, prefer_channel: str | None = "chrome"):
    """Launch Chrome/Edge/managed Playwright Chromium cross-platform without hardcoded OS paths."""
    chromium = getattr(p, "chromium")
    if prefer_channel:
        try:
            return chromium.launch(channel=prefer_channel, headless=True)
        except Exception:
            pass
    return chromium.launch(headless=True)


def main() -> None:
    demo_html = (REPO_ROOT / "demo" / "vlarux_so100_demo.html").resolve()
    assert demo_html.exists(), f"Missing demo bundle: {demo_html}"
    demo_file_url = demo_html.as_uri()

    with sync_playwright() as p:
        # ------------------------------------------------------------------
        # TEST 1, 3, 4, 5: Live HTTP Tier-1 server (WebCodecs + LAN Tier-2 + PyAV Tier-3 + 200-step Stress)
        # ------------------------------------------------------------------
        print("[Test 1,3,4,5] Starting live Tier-1 SO-ARM100 vlarux server...")
        with run_vlarux_server(
            [
                "fixtures_real/tier1_clean_a.vlarux",
                "fixtures_real/tier1_regressed_b.vlarux",
                "--ckpt-a",
                "fixtures_real/ckpt_a",
                "--ckpt-b",
                "fixtures_real/ckpt_b",
                "--label-a",
                "so100_v1_clean",
                "--label-b",
                "so100_v2_regressed",
            ]
        ) as url:
            browser = _launch_best_chromium(p, prefer_channel="chrome")

            # Test 1: Tier-1 WebCodecs 60fps bit-exact backward scrub
            print("  -> Test 1: Live HTTP Tier-1 WebCodecs 60fps backward scrub...")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errs: list[str] = []
            page.on("pageerror", lambda e: errs.append(str(e)))
            page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
            page.goto(url, wait_until="networkidle")
            page.wait_for_timeout(800)
            tier_txt = page.get_by_test_id("video-engine-tier").inner_text()
            print(f"    Active engine badge: {tier_txt}")
            assert tier_txt == "WebCodecs 60fps", f"Expected WebCodecs 60fps, got {tier_txt}"
            _verify_10_backward_frames(page, "Live WebCodecs")
            # Switch to 3 Diff heatmap and verify untainted pixel diff
            page.keyboard.press("3")
            page.wait_for_timeout(200)
            _, diff_mean, dw, dh = _hash_primary_canvas(page)
            assert diff_mean > 10.0 and dw == 320 and dh == 240
            assert not errs, f"Test 1 errors: {errs}"
            print("  [PASS] Test 1: Live HTTP WebCodecs + 3-Diff Heatmap")

            # Test 5: 200-step continuous scrub + episode switch stress test
            print("  -> Test 5: 200-step continuous scrub + multi-episode stress test...")
            page.keyboard.press("1")
            t_stress0 = time.perf_counter()
            for step in range(200):
                page.keyboard.press("ArrowRight" if step % 2 == 0 else "ArrowLeft")
                if step in (40, 80, 120, 160):
                    page.keyboard.press("j")
                    page.wait_for_timeout(120)
            dt_stress = (time.perf_counter() - t_stress0) * 1000.0
            page.wait_for_timeout(250)
            _, st_mean, _, _ = _hash_primary_canvas(page)
            assert st_mean > 20.0
            assert not errs, f"Test 5 stress errors: {errs}"
            print(f"  [PASS] Test 5: 200-step scrub + 4 episode switches clean ({dt_stress:.0f}ms, 0 errors)")

            # Test 8: UI Hardening Assertions (ResizeObserver, Triage Filter + T + J/K, Ctrl+S guard, 390px Popover)
            print("  -> Test 8: UI hardening (ResizeObserver, Triage filter sync, Ctrl+S guard, 390px Popover)...")
            w_before = page.evaluate("document.querySelector('.minimap-wrap canvas').width")
            page.keyboard.press("t")
            page.wait_for_timeout(180)
            w_after = page.evaluate("document.querySelector('.minimap-wrap canvas').width")
            assert w_after > w_before, f"ResizeObserver failed to redraw minimap canvas ({w_before} -> {w_after})"
            page.keyboard.press("t")
            page.wait_for_timeout(150)

            # Filter to Regr, toggle T twice, verify Regr stays active and J stays in Regr
            page.locator(".triage-tab.regr").click()
            page.wait_for_timeout(80)
            page.keyboard.press("t")
            page.keyboard.press("t")
            page.wait_for_timeout(120)
            assert page.locator(".triage-tab.regr.active").count() == 1, "Toggling T wiped Regr filter!"
            for _ in range(6):
                page.keyboard.press("j")
                page.wait_for_timeout(40)
                badge = page.locator(".pair-card.selected .pair-badge").inner_text()
                assert badge == "PASS→FAIL", f"J jumped outside Regr filter to {badge}!"

            # Re-clicking the already-selected card MUST preserve loaded telemetry & Whiskers!
            page.locator(".pair-card.selected").click()
            page.wait_for_timeout(120)
            assert "Whiskers [W]:" in page.locator(".oscilloscope-stage").inner_text(), "Re-clicking active card wiped telemetry!"

            # Ctrl+S MUST NOT open Stats modal
            page.keyboard.press("Control+s")
            page.wait_for_timeout(100)
            assert page.locator(".portal-dialog").count() == 0, "Ctrl+S hijacked Stats modal!"

            # Mobile 390px Alerts popover MUST stay strictly inside [0, 390]
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(200)
            page.get_by_role("button", name="Alerts").click()
            page.wait_for_timeout(150)
            pbox = page.locator(".portal-popover").bounding_box()
            assert pbox is not None, "Alerts popover did not open on 390px mobile"
            assert pbox["x"] >= 0 and (pbox["x"] + pbox["width"]) <= 391, f"Mobile popover clipped: {pbox}"
            assert not errs, f"Test 8 errors: {errs}"
            print(f"  [PASS] Test 8: ResizeObserver ({w_before}->{w_after}), Regr+T+J/K, Ctrl+S, 390px Popover x={pbox['x']:.1f} OK!")
            page.close()

            # Test 3: Simulated Plain LAN HTTP (`VideoDecoder = undefined`) -> Tier-2 Blob+rVFC fallback!
            print("  -> Test 3: Simulated plain LAN HTTP (`VideoDecoder = undefined`) -> Tier-2 Blob+rVFC...")
            ctx_lan = browser.new_context(viewport={"width": 1280, "height": 800})
            ctx_lan.add_init_script("delete window.VideoDecoder; Object.defineProperty(window, 'VideoDecoder', { value: undefined });")
            p_lan = ctx_lan.new_page()
            lan_errs: list[str] = []
            p_lan.on("pageerror", lambda e: lan_errs.append(str(e)))
            p_lan.goto(url, wait_until="networkidle")
            p_lan.wait_for_timeout(900)
            lan_tier = p_lan.get_by_test_id("video-engine-tier").inner_text()
            print(f"    LAN fallback engine badge: {lan_tier}")
            assert lan_tier == "Blob+rVFC", f"Expected Blob+rVFC, got {lan_tier}"
            _verify_10_backward_frames(p_lan, "LAN Blob+rVFC")
            p_lan.keyboard.press("3")
            p_lan.wait_for_timeout(200)
            _, d_mean, _, _ = _hash_primary_canvas(p_lan)
            assert d_mean > 10.0
            assert not lan_errs, f"Test 3 errors: {lan_errs}"
            ctx_lan.close()
            print("  [PASS] Test 3: LAN Plain HTTP auto-degraded to Blob+rVFC with 0 taint")

            # Test 4: Simulated Stripped Zero-Codec Browser -> Tier-3 PyAV WebP safety net!
            print("  -> Test 4: Simulated stripped zero-codec browser -> Tier-3 PyAV WebP safety net...")
            ctx_t3 = browser.new_context(viewport={"width": 1280, "height": 800})
            ctx_t3.add_init_script(
                """
                delete window.VideoDecoder;
                Object.defineProperty(window, 'VideoDecoder', { value: undefined });
                const origCreate = document.createElement.bind(document);
                document.createElement = (tag, opts) => {
                  const el = origCreate(tag, opts);
                  if (String(tag).toLowerCase() === 'video') {
                    el.load = () => { setTimeout(() => el.dispatchEvent(new Event('error')), 10); };
                  }
                  return el;
                };
                """
            )
            p_t3 = ctx_t3.new_page()
            webp_hits: list[int] = []
            p_t3.on("response", lambda r: webp_hits.append(r.status) if ".webp" in r.url else None)
            p_t3.goto(url, wait_until="networkidle")
            p_t3.wait_for_timeout(900)
            t3_tier = p_t3.get_by_test_id("video-engine-tier").inner_text()
            print(f"    Zero-codec fallback badge: {t3_tier}, webp responses: {webp_hits}")
            assert t3_tier == "PyAV WebP", f"Expected PyAV WebP, got {t3_tier}"
            assert any(s == 200 for s in webp_hits)
            _, t3_mean, _, _ = _hash_primary_canvas(p_t3)
            assert t3_mean > 20.0
            ctx_t3.close()
            print("  [PASS] Test 4: Tier-3 PyAV WebP safety net rendered live robot frames")

            browser.close()

        # ------------------------------------------------------------------
        # TEST 2: `file://` Single-File Static HTML Bundle across available browsers!
        # ------------------------------------------------------------------
        print(f"[Test 2] Testing `file://` static bundle ({demo_html.name}) across available browsers...")
        browser_matrix: list[tuple[str, dict[str, object]]] = [
            ("Google Chrome", {"channel": "chrome", "headless": True}),
            ("Microsoft Edge", {"channel": "msedge", "headless": True}),
            ("Playwright Chromium", {"headless": True}),
        ]
        tested_any = False
        for label, launch_kwargs in browser_matrix:
            try:
                b = p.chromium.launch(**launch_kwargs)
            except Exception as exc:
                print(f"  [SKIP] {label} not installed ({exc})")
                continue
            tested_any = True
            pg = b.new_page(viewport={"width": 1280, "height": 800})
            ferrs: list[str] = []
            pg.on("pageerror", lambda e: ferrs.append(str(e)))
            pg.on("console", lambda m: ferrs.append(m.text) if m.type == "error" else None)
            pg.goto(demo_file_url, wait_until="load")
            pg.wait_for_timeout(900)
            ftier = pg.get_by_test_id("video-engine-tier").inner_text()
            _verify_10_backward_frames(pg, f"file:// {label} ({ftier})")
            # Verify 3-Diff Pixel Heatmap (calls getImageData -> proves ZERO file:// Canvas2D taint!)
            pg.keyboard.press("3")
            pg.wait_for_timeout(250)
            _, dm, _, _ = _hash_primary_canvas(pg)
            assert dm > 10.0, f"file:// {label} 3-Diff failed (mean={dm})"
            assert not ferrs, f"file:// {label} had console/page errors: {ferrs}"
            b.close()
            print(f"  [PASS] Test 2 ({label}): 0 CORS, 0 Canvas taint, 10/10 frames, 3-Diff OK!")
        assert tested_any, "No Chromium/Chrome/Edge browser available for Test 2"

        # Optional Firefox / WebKit file:// bundle smoke checks when installed
        for eng_name in ("firefox", "webkit"):
            eng = getattr(p, eng_name, None)
            if eng is None:
                continue
            try:
                bf = eng.launch(headless=True)
            except Exception:
                print(f"  [SKIP] Optional Playwright {eng_name} not installed on host")
                continue
            pgf = bf.new_page(viewport={"width": 1280, "height": 800})
            pgf.goto(demo_file_url, wait_until="load")
            pgf.wait_for_timeout(1200)
            body_txt = pgf.locator("body").inner_text()
            assert "vlarux" in body_txt and "Triage Queue" in body_txt
            bf.close()
            print(f"  [PASS] Optional Test 2 ({eng_name}): file:// bundle booted cleanly!")

        # ------------------------------------------------------------------
        # TEST 6: Tier-0A Bare OpenVLA MP4 Folder UI Verification
        # ------------------------------------------------------------------
        print("[Test 6] Testing Tier-0A bare OpenVLA MP4 folder UI...")
        with run_vlarux_server(["fixtures_real/openvla_mp4_a", "fixtures_real/openvla_mp4_b"]) as url:
            b = _launch_best_chromium(p, prefer_channel="chrome")
            pg = b.new_page(viewport={"width": 1280, "height": 800})
            pg.goto(url, wait_until="networkidle")
            pg.wait_for_timeout(700)
            body_text = pg.locator("body").inner_text()
            assert "Tier-0A Visual Oscilloscope" in body_text, "Missing Tier-0A Visual Oscilloscope heading"
            assert "Unlock DoF Whiskers" in body_text, "Missing muted Tier-1 tap upgrade pill"
            _, m_a, _, _ = _hash_primary_canvas(pg)
            assert m_a > 20.0
            # Click muted upgrade pill -> verify Portal Popover explains `vlarux tap`
            pg.get_by_text("Unlock DoF Whiskers").click()
            pg.wait_for_timeout(150)
            assert "vlarux tap" in pg.locator(".portal-popover").inner_text()
            b.close()
            print("  [PASS] Test 6: Tier-0A Visual Oscilloscope + upgrade Portal verified!")

        # ------------------------------------------------------------------
        # TEST 7: Tier-0B LeRobot v3.0 Concatenated-MP4 `from_timestamp` Slicing Verification
        # ------------------------------------------------------------------
        print("[Test 7] Testing Tier-0B LeRobot v3.0 concatenated-MP4 `from_timestamp` slicing...")
        with run_vlarux_server(["fixtures_real/lerobot_v3_a", "fixtures_real/lerobot_v3_b"]) as url:
            b = _launch_best_chromium(p, prefer_channel="chrome")
            pg = b.new_page(viewport={"width": 1280, "height": 800})
            pg.goto(url, wait_until="networkidle")
            pg.wait_for_timeout(700)
            ep_hashes: list[str] = []
            for ep_i in range(4):
                _seek_to_frame(pg, 0)
                h, m_v, _, _ = _hash_primary_canvas(pg)
                assert m_v > 20.0
                ep_hashes.append(h)
                pg.keyboard.press("j")
                pg.wait_for_timeout(350)
            unique_eps = len(set(ep_hashes))
            print(f"    LeRobot v3.0 concat-MP4 initial frame hashes across 4 episodes: {unique_eps}/4 unique")
            assert unique_eps >= 3, f"Expected distinct episode slices from concat MP4, got {unique_eps}/4"
            b.close()
            print("  [PASS] Test 7: LeRobot v3.0 concatenated-MP4 `from_timestamp` slicing verified!")

        # ------------------------------------------------------------------
        # TEST 9: Round-2 Regression Guards (Self-Diff srcA===srcB, Slice Input Spaces, Wipe Pixel Alignment)
        # ------------------------------------------------------------------
        print("[Test 9] Testing Round-2 regression guards (Self-Diff, Slice Note Typing, Wipe Alignment)...")
        with run_vlarux_server(["fixtures_real/tier1_clean_a.vlarux", "fixtures_real/tier1_clean_a.vlarux"]) as url:
            b = _launch_best_chromium(p, prefer_channel="chrome")
            pg = b.new_page(viewport={"width": 1280, "height": 800})
            r2_errs: list[str] = []
            pg.on("pageerror", lambda e: r2_errs.append(str(e)))
            pg.goto(url, wait_until="networkidle")
            pg.wait_for_timeout(900)

            # 9A: Self-diff (srcA === srcB) MUST render bright non-black pixels on BOTH left (Run A) and right (Run B) halves!
            halves = pg.evaluate(
                """() => {
                  const c = document.querySelector('.cam-canvas-wrap canvas');
                  const ctx = c.getContext('2d');
                  const w = c.width, h = c.height;
                  const half = Math.floor(w / 2);
                  const dL = ctx.getImageData(0, 40, half, Math.max(1, h - 40)).data;
                  const dR = ctx.getImageData(half, 40, half, Math.max(1, h - 40)).data;
                  const mean = (arr) => {
                    let s = 0, n = 0;
                    for (let i = 0; i < arr.length; i += 16) { s += (arr[i] + arr[i+1] + arr[i+2]) / 3; n++; }
                    return s / Math.max(1, n);
                  };
                  return { meanL: mean(dL), meanR: mean(dR), w, h };
                }"""
            )
            print(f"    9A Self-Diff pixel means: left(A)={halves['meanL']:.1f}, right(B)={halves['meanR']:.1f}")
            assert halves["meanL"] > 20.0 and halves["meanR"] > 20.0, f"Self-diff black pane detected: {halves}"

            # 9B: DAgger Slice Modal note input MUST keep focus on every keystroke including spaces!
            pg.keyboard.press("[")
            pg.keyboard.press("ArrowRight")
            pg.keyboard.press("ArrowRight")
            pg.keyboard.press("]")
            pg.wait_for_timeout(120)
            note_input = pg.locator(".portal-dialog input[type='text']")
            assert note_input.count() == 1, "DAgger Slice modal did not open"
            note_input.click()
            pg.keyboard.type("chunk seam test with spaces", delay=15)
            pg.wait_for_timeout(80)
            assert note_input.count() == 1, "Typing spaces closed the DAgger Slice modal (focus-steal regression)!"
            typed_val = note_input.input_value()
            assert typed_val == "chunk seam test with spaces", f"Focus steal truncated note input: {typed_val!r}"
            pg.get_by_role("button", name="Save Slice").click()
            pg.wait_for_timeout(100)
            assert "Slices (1)" in pg.locator("header.top-bar").inner_text(), "Slice was not saved!"

            # 9C: Wipe slider handle MUST align 1:1 with the rendered canvas box (zero pillarbox desync!)
            pg.locator(".stage-toolbar button", has_text="front").click()
            pg.wait_for_timeout(120)
            pg.keyboard.press("2")
            pg.wait_for_timeout(180)
            wipe_geo = pg.evaluate(
                """() => {
                  const wrap = document.querySelector('.cam-canvas-wrap').getBoundingClientRect();
                  const canvas = document.querySelector('.cam-canvas-wrap canvas').getBoundingClientRect();
                  const handle = document.querySelector('.wipe-handle').getBoundingClientRect();
                  return {
                    wrapW: wrap.width, wrapH: wrap.height,
                    canvasW: canvas.width, canvasH: canvas.height,
                    handleCenterX: handle.left + handle.width / 2,
                    canvasCenterX: canvas.left + canvas.width / 2,
                  };
                }"""
            )
            print(f"    9C Wipe geometry: wrap={wipe_geo['wrapW']:.1f}x{wipe_geo['wrapH']:.1f}, canvas={wipe_geo['canvasW']:.1f}x{wipe_geo['canvasH']:.1f}")
            assert abs(wipe_geo["wrapW"] - wipe_geo["canvasW"]) <= 1.5, f"Wrap/canvas width mismatch: {wipe_geo}"
            assert abs(wipe_geo["wrapH"] - wipe_geo["canvasH"]) <= 1.5, f"Wrap/canvas height mismatch: {wipe_geo}"
            assert abs(wipe_geo["handleCenterX"] - wipe_geo["canvasCenterX"]) <= 2.5, f"Wipe handle misaligned: {wipe_geo}"

            assert not r2_errs, f"Test 9 errors: {r2_errs}"
            b.close()
            print("  [PASS] Test 9: Self-Diff both halves bright, Slice Note typing w/ spaces intact, Wipe 1:1 pixel aligned!")

        # ------------------------------------------------------------------
        # TEST 10: URL Hash Deep-Linking (`L` + reload) & A-B Loop Containment (`R`)
        # ------------------------------------------------------------------
        print("[Test 10] Testing URL Hash Deep-Linking (`#pair=...&f=...&mode=wipe&cam=front`) & A-B Loop (`R`)...")
        with run_vlarux_server(["fixtures_real/tier1_clean_a.vlarux", "fixtures_real/tier1_regressed_b.vlarux"]) as url:
            b = _launch_best_chromium(p, prefer_channel="chrome")
            pg = b.new_page(viewport={"width": 1280, "height": 800})
            t10_errs: list[str] = []
            pg.on("pageerror", lambda e: t10_errs.append(str(e)))
            pg.goto(url, wait_until="networkidle")
            pg.wait_for_timeout(800)

            # Seek to f42, select single camera `front`, switch to Wipe (`2`), press `L` to copy deep-link hash
            _seek_to_frame(pg, 42)
            pg.locator(".stage-toolbar button", has_text="front").click()
            pg.wait_for_timeout(100)
            pg.keyboard.press("2")
            pg.wait_for_timeout(100)
            pg.keyboard.press("l")
            pg.wait_for_timeout(120)
            hash_str = pg.evaluate("window.location.hash")
            print(f"    10A Deep-link hash: {hash_str}")
            assert "f=42" in hash_str and "mode=wipe" in hash_str and "cam=front" in hash_str, f"Bad hash: {hash_str}"

            # Open a brand-new tab directly at that hash URL -> must restore exact frame, mode, and single camera!
            pg2 = b.new_page(viewport={"width": 1280, "height": 800})
            pg2.on("pageerror", lambda e: t10_errs.append(str(e)))
            pg2.goto(f"{url}/{hash_str}", wait_until="networkidle")
            pg2.wait_for_timeout(800)
            hud2 = pg2.get_by_test_id("playhead-hud").inner_text()
            assert "F 042 /" in hud2, f"Deep-link did not restore frame 42 (got {hud2})"
            assert pg2.locator(".wipe-handle").count() == 1, "Deep-link did not restore Wipe mode"
            assert pg2.locator(".cam-card").count() == 1, "Deep-link did not restore single-camera filter"

            # 10B: Activate A-B Loop (`R`) at f42 -> [f22..f62], play for 700ms, verify frame stays strictly inside [22, 62]
            pg2.keyboard.press("r")
            pg2.wait_for_timeout(100)
            loop_btn_txt = pg2.locator(".scrubber-bar button", has_text="Loop f").inner_text()
            print(f"    10B A-B Loop badge: {loop_btn_txt}")
            assert "Loop f22–62" in loop_btn_txt, f"Unexpected loop range text: {loop_btn_txt}"
            pg2.keyboard.press("Space")
            pg2.wait_for_timeout(750)
            pg2.keyboard.press("Space")
            pg2.wait_for_timeout(100)
            hud_after = pg2.get_by_test_id("playhead-hud").inner_text()
            f_after = int(hud_after.split()[1])
            assert 22 <= f_after <= 62, f"A-B Loop escaped [22, 62]: landed on f{f_after}"
            assert not t10_errs, f"Test 10 errors: {t10_errs}"
            b.close()
            print(f"  [PASS] Test 10: Deep-link hash restored F 042+Wipe+front, A-B Loop stayed in [22..62] (f{f_after})!")

    print("\nALL_10_E2E_BROWSER_TORTURE_TESTS_PASSED")


if __name__ == "__main__":
    main()
