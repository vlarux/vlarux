import React, { useEffect, useRef } from "react";
import {
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  Crosshair,
  Pause,
  Play,
  Repeat,
  Scissors,
} from "lucide-react";
import { useCanvasMetrics } from "../hooks/useCanvasMetrics";
import type { DaggerSlice, EpisodePairSummary, PairTelemetryResponse } from "../types";

interface Props {
  pair: EpisodePairSummary;
  telemetry: PairTelemetryResponse | null;
  frameIndex: number;
  totalFrames: number;
  isPlaying: boolean;
  playbackRate: number;
  loopRange: [number, number] | null;
  pendingSliceStart: number | null;
  slices: DaggerSlice[];
  theme: "dark" | "light";
  onSeek: (frame: number) => void;
  onTogglePlay: () => void;
  onRateChange: (rate: number) => void;
  onToggleLoopRange: () => void;
  onJumpFirstDivergence: () => void;
  onJumpNextAlert: () => void;
  onMarkSliceStart: () => void;
  onMarkSliceEnd: () => void;
}

function formatTime(frame: number, fps: number): string {
  const sec = frame / Math.max(fps, 1);
  const m = Math.floor(sec / 60);
  const s = sec - m * 60;
  return `${String(m).padStart(2, "0")}:${s.toFixed(2).padStart(5, "0")}`;
}

function maxFinite(arr: number[], floor: number): number {
  let hi = floor;
  for (let i = 0; i < arr.length; i++) {
    const v = arr[i];
    if (Number.isFinite(v) && v > hi) hi = v;
  }
  return hi;
}

