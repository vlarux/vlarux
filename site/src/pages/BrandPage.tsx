import React, { useState } from "react";
import { VlaruxLockup, VlaruxMark, buildVlaruxSvgMarkup } from "../components/VlaruxMark";
import type { Dict } from "../i18n/en";
import { tokens } from "../tokens";

interface BrandPageProps {
  dict: Dict;
}

const SWATCH_META: Array<{ key: keyof typeof tokens.color; name: string; role: string }> = [
  { key: "void", name: "Midnight Void", role: "Primary obsidian-indigo field" },
  { key: "surface", name: "Indigo Surface", role: "Elevated diagnostic panels" },
  { key: "surfaceElev", name: "Panel Slate", role: "Code & JSON editor wells" },
  { key: "kleinDeep", name: "Archival Klein Deep", role: "Chronophotography stage" },
  { key: "klein", name: "Yves Klein Core", role: "Sculptural highlight pigment" },
  { key: "kleinAccent", name: "Electric Klein", role: "Interactive focus & V-split leg" },
  { key: "kleinGlow", name: "Cobalt Ice", role: "Telemetry readouts & secondary links" },
  { key: "alabaster", name: "Gallery Alabaster", role: "High-key exhibition contrast band" },
  { key: "bone", name: "Optical White", role: "Primary dark-mode ink" },
  { key: "muted", name: "Slate Muted", role: "Secondary body & labels" },
  { key: "critical", name: "Alert Vermilion", role: "Reserved strictly for critical contract drift" },
  { key: "ok", name: "Pass Emerald", role: "Clean contract status" },
];

export const BrandPage: React.FC<BrandPageProps> = ({ dict }) => {
  const [showGrid, setShowGrid] = useState(true);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const copyToken = async (key: string) => {
    const cssVar = `var(--color-${key})`;
    try {
      await navigator.clipboard.writeText(cssVar);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey(null), 1400);
    } catch {
      setCopiedKey(key);
    }
  };

  const downloadSvg = (variant: "dark" | "light" | "klein") => {
    if (typeof window === "undefined") return;
    const svg = buildVlaruxSvgMarkup(variant);
    const blob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `vlarux-monogram-${variant}.svg`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <main className="vx-subpage">
      <div className="vx-container">
        <header className="vx-subhead">
          <p className="vx-kicker">{dict.brand.eyebrow}</p>
          <h1>{dict.brand.title}</h1>
          <p className="vx-sub-lead">{dict.brand.lead}</p>
        </header>

        {/* Monogram Geometry Blueprint */}
        <section className="vx-band-card">
          <div className="vx-brand-grid">
            <div className="vx-blueprint-box">
              <VlaruxMark
                size={200}
                ink={tokens.color.bone}
                accent={tokens.color.kleinAccent}
                showGrid={showGrid}
              />
              <div className="vx-blueprint-meta">
                <span>GRID 64 × 64</span>
                <span>SHEAR 18.0°</span>
                <span>BRIDGE 6 × 2</span>
              </div>
            </div>

            <div className="vx-brand-copy">
              <h2>{dict.brand.markHeading}</h2>
              <p>{dict.brand.markBody}</p>
              <div className="vx-btn-row">
                <button type="button" className="vx-btn-outline" onClick={() => setShowGrid((s) => !s)}>
                  {showGrid ? dict.brand.toggleGridOn : dict.brand.toggleGridOff}
                </button>
                <button type="button" className="vx-btn-primary" onClick={() => downloadSvg("dark")}>
                  {dict.brand.downloadSvg} (Dark)
                </button>
                <button type="button" className="vx-btn-outline" onClick={() => downloadSvg("light")}>
                  {dict.brand.downloadSvg} (Light)
                </button>
              </div>
            </div>
          </div>

          <div className="vx-lockup-trio">
            <div className="vx-lockup-tile vx-tile-dark">
              <VlaruxLockup size={26} ink={tokens.color.bone} accent={tokens.color.kleinAccent} />
              <span>{dict.brand.lockupDark}</span>
            </div>
            <div className="vx-lockup-tile vx-tile-light">
              <VlaruxLockup size={26} ink={tokens.color.inkDark} accent={tokens.color.klein} />
              <span>{dict.brand.lockupLight}</span>
            </div>
            <div className="vx-lockup-tile vx-tile-klein">
              <VlaruxLockup size={26} ink={tokens.color.bone} accent={tokens.color.kleinGlow} />
              <span>{dict.brand.lockupKlein}</span>
            </div>
          </div>
        </section>

        {/* Single-Source Color Palette */}
        <section className="vx-sub-section">
          <h2>{dict.brand.paletteHeading}</h2>
          <p className="vx-sub-lead">{dict.brand.paletteLead}</p>
          <div className="vx-swatch-grid">
            {SWATCH_META.map((item) => {
              const val = tokens.color[item.key];
              return (
                <button
                  key={item.key}
                  type="button"
                  className="vx-swatch"
                  onClick={() => copyToken(item.key)}
                >
                  <span className="vx-swatch-chip" style={{ background: val }} />
                  <span className="vx-swatch-info">
                    <strong>{item.name}</strong>
                    <code>{copiedKey === item.key ? "COPIED" : val}</code>
                    <small>{item.role}</small>
                  </span>
                </button>
              );
            })}
          </div>
        </section>

        {/* Typography & Tabular Specimen */}
        <section className="vx-sub-section">
          <h2>{dict.brand.typeHeading}</h2>
          <p className="vx-sub-lead">{dict.brand.typeLead}</p>
          <div className="vx-type-rows">
            <div className="vx-type-row">
              <span>DISPLAY · 500 · -0.042EM</span>
              <div className="vx-type-display">Split trajectories at f37.</div>
            </div>
            <div className="vx-type-row">
              <span>MONO · TABULAR-NUMS</span>
              <div className="vx-type-mono">0.081 ms · 3.28 s · 3.96σ · 100,000 rows · 0 drops</div>
            </div>
          </div>
        </section>

        {/* Do / Don't Guardrails */}
        <section className="vx-sub-section">
          <h2>{dict.brand.rulesHeading}</h2>
          <div className="vx-guard-grid">
            <div className="vx-guard-col vx-guard-do">
              <h3>{dict.brand.dosTitle}</h3>
              <ul>
                {dict.brand.dos.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </div>
            <div className="vx-guard-col vx-guard-dont">
              <h3>{dict.brand.dontsTitle}</h3>
              <ul>
                {dict.brand.donts.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </div>
          </div>
        </section>

        <footer className="vx-footer">
          <span>{dict.home.footerLeft}</span>
          <span>{dict.home.footerRight}</span>
        </footer>
      </div>
    </main>
  );
};
