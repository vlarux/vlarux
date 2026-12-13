import React, { useEffect, useState } from "react";
import type { Dict } from "../i18n/en";

interface OpticalViewfinderProps {
  dict: Dict;
  onOpenArchive: () => void;
}

/**
 * Restrained Leica/Hasselblad cinema optical framing layer:
 * - Architectural 1px corner reticles
 * - Right-edge scroll focal scale gliding smoothly with Lenis scroll progress
 * - Compact lower-right specimen preview card linking directly into the 6-vendor archive
 */
export const OpticalViewfinder: React.FC<OpticalViewfinderProps> = ({ dict, onOpenArchive }) => {
  const [scrollDeg, setScrollDeg] = useState(0);

  useEffect(() => {
    const onScroll = () => {
      const h = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
      const p = Math.min(1, Math.max(0, window.scrollY / h));
      setScrollDeg(Math.round(p * 90));
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const prefix = dict.locale === "zh" ? "/zh" : "/en";

  return (
    <div className="kk-viewfinder">
      {/* Subtle 1px optical framing brackets */}
      <span className="kk-reticle kk-reticle-tr" aria-hidden="true" />
      <span className="kk-reticle kk-reticle-bl" aria-hidden="true" />

      {/* Right-edge optical focal rail tracking scroll progress */}
      <div className="kk-focal-rail" aria-hidden="true">
        <span className="kk-focal-tick" />
        <div className="kk-focal-track">
          <span
            className="kk-focal-diamond"
            style={{ top: `${Math.round((scrollDeg / 90) * 100)}%` }}
          />
        </div>
        <span className="kk-focal-deg">{String(scrollDeg).padStart(2, "0")}°</span>
      </div>

      {/* Lower-right frosted optical specimen card showcasing real dexterous humanoid footage */}
      <a
        href={`${prefix}/demo`}
        className="kk-specimen-card"
        onClick={(e) => {
          e.preventDefault();
          onOpenArchive();
        }}
      >
        <div className="kk-specimen-thumb">
          <img src="/assets/previews/unitree.jpg" alt={dict.home.specimenAlt} />
          <span className="kk-specimen-cross" aria-hidden="true" />
        </div>
        <div className="kk-specimen-meta">
          <span className="kk-specimen-tag">{dict.home.specimenTag}</span>
          <span className="kk-specimen-action">{dict.home.specimenAction} ↗</span>
        </div>
      </a>
    </div>
  );
};
