import React, { useEffect, useMemo, useRef } from "react";
import { AlertTriangle, Search, Sparkles, X } from "lucide-react";
import type { EpisodePairSummary, PairCategory } from "../types";

export type TriageFilterBucket = "all" | PairCategory;

interface Props {
  allPairs: EpisodePairSummary[];
  filteredPairs: EpisodePairSummary[];
  filter: TriageFilterBucket;
  query: string;
  onFilterChange: (bucket: TriageFilterBucket) => void;
  onQueryChange: (q: string) => void;
  selectedPairId: string | null;
  onSelectPair: (pairId: string) => void;
  isMobileOverlay: boolean;
  onCloseMobile?: () => void;
}

const BADGE_TEXT: Record<PairCategory, string> = {
  pass_to_fail: "PASS→FAIL",
  fail_to_pass: "FAIL→PASS",
  fail_to_fail: "FAIL→FAIL",
  pass_to_pass: "PASS→PASS",
  partial_or_unknown: "DIFF",
};

export const TriageRail: React.FC<Props> = React.memo(({
  allPairs,
  filteredPairs,
  filter,
  query,
  onFilterChange,
  onQueryChange,
  selectedPairId,
  onSelectPair,
  isMobileOverlay,
  onCloseMobile,
}) => {
  const listRef = useRef<HTMLDivElement | null>(null);

  const counts = useMemo(() => {
    const c = { all: allPairs.length, regr: 0, impr: 0, fail: 0, pass: 0 };
    for (const p of allPairs) {
      if (p.category === "pass_to_fail") c.regr += 1;
      else if (p.category === "fail_to_pass") c.impr += 1;
      else if (p.category === "fail_to_fail") c.fail += 1;
      else if (p.category === "pass_to_pass") c.pass += 1;
    }
    return c;
  }, [allPairs]);

  // Keep active J/K-selected card scrolled cleanly into view
  useEffect(() => {
    if (!selectedPairId || !listRef.current) return;
    const el = listRef.current.querySelector<HTMLElement>('[aria-current="true"]');
    el?.scrollIntoView({ block: "nearest" });
  }, [selectedPairId]);

  return (
    <aside
      className={`triage-rail${isMobileOverlay ? " mobile-overlay" : ""}`}
      aria-label="Episode Triage Rail"
    >
      <div className="triage-header">
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
          <span
            style={{
              fontWeight: 700,
              fontSize: 11,
              textTransform: "uppercase",
              letterSpacing: "0.06em",
              color: "var(--text-secondary)",
            }}
          >
            Triage Queue
          </span>
          <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <span className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>
              J / K
            </span>
            {isMobileOverlay && onCloseMobile && (
              <button
                type="button"
                className="btn btn-icon"
                onClick={onCloseMobile}
                aria-label="Close Triage Queue"
              >
                <X size={13} />
              </button>
            )}
          </div>
        </div>
        {allPairs.length > 6 && (
          <div className="triage-search-wrap">
            <Search size={12} style={{ color: "var(--text-muted)", flexShrink: 0 }} />
            <input
              type="text"
              className="triage-search mono"
              value={query}
              onChange={(e) => onQueryChange(e.target.value)}
              placeholder={`Filter ${allPairs.length} (task/ep/seed)`}
              aria-label="Filter episodes"
            />
          </div>
        )}
        <div className="triage-tabs">
          <button
            type="button"
            className={`triage-tab${filter === "all" ? " active" : ""}`}
            aria-pressed={filter === "all"}
            onClick={() => onFilterChange("all")}
          >
            All {counts.all}
          </button>
          <button
            type="button"
            className={`triage-tab regr${filter === "pass_to_fail" ? " active" : ""}`}
            aria-pressed={filter === "pass_to_fail"}
            onClick={() => onFilterChange("pass_to_fail")}
          >
            Regr {counts.regr}
          </button>
          <button
            type="button"
            className={`triage-tab${filter === "fail_to_pass" ? " active" : ""}`}
            aria-pressed={filter === "fail_to_pass"}
            onClick={() => onFilterChange("fail_to_pass")}
          >
            Impr {counts.impr}
          </button>
          <button
            type="button"
            className={`triage-tab${filter === "fail_to_fail" ? " active" : ""}`}
            aria-pressed={filter === "fail_to_fail"}
            onClick={() => onFilterChange("fail_to_fail")}
          >
            Fail {counts.fail}
          </button>
          <button
            type="button"
            className={`triage-tab${filter === "pass_to_pass" ? " active" : ""}`}
            aria-pressed={filter === "pass_to_pass"}
            onClick={() => onFilterChange("pass_to_pass")}
          >
            Pass {counts.pass}
          </button>
        </div>
      </div>

      <div className="triage-list" ref={listRef}>
        {filteredPairs.map((pair) => {
          const selected = pair.pair_id === selectedPairId;
          const critCount = pair.alerts.filter((a) => a.severity === "critical").length;
          const warnCount = pair.alerts.length - critCount;
          return (
            <button
              key={pair.pair_id}
              type="button"
              className={`pair-card${selected ? " selected" : ""}`}
              aria-current={selected ? "true" : undefined}
              onClick={() => onSelectPair(pair.pair_id)}
            >
              <div className="pair-card-top">
                <span className="pair-title mono">
                  ep_{String(pair.episode_index).padStart(2, "0")} · {pair.task_name}
                </span>
                <span className={`pair-badge ${pair.category}`}>{BADGE_TEXT[pair.category]}</span>
              </div>
              <div className="pair-meta mono">
                <span>
                  {pair.first_divergence_frame !== null
                    ? `D: f${pair.first_divergence_frame}`
                    : `${pair.frame_count}f`}
                  {pair.seed !== null ? ` · s${pair.seed}` : ""}
                </span>
                <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                  {pair.top_divergent_dofs[0] && (
                    <span title="Top divergent channel">
                      <Sparkles size={10} style={{ verticalAlign: "-1px", marginRight: 2 }} />
                      {pair.top_divergent_dofs[0].name}
                    </span>
                  )}
                  {(critCount > 0 || warnCount > 0) && (
                    <span
                      style={{
                        color: critCount > 0 ? "var(--coral)" : "var(--run-b)",
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 2,
                        fontWeight: 700,
                      }}
                    >
                      <AlertTriangle size={11} />
                      {pair.alerts.length}
                    </span>
                  )}
                </span>
              </div>
            </button>
          );
        })}
        {filteredPairs.length === 0 && (
          <div style={{ padding: 16, textAlign: "center", color: "var(--text-muted)", fontSize: 12 }}>
            No episodes in this quadrant.
          </div>
        )}
      </div>
    </aside>
  );
});
