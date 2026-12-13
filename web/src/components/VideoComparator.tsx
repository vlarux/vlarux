import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Camera, Check, Columns2, Layers, Link2, SplitSquareHorizontal } from "lucide-react";
import { getBaseApiUrl, getEmbeddedVideoB64, triggerBlobDownload } from "../api";
import type { CameraSource, CompareMode, EpisodePairSummary, VideoEngineTier } from "../types";
import type { LeasedFrame, VideoFrameSource, VideoPool } from "../video/VideoEngine";

interface Props {
  pair: EpisodePairSummary;
  runALabel: string;
  runBLabel: string;
  frameIndex: number;
  offsetB: number;
  compareMode: CompareMode;
  selectedCamera: string;
  videoPool: VideoPool;
  onCompareModeChange: (mode: CompareMode) => void;
  onSelectCamera: (cam: string) => void;
  onOffsetBChange: (delta: number) => void;
  onResetOffsetB: () => void;
  linkStatus: "idle" | "copied" | "failed";
  onCopyFrameLink: () => void;
}

interface MatchedCamera {
  cameraKey: string;
  camA: CameraSource | null;
  camB: CameraSource | null;
}

function drawDiffHeatmap(
  ctx: CanvasRenderingContext2D,
  w: number,
  h: number,
  bmpA: ImageBitmap | null,
  bmpB: ImageBitmap | null,
  scratchA: HTMLCanvasElement,
  scratchB: HTMLCanvasElement,
  outCacheRef: React.MutableRefObject<ImageData | null>,
): void {
  if (!bmpA || !bmpB) {
    ctx.fillStyle = "#080b10";
    ctx.fillRect(0, 0, w, h);
    if (bmpA) ctx.drawImage(bmpA, 0, 0, w, h);
    if (bmpB) ctx.drawImage(bmpB, 0, 0, w, h);
    return;
  }
  const dw = Math.min(320, w);
  const dh = Math.max(1, Math.round((dw * h) / Math.max(w, 1)));
  // Guard backing-store reassignment so offscreen canvases are NOT reallocated at 60fps
  if (scratchA.width !== dw || scratchA.height !== dh) {
    scratchA.width = dw;
    scratchA.height = dh;
    outCacheRef.current = null;
  }
  if (scratchB.width !== dw || scratchB.height !== dh) {
    scratchB.width = dw;
    scratchB.height = dh;
  }
  const ctxA = scratchA.getContext("2d", { willReadFrequently: true });
  const ctxB = scratchB.getContext("2d", { willReadFrequently: true });
  if (!ctxA || !ctxB) return;

  ctxA.drawImage(bmpA, 0, 0, dw, dh);
  ctxB.drawImage(bmpB, 0, 0, dw, dh);
  const imgA = ctxA.getImageData(0, 0, dw, dh);
  const imgB = ctxB.getImageData(0, 0, dw, dh);
  let out = outCacheRef.current;
  if (!out || out.width !== dw || out.height !== dh) {
    out = ctxA.createImageData(dw, dh);
    outCacheRef.current = out;
  }
  const dA = imgA.data;
  const dB = imgB.data;
  const dO = out.data;

  for (let i = 0; i < dA.length; i += 4) {
    const diff =
      (Math.abs(dA[i] - dB[i]) + Math.abs(dA[i + 1] - dB[i + 1]) + Math.abs(dA[i + 2] - dB[i + 2])) /
      3;
    const amp = Math.min(255, diff * 3.5);
    const luma = (dA[i] * 0.299 + dA[i + 1] * 0.587 + dA[i + 2] * 0.114) * 0.35;
    dO[i] = Math.min(255, luma + amp * 1.15);
    dO[i + 1] = Math.min(255, luma + (amp > 90 ? (amp - 90) * 1.1 : amp * 0.2));
    dO[i + 2] = Math.min(255, luma + (amp < 40 ? amp * 0.4 : 20));
    dO[i + 3] = 255;
  }
  ctxA.putImageData(out, 0, 0);
  ctx.imageSmoothingEnabled = true;
  ctx.drawImage(scratchA, 0, 0, w, h);
}

