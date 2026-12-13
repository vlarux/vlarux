import type { CompareMode } from "../types.ts";

export interface ParsedDeepLink {
  pairId: string | null;
  frame: number | null;
  mode: CompareMode | null;
  cam: string | null;
  offsetB: number | null;
}

export interface DeepLinkState {
  pairId: string;
  frame: number;
  mode: CompareMode;
  cam: string;
  offsetB: number;
}

export const MAX_OFFSET_B = 500;

export function clampOffsetB(val: number): number {
  if (!Number.isFinite(val)) return 0;
  return Math.max(-MAX_OFFSET_B, Math.min(MAX_OFFSET_B, Math.round(val)));
}

export function parseDeepLinkHash(hash: string): ParsedDeepLink {
  const raw = hash.replace(/^#/, "").trim();
  if (!raw) {
    return { pairId: null, frame: null, mode: null, cam: null, offsetB: null };
  }
  const params = new URLSearchParams(raw);
  const rawPair = params.get("pair")?.trim() ?? "";
  const pairId = rawPair.length > 0 ? rawPair : null;

  const rawF = params.get("f");
  let frame: number | null = null;
  if (rawF !== null && /^\d+$/.test(rawF)) {
    const n = Number(rawF);
    if (Number.isSafeInteger(n) && n >= 0) {
      frame = n;
    }
  }

  const rawMode = params.get("mode");
  const mode: CompareMode | null =
    rawMode === "side_by_side" || rawMode === "wipe" || rawMode === "diff" ? rawMode : null;

  const rawCam = params.get("cam")?.trim() ?? "";
  const cam = rawCam.length > 0 ? rawCam : null;

  const rawOff = params.get("off");
  let offsetB: number | null = null;
  if (rawOff !== null && /^-?\d+$/.test(rawOff)) {
    const n = Number(rawOff);
    if (Number.isSafeInteger(n)) {
      offsetB = Math.max(-MAX_OFFSET_B, Math.min(MAX_OFFSET_B, n));
    }
  }

  return { pairId, frame, mode, cam, offsetB };
}

export function buildDeepLinkHash(state: DeepLinkState): string {
  const params = new URLSearchParams();
  params.set("pair", state.pairId);
  const safeFrame = Number.isFinite(state.frame) ? Math.max(0, Math.round(state.frame)) : 0;
  params.set("f", String(safeFrame));
  if (state.mode !== "side_by_side") params.set("mode", state.mode);
  if (state.cam && state.cam !== "all") params.set("cam", state.cam);
  const clampedOff = clampOffsetB(state.offsetB);
  if (clampedOff !== 0) params.set("off", String(clampedOff));
  return `#${params.toString()}`;
}

export function computeLoopRange(
  frame: number,
  totalFrames: number,
  activeSlice: { start_frame: number; end_frame: number } | null,
  halfWindow = 20,
): [number, number] | null {
  if (!Number.isFinite(totalFrames) || !Number.isFinite(frame)) return null;
  const maxF = Math.max(0, Math.floor(totalFrames) - 1);
  if (maxF < 1) return null;
  const curF = Math.max(0, Math.min(maxF, Math.round(frame)));
  const hw = Number.isFinite(halfWindow) ? Math.max(1, Math.round(halfWindow)) : 20;
  if (
    activeSlice &&
    Number.isFinite(activeSlice.start_frame) &&
    Number.isFinite(activeSlice.end_frame)
  ) {
    const sLo = Math.max(0, Math.min(maxF, Math.round(activeSlice.start_frame)));
    const sHi = Math.max(0, Math.min(maxF, Math.round(activeSlice.end_frame)));
    if (sHi > sLo) return [sLo, sHi];
  }
  const lo = Math.max(0, curF - hw);
  const hi = Math.min(maxF, curF + hw);
  return hi > lo ? [lo, hi] : null;
}
