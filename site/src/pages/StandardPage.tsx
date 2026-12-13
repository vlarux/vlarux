import React from "react";
import { MEASURED_BENCHMARKS } from "../data/metrics";
import type { Dict } from "../i18n/en";

interface StandardPageProps {
  dict: Dict;
  onOpenCli: () => void;
}

export const StandardPage: React.FC<StandardPageProps> = ({ dict, onOpenCli }) => {
  return (
    <main className="kk-subpage">
      <div className="kk-container">
        <header className="kk-subhead">
          <p className="kk-eyebrow">{dict.standard.eyebrow}</p>
          <h1>{dict.standard.title}</h1>
          <p className="kk-sub-lead">{dict.standard.lead}</p>
        </header>

        <div className="kk-bench-spread kk-spec-hero">
          <div className="kk-bench-media">
            <img src="/assets/klein_optical_bench.png" alt={dict.home.benchAlt} />
          </div>
          <div className="kk-bench-copy">
            <h2>{dict.standard.tiersTitle}</h2>
            <div className="kk-tier-list">
              {dict.standard.tiers.map((t) => (
                <div key={t.tier} className="kk-tier-item">
                  <strong>{t.tier}</strong>
                  <span className="kk-tier-fmt">{t.formats}</span>
                  <p>{t.summary}</p>
                </div>
              ))}
            </div>
          </div>
        </div>

        <section className="kk-spec-band">
          <h2>{dict.standard.layoutTitle}</h2>
          <div className="kk-list">
            {dict.standard.layoutFiles.map((f) => (
              <div key={f.file} className="kk-row kk-row-static">
                <code className="kk-row-code">{f.file}</code>
                <span className="kk-row-robot">{f.role}</span>
              </div>
            ))}
          </div>
        </section>

        <section className="kk-spec-band">
          <h2>{dict.standard.benchHeading}</h2>
          <div className="kk-proof-strip">
            <div className="kk-proof-col">
              <span className="kk-proof-label">{dict.home.proofCards[0].label}</span>
              <strong className="kk-proof-val">
                {MEASURED_BENCHMARKS.scale1000Sec} {dict.home.proofCards[0].unit}
              </strong>
              <p>{dict.home.proofCards[0].detail}</p>
            </div>
            <div className="kk-proof-col">
              <span className="kk-proof-label">{dict.home.proofCards[1].label}</span>
              <strong className="kk-proof-val">
                {MEASURED_BENCHMARKS.tapOpenpiP50Ms} {dict.home.proofCards[1].unit}
              </strong>
              <p>{dict.home.proofCards[1].detail}</p>
            </div>
            <div className="kk-proof-col">
              <span className="kk-proof-label">{dict.home.proofCards[2].label}</span>
              <strong className="kk-proof-val">
                {MEASURED_BENCHMARKS.ckptDiffMs} {dict.home.proofCards[2].unit}
              </strong>
              <p>{dict.home.proofCards[2].detail}</p>
            </div>
          </div>
        </section>

        <div className="kk-waitlist">
          <div>
            <h3>{dict.standard.cliHeading}</h3>
            <p>{dict.modal.subtitle}</p>
          </div>
          <button type="button" className="kk-btn-primary" onClick={onOpenCli}>
            {dict.standard.cliButton}
          </button>
        </div>

        <footer className="kk-footer">
          <span>{dict.home.footerLeft}</span>
          <span>{dict.home.footerRight}</span>
        </footer>
      </div>
    </main>
  );
};
