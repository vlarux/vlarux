import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Activity, ChevronDown, ChevronUp, Info, Zap } from "lucide-react";
import { useCanvasMetrics } from "../hooks/useCanvasMetrics";
import type {
  ActionChunkRecord,
  DoFRankEntry,
  EpisodePairSummary,
  LatencyPoint,
  PairTelemetryResponse,
  WhiskerMode,
} from "../types";
import { PortalPopover } from "./PortalOverlay";

const EMPTY_MATRIX: number[][] = [];
const EMPTY_CHUNKS: ActionChunkRecord[] = [];
const EMPTY_LATENCIES: LatencyPoint[] = [];

function maxFinite(arr: number[], floor: number): number {
  let hi = floor;
  for (let i = 0; i < arr.length; i++) {
    const v = arr[i];
    if (Number.isFinite(v) && v > hi) hi = v;
  }
  return hi;
}

function fitText(ctx: CanvasRenderingContext2D, text: string, maxWidth: number): string {
  if (maxWidth <= 20) return "";
  if (ctx.measureText(text).width <= maxWidth) return text;
  let end = text.length;
  while (end > 1 && ctx.measureText(text.slice(0, end) + "…").width > maxWidth) {
    end--;
  }
  return text.slice(0, Math.max(1, end)) + "…";
}

interface Props {
  pair: EpisodePairSummary;
  telemetry: PairTelemetryResponse | null;
  frameIndex: number;
  totalFrames: number;
  whiskerMode: WhiskerMode;
  controlDeadlineMs: number;
  theme: "dark" | "light";
  onSeek: (frame: number) => void;
  onCycleWhiskers: () => void;
}

