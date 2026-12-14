import React, { useState } from "react";
import { Check, Copy, Download } from "lucide-react";
import { triggerBlobDownload } from "../api";
import type { ComparisonReport, NormStatSummary } from "../types";
import { PortalModal } from "./PortalOverlay";

interface Props {
  open: boolean;
  report: ComparisonReport;
  humanAudits: Record<string, "pass" | "fail">;
  onClose: () => void;
}

const pp = (x: number | null) => x === null ? "—" : `${x.toFixed(1)} pp`;
const interval = (bounds: [number, number] | null) => bounds?.map(pp).join(" to ") ?? "—";

export function buildMarkdownPrSummary(report: ComparisonReport): string {
  const st = report.stats;
  const lines = [
    `## vlarux Regression Diff: \`${st.run_a.label}\` vs \`${st.run_b.label}\``,
    "",
    "| Metric | Value |",
    "| :--- | :--- |",
    ...[st.run_a, st.run_b].map((run, i) => `| All scored ${i ? "B" : "A"} | ${run.n_scored ? `${run.n_success}/${run.n_scored} (${(100 * run.success_rate).toFixed(1)}%)` : "Unscored"} |`),
    `| Overall Δ (descriptive) | ${pp(st.overall_delta_pp)} |`,
    `| Scored task + seed | ${st.n_paired} pairs · excluded A ${st.n_unpaired_a}, B ${st.n_unpaired_b} |`,
    `| Paired Δ (B − A) | ${pp(st.delta_pp)} · conservative 95% interval ${interval(st.paired_ci95_pp)} |`,
    `| Flips / exact McNemar | PASS→FAIL ${st.a_pass_b_fail} · FAIL→PASS ${st.a_fail_b_pass} · p=${st.mcnemar_exact_p?.toPrecision(3) ?? "—"} |`,
    `| Review | ${st.evidence_gaps.join(" ") || "Verify equivalent conditions and independent trials."} |`,
    `| Paired result | ${st.verdict_label} |`,
    `| Replay selection | ${report.pairs.length} rows. Statistics use the full comparison. |`,
  ];

  const regs = report.pairs.filter((p) => p.category === "pass_to_fail" && p.comparison_basis === "task_seed");
  if (regs.length > 0) {
    lines.push("", `### Top \`PASS→FAIL\` Regressions (${regs.length})`, "| Episode | Task | First Div | Top DoF | Alerts |", "| :--- | :--- | :---: | :--- | :---: |");
    for (const p of regs.slice(0, 8)) {
      const div = p.first_divergence_frame !== null ? `\`f${p.first_divergence_frame}\`` : "—";
      const dof = p.top_divergent_dofs[0] ? `\`${p.top_divergent_dofs[0].name}\` (Δ=${p.top_divergent_dofs[0].max_abs_delta.toFixed(3)})` : "visual";
      lines.push(`| \`ep_${String(p.episode_index).padStart(2, "0")}\` | ${p.task_name} | ${div} | ${dof} | ${p.alerts.length} |`);
    }
  }
  const allAlerts = [...report.run_alerts, ...report.pairs.flatMap((p) => p.alerts)].filter(
    (a) => a.severity !== "info",
  );
  if (allAlerts.length > 0) {
    lines.push("", `### Top Forensic Alerts (${allAlerts.length})`);
    for (const a of allAlerts.slice(0, 6)) {
      const loc = a.frame_index !== null ? ` @ \`f${a.frame_index}\`` : "";
      lines.push(`- **[${a.severity.toUpperCase()}]**${loc} ${a.title}`);
    }
  }
  return lines.join("\n") + "\n";
}

function fmtVec(arr: number[]): string {
  if (!arr.length) return "—";
  return "[" + arr.slice(0, 6).map((x) => x.toFixed(2)).join(", ") + (arr.length > 6 ? ", …]" : "]");
}

