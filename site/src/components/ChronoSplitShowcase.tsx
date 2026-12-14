import React, { useState } from "react";
import sample from "../data/so100.json";
import type { Dict } from "../i18n/en";

interface ChronoSplitShowcaseProps {
  dict: Dict;
}

const last = sample.differences.length - 1;
const maxDelta = Math.max(...sample.differences.flat());
export const ChronoSplitShowcase: React.FC<ChronoSplitShowcaseProps> = ({ dict }) => {
  const [frame, setFrame] = useState(sample.pin);
  const splitActive = frame >= sample.pin;
  const joints = sample.names.map((name,i) => ({
    name, delta:sample.differences[frame][i], alert:splitActive && sample.differences[frame][i] > maxDelta / 2
  }));
  const cursorPct = (frame / last) * 100;

  return (
    <div className="vx-chrono-wrap">
      <div className="vx-chrono-visual">
        <img
          src="/assets/hero/chrono-split.jpg"
          alt={dict.home.chronoAlt}
          className="vx-chrono-img"
          loading="lazy"
        />
        <div
          className={splitActive ? "vx-chrono-line active" : "vx-chrono-line"}
          style={{ left: `${cursorPct}%` }}
          aria-hidden="true"
        >
          <span>f{String(frame).padStart(2, "0")}</span>
        </div>
        <div className="vx-chrono-legend">
          <span>
            <i className="vx-dot-a" />
            {dict.home.chronoRunA}
          </span>
          <span>
            <i className="vx-dot-b" />
            {dict.home.chronoRunB}
          </span>
        </div>
      </div>

      <div className="vx-chrono-controls">
        <div className="vx-scrubber-head">
          <label htmlFor="vx-frame-scrub">
            FRAME SCRUB · <strong>f{String(frame).padStart(2, "0")} / {last}</strong>
          </label>
          <span className={splitActive ? "vx-pin-status alert" : "vx-pin-status"}>
            SO100 · seed 1001 · {splitActive ? "≥" : "<"} f{sample.pin}
          </span>
        </div>

        <input
          id="vx-frame-scrub"
          type="range"
          min={0}
          max={last}
          value={frame}
          onChange={(e) => setFrame(Number(e.target.value))}
          className="vx-range"
        />

        <div className="vx-joint-bars">
          {joints.map((j) => {
            const pct = Math.min(100, (j.delta / maxDelta) * 100);
            return (
              <div key={j.name} className="vx-joint-row">
                <span className="vx-joint-name">{j.name}</span>
                <div className="vx-joint-track">
                  <div
                    className={j.alert ? "vx-joint-fill alert" : "vx-joint-fill"}
                    style={{ width: `${pct}%` }}
                  />
                </div>
                <span className={j.alert ? "vx-joint-val alert" : "vx-joint-val"}>
                  {j.delta.toFixed(4)}
                </span>
              </div>
            );
          })}
        </div>

        <p className="vx-chrono-note">{dict.home.chronoPinNote}</p>
      </div>
    </div>
  );
};