export const TimelineScrubber: React.FC<Props> = ({
  pair,
  telemetry,
  frameIndex,
  totalFrames,
  isPlaying,
  playbackRate,
  loopRange,
  pendingSliceStart,
  slices,
  theme,
  onSeek,
  onTogglePlay,
  onRateChange,
  onToggleLoopRange,
  onJumpFirstDivergence,
  onJumpNextAlert,
  onMarkSliceStart,
  onMarkSliceEnd,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const draggingRef = useRef(false);
  const metrics = useCanvasMetrics(canvasRef, 44);

  const maxFrame = Math.max(0, totalFrames - 1);
  const safeDenom = Math.max(1, maxFrame);

  const seekFromClientX = (clientX: number, el: HTMLElement) => {
    const rect = el.getBoundingClientRect();
    const frac = Math.max(0, Math.min(1, (clientX - rect.left) / Math.max(rect.width, 1)));
    onSeek(Math.round(frac * maxFrame));
  };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const { width: w, height: h, dpr } = metrics;
    if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(h * dpr);
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const isDark = theme === "dark";
    ctx.fillStyle = isDark ? "#0e131d" : "#ffffff";
    ctx.fillRect(0, 0, w, h);

    // Subtle vertical grid every 10%
    ctx.strokeStyle = isDark ? "rgba(148,163,184,0.10)" : "rgba(15,23,42,0.08)";
    ctx.lineWidth = 1;
    for (let i = 1; i < 10; i++) {
      const gx = (w * i) / 10;
      ctx.beginPath();
      ctx.moveTo(gx, 0);
      ctx.lineTo(gx, h);
      ctx.stroke();
    }

    const xOf = (f: number) => (f / safeDenom) * w;

    // 0. Highlight active A-B loop range background fill (Teal)
    let clampedLoop: [number, number] | null = null;
    if (loopRange && loopRange[1] > loopRange[0]) {
      const lx0 = Math.max(1, Math.min(w - 2, xOf(loopRange[0])));
      const lx1 = Math.max(lx0 + 2, Math.min(w - 1, xOf(loopRange[1])));
      clampedLoop = [lx0, lx1];
      ctx.fillStyle = isDark ? "rgba(20, 184, 166, 0.16)" : "rgba(13, 148, 136, 0.12)";
      ctx.fillRect(lx0, 0, Math.min(w - lx0, lx1 - lx0), h);
    }

    // 1. Highlight saved DAgger slices (Indigo)
    for (const sl of slices) {
      if (sl.pair_id !== pair.pair_id) continue;
      const x0 = xOf(sl.start_frame);
      const x1 = xOf(sl.end_frame);
      ctx.fillStyle = isDark ? "rgba(129, 140, 248, 0.28)" : "rgba(79, 70, 229, 0.18)";
      ctx.fillRect(x0, 0, Math.max(3, x1 - x0), h);
      ctx.strokeStyle = isDark ? "#818cf8" : "#4f46e5";
      ctx.strokeRect(x0 + 0.5, 0.5, Math.max(2, x1 - x0 - 1), h - 1);
    }

    // 1b. Draw A-B loop bracket borders ABOVE slices so looping an active slice stays unmistakable
    if (clampedLoop) {
      const [lx0, lx1] = clampedLoop;
      ctx.strokeStyle = isDark ? "#2dd4bf" : "#0f766e";
      ctx.lineWidth = 1.75;
      ctx.beginPath();
      ctx.moveTo(lx0, 0);
      ctx.lineTo(lx0, h);
      ctx.moveTo(lx0, 1);
      ctx.lineTo(Math.min(lx1, lx0 + 6), 1);
      ctx.moveTo(lx0, h - 1);
      ctx.lineTo(Math.min(lx1, lx0 + 6), h - 1);
      ctx.moveTo(lx1, 0);
      ctx.lineTo(lx1, h);
      ctx.moveTo(lx1, 1);
      ctx.lineTo(Math.max(lx0, lx1 - 6), 1);
      ctx.moveTo(lx1, h - 1);
      ctx.lineTo(Math.max(lx0, lx1 - 6), h - 1);
      ctx.stroke();
    }

    // Pending slice start marker
    if (pendingSliceStart !== null) {
      const xs = xOf(pendingSliceStart);
      const xe = xOf(frameIndex);
      ctx.fillStyle = isDark ? "rgba(129, 140, 248, 0.18)" : "rgba(79, 70, 229, 0.12)";
      ctx.fillRect(Math.min(xs, xe), 0, Math.abs(xe - xs), h);
      ctx.strokeStyle = "#818cf8";
      ctx.setLineDash([3, 2]);
      ctx.beginPath();
      ctx.moveTo(xs, 0);
      ctx.lineTo(xs, h);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // 2. Action Chunk boundary ticks along bottom edge
    const chunks = telemetry?.b?.chunks?.length ? telemetry.b.chunks : (telemetry?.a?.chunks ?? []);
    if (chunks.length > 0) {
      ctx.strokeStyle = isDark ? "rgba(245,158,11,0.45)" : "rgba(217,119,6,0.45)";
      ctx.lineWidth = 1;
      for (const ch of chunks) {
        const cx = xOf(ch.step_index);
        ctx.beginPath();
        ctx.moveTo(cx, h - 6);
        ctx.lineTo(cx, h);
        ctx.stroke();
      }
    }

    // 3. Divergence sparkline (kinematic preferred, fallback to visual)
    const curve =
      pair.kinematic_delta_curve.length > 0
        ? pair.kinematic_delta_curve
        : pair.visual_divergence_curve;
    if (curve.length > 1) {
      const maxVal = maxFinite(curve, 1e-4);
      ctx.beginPath();
      ctx.moveTo(0, h - 4);
      for (let i = 0; i < curve.length; i++) {
        const v = Number.isFinite(curve[i]) ? curve[i] : 0;
        const px = xOf(i);
        const py = h - 4 - (v / maxVal) * (h - 14);
        ctx.lineTo(px, py);
      }
      ctx.lineTo(xOf(curve.length - 1), h - 4);
      ctx.closePath();
      ctx.fillStyle = isDark ? "rgba(244, 63, 94, 0.18)" : "rgba(225, 29, 72, 0.14)";
      ctx.fill();

      ctx.beginPath();
      for (let i = 0; i < curve.length; i++) {
        const v = Number.isFinite(curve[i]) ? curve[i] : 0;
        const px = xOf(i);
        const py = h - 4 - (v / maxVal) * (h - 14);
        if (i === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      }
      ctx.strokeStyle = isDark ? "#f43f5e" : "#e11d48";
      ctx.lineWidth = 1.4;
      ctx.stroke();
    }

    // 4. First Divergence Frame (D) marker
    if (pair.first_divergence_frame !== null) {
      const dx = xOf(pair.first_divergence_frame);
      ctx.strokeStyle = isDark ? "#f43f5e" : "#e11d48";
      ctx.lineWidth = 1.5;
      ctx.setLineDash([4, 2]);
      ctx.beginPath();
      ctx.moveTo(dx, 0);
      ctx.lineTo(dx, h);
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.fillStyle = isDark ? "#f43f5e" : "#e11d48";
      const badgeX = Math.max(10, Math.min(w - 10, dx));
      ctx.fillRect(badgeX - 8, 2, 16, 12);
      ctx.fillStyle = "#ffffff";
      ctx.font = "700 9px Consolas, monospace";
      ctx.textAlign = "center";
      ctx.fillText("D", badgeX, 11);
    }

    // 5. Alert pin triangles
    for (const al of pair.alerts) {
      if (al.frame_index === null) continue;
      const ax = xOf(al.frame_index);
      ctx.fillStyle = al.severity === "critical" ? "#f43f5e" : "#f59e0b";
      ctx.beginPath();
      ctx.moveTo(ax, 12);
      ctx.lineTo(ax - 4, 4);
      ctx.lineTo(ax + 4, 4);
      ctx.closePath();
      ctx.fill();
    }

    // 6. Current playhead cursor (high-contrast against Teal loop borders & Rose divergence line)
    const px = Math.max(1, Math.min(w - 1, xOf(frameIndex)));
    ctx.strokeStyle = isDark ? "#e6edf7" : "#0f172a";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(px, 0);
    ctx.lineTo(px, h);
    ctx.stroke();
    ctx.fillStyle = isDark ? "#e6edf7" : "#0f172a";
    ctx.beginPath();
    ctx.moveTo(px, 6);
    ctx.lineTo(px - 4, 0);
    ctx.lineTo(px + 4, 0);
    ctx.closePath();
    ctx.fill();
  }, [pair, telemetry, frameIndex, safeDenom, loopRange, pendingSliceStart, slices, theme, metrics]);

  return (
    <section className="scrubber-bar" aria-label="Timeline Transport & Event Minimap">
      <div className="transport-row">
        <div className="toolbar-group">
          <button
            type="button"
            className="btn btn-primary"
            onClick={onTogglePlay}
            title="Play / Pause [Space]"
          >
            {isPlaying ? <Pause size={13} /> : <Play size={13} />}
            {isPlaying ? "Pause" : "Play"}
          </button>

          <button
            type="button"
            className="btn btn-icon"
            onClick={() => onSeek(Math.max(0, frameIndex - 1))}
            title="Previous frame [←]"
            aria-label="Previous frame"
          >
            <ChevronLeft size={14} />
          </button>
          <button
            type="button"
            className="btn btn-icon"
            onClick={() => onSeek(Math.min(maxFrame, frameIndex + 1))}
            title="Next frame [→]"
            aria-label="Next frame"
          >
            <ChevronRight size={14} />
          </button>

          <span className="mono" style={{ fontSize: 12, fontWeight: 600, padding: "0 4px" }} data-testid="playhead-hud">
            F {String(frameIndex).padStart(3, "0")} / {String(maxFrame).padStart(3, "0")} ·{" "}
            {formatTime(frameIndex, pair.fps)} / {formatTime(maxFrame, pair.fps)}
          </span>

          <div className="segmented" role="group" aria-label="Playback speed">
            {[0.25, 0.5, 1, 2].map((r) => (
              <button
                key={r}
                type="button"
                className={`mono${playbackRate === r ? " active" : ""}`}
                onClick={() => onRateChange(r)}
              >
                {r}×
              </button>
            ))}
          </div>

          <button
            type="button"
            className={`btn mono${loopRange !== null ? " active" : ""}`}
            onClick={onToggleLoopRange}
            disabled={maxFrame < 1}
            aria-pressed={loopRange !== null}
            title="Toggle A-B Loop (±20 frames around playhead or active slice) [R]"
          >
            <Repeat size={12} />
            {loopRange !== null ? `Loop f${loopRange[0]}–${loopRange[1]}` : "Loop"}
          </button>
        </div>

        <div className="toolbar-group">
          <button
            type="button"
            className="btn btn-danger mono"
            onClick={onJumpFirstDivergence}
            disabled={pair.first_divergence_frame === null}
            title={
              pair.first_divergence_frame !== null
                ? `Jump directly to First Divergence Frame (${pair.divergence_source}) [D]`
                : "No divergence frame detected for this pair"
            }
          >
            <Crosshair size={12} />
            D: {pair.first_divergence_frame !== null ? `f${pair.first_divergence_frame}` : "—"}
          </button>

          <button
            type="button"
            className="btn mono"
            onClick={onJumpNextAlert}
            disabled={!pair.alerts.some((a) => a.frame_index !== null)}
            title="Jump to next forensic alert pin [A]"
          >
            <AlertTriangle size={12} />
            Next Alert [A]
          </button>

          <button
            type="button"
            className={`btn btn-indigo mono${pendingSliceStart !== null ? " active" : ""}`}
            onClick={pendingSliceStart === null ? onMarkSliceStart : onMarkSliceEnd}
            title="Mark DAgger failure-slice start `[` and end `]`"
          >
            <Scissors size={12} />
            {pendingSliceStart === null ? "[ Mark Slice" : `] End Slice (from f${pendingSliceStart})`}
          </button>
        </div>
      </div>

      <div
        className="minimap-wrap"
        onPointerDown={(e) => {
          draggingRef.current = true;
          e.currentTarget.setPointerCapture(e.pointerId);
          seekFromClientX(e.clientX, e.currentTarget);
        }}
        onPointerMove={(e) => {
          if (!draggingRef.current) return;
          seekFromClientX(e.clientX, e.currentTarget);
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
      </div>
    </section>
  );
};
