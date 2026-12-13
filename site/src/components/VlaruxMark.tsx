import React from "react";
import { tokens } from "../tokens";

/** Flat 2D geometric VLARUX calibration hairline + X-ray delta mark. */
export const VlaruxMark: React.FC<{ size?: number; stroke?: string; accent?: string }> = ({
  size = 24,
  stroke = "currentColor",
  accent = tokens.color.gold,
}) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 24 24"
    fill="none"
    aria-hidden="true"
    style={{ display: "block", flexShrink: 0 }}
  >
    <rect x="2.5" y="2.5" width="19" height="19" rx="2" stroke={stroke} strokeWidth="1.5" />
    <line x1="12" y1="2.5" x2="12" y2="21.5" stroke={stroke} strokeWidth="1.2" strokeDasharray="2 2" />
    <polyline points="5.5,14 9,14 11.5,8.5 14.5,16.5 17,11 19,11" stroke={accent} strokeWidth="1.8" strokeLinejoin="miter" />
  </svg>
);