const ChannelWaveCanvas: React.FC<{
  dimIndex: number;
  channelMeta: DoFRankEntry;
  seriesA: number[];
  seriesB: number[];
  chunksA: ActionChunkRecord[];
  chunksB: ActionChunkRecord[];
  whiskerMode: WhiskerMode;
  frameIndex: number;
  totalFrames: number;
  firstDivFrame: number | null;
  theme: "dark" | "light";
  onSeek: (frame: number) => void;
}> = ({
  dimIndex,
  channelMeta,
  seriesA,
  seriesB,
  chunksA,
  chunksB,
  whiskerMode,
  frameIndex,
  totalFrames,
  firstDivFrame,
  theme,
  onSeek,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const metrics = useCanvasMetrics(canvasRef, 94);
  const maxFrame = Math.max(0, totalFrames - 1);
  const safeDenom = Math.max(1, maxFrame);

  // Precompute min/max across A, B, and active chunks for crisp Y scaling (NaN-safe)
  const [yMin, yMax] = useMemo(() => {
    let lo = Infinity;
    let hi = -Infinity;
    for (let i = 0; i < seriesA.length; i++) {
      const v = seriesA[i];
      if (!Number.isFinite(v)) continue;
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
    for (let i = 0; i < seriesB.length; i++) {
      const v = seriesB[i];
      if (!Number.isFinite(v)) continue;
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
    for (const ch of chunksA) {
      for (const row of ch.chunk) {
        const v = row[dimIndex];
        if (v !== undefined && Number.isFinite(v)) {
          if (v < lo) lo = v;
          if (v > hi) hi = v;
        }
      }
    }
    for (const ch of chunksB) {
      for (const row of ch.chunk) {
        const v = row[dimIndex];
        if (v !== undefined && Number.isFinite(v)) {
          if (v < lo) lo = v;
          if (v > hi) hi = v;
        }
      }
    }
    if (!Number.isFinite(lo) || !Number.isFinite(hi)) return [-1, 1];
    const span = Math.max(0.05, hi - lo);
    return [lo - span * 0.12, hi + span * 0.12];
  }, [seriesA, seriesB, chunksA, chunksB, dimIndex]);

  const hoverFrameRef = useRef<number | null>(null);
  const hoverRafRef = useRef<number | null>(null);
  const drawTrackRef = useRef<() => void>(() => {});

  const drawTrack = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const { width: rawW, dpr } = metrics;
    const w = Math.max(200, rawW);
    const h = 94;
    if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(h * dpr);
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const isDark = theme === "dark";
    const padL = 52;
    const padR = 10;
    const padT = 18;
    const padB = 12;
    const plotW = Math.max(20, w - padL - padR);
    const plotH = h - padT - padB;

    ctx.fillStyle = isDark ? "#0e131d" : "#ffffff";
    ctx.fillRect(0, 0, w, h);

    const xOf = (f: number) => padL + (f / safeDenom) * plotW;
    const yOf = (v: number) => padT + (1 - (v - yMin) / Math.max(yMax - yMin, 1e-6)) * plotH;

    // Horizontal grid lines (min, mid, max) with zero bottom-edge clipping
    ctx.strokeStyle = isDark ? "rgba(148,163,184,0.10)" : "rgba(15,23,42,0.08)";
    ctx.lineWidth = 1;
    ctx.font = "10px Consolas, monospace";
    ctx.fillStyle = isDark ? "#64748b" : "#475569";
    ctx.textAlign = "right";
    for (const frac of [0, 0.5, 1]) {
      const yy = padT + frac * plotH;
      ctx.beginPath();
      ctx.moveTo(padL, yy);
      ctx.lineTo(w - padR, yy);
      ctx.stroke();
      const labelVal = yMax - frac * (yMax - yMin);
      const textY = frac === 0 ? yy + 7 : frac === 1 ? yy - 2 : yy + 3;
      ctx.fillText(labelVal.toFixed(2), padL - 5, textY);
    }

    // 1. Shaded |Δ| residual band between A and B (skip non-finite samples cleanly)
    const commonN = Math.min(seriesA.length, seriesB.length);
    if (commonN > 1) {
      let hasAny = false;
      ctx.beginPath();
      for (let i = 0; i < commonN; i++) {
        const va = seriesA[i];
        const vb = seriesB[i];
        if (!Number.isFinite(va) || !Number.isFinite(vb)) continue;
        const px = xOf(i);
        const py = yOf(va);
        if (!hasAny) {
          ctx.moveTo(px, py);
          hasAny = true;
        } else {
          ctx.lineTo(px, py);
        }
      }
      if (hasAny) {
        for (let i = commonN - 1; i >= 0; i--) {
          const va = seriesA[i];
          const vb = seriesB[i];
          if (!Number.isFinite(va) || !Number.isFinite(vb)) continue;
          ctx.lineTo(xOf(i), yOf(vb));
        }
        ctx.closePath();
        ctx.fillStyle = isDark ? "rgba(244, 63, 94, 0.14)" : "rgba(225, 29, 72, 0.12)";
        ctx.fill();
      }
    }

    // 2. Action Chunk Prediction Whiskers [H, A]
    const drawWhiskers = (chunks: ActionChunkRecord[], colorRgb: string) => {
      if (whiskerMode === "off" || chunks.length === 0) return;
      if (whiskerMode === "trail") {
        const stride = Math.max(1, Math.floor(chunks.length / 24));
        for (let ci = 0; ci < chunks.length; ci += stride) {
          const ch = chunks[ci];
          ctx.beginPath();
          let started = false;
          for (let k = 0; k < ch.chunk.length; k++) {
            const v = ch.chunk[k][dimIndex];
            if (v === undefined || !Number.isFinite(v)) break;
            const px = xOf(Math.min(maxFrame, ch.step_index + k));
            const py = yOf(v);
            if (!started) {
              ctx.moveTo(px, py);
              started = true;
            } else {
              ctx.lineTo(px, py);
            }
          }
          if (started) {
            ctx.strokeStyle = `rgba(${colorRgb}, 0.34)`;
            ctx.lineWidth = 1.25;
            ctx.stroke();
          }
        }
      }

      let activeIdx = -1;
      for (let i = chunks.length - 1; i >= 0; i--) {
        if (chunks[i].step_index <= frameIndex) {
          activeIdx = i;
          break;
        }
      }
      const focusIndices =
        activeIdx > 0 ? [activeIdx - 1, activeIdx] : activeIdx >= 0 ? [activeIdx] : [];
      for (const fi of focusIndices) {
        const ch = chunks[fi];
        const isCurrent = fi === activeIdx;
        ctx.beginPath();
        let started = false;
        for (let k = 0; k < ch.chunk.length; k++) {
          const v = ch.chunk[k][dimIndex];
          if (v === undefined || !Number.isFinite(v)) break;
          const px = xOf(Math.min(maxFrame, ch.step_index + k));
          const py = yOf(v);
          if (!started) {
            ctx.moveTo(px, py);
            started = true;
          } else {
            ctx.lineTo(px, py);
          }
        }
        if (started) {
          ctx.strokeStyle = `rgba(${colorRgb}, ${isCurrent ? 0.95 : 0.45})`;
          ctx.lineWidth = isCurrent ? 2.4 : 1.5;
          ctx.stroke();
        }

        const v0 = ch.chunk[0]?.[dimIndex];
        if (v0 !== undefined && Number.isFinite(v0)) {
          ctx.fillStyle = `rgba(${colorRgb}, ${isCurrent ? 1 : 0.6})`;
          ctx.beginPath();
          ctx.arc(xOf(ch.step_index), yOf(v0), isCurrent ? 3.5 : 2.5, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    };

    drawWhiskers(chunksA, isDark ? "20, 184, 166" : "13, 148, 136");
    drawWhiskers(chunksB, isDark ? "245, 158, 11" : "217, 119, 6");

    const strokeSeries = (series: number[], color: string, dashed: boolean) => {
      if (series.length < 2) return;
      ctx.beginPath();
      let penDown = false;
      for (let i = 0; i < series.length; i++) {
        const v = series[i];
        if (!Number.isFinite(v)) {
          penDown = false;
          continue;
        }
        const px = xOf(i);
        const py = yOf(v);
        if (!penDown) {
          ctx.moveTo(px, py);
          penDown = true;
        } else {
          ctx.lineTo(px, py);
        }
      }
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.6;
      if (dashed) ctx.setLineDash([5, 3]);
      ctx.stroke();
      ctx.setLineDash([]);
    };

    // 3. Executed Run A (Solid Teal) & 4. Executed Run B (Dashed Amber)
    strokeSeries(seriesA, isDark ? "#14b8a6" : "#0d9488", false);
    strokeSeries(seriesB, isDark ? "#f59e0b" : "#d97706", true);

    // 5. First Divergence vertical line
    if (firstDivFrame !== null) {
      const dx = xOf(firstDivFrame);
      ctx.strokeStyle = isDark ? "rgba(244,63,94,0.75)" : "rgba(225,29,72,0.75)";
      ctx.lineWidth = 1.2;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(dx, padT);
      ctx.lineTo(dx, h - padB);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // 6. Current Playhead line
    const cx = xOf(frameIndex);
    ctx.strokeStyle = isDark ? "#e6edf7" : "#0f172a";
    ctx.lineWidth = 1.3;
    ctx.beginPath();
    ctx.moveTo(cx, padT);
    ctx.lineTo(cx, h - padB);
    ctx.stroke();

    // 6b. Optional zero-re-render hover crosshair (pure Canvas2D ref update!)
    const rawHf = hoverFrameRef.current;
    const hf = rawHf !== null ? Math.max(0, Math.min(maxFrame, rawHf)) : null;
    if (hf !== null && hf !== frameIndex) {
      const hx = xOf(hf);
      ctx.strokeStyle = isDark ? "rgba(148, 163, 184, 0.6)" : "rgba(71, 85, 105, 0.72)";
      ctx.lineWidth = 1;
      ctx.setLineDash([2, 2]);
      ctx.beginPath();
      ctx.moveTo(hx, padT);
      ctx.lineTo(hx, h - padB);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // 7. Inline channel label + live readout HUD (shows hovered frame without fabricating past-end values!)
    const inspectFrame = hf !== null ? hf : frameIndex;
    const rawA = inspectFrame < seriesA.length ? seriesA[inspectFrame] : undefined;
    const rawB = inspectFrame < seriesB.length ? seriesB[inspectFrame] : undefined;
    const valA = rawA !== undefined && Number.isFinite(rawA) ? rawA : null;
    const valB = rawB !== undefined && Number.isFinite(rawB) ? rawB : null;
    const delta = valA !== null && valB !== null ? Math.abs(valB - valA) : null;

    const availHudW = Math.max(40, plotW);
    const prefix = hf !== null ? `f${hf} · ` : "";
    const fullHud =
      `${prefix}A:${valA !== null ? valA.toFixed(3) : "—"}  ` +
      `B:${valB !== null ? valB.toFixed(3) : "—"}  ` +
      `|Δ|:${delta !== null ? delta.toFixed(3) : "—"}  ` +
      `(${Math.round(channelMeta.divergence_share * 100)}% share)`;
    const compactHud = `${prefix}A:${valA !== null ? valA.toFixed(2) : "—"} B:${valB !== null ? valB.toFixed(2) : "—"} Δ:${delta !== null ? delta.toFixed(2) : "—"}`;

    ctx.textAlign = "right";
    ctx.font = "11px Consolas, monospace";
    const useCompact = w < 540 || ctx.measureText(fullHud).width > availHudW * 0.65;
    const hud = fitText(ctx, useCompact ? compactHud : fullHud, availHudW);
    const hudW = ctx.measureText(hud).width;
    ctx.fillStyle = hf !== null ? (isDark ? "#38bdf8" : "#0369a1") : (isDark ? "#94a3b8" : "#475569");
    ctx.fillText(hud, w - padR, 11);

    ctx.textAlign = "left";
    ctx.font = "700 11px Consolas, monospace";
    ctx.fillStyle = isDark ? "#e6edf7" : "#0f172a";
    const rawBadge = `${channelMeta.name}${channelMeta.semantic_verified || useCompact ? "" : " (raw idx)"}`;
    const maxTitleW = Math.max(0, w - padL - padR - hudW - 14);
    ctx.fillText(fitText(ctx, rawBadge, maxTitleW), padL + 4, 11);
  }, [
    seriesA,
    seriesB,
    chunksA,
    chunksB,
    whiskerMode,
    frameIndex,
    maxFrame,
    safeDenom,
    firstDivFrame,
    theme,
    yMin,
    yMax,
    dimIndex,
    channelMeta,
    metrics,
  ]);

  useLayoutEffect(() => {
    drawTrackRef.current = drawTrack;
  }, [drawTrack]);

  // Clear stale hover crosshair when canvas width or episode length changes
  useEffect(() => {
    hoverFrameRef.current = null;
  }, [metrics.width, maxFrame]);

  useEffect(() => {
    if (hoverRafRef.current !== null) {
      cancelAnimationFrame(hoverRafRef.current);
      hoverRafRef.current = null;
    }
    drawTrack();
  }, [drawTrack]);

  useEffect(() => {
    return () => {
      if (hoverRafRef.current !== null) {
        cancelAnimationFrame(hoverRafRef.current);
        hoverRafRef.current = null;
      }
    };
  }, []);

  const frameFromClientX = (clientX: number, el: HTMLCanvasElement): number => {
    const rect = el.getBoundingClientRect();
    const padL = 52;
    const padR = 10;
    const frac = Math.max(
      0,
      Math.min(1, (clientX - rect.left - padL) / Math.max(rect.width - padL - padR, 1)),
    );
    return Math.round(frac * maxFrame);
  };

  const scheduleHoverRedraw = (nextFrame: number | null) => {
    if (hoverFrameRef.current === nextFrame) return;
    hoverFrameRef.current = nextFrame;
    if (hoverRafRef.current === null) {
      hoverRafRef.current = requestAnimationFrame(() => {
        hoverRafRef.current = null;
        drawTrackRef.current();
      });
    }
  };

  const handleClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    onSeek(frameFromClientX(e.clientX, e.currentTarget));
  };

  return (
    <div className="track-canvas-row">
      <canvas
        ref={canvasRef}
        className="track-canvas-hover"
        style={{ height: 94 }}
        onClick={handleClick}
        onPointerDown={(e) => {
          if (e.pointerType === "touch") scheduleHoverRedraw(null);
        }}
        onPointerMove={(e) => {
          if (e.pointerType === "touch") return;
          scheduleHoverRedraw(frameFromClientX(e.clientX, e.currentTarget));
        }}
        onPointerLeave={() => scheduleHoverRedraw(null)}
        onPointerCancel={() => scheduleHoverRedraw(null)}
      />
    </div>
  );
};

const VisualMetricCanvas: React.FC<{
  title: string;
  curveA: number[];
  curveB?: number[];
  colorA: string;
  colorB?: string;
  frameIndex: number;
  totalFrames: number;
  firstDivFrame: number | null;
  theme: "dark" | "light";
  onSeek: (frame: number) => void;
}> = ({
  title,
  curveA,
  curveB,
  colorA,
  colorB,
  frameIndex,
  totalFrames,
  firstDivFrame,
  theme,
  onSeek,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const metrics = useCanvasMetrics(canvasRef, 72);
  const maxFrame = Math.max(0, totalFrames - 1);
  const safeDenom = Math.max(1, maxFrame);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const { width: rawW, dpr } = metrics;
    const w = Math.max(200, rawW);
    const h = 72;
    if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(h * dpr);
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const isDark = theme === "dark";
    const padL = 52;
    const padR = 10;
    const padT = 16;
    const padB = 8;
    const plotW = Math.max(20, w - padL - padR);
    const plotH = h - padT - padB;
    const maxV = Math.max(maxFinite(curveA, 1e-3), curveB ? maxFinite(curveB, 1e-3) : 1e-3);

    ctx.fillStyle = isDark ? "#0e131d" : "#ffffff";
    ctx.fillRect(0, 0, w, h);

    const xOf = (f: number) => padL + (f / safeDenom) * plotW;
    const yOf = (v: number) => padT + (1 - v / maxV) * plotH;

    const plotCurve = (arr: number[], color: string, dashed: boolean) => {
      if (arr.length < 2) return;
      ctx.beginPath();
      let penDown = false;
      for (let i = 0; i < arr.length; i++) {
        const v = arr[i];
        if (!Number.isFinite(v)) {
          penDown = false;
          continue;
        }
        const px = xOf(i);
        const py = yOf(v);
        if (!penDown) {
          ctx.moveTo(px, py);
          penDown = true;
        } else {
          ctx.lineTo(px, py);
        }
      }
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.6;
      if (dashed) ctx.setLineDash([4, 3]);
      ctx.stroke();
      ctx.setLineDash([]);
    };

    plotCurve(curveA, colorA, false);
    if (curveB && colorB) plotCurve(curveB, colorB, true);

    if (firstDivFrame !== null) {
      const dx = xOf(firstDivFrame);
      ctx.strokeStyle = isDark ? "rgba(244,63,94,0.8)" : "rgba(225,29,72,0.8)";
      ctx.setLineDash([3, 2]);
      ctx.beginPath();
      ctx.moveTo(dx, padT);
      ctx.lineTo(dx, h - padB);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    const cx = xOf(frameIndex);
    ctx.strokeStyle = isDark ? "#e6edf7" : "#0f172a";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(cx, padT);
    ctx.lineTo(cx, h - padB);
    ctx.stroke();

    ctx.font = "700 11px Consolas, monospace";
    ctx.fillStyle = isDark ? "#e6edf7" : "#0f172a";
    ctx.textAlign = "left";
    ctx.fillText(fitText(ctx, title, w - padL - padR - 8), padL + 4, 11);

    ctx.font = "10px Consolas, monospace";
    ctx.fillStyle = isDark ? "#64748b" : "#475569";
    ctx.textAlign = "right";
    ctx.fillText(maxV.toFixed(3), padL - 5, padT + 6);
    ctx.fillText("0.000", padL - 5, h - padB);
  }, [title, curveA, curveB, colorA, colorB, frameIndex, safeDenom, firstDivFrame, theme, metrics]);

  return (
    <div className="track-canvas-row">
      <canvas
        ref={canvasRef}
        style={{ height: 72 }}
        onClick={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const padL = 52;
          const padR = 10;
          const frac = Math.max(
            0,
            Math.min(1, (e.clientX - rect.left - padL) / Math.max(rect.width - padL - padR, 1)),
          );
          onSeek(Math.round(frac * maxFrame));
        }}
      />
    </div>
  );
};

const LatencyWaterfallCanvas: React.FC<{
  latA: PairTelemetryResponse["a"];
  latB: PairTelemetryResponse["b"];
  deadlineMs: number;
  frameIndex: number;
  totalFrames: number;
  theme: "dark" | "light";
  onSeek: (frame: number) => void;
}> = ({ latA, latB, deadlineMs, frameIndex, totalFrames, theme, onSeek }) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const metrics = useCanvasMetrics(canvasRef, 84);
  const maxFrame = Math.max(0, totalFrames - 1);
  const safeDenom = Math.max(1, maxFrame);
  const ptsB = latB?.latencies ?? EMPTY_LATENCIES;
  const ptsA = latA?.latencies ?? EMPTY_LATENCIES;
  const primary = ptsB.length ? ptsB : ptsA;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const { width: rawW, dpr } = metrics;
    const w = Math.max(200, rawW);
    const h = 84;
    if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(h * dpr);
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const isDark = theme === "dark";
    const padL = 52;
    const padR = 10;
    const padT = 18;
    const padB = 12;
    const plotW = Math.max(20, w - padL - padR);
    const plotH = h - padT - padB;
    let maxMs = Math.max(deadlineMs * 1.35, 20);
    for (let i = 0; i < primary.length; i++) {
      const rtt = primary[i].total_rtt_ms;
      if (Number.isFinite(rtt) && rtt > maxMs) maxMs = rtt;
    }

    ctx.fillStyle = isDark ? "#0e131d" : "#ffffff";
    ctx.fillRect(0, 0, w, h);

    const xOf = (f: number) => padL + (f / safeDenom) * plotW;
    const yOf = (ms: number) => padT + (1 - ms / maxMs) * plotH;

    // Stacked latency bars (policy_infer + wire overhead)
    const barW = Math.max(2, Math.min(8, plotW / Math.max(primary.length * 1.4, 20)));
    for (const p of primary) {
      if (!Number.isFinite(p.total_rtt_ms)) continue;
      const bx = xOf(p.step_index) - barW / 2;
      const totalY = yOf(p.total_rtt_ms);
      const isMiss = p.total_rtt_ms > deadlineMs;
      const inferMs = p.policy_infer_ms ?? p.server_infer_ms ?? p.total_rtt_ms * 0.85;
      const inferY = yOf(Number.isFinite(inferMs) ? inferMs : p.total_rtt_ms);

      ctx.fillStyle = isMiss ? "#f43f5e" : "#f59e0b";
      ctx.fillRect(bx, inferY, barW, h - padB - inferY);
      ctx.fillStyle = isDark ? "rgba(129,140,248,0.85)" : "rgba(79,70,229,0.75)";
      ctx.fillRect(bx, totalY, barW, Math.max(1, inferY - totalY));
    }

    // Control deadline horizontal threshold
    const dy = yOf(deadlineMs);
    ctx.strokeStyle = "#f43f5e";
    ctx.lineWidth = 1.2;
    ctx.setLineDash([5, 3]);
    ctx.beginPath();
    ctx.moveTo(padL, dy);
    ctx.lineTo(w - padR, dy);
    ctx.stroke();
    ctx.setLineDash([]);

    // Playhead
    const cx = xOf(frameIndex);
    ctx.strokeStyle = isDark ? "#e6edf7" : "#0f172a";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(cx, padT);
    ctx.lineTo(cx, h - padB);
    ctx.stroke();

    ctx.font = "10px Consolas, monospace";
    ctx.fillStyle = isDark ? "#64748b" : "#475569";
    ctx.textAlign = "right";
    ctx.fillText(`${Math.round(maxMs)}ms`, padL - 5, padT + 6);
    ctx.fillStyle = "#f43f5e";
    ctx.fillText(`${Math.round(deadlineMs)}ms`, padL - 5, dy + 3);

    // Pick latest latency sample with step_index <= frameIndex (fallback primary[0])
    let curPt: LatencyPoint | undefined = primary[0];
    for (let i = primary.length - 1; i >= 0; i--) {
      if (primary[i].step_index <= frameIndex) {
        curPt = primary[i];
        break;
      }
    }

    let rightW = 0;
    if (curPt) {
      const inferVal = curPt.policy_infer_ms ?? curPt.server_infer_ms;
      const inferTxt = inferVal !== null && Number.isFinite(inferVal) ? `${inferVal.toFixed(1)}ms` : "—";
      const hud = `RTT:${curPt.total_rtt_ms.toFixed(1)}ms  Infer:${inferTxt}`;
      ctx.textAlign = "right";
      ctx.font = "11px Consolas, monospace";
      rightW = ctx.measureText(hud).width;
      ctx.fillStyle =
        curPt.total_rtt_ms > deadlineMs ? "#f43f5e" : isDark ? "#94a3b8" : "#475569";
      ctx.fillText(hud, w - padR, 11);
    }

    ctx.textAlign = "left";
    ctx.font = "700 11px Consolas, monospace";
    ctx.fillStyle = isDark ? "#e6edf7" : "#0f172a";
    const fullTitle =
      w < 460
        ? `Latency (Run ${ptsB.length ? "B" : "A"})`
        : `Latency Waterfall (Run ${ptsB.length ? "B" : "A"}) · Deadline ${deadlineMs}ms`;
    ctx.fillText(fitText(ctx, fullTitle, Math.max(0, w - padL - padR - rightW - 14)), padL + 4, 11);
  }, [primary, ptsB.length, deadlineMs, frameIndex, safeDenom, theme, metrics]);

  return (
    <div className="track-canvas-row">
      <canvas
        ref={canvasRef}
        style={{ height: 84 }}
        onClick={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const padL = 52;
          const padR = 10;
          const frac = Math.max(
            0,
            Math.min(1, (e.clientX - rect.left - padL) / Math.max(rect.width - padL - padR, 1)),
          );
          onSeek(Math.round(frac * maxFrame));
        }}
      />
    </div>
  );
};

