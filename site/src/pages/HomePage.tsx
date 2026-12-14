import React, { useState } from "react";
import { CheckpointAuditor } from "../components/CheckpointAuditor";
import { ChronoSplitShowcase } from "../components/ChronoSplitShowcase";
import { FluidRibbonHero } from "../components/FluidRibbonHero";
import { VENDOR_MATRIX } from "../data/metrics";
import type { Dict } from "../i18n/en";
import sample from "../data/so100.json";

interface HomePageProps {
  dict: Dict;
  onOpenCli: () => void;
  onNavigate: (to: string) => void;
}

export const HomePage: React.FC<HomePageProps> = ({ dict, onOpenCli, onNavigate }) => {
  const [selectedVendor, setSelectedVendor] = useState(0);
  const prefix = dict.locale === "zh" ? "/zh" : "/en";
  const activeVendor = VENDOR_MATRIX[selectedVendor] ?? VENDOR_MATRIX[0];

  const proofValues = [sample.pairs, sample.delta, sample.p];
  const subject = encodeURIComponent(dict.home.pilotSubject);
  const message = encodeURIComponent(dict.home.pilotMessage);

  return (
    <main className="vx-main">
      {/* Fixed WebGL2 Midnight Klein Fluid Kinematic Ribbon backdrop for Act 1 */}
      <div className="vx-hero-stage-bg" aria-hidden="true">
        <FluidRibbonHero />
      </div>

      {/* ACT 1 · Midnight Klein Fluid Kinematic Ribbon Hero */}
      <section id="top" className="vx-hero">
        <div className="vx-hero-grid">
          <div className="vx-hero-copy">
            <p className="vx-kicker">{dict.home.heroKicker}</p>
            <h1 className="vx-hero-title">
              {dict.home.heroLine1}
              <br />
              {dict.home.heroLine2}
            </h1>
            <p className="vx-hero-lead">{dict.home.heroLead}</p>

            <div className="vx-hero-actions">
              <a className="vx-btn-primary" href="#pilot">
                {dict.home.heroCtaPrimary}
              </a>
              <a href={`${prefix}/demo`} className="vx-btn-outline">
                {dict.home.heroCtaSecondary}
              </a>
            </div>
          </div>

          <aside className="vx-telemetry-panel" aria-label="SO100 · MuJoCo">
            <div className="vx-metric-row">
              <span>{dict.home.telemetry.shearLabel}</span>
              <strong>{sample.pairs}</strong>
            </div>
            <div className="vx-metric-row">
              <span>{dict.home.telemetry.divergenceLabel}</span>
              <strong className="accent">{sample.flips}</strong>
            </div>
            <div className="vx-metric-row">
              <span>{dict.home.telemetry.tapLabel}</span>
              <strong>{sample.p}</strong>
            </div>
            <div className="vx-metric-row">
              <span>{dict.home.telemetry.driftLabel}</span>
              <strong className="accent">{sample.replays}</strong>
            </div>
          </aside>
        </div>
      </section>

      {/* ACT 2 · Interactive Chrono-Split Bifurcation Showcase */}
      <section id="bifurcation" className="vx-band vx-band-deep">
        <div className="vx-container">
          <div className="vx-section-head">
            <div>
              <p className="vx-kicker">{dict.home.chronoKicker}</p>
              <h2 className="vx-h2">{dict.home.chronoTitle}</h2>
            </div>
            <p className="vx-section-lead">{dict.home.chronoBody}</p>
          </div>
          <ChronoSplitShowcase dict={dict} />
        </div>
      </section>

      {/* ACT 3 · Real Browser-Side Checkpoint Contract Auditor */}
      <section id="auditor" className="vx-band vx-band-surface">
        <div className="vx-container">
          <div className="vx-section-head">
            <div>
              <p className="vx-kicker">{dict.home.auditorKicker}</p>
              <h2 className="vx-h2">{dict.home.auditorTitle}</h2>
            </div>
            <p className="vx-section-lead">{dict.home.auditorLead}</p>
          </div>
          <CheckpointAuditor dict={dict} />
        </div>
      </section>

      {/* ACT 4 · Verified Embodiment Archive (6 Real-Hardware & Sim Ecosystems) */}
      <section id="archive" className="vx-band vx-band-void">
        <div className="vx-container">
          <div className="vx-section-head">
            <div>
              <p className="vx-kicker">{dict.home.archiveKicker}</p>
              <h2 className="vx-h2">{dict.home.archiveTitle}</h2>
            </div>
            <p className="vx-section-lead">{dict.home.archiveLead}</p>
          </div>

          <div className="vx-archive-grid">
            <div className="vx-archive-list" role="tablist" aria-label="Replay examples">
              {VENDOR_MATRIX.map((v, idx) => (
                <button
                  key={v.id}
                  type="button"
                  role="tab"
                  aria-selected={selectedVendor === idx}
                  className={selectedVendor === idx ? "vx-archive-row active" : "vx-archive-row"}
                  onClick={() => setSelectedVendor(idx)}
                  onMouseEnter={() => setSelectedVendor(idx)}
                >
                  <div>
                    <strong>{v.vendor}</strong>
                    <span>{v.robot}</span>
                  </div>
                  <div className="vx-archive-meta">
                    <span>{v.dof} DoF · {v.fps} Hz</span>
                    <small>{dict.demo.sourceBadges[v.sourceKind]}</small>
                  </div>
                </button>
              ))}
            </div>

            <div className="vx-archive-stage">
              <div className="vx-specimen-frame">
                <img
                  src={activeVendor.previewImg}
                  alt={`${activeVendor.vendor} example frame`}
                  loading="lazy"
                />
                <span className="vx-specimen-badge" data-kind={activeVendor.sourceKind}>
                  {dict.demo.sourceBadges[activeVendor.sourceKind]}
                </span>
              </div>

              <div className="vx-specimen-body">
                <h3>{activeVendor.vendor}</h3>
                <p>{dict.locale==="zh" ? activeVendor.findingZh : activeVendor.finding}</p>
                <div className="vx-specimen-specs">
                  <span>{activeVendor.format}</span>
                  <span>{activeVendor.cameras.join(" · ")}</span>
                  <span>{activeVendor.bundleMb} MiB</span>
                </div>
                <div className="vx-btn-row">
                  <a
                    href={activeVendor.demoHref}
                    target="_blank"
                    rel="noreferrer"
                    className="vx-btn-primary"
                  >
                    {dict.home.archiveOpenAction} ↗
                  </a>
                  <button
                    type="button"
                    className="vx-btn-outline"
                    onClick={() => onNavigate(`${prefix}/demo`)}
                  >
                    {dict.home.archiveInspectAction}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ACT 5 · Measured CPU Benchmarks + Three-Tier Adapter Architecture */}
      <section id="benchmarks" className="vx-band vx-band-surface">
        <div className="vx-container">
          <div className="vx-section-head">
            <div>
              <p className="vx-kicker">{dict.home.proofKicker}</p>
              <h2 className="vx-h2">{dict.home.proofTitle}</h2>
            </div>
          </div>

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

          <div className="vx-tiers-strip">
            <h3 className="vx-tiers-title">{dict.home.tiersHeading}</h3>
            <div className="vx-tiers-grid">
              {dict.standard.tiers.map((t) => (
                <div key={t.tier} className="vx-tier-cell">
                  <span className="vx-tier-tag">{t.tier}</span>
                  <strong>{t.formats}</strong>
                  <p>{t.summary}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* ACT 6 · Alabaster Gallery Exhibition Band (Porcelain Arm × Klein-Blue Action Field) */}
      <section id="architecture" className="vx-band vx-band-alabaster">
        <div className="vx-container vx-exhibit-grid">
          <div className="vx-exhibit-copy">
            <p className="vx-kicker-light">{dict.home.benchKicker}</p>
            <h2 className="vx-h2-dark">{dict.home.benchTitle}</h2>
            <p className="vx-exhibit-lead">{dict.home.benchBody}</p>
            <div className="vx-btn-row">
              <button type="button" className="vx-btn-dark" onClick={onOpenCli}>
                {dict.home.benchCtaCli}
              </button>
              <button
                type="button"
                className="vx-btn-outline-dark"
                onClick={() => onNavigate(`${prefix}/standard`)}
              >
                {dict.home.benchCtaSpec}
              </button>
              <button
                type="button"
                className="vx-btn-outline-dark"
                onClick={() => onNavigate(`${prefix}/brand`)}
              >
                {dict.home.benchCtaBrand}
              </button>
            </div>
          </div>

          <div className="vx-exhibit-media">
            <img src="/assets/hero/aero-field.jpg" alt={dict.home.benchAlt} loading="lazy" />
          </div>
        </div>
      </section>

      {/* Local review pilot */}
      <section id="pilot" className="vx-band vx-band-void">
        <div className="vx-container">
          <div className="vx-waitlist-grid">
            <div>
              <p className="vx-kicker">{dict.home.waitlistKicker}</p>
              <h2 className="vx-h2">{dict.home.waitlistTitle}</h2>
              <p className="vx-section-lead">{dict.home.waitlistLead}</p>
            </div>

            <div className="vx-waitlist-form">
              <a href={`mailto:support@vlarux.com?subject=${subject}&body=${message}`} className="vx-btn-primary">
                {dict.home.pilotAction} ↗
              </a>
              <a href="https://github.com/vlarux/vlarux/issues" className="vx-btn-outline">
                {dict.home.pilotGithub} ↗
              </a>
              <p className="vx-form-msg">support@vlarux.com</p>
            </div>
          </div>

          <footer className="vx-footer">
            <span>{dict.home.footerLeft}</span>
            <div className="vx-footer-links">
              <a
                href={`${prefix}/demo`}
                onClick={(e) => {
                  e.preventDefault();
                  onNavigate(`${prefix}/demo`);
                }}
              >
                {dict.nav.archive}
              </a>
              <a
                href={`${prefix}/standard`}
                onClick={(e) => {
                  e.preventDefault();
                  onNavigate(`${prefix}/standard`);
                }}
              >
                {dict.nav.standard}
              </a>
              <a
                href={`${prefix}/brand`}
                onClick={(e) => {
                  e.preventDefault();
                  onNavigate(`${prefix}/brand`);
                }}
              >
                {dict.nav.brand}
              </a>
              <a href="https://github.com/vlarux/vlarux" target="_blank" rel="noreferrer">
                GitHub ↗
              </a>
              <a href="https://pypi.org/project/vlarux/" target="_blank" rel="noreferrer">
                PyPI ↗
              </a>
            </div>
            <span>{dict.home.footerRight}</span>
          </footer>
        </div>
      </section>
    </main>
  );
};