export const StatsContractModal: React.FC<Props> = React.memo(({ open, report, humanAudits, onClose }) => {
  const [copied, setCopied] = useState(false);
  if (!open) return null;
  const st = report.stats;
  const ckA = report.run_a.checkpoint;
  const ckB = report.run_b.checkpoint;

  const handleCopyMarkdown = async () => {
    const md = buildMarkdownPrSummary(report);
    try {
      await navigator.clipboard.writeText(md);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      triggerBlobDownload(md, "vlarux_pr_summary.md", "text/markdown");
    }
  };

  const handleExportAudits = () => {
    const rows = Object.entries(humanAudits).map(([pairId, auditedOutcome]) => {
      const p = report.pairs.find((x) => x.pair_id === pairId);
      return {
        pair_id: pairId,
        task_name: p?.task_name ?? "unknown",
        episode_index: p?.episode_index ?? -1,
        seed: p?.seed ?? null,
        original_run_b_success: p?.episode_b?.success ?? null,
        human_audited_run_b_outcome: auditedOutcome,
      };
    });
    triggerBlobDownload(JSON.stringify({ audited_episodes: rows }, null, 2), "vlarux_human_audits.json", "application/json");
  };

  const statKeys = Array.from(
    new Set([...Object.keys(ckA?.norm_stats ?? {}), ...Object.keys(ckB?.norm_stats ?? {})]),
  ).filter((k) => !["episode_index", "frame_index", "index", "task_index", "timestamp"].includes(k));

  return (
    <PortalModal open={open} title="Paired Statistics & Checkpoint Contract Diff" onClose={onClose}>
      {/* Action bar */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <span className="mono" style={{ fontSize: 11, color: "var(--text-secondary)" }}>
          Verdict: <strong style={{ color: "var(--text-primary)" }}>{st.verdict_label}</strong>
        </span>
        <div style={{ display: "flex", gap: 6 }}>
          {Object.keys(humanAudits).length > 0 && (
            <button type="button" className="btn" onClick={handleExportAudits}>
              <Download size={12} />
              Export Audits ({Object.keys(humanAudits).length})
            </button>
          )}
          <button type="button" className="btn btn-primary" onClick={handleCopyMarkdown}>
            {copied ? <Check size={12} /> : <Copy size={12} />}
            {copied ? "Copied PR Markdown!" : "Copy PR Summary"}
          </button>
        </div>
      </div>

      <p>{st.evidence_gaps.join(" ") || "Verify equivalent starting conditions and independent trials before interpreting these statistics."}</p>
      <p>Scored task + seed pairs {st.n_paired} · Excluded A {st.n_unpaired_a}, B {st.n_unpaired_b} · {report.pairs.length} rows available for replay. Statistics use the full comparison.</p>
      {/* 2x2 Paired Contingency Summary */}
      <div className="stats-grid mono">
        <div className="stat-box">
          <div className="stat-box-label">A✓ B✓ (Both Pass)</div>
          <div className="stat-box-val" style={{ color: "var(--emerald)" }}>{st.a_pass_b_pass}</div>
        </div>
        <div className="stat-box">
          <div className="stat-box-label">A✓ B✗ (Regressions)</div>
          <div className="stat-box-val" style={{ color: "var(--coral)" }}>{st.a_pass_b_fail}</div>
        </div>
        <div className="stat-box">
          <div className="stat-box-label">A✗ B✓ (Fixes)</div>
          <div className="stat-box-val" style={{ color: "var(--run-a)" }}>{st.a_fail_b_pass}</div>
        </div>
        <div className="stat-box">
          <div className="stat-box-label">A✗ B✗ (Both Fail)</div>
          <div className="stat-box-val" style={{ color: "var(--text-secondary)" }}>{st.a_fail_b_fail}</div>
        </div>
      </div>

      <div className="mono" style={{ fontSize: 11, color: "var(--text-secondary)", display: "flex", gap: 14, flexWrap: "wrap" }}>
        {[st.run_a, st.run_b].map((run,i) => <span key={i}>{i ? "B" : "A"} · {run.n_scored ? `${run.n_success}/${run.n_scored} · Wilson 95% ${(run.wilson_ci_low*100).toFixed(1)}–${(run.wilson_ci_high*100).toFixed(1)}%` : "Unscored"}</span>)}
        <span>All scored Δ {pp(st.overall_delta_pp)}</span>
        <span>Exact McNemar p={st.mcnemar_exact_p?.toPrecision(3) ?? "—"}</span>
        <span>Paired Δ {pp(st.delta_pp)} · conservative 95% interval {interval(st.paired_ci95_pp)}</span>
      </div>

      {/* Per-Task Breakdown with BH-FDR q-values */}
      {st.per_task.length > 0 && (
        <div>
          <div style={{ fontWeight: 700, fontSize: 11, marginBottom: 4, color: "var(--text-secondary)" }}>
            PER-TASK CONTINGENCY &amp; BENJAMINI-HOCHBERG FDR
          </div>
          <div style={{ overflowX: "auto" }}>
            <table className="compact-table mono">
              <thead>
                <tr>
                  <th>Task</th>
                  <th>SR A</th>
                  <th>SR B</th>
                  <th>Δ pp</th>
                  <th>A✓B✗</th>
                  <th>p</th>
                  <th>FDR q</th>
                </tr>
              </thead>
              <tbody>
                {st.per_task.map((row) => (
                  <tr key={row.task_name}>
                    <td style={{ maxWidth: 160, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {row.task_name}
                    </td>
                    <td>{(row.sr_a * 100).toFixed(0)}%</td>
                    <td>{(row.sr_b * 100).toFixed(0)}%</td>
                    <td style={{ color: row.delta_pp < 0 ? "var(--coral)" : row.delta_pp > 0 ? "var(--emerald)" : "inherit" }}>
                      {row.delta_pp >= 0 ? "+" : ""}
                      {row.delta_pp.toFixed(1)}
                    </td>
                    <td style={{ color: row.a_pass_b_fail > 0 ? "var(--coral)" : "inherit" }}>{row.a_pass_b_fail}</td>
                    <td>{row.mcnemar_p.toFixed(3)}</td>
                    <td>{row.fdr_q.toFixed(3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Checkpoint Contract Side-by-Side Diff */}
      {(ckA || ckB) && (
        <div>
          <div style={{ fontWeight: 700, fontSize: 11, marginBottom: 4, color: "var(--text-secondary)" }}>
            CHECKPOINT CONTRACT &amp; NORM_STATS DIFF
          </div>
          <div style={{ overflowX: "auto" }}>
            <table className="compact-table mono">
              <thead>
                <tr>
                  <th>Field</th>
                  <th style={{ color: "var(--run-a)" }}>Run A</th>
                  <th style={{ color: "var(--run-b)" }}>Run B</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>ecosystem / policy</td>
                  <td>{ckA ? `${ckA.ecosystem} / ${ckA.policy_type ?? "—"}` : "—"}</td>
                  <td>{ckB ? `${ckB.ecosystem} / ${ckB.policy_type ?? "—"}` : "—"}</td>
                </tr>
                <tr>
                  <td>chunk_size (horizon)</td>
                  <td>{ckA?.chunk_size ?? "—"}</td>
                  <td>{ckB?.chunk_size ?? "—"}</td>
                </tr>
                <tr>
                  <td>n_action_steps</td>
                  <td>{ckA?.n_action_steps ?? "—"}</td>
                  <td style={{ color: ckA?.n_action_steps !== ckB?.n_action_steps ? "var(--coral)" : "inherit", fontWeight: 700 }}>
                    {ckB?.n_action_steps ?? "—"}
                  </td>
                </tr>
                {statKeys.map((fk) => {
                  const sa: NormStatSummary | undefined = ckA?.norm_stats[fk];
                  const sb: NormStatSummary | undefined = ckB?.norm_stats[fk];
                  return (
                    <tr key={fk}>
                      <td>{fk} mean / std</td>
                      <td>{sa ? `${fmtVec(sa.mean)} / ${fmtVec(sa.std)}` : "—"}</td>
                      <td>{sb ? `${fmtVec(sb.mean)} / ${fmtVec(sb.std)}` : "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </PortalModal>
  );
});
