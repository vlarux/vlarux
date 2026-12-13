import { useEffect, useState, type RefObject } from "react";

export interface CanvasMetrics {
  width: number;
  height: number;
  dpr: number;
}

/**
 * Observes a canvas's CSS box size & devicePixelRatio so Canvas2D plots redraw crisply
 * on window resize, Triage Rail toggle (`T`), scrollbar changes, and DPI/zoom changes.
 */
export function useCanvasMetrics(
  canvasRef: RefObject<HTMLCanvasElement | null>,
  fallbackHeight: number,
): CanvasMetrics {
  const [metrics, setMetrics] = useState<CanvasMetrics>(() => ({
    width: 300,
    height: fallbackHeight,
    dpr: typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1,
  }));

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const target = canvas.parentElement ?? canvas;

    const measure = () => {
      const rect = canvas.getBoundingClientRect();
      const width = Math.max(100, Math.floor(rect.width));
      const height = Math.max(24, Math.floor(rect.height) || fallbackHeight);
      const dpr = window.devicePixelRatio || 1;
      setMetrics((prev) =>
        prev.width === width && prev.height === height && prev.dpr === dpr
          ? prev
          : { width, height, dpr },
      );
    };

    measure();
    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      ro = new ResizeObserver(measure);
      ro.observe(target);
    }
    window.addEventListener("resize", measure);
    return () => {
      ro?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [canvasRef, fallbackHeight]);

  return metrics;
}
