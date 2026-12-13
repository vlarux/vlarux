import React, { useState } from "react";
import { VENDOR_MATRIX } from "../data/metrics";
import type { Dict } from "../i18n/en";

interface DemoPageProps {
  dict: Dict;
}

export const DemoPage: React.FC<DemoPageProps> = ({ dict }) => {
  const [activeIdx, setActiveIdx] = useState(0);
  const [loadedId, setLoadedId] = useState<string | null>(null);
  const current = VENDOR_MATRIX[activeIdx];
  const isLoaded = loadedId === current.id;

  return (
    <main className="kk-subpage">
      <div className="kk-container">
        <header className="kk-subhead">
          <p className="kk-eyebrow">{dict.demo.eyebrow}</p>
          <h1>{dict.demo.title}</h1>
          <p className="kk-sub-lead">{dict.demo.lead}</p>
        </header>

        <div className="kk-demo-layout">
          <div className="kk-vendor-rail" role="tablist" aria-label="Robot ecosystems">
            {VENDOR_MATRIX.map((v, idx) => (
              <button
                key={v.id}
                type="button"
                role="tab"
                aria-selected={activeIdx === idx}
                className={activeIdx === idx ? "kk-vendor-tab active" : "kk-vendor-tab"}
                onClick={() => setActiveIdx(idx)}
              >
                <span className="kk-vtab-name">{v.vendor}</span>
                <span className="kk-vtab-meta">
                  {v.dof} DoF · {v.fps} Hz · {v.bundleMb} MB
                </span>
              </button>
            ))}
          </div>

          <section className="kk-demo-detail" aria-live="polite">
            <div className="kk-detail-top">
              <div>
                <h2>{current.vendor}</h2>
                <p className="kk-detail-sub">{current.robot}</p>
                <span className="kk-source-tag" data-kind={current.sourceKind}>
                  {dict.demo.sourceBadges[current.sourceKind]}
                </span>
              </div>
              <div className="kk-detail-actions">
                <button
                  type="button"
                  className="kk-btn-primary"
                  onClick={() => setLoadedId(current.id)}
                >
                  {dict.demo.loadBtn}
                </button>
                <a href={current.demoHref} target="_blank" rel="noreferrer" className="kk-inline-link">
                  {dict.demo.openFullTab} ↗
                </a>
              </div>
            </div>

            <dl className="kk-spec-grid">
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
                <dd>{current.dof} DoF · {current.fps} Hz</dd>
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
                <dd>{current.bundleMb} MB</dd>
              </div>
              <div>
                <dt>{dict.demo.findingLabel}</dt>
                <dd>{current.finding}</dd>
              </div>
            </dl>

            <div className="kk-iframe-shell">
              {isLoaded ? (
                <>
                  <div className="kk-iframe-bar">{dict.demo.loadedBanner}</div>
                  <iframe
                    src={current.demoHref}
                    title={`${current.vendor} interactive oscilloscope`}
                    className="kk-iframe"
                  />
                </>
              ) : (
                <div className="kk-iframe-idle">
                  <p>{dict.demo.idleHint}</p>
                  <button type="button" className="kk-btn-primary" onClick={() => setLoadedId(current.id)}>
                    {dict.demo.loadBtn} ({current.bundleMb} MB)
                  </button>
                </div>
              )}
            </div>
          </section>
        </div>

        <footer className="kk-footer">
          <span>{dict.home.footerLeft}</span>
          <span>{dict.home.footerRight}</span>
        </footer>
      </div>
    </main>
  );
};
