import { useEffect } from "react";
import Lenis from "lenis";

/**
 * Lightweight inertial smooth scrolling via Lenis.
 * Automatically bypassed during SSR and when prefers-reduced-motion: reduce is active.
 */
export function useSmoothScroll(routeKey: string): void {
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      return;
    }

    const lenis = new Lenis({
      lerp: 0.09,
      smoothWheel: true,
    });

    let raf = 0;
    const onFrame = (time: number) => {
      lenis.raf(time);
      raf = requestAnimationFrame(onFrame);
    };
    raf = requestAnimationFrame(onFrame);

    return () => {
      cancelAnimationFrame(raf);
      lenis.destroy();
    };
  }, [routeKey]);
}