export const OscilloscopeTracks: React.FC<Props> = ({
  pair,
  telemetry,
  frameIndex,
  totalFrames,
  whiskerMode,
  controlDeadlineMs,
  theme,
  onSeek,
  onCycleWhiskers,
}) => {
  const [expanded, setExpanded] = useState(false);
  const [tapTipAnchor, setTapTipAnchor] = useState<DOMRect | null>(null);

  const actionsA = telemetry?.a?.actions?.length
    ? telemetry.a.actions
    : (telemetry?.a?.states ?? EMPTY_MATRIX);
  const actionsB = telemetry?.b?.actions?.length
    ? telemetry.b.actions
    : (telemetry?.b?.states ?? EMPTY_MATRIX);
  const chunksA = telemetry?.a?.chunks ?? EMPTY_CHUNKS;
  const chunksB = telemetry?.b?.chunks ?? EMPTY_CHUNKS;
  const hasChunks = chunksA.length > 0 || chunksB.length > 0;
  const hasLatency = Boolean(telemetry?.a?.latencies?.length || telemetry?.b?.latencies?.length);

  const visibleDofs = useMemo(() => {
    if (pair.top_divergent_dofs.length === 0) return [];
    return expanded ? pair.top_divergent_dofs : pair.top_divergent_dofs.slice(0, 2);
  }, [pair.top_divergent_dofs, expanded]);

  // Memoize per-DoF extracted arrays once per pair/expansion (eliminates 60fps inline .map() thrash!)
  const dofSeriesMap = useMemo(() => {
    const map = new Map<number, { a: number[]; b: number[] }>();
    for (const dof of visibleDofs) {
      const di = dof.dim_index;
      const sa = new Array<number>(actionsA.length);
      for (let i = 0; i < actionsA.length; i++) {
        const v = actionsA[i][di];
        sa[i] = v === null || v === undefined ? Number.NaN : v;
      }
      const sb = new Array<number>(actionsB.length);
      for (let i = 0; i < actionsB.length; i++) {
        const v = actionsB[i][di];
        sb[i] = v === null || v === undefined ? Number.NaN : v;
      }
      map.set(di, { a: sa, b: sb });
    }
    return map;
  }, [actionsA, actionsB, visibleDofs]);

  return (
    <section className="oscilloscope-stage" aria-label="Synchronized Oscilloscope Tracks">
      {visibleDofs.length > 0 ? (
        <div className="track-panel">
          <div className="track-header">
            <div className="toolbar-group">
              <Activity size={13} style={{ color: "var(--run-a)" }} />
              <strong>Action / State Oscilloscope</strong>
              <span className="mono" style={{ color: "var(--text-secondary)" }}>
                (Auto-ranked Top-{visibleDofs.length} of {pair.top_divergent_dofs.length} DoFs ·{" "}
                <span style={{ color: "var(--run-a)" }}>— A</span>{" "}
                <span style={{ color: "var(--run-b)" }}>-- B</span>)
              </span>
            </div>

            <div className="toolbar-group">
              {hasChunks ? (
                <button
                  type="button"
                  className={`btn mono${whiskerMode !== "off" ? " active" : ""}`}
                  onClick={onCycleWhiskers}
                  title="Cycle Action Chunk Prediction Whiskers [W]"
                >
                  <Zap size={12} />
                  Whiskers [W]: {whiskerMode}
                </button>
              ) : (
                <button
                  type="button"
                  className="muted-upgrade-pill mono"
                  onClick={(e) => setTapTipAnchor(e.currentTarget.getBoundingClientRect())}
                  title="Click to see how to capture [H, A] Action Chunk Prediction Whiskers with zero code edits"
                >
                  <Info size={11} />
                  Whiskers [W] · Requires Tier-1 tap
                </button>
              )}

              {pair.top_divergent_dofs.length > 2 && (
                <button
                  type="button"
                  className="btn mono"
                  onClick={() => setExpanded((v) => !v)}
                >
                  {expanded ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
                  {expanded
                    ? "Collapse to Top-2"
                    : `+ Expand all ${pair.top_divergent_dofs.length} DoFs`}
                </button>
              )}
            </div>
          </div>

          {visibleDofs.map((dof) => {
            const pairSeries = dofSeriesMap.get(dof.dim_index);
            return (
              <ChannelWaveCanvas
                key={`${pair.pair_id}:dof:${dof.dim_index}`}
                dimIndex={dof.dim_index}
                channelMeta={dof}
                seriesA={pairSeries?.a ?? []}
                seriesB={pairSeries?.b ?? []}
                chunksA={chunksA}
                chunksB={chunksB}
                whiskerMode={whiskerMode}
                frameIndex={frameIndex}
                totalFrames={totalFrames}
                firstDivFrame={pair.first_divergence_frame}
                theme={theme}
                onSeek={onSeek}
              />
            );
          })}
        </div>
      ) : (
        <div className="track-panel">
          <div className="track-header">
            <div className="toolbar-group">
              <Activity size={13} style={{ color: "var(--coral)" }} />
              <strong>Tier-0A Visual Oscilloscope (Zero-Telemetry MP4 Mode)</strong>
            </div>
            <div className="toolbar-group">
              <button
                type="button"
                className="muted-upgrade-pill mono"
                onClick={(e) => setTapTipAnchor(e.currentTarget.getBoundingClientRect())}
              >
                <Info size={11} />
                Unlock DoF Whiskers &amp; Latency via `vlarux tap`
              </button>
            </div>
          </div>
          {pair.visual_divergence_curve.length > 0 && (
            <VisualMetricCanvas
              title="Visual Divergence (L1 + 1-SSIM)"
              curveA={pair.visual_divergence_curve}
              colorA={theme === "dark" ? "#f43f5e" : "#e11d48"}
              frameIndex={frameIndex}
              totalFrames={totalFrames}
              firstDivFrame={pair.first_divergence_frame}
              theme={theme}
              onSeek={onSeek}
            />
          )}
          {(pair.motion_energy_a.length > 0 || pair.motion_energy_b.length > 0) && (
            <VisualMetricCanvas
              title="Motion Energy (Solid Teal: A · Dashed Amber: B)"
              curveA={pair.motion_energy_a}
              curveB={pair.motion_energy_b}
              colorA={theme === "dark" ? "#14b8a6" : "#0d9488"}
              colorB={theme === "dark" ? "#f59e0b" : "#d97706"}
              frameIndex={frameIndex}
              totalFrames={totalFrames}
              firstDivFrame={pair.first_divergence_frame}
              theme={theme}
              onSeek={onSeek}
            />
          )}
        </div>
      )}

      {hasLatency ? (
        <div className="track-panel">
          <LatencyWaterfallCanvas
            latA={telemetry?.a ?? null}
            latB={telemetry?.b ?? null}
            deadlineMs={controlDeadlineMs}
            frameIndex={frameIndex}
            totalFrames={totalFrames}
            theme={theme}
            onSeek={onSeek}
          />
        </div>
      ) : (
        <div className="track-panel">
          <div className="track-header">
            <span className="mono" style={{ color: "var(--text-muted)" }}>
              Latency Waterfall · Inactive on offline Tier-0 eval artifacts
            </span>
            <button
              type="button"
              className="muted-upgrade-pill mono"
              onClick={(e) => setTapTipAnchor(e.currentTarget.getBoundingClientRect())}
            >
              <Info size={11} />
              How to enable zero-code wire tap
            </button>
          </div>
        </div>
      )}

      <PortalPopover
        open={tapTipAnchor !== null}
        anchorRect={tapTipAnchor}
        title="Unlock Tier-1 Action Chunk Whiskers & Latency Waterfall"
        onClose={() => setTapTipAnchor(null)}
      >
        <p style={{ margin: 0, color: "var(--text-secondary)" }}>
          Default LeRobot / OpenPI / GR00T evals only save MP4s or executed single-step actions.
          Capture full <code>[H, A]</code> predicted action chunks and sub-millisecond wire latency
          with <strong>zero edits to your policy code</strong>:
        </p>
        <pre
          className="mono"
          style={{
            margin: 0,
            padding: 10,
            borderRadius: 6,
            background: "var(--bg-canvas)",
            border: "1px solid var(--border-subtle)",
            overflowX: "auto",
            fontSize: 11,
          }}
        >
          {`uvx vlarux tap \\\n  --target ws://127.0.0.1:8000 \\\n  --listen 127.0.0.1:8001 \\\n  -o ckpt_b.vlarux`}
        </pre>
        <p style={{ margin: 0, fontSize: 11, color: "var(--text-muted)" }}>
          Raw-byte-first async forwarding adds &lt;0.5 ms median overhead — safe even for live physical robots.
        </p>
      </PortalPopover>
    </section>
  );
};
