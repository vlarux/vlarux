import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Download,
  HelpCircle,
  Moon,
  PanelLeft,
  Scissors,
  Sun,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import {
  downloadDaggerSlicesJsonl,
  downloadRegressionBundleHtml,
  fetchComparisonReport,
  fetchPairTelemetry,
  isStaticBundleMode,
} from "./api";
import { OscilloscopeTracks } from "./components/OscilloscopeTracks";
import { PortalModal, PortalPopover } from "./components/PortalOverlay";
import { StatsContractModal } from "./components/StatsContractModal";
import { TimelineScrubber } from "./components/TimelineScrubber";
import { TriageRail, type TriageFilterBucket } from "./components/TriageRail";
import { VideoComparator } from "./components/VideoComparator";
import type {
  CompareMode,
  ComparisonReport,
  DaggerSlice,
  EpisodePairSummary,
  ForensicAlert,
  PairTelemetryResponse,
  WhiskerMode,
} from "./types";
import {
  buildDeepLinkHash,
  clampOffsetB,
  computeLoopRange,
  parseDeepLinkHash,
  type ParsedDeepLink,
} from "./utils/deepLink";
import { VideoPool } from "./video/VideoEngine";

async function copyTextToClipboard(text: string): Promise<boolean> {
  if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fall through to execCommand fallback (e.g. file:// or non-HTTPS LAN origins)
    }
  }
  if (typeof document === "undefined") return false;
  const prevActive = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  const ta = document.createElement("textarea");
  try {
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-9999px";
    ta.style.left = "-9999px";
    ta.style.opacity = "0";
    ta.style.pointerEvents = "none";
    document.body.appendChild(ta);
    ta.select();
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    if (ta.parentNode) ta.parentNode.removeChild(ta);
    if (prevActive && typeof prevActive.focus === "function") {
      try {
        prevActive.focus({ preventScroll: true });
      } catch {
        // Ignore focus restore errors
      }
    }
  }
}

function getPairTotalFrames(pair: EpisodePairSummary | null): number {
  if (!pair) return 1;
  const camFramesA = pair.episode_a?.cameras[0]?.frame_count ?? 0;
  const camFramesB = pair.episode_b?.cameras[0]?.frame_count ?? 0;
  return Math.max(1, pair.frame_count, camFramesA, camFramesB);
}

