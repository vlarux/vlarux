import React from "react";
import { MEASURED_BENCHMARKS } from "../data/metrics";
import type { Dict } from "../i18n/en";

interface StandardPageProps {
  dict: Dict;
  onOpenCli: () => void;
}

export const StandardPage: React.FC<StandardPageProps> = ({ dict, onOpenCli }) => {
  const proofValues = [
    String(MEASURED_BENCHMARKS.scale1000Sec),
    String(MEASURED_BENCHMARKS.tapOpenpiP50Ms),
    String(MEASURED_BENCHMARKS.ckptDiffMs),
  ];

  return (
    <main className="vx-subpage">
      <div className="vx-container">
        <header className="vx-subhead">
          <p className="vx-kicker">{dict.standard.eyebrow}</p>
          <h1>{dict.standard.title}</h1>
          <p className="vx-sub-lead">{dict.standard.lead}</p>
        </header>

        <section className="vx-sub-section">
          <h2>{dict.standard.tiersTitle}</h2>
          <div className="vx-tiers-grid">
            {dict.standard.tiers.map((t) => (
              <div key={t.tier} className="vx-tier-cell">
                <span className="vx-tier-tag">{t.tier}</span>
                <strong>{t.formats}</strong>
                <p>{t.summary}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="vx-sub-section">
          <h2>{dict.standard.layoutTitle}</h2>
          <div className="vx-layout-table">
            {dict.standard.layoutFiles.map((item) => (
              <div key={item.file} className="vx-layout-row">
                <code>{item.file}</code>
                <p>{item.role}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="vx-sub-section">
          <h2>{dict.standard.benchHeading}</h2>
          <div className="vx-bench-grid">
            {dict.home.proofCards.map((card, i) => (
              <div key={card.label} className="vx-bench-cell">
                <span className="vx-bench-label">{card.label}</span>
                <div className="vx-bench-num">
                  {proofValues[i]}
                  <small>{card.unit}</small>
                </div>
                <p>{card.detail}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="vx-sub-section vx-cli-panel">
          <div>
            <h2>{dict.standard.cliHeading}</h2>
            <p className="vx-sub-lead">{dict.modal.subtitle}</p>
          </div>
          <button type="button" className="vx-btn-primary" onClick={onOpenCli}>
            {dict.standard.cliButton}
          </button>
        </section>

        <footer className="vx-footer">
          <span>{dict.home.footerLeft}</span>
          <span>{dict.home.footerRight}</span>
        </footer>
      </div>
    </main>
  );
};
