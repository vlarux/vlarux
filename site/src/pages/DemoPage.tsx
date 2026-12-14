import React, { useState } from "react";
import { VENDOR_MATRIX } from "../data/metrics";
import type { Dict } from "../i18n/en";

interface DemoPageProps {
  dict: Dict;
}

export const DemoPage: React.FC<DemoPageProps> = ({ dict }) => {
  const [activeIdx, setActiveIdx] = useState(0);
  const [loadedId, setLoadedId] = useState<string | null>(null);
  const current = VENDOR_MATRIX[activeIdx] ?? VENDOR_MATRIX[0];
  const isLoaded = loadedId === current.id;

  return (
    <main className="vx-subpage">
      <div className="vx-container">
        <header className="vx-subhead">
          <p className="vx-kicker">{dict.demo.eyebrow}</p>
          <h1>{dict.demo.title}</h1>
          <p className="vx-sub-lead">{dict.demo.lead}</p>
        </header>

        <div className="vx-demo-layout">
          <div className="vx-vendor-rail" role="tablist" aria-label="Robot ecosystems">
            {VENDOR_MATRIX.map((v, idx) => (
              <button
                key={v.id}
                type="button"
                role="tab"
                aria-selected={activeIdx === idx}
                className={activeIdx === idx ? "vx-vendor-tab active" : "vx-vendor-tab"}
                onClick={() => setActiveIdx(idx)}
              >
                <span className="vx-vtab-name">{v.vendor}</span>
                <span className="vx-vtab-meta">
                  {v.dof} DoF · {v.fps} Hz · {v.bundleMb} MiB
                </span>
              </button>
            ))}
          </div>

          <section className="vx-demo-detail" aria-live="polite">
            <div className="vx-detail-top">
              <div>
                <h2>{current.vendor}</h2>
                <p className="vx-detail-sub">{current.robot}</p>
                <span className="vx-specimen-badge inline" data-kind={current.sourceKind}>
                  {dict.demo.sourceBadges[current.sourceKind]}
                </span>
              </div>
              <div className="vx-btn-row">
                <button
                  type="button"
                  className="vx-btn-primary"
                  onClick={() => setLoadedId(current.id)}
                >
                  {dict.demo.loadBtn}
                </button>
                <a href={current.demoHref} target="_blank" rel="noreferrer" className="vx-btn-outline">
                  {dict.demo.openFullTab} ↗
                </a>
              </div>
            </div>

            <dl className="vx-spec-grid">
              <div>
                <dt>{dict.demo.sourceLabel}</dt>
                <dd>{dict.demo.sourceBadges[current.sourceKind]}</dd>
              </div>
              <div>
                <dt>{dict.demo.formatLabel}</dt>
                <dd>{current.format}</dd>
              </div>
              <div>
                <dt>{dict.demo.kinematicsLabel}</dt>
                <dd>
                  {current.dof} DoF · {current.fps} Hz
                </dd>
              </div>
              <div>
                <dt>{dict.demo.camerasLabel}</dt>
                <dd>{current.cameras.join(" · ")}</dd>
              </div>
              <div>
                <dt>{dict.demo.codecLabel}</dt>
                <dd>{current.codec}</dd>
              </div>
              <div>
                <dt>{dict.demo.sizeLabel}</dt>
                <dd>{current.bundleMb} MiB</dd>
              </div>
              <div className="vx-spec-wide">
                <dt>{dict.demo.findingLabel}</dt>
                <dd>{dict.locale==="zh" ? current.findingZh : current.finding}</dd>
              </div>
            </dl>

            <div className="vx-iframe-shell">
              {isLoaded ? (
                <>
                  <div className="vx-iframe-bar">{dict.demo.loadedBanner}</div>
                  <iframe
                    src={current.demoHref}
                    title={`${current.vendor} interactive oscilloscope`}
                    className="vx-iframe"
                  />
                </>
              ) : (
                <div className="vx-iframe-idle">
                  <img
                    src={current.previewImg}
                    alt={`${current.vendor} rollout preview`}
                    className="vx-idle-preview"
                  />
                  <div className="vx-idle-overlay">
                    <p>{dict.demo.idleHint}</p>
                    <button
                      type="button"
                      className="vx-btn-primary"
                      onClick={() => setLoadedId(current.id)}
                    >
                      {dict.demo.loadBtn} ({current.bundleMb} MiB)
                    </button>
                  </div>
                </div>
              )}
            </div>
          </section>
        </div>

        <footer className="vx-footer">
          <span>{dict.home.footerLeft}</span>
          <span>{dict.home.footerRight}</span>
        </footer>
      </div>
    </main>
  );
};