export const App: React.FC = () => {
  const [report, setReport] = useState<ComparisonReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [selectedPairId, setSelectedPairId] = useState<string | null>(null);
  const [telemetry, setTelemetry] = useState<PairTelemetryResponse | null>(null);

  // Lifted Triage Rail state so J/K obeys active filter & toggling `T` preserves search/filter
  const [triageFilter, setTriageFilter] = useState<TriageFilterBucket>("all");
  const [triageQuery, setTriageQuery] = useState("");

  const [frameIndex, setFrameIndex] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [playbackRate, setPlaybackRate] = useState(1);
  const [loopRange, setLoopRange] = useState<[number, number] | null>(null);
  const [compareMode, setCompareMode] = useState<CompareMode>("side_by_side");
  const [whiskerMode, setWhiskerMode] = useState<WhiskerMode>("playhead");
  const [selectedCamera, setSelectedCamera] = useState("all");
  const [offsetB, setOffsetB] = useState(0);
  const [linkStatus, setLinkStatus] = useState<"idle" | "copied" | "failed">("idle");
  const [viewportWidth, setViewportWidth] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth : 1440,
  );
  const [railOpen, setRailOpen] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth > 960 : true,
  );
  const [theme, setTheme] = useState<"dark" | "light">("dark");

  // Portals
  const [alertsAnchor, setAlertsAnchor] = useState<DOMRect | null>(null);
  const [slicesAnchor, setSlicesAnchor] = useState<DOMRect | null>(null);
  const [statsOpen, setStatsOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [exportingBundle, setExportingBundle] = useState(false);
  const [humanAudits, setHumanAudits] = useState<Record<string, "pass" | "fail">>({});

  // DAgger Slices
  const [pendingSliceStart, setPendingSliceStart] = useState<number | null>(null);
  const [slices, setSlices] = useState<DaggerSlice[]>([]);
  const [sliceTagModal, setSliceTagModal] = useState<{ start: number; end: number } | null>(null);
  const [draftTag, setDraftTag] = useState("grasp_miss");
  const [draftNote, setDraftNote] = useState("");

  // Allocate VideoPool lazily once per mount (not on every 60fps render!)
  const [videoPool] = useState(() => new VideoPool());
  const prevWidthRef = useRef(typeof window !== "undefined" ? window.innerWidth : 1440);
  const frameIndexRef = useRef(0);
  const playbackRateRef = useRef(1);
  const loopRangeRef = useRef<[number, number] | null>(null);
  const accFramesRef = useRef(0);
  const compareModeRef = useRef<CompareMode>("side_by_side");
  const selectedCameraRef = useRef("all");
  const offsetBRef = useRef(0);
  const selectedPairIdRef = useRef<string | null>(null);
  const slicesRef = useRef<DaggerSlice[]>([]);
  const copyTimerRef = useRef<number | null>(null);
  const isMountedRef = useRef(true);

  frameIndexRef.current = frameIndex;
  playbackRateRef.current = playbackRate;
  loopRangeRef.current = loopRange;
  compareModeRef.current = compareMode;
  selectedCameraRef.current = selectedCamera;
  offsetBRef.current = offsetB;
  selectedPairIdRef.current = selectedPairId;
  slicesRef.current = slices;

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    const onResize = () => {
      const w = window.innerWidth;
      setViewportWidth(w);
      // Only auto-close rail when crossing the 960px breakpoint (never when mobile keyboard resizes!)
      if (prevWidthRef.current > 960 && w <= 960) {
        setRailOpen(false);
      }
      prevWidthRef.current = w;
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      videoPool.disposeAll();
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
        copyTimerRef.current = null;
      }
    };
  }, [videoPool]);

  const applyDefaultPair = useCallback((rep: ComparisonReport) => {
    const initialId = rep.default_pair_id ?? rep.pairs[0]?.pair_id ?? null;
    const initialPair = rep.pairs.find((p) => p.pair_id === initialId) ?? rep.pairs[0] ?? null;
    const tf = getPairTotalFrames(initialPair);
    const startF = Math.max(0, Math.min(tf - 1, initialPair?.first_divergence_frame ?? 0));
    setIsPlaying(false);
    if (initialId !== selectedPairIdRef.current) {
      setTelemetry(null);
      setSelectedPairId(initialId);
      selectedPairIdRef.current = initialId;
    }
    accFramesRef.current = startF;
    frameIndexRef.current = startF;
    setFrameIndex(startF);
    compareModeRef.current = "side_by_side";
    setCompareMode("side_by_side");
    selectedCameraRef.current = "all";
    setSelectedCamera("all");
    offsetBRef.current = 0;
    setOffsetB(0);
    loopRangeRef.current = null;
    setLoopRange(null);
    setPendingSliceStart(null);
  }, []);

  const applyDeepLink = useCallback((rep: ComparisonReport, dl: ParsedDeepLink): boolean => {
    if (dl.pairId !== null) {
      const matched = rep.pairs.find((p) => p.pair_id === dl.pairId) ?? null;
      if (!matched) {
        setNotice(`Deep link episode "${dl.pairId}" was not found in this comparison report.`);
        return false;
      }
    }
    const matchedPair = dl.pairId ? rep.pairs.find((p) => p.pair_id === dl.pairId) ?? null : null;
    if (!matchedPair && dl.frame === null && dl.mode === null && dl.cam === null && dl.offsetB === null) {
      return false;
    }
    const targetPair =
      matchedPair ??
      rep.pairs.find((p) => p.pair_id === selectedPairIdRef.current) ??
      rep.pairs.find((p) => p.pair_id === rep.default_pair_id) ??
      rep.pairs[0] ??
      null;
    if (!targetPair) return false;
    const tf = getPairTotalFrames(targetPair);
    const startF = Math.max(
      0,
      Math.min(tf - 1, dl.frame !== null ? dl.frame : (targetPair.first_divergence_frame ?? 0)),
    );
    const pairChanged = targetPair.pair_id !== selectedPairIdRef.current;
    const isFullSnapshot = dl.pairId !== null;
    setIsPlaying(false);
    if (pairChanged) {
      setTelemetry(null);
      setSelectedPairId(targetPair.pair_id);
      selectedPairIdRef.current = targetPair.pair_id;
    }
    if (pairChanged || isFullSnapshot) {
      loopRangeRef.current = null;
      setLoopRange(null);
      setPendingSliceStart(null);
    }
    accFramesRef.current = startF;
    frameIndexRef.current = startF;
    setFrameIndex(startF);

    const nextMode: CompareMode =
      dl.mode ?? (pairChanged || isFullSnapshot ? "side_by_side" : compareModeRef.current);
    compareModeRef.current = nextMode;
    setCompareMode(nextMode);

    const nextOff =
      dl.offsetB !== null ? dl.offsetB : (pairChanged || isFullSnapshot ? 0 : offsetBRef.current);
    offsetBRef.current = nextOff;
    setOffsetB(nextOff);

    const validCams = new Set<string>(["all"]);
    for (const c of targetPair.episode_a?.cameras ?? []) validCams.add(c.camera_key);
    for (const c of targetPair.episode_b?.cameras ?? []) validCams.add(c.camera_key);
    let nextCam = selectedCameraRef.current;
    if (dl.cam && validCams.has(dl.cam)) {
      nextCam = dl.cam;
    } else if (pairChanged || isFullSnapshot || !validCams.has(nextCam)) {
      nextCam = "all";
    }
    selectedCameraRef.current = nextCam;
    setSelectedCamera(nextCam);
    return true;
  }, []);

  useEffect(() => {
    let cancelled = false;
    fetchComparisonReport()
      .then((rep) => {
        if (cancelled) return;
        setReport(rep);
        const dl = parseDeepLinkHash(typeof window !== "undefined" ? window.location.hash : "");
        if (applyDeepLink(rep, dl)) return;
        applyDefaultPair(rep);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      });
    return () => {
      cancelled = true;
    };
  }, [applyDeepLink, applyDefaultPair]);

  useEffect(() => {
    if (!report) return;
    const onHashChange = () => {
      const rawHash = window.location.hash;
      if (!rawHash || rawHash === "#") {
        applyDefaultPair(report);
        return;
      }
      applyDeepLink(report, parseDeepLinkHash(rawHash));
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, [report, applyDeepLink, applyDefaultPair]);

  const filteredPairs = useMemo(() => {
    if (!report) return [];
    const q = triageQuery.trim().toLowerCase();
    return report.pairs.filter((p) => {
      if (triageFilter !== "all" && p.category !== triageFilter) return false;
      if (!q) return true;
      const hay =
        `ep_${p.episode_index} ${p.task_name} ${p.seed ?? ""} ${p.top_divergent_dofs[0]?.name ?? ""}`.toLowerCase();
      return hay.includes(q);
    });
  }, [report, triageFilter, triageQuery]);

  const currentPair = useMemo(() => {
    if (!report || !selectedPairId) return null;
    return report.pairs.find((p) => p.pair_id === selectedPairId) ?? report.pairs[0] ?? null;
  }, [report, selectedPairId]);

  const totalFrames = useMemo(() => getPairTotalFrames(currentPair), [currentPair]);

  // Synchronous clamped seek helper keeps rAF accumulator in sync
  const seekTo = useCallback(
    (rawFrame: number, pause = false) => {
      const clamped = Math.max(0, Math.min(Math.max(0, totalFrames - 1), Math.round(rawFrame)));
      if (pause) setIsPlaying(false);
      accFramesRef.current = clamped;
      frameIndexRef.current = clamped;
      setFrameIndex(clamped);
    },
    [totalFrames],
  );

  // Synchronous pair switcher prevents rAF stale-frame race and telemetry ghosting
  const selectPair = useCallback(
    (pairId: string, overrideFrame?: number | null) => {
      if (!report) return;
      if (pairId === selectedPairId) {
        // Re-clicking the already-selected episode must NOT clear loaded telemetry!
        if (overrideFrame !== undefined && overrideFrame !== null) {
          seekTo(overrideFrame, true);
        }
        return;
      }
      const targetPair = report.pairs.find((p) => p.pair_id === pairId) ?? null;
      if (!targetPair) return;
      const tf = getPairTotalFrames(targetPair);
      const rawStart =
        overrideFrame !== undefined && overrideFrame !== null
          ? overrideFrame
          : (targetPair?.first_divergence_frame ?? 0);
      const clampedStart = Math.max(0, Math.min(Math.max(0, tf - 1), Math.round(rawStart)));
      setIsPlaying(false);
      setTelemetry(null);
      setSelectedPairId(pairId);
      accFramesRef.current = clampedStart;
      frameIndexRef.current = clampedStart;
      setFrameIndex(clampedStart);
      setOffsetB(0);
      setLoopRange(null);
      setPendingSliceStart(null);
      setSelectedCamera("all");
      if (typeof window !== "undefined" && window.location.hash) {
        try {
          window.history.replaceState(null, "", window.location.pathname + window.location.search);
        } catch {
          // Ignore replaceState restrictions on sandboxed contexts
        }
      }
    },
    [report, selectedPairId, seekTo],
  );

  useEffect(() => {
    if (!currentPair) return;
    let cancelled = false;
    fetchPairTelemetry(currentPair)
      .then((tel) => {
        if (!cancelled) setTelemetry(tel);
      })
      .catch(() => {
        if (!cancelled) setTelemetry(null);
      });
    return () => {
      cancelled = true;
    };
  }, [currentPair]);

  // Guard against rendering previous pair's telemetry during async load
  const activeTelemetry =
    currentPair && telemetry?.pair_id === currentPair.pair_id ? telemetry : null;

  // Unified single-clock requestAnimationFrame playback loop (negative-dt-safe, plays final frame!)
  useEffect(() => {
    if (!isPlaying || !currentPair || totalFrames <= 1) return;
    const fps = Math.max(1, currentPair.fps || 30);
    const maxF = totalFrames - 1;
    let rafId = 0;
    let lastTs: number | null = null;
    let startAcc = Math.max(0, Math.min(maxF, frameIndexRef.current));
    const initLr = loopRangeRef.current;
    if (initLr) {
      const lo = Math.max(0, Math.min(maxF, initLr[0]));
      const hi = Math.max(0, Math.min(maxF, initLr[1]));
      if (hi > lo && (startAcc < lo || startAcc > hi)) {
        startAcc = lo;
        frameIndexRef.current = lo;
        setFrameIndex(lo);
      }
    }
    accFramesRef.current = startAcc;

    const tick = (now: number) => {
      if (lastTs === null) {
        lastTs = now;
        rafId = requestAnimationFrame(tick);
        return;
      }
      const dtSec = Math.max(0, Math.min(0.1, (now - lastTs) / 1000));
      lastTs = now;
      accFramesRef.current += dtSec * fps * playbackRateRef.current;
      const lr = loopRangeRef.current;
      if (lr) {
        const lo = Math.max(0, Math.min(maxF, lr[0]));
        const hi = Math.max(0, Math.min(maxF, lr[1]));
        if (hi > lo) {
          const span = hi - lo + 1;
          if (accFramesRef.current < lo) {
            accFramesRef.current = lo;
          } else if (accFramesRef.current >= hi + 1) {
            const overshoot = accFramesRef.current - (hi + 1);
            accFramesRef.current = overshoot < span ? lo + overshoot : lo;
          }
        } else if (accFramesRef.current >= totalFrames) {
          accFramesRef.current %= totalFrames;
        }
      } else if (accFramesRef.current >= totalFrames) {
        accFramesRef.current %= totalFrames;
      }
      const nextInt = Math.min(maxF, Math.max(0, Math.floor(accFramesRef.current)));
      setFrameIndex((prev) => (prev === nextInt ? prev : nextInt));
      rafId = requestAnimationFrame(tick);
    };
    rafId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafId);
  }, [isPlaying, currentPair, totalFrames]);

  const allAlerts = useMemo<ForensicAlert[]>(() => {
    if (!report) return [];
    const list: ForensicAlert[] = [...report.run_alerts];
    if (currentPair) list.push(...currentPair.alerts);
    return list;
  }, [report, currentPair]);

  const totalRunAndPairAlerts = useMemo(() => {
    if (!report) return 0;
    let n = report.run_alerts.length;
    for (const p of report.pairs) n += p.alerts.length;
    return n;
  }, [report]);

  const jumpToPairDelta = useCallback(
    (delta: number) => {
      if (!currentPair || filteredPairs.length === 0) return;
      const idx = filteredPairs.findIndex((p) => p.pair_id === currentPair.pair_id);
      if (idx === -1) {
        const target = delta > 0 ? filteredPairs[0] : filteredPairs[filteredPairs.length - 1];
        selectPair(target.pair_id);
        return;
      }
      const next = (idx + delta + filteredPairs.length) % filteredPairs.length;
      selectPair(filteredPairs[next].pair_id);
    },
    [filteredPairs, currentPair, selectPair],
  );

  const jumpFirstDivergence = useCallback(() => {
    if (
      currentPair?.first_divergence_frame !== null &&
      currentPair?.first_divergence_frame !== undefined
    ) {
      seekTo(currentPair.first_divergence_frame, true);
    }
  }, [currentPair, seekTo]);

  const jumpNextAlert = useCallback(() => {
    if (!currentPair) return;
    const pinned = currentPair.alerts
      .filter((a) => a.frame_index !== null)
      .sort((a, b) => (a.frame_index ?? 0) - (b.frame_index ?? 0));
    if (pinned.length === 0) return;
    const curFrame = frameIndexRef.current;
    const next = pinned.find((a) => (a.frame_index ?? 0) > curFrame) ?? pinned[0];
    if (next.frame_index !== null) {
      seekTo(next.frame_index, true);
    }
  }, [currentPair, seekTo]);

  const markSliceStart = useCallback(() => {
    setPendingSliceStart(frameIndexRef.current);
  }, []);

  const markSliceEnd = useCallback(() => {
    const curFrame = frameIndexRef.current;
    if (pendingSliceStart === null) {
      setPendingSliceStart(curFrame);
      return;
    }
    const maxF = Math.max(0, totalFrames - 1);
    const s = Math.max(0, Math.min(maxF, Math.min(pendingSliceStart, curFrame)));
    const e = Math.max(0, Math.min(maxF, Math.max(pendingSliceStart, curFrame)));
    setPendingSliceStart(null);
    if (s === e && maxF >= 1) {
      setSliceTagModal(s < maxF ? { start: s, end: s + 1 } : { start: maxF - 1, end: maxF });
    } else {
      setSliceTagModal({ start: s, end: e });
    }
  }, [pendingSliceStart, totalFrames]);

  const confirmSaveSlice = () => {
    if (!sliceTagModal || !currentPair) return;
    const fps = Math.max(1, currentPair.fps || 30);
    const newSlice: DaggerSlice = {
      slice_id: `sl_${Date.now().toString(36)}`,
      pair_id: currentPair.pair_id,
      task_name: currentPair.task_name,
      episode_index: currentPair.episode_index,
      start_frame: sliceTagModal.start,
      end_frame: sliceTagModal.end,
      start_time_s: Number((sliceTagModal.start / fps).toFixed(3)),
      end_time_s: Number((sliceTagModal.end / fps).toFixed(3)),
      tag: draftTag,
      note: draftNote.trim(),
      run_side: "B",
    };
    setSlices((prev) => [...prev, newSlice]);
    setSliceTagModal(null);
    setDraftNote("");
  };

  const cycleWhiskers = useCallback(() => {
    setWhiskerMode((m) => (m === "playhead" ? "trail" : m === "trail" ? "off" : "playhead"));
  }, []);

  // Clear stale "Copied" badge when navigating away (keep visible while actively playing)
  useEffect(() => {
    if (isPlaying) return;
    setLinkStatus("idle");
    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = null;
    }
  }, [selectedPairId, frameIndex, compareMode, selectedCamera, offsetB, isPlaying]);

  const toggleLoopRange = useCallback(() => {
    setLoopRange((prev) => {
      if (prev !== null) {
        loopRangeRef.current = null;
        return null;
      }
      const curF = frameIndexRef.current;
      const curPairId = selectedPairIdRef.current;
      const activeSlice =
        slicesRef.current.find(
          (sl) => sl.pair_id === curPairId && curF >= sl.start_frame && curF <= sl.end_frame,
        ) ?? null;
      const nextRange = computeLoopRange(curF, totalFrames, activeSlice);
      loopRangeRef.current = nextRange;
      return nextRange;
    });
  }, [totalFrames]);

  const handleCopyFrameLink = useCallback(() => {
    const pid = selectedPairIdRef.current;
    if (!pid || typeof window === "undefined") return;
    const hash = buildDeepLinkHash({
      pairId: pid,
      frame: frameIndexRef.current,
      mode: compareModeRef.current,
      cam: selectedCameraRef.current,
      offsetB: offsetBRef.current,
    });
    const baseUrl = window.location.href.split("#")[0];
    const fullUrl = `${baseUrl}${hash}`;
    let hashUpdated = false;
    try {
      window.history.replaceState(null, "", hash);
      hashUpdated = true;
    } catch {
      // Ignore replaceState restrictions on sandboxed contexts
    }
    void copyTextToClipboard(fullUrl).then((copied) => {
      if (!isMountedRef.current) return;
      if (copied) {
        setLinkStatus("copied");
      } else {
        setLinkStatus("failed");
        setNotice(
          hashUpdated
            ? "Clipboard blocked by browser — copy the updated URL from the address bar."
            : "Clipboard unavailable in this context — unable to copy deep link.",
        );
      }
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => {
        if (isMountedRef.current) setLinkStatus("idle");
        copyTimerRef.current = null;
      }, 1800);
    });
  }, []);

  const isMobileViewport = viewportWidth <= 960;
  const anyOverlayOpen =
    statsOpen || helpOpen || sliceTagModal !== null || alertsAnchor !== null || slicesAnchor !== null;

  // Keyboard-First Instrument Shortcuts (never hijack Ctrl/Cmd/Alt or fire over open modals!)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const target = e.target;
      if (
        target instanceof HTMLElement &&
        (target.isContentEditable ||
          target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT")
      ) {
        return;
      }
      if (anyOverlayOpen || document.querySelector('[role="dialog"]')) return;
      if (e.key === "Escape" && isMobileViewport && railOpen) {
        setRailOpen(false);
        return;
      }

      if (e.code === "Space") {
        e.preventDefault();
        if (e.repeat) return;
        if (e.shiftKey) setPlaybackRate(0.25);
        setIsPlaying((p) => !p);
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        const step = e.shiftKey ? 10 : 1;
        seekTo(frameIndexRef.current - step, true);
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        const step = e.shiftKey ? 10 : 1;
        seekTo(frameIndexRef.current + step, true);
      } else if (e.key === "j" || e.key === "J") {
        jumpToPairDelta(1);
      } else if (e.key === "k" || e.key === "K") {
        jumpToPairDelta(-1);
      } else if (e.key === "d" || e.key === "D") {
        jumpFirstDivergence();
      } else if (e.key === "a" || e.key === "A") {
        jumpNextAlert();
      } else if (e.key === "1") {
        setCompareMode("side_by_side");
      } else if (e.key === "2") {
        setCompareMode("wipe");
      } else if (e.key === "3") {
        setCompareMode("diff");
      } else if (e.key === "w" || e.key === "W") {
        if (!e.repeat) cycleWhiskers();
      } else if (e.key === "r" || e.key === "R") {
        if (!e.repeat) toggleLoopRange();
      } else if (e.key === "l" || e.key === "L") {
        if (!e.repeat) handleCopyFrameLink();
      } else if (e.key === "t" || e.key === "T") {
        if (!e.repeat) setRailOpen((o) => !o);
      } else if (e.key === "{") {
        setOffsetB((o) => clampOffsetB(o - 1));
      } else if (e.key === "}") {
        setOffsetB((o) => clampOffsetB(o + 1));
      } else if (e.key === "[") {
        markSliceStart();
      } else if (e.key === "]") {
        markSliceEnd();
      } else if (e.key === "s" || e.key === "S") {
        if (!e.repeat) setStatsOpen((v) => !v);
      } else if (e.key === "?") {
        if (!e.repeat) setHelpOpen((h) => !h);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    anyOverlayOpen,
    isMobileViewport,
    railOpen,
    seekTo,
    jumpToPairDelta,
    jumpFirstDivergence,
    jumpNextAlert,
    cycleWhiskers,
    toggleLoopRange,
    handleCopyFrameLink,
    markSliceStart,
    markSliceEnd,
  ]);

  const handleSelectRailPair = useCallback(
    (pid: string) => {
      selectPair(pid);
      if (isMobileViewport) setRailOpen(false);
    },
    [selectPair, isMobileViewport],
  );
  const handleCloseMobileRail = useCallback(() => setRailOpen(false), []);
  const handleCloseStats = useCallback(() => setStatsOpen(false), []);
  const handleCloseHelp = useCallback(() => setHelpOpen(false), []);
  const handleCloseSliceModal = useCallback(() => setSliceTagModal(null), []);
  const handleCloseAlerts = useCallback(() => setAlertsAnchor(null), []);
  const handleCloseSlices = useCallback(() => setSlicesAnchor(null), []);

  const handleExportBundle = async () => {
    setExportingBundle(true);
    setNotice(null);
    try {
      await downloadRegressionBundleHtml();
    } catch (err) {
      setNotice(`Export error: ${err instanceof Error ? err.message : "Failed to export HTML bundle."}`);
    } finally {
      setExportingBundle(false);
    }
  };

  if (error) {
    return (
      <div style={{ padding: 32, color: "var(--coral)", fontFamily: "monospace" }}>
        <h2>vlarux failed to load</h2>
        <p>{error}</p>
      </div>
    );
  }

  if (!report || !currentPair) {
    return (
      <div style={{ padding: 32, color: "var(--text-secondary)", fontFamily: "monospace" }}>
        Initializing vlarux oscilloscope…
      </div>
    );
  }

  const st = report.stats;
  const isUnscored = st.run_a.n_scored === 0 && st.run_b.n_scored === 0;
  const deltaClass = st.delta_pp < -0.5 ? "neg" : st.delta_pp > 0.5 ? "pos" : "neutral";

  const renderInlineCode = (text: string) =>
    text.split(/(`[^`]+`)/g).map((part, i) =>
      part.startsWith("`") && part.endsWith("`") ? (
        <code key={i} className="inline-code mono">
          {part.slice(1, -1)}
        </code>
      ) : (
        <React.Fragment key={i}>{part}</React.Fragment>
      ),
    );

  return (
    <div className="app-shell">
      <span className="sr-only" role="status" aria-live="polite">
        {linkStatus === "copied"
          ? "Frame deep link copied to clipboard"
          : linkStatus === "failed"
            ? "Unable to copy deep link to clipboard"
            : ""}
      </span>
      {/* Top Instrument Bar */}
      <header className="top-bar">
        <div className="top-left">
          <button
            type="button"
            className={`btn btn-icon${railOpen ? " active" : ""}`}
            onClick={() => setRailOpen((o) => !o)}
            title="Toggle Triage Rail [T]"
            aria-label="Toggle Triage Rail"
          >
            <PanelLeft size={14} />
          </button>

          <div className="brand-mark">
            <svg
              width="18"
              height="18"
              viewBox="0 0 64 64"
              fill="none"
              xmlns="http://www.w3.org/2000/svg"
              aria-hidden="true"
            >
              <polygon points="8,10 21,10 34,54 23,54" fill="currentColor" />
              <polygon points="43,10 56,10 46,35 35,35" fill="currentColor" />
              <polygon points="40,35 51,35 41,58 31,58" fill="var(--brand-accent)" />
              <rect x="29" y="31" width="6" height="2" fill="var(--brand-accent)" />
            </svg>
            <span style={{ letterSpacing: "0.14em" }}>VLARUX</span>
          </div>

          <span className="run-pill run-a mono">
            <span className="swatch swatch-a" />
            <span className="run-pill-label">{st.run_a.label}</span>
            <strong className="run-pill-sr">
              {isUnscored ? `${st.run_a.n_total}ep` : `${(st.run_a.success_rate * 100).toFixed(1)}%`}
            </strong>
          </span>
          <span style={{ color: "var(--text-muted)", fontSize: 11 }}>vs</span>
          <span className="run-pill run-b mono">
            <span className="swatch swatch-b" />
            <span className="run-pill-label">{st.run_b.label}</span>
            <strong className="run-pill-sr">
              {isUnscored ? `${st.run_b.n_total}ep` : `${(st.run_b.success_rate * 100).toFixed(1)}%`}
            </strong>
          </span>
          {!isUnscored ? (
            <>
              <span className={`delta-badge mono ${deltaClass}`}>
                {st.delta_pp >= 0 ? "+" : ""}
                {st.delta_pp.toFixed(1)}pp
              </span>
              <span
                className="stat-chip mono"
                title={`Stratified Hypergeom p=${st.stratified_hypergeom_p.toExponential(2)} | ${st.verdict_label}`}
              >
                McNemar p=
                {st.mcnemar_exact_p < 0.001
                  ? st.mcnemar_exact_p.toExponential(1)
                  : st.mcnemar_exact_p.toFixed(3)}{" "}
                · A✓B✗={st.a_pass_b_fail}
              </span>
            </>
          ) : (
            <span className="delta-badge mono neutral">Visual Diff</span>
          )}
        </div>

        <div className="top-right">
          <button
            type="button"
            className="btn mono"
            onClick={() => setStatsOpen(true)}
            title="Paired Statistics, Per-Task FDR & Checkpoint Contract Diff [S]"
          >
            <BarChart3 size={12} />
            Stats
          </button>

          <button
            type="button"
            className={`btn mono${totalRunAndPairAlerts > 0 ? " btn-danger" : ""}`}
            onClick={(e) => setAlertsAnchor(e.currentTarget.getBoundingClientRect())}
          >
            <AlertTriangle size={12} />
            Alerts ({allAlerts.length})
          </button>

          <button
            type="button"
            className={`btn mono${slices.length > 0 ? " btn-indigo" : ""}`}
            onClick={(e) => setSlicesAnchor(e.currentTarget.getBoundingClientRect())}
          >
            <Scissors size={12} />
            Slices ({slices.length})
          </button>

          <button
            type="button"
            className="btn"
            onClick={handleExportBundle}
            disabled={exportingBundle}
            title={
              isStaticBundleMode()
                ? "Save a portable copy of this offline HTML report"
                : "Export zero-install single-file HTML bundle (<25 MB)"
            }
          >
            <Download size={12} />
            {exportingBundle ? "Bundling…" : "Export HTML"}
          </button>

          <button
            type="button"
            className="btn btn-icon"
            onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
            title="Toggle Dark Instrument / Paper Light theme"
            aria-label="Toggle theme"
          >
            {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
          </button>

          <button
            type="button"
            className="btn btn-icon"
            onClick={() => setHelpOpen(true)}
            title="Keyboard shortcuts [?]"
            aria-label="Keyboard shortcuts"
          >
            <HelpCircle size={14} />
          </button>
        </div>
      </header>

      {notice && (
        <div
          className="mono"
          role="alert"
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            padding: "6px 12px",
            background: "var(--coral-soft)",
            color: "var(--coral)",
            borderBottom: "1px solid var(--border-subtle)",
            fontSize: 11,
          }}
        >
          <span>{notice}</span>
          <button
            type="button"
            className="btn btn-icon"
            onClick={() => setNotice(null)}
            aria-label="Dismiss notice"
          >
            <X size={12} />
          </button>
        </div>
      )}

      {/* Main Split Body */}
      <div className="workspace-body">
        {railOpen && isMobileViewport && (
          <div className="mobile-rail-backdrop" onClick={() => setRailOpen(false)} />
        )}
        {railOpen && (
          <TriageRail
            allPairs={report.pairs}
            filteredPairs={filteredPairs}
            filter={triageFilter}
            query={triageQuery}
            onFilterChange={setTriageFilter}
            onQueryChange={setTriageQuery}
            selectedPairId={currentPair.pair_id}
            onSelectPair={handleSelectRailPair}
            isMobileOverlay={isMobileViewport}
            onCloseMobile={handleCloseMobileRail}
          />
        )}

        <main className="main-stage">
          <VideoComparator
            pair={currentPair}
            runALabel={st.run_a.label}
            runBLabel={st.run_b.label}
            frameIndex={frameIndex}
            offsetB={offsetB}
            compareMode={compareMode}
            selectedCamera={selectedCamera}
            videoPool={videoPool}
            onCompareModeChange={setCompareMode}
            onSelectCamera={setSelectedCamera}
            onOffsetBChange={(d) => setOffsetB((o) => clampOffsetB(o + d))}
            onResetOffsetB={() => setOffsetB(0)}
            linkStatus={linkStatus}
            onCopyFrameLink={handleCopyFrameLink}
          />

          <TimelineScrubber
            pair={currentPair}
            telemetry={activeTelemetry}
            frameIndex={frameIndex}
            totalFrames={totalFrames}
            isPlaying={isPlaying}
            playbackRate={playbackRate}
            loopRange={loopRange}
            pendingSliceStart={pendingSliceStart}
            slices={slices}
            theme={theme}
            onSeek={(f) => seekTo(f, true)}
            onTogglePlay={() => setIsPlaying((p) => !p)}
            onRateChange={setPlaybackRate}
            onToggleLoopRange={toggleLoopRange}
            onJumpFirstDivergence={jumpFirstDivergence}
            onJumpNextAlert={jumpNextAlert}
            onMarkSliceStart={markSliceStart}
            onMarkSliceEnd={markSliceEnd}
          />

          <div className="audit-strip mono">
            <span>Episode Audit (fix flaky sim reward detectors):</span>
            <div style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
              <button
                type="button"
                className={`btn${humanAudits[currentPair.pair_id] === "pass" ? " active" : ""}`}
                onClick={() =>
                  setHumanAudits((prev) =>
                    prev[currentPair.pair_id] === "pass"
                      ? Object.fromEntries(
                          Object.entries(prev).filter(([k]) => k !== currentPair.pair_id),
                        )
                      : { ...prev, [currentPair.pair_id]: "pass" },
                  )
                }
              >
                <CheckCircle2 size={12} />
                Audit B: True Pass
              </button>
              <button
                type="button"
                className={`btn${humanAudits[currentPair.pair_id] === "fail" ? " btn-danger" : ""}`}
                onClick={() =>
                  setHumanAudits((prev) =>
                    prev[currentPair.pair_id] === "fail"
                      ? Object.fromEntries(
                          Object.entries(prev).filter(([k]) => k !== currentPair.pair_id),
                        )
                      : { ...prev, [currentPair.pair_id]: "fail" },
                  )
                }
              >
                <XCircle size={12} />
                Audit B: True Fail
              </button>
            </div>
          </div>

          <OscilloscopeTracks
            pair={currentPair}
            telemetry={activeTelemetry}
            frameIndex={frameIndex}
            totalFrames={totalFrames}
            whiskerMode={whiskerMode}
            controlDeadlineMs={report.control_deadline_ms}
            theme={theme}
            onSeek={(f) => seekTo(f, true)}
            onCycleWhiskers={cycleWhiskers}
          />
        </main>
      </div>

      {/* Portal: Forensic Alerts Popover */}
      <PortalPopover
        open={alertsAnchor !== null}
        anchorRect={alertsAnchor}
        title={`Inline Forensics (${allAlerts.length})`}
        onClose={handleCloseAlerts}
      >
        {alertsAnchor !== null && (allAlerts.length === 0 ? (
          <div style={{ color: "var(--text-muted)", fontSize: 12 }}>
            No runtime or contract alerts flagged for this episode.
          </div>
        ) : (
          allAlerts.map((al) => (
            <button
              key={al.alert_id}
              type="button"
              className={`alert-item ${al.severity}`}
              onClick={() => {
                if (al.episode_pair_id && al.episode_pair_id !== currentPair.pair_id) {
                  selectPair(al.episode_pair_id, al.frame_index);
                } else if (al.frame_index !== null) {
                  seekTo(al.frame_index, true);
                }
                setAlertsAnchor(null);
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                <strong style={{ fontSize: 12 }}>{renderInlineCode(al.title)}</strong>
                {al.frame_index !== null && (
                  <span className="mono" style={{ fontSize: 11, color: "var(--coral)" }}>
                    f{al.frame_index}
                  </span>
                )}
              </div>
              <span style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                {renderInlineCode(al.detail)}
              </span>
              {al.remediation && (
                <span style={{ fontSize: 11, color: "var(--run-a)" }}>
                  Fix: {renderInlineCode(al.remediation)}
                </span>
              )}
            </button>
          ))
        ))}
      </PortalPopover>

      {/* Portal: DAgger Slices Popover */}
      <PortalPopover
        open={slicesAnchor !== null}
        anchorRect={slicesAnchor}
        title={`DAgger Failure Slices (${slices.length})`}
        onClose={handleCloseSlices}
      >
        {slicesAnchor !== null && (slices.length === 0 ? (
          <div style={{ color: "var(--text-muted)", fontSize: 12 }}>
            Press <span className="kbd">[</span> and <span className="kbd">]</span> while scrubbing
            to mark failure windows for DAgger / LeRobot fine-tuning export.
          </div>
        ) : (
          <>
            {slices.map((sl) => (
              <div
                key={sl.slice_id}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "6px 8px",
                  borderRadius: 5,
                  border: "1px solid var(--border-subtle)",
                  background: "var(--bg-elevated)",
                }}
              >
                <div className="mono" style={{ fontSize: 11 }}>
                  <strong>ep_{sl.episode_index}</strong> · f{sl.start_frame}–f{sl.end_frame} [
                  {sl.tag}]
                  {sl.note ? <div style={{ color: "var(--text-secondary)" }}>{sl.note}</div> : null}
                </div>
                <button
                  type="button"
                  className="btn btn-icon"
                  onClick={() => setSlices((prev) => prev.filter((x) => x.slice_id !== sl.slice_id))}
                  aria-label="Delete slice"
                >
                  <Trash2 size={12} />
                </button>
              </div>
            ))}
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                void downloadDaggerSlicesJsonl(slices, report);
              }}
            >
              <Download size={12} />
              Export DAgger JSONL Manifest
            </button>
          </>
        ))}
      </PortalPopover>

      {/* Portal: Tag New DAgger Slice Modal */}
      <PortalModal
        open={sliceTagModal !== null}
        title={
          sliceTagModal
            ? `Save DAgger Slice (f${sliceTagModal.start} – f${sliceTagModal.end})`
            : "Save DAgger Slice"
        }
        onClose={handleCloseSliceModal}
      >
        <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
          Failure Taxonomy Tag
          <select
            value={draftTag}
            onChange={(e) => setDraftTag(e.target.value)}
            style={{
              height: 32,
              padding: "0 8px",
              borderRadius: 5,
              border: "1px solid var(--border-strong)",
              background: "var(--bg-elevated)",
              color: "var(--text-primary)",
            }}
          >
            <option value="grasp_miss">grasp_miss (norm_stats / offset)</option>
            <option value="chunk_snap">chunk_snap (replanning seam jerk)</option>
            <option value="latency_overshoot">latency_overshoot (stale obs)</option>
            <option value="color_channel_swap">color_channel_swap (RGB/BGR)</option>
            <option value="ood_distractor">ood_distractor (wrong object)</option>
            <option value="stall_oscillation">stall_oscillation</option>
          </select>
        </label>
        <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
          Engineering Note (optional)
          <input
            type="text"
            value={draftNote}
            onChange={(e) => setDraftNote(e.target.value)}
            placeholder="e.g. Chunk seam snap right before closing gripper"
            style={{
              height: 32,
              padding: "0 8px",
              borderRadius: 5,
              border: "1px solid var(--border-strong)",
              background: "var(--bg-elevated)",
              color: "var(--text-primary)",
            }}
          />
        </label>
        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 4 }}>
          <button type="button" className="btn" onClick={() => setSliceTagModal(null)}>
            Cancel
          </button>
          <button type="button" className="btn btn-primary" onClick={confirmSaveSlice}>
            Save Slice
          </button>
        </div>
      </PortalModal>

      {/* Portal: Paired Statistics & Checkpoint Contract Diff Modal */}
      <StatsContractModal
        open={statsOpen}
        report={report}
        humanAudits={humanAudits}
        onClose={handleCloseStats}
      />

      {/* Portal: Keyboard Shortcuts Modal */}
      <PortalModal
        open={helpOpen}
        title="vlarux Keyboard Shortcuts"
        onClose={handleCloseHelp}
      >
        <div style={{ display: "grid", gridTemplateColumns: "130px 1fr", gap: "8px 12px", fontSize: 12 }}>
          <span>
            <span className="kbd">Space</span> / <span className="kbd">Shift+Space</span>
          </span>
          <span>Play / Pause (1× or 0.25× slow-mo)</span>
          <span>
            <span className="kbd">←</span> / <span className="kbd">→</span>
          </span>
          <span>Step ±1 frame (hold Shift for ±10 frames)</span>
          <span>
            <span className="kbd">J</span> / <span className="kbd">K</span>
          </span>
          <span>Next / Previous episode in Triage Queue</span>
          <span>
            <span className="kbd">D</span>
          </span>
          <span>Snap directly to First Divergence Frame</span>
          <span>
            <span className="kbd">A</span>
          </span>
          <span>Jump to next Forensic Alert pin</span>
          <span>
            <span className="kbd">1</span> / <span className="kbd">2</span> /{" "}
            <span className="kbd">3</span>
          </span>
          <span>Side-by-Side / Wipe Slider / Pixel-Diff Heatmap</span>
          <span>
            <span className="kbd">W</span>
          </span>
          <span>Cycle Action Chunk Whiskers (Playhead / Trail / Off)</span>
          <span>
            <span className="kbd">[</span> / <span className="kbd">]</span>
          </span>
          <span>Mark DAgger failure-slice start &amp; end</span>
          <span>
            <span className="kbd">Shift+[</span> / <span className="kbd">Shift+]</span>
          </span>
          <span>Nudge Run B frame offset ±1f (unaligned real-robot trials)</span>
          <span>
            <span className="kbd">R</span> / <span className="kbd">L</span>
          </span>
          <span>Toggle A-B Loop (±20f or active slice) / Copy shareable frame link</span>
          <span>
            <span className="kbd">S</span> / <span className="kbd">T</span> /{" "}
            <span className="kbd">?</span>
          </span>
          <span>Stats &amp; Contract Modal / Toggle Rail / Shortcuts Help</span>
        </div>
      </PortalModal>
    </div>
  );
};
