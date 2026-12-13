import React, { useEffect, useRef, useState } from "react";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { CinemaHeroCanvas } from "../components/CinemaHeroCanvas";
import { OpticalViewfinder } from "../components/OpticalViewfinder";
import { MEASURED_BENCHMARKS, VENDOR_MATRIX } from "../data/metrics";
import type { Dict } from "../i18n/en";
import { submitWaitlistSignup } from "../lib/supabase";

interface HomePageProps {
  dict: Dict;
  onLightChange: (onLight: boolean) => void;
  onOpenCli: () => void;
  onNavigate: (to: string) => void;
}

export const HomePage: React.FC<HomePageProps> = ({ dict, onLightChange, onOpenCli, onNavigate }) => {
  const [hoveredIdx, setHoveredIdx] = useState(0);
  const [email, setEmail] = useState("");
  const [team, setTeam] = useState("");
  const [waitState, setWaitState] = useState<"idle" | "saving" | "submitted" | "unconfigured" | "error">("idle");
  const heroRef = useRef<HTMLElement | null>(null);
  const heroContentRef = useRef<HTMLDivElement | null>(null);
  const monoSectionRef = useRef<HTMLElement | null>(null);
  const monoImgRef = useRef<HTMLImageElement | null>(null);
  const archiveRef = useRef<HTMLElement | null>(null);
  const prefix = dict.locale === "zh" ? "/zh" : "/en";

  useEffect(() => {
    const onScroll = () => {
      if (archiveRef.current) {
        onLightChange(archiveRef.current.getBoundingClientRect().top < 72);
      }
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });

    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let ctx: gsap.Context | null = null;

    if (!reduce) {
      gsap.registerPlugin(ScrollTrigger);
      ctx = gsap.context(() => {
        // Subtle Hero text depth recede as visitor scrolls into the museum monograph
        if (heroRef.current && heroContentRef.current) {
          gsap.to(heroContentRef.current, {
            y: -48,
            scale: 0.985,
            ease: "none",
            scrollTrigger: {
              trigger: heroRef.current,
              start: "top top",
              end: "bottom top",
              scrub: true,
            },
          });
        }

        // Act 2 architectural aperture parallax scrub on grounded robotic hand exhibit
        if (monoSectionRef.current && monoImgRef.current) {
          gsap.fromTo(
            monoImgRef.current,
            { y: -22, scale: 1.09 },
            {
              y: 22,
              scale: 1.01,
              ease: "none",
              scrollTrigger: {
                trigger: monoSectionRef.current,
                start: "top bottom",
                end: "bottom top",
                scrub: true,
              },
            },
          );
        }
      });
    }

    return () => {
      window.removeEventListener("scroll", onScroll);
      onLightChange(false);
      ctx?.revert();
    };
  }, [onLightChange]);

  const handleWaitlist = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email.trim()) {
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

  const activeVendor = VENDOR_MATRIX[hoveredIdx];

  return (
    <main>
      {/* Act 1: Deep Shadow Optical Klein Cinema Hero — Bespoke Studio Photo + Unified WebGL2 3D Parallax & Optical Arc */}
      <section id="top" ref={heroRef} className="kk-hero">
        <CinemaHeroCanvas />
        <OpticalViewfinder dict={dict} onOpenArchive={() => onNavigate(`${prefix}/demo`)} />

        <div ref={heroContentRef} className="kk-hero-content">
          <h1>
            {dict.home.heroLine1}
            <br />
            {dict.home.heroLine2}
          </h1>

          <div className="kk-hero-foot">
            <p>{dict.home.heroLead}</p>
            <a
              href="#archive"
              className="kk-cta"
              onClick={(e) => {
                e.preventDefault();
                archiveRef.current?.scrollIntoView({ behavior: "smooth" });
              }}
            >
              {dict.home.heroCta} <span>→</span>
            </a>
          </div>
        </div>
      </section>

      {/* Act 2: Grounded Museum Documentary Photography — Tactile Ultramarine Plinth */}
      <section id="monograph" ref={monoSectionRef} className="kk-monograph">
        <div className="kk-mono-frame">
          <img
            ref={monoImgRef}
            src="/assets/klein_embodied_study.png"
            alt={dict.home.monographAlt}
          />
        </div>
        <div className="kk-mono-copy">
          <h2>
            {dict.home.monographLine1}
            <br />
            {dict.home.monographLine2}
          </h2>
          <p>{dict.home.monographBody}</p>
        </div>
      </section>

      {/* Act 3: Architectural Contrast Switch to Chalk White — 6 Verified Real Vendor Bundles + Hover Preview */}
      <section id="archive" ref={archiveRef} className="kk-archive">
        <div className="kk-container">
          <div className="kk-archive-head">
            <div>
              <h2>{dict.home.archiveTitle}</h2>
              <p className="kk-sub-lead">{dict.home.archiveLead}</p>
            </div>
            <a
              href={`${prefix}/demo`}
              className="kk-inline-link"
              onClick={(e) => {
                e.preventDefault();
                onNavigate(`${prefix}/demo`);
              }}
            >
              {dict.home.archivePreviewAction} →
            </a>
          </div>

          <div className="kk-archive-grid">
            <div className="kk-list">
              {VENDOR_MATRIX.map((v, idx) => (
                <a
                  key={v.id}
                  href={v.demoHref}
                  className={hoveredIdx === idx ? "kk-row active" : "kk-row"}
                  onMouseEnter={() => setHoveredIdx(idx)}
                  onFocus={() => setHoveredIdx(idx)}
                >
                  <span className="kk-row-vendor">{v.vendor}</span>
                  <span className="kk-row-robot">{v.robot}</span>
                  <span className="kk-row-go">{dict.home.archiveOpenAction} →</span>
                </a>
              ))}
            </div>

            <aside className="kk-hover-preview" aria-label={activeVendor.vendor}>
              <div className="kk-hover-frame">
                <img src={activeVendor.previewImg} alt={activeVendor.vendor} />
              </div>
              <div className="kk-hover-caption">
                <strong>{activeVendor.vendor}</strong>
                <span>{activeVendor.format} · {activeVendor.dof} DoF · {activeVendor.fps} Hz</span>
                <span className="kk-source-tag" data-kind={activeVendor.sourceKind}>
                  {dict.demo.sourceBadges[activeVendor.sourceKind]}
                </span>
              </div>
            </aside>
          </div>

          <div className="kk-proof-strip" aria-label={dict.home.proofHeading}>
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

          {/* Act 4: Dual-Arm Chalk Gallery Documentary + Standard + Waitlist */}
          <div className="kk-bench-spread">
            <div className="kk-bench-media">
              <img src="/assets/klein_optical_bench.png" alt={dict.home.benchAlt} />
            </div>
            <div className="kk-bench-copy">
              <h2>{dict.home.benchTitle}</h2>
              <p>{dict.home.benchBody}</p>
              <div className="kk-bench-actions">
                <button type="button" className="kk-btn-primary" onClick={onOpenCli}>
                  {dict.home.benchCtaCli}
                </button>
                <a
                  href={`${prefix}/standard`}
                  className="kk-inline-link"
                  onClick={(e) => {
                    e.preventDefault();
                    onNavigate(`${prefix}/standard`);
                  }}
                >
                  {dict.home.benchCtaSpec} →
                </a>
              </div>
            </div>
          </div>

          <div className="kk-waitlist">
            <div>
              <h3>{dict.home.waitlistTitle}</h3>
              <p>{dict.home.waitlistLead}</p>
            </div>
            <form className="kk-form" onSubmit={handleWaitlist}>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder={dict.home.waitlistEmailPlaceholder}
                aria-label={dict.home.waitlistEmailPlaceholder}
              />
              <input
                type="text"
                value={team}
                onChange={(e) => setTeam(e.target.value)}
                placeholder={dict.home.waitlistOrgPlaceholder}
                aria-label={dict.home.waitlistOrgPlaceholder}
                className="kk-input-org"
              />
              <button type="submit" disabled={waitState === "saving"}>
                {waitState === "saving" ? dict.home.waitlistSubmitting : dict.home.waitlistSubmit}
              </button>
            </form>
            {waitState === "submitted" && <p className="kk-status ok">{dict.home.waitlistSuccess}</p>}
            {waitState === "unconfigured" && <p className="kk-status note">{dict.home.waitlistUnconfigured}</p>}
            {waitState === "error" && <p className="kk-status err">{dict.home.waitlistError}</p>}
          </div>

          <footer className="kk-footer">
            <span>{dict.home.footerLeft}</span>
            <span>{dict.home.footerRight}</span>
          </footer>
        </div>
      </section>
    </main>
  );
};
