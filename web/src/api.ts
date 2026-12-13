import type {
  ComparisonReport,
  DaggerSlice,
  EpisodePairSummary,
  PairTelemetryResponse,
} from "./types";

export function isStaticBundleMode(): boolean {
  return typeof window !== "undefined" && Boolean(window.__VLARUX_BUNDLE__);
}

export function getBaseApiUrl(): string | null {
  if (isStaticBundleMode()) return null;
  return "";
}

export function getEmbeddedVideoB64(videoId: string): string | null {
  return window.__VLARUX_BUNDLE__?.videos_b64?.[videoId] ?? null;
}

export async function fetchComparisonReport(): Promise<ComparisonReport> {
  if (window.__VLARUX_BUNDLE__) {
    return window.__VLARUX_BUNDLE__.report;
  }
  const resp = await fetch("/api/comparison");
  if (!resp.ok) {
    throw new Error(`Failed to load comparison report (HTTP ${resp.status})`);
  }
  return (await resp.json()) as ComparisonReport;
}

export async function fetchPairTelemetry(
  pair: EpisodePairSummary,
): Promise<PairTelemetryResponse> {
  if (window.__VLARUX_BUNDLE__) {
    const tmap = window.__VLARUX_BUNDLE__.telemetry;
    return {
      pair_id: pair.pair_id,
      a: pair.episode_a ? (tmap[pair.episode_a.episode_uid] ?? null) : null,
      b: pair.episode_b ? (tmap[pair.episode_b.episode_uid] ?? null) : null,
    };
  }
  const resp = await fetch(`/api/pairs/${encodeURIComponent(pair.pair_id)}/telemetry`);
  if (!resp.ok) {
    throw new Error(`Failed to load telemetry for ${pair.pair_id} (HTTP ${resp.status})`);
  }
  return (await resp.json()) as PairTelemetryResponse;
}

export function triggerBlobDownload(content: BlobPart, filename: string, mimeType: string): void {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function downloadDaggerSlicesJsonl(
  slices: DaggerSlice[],
  report: ComparisonReport,
): Promise<void> {
  if (!isStaticBundleMode()) {
    try {
      const resp = await fetch("/api/slices/export-jsonl", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ slices }),
      });
      if (resp.ok) {
        triggerBlobDownload(await resp.text(), "vlarux_dagger_slices.jsonl", "application/x-ndjson");
        return;
      }
    } catch {
      // Network error: fall through cleanly to offline JSONL generation below
    }
  }
  // Offline client-side JSONL generation (works inside file:// bundles too!)
  const lines = slices.map((sl) =>
    JSON.stringify({
      ...sl,
      run_a_source: report.run_a.source_path,
      run_b_source: report.run_b.source_path,
      lerobot_slice_window: {
        episode_index: sl.episode_index,
        from_frame: sl.start_frame,
        to_frame: sl.end_frame,
        from_timestamp: sl.start_time_s,
        to_timestamp: sl.end_time_s,
      },
    }),
  );
  triggerBlobDownload(lines.join("\n") + "\n", "vlarux_dagger_slices.jsonl", "application/x-ndjson");
}

export async function downloadRegressionBundleHtml(pairIds?: string[]): Promise<void> {
  if (isStaticBundleMode()) {
    // Already viewing a static bundle: clone document, wipe hydrated #root and runtime portals/hidden video nodes
    const clone = document.documentElement.cloneNode(true) as HTMLElement;
    const rootEl = clone.querySelector("#root");
    if (rootEl) rootEl.innerHTML = "";
    const bodyEl = clone.querySelector("body");
    if (bodyEl) {
      for (const child of Array.from(bodyEl.children)) {
        if (child.id !== "root" && child.tagName !== "SCRIPT") {
          child.remove();
        }
      }
    }
    triggerBlobDownload(
      "<!doctype html>\n" + clone.outerHTML,
      "vlarux_regression_report.html",
      "text/html",
    );
    return;
  }
  const resp = await fetch("/api/bundle", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pair_ids: pairIds ?? null, max_episodes: 6 }),
  });
  if (!resp.ok) {
    throw new Error(`Bundle export failed (HTTP ${resp.status})`);
  }
  triggerBlobDownload(await resp.text(), "vlarux_regression_report.html", "text/html");
}