const CameraComparatorCanvas: React.FC<{
  matched: MatchedCamera;
  runALabel: string;
  runBLabel: string;
  frameIndex: number;
  offsetB: number;
  compareMode: CompareMode;
  videoPool: VideoPool;
  onTierDetected: (tier: VideoEngineTier) => void;
  registerCanvas: (key: string, el: HTMLCanvasElement | null) => void;
}> = ({
  matched,
  runALabel,
  runBLabel,
  frameIndex,
  offsetB,
  compareMode,
  videoPool,
  onTierDetected,
  registerCanvas,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const scratchARef = useRef<HTMLCanvasElement | null>(null);
  const scratchBRef = useRef<HTMLCanvasElement | null>(null);
  const diffImgCacheRef = useRef<ImageData | null>(null);
  const [wipePos, setWipePos] = useState(0.5);
  const [decodeError, setDecodeError] = useState<string | null>(null);
  const draggingRef = useRef(false);
  const renderSeqRef = useRef(0);
  const leasedRef = useRef<{
    a: LeasedFrame | null;
    b: LeasedFrame | null;
    idxA: number;
    idxB: number;
  }>({ a: null, b: null, idxA: 0, idxB: 0 });
  const [frameRev, setFrameRev] = useState(0);

  const srcA: VideoFrameSource | null = useMemo(() => {
    if (!matched.camA?.proxy_video_id) return null;
    const vid = matched.camA.proxy_video_id;
    return videoPool.getSource({
      videoId: vid,
      fps: matched.camA.fps,
      frameCount: matched.camA.frame_count,
      baseApiUrl: getBaseApiUrl(),
      embeddedB64: getEmbeddedVideoB64(vid),
    });
  }, [matched.camA, videoPool]);

  const srcB: VideoFrameSource | null = useMemo(() => {
    if (!matched.camB?.proxy_video_id) return null;
    const vid = matched.camB.proxy_video_id;
    return videoPool.getSource({
      videoId: vid,
      fps: matched.camB.fps,
      frameCount: matched.camB.frame_count,
      baseApiUrl: getBaseApiUrl(),
      embeddedB64: getEmbeddedVideoB64(vid),
    });
  }, [matched.camB, videoPool]);

  useEffect(() => {
    registerCanvas(matched.cameraKey, canvasRef.current);
    return () => registerCanvas(matched.cameraKey, null);
  }, [matched.cameraKey, registerCanvas]);

  // Release any held ImageBitmap leases on unmount
  useEffect(() => {
    return () => {
      leasedRef.current.a?.release();
      leasedRef.current.b?.release();
      leasedRef.current = { a: null, b: null, idxA: 0, idxB: 0 };
    };
  }, []);

  // Synchronous Canvas2D render from currently leased frames (instant on wipe drag or mode switch!)
  const drawCurrentFrames = useCallback((): boolean => {
    const canvas = canvasRef.current;
    if (!canvas) return true;
    const { a: leaseA, b: leaseB, idxA, idxB } = leasedRef.current;
    const bmpA = leaseA?.bmp ?? null;
    const bmpB = leaseB?.bmp ?? null;

    if ((bmpA && bmpA.width === 0) || (bmpB && bmpB.width === 0)) {
      return false;
    }

    const baseW = bmpA?.width ?? bmpB?.width ?? matched.camA?.width ?? matched.camB?.width ?? 640;
    const baseH = bmpA?.height ?? bmpB?.height ?? matched.camA?.height ?? matched.camB?.height ?? 480;
    const targetW = compareMode === "side_by_side" ? baseW * 2 : baseW;
    const targetH = baseH;
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW;
      canvas.height = targetH;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return true;

    try {
      ctx.fillStyle = "#05070b";
      ctx.fillRect(0, 0, targetW, targetH);

      if (compareMode === "side_by_side") {
        const drawMissingHalf = (x0: number, sideName: string) => {
          ctx.fillStyle = "#0b1019";
          ctx.fillRect(x0, 0, baseW, baseH);
          ctx.save();
          ctx.fillStyle = "#64748b";
          ctx.font = "600 12px Consolas, monospace";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(`Not recorded in ${sideName}`, x0 + baseW / 2, baseH / 2);
          ctx.restore();
        };
        if (bmpA) ctx.drawImage(bmpA, 0, 0, baseW, baseH);
        else if (!matched.camA) drawMissingHalf(0, "Run A");
        if (bmpB) ctx.drawImage(bmpB, baseW, 0, baseW, baseH);
        else if (!matched.camB) drawMissingHalf(baseW, "Run B");
        ctx.fillStyle = "rgba(148,163,184,0.45)";
        ctx.fillRect(baseW - 1, 0, 2, baseH);

        const drawStamp = (x: number, color: string, txt: string) => {
          ctx.font = "600 13px Consolas, monospace";
          const tw = ctx.measureText(txt).width + 14;
          ctx.fillStyle = "rgba(11,14,20,0.78)";
          ctx.fillRect(x, 8, tw, 22);
          ctx.fillStyle = color;
          ctx.fillRect(x, 8, 3, 22);
          ctx.fillStyle = "#e6edf7";
          ctx.fillText(txt, x + 8, 23);
        };
        drawStamp(8, "#14b8a6", matched.camA ? `A: ${runALabel} · f${idxA}` : `A: ${runALabel} · missing`);
        drawStamp(baseW + 8, "#f59e0b", matched.camB ? `B: ${runBLabel} · f${idxB}` : `B: ${runBLabel} · missing`);
      } else if (compareMode === "wipe") {
        const splitX = Math.round(targetW * wipePos);
        if (bmpB) ctx.drawImage(bmpB, 0, 0, targetW, targetH);
        if (bmpA) {
          ctx.save();
          ctx.beginPath();
          ctx.rect(0, 0, splitX, targetH);
          ctx.clip();
          ctx.drawImage(bmpA, 0, 0, targetW, targetH);
          ctx.restore();
        }
      } else {
        if (!scratchARef.current) scratchARef.current = document.createElement("canvas");
        if (!scratchBRef.current) scratchBRef.current = document.createElement("canvas");
        drawDiffHeatmap(
          ctx,
          targetW,
          targetH,
          bmpA,
          bmpB,
          scratchARef.current,
          scratchBRef.current,
          diffImgCacheRef,
        );
      }
      return true;
    } catch {
      return false;
    }
  }, [compareMode, wipePos, runALabel, runBLabel, matched.camA, matched.camB]);

  // Effect 1: Async frame fetch (only runs when frame/source changes, NOT on wipePos or compareMode!)
  useEffect(() => {
    const seq = ++renderSeqRef.current;
    const ac = new AbortController();
    const idxA = Math.max(0, frameIndex + (matched.camA?.frame_offset ?? 0));
    const idxB = Math.max(0, frameIndex + offsetB + (matched.camB?.frame_offset ?? 0));

    const fetchWithRetry = async (attempt: number): Promise<void> => {
      try {
        const [resA, resB] = await Promise.allSettled([
          srcA ? srcA.getFrame(idxA, ac.signal) : Promise.resolve(null),
          srcB ? srcB.getFrame(idxB, ac.signal) : Promise.resolve(null),
        ]);
        const leaseA = resA.status === "fulfilled" ? resA.value : null;
        const leaseB = resB.status === "fulfilled" ? resB.value : null;

        if (resA.status === "rejected" || resB.status === "rejected") {
          // Unconditionally release any fulfilled lease so GPU ImageBitmaps never leak
          leaseA?.release();
          leaseB?.release();
          throw resA.status === "rejected" ? resA.reason : (resB as PromiseRejectedResult).reason;
        }

        if (seq !== renderSeqRef.current || ac.signal.aborted) {
          leaseA?.release();
          leaseB?.release();
          return;
        }
        // Swap leases safely: release previous frames only after installing new ones
        const prevA = leasedRef.current.a;
        const prevB = leasedRef.current.b;
        leasedRef.current = { a: leaseA, b: leaseB, idxA, idxB };
        prevA?.release();
        prevB?.release();

        if (srcA) onTierDetected(srcA.activeTier);
        else if (srcB) onTierDetected(srcB.activeTier);

        setDecodeError(null);
        setFrameRev((r) => r + 1);
      } catch (err) {
        if (seq !== renderSeqRef.current || ac.signal.aborted) return;
        if (attempt === 0) {
          await fetchWithRetry(1);
          return;
        }
        setDecodeError(
          err instanceof Error
            ? err.message
            : "Video playback failed across WebCodecs and HTML5 Video tiers.",
        );
      }
    };

    void fetchWithRetry(0);
    return () => {
      // Abort in-flight decode work and invalidate stale async completions on unmount/change
      ac.abort();
      renderSeqRef.current++;
    };
  }, [srcA, srcB, frameIndex, offsetB, matched.camA?.frame_offset, matched.camB?.frame_offset, onTierDetected]);

  // Effect 2: Synchronous Canvas2D repaint when frameRev, compareMode, wipePos, or labels update
  useEffect(() => {
    const ok = drawCurrentFrames();
    if (!ok) {
      // One-shot automatic retry if a bitmap was unexpectedly detached
      const seq = ++renderSeqRef.current;
      const ac = new AbortController();
      const { idxA, idxB } = leasedRef.current;
      void Promise.allSettled([
        srcA ? srcA.getFrame(idxA, ac.signal) : Promise.resolve(null),
        srcB ? srcB.getFrame(idxB, ac.signal) : Promise.resolve(null),
      ]).then(([resA, resB]) => {
        const la = resA.status === "fulfilled" ? resA.value : null;
        const lb = resB.status === "fulfilled" ? resB.value : null;
        if (
          resA.status === "rejected" ||
          resB.status === "rejected" ||
          seq !== renderSeqRef.current ||
          ac.signal.aborted
        ) {
          la?.release();
          lb?.release();
          return;
        }
        const pa = leasedRef.current.a;
        const pb = leasedRef.current.b;
        leasedRef.current = { a: la, b: lb, idxA, idxB };
        pa?.release();
        pb?.release();
        drawCurrentFrames();
      });
      return () => {
        ac.abort();
      };
    }
    return undefined;
  }, [frameRev, drawCurrentFrames, srcA, srcB]);

  const updateWipeFromPointer = (clientX: number, el: HTMLDivElement) => {
    const rect = el.getBoundingClientRect();
    const ratio = Math.max(0.05, Math.min(0.95, (clientX - rect.left) / Math.max(rect.width, 1)));
    setWipePos(ratio);
  };

  const baseCamW = matched.camA?.width || matched.camB?.width || 320;
  const baseCamH = matched.camA?.height || matched.camB?.height || 240;
  const stageAspectNum =
    compareMode === "side_by_side" ? (baseCamW * 2) / Math.max(1, baseCamH) : baseCamW / Math.max(1, baseCamH);

  return (
    <div className="cam-card">
      <div className="cam-card-header mono">
        <span>cam: {matched.cameraKey}</span>
        <span>
          {matched.camA ? `${matched.camA.width}×${matched.camA.height}` : ""}
          {compareMode === "diff"
            ? " · |A − B| ×3.5"
            : compareMode === "wipe"
              ? ` · Wipe ${Math.round(wipePos * 100)}%`
              : ""}
        </span>
      </div>
      <div className="cam-canvas-stage">
        <div
          className="cam-canvas-wrap"
          style={
            {
              "--cam-aspect": stageAspectNum,
              cursor: compareMode === "wipe" ? "ew-resize" : "default",
              touchAction: compareMode === "wipe" ? "none" : "auto",
            } as React.CSSProperties
          }
          onPointerDown={(e) => {
            if (compareMode !== "wipe") return;
            draggingRef.current = true;
            e.currentTarget.setPointerCapture(e.pointerId);
            updateWipeFromPointer(e.clientX, e.currentTarget);
          }}
          onPointerMove={(e) => {
            if (compareMode !== "wipe" || !draggingRef.current) return;
            updateWipeFromPointer(e.clientX, e.currentTarget);
          }}
          onPointerUp={() => {
            draggingRef.current = false;
          }}
          onPointerCancel={() => {
            draggingRef.current = false;
          }}
          onLostPointerCapture={() => {
            draggingRef.current = false;
          }}
        >
          <canvas ref={canvasRef} />
          {compareMode === "wipe" && (
            <div
              className="wipe-handle"
              style={{ left: `${wipePos * 100}%` }}
              role="slider"
              tabIndex={0}
              aria-label={`Wipe split position for ${matched.cameraKey}`}
              aria-valuemin={5}
              aria-valuemax={95}
              aria-valuenow={Math.round(wipePos * 100)}
              onKeyDown={(e) => {
                if (e.key === "ArrowLeft") {
                  e.preventDefault();
                  e.stopPropagation();
                  setWipePos((p) => Math.max(0.05, Number((p - 0.05).toFixed(2))));
                } else if (e.key === "ArrowRight") {
                  e.preventDefault();
                  e.stopPropagation();
                  setWipePos((p) => Math.min(0.95, Number((p + 0.05).toFixed(2))));
                } else if (e.key === "Home") {
                  e.preventDefault();
                  e.stopPropagation();
                  setWipePos(0.05);
                } else if (e.key === "End") {
                  e.preventDefault();
                  e.stopPropagation();
                  setWipePos(0.95);
                }
              }}
            >
              <div className="wipe-knob mono">⇄</div>
            </div>
          )}
        </div>
        {decodeError && (
          <div
            className="mono"
            style={{
              position: "absolute",
              inset: 0,
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              justifyContent: "center",
              gap: 6,
              padding: 16,
              textAlign: "center",
              background: "rgba(5, 7, 11, 0.88)",
              color: "var(--coral)",
              fontSize: 11,
            }}
          >
            <AlertTriangle size={18} />
            <strong>Video decode unavailable in this browser</strong>
            <span style={{ color: "var(--text-secondary)", maxWidth: 340 }}>
              {decodeError}. Open via `vlarux diff` for server-side PyAV WebP fallback or use Chrome/Edge/Safari with H.264 support.
            </span>
          </div>
        )}
      </div>
    </div>
  );
};

export const VideoComparator: React.FC<Props> = ({
  pair,
  runALabel,
  runBLabel,
  frameIndex,
  offsetB,
  compareMode,
  selectedCamera,
  videoPool,
  onCompareModeChange,
  onSelectCamera,
  onOffsetBChange,
  onResetOffsetB,
  linkStatus,
  onCopyFrameLink,
}) => {
  const [activeTier, setActiveTier] = useState<VideoEngineTier>("webcodecs");
  const canvasRegistry = useRef<Map<string, HTMLCanvasElement>>(new Map());

  const registerCanvas = useCallback((key: string, el: HTMLCanvasElement | null) => {
    if (el) canvasRegistry.current.set(key, el);
    else canvasRegistry.current.delete(key);
  }, []);

  const matchedCameras = useMemo<MatchedCamera[]>(() => {
    const camsA = pair.episode_a?.cameras ?? [];
    const camsB = pair.episode_b?.cameras ?? [];
    if (camsA.length === 1 && camsB.length === 1) {
      const k =
        camsA[0].camera_key === camsB[0].camera_key
          ? camsA[0].camera_key
          : `${camsA[0].camera_key} vs ${camsB[0].camera_key}`;
      return [{ cameraKey: k, camA: camsA[0], camB: camsB[0] }];
    }
    const keys: string[] = [];
    for (const c of [...camsA, ...camsB]) {
      if (!keys.includes(c.camera_key)) keys.push(c.camera_key);
    }
    if (keys.length === 0) return [];
    return keys.map((k) => ({
      cameraKey: k,
      camA: camsA.find((c) => c.camera_key === k) ?? null,
      camB: camsB.find((c) => c.camera_key === k) ?? null,
    }));
  }, [pair]);

  const visibleCameras = useMemo(() => {
    if (selectedCamera === "all") return matchedCameras;
    const hit = matchedCameras.filter((m) => m.cameraKey === selectedCamera);
    return hit.length ? hit : matchedCameras;
  }, [matchedCameras, selectedCamera]);

  const handleBookmarkFailure = () => {
    const firstCanvas = canvasRegistry.current.values().next().value as HTMLCanvasElement | undefined;
    if (firstCanvas) {
      firstCanvas.toBlob(
        (blob) => {
          if (blob) {
            triggerBlobDownload(
              blob,
              `vlarux_ep${pair.episode_index}_f${frameIndex}.jpg`,
              "image/jpeg",
            );
          }
        },
        "image/jpeg",
        0.92,
      );
    }
    const meta = {
      pair_id: pair.pair_id,
      task_name: pair.task_name,
      episode_index: pair.episode_index,
      seed: pair.seed,
      category: pair.category,
      frame_index: frameIndex,
      timestamp_s: Number((frameIndex / Math.max(pair.fps, 1)).toFixed(4)),
      offset_b_frames: offsetB,
      first_divergence_frame: pair.first_divergence_frame,
      alerts: pair.alerts,
    };
    triggerBlobDownload(
      JSON.stringify(meta, null, 2),
      `vlarux_ep${pair.episode_index}_f${frameIndex}.json`,
      "application/json",
    );
  };

  return (
    <section className="video-stage" aria-label="Synchronized Visual Comparator">
      <div className="stage-toolbar">
        <div className="toolbar-group">
          <div className="segmented" role="group" aria-label="Compare mode">
            <button
              type="button"
              className={compareMode === "side_by_side" ? "active" : ""}
              aria-pressed={compareMode === "side_by_side"}
              onClick={() => onCompareModeChange("side_by_side")}
              title="Side-by-Side [1]"
            >
              <Columns2 size={12} style={{ verticalAlign: "-2px", marginRight: 4 }} />
              1 Side-by-Side
            </button>
            <button
              type="button"
              className={compareMode === "wipe" ? "active" : ""}
              aria-pressed={compareMode === "wipe"}
              onClick={() => onCompareModeChange("wipe")}
              title="Wipe Slider [2]"
            >
              <SplitSquareHorizontal size={12} style={{ verticalAlign: "-2px", marginRight: 4 }} />
              2 Wipe
            </button>
            <button
              type="button"
              className={compareMode === "diff" ? "active" : ""}
              aria-pressed={compareMode === "diff"}
              onClick={() => onCompareModeChange("diff")}
              title="Pixel-Diff Heatmap [3]"
            >
              <Layers size={12} style={{ verticalAlign: "-2px", marginRight: 4 }} />
              3 Diff
            </button>
          </div>

          {matchedCameras.length > 1 && (
            <div className="segmented" role="group" aria-label="Camera filter">
              <button
                type="button"
                className={selectedCamera === "all" ? "active" : ""}
                aria-pressed={selectedCamera === "all"}
                onClick={() => onSelectCamera("all")}
              >
                All Cams ({matchedCameras.length})
              </button>
              {matchedCameras.map((m) => (
                <button
                  key={m.cameraKey}
                  type="button"
                  className={selectedCamera === m.cameraKey ? "active" : ""}
                  aria-pressed={selectedCamera === m.cameraKey}
                  onClick={() => onSelectCamera(m.cameraKey)}
                >
                  {m.cameraKey}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="toolbar-group">
          <span
            className="mono"
            style={{ fontSize: 11, color: "var(--text-secondary)" }}
            title="Manual Run B frame offset for unaligned real-robot trials (Shift+[ / Shift+])"
          >
            B Offset:
          </span>
          <button type="button" className="btn mono" onClick={() => onOffsetBChange(-1)} title="Shift+[">
            −1f
          </button>
          <button
            type="button"
            className={`btn mono${offsetB !== 0 ? " active" : ""}`}
            onClick={onResetOffsetB}
            title="Click to reset Run B offset"
          >
            {offsetB >= 0 ? `+${offsetB}f` : `${offsetB}f`}
          </button>
          <button type="button" className="btn mono" onClick={() => onOffsetBChange(1)} title="Shift+]">
            +1f
          </button>

          <button
            type="button"
            className="btn"
            onClick={handleBookmarkFailure}
            title="Export current frame composite JPEG + forensic JSON snapshot"
          >
            <Camera size={12} />
            Bookmark
          </button>

          <button
            type="button"
            className={`btn btn-link${linkStatus === "copied" ? " active" : ""}`}
            onClick={onCopyFrameLink}
            title="Copy shareable URL deep-link to exact episode, frame, mode & camera [L]"
          >
            {linkStatus === "copied" ? <Check size={12} /> : <Link2 size={12} />}
            {linkStatus === "copied" ? "Copied" : linkStatus === "failed" ? "Copy failed" : "Link"}
          </button>

          <span
            className="mono"
            style={{
              fontSize: 10,
              padding: "2px 6px",
              borderRadius: 4,
              background: "var(--bg-elevated)",
              border: "1px solid var(--border-subtle)",
              color: activeTier === "webcodecs" ? "var(--run-a)" : "var(--run-b)",
            }}
            data-testid="video-engine-tier"
          >
            {activeTier === "webcodecs"
              ? "WebCodecs 60fps"
              : activeTier === "video_blob"
                ? "Blob+rVFC"
                : "PyAV WebP"}
          </span>
        </div>
      </div>

      {visibleCameras.length > 0 ? (
        <div className={`video-grid ${visibleCameras.length >= 2 ? "cols-2" : "cols-1"}`}>
          {visibleCameras.map((mc) => (
            <CameraComparatorCanvas
              key={`${pair.pair_id}:${mc.cameraKey}`}
              matched={mc}
              runALabel={runALabel}
              runBLabel={runBLabel}
              frameIndex={frameIndex}
              offsetB={offsetB}
              compareMode={compareMode}
              videoPool={videoPool}
              onTierDetected={setActiveTier}
              registerCanvas={registerCanvas}
            />
          ))}
        </div>
      ) : (
        <div style={{ padding: 24, textAlign: "center", color: "var(--text-muted)", fontSize: 12 }}>
          Telemetry-only episode (no video files recorded for this pair). Waveforms &amp; forensic pins below remain active.
        </div>
      )}
    </section>
  );
};
