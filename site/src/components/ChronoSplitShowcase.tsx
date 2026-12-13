import React, { useMemo, useState } from "react";
import type { Dict } from "../i18n/en";

interface ChronoSplitShowcaseProps {
  dict: Dict;
}

const JOINT_NAMES = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"] as const;

function computeJointDelta(frame: number, jointIdx: number): number {
  if (frame <= 32) {
    return 0.008 + Math.abs(Math.sin(frame * 0.14 + jointIdx)) * 0.011;
  }
  const ramp = Math.min(1, (frame - 32) / 54);
  const weight = jointIdx === 2 ? 0.342 : jointIdx === 1 ? 0.218 : 0.095 + jointIdx * 0.02;
  return Number((0.012 + Math.pow(ramp, 1.35) * weight).toFixed(3));
}

export const ChronoSplitShowcase: React.FC<ChronoSplitShowcaseProps> = ({ dict }) => {
  const [frame, setFrame] = useState(37);

  const joints = useMemo(
    () =>
      JOINT_NAMES.map((name, idx) => ({
        name,
        delta: computeJointDelta(frame, idx),
        alert: frame >= 37 && (idx === 2 || idx === 1),
      })),
    [frame],
  );

  const cursorPct = (frame / 95) * 100;
  const splitActive = frame >= 37;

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
            FRAME SCRUB · <strong>f{String(frame).padStart(2, "0")} / 95</strong>
          </label>
          <span className={splitActive ? "vx-pin-status alert" : "vx-pin-status"}>
            {splitActive ? "BIFURCATION ACTIVE (f37+)" : "ALIGNED BASELINE (f00–f36)"}
          </span>
        </div>

        <input
          id="vx-frame-scrub"
          type="range"
          min={0}
          max={95}
          value={frame}
          onChange={(e) => setFrame(Number(e.target.value))}
          className="vx-range"
        />

        <div className="vx-joint-bars">
          {joints.map((j) => {
            const pct = Math.min(100, (j.delta / 0.36) * 100);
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
                  +{j.delta.toFixed(3)} rad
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
