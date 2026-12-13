import React, { useState } from "react";
import { CheckpointAuditor } from "../components/CheckpointAuditor";
import { ChronoSplitShowcase } from "../components/ChronoSplitShowcase";
import { FluidRibbonHero } from "../components/FluidRibbonHero";
import { MEASURED_BENCHMARKS, VENDOR_MATRIX } from "../data/metrics";
import type { Dict } from "../i18n/en";
import { submitWaitlistSignup } from "../lib/supabase";

interface HomePageProps {
  dict: Dict;
  onOpenCli: () => void;
  onNavigate: (to: string) => void;
}

export const HomePage: React.FC<HomePageProps> = ({ dict, onOpenCli, onNavigate }) => {
  const [tel, setTel] = useState({ deg: 18, frame: 37 });
  const [selectedVendor, setSelectedVendor] = useState(0);
  const [email, setEmail] = useState("");
  const [team, setTeam] = useState("");
  const [waitState, setWaitState] = useState<"idle" | "saving" | "submitted" | "unconfigured" | "error">("idle");

  const prefix = dict.locale === "zh" ? "/zh" : "/en";
  const activeVendor = VENDOR_MATRIX[selectedVendor] ?? VENDOR_MATRIX[0];

  const handleWaitlist = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email.trim() || !email.includes("@")) {
      setWaitState("error");
      return;
    }
    setWaitState("saving");
    const res = await submitWaitlistSignup({
      email,
      teamOrOrg: team,
      locale: dict.locale === "zh" ? "zh" : "en",
    });
    if (res.status === "submitted") setWaitState("submitted");
    else if (res.status === "unconfigured") setWaitState("unconfigured");
    else setWaitState("error");
  };

  const proofValues = [
    String(MEASURED_BENCHMARKS.scale1000Sec),
    String(MEASURED_BENCHMARKS.tapOpenpiP50Ms),
    String(MEASURED_BENCHMARKS.ckptDiffMs),
  ];

  return (
    <main className="vx-main">
      {/* Fixed WebGL2 Midnight Klein Fluid Kinematic Ribbon backdrop for Act 1 */}
      <div className="vx-hero-stage-bg" aria-hidden="true">
        <FluidRibbonHero onTelemetry={(deg, frame) => setTel({ deg, frame })} />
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
              <button
                type="button"
                className="vx-btn-primary"
                onClick={() => onNavigate(`${prefix}/demo`)}
              >
                {dict.home.heroCtaPrimary}
              </button>
              <a href="#auditor" className="vx-btn-outline">
                {dict.home.heroCtaSecondary}
              </a>
            </div>
          </div>

          <aside className="vx-telemetry-panel" aria-label="Live kinematic telemetry">
            <div className="vx-metric-row">
              <span>{dict.home.telemetry.shearLabel}</span>
              <strong>{tel.deg}.0°</strong>
            </div>
            <div className="vx-metric-row">
              <span>{dict.home.telemetry.divergenceLabel}</span>
              <strong className="accent">f{String(tel.frame).padStart(2, "0")}</strong>
            </div>
            <div className="vx-metric-row">
              <span>{dict.home.telemetry.tapLabel}</span>
              <strong>{MEASURED_BENCHMARKS.tapOpenpiP50Ms} ms</strong>
            </div>
            <div className="vx-metric-row">
              <span>{dict.home.telemetry.driftLabel}</span>
              <strong className="accent">3.96σ</strong>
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
            <div className="vx-archive-list" role="tablist" aria-label="Verified robot ecosystems">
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
                  alt={`${activeVendor.vendor} real rollout frame`}
                  loading="lazy"
                />
                <span className="vx-specimen-badge" data-kind={activeVendor.sourceKind}>
                  {dict.demo.sourceBadges[activeVendor.sourceKind]}
                </span>
              </div>

              <div className="vx-specimen-body">
                <h3>{activeVendor.vendor}</h3>
                <p>{activeVendor.finding}</p>
                <div className="vx-specimen-specs">
                  <span>{activeVendor.format}</span>
                  <span>{activeVendor.cameras.join(" · ")}</span>
                  <span>{activeVendor.bundleMb} MB</span>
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

      {/* ACT 7 · Private Studio Waitlist & Architectural Colophon */}
      <section id="waitlist" className="vx-band vx-band-void">
        <div className="vx-container">
          <div className="vx-waitlist-grid">
            <div>
              <p className="vx-kicker">{dict.home.waitlistKicker}</p>
              <h2 className="vx-h2">{dict.home.waitlistTitle}</h2>
              <p className="vx-section-lead">{dict.home.waitlistLead}</p>
            </div>

            <form className="vx-waitlist-form" onSubmit={handleWaitlist}>
              <input
                type="email"
                required
                placeholder={dict.home.waitlistEmailPlaceholder}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                aria-label="Work email"
              />
              <input
                type="text"
                placeholder={dict.home.waitlistOrgPlaceholder}
                value={team}
                onChange={(e) => setTeam(e.target.value)}
                aria-label="Lab or organization"
              />
              <button type="submit" className="vx-btn-primary" disabled={waitState === "saving"}>
                {waitState === "saving" ? dict.home.waitlistSubmitting : dict.home.waitlistSubmit}
              </button>
              {waitState === "submitted" && <p className="vx-form-msg ok">{dict.home.waitlistSuccess}</p>}
              {waitState === "unconfigured" && <p className="vx-form-msg">{dict.home.waitlistUnconfigured}</p>}
              {waitState === "error" && <p className="vx-form-msg err">{dict.home.waitlistError}</p>}
            </form>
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
              <a href="https://github.com/EgalitarianX/vlarux" target="_blank" rel="noreferrer">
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
